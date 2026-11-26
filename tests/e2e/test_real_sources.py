from __future__ import annotations

import os
from datetime import timedelta
from pathlib import Path
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from playwright.sync_api import expect
from sqlalchemy import select

from main import drain_jobs, prepare_database
from src.api.app import create_app
from src.bootstrap import build_services
from src.config import Settings
from src.db.models import Content, Job, Subscription
from tests.e2e.conftest import LiveServer

pytestmark = [
    pytest.mark.real_e2e(),
    pytest.mark.skipif(os.environ.get("REAL_E2E") != "1", reason="真实外部验收需显式设置 REAL_E2E=1"),
]


def real_content_path(content_id: UUID | str, viewpoint_id: UUID | str) -> str:
    return f"/timeline/all/content/{content_id}?viewpoint={viewpoint_id}"


def require_inputs(settings: Settings):
    names = ("REAL_CHANNEL_URL", "REAL_VIDEO_URL", "REAL_WECHAT_URL")
    missing = [name for name in names if not os.environ.get(name)]
    if missing:
        pytest.fail(f"真实验收需要用户提供的输入：{', '.join(missing)}", pytrace=False)
    if settings.openai_api_key is None:
        pytest.fail("真实验收需要在环境中配置有效的 OPENAI_API_KEY", pytrace=False)
    if os.environ.get("REAL_CLOUD_ASR") == "1" and not os.environ.get("OPENAI_API_KEY"):
        pytest.fail("云端 ASR 需要显式设置 OPENAI_API_KEY，不得读取或打印其他应用的凭据", pytrace=False)
    required = [
        settings.funasr_root / "runtime/llama-funasr-cli.exe",
        settings.funasr_root / "gguf/funasr-encoder-f16.gguf",
        settings.funasr_root / "gguf/qwen3-0.6b-q8_0.gguf",
        settings.funasr_root / "gguf/fsmn-vad.gguf",
        settings.funasr_root / "tools/Extract-Audio.ps1",
    ]
    missing_files = [str(path) for path in required if not path.is_file()]
    if missing_files:
        pytest.fail(f"本地 FunASR 不完整：{missing_files}", pytrace=False)


def assert_jobs_succeeded(services):
    with services.session_factory() as session:
        failed = session.scalars(select(Job).where(Job.status.in_(["queued", "running", "failed"]))).all()
    assert not failed, [(job.kind, job.status, job.last_error) for job in failed]


@pytest.mark.e2e()
def test_real_subscription_video_article_and_edit_recovery(tmp_path, browser_page):
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'real.db'}",
        data_dir=tmp_path / "data",
        audio_dir=tmp_path / "audio",
        media_dir=tmp_path / "media",
        cleanup_media_after_transcribe=False,
    )
    require_inputs(settings)
    prepare_database(settings)
    services = build_services(settings=settings)
    client = TestClient(create_app(services=services))
    try:
        principal = services.principal()
        response = client.post("/api/v1/sources", json={"url": os.environ["REAL_CHANNEL_URL"]})
        response.raise_for_status()
        source = response.json()
        response = client.post("/api/v1/imports/video", json={"url": os.environ["REAL_VIDEO_URL"]})
        response.raise_for_status()
        video_id = UUID(response.json()["id"])
        response = client.post("/api/v1/imports/wechat", json={"urls": [os.environ["REAL_WECHAT_URL"]]})
        response.raise_for_status()
        assert response.json()[0]["error"] is None
        article_id = UUID(response.json()[0]["content"]["id"])
        drain_jobs(services)
        assert_jobs_succeeded(services)

        with services.session_factory() as session:
            source_contents = session.scalars(select(Content).where(Content.source_id == source["source_id"])).all()
            subscription = session.get(Subscription, source["subscription_id"])
            cutoff = subscription.subscribed_at - timedelta(days=365)
            assert all(item.published_at is None or item.published_at >= cutoff for item in source_contents)
            assert len({item.external_id for item in source_contents}) == len(source_contents)
        video = client.get(f"/api/v1/contents/{video_id}").json()
        assert video["transcript"]["provider"] == "local_funasr"
        assert video["transcript"]["segments"]
        assert video["viewpoints"]
        assert all(item["start_ms"] < item["end_ms"] for item in video["transcript"]["segments"])
        if os.environ.get("REAL_CLOUD_ASR") == "1":
            cloud = services.transcription_service.transcribe_content(
                video_id, "openai", user_id=principal.user_id
            )
            assert cloud.provider == "openai"
            assert cloud.segments
            services.content_query_service.request_reanalysis(principal, video_id, force=True)
            drain_jobs(services)
            assert_jobs_succeeded(services)
        article = client.get(f"/api/v1/contents/{article_id}").json()
        assert article["paragraphs"]
        assert article["viewpoints"]
        for viewpoint in article["viewpoints"]:
            for evidence in viewpoint["evidence"]:
                assert evidence["quote"] in article["paragraphs"][evidence["paragraph_index"]]

        from datetime import datetime

        published = datetime.fromisoformat(video["published_at"])
        brief_date = published.astimezone(ZoneInfo(settings.timezone)).date().isoformat()
        client.post(f"/api/v1/briefs/{brief_date}/refresh").raise_for_status()
        drain_jobs(services)
        assert_jobs_succeeded(services)
        brief = client.get(f"/api/v1/briefs/{brief_date}").json()
        assert brief["status"] == "ready"
        assert str(video_id) in brief["content_ids"]
        assert brief["highlights"]
        assert all(item["content_id"] and item["viewpoint_id"] for item in brief["highlights"])

        selected = video["viewpoints"][0]
        with LiveServer(services) as server:
            browser_page.goto(f"{server.url}{real_content_path(video_id, selected['id'])}")
            expect(browser_page.locator(f"#viewpoint-{selected['id']}")).to_be_visible()
            browser_page.get_by_role("button", name="编辑观点").click()
            browser_page.get_by_label("观点陈述").fill("人工复核：真实来源验收。")
            browser_page.get_by_role("button", name="保存当前版本").click()
            expect(browser_page.get_by_text("人工复核：真实来源验收。", exact=True)).to_be_visible()
            browser_page.reload()
            expect(browser_page.get_by_text("人工复核：真实来源验收。", exact=True)).to_be_visible()
        client.close()
        services.close()
        services = build_services(settings=settings)
        client = TestClient(create_app(services=services))
        principal = services.principal()
        with services.session_factory() as session:
            viewpoint = services.viewpoint_service.get_view(principal, selected["id"])
            assert viewpoint.statement == "人工复核：真实来源验收。"
            assert viewpoint.edited_by_user is True
    finally:
        client.close()
        services.close()
