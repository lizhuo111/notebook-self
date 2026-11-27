from __future__ import annotations

import socket
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event, Thread
from uuid import UUID

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from uvicorn import Config, Server

from main import drain_jobs, prepare_database, run_scheduler_loop, run_worker_loop
from src.adapters.articles.base import ArticleDocument
from src.adapters.asr.base import TranscriptResult, TranscriptSegmentInput
from src.adapters.asr.registry import ASRRegistry
from src.adapters.sources.base import DiscoveryItem, DiscoveryPage, SourceProfile
from src.adapters.sources.registry import SourceRegistry
from src.bootstrap import ApplicationServices, build_services
from src.config import Settings
from src.db.models import Content, Job
from src.schemas.analysis import AnalysisResult
from src.schemas.briefs import BriefResult

FIXED_NOW = datetime(2026, 11, 26, 2, 0, tzinfo=UTC)
BRIEF_DATE = "2026-11-26"
CHANNEL_URL = "https://video.test/channel/macro"
VIDEO_URL = "https://video.test/watch/one"
ARTICLE_URL = "https://mp.weixin.qq.com/s/research"
TRANSCRIPT = "财政政策将保持支持，但需要观察落地节奏。明年市场仍取决于实际需求。"
ARTICLE_PARAGRAPHS = ["价格信号正在改善。", "未来一年仍需观察居民收入。"]


class FakeSource:
    platform = "youtube"
    hosts = ("video.test",)

    def __init__(self):
        self.discovery_calls = 0
        self.download_calls = 0

    def profile(self, url: str) -> SourceProfile:
        assert url == CHANNEL_URL
        return SourceProfile(
            platform=self.platform,
            external_id="macro-channel",
            name="宏观观察站",
            canonical_url=CHANNEL_URL,
        )

    @staticmethod
    def item(number: str, title: str, published_at: datetime) -> DiscoveryItem:
        return DiscoveryItem(
            external_id=f"video-{number}",
            canonical_url=f"https://video.test/watch/{number}",
            title=title,
            published_at=published_at,
            duration_ms=240000,
            metadata={
                "channel_id": "macro-channel",
                "channel": "宏观观察站",
                "channel_url": CHANNEL_URL,
            },
        )

    def discover(self, source, since: datetime, cursor: str | None = None) -> DiscoveryPage:
        self.discovery_calls += 1
        assert since >= datetime(2025, 11, 26, tzinfo=UTC)
        assert cursor is None
        return DiscoveryPage(items=[
            self.item("one", "宏观政策观察", FIXED_NOW - timedelta(hours=1)),
            self.item("two", "财政政策前瞻", FIXED_NOW - timedelta(hours=2)),
            self.item("expired", "超出回溯范围", FIXED_NOW - timedelta(days=366)),
        ])

    def video(self, url: str) -> DiscoveryItem:
        assert url == VIDEO_URL
        return self.item("one", "宏观政策观察", FIXED_NOW - timedelta(hours=1))

    def download(self, content: Content, destination: Path) -> Path:
        self.download_calls += 1
        path = destination / f"{content.external_id}.m4a"
        path.write_bytes(f"fake-audio:{content.external_id}".encode("ascii"))
        return path


class FakeASR:
    def __init__(self):
        self.calls = 0

    def transcribe(self, audio_path: Path, *, language: str | None = None) -> TranscriptResult:
        self.calls += 1
        media = audio_path.read_bytes()
        assert media.startswith(b"fake-audio:video-")
        text = TRANSCRIPT if media.endswith(b"one") else "另一条视频讨论财政预算与收入。"
        return TranscriptResult(
            text=text,
            segments=[TranscriptSegmentInput(index=0, start_ms=134000, end_ms=188000, text=text)],
            provider="deterministic-asr",
            model="test-v1",
            language="zh",
        )


class FakeAnalyzer:
    provider = "deterministic-llm"
    model = "test-v1"
    prompt_version = "prompt-v1"
    schema_version = "schema-v1"

    def analyze(self, request) -> AnalysisResult:
        evidence = request.document.items[0]
        return AnalysisResult.model_validate({
            "summary": f"AI 摘要：{request.title}",
            "viewpoints": [{
                "type": "prediction",
                "topic_label": "财政政策",
                "statement": f"AI 研判：{request.title}",
                "rationale": "必须保留可追溯证据。",
                "subject": ["财政政策"],
                "direction": "支持",
                "time_range_start": "2027 年",
                "conditions": ["政策实际落地"],
                "uncertainty": "需求恢复存在不确定性",
                "evidence": [{"evidence_id": evidence.evidence_id, "quote": evidence.text}],
            }],
        })


class FakeBrief:
    def summarize(self, request) -> BriefResult:
        viewpoint = next(item for item in request.viewpoints if item.title == "宏观政策观察")
        return BriefResult.model_validate({
            "summary": "今日重点：财政政策与支持条件。",
            "highlights": [{"text": "财政政策仍有支持空间", "viewpoint_id": viewpoint.viewpoint_id}],
        })


class FakeArticles:
    def extract(self, url: str) -> ArticleDocument:
        assert url == ARTICLE_URL
        return ArticleDocument(
            url=url,
            title="收入与需求展望",
            author="财经研究院",
            published_at=FIXED_NOW - timedelta(minutes=30),
            paragraphs=ARTICLE_PARAGRAPHS,
        )


class Workspace:
    def __init__(self, root: Path):
        self.settings = Settings(
            database_url=f"sqlite:///{root / 'workspace.db'}",
            data_dir=root / "data",
            audio_dir=root / "audio",
            media_dir=root / "media",
            cleanup_media_after_transcribe=True,
        )
        self.source = FakeSource()
        self.asr = FakeASR()
        self.analyzer = FakeAnalyzer()
        self.brief = FakeBrief()
        self.articles = FakeArticles()
        self.services: ApplicationServices | None = None
        self.client: TestClient | None = None
        prepare_database(self.settings)
        self.restart()

    def restart(self) -> None:
        self.close()
        self.services = build_services(
            settings=self.settings,
            source_registry=SourceRegistry([self.source]),
            asr_registry=ASRRegistry({"local": self.asr, "openai": self.asr}),
            analysis_provider=self.analyzer,
            brief_provider=self.brief,
            article_extractor=self.articles,
        )
        self.client = TestClient(create_app_for_workspace(self.services))

    def close(self) -> None:
        if self.client is not None:
            self.client.close()
            self.client = None
        if self.services is not None:
            self.services.close()
            self.services = None

    def drain(self) -> None:
        assert self.services is not None
        drain_jobs(self.services)

    def make_backoff_immediate(self) -> None:
        assert self.services is not None
        with self.services.session_factory() as session:
            session.execute(update(Job).where(Job.status == "queued").values(run_after=FIXED_NOW))
            session.commit()

    def serve(self):
        assert self.services is not None
        return LiveServer(self.services)


class LiveServer:
    def __init__(self, services: ApplicationServices):
        self.services = services
        self.stop_event = Event()
        self.threads: list[Thread] = []
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]
        self.url = f"http://127.0.0.1:{self.port}"
        self.server = Server(Config(
            create_app_for_workspace(services),
            host="127.0.0.1",
            port=self.port,
            log_level="warning",
            access_log=False,
        ))

    def __enter__(self):
        api_thread = Thread(target=self.server.run, name="test-api", daemon=True)
        self.threads = [
            api_thread,
            Thread(target=run_worker_loop, args=(self.services.worker, self.services.handlers, self.stop_event), name="test-worker", daemon=True),
            Thread(target=run_scheduler_loop, args=(self.services.scheduler, self.stop_event, 3600), name="test-scheduler", daemon=True),
        ]
        for thread in self.threads:
            thread.start()
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            try:
                response = httpx.get(f"{self.url}/api/v1/health", timeout=0.2)
                if response.status_code == 200:
                    return self
            except httpx.HTTPError:
                pass
            if not api_thread.is_alive():
                raise RuntimeError("API server stopped before accepting requests")
            time.sleep(0.05)
        self.__exit__(None, None, None)
        raise RuntimeError("API server did not start within 15 seconds")

    def __exit__(self, exc_type, exc_value, traceback):
        self.stop_event.set()
        self.server.should_exit = True
        for thread in self.threads:
            thread.join(timeout=15)
            assert not thread.is_alive(), f"{thread.name} did not stop"


def create_app_for_workspace(services: ApplicationServices):
    from src.api.app import create_app

    return create_app(services=services)


@pytest.fixture()
def workspace(tmp_path, monkeypatch):
    fixed_now = lambda: FIXED_NOW
    monkeypatch.setattr("src.db.base.utcnow", fixed_now)
    monkeypatch.setattr("src.db.models.utcnow", fixed_now)
    monkeypatch.setattr("src.jobs.service.utcnow", fixed_now)
    monkeypatch.setattr("src.jobs.worker.utcnow", fixed_now)
    monkeypatch.setattr("src.services.sources.subscriptions.utcnow", fixed_now)
    monkeypatch.setattr("src.services.sources.importers.utcnow", fixed_now)
    monkeypatch.setattr("src.services.imports.utcnow", fixed_now)
    monkeypatch.setattr("src.services.content_queries.utcnow", fixed_now)
    monkeypatch.setattr("src.services.briefs.utcnow", fixed_now)
    environment = Workspace(tmp_path)
    yield environment
    environment.close()


@pytest.fixture()
def seeded_workspace(workspace):
    source = workspace.client.post("/api/v1/sources", json={"url": CHANNEL_URL, "group_name": "宏观"}).json()
    video = workspace.client.post("/api/v1/imports/video", json={"url": VIDEO_URL}).json()
    article = workspace.client.post("/api/v1/imports/wechat", json={"urls": [ARTICLE_URL]}).json()[0]["content"]
    workspace.drain()
    brief_job = workspace.client.post(f"/api/v1/briefs/{BRIEF_DATE}/refresh").json()
    workspace.drain()
    detail = workspace.client.get(f"/api/v1/contents/{video['id']}").json()
    assert workspace.client.get(f"/api/v1/briefs/{BRIEF_DATE}").json()["status"] == "ready"
    return {
        "workspace": workspace,
        "source": source,
        "video": video,
        "article": article,
        "viewpoint": detail["viewpoints"][0],
        "brief_job": brief_job,
    }


@pytest.fixture()
def browser_page():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(locale="zh-CN", timezone_id="Asia/Shanghai")
        yield page
        browser.close()
