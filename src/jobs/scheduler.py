from __future__ import annotations

from datetime import datetime, timedelta
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from src.db.models import Job, Subscription, User
from src.db.session import get_default_session_factory
from src.jobs.service import JobService
from src.schemas.auth import Principal


class Scheduler:
    def __init__(
        self,
        session_factory: sessionmaker[Session] | None = None,
        *,
        job_service: JobService | None = None,
        timezone_name: str = "Asia/Shanghai",
        hour: int = 7,
        minute: int = 0,
    ):
        self.session_factory = session_factory or get_default_session_factory()
        self.job_service = job_service or JobService(self.session_factory)
        self.timezone = ZoneInfo(timezone_name)
        self.hour = hour
        self.minute = minute

    def enqueue_due(self, now: datetime) -> list[Job]:
        local_now = now.astimezone(self.timezone)
        if (local_now.hour, local_now.minute) < (self.hour, self.minute):
            return []
        with self.session_factory() as session:
            rows = session.execute(
                select(Subscription, User)
                .join(User, User.id == Subscription.user_id)
                .where(Subscription.enabled.is_(True))
            ).all()
        jobs = []
        with self.session_factory() as session:
            active_discover_by_sub = {
                job.subscription_id: job
                for job in session.scalars(
                    select(Job).where(
                        Job.kind == "discover",
                        Job.status.in_(("queued", "running")),
                        Job.subscription_id.is_not(None),
                    )
                ).all()
            }
        for subscription, user in rows:
            active_discover = active_discover_by_sub.get(subscription.id)
            if active_discover is not None:
                jobs.append(active_discover)
                continue
            principal = Principal(user_id=user.id, display_name=user.display_name)
            jobs.append(
                self.job_service.enqueue(
                    principal,
                    "discover",
                    f"discover:{subscription.id}:{local_now.date().isoformat()}",
                    subscription_id=subscription.id,
                    payload={"scheduled_date": local_now.date().isoformat()},
                    run_after=now,
                )
            )
        for user in {user.id: user for _, user in rows}.values():
            principal = Principal(user_id=user.id, display_name=user.display_name)
            jobs.append(
                self.job_service.enqueue(
                    principal,
                    "brief",
                    f"brief:{user.id}:{local_now.date().isoformat()}",
                    payload={"brief_date": local_now.date().isoformat()},
                    run_after=now + timedelta(minutes=2),
                )
            )
        return jobs

    def enqueue_manual(
        self,
        subscription_id: UUID,
        now: datetime,
        *,
        request_id: str | None = None,
    ) -> Job:
        with self.session_factory() as session:
            row = session.execute(
                select(Subscription, User)
                .join(User, User.id == Subscription.user_id)
                .where(Subscription.id == subscription_id)
            ).one_or_none()
            if row is None:
                raise ValueError("Subscription not found")
            subscription, user = row
        request_key = request_id or uuid4().hex
        return self.job_service.enqueue(
            Principal(user_id=user.id, display_name=user.display_name),
            "discover",
            f"manual-discover:{subscription.id}:{request_key}",
            subscription_id=subscription.id,
            payload={"manual": True},
            run_after=now,
        )
