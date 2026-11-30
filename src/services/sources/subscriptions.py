from __future__ import annotations

from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from src.adapters.sources.registry import SourceRegistry, UnsupportedSourceError
from src.db.base import utcnow
from src.db.models import Content, IngestionBatch, Job, LibraryItem, Source, Subscription
from src.jobs.scheduler import Scheduler
from src.jobs.service import JobService
from src.repositories.access import accessible_content_filters
from src.schemas.auth import Principal
from src.schemas.sources import SourceView
from src.services.sources.store import SourceContentStore, SourceNotFoundError


class SubscriptionService:
    """Manages source subscriptions, sidebar source views, and manual sync triggering."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        registry: SourceRegistry,
        job_service: JobService,
        store: SourceContentStore,
    ):
        self.session_factory = session_factory
        self.registry = registry
        self.job_service = job_service
        self.store = store

    def is_syncable_platform(self, platform: str) -> bool:
        try:
            self.registry.for_platform(platform)
            return True
        except UnsupportedSourceError:
            return False

    @staticmethod
    def unread_count(session: Session, user_id: UUID, source_id: UUID) -> int:
        count = session.scalar(
            select(func.count(LibraryItem.id))
            .join(Content, Content.id == LibraryItem.content_id)
            .join(Source, Source.id == Content.source_id)
            .where(
                LibraryItem.read_at.is_(None),
                Content.source_id == source_id,
                *accessible_content_filters(user_id),
            )
        )
        return count or 0

    def subscribe(
        self,
        principal: Principal,
        url: str,
        group_name: str = "默认",
        lookback_days: int = 7,
    ) -> Subscription:
        subscription, _ = self.subscribe_with_job(principal, url, group_name, lookback_days=lookback_days)
        return subscription

    def subscribe_with_job(
        self,
        principal: Principal,
        url: str,
        group_name: str = "默认",
        *,
        lookback_days: int = 7,
    ) -> tuple[Subscription, Job]:
        if lookback_days not in {7, 30, 90, 365}:
            raise ValueError("回溯范围只能是 7、30、90 或 365 天")
        adapter = self.registry.for_url(url)
        profile = adapter.profile(url)
        with self.session_factory() as session:
            source = self.store.get_or_create_source(session, profile)
            subscription = session.scalar(
                select(Subscription).where(
                    Subscription.user_id == principal.user_id,
                    Subscription.source_id == source.id,
                )
            )
            created = subscription is None
            previous_sync_cursor = None if created else dict(subscription.sync_cursor or {})
            if created:
                subscription = Subscription(
                    user_id=principal.user_id,
                    source_id=source.id,
                    group_name=group_name,
                    subscribed_at=utcnow(),
                )
                session.add(subscription)
                cursor_state = {"lookback_days": lookback_days}
            else:
                subscription.group_name = group_name
                subscription.enabled = True
                cursor_state = dict(subscription.sync_cursor or {})
                previous_lookback = int(cursor_state.get("lookback_days") or 365)
                cursor_state["lookback_days"] = lookback_days
                if lookback_days > previous_lookback:
                    cursor_state["last_published_at"] = None
                    cursor_state["next_cursor"] = None
            subscription.sync_cursor = cursor_state
            session.flush()
            batch: IngestionBatch | None = None
            if created:
                batch = IngestionBatch(
                    user_id=principal.user_id,
                    subscription_id=subscription.id,
                    kind="initial",
                    status="running",
                    previous_sync_cursor=None,
                )
                session.add(batch)
                session.flush()
            session.commit()
        if created:
            job = self.job_service.enqueue(
                principal,
                "discover",
                f"discover:{subscription.id}:initial",
                subscription_id=subscription.id,
                batch_id=batch.id if batch is not None else None,
                payload={"initial": True},
            )
        else:
            with self.session_factory() as session:
                active_job = session.scalar(
                    select(Job)
                    .where(
                        Job.user_id == principal.user_id,
                        Job.subscription_id == subscription.id,
                        Job.kind == "discover",
                        Job.status.in_(["queued", "running"]),
                    )
                    .order_by(Job.created_at.desc())
                    .limit(1)
                )
            if active_job is not None:
                job = active_job
            else:
                with self.session_factory() as session:
                    resub_batch = IngestionBatch(
                        user_id=principal.user_id,
                        subscription_id=subscription.id,
                        kind="resubscribe",
                        status="running",
                        previous_sync_cursor=previous_sync_cursor,
                    )
                    session.add(resub_batch)
                    session.commit()
                    resub_batch_id = resub_batch.id
                job = self.job_service.enqueue(
                    principal,
                    "discover",
                    f"manual-discover:{subscription.id}:resubscribe:{uuid4().hex}",
                    subscription_id=subscription.id,
                    batch_id=resub_batch_id,
                    payload={"initial": False},
                )
        return subscription, job

    def build_view(self, session: Session, subscription: Subscription, source: Source) -> SourceView:
        unread = self.unread_count(session, subscription.user_id, source.id)
        failed_job_query = (
            select(Job)
            .where(Job.subscription_id == subscription.id, Job.status == "failed")
            .order_by(Job.updated_at.desc(), Job.created_at.desc())
            .limit(1)
        )
        if subscription.last_synced_at is not None:
            failed_job_query = failed_job_query.where(Job.updated_at > subscription.last_synced_at)
        failed_job = session.scalar(failed_job_query)
        last_error = subscription.last_error or (failed_job.last_error if failed_job else None)
        return SourceView(
            source_id=source.id,
            subscription_id=subscription.id,
            platform=source.platform,
            name=source.name,
            alias=subscription.alias,
            group_name=subscription.group_name,
            enabled=subscription.enabled,
            canonical_url=source.canonical_url,
            unread_count=unread,
            last_error=last_error,
            last_synced_at=subscription.last_synced_at,
            subscribed=True,
            syncable=self.is_syncable_platform(source.platform),
        )

    def build_imported_view(self, session: Session, principal: Principal, source: Source) -> SourceView:
        return SourceView(
            source_id=source.id,
            subscription_id=None,
            platform=source.platform,
            name=source.name,
            alias=None,
            group_name="导入来源",
            enabled=False,
            canonical_url=source.canonical_url,
            unread_count=self.unread_count(session, principal.user_id, source.id),
            last_error=None,
            last_synced_at=None,
            subscribed=False,
            syncable=False,
        )

    def list_sources(self, principal: Principal) -> list[SourceView]:
        with self.session_factory() as session:
            rows = session.execute(
                select(Subscription, Source)
                .join(Source, Source.id == Subscription.source_id)
                .where(Subscription.user_id == principal.user_id)
                .order_by(Subscription.group_name, Source.name)
            ).all()
            views = [self.build_view(session, subscription, source) for subscription, source in rows]
            subscribed_ids = {source.id for _, source in rows}
            imported_query = (
                select(Source)
                .join(Content, Content.source_id == Source.id)
                .join(LibraryItem, LibraryItem.content_id == Content.id)
                .where(*accessible_content_filters(principal.user_id))
                .distinct()
                .order_by(Source.name)
            )
            if subscribed_ids:
                imported_query = imported_query.where(Source.id.not_in(subscribed_ids))
            imported_sources = session.scalars(imported_query).all()
            views.extend(self.build_imported_view(session, principal, source) for source in imported_sources)
            return views

    def update_subscription(
        self,
        principal: Principal,
        subscription_id: UUID,
        *,
        group_name: str | None = None,
        alias: str | None = None,
        enabled: bool | None = None,
    ) -> SourceView:
        with self.session_factory() as session:
            row = session.execute(
                select(Subscription, Source)
                .join(Source, Source.id == Subscription.source_id)
                .where(
                    Subscription.id == subscription_id,
                    Subscription.user_id == principal.user_id,
                )
            ).one_or_none()
            if row is None:
                raise SourceNotFoundError("订阅不存在")
            subscription, source = row
            if group_name is not None:
                subscription.group_name = group_name
            if alias is not None:
                subscription.alias = alias or None
            if enabled is not None:
                subscription.enabled = enabled
            session.commit()
            return self.build_view(session, subscription, source)

    def sync_subscription(
        self,
        principal: Principal,
        subscription_id: UUID,
        *,
        request_id: str | None = None,
    ) -> Job:
        with self.session_factory() as session:
            row = session.execute(
                select(Subscription.id, Source.platform)
                .join(Source, Source.id == Subscription.source_id)
                .where(
                    Subscription.id == subscription_id,
                    Subscription.user_id == principal.user_id,
                )
            ).one_or_none()
        if row is None:
            raise SourceNotFoundError("订阅不存在")
        _, platform = row
        if not self.is_syncable_platform(platform):
            raise UnsupportedSourceError(f"来源平台 {platform} 不支持自动同步")
        scheduler = Scheduler(self.session_factory, job_service=self.job_service)
        return scheduler.enqueue_manual(subscription_id, utcnow(), request_id=request_id)
