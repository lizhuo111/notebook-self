from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from src.adapters.asr.base import TimestampUnavailableError, TranscriptResult, TranscriptSegmentInput
from src.adapters.asr.registry import ASRRegistry
from src.adapters.sources.registry import SourceRegistry
from src.adapters.storage.local import LocalMediaStore
from src.jobs.service import JobService
from src.jobs.worker import Worker
from src.pipeline.download import DownloadHandler
from src.pipeline.transcribe import TranscribeHandler
from src.services.media import MediaService
from src.services.transcripts import TranscriptionService
from tests.source_fakes import FakeSourceAdapter


class FakeASR:
    def __init__(self, fail=False):
        self.fail = fail
        self.calls = 0

    def transcribe(self, audio_path: Path, *, language=None):
        self.calls += 1
        if self.fail:
            raise TimestampUnavailableError("云端没有返回时间段")
        assert audio_path.read_bytes() == b"fake-audio"
        return TranscriptResult(
            text="第一段\n第二段",
            segments=[
                TranscriptSegmentInput(index=0, start_ms=0, end_ms=1000, text="第一段"),
                TranscriptSegmentInput(index=1, start_ms=1000, end_ms=2000, text="第二段"),
            ],
            provider="fake",
            model="fake-model",
            language="zh",
        )


@pytest.fixture()
def pipeline(engine, principal_factory, content_factory, tmp_path):
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    principal = principal_factory()
    adapter = FakeSourceAdapter()
    content = content_factory(visibility="public", canonical_url="https://www.youtube.com/watch?v=video-1")
    from src.db.models import LibraryItem

    with factory() as session:
        session.add(LibraryItem(user_id=principal.user_id, content_id=content.id))
        session.commit()
    jobs = JobService(factory)
    store = LocalMediaStore(tmp_path / "media")
    media = MediaService(factory, SourceRegistry([adapter]), store, jobs)
    asr = FakeASR()
    transcripts = TranscriptionService(factory, store, ASRRegistry({"local": asr}), jobs, cleanup_media=True)
    worker = Worker(jobs, heartbeat_interval=3600)
    handlers = {"download": DownloadHandler(media), "transcribe": TranscribeHandler(transcripts)}
    return factory, principal, content, jobs, store, transcripts, worker, handlers, asr


def test_download_transcribe_analyze_chain_and_cleanup(pipeline):
    factory, principal, content, jobs, store, transcripts, worker, handlers, asr = pipeline
    jobs.enqueue(principal, "download", f"download:{content.id}", content_id=content.id)

    assert worker.run_once(handlers) is True
    assert worker.run_once(handlers) is True

    from src.db.models import Job, MediaAsset, Transcript

    with factory() as session:
        saved = session.scalar(select(Transcript).where(Transcript.content_id == content.id))
        assert saved.text == "第一段\n第二段"
        assert [(item.index, item.start_ms, item.end_ms) for item in saved.segments] == [(0, 0, 1000), (1, 1000, 2000)]
        assert session.query(MediaAsset).count() == 0
        statuses = {job.kind: job.status for job in session.scalars(select(Job)).all()}
        assert statuses == {"download": "succeeded", "transcribe": "succeeded", "analyze": "queued"}
    assert asr.calls == 1
    assert list(store.root.rglob("*.m4a")) == []
    assert transcripts.transcribe_content(content.id, user_id=principal.user_id).text == "第一段\n第二段"
    assert asr.calls == 1


def test_missing_timestamps_preserves_media_and_does_not_enqueue_analysis(pipeline):
    factory, principal, content, jobs, store, transcripts, worker, handlers, asr = pipeline
    asr.fail = True
    jobs.enqueue(principal, "download", f"download:{content.id}", content_id=content.id)
    worker.run_once(handlers)

    worker.run_once(handlers)

    from src.db.models import Job, MediaAsset, Transcript

    with factory() as session:
        asset = session.scalar(select(MediaAsset).where(MediaAsset.content_id == content.id))
        assert asset is not None
        with store.open(asset.storage_key) as audio:
            assert audio.read() == b"fake-audio"
        assert session.scalar(select(Transcript).where(Transcript.content_id == content.id)) is None
        failed = session.scalar(select(Job).where(Job.kind == "transcribe"))
        assert failed.status == "queued"
        assert failed.attempt == 1
        assert "时间段" in failed.last_error
        assert session.scalar(select(Job).where(Job.kind == "analyze")) is None


def test_identical_audio_is_shared_until_last_asset_is_cleaned_up(
    pipeline, content_factory
):
    from src.db.models import LibraryItem, MediaAsset, Source

    factory, principal, content, jobs, store, transcripts, worker, handlers, asr = pipeline
    with factory() as session:
        source = session.get(Source, content.source_id)
    second = content_factory(
        source=source,
        visibility="public",
        canonical_url="https://www.youtube.com/watch?v=video-2",
    )
    with factory() as session:
        session.add(LibraryItem(user_id=principal.user_id, content_id=second.id))
        session.commit()

    media = MediaService(factory, SourceRegistry([FakeSourceAdapter()]), store, jobs)
    transcripts.media_service = media
    transcripts.cleanup_media = False
    first_asset = media.download_content(content.id, principal.user_id)
    second_asset = media.download_content(second.id, principal.user_id)
    transcripts.transcribe_content(content.id, user_id=principal.user_id)
    transcripts.transcribe_content(second.id, user_id=principal.user_id)

    assert first_asset.storage_key == second_asset.storage_key
    media.cleanup(first_asset.id)
    with store.open(second_asset.storage_key) as audio:
        assert audio.read() == b"fake-audio"
    media.cleanup(second_asset.id)
    with pytest.raises(FileNotFoundError):
        store.open(second_asset.storage_key)
    with factory() as session:
        assert session.query(MediaAsset).count() == 0


def test_existing_transcript_recovers_analysis_for_each_library_user(pipeline, user_factory):
    from src.db.models import Job, LibraryItem
    from src.schemas.auth import Principal

    factory, principal, content, jobs, store, transcripts, worker, handlers, asr = pipeline
    other = user_factory("Second Researcher")
    other_principal = Principal(user_id=other.id, display_name=other.display_name)
    with factory() as session:
        session.add(LibraryItem(user_id=other.id, content_id=content.id))
        session.commit()
    jobs.enqueue(principal, "download", f"download:{content.id}", content_id=content.id)
    worker.run_once(handlers)
    worker.run_once(handlers)
    with factory() as session:
        session.query(Job).filter(Job.kind == "analyze").delete()
        session.commit()

    transcripts.transcribe_content(content.id, user_id=principal.user_id)
    transcripts.transcribe_content(content.id, user_id=other_principal.user_id)

    with factory() as session:
        analysis_jobs = session.query(Job).filter(Job.kind == "analyze", Job.content_id == content.id).all()
        assert {job.user_id for job in analysis_jobs} == {principal.user_id, other.id}
        assert len(analysis_jobs) == 2
    assert asr.calls == 1


def test_transcript_and_analysis_enqueue_commit_atomically(pipeline, monkeypatch):
    from src.db.models import Job, Transcript

    factory, principal, content, jobs, store, transcripts, worker, handlers, asr = pipeline
    jobs.enqueue(principal, "download", f"download:{content.id}", content_id=content.id)
    worker.run_once(handlers)
    original_enqueue = jobs.enqueue

    def interrupt_analysis(*args, **kwargs):
        if args[1] == "analyze":
            raise RuntimeError("模拟分析入队前的进程故障")
        return original_enqueue(*args, **kwargs)

    monkeypatch.setattr(jobs, "enqueue", interrupt_analysis)
    worker.run_once(handlers)

    with factory() as session:
        assert session.scalar(select(Transcript).where(Transcript.content_id == content.id)) is None
        assert session.scalar(select(Job).where(Job.kind == "analyze")) is None

    monkeypatch.setattr(jobs, "enqueue", original_enqueue)
    from datetime import UTC, datetime, timedelta

    worker.clock = lambda: datetime.now(UTC) + timedelta(minutes=2)
    worker.run_once(handlers)
    with factory() as session:
        assert session.scalar(select(Transcript).where(Transcript.content_id == content.id)) is not None
        assert session.scalar(select(Job).where(Job.kind == "analyze", Job.content_id == content.id)) is not None


def link_first_segment_to_viewpoint(factory, principal, content):
    from src.db.models import Evidence, Transcript
    from tests.viewpoint_helpers import persist_viewpoint

    with factory() as session:
        transcript = session.scalar(select(Transcript).where(Transcript.content_id == content.id))
        segment = transcript.segments[0]
        viewpoint = persist_viewpoint(session, principal, content)
        evidence = session.scalar(select(Evidence).where(Evidence.viewpoint_id == viewpoint.id))
        evidence.transcript_segment_id = segment.id
        evidence.quote = segment.text
        session.commit()


def test_retranscription_rebinds_existing_evidence_to_matching_segments(pipeline):
    from src.db.models import Evidence, Transcript, TranscriptSegment

    factory, principal, content, jobs, store, transcripts, worker, handlers, asr = pipeline
    transcripts.cleanup_media = False
    jobs.enqueue(principal, "download", f"download:{content.id}", content_id=content.id)
    worker.run_once(handlers)
    worker.run_once(handlers)
    link_first_segment_to_viewpoint(factory, principal, content)

    def revised_transcript(*args, **kwargs):
        return TranscriptResult(
            text="第一段\n第二段",
            segments=[
                TranscriptSegmentInput(index=0, start_ms=10, end_ms=900, text="第一段"),
                TranscriptSegmentInput(index=1, start_ms=900, end_ms=1800, text="第二段"),
            ],
            provider="fake", model="revised", language="zh",
        )

    asr.transcribe = revised_transcript
    transcripts.transcribe_content(content.id, "local", user_id=principal.user_id)

    with factory() as session:
        transcript = session.scalar(select(Transcript).where(Transcript.content_id == content.id))
        current_segment = session.scalar(select(TranscriptSegment).where(
            TranscriptSegment.transcript_id == transcript.id, TranscriptSegment.index == 0,
        ))
        evidence = session.scalar(select(Evidence))
        assert evidence.transcript_segment_id == current_segment.id
        assert (evidence.start_ms, evidence.end_ms) == (10, 900)


def test_retranscription_rejects_lost_quote_and_preserves_old_evidence(pipeline):
    from src.db.models import Evidence, Transcript, TranscriptSegment

    factory, principal, content, jobs, store, transcripts, worker, handlers, asr = pipeline
    transcripts.cleanup_media = False
    jobs.enqueue(principal, "download", f"download:{content.id}", content_id=content.id)
    worker.run_once(handlers)
    worker.run_once(handlers)
    link_first_segment_to_viewpoint(factory, principal, content)

    def incompatible_transcript(*args, **kwargs):
        return TranscriptResult(
            text="完全不同的转写",
            segments=[TranscriptSegmentInput(index=0, start_ms=0, end_ms=1000, text="完全不同的转写")],
            provider="fake", model="incompatible", language="zh",
        )

    asr.transcribe = incompatible_transcript
    with pytest.raises(ValueError, match="证据"):
        transcripts.transcribe_content(content.id, "local", user_id=principal.user_id)

    with factory() as session:
        transcript = session.scalar(select(Transcript).where(Transcript.content_id == content.id))
        assert transcript.model == "fake-model"
        evidence = session.scalar(select(Evidence))
        segment = session.get(TranscriptSegment, evidence.transcript_segment_id)
        assert segment is not None
        assert segment.text == "第一段"


def test_shared_media_delete_and_new_reference_are_serialized(pipeline, content_factory, monkeypatch):
    from threading import Event, Thread

    from src.db.models import LibraryItem, Source

    factory, principal, content, jobs, store, transcripts, worker, handlers, asr = pipeline
    with factory() as session:
        source = session.get(Source, content.source_id)
    second = content_factory(source=source, visibility="public", canonical_url="https://www.youtube.com/watch?v=shared")
    with factory() as session:
        session.add(LibraryItem(user_id=principal.user_id, content_id=second.id))
        session.commit()
    first_service = MediaService(factory, SourceRegistry([FakeSourceAdapter()]), store, jobs)
    second_service = MediaService(factory, SourceRegistry([FakeSourceAdapter()]), store, jobs)
    asset = first_service.download_content(content.id, principal.user_id)
    delete_started = Event()
    release_delete = Event()
    put_finished = Event()
    original_delete = store.delete
    original_put = store.put

    def blocking_delete(key):
        delete_started.set()
        release_delete.wait(2)
        original_delete(key)

    def signaling_put(path):
        stored = original_put(path)
        put_finished.set()
        return stored

    monkeypatch.setattr(store, "delete", blocking_delete)
    monkeypatch.setattr(store, "put", signaling_put)
    errors = []
    cleaner = Thread(target=lambda: first_service.cleanup(asset.id))

    def download_second():
        try:
            second_service.download_content(second.id, principal.user_id)
        except Exception as error:
            errors.append(error)

    cleaner.start()
    assert delete_started.wait(1)
    downloader = Thread(target=download_second)
    downloader.start()
    put_finished.wait(0.2)
    release_delete.set()
    cleaner.join(3)
    downloader.join(3)

    assert not cleaner.is_alive()
    assert not downloader.is_alive()
    assert errors == []
    with store.open(asset.storage_key) as saved:
        assert saved.read() == b"fake-audio"
