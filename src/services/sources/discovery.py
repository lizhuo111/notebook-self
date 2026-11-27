from __future__ import annotations

from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from src.adapters.sources.registry import SourceRegistry
from src.core.sanitize import sanitize_error
from src.db.models import Source, Subscription, User
from src.schemas.auth import Principal
from src.services.sources.store import DiscoveryResult, SourceContentStore, SourceNotFoundError


class DiscoveryService:
    """Runs bounded lookback and incremental discovery for an active subscription."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        registry: SourceRegistry,
        store: SourceContentStore,
    ):
        self.session_factory = session_factory
        self.registry = registry
        self.store = store

    def discover_subscription(self, subscription_id: UUID, now: datetime) -> DiscoveryResult:
        with self.session_factory() as session:
            row = session.execute(
                select(Subscription, Source, User)
                .join(Source, Source.id == Subscription.source_id)
                .join(User, User.id == Subscription.user_id)
                .where(Subscription.id == subscription_id)
            ).one_or_none()
            if row is None:
                raise SourceNotFoundError("订阅不存在")
            subscription, source, user = row
            adapter = self.registry.for_platform(source.platform)
            sync_state = subscription.sync_cursor or {}
            last_published_at = (
                datetime.fromisoformat(sync_state["last_published_at"])
                if sync_state.get("last_published_at")
                else None
            )
            lookback_days = sync_state.get("lookback_days", 365)
            since = subscription.subscribed_at - timedelta(days=lookback_days)
            if last_published_at is not None:
                since = max(since, last_published_at)
            cursor = sync_state.get("next_cursor")
            principal = Principal(user_id=user.id, display_name=user.display_name)

        result = DiscoveryResult()
        seen_cursors = set()
        latest_published_at = last_published_at
        earliest_retryable_at: datetime | None = None
        retry_window_floor = now - timedelta(days=min(lookback_days, 7))
        try:
            while True:
                page = adapter.discover(source, since, cursor=cursor)
                for item in page.items:
                    if item.published_at is not None and item.published_at < since:
                        continue
                    if item.published_at is None and item.availability == "available":
                        item.availability = "unknown_date"
                        item.availability_reason = f"缺少精确发布时间，不能安全应用 {lookback_days} 天边界"
                    content, job = self.store.store_item(principal, adapter, source, item, now)
                    if job is not None:
                        result.processable.append(content)
                        target_jobs = result.analysis_jobs if content.content_type == "article" else result.download_jobs
                        target_jobs.append(job)
                        if content.published_at is not None and content.published_at <= now:
                            latest_published_at = max(
                                (value for value in (latest_published_at, content.published_at) if value is not None),
                                default=None,
                            )
                    else:
                        result.unavailable[item.external_id] = item.availability
                        is_retryable_state = item.availability == "live" or item.metadata.get("detail_error") is True
                        if (
                            is_retryable_state
                            and item.published_at is not None
                            and retry_window_floor <= item.published_at <= now
                        ):
                            earliest_retryable_at = min(
                                (value for value in (earliest_retryable_at, item.published_at) if value is not None),
                                default=None,
                            )
                next_cursor = page.next_cursor
                if next_cursor is None or next_cursor == cursor or next_cursor in seen_cursors:
                    cursor = next_cursor
                    break
                seen_cursors.add(next_cursor)
                cursor = next_cursor
        except Exception as error:
            with self.session_factory() as session:
                subscription = session.get(Subscription, subscription_id)
                subscription.last_error = sanitize_error(error)
                session.commit()
            raise

        effective_last_published_at = latest_published_at
        if effective_last_published_at is not None and earliest_retryable_at is not None:
            effective_last_published_at = min(effective_last_published_at, earliest_retryable_at)
        with self.session_factory() as session:
            subscription = session.get(Subscription, subscription_id)
            subscription.sync_cursor = {
                "next_cursor": cursor,
                "last_published_at": effective_last_published_at.isoformat() if effective_last_published_at else None,
                "lookback_days": lookback_days,
            }
            subscription.last_synced_at = now
            subscription.last_error = None
            session.commit()
        return result
