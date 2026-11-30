from __future__ import annotations

from datetime import datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import and_, case, exists, not_, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased, sessionmaker

from src.core.sanitize import sanitize_error
from src.db.base import utcnow
from src.db.models import Job
from src.db.session import get_default_session_factory
from src.jobs.types import JobLeaseError
from src.schemas.auth import Principal


BACKOFF_MINUTES = (1, 5, 15)
KIND_PRIORITY: dict[str, int] = {
    "brief": 10,
    "analyze": 20,
    "discover": 30,
    "download": 40,
    "transcribe": 50,
}


class JobService:
    def __init__(self, session_factory: sessionmaker[Session] | None = None, lease_seconds: int = 300):
        self.session_factory = session_factory or get_default_session_factory()
        self.lease_seconds = lease_seconds

    def enqueue(
        self,
        principal: Principal,
        kind: str,
        idempotency_key: str,
        *,
        content_id: UUID | None = None,
        subscription_id: UUID | None = None,
        batch_id: UUID | None = None,
        payload: dict | None = None,
        run_after: datetime | None = None,
        session: Session | None = None,
    ) -> Job:
        owns_session = session is None
        db = self.session_factory() if owns_session else session
        try:
            existing = db.scalar(
                select(Job).where(
                    Job.user_id == principal.user_id,
                    Job.idempotency_key == idempotency_key,
                )
            )
            if existing is not None:
                return existing
            job = Job(
                user_id=principal.user_id,
                kind=kind,
                idempotency_key=idempotency_key,
                content_id=content_id,
                subscription_id=subscription_id,
                batch_id=batch_id,
                payload=payload or {},
                run_after=run_after or utcnow(),
            )
            try:
                if owns_session:
                    db.add(job)
                    db.commit()
                else:
                    with db.begin_nested():
                        db.add(job)
                        db.flush()
            except IntegrityError:
                if owns_session:
                    db.rollback()
                return db.scalar(
                    select(Job).where(
                        Job.user_id == principal.user_id,
                        Job.idempotency_key == idempotency_key,
                    )
                )
            return job
        finally:
            if owns_session:
                db.close()

    @staticmethod
    def _claimable(now: datetime):
        other_job = aliased(Job)
        pending_pipeline = exists(
            select(1).where(
                other_job.user_id == Job.user_id,
                other_job.kind.in_(("discover", "download", "transcribe", "analyze")),
                other_job.status.in_(("queued", "running")),
            )
        )
        scheduled_brief_waiting = and_(
            Job.kind == "brief",
            Job.idempotency_key.like("brief:%"),
            Job.created_at > now - timedelta(minutes=30),
            pending_pipeline,
        )
        return and_(
            Job.run_after <= now,
            not_(scheduled_brief_waiting),
            or_(
                Job.status == "queued",
                and_(Job.status == "running", Job.lease_expires_at < now),
            ),
        )

    @staticmethod
    def _priority_order():
        return case(KIND_PRIORITY, value=Job.kind, else_=100)

    def claim(
        self,
        worker_id: UUID | str,
        now: datetime,
        kinds: list[str] | None = None,
        exclude_kinds: set[str] | None = None,
    ) -> Job | None:
        worker_key = str(worker_id)
        while True:
            with self.session_factory() as session:
                filters = [self._claimable(now)]
                if kinds is not None:
                    filters.append(Job.kind.in_(kinds))
                if exclude_kinds is not None:
                    filters.append(Job.kind.not_in(exclude_kinds))
                job_id = session.scalar(
                    select(Job.id)
                    .where(*filters)
                    .order_by(self._priority_order(), Job.run_after, Job.created_at)
                    .limit(1)
                )
                if job_id is None:
                    return None
                result = session.execute(
                    update(Job)
                    .where(Job.id == job_id, *filters)
                    .values(
                        status="running",
                        lease_owner=worker_key,
                        lease_expires_at=now + timedelta(seconds=self.lease_seconds),
                        heartbeat_at=now,
                        attempt=Job.attempt + 1,
                        last_error=None,
                    )
                )
                if result.rowcount != 1:
                    session.rollback()
                    continue
                session.commit()
                return session.get(Job, job_id)

    def heartbeat(self, job_id: UUID, worker_id: UUID | str, now: datetime) -> None:
        with self.session_factory() as session:
            result = session.execute(
                update(Job)
                .where(
                    Job.id == job_id,
                    Job.status == "running",
                    Job.lease_owner == str(worker_id),
                )
                .values(
                    heartbeat_at=now,
                    lease_expires_at=now + timedelta(seconds=self.lease_seconds),
                )
            )
            if result.rowcount != 1:
                session.rollback()
                raise JobLeaseError("Job lease is no longer owned by this worker")
            session.commit()

    def succeed(self, job_id: UUID, worker_id: UUID | str) -> None:
        with self.session_factory() as session:
            result = session.execute(
                update(Job)
                .where(
                    Job.id == job_id,
                    Job.status == "running",
                    Job.lease_owner == str(worker_id),
                )
                .values(status="succeeded", lease_owner=None, lease_expires_at=None, last_error=None)
            )
            if result.rowcount != 1:
                session.rollback()
                raise JobLeaseError("Job cannot be completed without its active lease")
            session.commit()

    def fail(
        self,
        job_id: UUID,
        worker_id: UUID | str,
        error: BaseException | str,
        now: datetime,
    ) -> Job:
        with self.session_factory() as session:
            job = session.scalar(
                select(Job).where(
                    Job.id == job_id,
                    Job.status == "running",
                    Job.lease_owner == str(worker_id),
                )
            )
            if job is None:
                raise JobLeaseError("Job cannot fail without its active lease")
            job.last_failed_at = now
            job.last_error = sanitize_error(error)
            job.lease_owner = None
            job.lease_expires_at = None
            if job.attempt <= len(BACKOFF_MINUTES):
                job.status = "queued"
                job.run_after = now + timedelta(minutes=BACKOFF_MINUTES[job.attempt - 1])
            else:
                job.status = "failed"
            session.commit()
            return job

    def retry(self, principal: Principal, job_id: UUID) -> Job:
        with self.session_factory() as session:
            job = session.scalar(
                select(Job).where(
                    Job.id == job_id,
                    Job.user_id == principal.user_id,
                    Job.status == "failed",
                )
            )
            if job is None:
                raise ValueError("Only a failed job owned by the current user can be retried")
            job.status = "queued"
            job.attempt = 0
            job.run_after = utcnow()
            job.last_error = None
            job.last_failed_at = None
            job.lease_owner = None
            job.lease_expires_at = None
            session.commit()
            return job

    def dismiss(self, principal: Principal, job_id: UUID) -> Job:
        with self.session_factory() as session:
            job = session.scalar(
                select(Job).where(
                    Job.id == job_id,
                    Job.user_id == principal.user_id,
                    Job.status == "failed",
                )
            )
            if job is None:
                raise ValueError("Only a failed job owned by the current user can be dismissed")
            job.status = "cancelled"
            job.lease_owner = None
            job.lease_expires_at = None
            job.last_error = "用户已移除失败任务"
            session.commit()
            return job
