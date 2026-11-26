from __future__ import annotations

from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from src.db.models import Content, Evidence, Viewpoint
from src.db.session import SessionLocal
from src.schemas.analysis import normalize_topic
from src.schemas.auth import Principal
from src.schemas.viewpoints import EvidenceView, ViewpointComparison, ViewpointUpdate, ViewpointView
from src.services.analysis import AnalysisService
from src.services.brief_state import invalidate_for_content
from src.services.media import owned_content


class ViewpointNotFoundError(LookupError):
    pass


class ViewpointService:
    def __init__(
        self,
        session_factory: sessionmaker[Session] = SessionLocal,
        analysis_service: AnalysisService | None = None,
    ):
        self.session_factory = session_factory
        self.analysis_service = analysis_service or AnalysisService(session_factory)

    @staticmethod
    def _owned(session: Session, principal: Principal, viewpoint_id: UUID) -> Viewpoint:
        viewpoint = session.scalar(
            select(Viewpoint).where(Viewpoint.id == viewpoint_id, Viewpoint.user_id == principal.user_id)
        )
        if viewpoint is None or owned_content(session, principal.user_id, viewpoint.content_id) is None:
            raise ViewpointNotFoundError("观点不存在")
        return viewpoint

    @staticmethod
    def _serialize(session: Session, viewpoint: Viewpoint) -> ViewpointView:
        evidence = session.scalars(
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
        )

    def get_view(self, principal: Principal, viewpoint_id: UUID) -> ViewpointView:
        with self.session_factory() as session:
            return self._serialize(session, self._owned(session, principal, viewpoint_id))

    def update(self, principal: Principal, viewpoint_id: UUID, update: ViewpointUpdate) -> Viewpoint:
        with self.session_factory() as session:
            viewpoint = self._owned(session, principal, viewpoint_id)
            content_id = viewpoint.content_id
        prepared = self.analysis_service._load_input(principal, content_id)
        for evidence in update.evidence:
            self.analysis_service._validate_evidence(evidence, prepared.records)
        with self.session_factory() as session:
            viewpoint = self._owned(session, principal, viewpoint_id)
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
            invalidate_for_content(session, principal.user_id, viewpoint.content_id)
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
            if owned_content(session, principal.user_id, current.content_id) is None:
                raise ViewpointNotFoundError("观点不存在")
            if current.type != "prediction" or current_content.published_at is None:
                return None
            previous_row = session.execute(
                select(Viewpoint, Content)
                .join(Content, Content.id == Viewpoint.content_id)
                .where(
                    Viewpoint.user_id == principal.user_id,
                    Viewpoint.type == "prediction",
                    Viewpoint.topic_key == current.topic_key,
                    Content.source_id == current_content.source_id,
                    Content.published_at.is_not(None),
                    Content.published_at < current_content.published_at,
                )
                .order_by(Content.published_at.desc(), Viewpoint.position.desc())
                .limit(1)
            ).first()
            if previous_row is None:
                return None
            previous, _ = previous_row
            return ViewpointComparison(
                current=self._serialize(session, current),
                previous=self._serialize(session, previous),
            )
