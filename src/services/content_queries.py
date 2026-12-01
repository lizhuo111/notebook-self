from __future__ import annotations

import base64
import binascii
import json
from datetime import datetime
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy import and_, case, delete, func, or_, select, update
from sqlalchemy.orm import Session, sessionmaker

from src.core.errors import NotFoundError
from src.db.base import utcnow
from src.db.models import (
    Analysis,
    Content,
    Evidence,
    IngestionBatch,
    Job,
    LibraryItem,
    Source,
    Subscription,
    Transcript,
    TranscriptSegment,
    Viewpoint,
    ViewpointTopic,
)
from src.db.session import get_default_session_factory
from src.jobs.progress import JobProgressTracker, default_progress_tracker
from src.jobs.service import JobService
from src.repositories.access import (
    accessible_content_filters,
    accessible_source_filter,
    batch_evidence_by_viewpoint,
)
from src.schemas.auth import Principal
from src.schemas.contents import (
    AnalysisView,
    ContentDetail,
    ContentFilters,
    ContentListItem,
    ContentPage,
    JobStatus,
    JobView,
    QueueItemView,
    QueueStageSummary,
    QueueSummaryView,
    QueueTaskView,
    TranscriptSegmentView,
    TranscriptView,
)
from src.schemas.viewpoints import ViewpointView
from src.services.analysis import EditedAnalysisError
from src.services.brief_state import invalidate_for_content
from src.services.viewpoints import ViewpointService


STAGE_DISPLAY_ORDER = ("discover", "download", "transcribe", "analyze", "classify_topics", "backfill_topic", "brief")
RUNNING_STAGE_LABELS = {
    "discover": "正在获取视频列表",
    "download": "正在下载",
    "transcribe": "正在转录",
    "analyze": "正在总结",
    "classify_topics": "正在归类议题",
    "backfill_topic": "正在回扫历史观点",
    "brief": "正在生成简报",
}
QUEUED_STAGE_LABELS = {
    "discover": "等待获取列表",
    "download": "等待下载",
    "transcribe": "等待转录",
    "analyze": "等待总结",
    "classify_topics": "等待归类议题",
    "backfill_topic": "等待回扫历史",
    "brief": "等待生成简报",
}
FAILED_STAGE_LABELS = {
    "discover": "获取列表失败",
    "download": "下载失败",
    "transcribe": "转录失败",
    "analyze": "总结失败",
    "classify_topics": "议题归类失败",
    "backfill_topic": "历史回扫失败",
    "brief": "生成简报失败",
}
FALLBACK_TASK_TITLES = {
    "discover": "同步博主最新内容",
    "download": "下载视频音频",
    "transcribe": "语音转录",
    "analyze": "观点总结",
    "classify_topics": "议题自动归类",
    "backfill_topic": "议题历史回扫",
    "brief": "每日简报",
}


class ContentNotFoundError(NotFoundError):
    pass


class CursorPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    published_at: datetime | None
    id: UUID


class ContentQueryService:
    def __init__(
        self,
        session_factory: sessionmaker[Session] | None = None,
        job_service: JobService | None = None,
        viewpoint_service: ViewpointService | None = None,
        *,
        progress_tracker: JobProgressTracker | None = None,
    ):
        self.session_factory = session_factory or get_default_session_factory()
        self.job_service = job_service or JobService(self.session_factory)
        self.viewpoint_service = viewpoint_service or ViewpointService(self.session_factory)
        self.progress_tracker = progress_tracker or default_progress_tracker

    @staticmethod
    def _base(principal: Principal):
        return (
            select(Content, LibraryItem, Source)
            .join(LibraryItem, LibraryItem.content_id == Content.id)
            .join(Source, Source.id == Content.source_id)
            .where(*accessible_content_filters(principal.user_id))
        )

    @staticmethod
    def _decode_cursor(cursor: str) -> CursorPayload:
        try:
            padding = "=" * (-len(cursor) % 4)
            raw = base64.b64decode(cursor + padding, altchars=b"-_", validate=True)
            return CursorPayload.model_validate_json(raw)
        except (ValueError, TypeError, binascii.Error, json.JSONDecodeError, ValidationError) as error:
            raise ValueError("分页游标无效") from error

    @staticmethod
    def _encode_cursor(content: Content) -> str:
        payload = CursorPayload(published_at=content.published_at, id=content.id)
        return base64.urlsafe_b64encode(payload.model_dump_json().encode("utf-8")).decode("ascii").rstrip("=")

    @staticmethod
    def _search_filter(search: str, user_id: UUID):
        escaped = search.strip().lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped}%"
        return or_(
            Content.title.ilike(pattern, escape="\\"),
            Content.body_text.ilike(pattern, escape="\\"),
            select(Analysis)
            .where(
                Analysis.content_id == Content.id,
                Analysis.user_id == user_id,
                Analysis.summary.ilike(pattern, escape="\\"),
            )
            .exists(),
            select(Viewpoint)
            .where(
                Viewpoint.content_id == Content.id,
                Viewpoint.user_id == user_id,
                Viewpoint.statement.ilike(pattern, escape="\\"),
            )
            .exists(),
            select(Transcript)
            .where(Transcript.content_id == Content.id, Transcript.text.ilike(pattern, escape="\\"))
            .exists(),
        )

    def _batch_topic_ids_by_viewpoint(
        self,
        session: Session,
        user_id: UUID,
        viewpoint_ids: list[UUID],
    ) -> dict[UUID, list[UUID]]:
        if not viewpoint_ids:
            return {}
        rows = session.execute(
            select(ViewpointTopic.viewpoint_id, ViewpointTopic.topic_id)
            .where(
                ViewpointTopic.user_id == user_id,
                ViewpointTopic.viewpoint_id.in_(viewpoint_ids),
                ViewpointTopic.excluded.is_(False),
            )
            .order_by(ViewpointTopic.created_at, ViewpointTopic.id)
        ).all()
        mapping: dict[UUID, list[UUID]] = {}
        for viewpoint_id, topic_id in rows:
            mapping.setdefault(viewpoint_id, []).append(topic_id)
        return mapping

    def _batch_active_jobs_by_content(
        self,
        session: Session,
        user_id: UUID,
        content_ids: list[UUID],
    ) -> dict[UUID, tuple[str, int | None]]:
        if not content_ids:
            return {}
        jobs = session.scalars(
            select(Job)
            .where(
                Job.user_id == user_id,
                Job.content_id.in_(content_ids),
                Job.status.in_(("running", "queued")),
            )
            .order_by(case((Job.status == "running", 0), else_=1), Job.created_at.asc())
        ).all()
        result: dict[UUID, tuple[str, int | None]] = {}
        for job in jobs:
            if job.content_id is None or job.content_id in result:
                continue
            snapshot = self.progress_tracker.get(job.id) if job.status == "running" else None
            if job.status == "running":
                stage = snapshot.label if snapshot and snapshot.label else RUNNING_STAGE_LABELS.get(job.kind, "正在处理")
                percent = snapshot.percent if snapshot else None
            else:
                stage = QUEUED_STAGE_LABELS.get(job.kind, "等待处理")
                percent = None
            result[job.content_id] = (stage, percent)
        return result

    def _list_item(
        self,
        session: Session,
        content: Content,
        membership: LibraryItem,
        source: Source,
        analysis: Analysis | None,
        viewpoints: list[Viewpoint] | None = None,
        evidence_by_viewpoint: dict[UUID, list[Evidence]] | None = None,
        topic_ids_by_viewpoint: dict[UUID, list[UUID]] | None = None,
        active_job: tuple[str, int | None] | None = None,
    ) -> ContentListItem:
        if viewpoints is None:
            viewpoints = session.scalars(
                select(Viewpoint)
                .where(Viewpoint.user_id == membership.user_id, Viewpoint.content_id == content.id)
                .order_by(Viewpoint.position)
            ).all()
        if evidence_by_viewpoint is None:
            evidence_by_viewpoint = batch_evidence_by_viewpoint(session, (viewpoint.id for viewpoint in viewpoints))
        if topic_ids_by_viewpoint is None:
            topic_ids_by_viewpoint = self._batch_topic_ids_by_viewpoint(
                session,
                membership.user_id,
                [viewpoint.id for viewpoint in viewpoints],
            )
        if active_job is None:
            active_job = self._batch_active_jobs_by_content(
                session,
                membership.user_id,
                [content.id],
            ).get(content.id)
        seen_topics: list[UUID] = []
        seen_topic_set: set[UUID] = set()
        for viewpoint in viewpoints:
            for tid in topic_ids_by_viewpoint.get(viewpoint.id, []):
                if tid not in seen_topic_set:
                    seen_topic_set.add(tid)
                    seen_topics.append(tid)
        return ContentListItem(
            id=content.id,
            source_id=source.id,
            source_name=source.name,
            platform=content.platform,
            title=content.title,
            content_type=content.content_type,
            published_at=content.published_at,
            published_at_estimated=content.published_at_estimated,
            canonical_url=content.canonical_url,
            availability=content.availability,
            availability_reason=content.availability_reason,
            summary=analysis.summary if analysis else None,
            core_takeaway=analysis.core_takeaway if analysis else None,
            topic_ids=seen_topics,
            active_job_stage=(active_job[0] or None) if active_job else None,
            active_job_progress=active_job[1] if active_job else None,
            viewpoints=[
                self.viewpoint_service._serialize(
                    session,
                    viewpoint,
                    evidence_by_viewpoint.get(viewpoint.id, []),
                    topic_ids_by_viewpoint.get(viewpoint.id, []),
                )
                for viewpoint in viewpoints
            ],
            unread=membership.read_at is None,
            added_at=membership.added_at,
            read_at=membership.read_at,
        )

    def list(
        self,
        principal: Principal,
        filters: ContentFilters,
        cursor: str | None = None,
        limit: int = 50,
    ) -> ContentPage:
        if not 1 <= limit <= 100:
            raise ValueError("每页数量必须在 1 到 100 之间")
        statement = self._base(principal)
        if filters.source_id is not None:
            statement = statement.where(Content.source_id == filters.source_id)
        if filters.unread_only:
            statement = statement.where(LibraryItem.read_at.is_(None))
        if filters.content_type is not None:
            statement = statement.where(Content.content_type == filters.content_type)
        if filters.search and filters.search.strip():
            statement = statement.where(self._search_filter(filters.search, principal.user_id))
        if cursor is not None:
            position = self._decode_cursor(cursor)
            if position.published_at is None:
                statement = statement.where(Content.published_at.is_(None), Content.id < position.id)
            else:
                statement = statement.where(
                    or_(
                        Content.published_at.is_(None),
                        Content.published_at < position.published_at,
                        and_(Content.published_at == position.published_at, Content.id < position.id),
                    )
                )
        statement = statement.order_by(Content.published_at.desc().nulls_last(), Content.id.desc()).limit(limit + 1)
        with self.session_factory() as session:
            rows = session.execute(statement).all()
            has_more = len(rows) > limit
            rows = rows[:limit]
            content_ids = [content.id for content, _, _ in rows]
            analyses = session.scalars(
                select(Analysis).where(Analysis.user_id == principal.user_id, Analysis.content_id.in_(content_ids))
            ).all() if content_ids else []
            viewpoints = session.scalars(
                select(Viewpoint)
                .where(Viewpoint.user_id == principal.user_id, Viewpoint.content_id.in_(content_ids))
                .order_by(Viewpoint.content_id, Viewpoint.position)
            ).all() if content_ids else []
            analysis_by_content = {analysis.content_id: analysis for analysis in analyses}
            viewpoints_by_content: dict[UUID, list[Viewpoint]] = {}
            for viewpoint in viewpoints:
                viewpoints_by_content.setdefault(viewpoint.content_id, []).append(viewpoint)
            evidence_by_viewpoint = batch_evidence_by_viewpoint(session, (viewpoint.id for viewpoint in viewpoints))
            topic_ids_by_viewpoint = self._batch_topic_ids_by_viewpoint(
                session,
                principal.user_id,
                [viewpoint.id for viewpoint in viewpoints],
            )
            active_jobs_by_content = self._batch_active_jobs_by_content(
                session,
                principal.user_id,
                content_ids,
            )
            items = [
                self._list_item(
                    session,
                    content,
                    membership,
                    source,
                    analysis_by_content.get(content.id),
                    viewpoints_by_content.get(content.id, []),
                    evidence_by_viewpoint,
                    topic_ids_by_viewpoint,
                    active_jobs_by_content.get(content.id) or ("", None),
                )
                for content, membership, source in rows
            ]
            next_cursor = self._encode_cursor(rows[-1][0]) if has_more and rows else None
            return ContentPage(items=items, next_cursor=next_cursor)

    def _row(self, session: Session, principal: Principal, content_id: UUID):
        row = session.execute(self._base(principal).where(Content.id == content_id)).one_or_none()
        if row is None:
            raise ContentNotFoundError("内容不存在")
        return row

    def get_detail(self, principal: Principal, content_id: UUID) -> ContentDetail:
        with self.session_factory() as session:
            content, membership, source = self._row(session, principal, content_id)
            analysis = session.scalar(
                select(Analysis).where(Analysis.user_id == principal.user_id, Analysis.content_id == content.id)
            )
            item = self._list_item(session, content, membership, source, analysis)
            transcript = session.scalar(select(Transcript).where(Transcript.content_id == content.id))
            transcript_view = None
            if transcript is not None:
                segments = session.scalars(
                    select(TranscriptSegment)
                    .where(TranscriptSegment.transcript_id == transcript.id)
                    .order_by(TranscriptSegment.index)
                ).all()
                transcript_view = TranscriptView(
                    id=transcript.id,
                    text=transcript.text,
                    provider=transcript.provider,
                    model=transcript.model,
                    language=transcript.language,
                    segments=[TranscriptSegmentView.model_validate(segment) for segment in segments],
                )
            paragraphs = (content.extra_metadata or {}).get("paragraphs")
            return ContentDetail(
                **item.model_dump(),
                body_text=content.body_text,
                paragraphs=paragraphs if isinstance(paragraphs, list) else [],
                language=content.language,
                duration_ms=content.duration_ms,
                transcript=transcript_view,
                analysis=AnalysisView.model_validate(analysis) if analysis else None,
            )

    def mark_read(self, principal: Principal, content_id: UUID) -> LibraryItem:
        with self.session_factory() as session:
            _, membership, _ = self._row(session, principal, content_id)
            if membership.read_at is None:
                membership.read_at = utcnow()
                session.commit()
            return membership

    def delete_content(self, principal: Principal, content_id: UUID) -> dict:
        with self.session_factory() as session:
            content, membership, _ = self._row(session, principal, content_id)
            was_unread = membership.read_at is None
            membership.deleted_at = utcnow()
            viewpoint_ids = select(Viewpoint.id).where(
                Viewpoint.user_id == principal.user_id,
                Viewpoint.content_id == content.id,
            )
            session.execute(delete(ViewpointTopic).where(ViewpointTopic.viewpoint_id.in_(viewpoint_ids)))
            session.execute(delete(Evidence).where(Evidence.viewpoint_id.in_(viewpoint_ids)))
            session.execute(
                delete(Viewpoint).where(
                    Viewpoint.user_id == principal.user_id,
                    Viewpoint.content_id == content.id,
                )
            )
            session.execute(
                delete(Analysis).where(
                    Analysis.user_id == principal.user_id,
                    Analysis.content_id == content.id,
                )
            )
            session.execute(
                update(Job)
                .where(
                    Job.user_id == principal.user_id,
                    Job.content_id == content.id,
                    Job.status.in_(("queued", "running")),
                )
                .values(
                    status="cancelled",
                    lease_owner=None,
                    lease_expires_at=None,
                    last_error="条目已删除，任务已取消",
                )
            )
            invalidate_for_content(
                session,
                principal.user_id,
                content.id,
                timezone_name=self.viewpoint_service.timezone_name,
            )
            session.commit()
            return {
                "id": content.id,
                "source_id": content.source_id,
                "deleted": True,
                "was_unread": was_unread,
            }

    def mark_all_read(self, principal: Principal, source_id: UUID) -> int:
        accessible_ids = (
            select(Content.id)
            .join(LibraryItem, LibraryItem.content_id == Content.id)
            .join(Source, Source.id == Content.source_id)
            .where(
                Content.source_id == source_id,
                *accessible_content_filters(principal.user_id),
            )
        )
        with self.session_factory() as session:
            result = session.execute(
                update(LibraryItem)
                .where(
                    LibraryItem.user_id == principal.user_id,
                    LibraryItem.read_at.is_(None),
                    LibraryItem.content_id.in_(accessible_ids),
                )
                .values(read_at=utcnow())
            )
            session.commit()
            return result.rowcount or 0

    def request_reanalysis(self, principal: Principal, content_id: UUID, force: bool) -> Job:
        with self.session_factory() as session:
            self._row(session, principal, content_id)
            edited = session.scalar(
                select(Viewpoint.id)
                .where(
                    Viewpoint.user_id == principal.user_id,
                    Viewpoint.content_id == content_id,
                    Viewpoint.edited_by_user.is_(True),
                )
                .limit(1)
            )
            manual_topic = session.scalar(
                select(ViewpointTopic.id)
                .join(Viewpoint, Viewpoint.id == ViewpointTopic.viewpoint_id)
                .where(
                    ViewpointTopic.user_id == principal.user_id,
                    Viewpoint.user_id == principal.user_id,
                    Viewpoint.content_id == content_id,
                    ViewpointTopic.assigned_by == "user",
                )
                .limit(1)
            )
            if (edited is not None or manual_topic is not None) and not force:
                raise EditedAnalysisError("人工修改或手动议题归属会被替换；重新分析必须明确使用 force=true")
            active = session.scalar(
                select(Job)
                .where(
                    Job.user_id == principal.user_id,
                    Job.content_id == content_id,
                    Job.kind == "analyze",
                    Job.status.in_(["queued", "running"]),
                )
                .order_by(Job.created_at.desc())
                .limit(1)
            )
            if active is not None:
                if force and not active.payload.get("force"):
                    active.payload = {**active.payload, "force": True}
                    session.commit()
                return active
        return self.job_service.enqueue(
            principal,
            "analyze",
            f"reanalyze:{content_id}:{uuid4()}",
            content_id=content_id,
            payload={"force": force},
        )

    def _queue_positions(self, session: Session, user_id: UUID) -> dict[UUID, int]:
        queued_ids = session.scalars(
            select(Job.id)
            .where(Job.user_id == user_id, Job.status == "queued")
            .order_by(JobService._priority_order(), Job.run_after, Job.created_at, Job.id)
        ).all()
        return {job_id: index for index, job_id in enumerate(queued_ids, start=1)}

    def _hydrate_jobs(
        self,
        session: Session,
        jobs: list[Job],
        *,
        queue_positions: dict[UUID, int] | None = None,
    ) -> list[JobView]:
        if not jobs:
            return []
        content_ids = {job.content_id for job in jobs if job.content_id is not None}
        subscription_ids = {job.subscription_id for job in jobs if job.subscription_id is not None}
        content_meta: dict[UUID, tuple[str, str]] = {}
        if content_ids:
            rows = session.execute(
                select(Content.id, Content.title, Source.name)
                .join(Source, Source.id == Content.source_id)
                .where(Content.id.in_(content_ids))
            ).all()
            content_meta = {content_id: (title, source_name) for content_id, title, source_name in rows}
        subscription_sources: dict[UUID, str] = {}
        if subscription_ids:
            rows = session.execute(
                select(Subscription.id, Subscription.alias, Source.name)
                .join(Source, Source.id == Subscription.source_id)
                .where(Subscription.id.in_(subscription_ids))
            ).all()
            subscription_sources = {
                sub_id: alias or source_name for sub_id, alias, source_name in rows
            }
        positions = queue_positions or {}
        views: list[JobView] = []
        for job in jobs:
            base = JobView.model_validate(job)
            content_title = None
            source_name = None
            if job.content_id is not None and job.content_id in content_meta:
                content_title, source_name = content_meta[job.content_id]
            elif job.subscription_id is not None and job.subscription_id in subscription_sources:
                source_name = subscription_sources[job.subscription_id]
            views.append(
                base.model_copy(
                    update={
                        "content_title": content_title,
                        "source_name": source_name,
                        "queue_position": positions.get(job.id) if job.status == "queued" else None,
                    }
                )
            )
        return views

    def get_job(self, principal: Principal, job_id: UUID) -> Job | None:
        with self.session_factory() as session:
            return session.scalar(select(Job).where(Job.id == job_id, Job.user_id == principal.user_id))

    def get_job_view(self, principal: Principal, job_id: UUID) -> JobView | None:
        with self.session_factory() as session:
            job = session.scalar(select(Job).where(Job.id == job_id, Job.user_id == principal.user_id))
            if job is None:
                return None
            positions = self._queue_positions(session, principal.user_id) if job.status == "queued" else {}
            return self._hydrate_jobs(session, [job], queue_positions=positions)[0]

    def list_jobs(self, principal: Principal, status: JobStatus | None = None, limit: int = 50) -> list[Job]:
        if not 1 <= limit <= 100:
            raise ValueError("任务数量必须在 1 到 100 之间")
        statement = select(Job).where(Job.user_id == principal.user_id)
        if status is not None:
            statement = statement.where(Job.status == status)
        with self.session_factory() as session:
            return session.scalars(statement.order_by(Job.created_at.desc(), Job.id.desc()).limit(limit)).all()

    def list_job_views(self, principal: Principal, status: JobStatus | None = None, limit: int = 50) -> list[JobView]:
        if not 1 <= limit <= 100:
            raise ValueError("任务数量必须在 1 到 100 之间")
        statement = select(Job).where(Job.user_id == principal.user_id)
        if status is not None:
            statement = statement.where(Job.status == status)
        with self.session_factory() as session:
            jobs = session.scalars(statement.order_by(Job.created_at.desc(), Job.id.desc()).limit(limit)).all()
            positions = self._queue_positions(session, principal.user_id) if any(j.status == "queued" for j in jobs) else {}
            return self._hydrate_jobs(session, jobs, queue_positions=positions)

    def get_queue_summary(self, principal: Principal, *, active_limit: int = 50) -> QueueSummaryView:
        with self.session_factory() as session:
            all_stage_counts: dict[str, dict[str, int]] = {}
            status_totals = {"running": 0, "queued": 0, "succeeded": 0, "failed": 0, "cancelled": 0}
            for kind, status, count in session.execute(
                select(Job.kind, Job.status, func.count(Job.id))
                .where(Job.user_id == principal.user_id)
                .group_by(Job.kind, Job.status)
            ).all():
                value = int(count)
                all_stage_counts.setdefault(kind, {})[status] = value
                if status in status_totals:
                    status_totals[status] += value

            running = status_totals["running"]
            queued = status_totals["queued"]
            active = running + queued
            succeeded = status_totals["succeeded"]
            failed = status_totals["failed"]
            cancelled = status_totals["cancelled"]
            total = active + succeeded + failed + cancelled
            completed = succeeded + failed
            non_cancelled = active + completed
            progress_percent = (
                min(100, round(completed * 100 / non_cancelled))
                if non_cancelled > 0
                else (100 if total > 0 else 0)
            )

            active_batches = int(
                session.scalar(
                    select(func.count(IngestionBatch.id)).where(
                        IngestionBatch.user_id == principal.user_id,
                        IngestionBatch.status == "running",
                    )
                )
                or 0
            )

            active_jobs: list[QueueItemView] = []
            wave_stage_counts: dict[str, dict[str, int]] = {}
            wave_total = 0
            wave_completed = 0
            wave_succeeded = 0
            wave_failed = 0
            wave_active = 0
            wave_progress_percent = 100 if completed > 0 else 0

            if active > 0:
                positions = self._queue_positions(session, principal.user_id)
                status_rank = case({"running": 0, "queued": 1}, value=Job.status, else_=2)
                active_rows = session.scalars(
                    select(Job)
                    .where(Job.user_id == principal.user_id, Job.status.in_(("running", "queued")))
                    .order_by(status_rank, JobService._priority_order(), Job.run_after, Job.created_at, Job.id)
                    .limit(active_limit)
                ).all()
                hydrated = self._hydrate_jobs(session, active_rows, queue_positions=positions)
                active_jobs = [
                    QueueItemView(
                        id=item.id,
                        kind=item.kind,
                        status=item.status,
                        queue_position=item.queue_position,
                        content_id=item.content_id,
                        content_title=item.content_title,
                        source_name=item.source_name,
                        batch_id=item.batch_id,
                        attempt=item.attempt,
                        run_after=item.run_after,
                        last_error=item.last_error,
                        last_failed_at=item.last_failed_at,
                        created_at=item.created_at,
                        updated_at=item.updated_at,
                    )
                    for item in hydrated
                ]

                active_batch_ids = set(
                    session.scalars(
                        select(IngestionBatch.id).where(
                            IngestionBatch.user_id == principal.user_id,
                            IngestionBatch.status == "running",
                        )
                    ).all()
                )
                active_batch_ids.update(
                    bid
                    for bid in session.scalars(
                        select(Job.batch_id).where(
                            Job.user_id == principal.user_id,
                            Job.status.in_(("queued", "running")),
                            Job.batch_id.is_not(None),
                        )
                    ).all()
                    if bid is not None
                )
                active_content_ids = {
                    cid
                    for cid in session.scalars(
                        select(Job.content_id).where(
                            Job.user_id == principal.user_id,
                            Job.status.in_(("queued", "running")),
                            Job.content_id.is_not(None),
                        )
                    ).all()
                    if cid is not None
                }

                standalone_content_ids = {
                    cid
                    for cid in session.scalars(
                        select(Job.content_id).where(
                            Job.user_id == principal.user_id,
                            Job.batch_id.is_(None),
                            Job.status.in_(("queued", "running")),
                            Job.content_id.is_not(None),
                        )
                    ).all()
                    if cid is not None
                }
                standalone_anchor_filters = [
                    and_(Job.batch_id.is_(None), Job.status.in_(("queued", "running"))),
                ]
                if standalone_content_ids:
                    standalone_anchor_filters.append(
                        and_(Job.batch_id.is_(None), Job.content_id.in_(standalone_content_ids))
                    )
                standalone_anchor = session.scalar(
                    select(func.min(Job.created_at)).where(
                        Job.user_id == principal.user_id,
                        or_(*standalone_anchor_filters),
                    )
                )

                wave_predicates = [Job.status.in_(("queued", "running"))]
                if active_batch_ids:
                    wave_predicates.append(Job.batch_id.in_(active_batch_ids))
                if active_content_ids:
                    wave_predicates.append(Job.content_id.in_(active_content_ids))
                if standalone_anchor is not None:
                    wave_predicates.append(and_(Job.batch_id.is_(None), Job.updated_at >= standalone_anchor))

                for kind, status, count in session.execute(
                    select(Job.kind, Job.status, func.count(Job.id))
                    .where(Job.user_id == principal.user_id, or_(*wave_predicates))
                    .group_by(Job.kind, Job.status)
                ).all():
                    value = int(count)
                    wave_stage_counts.setdefault(kind, {})[status] = value
                    if status in ("queued", "running"):
                        wave_active += value
                    elif status == "succeeded":
                        wave_succeeded += value
                    elif status == "failed":
                        wave_failed += value

                wave_completed = wave_succeeded + wave_failed
                wave_total = wave_active + wave_completed
                wave_progress_percent = (
                    min(100, round(wave_completed * 100 / wave_total))
                    if wave_total > 0
                    else 0
                )

            stage_source = wave_stage_counts if active > 0 else all_stage_counts
            ordered_kinds = [k for k in STAGE_DISPLAY_ORDER if k in stage_source] + sorted(
                k for k in stage_source if k not in STAGE_DISPLAY_ORDER
            )
            stages = [
                QueueStageSummary(
                    kind=kind,
                    running=stage_source[kind].get("running", 0),
                    queued=stage_source[kind].get("queued", 0),
                    succeeded=stage_source[kind].get("succeeded", 0),
                    failed=stage_source[kind].get("failed", 0),
                    cancelled=stage_source[kind].get("cancelled", 0),
                )
                for kind in ordered_kinds
            ]

            tasks: list[QueueTaskView] = []
            seen_active_content_ids: set[UUID] = set()
            for item in active_jobs:
                if item.content_id is not None:
                    seen_active_content_ids.add(item.content_id)
                retry_backoff = (
                    item.status == "queued"
                    and item.attempt > 0
                    and bool(item.last_error or item.last_failed_at)
                )
                live = self.progress_tracker.get(item.id) if item.status == "running" else None
                if item.status == "running":
                    stage_label = live.label if live is not None else RUNNING_STAGE_LABELS.get(item.kind, "正在处理")
                    task_percent = live.percent if live is not None else None
                    task_detail = live.detail if live is not None else None
                else:
                    stage_label = "等待自动重试" if retry_backoff else QUEUED_STAGE_LABELS.get(item.kind, "等待处理")
                    task_percent = None
                    task_detail = None
                title = (
                    item.content_title
                    or item.source_name
                    or FALLBACK_TASK_TITLES.get(item.kind, item.kind)
                )
                tasks.append(
                    QueueTaskView(
                        job_id=item.id,
                        kind=item.kind,
                        status="running" if item.status == "running" else "queued",
                        title=title,
                        source_name=item.source_name if item.content_title else None,
                        content_id=item.content_id,
                        batch_id=item.batch_id,
                        stage_label=stage_label,
                        progress_percent=task_percent,
                        progress_detail=task_detail,
                        queue_position=item.queue_position,
                        retry_backoff=retry_backoff,
                        run_after=item.run_after,
                        last_error=item.last_error if retry_backoff else None,
                        updated_at=item.updated_at,
                    )
                )

            if failed > 0:
                failed_rows = session.scalars(
                    select(Job)
                    .where(Job.user_id == principal.user_id, Job.status == "failed")
                    .order_by(Job.updated_at.desc(), Job.id.desc())
                    .limit(active_limit)
                ).all()
                failed_content_ids = {
                    row.content_id
                    for row in failed_rows
                    if row.content_id is not None and row.content_id not in seen_active_content_ids
                }
                latest_succeeded_by_content: dict[UUID, datetime] = {}
                if failed_content_ids:
                    for cid, max_updated in session.execute(
                        select(Job.content_id, func.max(Job.updated_at))
                        .where(
                            Job.user_id == principal.user_id,
                            Job.content_id.in_(failed_content_ids),
                            Job.status == "succeeded",
                        )
                        .group_by(Job.content_id)
                    ).all():
                        if cid is not None and max_updated is not None:
                            latest_succeeded_by_content[cid] = max_updated

                hydrated_failed = self._hydrate_jobs(session, failed_rows)
                seen_failed_content_ids: set[UUID] = set()
                for item in hydrated_failed:
                    if item.content_id is not None:
                        if item.content_id in seen_active_content_ids:
                            continue
                        if item.content_id in seen_failed_content_ids:
                            continue
                        succeeded_at = latest_succeeded_by_content.get(item.content_id)
                        if succeeded_at is not None and succeeded_at >= item.updated_at:
                            continue
                        seen_failed_content_ids.add(item.content_id)
                    title = (
                        item.content_title
                        or item.source_name
                        or FALLBACK_TASK_TITLES.get(item.kind, item.kind)
                    )
                    tasks.append(
                        QueueTaskView(
                            job_id=item.id,
                            kind=item.kind,
                            status="failed",
                            title=title,
                            source_name=item.source_name if item.content_title else None,
                            content_id=item.content_id,
                            batch_id=item.batch_id,
                            stage_label=FAILED_STAGE_LABELS.get(item.kind, "处理失败"),
                            progress_percent=None,
                            progress_detail=None,
                            queue_position=None,
                            retry_backoff=False,
                            run_after=item.run_after,
                            last_error=item.last_error,
                            updated_at=item.updated_at,
                        )
                    )

            return QueueSummaryView(
                running=running,
                queued=queued,
                active=active,
                succeeded=succeeded,
                failed=failed,
                cancelled=cancelled,
                total=total,
                completed=completed,
                progress_percent=progress_percent,
                wave_total=wave_total,
                wave_completed=wave_completed,
                wave_succeeded=wave_succeeded,
                wave_failed=wave_failed,
                wave_active=wave_active,
                wave_progress_percent=wave_progress_percent,
                active_batches=active_batches,
                stages=stages,
                active_jobs=active_jobs,
                tasks=tasks,
            )

    def retry_job(self, principal: Principal, job_id: UUID) -> Job:
        return self.job_service.retry(principal, job_id)

    def dismiss_job(self, principal: Principal, job_id: UUID) -> Job:
        return self.job_service.dismiss(principal, job_id)
