from __future__ import annotations

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from src.adapters.asr.base import TranscriptResult, TranscriptSegmentInput
from src.adapters.asr.registry import ASRRegistry
from src.adapters.sources.base import DiscoveryPage
from src.adapters.sources.registry import SourceRegistry
from src.adapters.storage.local import LocalMediaStore
from src.api.app import create_app
from src.api.deps import get_current_principal
from src.db.models import Content, Job, Source, Subscription, Transcript
from src.jobs.service import JobService
from src.jobs.worker import Worker
from src.pipeline.download import DownloadHandler
from src.pipeline.transcribe import TranscribeHandler
from src.services.media import MediaService
from src.services.sources import SourceService
from src.services.transcripts import TranscriptionService
from tests.source_fakes import FakeSourceAdapter, make_video_item


class FakeASR:
    def __init__(self, name: str):
        self.name = name
        self.calls = 0

    def transcribe(self, audio_path, *, language=None):
        self.calls += 1
        return TranscriptResult(
            text=f"{self.name} 转写",
            segments=[TranscriptSegmentInput(index=0, start_ms=0, end_ms=1000, text=f"{self.name} 转写")],
            provider=self.name,
            model=f"{self.name}-model",
            language=language,
        )


@pytest.mark.parametrize(
    ("selected", "expected_payload", "expected_provider"),
    [
        (None, {}, "local"),
        ("local", {"asr_provider": "local"}, "local"),
        ("openai", {"asr_provider": "openai"}, "openai"),
    ],
)
def test_import_provider_flows_through_download_and_transcribe_jobs(
    engine,
    principal_factory,
    tmp_path,
    selected,
    expected_payload,
    expected_provider,
):
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    principal = principal_factory()
    adapter = FakeSourceAdapter()
    registry = SourceRegistry([adapter])
    jobs = JobService(factory)
    sources = SourceService(factory, registry, jobs)
    content = sources.import_video(
        principal,
        "https://youtu.be/single",
        asr_provider=selected,
    )

    with factory() as session:
        download = session.scalar(select(Job).where(Job.kind == "download"))
        assert download.payload == expected_payload

    store = LocalMediaStore(tmp_path / "media")
    media = MediaService(factory, registry, store, jobs)
    local = FakeASR("local")
    openai = FakeASR("openai")
    transcripts = TranscriptionService(
        factory,
        store,
        ASRRegistry({"local": local, "openai": openai}, default_name="local"),
        jobs,
        cleanup_media=False,
    )
    worker = Worker(jobs, heartbeat_interval=3600)
    handlers = {"download": DownloadHandler(media), "transcribe": TranscribeHandler(transcripts)}

    assert worker.run_once(handlers) is True
    with factory() as session:
        transcribe = session.scalar(select(Job).where(Job.kind == "transcribe"))
        assert transcribe.payload == expected_payload
    assert worker.run_once(handlers) is True

    with factory() as session:
        transcript = session.scalar(select(Transcript).where(Transcript.content_id == content.id))
        assert transcript.provider == expected_provider
        assert transcript.segments[0].text == f"{expected_provider} 转写"
    assert local.calls == (1 if expected_provider == "local" else 0)
    assert openai.calls == (1 if expected_provider == "openai" else 0)


def test_subscription_discovery_keeps_default_provider_payload_empty(
    engine,
    principal_factory,
):
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    principal = principal_factory()
    adapter = FakeSourceAdapter()
    jobs = JobService(factory)
    service = SourceService(factory, SourceRegistry([adapter]), jobs)
    profile = adapter.profile("https://www.youtube.com/@macro")
    now = datetime(2026, 11, 26, tzinfo=UTC)
    with factory() as session:
        source = Source(
            platform="youtube",
            external_id=profile.external_id,
            canonical_url=profile.canonical_url,
            name=profile.name,
        )
        session.add(source)
        session.flush()
        subscription = Subscription(user_id=principal.user_id, source_id=source.id, subscribed_at=now)
        session.add(subscription)
        session.commit()
        subscription_id = subscription.id
    adapter.pages = [DiscoveryPage(items=[make_video_item("normal", now)], next_cursor=None)]

    result = service.discover_subscription(subscription_id, now)

    assert len(result.download_jobs) == 1
    assert result.download_jobs[0].payload == {}


def test_video_import_api_validates_provider_and_stores_selected_payload(engine, principal_factory):
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    adapter = FakeSourceAdapter()
    service = SourceService(factory, SourceRegistry([adapter]), JobService(factory))
    app = create_app(source_service=service)
    principal = principal_factory()
    app.dependency_overrides[get_current_principal] = lambda: principal

    with TestClient(app) as client:
        invalid = client.post("/api/v1/imports/video", json={
            "url": "https://youtu.be/single",
            "asr_provider": "not-a-provider",
        })
        assert invalid.status_code == 422
        with factory() as session:
            assert session.query(Content).count() == 0
            assert session.query(Job).count() == 0

        imported = client.post("/api/v1/imports/video", json={
            "url": "https://youtu.be/single",
            "asr_provider": "openai",
        })
        assert imported.status_code == 201, imported.text

    with factory() as session:
        download = session.scalar(select(Job).where(Job.kind == "download"))
        assert download.payload == {"asr_provider": "openai"}
