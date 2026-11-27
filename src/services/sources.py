from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, sessionmaker

from src.adapters.sources.base import DiscoveryItem, SourceAdapter, SourceError, SourceProfile, SourceUnavailableError
from src.adapters.sources.registry import SourceRegistry, UnsupportedSourceError, default_registry
from src.db.base import utcnow
from src.db.models import Content, Job, LibraryItem, Source, Subscription, User
from src.db.session import SessionLocal
from src.jobs.scheduler import Scheduler
from src.jobs.service import JobService, sanitize_error
from src.schemas.auth import Principal
from src.schemas.sources import SourceView


class SourceNotFoundError(LookupError):
    pass


@dataclass()
class DiscoveryResult:
    processable: list[Content] = field(default_factory=list)
    unavailable: dict[str, str] = field(default_factory=dict)
    download_jobs: list[Job] = field(default_factory=list)
    analysis_jobs: list[Job] = field(default_factory=list)


@dataclass()
class ZhihuAnswersImportResult:
    source: Source
    items: list[Content] = field(default_factory=list)
    errors: list[dict[str, str]] = field(default_factory=list)


class SourceService:
    def __init__(
        self,
        session_factory: sessionmaker[Session] = SessionLocal,
        registry: SourceRegistry | None = None,
        job_service: JobService | None = None,
    ):
        self.session_factory = session_factory
        self.registry = registry or default_registry()
        self.job_service = job_service or JobService(session_factory)

    @staticmethod
    def _source_values(profile: SourceProfile) -> dict:
        return {
            "platform": profile.platform,
            "external_id": profile.external_id,
            "canonical_url": profile.canonical_url,
            "name": profile.name,
            "avatar_url": profile.avatar_url,
            "visibility": "public",
            "extra_metadata": profile.metadata,
        }

    def _get_or_create_source(self, session: Session, profile: SourceProfile) -> Source:
        source = session.scalar(
            select(Source).where(
                Source.platform == profile.platform,
                Source.external_id == profile.external_id,
                Source.visibility == "public",
            )
        )
        if source is None:
            source = Source(**self._source_values(profile))
            session.add(source)
            session.flush()
        else:
            source.canonical_url = profile.canonical_url
            source.name = profile.name
            source.avatar_url = profile.avatar_url
        return source

    def subscribe(
        self,
        principal: Principal,
        url: str,
        group_name: str = "默认",
        lookback_days: int = 365,
    ) -> Subscription:
        subscription, _ = self.subscribe_with_job(principal, url, group_name, lookback_days=lookback_days)
        return subscription

    def subscribe_with_job(
        self,
        principal: Principal,
        url: str,
        group_name: str = "默认",
        *,
        lookback_days: int = 365,
    ) -> tuple[Subscription, Job]:
        if lookback_days not in {7, 30, 90, 365}:
            raise ValueError("回溯范围只能是 7、30、90 或 365 天")
        adapter = self.registry.for_url(url)
        profile = adapter.profile(url)
        with self.session_factory() as session:
            source = self._get_or_create_source(session, profile)
            subscription = session.scalar(
                select(Subscription).where(
                    Subscription.user_id == principal.user_id,
                    Subscription.source_id == source.id,
                )
            )
            created = subscription is None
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
            session.commit()
        if created:
            job = self.job_service.enqueue(
                principal,
                "discover",
                f"discover:{subscription.id}:initial",
                subscription_id=subscription.id,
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
                job = self.job_service.enqueue(
                    principal,
                    "discover",
                    f"manual-discover:{subscription.id}:resubscribe:{uuid4().hex}",
                    subscription_id=subscription.id,
                    payload={"initial": False},
                )
        return subscription, job

    def _profile_for_item(self, adapter: SourceAdapter, item: DiscoveryItem) -> SourceProfile:
        metadata = item.metadata
        return SourceProfile(
            platform=adapter.platform,
            external_id=str(metadata.get("channel_id") or f"manual:{adapter.platform}"),
            name=metadata.get("channel") or "未识别博主",
            canonical_url=metadata.get("channel_url") or item.canonical_url,
            avatar_url=metadata.get("channel_avatar_url"),
        )

    def _upsert_content(self, session: Session, source: Source, item: DiscoveryItem, now: datetime) -> Content:
        identity = or_(
            Content.external_id == item.external_id,
            Content.canonical_url == item.canonical_url,
        )
        content = session.scalar(
            select(Content).where(
                Content.platform == source.platform,
                Content.visibility == "public",
                identity,
            )
        )
        is_new = content is None
        article_body = None
        if item.content_type == "article" and (item.availability == "available" or item.paragraphs):
            if not item.paragraphs or any(not isinstance(text, str) or not text.strip() for text in item.paragraphs):
                raise SourceUnavailableError("文章缺少有效的正文段落，未创建分析任务")
            article_body = "\n\n".join(item.paragraphs)
            if not is_new and content.body_text is not None and content.body_text != article_body:
                raise SourceUnavailableError("文章正文已变化；为避免既有观点证据失配，已保留原正文")
        if content is None:
            identity = f"{source.platform}:{item.external_id or item.canonical_url}"
            content = Content(
                source_id=source.id,
                platform=source.platform,
                external_id=item.external_id,
                canonical_url=item.canonical_url,
                imported_at=now,
                content_hash=hashlib.sha256(identity.encode("utf-8")).hexdigest(),
                visibility="public",
            )
            session.add(content)
        temporary_failure = item.metadata.get("detail_error") is True
        if is_new or not temporary_failure:
            content.title = item.title or content.title
            content.content_type = item.content_type
            content.canonical_url = item.canonical_url or content.canonical_url
            if item.published_at is not None or is_new:
                content.published_at = item.published_at
                content.published_at_estimated = item.published_at is None
            if item.duration_ms is not None or is_new:
                content.duration_ms = item.duration_ms
            content.availability = item.availability
            content.availability_reason = item.availability_reason
        metadata = dict(content.extra_metadata or {})
        metadata.update({key: value for key, value in item.metadata.items() if value is not None})
        if article_body is not None:
            content.body_text = article_body
            metadata["paragraphs"] = list(item.paragraphs)
        if not temporary_failure:
            metadata.pop("detail_error", None)
        content.extra_metadata = metadata
        session.flush()
        return content

    @staticmethod
    def _ensure_library_item(session: Session, principal: Principal, content: Content, now: datetime) -> None:
        membership = session.scalar(
            select(LibraryItem).where(
                LibraryItem.user_id == principal.user_id,
                LibraryItem.content_id == content.id,
            )
        )
        if membership is None:
            session.add(LibraryItem(user_id=principal.user_id, content_id=content.id, added_at=now))

    def _store_item(
        self,
        principal: Principal,
        adapter: SourceAdapter,
        source: Source | None,
        item: DiscoveryItem,
        now: datetime,
        *,
        asr_provider: str | None = None,
    ) -> tuple[Content, Job | None]:
        with self.session_factory() as session:
            if source is None:
                profile = self._profile_for_item(adapter, item)
                source = self._get_or_create_source(session, profile)
            else:
                source = session.get(Source, source.id)
            content = self._upsert_content(session, source, item, now)
            self._ensure_library_item(session, principal, content, now)
            session.commit()
        job = None
        if content.availability == "available":
            kind = "analyze" if content.content_type == "article" else "download"
            idempotency_key = f"{kind}:{content.id}"
            payload = {"asr_provider": asr_provider} if kind == "download" and asr_provider is not None else None
            if kind == "download" and asr_provider is not None:
                with self.session_factory() as session:
                    active_download = session.scalar(
                        select(Job)
                        .where(
                            Job.user_id == principal.user_id,
                            Job.content_id == content.id,
                            Job.kind == "download",
                            Job.status.in_(["queued", "running"]),
                        )
                        .order_by(Job.created_at.desc())
                        .limit(1)
                    )
                    existing_default = session.scalar(
                        select(Job).where(
                            Job.user_id == principal.user_id,
                            Job.idempotency_key == idempotency_key,
                        )
                    )
                if active_download is not None:
                    if active_download.payload.get("asr_provider") != asr_provider:
                        with self.session_factory() as session:
                            tracked = session.get(Job, active_download.id)
                            if tracked is not None and tracked.status in {"queued", "running"}:
                                tracked.payload = {**(tracked.payload or {}), "asr_provider": asr_provider}
                                session.commit()
                                active_download = tracked
                    return content, active_download
                if existing_default is not None and existing_default.payload.get("asr_provider") != asr_provider:
                    idempotency_key = f"download:{content.id}:{asr_provider}:{uuid4().hex}"
            job = self.job_service.enqueue(
                principal,
                kind,
                idempotency_key,
                content_id=content.id,
                payload=payload,
            )
        return content, job

    def import_video(
        self,
        principal: Principal,
        url: str,
        *,
        asr_provider: str | None = None,
    ) -> Content:
        adapter = self.registry.for_url(url)
        item = adapter.video(url)
        content, _ = self._store_item(principal, adapter, None, item, utcnow(), asr_provider=asr_provider)
        return content

    def import_article(self, principal: Principal, url: str) -> Content:
        adapter = self.registry.for_url(url)
        article = getattr(adapter, "article", None)
        if not callable(article):
            raise UnsupportedSourceError("该来源不支持单篇文章导入")
        item = article(url)
        content, _ = self._store_item(principal, adapter, None, item, utcnow())
        return content

    def import_zhihu_answers(self, principal: Principal, name: str, limit: int = 20) -> ZhihuAnswersImportResult:
        if not 1 <= limit <= 100:
            raise ValueError("本次知乎回答导入数量必须在 1 到 100 之间")
        adapter = self.registry.for_platform("zhihu")
        resolve_profile = getattr(adapter, "resolve_profile", None)
        if not callable(resolve_profile):
            raise UnsupportedSourceError("当前知乎适配器不支持按昵称导入")
        profile = resolve_profile(name)
        with self.session_factory() as session:
            source = self._get_or_create_source(session, profile)
            session.commit()
        result = ZhihuAnswersImportResult(source=source)
        now = utcnow()
        cursor = None
        seen_cursors = set()
        while len(result.items) + len(result.errors) < limit:
            page = adapter.discover(source, datetime.min.replace(tzinfo=UTC), cursor=cursor)
            for item in page.items:
                if len(result.items) + len(result.errors) >= limit:
                    break
                try:
                    content, _ = self._store_item(principal, adapter, source, item, now)
                    if content.availability != "available":
                        raise SourceUnavailableError(content.availability_reason or "回答当前不可导入")
                except SourceError as error:
                    result.errors.append({"url": item.canonical_url, "error": str(error)})
                else:
                    result.items.append(content)
            next_cursor = page.next_cursor
            if next_cursor is None or next_cursor == cursor or next_cursor in seen_cursors:
                break
            seen_cursors.add(next_cursor)
            cursor = next_cursor
        return result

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
                    content, job = self._store_item(principal, adapter, source, item, now)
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

    def _is_syncable_platform(self, platform: str) -> bool:
        try:
            self.registry.for_platform(platform)
            return True
        except UnsupportedSourceError:
            return False

    @staticmethod
    def _unread_count(session: Session, user_id: UUID, source_id: UUID) -> int:
        unread_count = session.scalar(
            select(func.count(LibraryItem.id))
            .join(Content, Content.id == LibraryItem.content_id)
            .where(
                LibraryItem.user_id == user_id,
                LibraryItem.read_at.is_(None),
                Content.source_id == source_id,
                or_(Content.visibility == "public", Content.owner_user_id == user_id),
            )
        )
        return unread_count or 0

    def _view(self, session: Session, subscription: Subscription, source: Source) -> SourceView:
        unread_count = self._unread_count(session, subscription.user_id, source.id)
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
            unread_count=unread_count,
            last_error=last_error,
            last_synced_at=subscription.last_synced_at,
            subscribed=True,
            syncable=self._is_syncable_platform(source.platform),
        )

    def _imported_source_view(self, session: Session, principal: Principal, source: Source) -> SourceView:
        return SourceView(
            source_id=source.id,
            subscription_id=None,
            platform=source.platform,
            name=source.name,
            alias=None,
            group_name="导入来源",
            enabled=False,
            canonical_url=source.canonical_url,
            unread_count=self._unread_count(session, principal.user_id, source.id),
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
            views = [self._view(session, subscription, source) for subscription, source in rows]
            subscribed_ids = {source.id for _, source in rows}
            imported_query = (
                select(Source)
                .join(Content, Content.source_id == Source.id)
                .join(LibraryItem, LibraryItem.content_id == Content.id)
                .where(
                    LibraryItem.user_id == principal.user_id,
                    or_(Content.visibility == "public", Content.owner_user_id == principal.user_id),
                    or_(Source.visibility == "public", Source.owner_user_id == principal.user_id),
                )
                .distinct()
                .order_by(Source.name)
            )
            if subscribed_ids:
                imported_query = imported_query.where(Source.id.not_in(subscribed_ids))
            imported_sources = session.scalars(imported_query).all()
            views.extend(self._imported_source_view(session, principal, source) for source in imported_sources)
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
            return self._view(session, subscription, source)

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
        if not self._is_syncable_platform(platform):
            raise UnsupportedSourceError(f"来源平台 {platform} 不支持自动同步")
        scheduler = Scheduler(self.session_factory, job_service=self.job_service)
        return scheduler.enqueue_manual(subscription_id, utcnow(), request_id=request_id)
