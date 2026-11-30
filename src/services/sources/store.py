from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, sessionmaker

from src.adapters.sources.base import DiscoveryItem, SourceAdapter, SourceProfile, SourceUnavailableError
from src.core.errors import NotFoundError
from src.db.models import Content, Job, LibraryItem, Source
from src.jobs.service import JobService
from src.schemas.auth import Principal


class SourceNotFoundError(NotFoundError):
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


class SourceContentStore:
    """Persists public sources, contents, library memberships, and ingestion jobs."""

    def __init__(self, session_factory: sessionmaker[Session], job_service: JobService):
        self.session_factory = session_factory
        self.job_service = job_service

    @staticmethod
    def source_values(profile: SourceProfile) -> dict:
        return {
            "platform": profile.platform,
            "external_id": profile.external_id,
            "canonical_url": profile.canonical_url,
            "name": profile.name,
            "avatar_url": profile.avatar_url,
            "visibility": "public",
            "extra_metadata": profile.metadata,
        }

    def get_or_create_source(self, session: Session, profile: SourceProfile) -> Source:
        source = session.scalar(
            select(Source).where(
                Source.platform == profile.platform,
                Source.external_id == profile.external_id,
                Source.visibility == "public",
            )
        )
        if source is None:
            source = Source(**self.source_values(profile))
            session.add(source)
            session.flush()
        else:
            source.canonical_url = profile.canonical_url
            source.name = profile.name
            source.avatar_url = profile.avatar_url
        return source

    @staticmethod
    def profile_for_item(adapter: SourceAdapter, item: DiscoveryItem) -> SourceProfile:
        metadata = item.metadata
        return SourceProfile(
            platform=adapter.platform,
            external_id=str(metadata.get("channel_id") or f"manual:{adapter.platform}"),
            name=metadata.get("channel") or "未识别博主",
            canonical_url=metadata.get("channel_url") or item.canonical_url,
            avatar_url=metadata.get("channel_avatar_url"),
        )

    @staticmethod
    def upsert_content(session: Session, source: Source, item: DiscoveryItem, now: datetime) -> Content:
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
            raw_identity = f"{source.platform}:{item.external_id or item.canonical_url}"
            content = Content(
                source_id=source.id,
                platform=source.platform,
                external_id=item.external_id,
                canonical_url=item.canonical_url,
                imported_at=now,
                content_hash=hashlib.sha256(raw_identity.encode("utf-8")).hexdigest(),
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
    def ensure_library_item(
        session: Session,
        principal: Principal,
        content: Content,
        now: datetime,
        *,
        restore_deleted: bool = False,
        batch_id: UUID | None = None,
    ) -> tuple[LibraryItem, bool]:
        membership = session.scalar(
            select(LibraryItem).where(
                LibraryItem.user_id == principal.user_id,
                LibraryItem.content_id == content.id,
            )
        )
        if membership is None:
            membership = LibraryItem(
                user_id=principal.user_id,
                content_id=content.id,
                batch_id=batch_id,
                added_at=now,
            )
            session.add(membership)
            return membership, False
        if membership.deleted_at is not None:
            if not restore_deleted:
                return membership, True
            membership.deleted_at = None
            membership.added_at = now
            membership.read_at = None
            if batch_id is not None:
                membership.batch_id = batch_id
        return membership, False

    def store_item(
        self,
        principal: Principal,
        adapter: SourceAdapter,
        source: Source | None,
        item: DiscoveryItem,
        now: datetime,
        *,
        asr_provider: str | None = None,
        restore_deleted: bool = False,
        batch_id: UUID | None = None,
    ) -> tuple[Content, Job | None]:
        with self.session_factory() as session:
            if source is None:
                profile = self.profile_for_item(adapter, item)
                source = self.get_or_create_source(session, profile)
            else:
                source = session.get(Source, source.id)
                resolved_name = item.metadata.get("channel")
                if source is not None and resolved_name and source.name == source.external_id:
                    source.name = str(resolved_name)
                if source is not None and item.metadata.get("channel_avatar_url") and not source.avatar_url:
                    source.avatar_url = item.metadata["channel_avatar_url"]
            content = self.upsert_content(session, source, item, now)
            _, skipped_deleted = self.ensure_library_item(
                session,
                principal,
                content,
                now,
                restore_deleted=restore_deleted,
                batch_id=batch_id,
            )
            session.commit()
        if skipped_deleted:
            return content, None
        job = None
        if content.availability == "available":
            kind = "analyze" if content.content_type == "article" else "download"
            idempotency_key = f"{kind}:{content.id}"
            payload = {"asr_provider": asr_provider} if kind == "download" and asr_provider is not None else None
            with self.session_factory() as session:
                existing_default = session.scalar(
                    select(Job).where(
                        Job.user_id == principal.user_id,
                        Job.idempotency_key == idempotency_key,
                    )
                )
            if restore_deleted and existing_default is not None and existing_default.status in {"cancelled", "succeeded", "failed"}:
                idempotency_key = f"{kind}:{content.id}:restore:{uuid4().hex}"
            elif kind == "download" and asr_provider is not None:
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
            elif existing_default is not None and existing_default.status == "cancelled":
                idempotency_key = f"{kind}:{content.id}:{uuid4().hex}"
            job = self.job_service.enqueue(
                principal,
                kind,
                idempotency_key,
                content_id=content.id,
                batch_id=batch_id,
                payload=payload,
            )
        return content, job
