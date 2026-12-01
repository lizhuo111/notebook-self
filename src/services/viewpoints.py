from __future__ import annotations

from typing import Literal
from uuid import UUID

from sqlalchemy import and_, case, delete, func, or_, select
from sqlalchemy.orm import Session, sessionmaker

from src.core.errors import NotFoundError
from src.db.models import Content, Evidence, LibraryItem, Source, Viewpoint
from src.db.session import get_default_session_factory
from src.domain.evidence import load_evidence_input, validate_evidence
from src.repositories.access import (
    accessible_content_filters,
    batch_evidence_by_viewpoint,
    get_owned_content,
)
from src.schemas.analysis import normalize_topic
from src.schemas.auth import Principal
from src.schemas.viewpoints import (
    EvidenceView,
    TopicSummary,
    ViewpointComparison,
    ViewpointFeedItem,
    ViewpointUpdate,
    ViewpointView,
)
from src.services.brief_state import invalidate_for_content


class ViewpointNotFoundError(NotFoundError):
    pass


class ViewpointService:
    def __init__(
        self,
        session_factory: sessionmaker[Session] | None = None,
        analysis_service=None,
        *,
        timezone_name: str | None = None,
    ):
        self.session_factory = session_factory or get_default_session_factory()
        self.analysis_service = analysis_service
        self.timezone_name = timezone_name

    @staticmethod
    def _owned(session: Session, principal: Principal, viewpoint_id: UUID) -> Viewpoint:
        viewpoint = session.scalar(
            select(Viewpoint).where(Viewpoint.id == viewpoint_id, Viewpoint.user_id == principal.user_id)
        )
        if viewpoint is None or get_owned_content(session, principal.user_id, viewpoint.content_id) is None:
            raise ViewpointNotFoundError("观点不存在")
        return viewpoint

    @staticmethod
    def _serialize(
        session: Session,
        viewpoint: Viewpoint,
        evidence_list: list[Evidence] | None = None,
        topic_ids: list[UUID] | None = None,
    ) -> ViewpointView:
        evidence = evidence_list if evidence_list is not None else session.scalars(
            select(Evidence)
            .where(Evidence.viewpoint_id == viewpoint.id)
            .order_by(Evidence.created_at, Evidence.id)
        ).all()
        return ViewpointView(
            id=viewpoint.id,
            analysis_id=viewpoint.analysis_id,
            content_id=viewpoint.content_id,
            type=viewpoint.type,
            topic_key=viewpoint.topic_key,
            topic_label=viewpoint.topic_label,
            statement=viewpoint.statement,
            rationale=viewpoint.rationale,
            subject=viewpoint.subject,
            direction=viewpoint.direction,
            time_range_start=viewpoint.time_range_start,
            time_range_end=viewpoint.time_range_end,
            conditions=viewpoint.conditions,
            uncertainty=viewpoint.uncertainty,
            position=viewpoint.position,
            edited_by_user=viewpoint.edited_by_user,
            updated_at=viewpoint.updated_at,
            evidence=[EvidenceView.model_validate(item) for item in evidence],
            topic_ids=list(topic_ids) if topic_ids is not None else [],
        )

    def list_topics(self, principal: Principal, *, limit: int = 50) -> list[TopicSummary]:
        if not 1 <= limit <= 200:
            raise ValueError("主题数量必须在 1 到 200 之间")
        with self.session_factory() as session:
            rows = session.execute(
                select(
                    Viewpoint.topic_key,
                    func.min(Viewpoint.topic_label).label("topic_label"),
                    func.count(Viewpoint.id).label("viewpoint_count"),
                    func.sum(case((Viewpoint.type == "interpretation", 1), else_=0)).label("interpretation_count"),
                    func.sum(case((Viewpoint.type == "prediction", 1), else_=0)).label("prediction_count"),
                    func.count(func.distinct(Content.source_id)).label("source_count"),
                    func.max(Content.published_at).label("latest_published_at"),
                )
                .join(Content, Content.id == Viewpoint.content_id)
                .join(LibraryItem, LibraryItem.content_id == Content.id)
                .join(Source, Source.id == Content.source_id)
                .where(
                    Viewpoint.user_id == principal.user_id,
                    *accessible_content_filters(principal.user_id),
                )
                .group_by(Viewpoint.topic_key)
                .order_by(func.count(Viewpoint.id).desc(), func.max(Content.published_at).desc().nulls_last(), Viewpoint.topic_key)
                .limit(limit)
            ).all()
            return [
                TopicSummary(
                    topic_key=row.topic_key,
                    topic_label=row.topic_label,
                    viewpoint_count=int(row.viewpoint_count or 0),
                    interpretation_count=int(row.interpretation_count or 0),
                    prediction_count=int(row.prediction_count or 0),
                    source_count=int(row.source_count or 0),
                    latest_published_at=row.latest_published_at,
                )
                for row in rows
            ]

    def list_viewpoints(
        self,
        principal: Principal,
        *,
        topic_key: str | None = None,
        viewpoint_type: Literal["interpretation", "prediction"] | None = None,
        source_id: UUID | None = None,
        search: str | None = None,
        limit: int = 50,
    ) -> list[ViewpointFeedItem]:
        if not 1 <= limit <= 100:
            raise ValueError("观点数量必须在 1 到 100 之间")
        statement = (
            select(Viewpoint, Content, Source)
            .join(Content, Content.id == Viewpoint.content_id)
            .join(LibraryItem, LibraryItem.content_id == Content.id)
            .join(Source, Source.id == Content.source_id)
            .where(
                Viewpoint.user_id == principal.user_id,
                *accessible_content_filters(principal.user_id),
            )
        )
        if topic_key is not None and topic_key.strip():
            statement = statement.where(Viewpoint.topic_key == normalize_topic(topic_key))
        if viewpoint_type is not None:
            statement = statement.where(Viewpoint.type == viewpoint_type)
        if source_id is not None:
            statement = statement.where(Content.source_id == source_id)
        if search and search.strip():
            escaped = search.strip().lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            pattern = f"%{escaped}%"
            statement = statement.where(
                or_(
                    Viewpoint.topic_label.ilike(pattern, escape="\\"),
                    Viewpoint.statement.ilike(pattern, escape="\\"),
                    Viewpoint.rationale.ilike(pattern, escape="\\"),
                    Source.name.ilike(pattern, escape="\\"),
                    Content.title.ilike(pattern, escape="\\"),
                )
            )
        statement = statement.order_by(
            Content.published_at.desc().nulls_last(),
            Viewpoint.created_at.desc(),
            Viewpoint.position.asc(),
        ).limit(limit)
        with self.session_factory() as session:
            rows = session.execute(statement).all()
            viewpoint_ids = [viewpoint.id for viewpoint, _, _ in rows]
            evidence_by_viewpoint = batch_evidence_by_viewpoint(session, viewpoint_ids)
            results: list[ViewpointFeedItem] = []
            for viewpoint, content, source in rows:
                base = self._serialize(session, viewpoint, evidence_by_viewpoint.get(viewpoint.id, []))
                results.append(
                    ViewpointFeedItem(
                        **base.model_dump(),
                        source_id=source.id,
                        source_name=source.name,
                        platform=content.platform,
                        content_title=content.title,
                        published_at=content.published_at,
                        canonical_url=content.canonical_url,
                    )
                )
            return results

    def get_view(self, principal: Principal, viewpoint_id: UUID) -> ViewpointView:
        with self.session_factory() as session:
            return self._serialize(session, self._owned(session, principal, viewpoint_id))

    def update(self, principal: Principal, viewpoint_id: UUID, update: ViewpointUpdate) -> Viewpoint:
        with self.session_factory() as session:
            viewpoint = self._owned(session, principal, viewpoint_id)
            prepared = load_evidence_input(session, principal.user_id, viewpoint.content_id)
            for evidence in update.evidence:
                validate_evidence(evidence, prepared.records)
            viewpoint.type = update.type
            viewpoint.topic_key = normalize_topic(update.topic_label)
            viewpoint.topic_label = update.topic_label
            viewpoint.statement = update.statement
            viewpoint.rationale = update.rationale
            viewpoint.subject = update.subject
            viewpoint.direction = update.direction
            viewpoint.time_range_start = update.time_range_start
            viewpoint.time_range_end = update.time_range_end
            viewpoint.conditions = update.conditions
            viewpoint.uncertainty = update.uncertainty
            viewpoint.edited_by_user = True
            session.execute(delete(Evidence).where(Evidence.viewpoint_id == viewpoint.id))
            session.flush()
            for evidence_input in update.evidence:
                record = prepared.records[evidence_input.evidence_id]
                session.add(
                    Evidence(
                        viewpoint_id=viewpoint.id,
                        evidence_key=evidence_input.evidence_id,
                        transcript_segment_id=record.segment.id if record.segment else None,
                        paragraph_index=record.paragraph_index,
                        start_ms=record.segment.start_ms if record.segment else None,
                        end_ms=record.segment.end_ms if record.segment else None,
                        quote=evidence_input.quote,
                        source_url=prepared.content.canonical_url,
                    )
                )
            invalidate_for_content(session, principal.user_id, viewpoint.content_id, timezone_name=self.timezone_name)
            session.commit()
            return viewpoint

    def compare(self, principal: Principal, viewpoint_id: UUID) -> ViewpointComparison | None:
        with self.session_factory() as session:
            row = session.execute(
                select(Viewpoint, Content)
                .join(Content, Content.id == Viewpoint.content_id)
                .where(Viewpoint.id == viewpoint_id, Viewpoint.user_id == principal.user_id)
            ).one_or_none()
            if row is None:
                raise ViewpointNotFoundError("观点不存在")
            current, current_content = row
            if get_owned_content(session, principal.user_id, current.content_id) is None:
                raise ViewpointNotFoundError("观点不存在")
            if current.type != "prediction" or current_content.published_at is None:
                return None
            previous_row = session.execute(
                select(Viewpoint, Content)
                .join(Content, Content.id == Viewpoint.content_id)
                .join(LibraryItem, LibraryItem.content_id == Content.id)
                .join(Source, Source.id == Content.source_id)
                .where(
                    Viewpoint.user_id == principal.user_id,
                    *accessible_content_filters(principal.user_id),
                    Viewpoint.type == "prediction",
                    Viewpoint.topic_key == current.topic_key,
                    Content.source_id == current_content.source_id,
                    Content.id != current_content.id,
                    Content.published_at.is_not(None),
                    or_(
                        Content.published_at < current_content.published_at,
                        and_(
                            Content.published_at == current_content.published_at,
                            Content.imported_at < current_content.imported_at,
                        ),
                    ),
                )
                .order_by(Content.published_at.desc(), Content.imported_at.desc(), Viewpoint.position.desc())
                .limit(1)
            ).first()
            if previous_row is None:
                return None
            previous, _ = previous_row
            return ViewpointComparison(
                current=self._serialize(session, current),
                previous=self._serialize(session, previous),
            )
