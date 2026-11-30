from __future__ import annotations

from datetime import UTC, datetime, timedelta
from threading import Event
from uuid import uuid4

import pytest
from sqlalchemy.orm import sessionmaker

from src.db.base import utcnow
from src.db.models import Job, Source, Subscription
from src.jobs.scheduler import Scheduler
from src.jobs.service import JobService
from src.jobs.worker import Worker
from src.schemas.auth import Principal


@pytest.fixture()
def session_factory(engine):
    return sessionmaker(bind=engine, expire_on_commit=False)


@pytest.fixture()
def job_service(session_factory):
    return JobService(session_factory)


@pytest.fixture()
def principal(principal_factory):
    return principal_factory()


@pytest.fixture()
def frozen_now():
    return datetime(2026, 11, 26, 3, 0, tzinfo=UTC)


def running_job(job_service, principal, attempt=1, worker_id=None, **overrides):
    values = {
        "user_id": principal.user_id,
        "kind": "download",
        "status": "running",
        "idempotency_key": uuid4().hex,
        "attempt": attempt,
        "run_after": datetime(2026, 11, 26, 2, 0, tzinfo=UTC),
        "lease_owner": str(worker_id or uuid4()),
        "lease_expires_at": datetime(2026, 11, 26, 4, 0, tzinfo=UTC),
    }
    values.update(overrides)
    with job_service.session_factory() as session:
        job = Job(**values)
        session.add(job)
        session.commit()
        return job


def test_enqueue_is_idempotent(job_service, principal):
    first = job_service.enqueue(principal, "download", "content-1:download", payload={"content_id": "1"})
    second = job_service.enqueue(principal, "download", "content-1:download", payload={"content_id": "1"})

    assert first.id == second.id
    with job_service.session_factory() as session:
        assert session.query(Job).count() == 1


def test_expired_lease_is_recovered_once(job_service, principal, frozen_now):
    expired = running_job(
        job_service,
        principal,
        status="running",
        lease_expires_at=frozen_now - timedelta(seconds=1),
    )

    first = job_service.claim(uuid4(), frozen_now)
    second = job_service.claim(uuid4(), frozen_now)

    assert first.id == expired.id
    assert first.attempt == 2
    assert second is None


@pytest.mark.parametrize(("attempt", "minutes"), [(1, 1), (2, 5), (3, 15)])
def test_retry_schedule(job_service, principal, frozen_now, attempt, minutes):
    worker_id = uuid4()
    job = running_job(job_service, principal, attempt=attempt, worker_id=worker_id)

    failed = job_service.fail(job.id, worker_id, "temporary failure", frozen_now)

    assert failed.status == "queued"
    assert failed.last_failed_at == frozen_now
    assert failed.run_after == frozen_now + timedelta(minutes=minutes)


def test_fourth_failure_is_terminal_and_manual_retry_reuses_job(job_service, principal, frozen_now):
    worker_id = uuid4()
    job = running_job(job_service, principal, attempt=4, worker_id=worker_id)

    failed = job_service.fail(job.id, worker_id, "last failure", frozen_now)
    retried = job_service.retry(principal, job.id)

    assert failed.status == "failed"
    assert retried.id == job.id
    assert retried.status == "queued"
    assert retried.attempt == 0
    with job_service.session_factory() as session:
        assert session.query(Job).count() == 1


def test_failure_error_is_sanitized(job_service, principal, frozen_now):
    worker_id = uuid4()
    job = running_job(job_service, principal, worker_id=worker_id)

    failed = job_service.fail(
        job.id,
        worker_id,
        "api_key=sk-sensitive-value Authorization: Bearer bearer-sensitive-value",
        frozen_now,
    )

    assert "sk-sensitive-value" not in failed.last_error
    assert "bearer-sensitive-value" not in failed.last_error
    assert "[redacted]" in failed.last_error


def test_worker_heartbeats_during_blocking_handler(job_service, principal, frozen_now):
    job_service.enqueue(principal, "download", "long-download", run_after=frozen_now)
    heartbeat_seen = Event()
    original_heartbeat = job_service.heartbeat

    def heartbeat_and_signal(*args):
        original_heartbeat(*args)
        heartbeat_seen.set()

    job_service.heartbeat = heartbeat_and_signal
    worker = Worker(job_service, clock=lambda: frozen_now, heartbeat_interval=0.01)

    def handler(job):
        assert heartbeat_seen.wait(2), "worker did not heartbeat while handler was blocked"

    assert worker.run_once({"download": handler}) is True
    with job_service.session_factory() as session:
        assert session.query(Job).one().status == "succeeded"


def test_unknown_job_kind_is_retryable(job_service, principal, frozen_now):
    job_service.enqueue(principal, "unknown", "unknown-1", run_after=frozen_now)
    worker = Worker(job_service, clock=lambda: frozen_now)

    assert worker.run_once({}) is True
    with job_service.session_factory() as session:
        job = session.query(Job).one()
        assert job.status == "queued"
        assert job.run_after == frozen_now + timedelta(minutes=1)


def test_scheduler_runs_at_local_seven_and_deduplicates(session_factory, job_service, principal, frozen_now):
    with session_factory() as session:
        source = Source(platform="youtube", external_id="channel", canonical_url="https://video.test/c", name="频道")
        session.add(source)
        session.flush()
        subscription = Subscription(user_id=principal.user_id, source_id=source.id, enabled=True)
        session.add(subscription)
        session.commit()
    scheduler = Scheduler(session_factory, job_service=job_service)

    early = scheduler.enqueue_due(datetime(2026, 11, 25, 22, 59, tzinfo=UTC))
    due = scheduler.enqueue_due(frozen_now)
    repeated = scheduler.enqueue_due(frozen_now + timedelta(minutes=5))

    assert early == []
    assert [job.kind for job in due] == ["discover", "brief"]
    assert [job.id for job in repeated] == [job.id for job in due]
    assert due[1].payload == {"brief_date": "2026-11-26"}
    with session_factory() as session:
        assert session.query(Job).count() == 2


def test_manual_sync_uses_request_id_for_idempotency(session_factory, job_service, principal, frozen_now):
    with session_factory() as session:
        source = Source(platform="youtube", external_id="channel", canonical_url="https://video.test/c", name="频道")
        session.add(source)
        session.flush()
        subscription = Subscription(user_id=principal.user_id, source_id=source.id, enabled=True)
        session.add(subscription)
        session.commit()
        subscription_id = subscription.id
    scheduler = Scheduler(session_factory, job_service=job_service)

    first = scheduler.enqueue_manual(subscription_id, frozen_now, request_id="request-1")
    second = scheduler.enqueue_manual(subscription_id, frozen_now, request_id="request-1")

    assert first.id == second.id


def test_claim_prioritizes_interactive_jobs_over_bulk_downloads(job_service, principal, frozen_now):
    download = job_service.enqueue(principal, "download", "dl-1", run_after=frozen_now - timedelta(minutes=3))
    discover = job_service.enqueue(principal, "discover", "disc-1", run_after=frozen_now - timedelta(minutes=2))
    analyze = job_service.enqueue(principal, "analyze", "an-1", run_after=frozen_now - timedelta(minutes=1))
    brief = job_service.enqueue(principal, "brief", "br-1", run_after=frozen_now)

    claimed = [
        job_service.claim(uuid4(), frozen_now),
        job_service.claim(uuid4(), frozen_now),
        job_service.claim(uuid4(), frozen_now),
        job_service.claim(uuid4(), frozen_now),
    ]

    assert [job.id for job in claimed] == [brief.id, analyze.id, discover.id, download.id]


def test_scheduled_brief_waits_for_active_pipeline_while_manual_refresh_runs_immediately(
    job_service, principal, frozen_now
):
    discover = job_service.enqueue(principal, "discover", "discover:sub-1:2026-11-26", run_after=frozen_now)
    scheduled_brief = job_service.enqueue(
        principal,
        "brief",
        f"brief:{principal.user_id}:2026-11-26",
        payload={"brief_date": "2026-11-26"},
        run_after=frozen_now,
    )

    # While discover is active, scheduled brief must not jump ahead.
    first_claim = job_service.claim("worker-a", frozen_now, kinds=["brief"])
    assert first_claim is None

    # Manual refresh is not blocked by active discovery.
    manual_brief = job_service.enqueue(
        principal,
        "brief",
        f"brief-refresh:{principal.user_id}:2026-11-26:manual",
        payload={"brief_date": "2026-11-26"},
        run_after=frozen_now,
    )
    claimed_manual = job_service.claim("worker-a", frozen_now, kinds=["brief"])
    assert claimed_manual.id == manual_brief.id
    job_service.succeed(manual_brief.id, "worker-a")

    # Once discover finishes, scheduled brief becomes claimable.
    claimed_discover = job_service.claim("worker-b", frozen_now, kinds=["discover"])
    assert claimed_discover.id == discover.id
    job_service.succeed(discover.id, "worker-b")

    claimed_scheduled = job_service.claim("worker-a", frozen_now, kinds=["brief"])
    assert claimed_scheduled.id == scheduled_brief.id


def test_scheduler_skips_enqueuing_duplicate_discover_when_initial_discover_is_active(
    session_factory, job_service, principal, frozen_now
):
    with session_factory() as session:
        source = Source(platform="bilibili", external_id="123", canonical_url="https://space.bilibili.com/123", name="UP")
        session.add(source)
        session.flush()
        subscription = Subscription(user_id=principal.user_id, source_id=source.id, enabled=True)
        session.add(subscription)
        session.commit()
        sub_id = subscription.id
    initial = job_service.enqueue(
        principal,
        "discover",
        f"discover:{sub_id}:initial",
        subscription_id=sub_id,
        payload={"initial": True},
        run_after=frozen_now,
    )

    due = Scheduler(session_factory, job_service=job_service).enqueue_due(frozen_now)

    assert due[0].id == initial.id
    with session_factory() as session:
        assert session.query(Job).filter_by(kind="discover", subscription_id=sub_id).count() == 1



