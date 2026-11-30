from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, sessionmaker

from src.adapters.sources.base import DiscoveryItem
from src.adapters.sources.registry import SourceRegistry, UnsupportedSourceError
from src.config import get_settings
from src.core.errors import DomainValidationError
from src.core.sanitize import sanitize_error
from src.db.base import utcnow
from src.db.models import Analysis, Content, IngestionBatch, LibraryItem, Source, Subscription, User
from src.schemas.auth import Principal
from src.schemas.sources import RangeAnalyzeResponse, RangeCandidateItem, RangePreviewResponse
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

    def _batch_stopped(self, batch_id: UUID | None) -> bool:
        if batch_id is None:
            return False
        with self.session_factory() as session:
            status = session.scalar(select(IngestionBatch.status).where(IngestionBatch.id == batch_id))
            return status in {"stopped", "rolled_back"}

    def discover_subscription(
        self,
        subscription_id: UUID,
        now: datetime,
        *,
        batch_id: UUID | None = None,
    ) -> DiscoveryResult:
        if self._batch_stopped(batch_id):
            return DiscoveryResult()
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
                if self._batch_stopped(batch_id):
                    return result
                page = adapter.discover(source, since, cursor=cursor)
                for item in page.items:
                    if self._batch_stopped(batch_id):
                        return result
                    if item.published_at is not None and item.published_at < since:
                        continue
                    if item.published_at is None and item.availability == "available":
                        item.availability = "unknown_date"
                        item.availability_reason = f"缺少精确发布时间，不能安全应用 {lookback_days} 天边界"
                    content, job = self.store.store_item(principal, adapter, source, item, now, batch_id=batch_id)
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

        if self._batch_stopped(batch_id):
            return result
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

    @staticmethod
    def _range_bounds(
        start_date: date,
        end_date: date,
        timezone_name: str | None = None,
    ) -> tuple[datetime, datetime]:
        if start_date > end_date:
            raise DomainValidationError("开始日期不能晚于结束日期")
        tz = ZoneInfo(timezone_name or get_settings().timezone)
        start_utc = datetime.combine(start_date, time.min, tz).astimezone(UTC)
        end_utc = datetime.combine(end_date + timedelta(days=1), time.min, tz).astimezone(UTC)
        return start_utc, end_utc

    def _collect_range_items(
        self,
        source: Source,
        start_utc: datetime,
        end_utc: datetime,
        *,
        limit: int = 60,
    ) -> list[DiscoveryItem]:
        adapter = self.registry.for_platform(source.platform)
        collected: list[DiscoveryItem] = []
        seen_ids: set[str] = set()
        cursor: str | None = None
        seen_cursors: set[str] = set()
        max_pages = 10
        pages_fetched = 0
        while len(collected) < limit and pages_fetched < max_pages:
            page = adapter.discover(source, start_utc, cursor=cursor)
            pages_fetched += 1
            for item in page.items:
                if item.published_at is None:
                    continue
                pub = (
                    item.published_at.replace(tzinfo=UTC)
                    if item.published_at.tzinfo is None
                    else item.published_at.astimezone(UTC)
                )
                if pub >= end_utc or pub < start_utc:
                    continue
                dedupe_key = item.external_id or item.canonical_url
                if dedupe_key in seen_ids:
                    continue
                seen_ids.add(dedupe_key)
                collected.append(item)
                if len(collected) >= limit:
                    break
            next_cursor = page.next_cursor
            if next_cursor is None or next_cursor == cursor or next_cursor in seen_cursors:
                break
            seen_cursors.add(next_cursor)
            cursor = next_cursor
        return collected

    def _resolve_source_for_range(
        self,
        principal: Principal,
        source_id: UUID,
    ) -> tuple[Source, Subscription | None]:
        with self.session_factory() as session:
            source = session.scalar(
                select(Source).where(
                    Source.id == source_id,
                    or_(Source.visibility == "public", Source.owner_user_id == principal.user_id),
                )
            )
            if source is None:
                raise SourceNotFoundError("来源不存在")
            subscription = session.scalar(
                select(Subscription).where(
                    Subscription.user_id == principal.user_id,
                    Subscription.source_id == source.id,
                )
            )
        # Validate platform supports discovery.
        self.registry.for_platform(source.platform)
        return source, subscription

    def preview_range(
        self,
        principal: Principal,
        source_id: UUID,
        start_date: date,
        end_date: date,
        *,
        limit: int = 60,
        timezone_name: str | None = None,
    ) -> RangePreviewResponse:
        start_utc, end_utc = self._range_bounds(start_date, end_date, timezone_name)
        source, _ = self._resolve_source_for_range(principal, source_id)
        items = self._collect_range_items(source, start_utc, end_utc, limit=limit)
        external_ids = [item.external_id for item in items if item.external_id]
        urls = [item.canonical_url for item in items if item.canonical_url]
        in_library_keys: set[str] = set()
        analyzed_keys: set[str] = set()
        if items:
            with self.session_factory() as session:
                conditions = []
                if external_ids:
                    conditions.append(Content.external_id.in_(external_ids))
                if urls:
                    conditions.append(Content.canonical_url.in_(urls))
                if conditions:
                    existing_contents = session.scalars(
                        select(Content)
                        .join(LibraryItem, LibraryItem.content_id == Content.id)
                        .where(
                            Content.platform == source.platform,
                            LibraryItem.user_id == principal.user_id,
                            LibraryItem.deleted_at.is_(None),
                            or_(*conditions),
                        )
                    ).all()
                    content_ids = [c.id for c in existing_contents]
                    analyzed_ids = (
                        set(
                            session.scalars(
                                select(Analysis.content_id).where(
                                    Analysis.user_id == principal.user_id,
                                    Analysis.content_id.in_(content_ids),
                                )
                            ).all()
                        )
                        if content_ids
                        else set()
                    )
                    for c in existing_contents:
                        if c.external_id:
                            in_library_keys.add(c.external_id)
                            if c.id in analyzed_ids:
                                analyzed_keys.add(c.external_id)
                        if c.canonical_url:
                            in_library_keys.add(c.canonical_url)
                            if c.id in analyzed_ids:
                                analyzed_keys.add(c.canonical_url)
        candidates = [
            RangeCandidateItem(
                external_id=item.external_id,
                canonical_url=item.canonical_url,
                title=item.title,
                published_at=item.published_at,
                duration_ms=item.duration_ms,
                content_type=item.content_type,
                availability=item.availability,
                already_in_library=(item.external_id in in_library_keys or item.canonical_url in in_library_keys),
                already_analyzed=(item.external_id in analyzed_keys or item.canonical_url in analyzed_keys),
            )
            for item in items
        ]
        total_duration = sum(item.duration_ms or 0 for item in candidates)
        return RangePreviewResponse(
            source_id=source.id,
            start_date=start_date,
            end_date=end_date,
            items=candidates,
            total_duration_ms=total_duration,
        )

    def analyze_range(
        self,
        principal: Principal,
        source_id: UUID,
        start_date: date,
        end_date: date,
        *,
        selected_urls: list[str] | None = None,
        asr_provider: str | None = None,
        timezone_name: str | None = None,
    ) -> RangeAnalyzeResponse:
        start_utc, end_utc = self._range_bounds(start_date, end_date, timezone_name)
        source, subscription = self._resolve_source_for_range(principal, source_id)
        adapter = self.registry.for_platform(source.platform)
        items = self._collect_range_items(source, start_utc, end_utc, limit=100)
        selected_set = {url.strip() for url in selected_urls if url.strip()} if selected_urls is not None else None
        if selected_set is not None:
            targets = [item for item in items if item.canonical_url in selected_set or item.external_id in selected_set]
        else:
            targets = list(items)

        now = utcnow()
        with self.session_factory() as session:
            batch = IngestionBatch(
                user_id=principal.user_id,
                subscription_id=subscription.id if subscription is not None else None,
                kind="range",
                status="running",
                range_start=start_utc,
                range_end=end_utc,
                previous_sync_cursor=None,
            )
            session.add(batch)
            session.commit()
            batch_id = batch.id

        queued = 0
        skipped = 0
        for item in targets:
            if item.availability != "available":
                skipped += 1
                continue
            _, job = self.store.store_item(
                principal,
                adapter,
                source,
                item,
                now,
                asr_provider=asr_provider,
                restore_deleted=True,
                batch_id=batch_id,
            )
            if job is not None:
                queued += 1
            else:
                skipped += 1

        if queued == 0:
            with self.session_factory() as session:
                batch = session.get(IngestionBatch, batch_id)
                if batch is not None:
                    batch.status = "completed"
                    batch.finished_at = utcnow()
                    session.commit()

        return RangeAnalyzeResponse(batch_id=batch_id, queued_count=queued, skipped_count=skipped)
