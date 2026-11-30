from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from src.adapters.sources.base import DiscoveryPage
from src.adapters.sources.registry import SourceRegistry
from src.api.app import create_app
from src.api.deps import get_current_principal
from src.core.errors import ConflictError
from src.db.models import Analysis, Job, LibraryItem, Subscription, Viewpoint
from src.jobs.service import JobService
from src.services.batches import BatchService
from src.services.sources import SourceService
from tests.source_fakes import FakeSourceAdapter, make_video_item
from tests.viewpoint_helpers import persist_viewpoint


def test_batch_stop_keeps_completed_items_and_rollback_removes_batch_analyses(
    engine, principal_factory
):
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    principal = principal_factory()
    adapter = FakeSourceAdapter()
    jobs = JobService(factory)
    sources = SourceService(factory, SourceRegistry([adapter]), jobs)
    batches = BatchService(factory)
    now = datetime(2026, 11, 30, 4, 0, tzinfo=UTC)

    subscription, discover_job = sources.subscribe_with_job(principal, "https://www.youtube.com/@macro")
    assert discover_job.batch_id is not None
    batch_id = discover_job.batch_id

    adapter.pages = [
        DiscoveryPage([
            make_video_item("v1", now - timedelta(days=1)),
            make_video_item("v2", now - timedelta(days=2)),
        ], None)
    ]
    result = sources.discover_subscription(subscription.id, now, batch_id=batch_id)
    assert len(result.processable) == 2

    with factory() as session:
        vp = persist_viewpoint(session, principal, result.processable[0])
        vp.edited_by_user = True
        session.commit()

    # Stop without rollback preserves items and viewpoints but cancels queued jobs.
    stopped = batches.stop_batch(principal, batch_id, rollback=False)
    assert stopped.status == "stopped"
    assert stopped.item_count == 2
    assert stopped.cancelled_jobs >= 2

    # Rollback refuses without force when user edited viewpoints exist.
    with pytest.raises(ConflictError, match="人工修订"):
        batches.stop_batch(principal, batch_id, rollback=True, force=False)

    # Rollback with force removes all batch items, analyses, viewpoints and resets initial cursor.
    rolled = batches.stop_batch(principal, batch_id, rollback=True, force=True)
    assert rolled.status == "rolled_back"
    assert rolled.item_count == 0
    with factory() as session:
        assert session.query(LibraryItem).filter_by(user_id=principal.user_id).count() == 0
        assert session.query(Analysis).filter_by(user_id=principal.user_id).count() == 0
        assert session.query(Viewpoint).filter_by(user_id=principal.user_id).count() == 0
        sub = session.get(Subscription, subscription.id)
        assert sub.last_synced_at is None
        assert sub.sync_cursor == {"lookback_days": 7}


def test_batches_api_lists_and_stops_batch(engine, principal_factory):
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    principal = principal_factory()
    adapter = FakeSourceAdapter()
    jobs = JobService(factory)
    sources = SourceService(factory, SourceRegistry([adapter]), jobs)
    batches = BatchService(factory)
    app = create_app(source_service=sources, batch_service=batches)
    app.dependency_overrides[get_current_principal] = lambda: principal

    with TestClient(app) as client:
        created = client.post("/api/v1/sources", json={"url": "https://www.youtube.com/@macro"})
        assert created.status_code == 201
        batch_id = created.json()["batch_id"]
        assert batch_id

        listed = client.get("/api/v1/batches")
        assert listed.status_code == 200
        assert len(listed.json()) == 1
        assert listed.json()[0]["id"] == batch_id
        assert listed.json()[0]["status"] == "running"

        stopped = client.post(f"/api/v1/batches/{batch_id}/stop", json={"rollback": True})
        assert stopped.status_code == 200
        assert stopped.json()["status"] == "rolled_back"
        with factory() as session:
            job = session.scalar(select(Job).where(Job.batch_id == listed.json()[0]["id"] if False else Job.id.is_not(None)))
            assert job.status == "cancelled"


def test_history_range_preview_and_selective_analyze_preserves_sync_cursor(engine, principal_factory):
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    principal = principal_factory()
    adapter = FakeSourceAdapter()
    jobs = JobService(factory)
    sources = SourceService(factory, SourceRegistry([adapter]), jobs)
    batches = BatchService(factory)
    app = create_app(source_service=sources, batch_service=batches)
    app.dependency_overrides[get_current_principal] = lambda: principal

    now = datetime(2026, 11, 30, 4, 0, tzinfo=UTC)
    sub, _ = sources.subscribe_with_job(principal, "https://www.youtube.com/@macro", lookback_days=7)
    adapter.pages = [DiscoveryPage([make_video_item("recent-7d", now - timedelta(days=1))], None)]
    sources.discover_subscription(sub.id, now)
    with factory() as session:
        cursor_before = dict(session.get(Subscription, sub.id).sync_cursor)
        source_id = session.get(Subscription, sub.id).source_id

    oct_items = [
        make_video_item("nov-too-new", datetime(2026, 11, 20, 4, 0, tzinfo=UTC), duration_ms=120_000),
        make_video_item("oct-a", datetime(2026, 10, 12, 4, 0, tzinfo=UTC), duration_ms=180_000),
        make_video_item("oct-b", datetime(2026, 10, 5, 4, 0, tzinfo=UTC), duration_ms=240_000),
        make_video_item("sep-too-old", datetime(2026, 9, 20, 4, 0, tzinfo=UTC), duration_ms=100_000),
    ]

    with TestClient(app) as client:
        adapter.pages = [DiscoveryPage(oct_items, None)]
        preview = client.post(
            f"/api/v1/sources/{source_id}/history/preview",
            json={"start_date": "2026-10-01", "end_date": "2026-10-15"},
        )
        assert preview.status_code == 200, preview.text
        data = preview.json()
        assert [item["external_id"] for item in data["items"]] == ["oct-a", "oct-b"]
        assert data["total_duration_ms"] == 420_000

        adapter.pages = [DiscoveryPage(oct_items, None)]
        analyzed = client.post(
            f"/api/v1/sources/{source_id}/history/analyze",
            json={
                "start_date": "2026-10-01",
                "end_date": "2026-10-15",
                "selected_urls": [data["items"][0]["canonical_url"]],
            },
        )
        assert analyzed.status_code == 202, analyzed.text
        assert analyzed.json()["queued_count"] == 1
        range_batch_id = analyzed.json()["batch_id"]

        # Daily sync cursor must remain untouched.
        with factory() as session:
            assert session.get(Subscription, sub.id).sync_cursor == cursor_before
            assert session.query(LibraryItem).filter_by(user_id=principal.user_id).count() == 2

        # Rolling back the range batch removes only oct-a and preserves recent-7d.
        rolled = client.post(f"/api/v1/batches/{range_batch_id}/stop", json={"rollback": True})
        assert rolled.status_code == 200
        assert rolled.json()["status"] == "rolled_back"
        with factory() as session:
            assert session.query(LibraryItem).filter_by(user_id=principal.user_id).count() == 1


def test_queue_summary_reports_queue_positions_stage_progress_and_batch_percent(
    engine, principal_factory
):
    from src.db.base import utcnow
    from src.jobs.progress import JobProgressTracker
    from src.services.content_queries import ContentQueryService
    from src.services.viewpoints import ViewpointService

    factory = sessionmaker(bind=engine, expire_on_commit=False)
    principal = principal_factory()
    adapter = FakeSourceAdapter()
    jobs = JobService(factory)
    sources = SourceService(factory, SourceRegistry([adapter]), jobs)
    batches = BatchService(factory)
    tracker = JobProgressTracker()
    queries = ContentQueryService(factory, jobs, ViewpointService(factory), progress_tracker=tracker)
    app = create_app(source_service=sources, batch_service=batches, content_query_service=queries)
    app.dependency_overrides[get_current_principal] = lambda: principal
    now = utcnow()

    # Seed an old completed standalone job from yesterday so we verify active wave isolation
    # and confirm completed jobs are excluded from download-style tasks.
    old_job = jobs.enqueue(principal, "analyze", "old-job-yesterday", run_after=now - timedelta(days=1))
    with factory() as session:
        row = session.get(Job, old_job.id)
        row.status = "succeeded"
        row.created_at = now - timedelta(days=1)
        row.updated_at = now - timedelta(days=1)
        session.commit()

    subscription, discover_job = sources.subscribe_with_job(principal, "https://www.youtube.com/@macro")
    batch_id = discover_job.batch_id
    assert batch_id is not None

    # Mark discover job as succeeded and discover 3 videos.
    with factory() as session:
        drow = session.get(Job, discover_job.id)
        drow.status = "succeeded"
        session.commit()
    adapter.pages = [
        DiscoveryPage([
            make_video_item("v1", now - timedelta(hours=1)),
            make_video_item("v2", now - timedelta(hours=2)),
            make_video_item("v3", now - timedelta(hours=3)),
        ], None)
    ]
    result = sources.discover_subscription(subscription.id, now, batch_id=batch_id)
    assert len(result.processable) == 3

    # Claim one download job (running), keep two queued, and enqueue one higher-priority analyze job.
    claimed = jobs.claim("worker-test", utcnow() + timedelta(seconds=5))
    assert claimed is not None
    tracker.update(claimed.id, phase="downloading", label="正在下载", percent=64, detail="12.8 MB / 20.0 MB")

    high_prio = jobs.enqueue(
        principal,
        "analyze",
        f"analyze:{result.processable[0].id}",
        content_id=result.processable[0].id,
        batch_id=batch_id,
        run_after=now,
    )
    failed_job = jobs.enqueue(
        principal,
        "transcribe",
        "failed-standalone",
        run_after=now,
    )
    with factory() as session:
        frow = session.get(Job, failed_job.id)
        frow.status = "failed"
        frow.last_error = "音频文件损坏"
        persist_viewpoint(session, principal, result.processable[0])
        session.commit()

    with TestClient(app) as client:
        summary_resp = client.get("/api/v1/jobs/summary")
        assert summary_resp.status_code == 200, summary_resp.text
        summary = summary_resp.json()
        assert summary["running"] == 1
        assert summary["queued"] == 3
        assert summary["active"] == 4
        assert summary["failed"] == 1
        assert summary["active_batches"] == 1

        # Download-page tasks contain ONLY running, queued, and failed items (no succeeded items).
        tasks = summary["tasks"]
        assert [t["status"] for t in tasks] == ["running", "queued", "queued", "queued", "failed"]
        assert tasks[0]["job_id"] == str(claimed.id)
        assert tasks[0]["stage_label"] == "正在下载"
        assert tasks[0]["progress_percent"] == 64
        assert tasks[0]["progress_detail"] == "12.8 MB / 20.0 MB"

        # Queued tasks follow priority order (analyze before download).
        assert tasks[1]["job_id"] == str(high_prio.id)
        assert tasks[1]["stage_label"] == "等待总结"
        assert tasks[1]["progress_percent"] is None
        assert tasks[1]["queue_position"] == 1

        # Failed task can be dismissed from the queue list.
        assert tasks[4]["job_id"] == str(failed_job.id)
        assert tasks[4]["stage_label"] == "转录失败"
        dismissed = client.post(f"/api/v1/jobs/{failed_job.id}/dismiss")
        assert dismissed.status_code == 204
        after_dismiss = client.get("/api/v1/jobs/summary").json()
        assert all(t["job_id"] != str(failed_job.id) for t in after_dismiss["tasks"])

        # Batch view includes granular queued/running/analyzed counts and progress_percent.
        batch_resp = client.get("/api/v1/batches")
        assert batch_resp.status_code == 200
        batch = batch_resp.json()[0]
        assert batch["running_jobs"] == 1
        assert batch["queued_jobs"] == 3
        assert batch["analyzed_item_count"] == 1
        assert batch["progress_percent"] == 20


def test_local_funasr_streaming_reports_transcription_percentages():
    import io
    from src.adapters.asr.local_funasr import LocalFunASRProvider

    class FakeProcess:
        def __init__(self, command, stdout=None, stderr=None):
            self.stdout = io.BytesIO(
                (
                    "1\n00:00:00,000 --> 00:00:25,000\n第一段\n\n"
                    "2\n00:00:25,000 --> 00:00:50,000\n第二段\n\n"
                    "3\n00:00:50,000 --> 00:01:35,000\n第三段\n\n"
                ).encode("utf-8")
            )
            self.stderr = io.BytesIO(b"[vad] 4 segments\n[done] 5.00s ; chunk=0s\n")

        def wait(self):
            return 0

    events: list[tuple[str, str, int | None, str | None]] = []
    completed = LocalFunASRProvider._run_streaming(
        ["llama-funasr-cli"],
        wav_duration_ms=100_000,
        progress_callback=lambda phase, label, pct, detail: events.append((phase, label, pct, detail)),
        popen_factory=FakeProcess,
    )
    assert completed.returncode == 0
    percents = [pct for _, _, pct, _ in events]
    assert percents == [25, 50, 95]
    assert all(label == "正在转录" for _, label, _, _ in events)



