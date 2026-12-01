from __future__ import annotations

from collections.abc import Callable
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from src.adapters.llm.client import create_openai_compatible_client
from src.adapters.llm.openai_compatible import OpenAICompatibleProvider
from src.config import Settings, get_settings
from src.core.errors import DomainValidationError
from src.db.base import utcnow
from src.db.models import Content, Evidence, LibraryItem, ResearchTopic, Source, Viewpoint, ViewpointTopic
from src.db.session import get_default_session_factory
from src.repositories.access import accessible_content_filters, batch_evidence_by_viewpoint
from src.schemas.auth import Principal
from src.schemas.research_topics import (
    ClassificationTopicInput,
    ClassificationViewpointInput,
    SynthesisViewpointInput,
    TopicClassificationProvider,
    TopicClassificationRequest,
    TopicSynthesisItem,
    TopicSynthesisProvider,
    TopicSynthesisRequest,
    TopicSynthesisView,
    compute_topic_fingerprint,
)
from src.services.research_topics import ResearchTopicNotFoundError

CLASSIFICATION_BATCH_SIZE = 80
SYNTHESIS_MAX_VIEWPOINTS = 60


class TopicAIService:
    def __init__(
        self,
        session_factory: sessionmaker[Session] | None = None,
        classification_provider: TopicClassificationProvider | None = None,
        synthesis_provider: TopicSynthesisProvider | None = None,
        *,
        settings: Settings | None = None,
    ):
        self.session_factory = session_factory or get_default_session_factory()
        self.classification_provider = classification_provider
        self.synthesis_provider = synthesis_provider
        self._settings = settings

    def _default_provider(self) -> OpenAICompatibleProvider:
        settings = self._settings or get_settings()
        client = create_openai_compatible_client(
            api_key=settings.effective_llm_api_key,
            base_url=settings.effective_llm_base_url,
            allow_anonymous=settings.llm_allow_anonymous,
            timeout=settings.llm_timeout_seconds,
        )
        if client is None:
            raise DomainValidationError(
                "尚未配置 OpenAI 兼容 LLM 的 API 密钥；非官方兼容服务可显式设置 LLM_ALLOW_ANONYMOUS=true"
            )
        return OpenAICompatibleProvider(client, settings.llm_model)

    def _get_classification_provider(self) -> TopicClassificationProvider:
        if self.classification_provider is None:
            self.classification_provider = self._default_provider()
        return self.classification_provider

    def _get_synthesis_provider(self) -> TopicSynthesisProvider:
        if self.synthesis_provider is None:
            self.synthesis_provider = self._default_provider()
        return self.synthesis_provider

    @staticmethod
    def _validate_and_index(
        result,
        valid_vp_ids: set[UUID],
        valid_topic_ids: set[UUID],
    ) -> dict[UUID, set[UUID]]:
        matched: dict[UUID, set[UUID]] = {vid: set() for vid in valid_vp_ids}
        for assignment in result.assignments:
            if assignment.viewpoint_id not in valid_vp_ids:
                raise DomainValidationError("模型返回了不属于当前批次的 viewpoint_id", status_code=422)
            for tid in assignment.topic_ids:
                if tid not in valid_topic_ids:
                    raise DomainValidationError("模型返回了不属于当前用户的 topic_id", status_code=422)
                matched[assignment.viewpoint_id].add(tid)
        return matched

    @staticmethod
    def _reconcile_batch(
        session: Session,
        user_id: UUID,
        batch_vp_ids: list[UUID],
        scoped_topic_ids: list[UUID],
        matched_by_vp: dict[UUID, set[UUID]],
    ) -> None:
        if not batch_vp_ids or not scoped_topic_ids:
            return
        live_vp_ids = list(
            session.scalars(
                select(Viewpoint.id).where(
                    Viewpoint.user_id == user_id,
                    Viewpoint.id.in_(batch_vp_ids),
                )
            ).all()
        )
        live_topic_ids = list(
            session.scalars(
                select(ResearchTopic.id).where(
                    ResearchTopic.user_id == user_id,
                    ResearchTopic.id.in_(scoped_topic_ids),
                )
            ).all()
        )
        if not live_vp_ids or not live_topic_ids:
            return
        live_topic_set = set(live_topic_ids)
        existing_rows = session.scalars(
            select(ViewpointTopic).where(
                ViewpointTopic.user_id == user_id,
                ViewpointTopic.viewpoint_id.in_(live_vp_ids),
                ViewpointTopic.topic_id.in_(live_topic_ids),
            )
        ).all()
        existing_map = {(row.viewpoint_id, row.topic_id): row for row in existing_rows}

        # Prune stale AI links within this batch & topic scope; never touch assigned_by=="user"
        for (vid, tid), row in existing_map.items():
            if row.assigned_by == "user":
                continue
            if tid not in matched_by_vp.get(vid, set()):
                session.delete(row)

        # Insert newly matched AI links unless a row already exists (including user exclusions)
        for vid in live_vp_ids:
            for tid in matched_by_vp.get(vid, set()):
                if tid not in live_topic_set:
                    continue
                if (vid, tid) in existing_map:
                    continue
                session.add(
                    ViewpointTopic(
                        user_id=user_id,
                        viewpoint_id=vid,
                        topic_id=tid,
                        assigned_by="ai",
                        excluded=False,
                    )
                )

    def classify_content(self, principal: Principal, content_id: UUID) -> int:
        with self.session_factory() as session:
            topics = session.scalars(
                select(ResearchTopic)
                .where(ResearchTopic.user_id == principal.user_id)
                .order_by(ResearchTopic.sort_order.asc(), ResearchTopic.created_at.asc())
            ).all()
            if not topics:
                return 0
            rows = session.execute(
                select(Viewpoint, Content.title)
                .join(Content, Content.id == Viewpoint.content_id)
                .join(LibraryItem, LibraryItem.content_id == Content.id)
                .join(Source, Source.id == Content.source_id)
                .where(
                    Viewpoint.user_id == principal.user_id,
                    Viewpoint.content_id == content_id,
                    *accessible_content_filters(principal.user_id),
                )
                .order_by(Viewpoint.position.asc())
            ).all()
            if not rows:
                return 0
            topic_inputs = [
                ClassificationTopicInput(id=t.id, name=t.name, description=t.description)
                for t in topics
            ]
            vp_inputs = [
                ClassificationViewpointInput(
                    id=vp.id,
                    content_title=title,
                    topic_label=vp.topic_label,
                    statement=vp.statement,
                    subject=list(vp.subject or []),
                )
                for vp, title in rows
            ]

        provider = self._get_classification_provider()
        topic_id_list = [t.id for t in topic_inputs]
        valid_topic_ids = set(topic_id_list)
        processed = 0
        for start in range(0, len(vp_inputs), CLASSIFICATION_BATCH_SIZE):
            batch = vp_inputs[start : start + CLASSIFICATION_BATCH_SIZE]
            result = provider.classify_topics(TopicClassificationRequest(topics=topic_inputs, viewpoints=batch))
            batch_ids = [item.id for item in batch]
            matched = self._validate_and_index(result, set(batch_ids), valid_topic_ids)
            with self.session_factory() as session:
                self._reconcile_batch(session, principal.user_id, batch_ids, topic_id_list, matched)
                session.commit()
            processed += len(batch)
        return processed

    def backfill_topic(
        self,
        principal: Principal,
        topic_id: UUID,
        *,
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> int:
        with self.session_factory() as session:
            topic = session.scalar(
                select(ResearchTopic).where(
                    ResearchTopic.id == topic_id,
                    ResearchTopic.user_id == principal.user_id,
                )
            )
            if topic is None:
                raise ResearchTopicNotFoundError("研究议题不存在")
            topic_input = ClassificationTopicInput(id=topic.id, name=topic.name, description=topic.description)
            rows = session.execute(
                select(Viewpoint, Content.title)
                .join(Content, Content.id == Viewpoint.content_id)
                .join(LibraryItem, LibraryItem.content_id == Content.id)
                .join(Source, Source.id == Content.source_id)
                .where(
                    Viewpoint.user_id == principal.user_id,
                    *accessible_content_filters(principal.user_id),
                )
                .order_by(Content.published_at.desc().nulls_last(), Viewpoint.position.asc())
            ).all()
            vp_inputs = [
                ClassificationViewpointInput(
                    id=vp.id,
                    content_title=title,
                    topic_label=vp.topic_label,
                    statement=vp.statement,
                    subject=list(vp.subject or []),
                )
                for vp, title in rows
            ]

        total = len(vp_inputs)
        if total == 0:
            if progress_callback:
                progress_callback(0, 0)
            return 0

        provider = self._get_classification_provider()
        processed = 0
        for start in range(0, total, CLASSIFICATION_BATCH_SIZE):
            batch = vp_inputs[start : start + CLASSIFICATION_BATCH_SIZE]
            result = provider.classify_topics(
                TopicClassificationRequest(topics=[topic_input], viewpoints=batch)
            )
            batch_ids = [item.id for item in batch]
            matched = self._validate_and_index(result, set(batch_ids), {topic_id})
            with self.session_factory() as session:
                if session.scalar(
                    select(ResearchTopic.id).where(
                        ResearchTopic.id == topic_id,
                        ResearchTopic.user_id == principal.user_id,
                    )
                ) is None:
                    return processed
                self._reconcile_batch(session, principal.user_id, batch_ids, [topic_id], matched)
                session.commit()
            processed += len(batch)
            if progress_callback:
                progress_callback(processed, total)
        return processed

    def synthesize_topic(
        self,
        principal: Principal,
        topic_id: UUID,
        *,
        force: bool = False,
    ) -> TopicSynthesisView:
        with self.session_factory() as session:
            topic = session.scalar(
                select(ResearchTopic).where(
                    ResearchTopic.id == topic_id,
                    ResearchTopic.user_id == principal.user_id,
                )
            )
            if topic is None:
                raise ResearchTopicNotFoundError("研究议题不存在")

            rows = session.execute(
                select(Viewpoint, Content, Source)
                .join(ViewpointTopic, ViewpointTopic.viewpoint_id == Viewpoint.id)
                .join(Content, Content.id == Viewpoint.content_id)
                .join(LibraryItem, LibraryItem.content_id == Content.id)
                .join(Source, Source.id == Content.source_id)
                .where(
                    ViewpointTopic.user_id == principal.user_id,
                    ViewpointTopic.topic_id == topic.id,
                    ViewpointTopic.excluded.is_(False),
                    Viewpoint.user_id == principal.user_id,
                    *accessible_content_filters(principal.user_id),
                )
                .order_by(Content.published_at.desc().nulls_last(), Content.id.desc(), Viewpoint.position.asc())
            ).all()

            fingerprint = compute_topic_fingerprint([(vp.id, vp.updated_at) for vp, _, _ in rows])
            if (
                not force
                and topic.synthesis_summary is not None
                and topic.synthesis_generated_at is not None
                and topic.synthesis_fingerprint == fingerprint
            ):
                raw = topic.synthesis_summary
                return TopicSynthesisView(
                    items=[TopicSynthesisItem.model_validate(item) for item in raw.get("items", [])],
                    model=str(raw.get("model", "unknown")),
                    provider=str(raw.get("provider", "unknown")),
                    generated_at=topic.synthesis_generated_at,
                    is_stale=False,
                )

            if not rows:
                raise DomainValidationError("该议题暂无可梳理的观点", status_code=422)

            capped = rows[:SYNTHESIS_MAX_VIEWPOINTS]
            evidence_map = batch_evidence_by_viewpoint(session, (vp.id for vp, _, _ in capped))
            vp_inputs = [
                SynthesisViewpointInput(
                    viewpoint_id=vp.id,
                    content_id=content.id,
                    source_name=source.name,
                    content_title=content.title,
                    published_at=content.published_at,
                    type=vp.type,
                    topic_label=vp.topic_label,
                    statement=vp.statement,
                    rationale=vp.rationale,
                    quote=(evidence_map.get(vp.id) or [None])[0].quote if evidence_map.get(vp.id) else None,
                )
                for vp, content, source in capped
            ]
            topic_name = topic.name
            topic_desc = topic.description

        provider = self._get_synthesis_provider()
        result = provider.synthesize_topic(
            TopicSynthesisRequest(
                topic_name=topic_name,
                topic_description=topic_desc,
                viewpoints=vp_inputs,
            )
        )
        valid_ids = {item.viewpoint_id for item in vp_inputs}
        if not result.items:
            raise DomainValidationError("模型未返回有效的议题梳理要点", status_code=422)
        for item in result.items:
            if not item.viewpoint_ids or any(vid not in valid_ids for vid in item.viewpoint_ids):
                raise DomainValidationError("议题梳理包含无效或不属于本议题的观点引用，未保存", status_code=422)

        now = utcnow()
        provider_name = getattr(provider, "provider", provider.__class__.__name__)
        model_name = getattr(provider, "model", "unknown")
        payload_dict = {
            "items": [item.model_dump(mode="json") for item in result.items],
            "model": model_name,
            "provider": provider_name,
        }
        with self.session_factory() as session:
            saved = session.scalar(
                select(ResearchTopic).where(
                    ResearchTopic.id == topic_id,
                    ResearchTopic.user_id == principal.user_id,
                )
            )
            if saved is None:
                raise ResearchTopicNotFoundError("研究议题不存在")
            saved.synthesis_summary = payload_dict
            saved.synthesis_fingerprint = fingerprint
            saved.synthesis_generated_at = now
            saved.updated_at = now
            session.commit()

        return TopicSynthesisView(
            items=result.items,
            model=model_name,
            provider=provider_name,
            generated_at=now,
            is_stale=False,
        )
