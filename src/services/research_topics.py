from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session, sessionmaker

from src.config import get_settings
from src.core.errors import ConflictError, NotFoundError
from src.db.base import utcnow
from src.db.models import (
    Analysis,
    Content,
    Job,
    LibraryItem,
    ResearchTopic,
    Source,
    Viewpoint,
    ViewpointTopic,
)
from src.db.session import get_default_session_factory
from src.jobs.service import JobService
from src.repositories.access import accessible_content_filters, get_owned_content
from src.schemas.analysis import normalize_topic
from src.schemas.auth import Principal
from src.schemas.research_topics import (
    PoolVideoItem,
    PoolVideoPage,
    ResearchTopicBriefRef,
    ResearchTopicCreate,
    ResearchTopicMutationResponse,
    ResearchTopicUpdate,
    ResearchTopicView,
    TopicSourceOption,
    TopicSynthesisItem,
    TopicSynthesisView,
    TopicTimelineNode,
    TopicTimelineResponse,
    compute_topic_fingerprint,
)


class ResearchTopicNotFoundError(NotFoundError):
    pass


class ResearchTopicConflictError(ConflictError):
    pass


class ResearchTopicService:
    def __init__(
        self,
        session_factory: sessionmaker[Session] | None = None,
        job_service: JobService | None = None,
        *,
        timezone_name: str | None = None,
    ):
        self.session_factory = session_factory or get_default_session_factory()
        self.job_service = job_service or JobService(self.session_factory)
        self.timezone = ZoneInfo(timezone_name or get_settings().timezone)

    def _month_of(self, dt: datetime | None) -> str | None:
        if dt is None:
            return None
        aware = dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt
        return aware.astimezone(self.timezone).strftime("%Y-%m")

    @staticmethod
    def _pick_headline(
        content: Content,
        analysis: Analysis | None,
        in_scope_vps: list[Viewpoint],
        *,
        all_vp_count: int | None = None,
    ) -> tuple[str, Viewpoint]:
        primary = next((vp for vp in in_scope_vps if vp.type == "prediction"), in_scope_vps[0])
        is_multi_topic_slice = all_vp_count is not None and all_vp_count > len(in_scope_vps)
        if not is_multi_topic_slice and analysis is not None and analysis.core_takeaway and analysis.core_takeaway.strip():
            return analysis.core_takeaway.strip(), primary
        if primary.topic_label and primary.topic_label.strip():
            return primary.topic_label.strip(), primary
        return content.title, primary

    def _running_backfill_topic_ids(self, session: Session, user_id: UUID) -> set[str]:
        jobs = session.scalars(
            select(Job).where(
                Job.user_id == user_id,
                Job.kind == "backfill_topic",
                Job.status.in_(("queued", "running")),
            )
        ).all()
        ids: set[str] = set()
        for job in jobs:
            tid = (job.payload or {}).get("topic_id")
            if tid:
                ids.add(str(tid))
        return ids

    def _build_topic_views(self, session: Session, user_id: UUID, topics: list[ResearchTopic]) -> list[ResearchTopicView]:
        if not topics:
            return []
        topic_ids = [t.id for t in topics]
        counts = session.execute(
            select(
                ViewpointTopic.topic_id,
                func.count(func.distinct(Viewpoint.content_id)).label("video_count"),
                func.count(ViewpointTopic.viewpoint_id).label("viewpoint_count"),
            )
            .join(Viewpoint, Viewpoint.id == ViewpointTopic.viewpoint_id)
            .join(Content, Content.id == Viewpoint.content_id)
            .join(LibraryItem, LibraryItem.content_id == Content.id)
            .join(Source, Source.id == Content.source_id)
            .where(
                ViewpointTopic.user_id == user_id,
                ViewpointTopic.topic_id.in_(topic_ids),
                ViewpointTopic.excluded.is_(False),
                *accessible_content_filters(user_id),
            )
            .group_by(ViewpointTopic.topic_id)
        ).all()
        count_map = {row.topic_id: (int(row.video_count or 0), int(row.viewpoint_count or 0)) for row in counts}
        running_ids = self._running_backfill_topic_ids(session, user_id)
        return [
            ResearchTopicView(
                id=t.id,
                name=t.name,
                description=t.description,
                sort_order=t.sort_order,
                video_count=count_map.get(t.id, (0, 0))[0],
                viewpoint_count=count_map.get(t.id, (0, 0))[1],
                backfill_running=str(t.id) in running_ids,
                synthesis_generated_at=t.synthesis_generated_at,
                created_at=t.created_at,
                updated_at=t.updated_at,
            )
            for t in topics
        ]

    @staticmethod
    def _owned_topic(session: Session, user_id: UUID, topic_id: UUID) -> ResearchTopic:
        topic = session.scalar(
            select(ResearchTopic).where(ResearchTopic.id == topic_id, ResearchTopic.user_id == user_id)
        )
        if topic is None:
            raise ResearchTopicNotFoundError("研究议题不存在")
        return topic

    @staticmethod
    def _upsert_link(
        session: Session,
        user_id: UUID,
        viewpoint_id: UUID,
        topic_id: UUID,
        *,
        assigned_by: str,
        excluded: bool,
    ) -> None:
        existing = session.scalar(
            select(ViewpointTopic).where(
                ViewpointTopic.user_id == user_id,
                ViewpointTopic.viewpoint_id == viewpoint_id,
                ViewpointTopic.topic_id == topic_id,
            )
        )
        if existing is None:
            session.add(
                ViewpointTopic(
                    user_id=user_id,
                    viewpoint_id=viewpoint_id,
                    topic_id=topic_id,
                    assigned_by=assigned_by,
                    excluded=excluded,
                )
            )
        else:
            existing.assigned_by = assigned_by
            existing.excluded = excluded
            existing.updated_at = utcnow()

    def list_topics(self, principal: Principal) -> list[ResearchTopicView]:
        with self.session_factory() as session:
            topics = session.scalars(
                select(ResearchTopic)
                .where(ResearchTopic.user_id == principal.user_id)
                .order_by(ResearchTopic.sort_order.asc(), ResearchTopic.created_at.asc())
            ).all()
            return self._build_topic_views(session, principal.user_id, topics)

    def create_topic(self, principal: Principal, payload: ResearchTopicCreate) -> ResearchTopicMutationResponse:
        normalized = normalize_topic(payload.name)
        with self.session_factory() as session:
            dup = session.scalar(
                select(ResearchTopic.id).where(
                    ResearchTopic.user_id == principal.user_id,
                    ResearchTopic.normalized_name == normalized,
                )
            )
            if dup is not None:
                raise ResearchTopicConflictError("已存在同名研究议题")
            max_order = session.scalar(
                select(func.max(ResearchTopic.sort_order)).where(ResearchTopic.user_id == principal.user_id)
            )
            topic = ResearchTopic(
                user_id=principal.user_id,
                name=payload.name,
                normalized_name=normalized,
                description=payload.description,
                sort_order=(max_order + 1) if max_order is not None else 0,
            )
            session.add(topic)
            session.flush()

            if payload.seed_viewpoint_id is not None:
                vp = session.scalar(
                    select(Viewpoint).where(
                        Viewpoint.id == payload.seed_viewpoint_id,
                        Viewpoint.user_id == principal.user_id,
                    )
                )
                if vp is not None and get_owned_content(session, principal.user_id, vp.content_id) is not None:
                    self._upsert_link(
                        session, principal.user_id, vp.id, topic.id, assigned_by="user", excluded=False
                    )
            if payload.seed_content_id is not None:
                if get_owned_content(session, principal.user_id, payload.seed_content_id) is not None:
                    vp_ids = session.scalars(
                        select(Viewpoint.id).where(
                            Viewpoint.user_id == principal.user_id,
                            Viewpoint.content_id == payload.seed_content_id,
                        )
                    ).all()
                    for vp_id in vp_ids:
                        self._upsert_link(
                            session, principal.user_id, vp_id, topic.id, assigned_by="user", excluded=False
                        )
            session.commit()
            topic_id = topic.id

        job_id = self.enqueue_backfill(principal, topic_id).id if payload.auto_backfill else None
        with self.session_factory() as session:
            saved = self._owned_topic(session, principal.user_id, topic_id)
            view = self._build_topic_views(session, principal.user_id, [saved])[0]
        return ResearchTopicMutationResponse(topic=view, backfill_job_id=job_id)

    def update_topic(
        self,
        principal: Principal,
        topic_id: UUID,
        payload: ResearchTopicUpdate,
    ) -> ResearchTopicMutationResponse:
        with self.session_factory() as session:
            topic = self._owned_topic(session, principal.user_id, topic_id)
            if payload.name is not None:
                normalized = normalize_topic(payload.name)
                dup = session.scalar(
                    select(ResearchTopic.id).where(
                        ResearchTopic.user_id == principal.user_id,
                        ResearchTopic.normalized_name == normalized,
                        ResearchTopic.id != topic.id,
                    )
                )
                if dup is not None:
                    raise ResearchTopicConflictError("已存在同名研究议题")
                topic.name = payload.name
                topic.normalized_name = normalized
            if payload.description is not None:
                topic.description = payload.description
            if payload.sort_order is not None:
                topic.sort_order = payload.sort_order
            topic.updated_at = utcnow()
            session.commit()

        job_id = self.enqueue_backfill(principal, topic_id).id if payload.rescan else None
        with self.session_factory() as session:
            saved = self._owned_topic(session, principal.user_id, topic_id)
            view = self._build_topic_views(session, principal.user_id, [saved])[0]
        return ResearchTopicMutationResponse(topic=view, backfill_job_id=job_id)

    def delete_topic(self, principal: Principal, topic_id: UUID) -> dict:
        with self.session_factory() as session:
            topic = self._owned_topic(session, principal.user_id, topic_id)
            session.execute(
                delete(ViewpointTopic).where(
                    ViewpointTopic.user_id == principal.user_id,
                    ViewpointTopic.topic_id == topic.id,
                )
            )
            queued_jobs = session.scalars(
                select(Job).where(
                    Job.user_id == principal.user_id,
                    Job.kind == "backfill_topic",
                    Job.status.in_(("queued", "running")),
                )
            ).all()
            for job in queued_jobs:
                if (job.payload or {}).get("topic_id") == str(topic.id):
                    job.status = "cancelled"
                    job.lease_owner = None
                    job.lease_expires_at = None
                    job.last_error = "研究议题已删除，回扫任务已取消"
            session.delete(topic)
            session.commit()
            return {"id": topic_id, "deleted": True}

    def enqueue_backfill(self, principal: Principal, topic_id: UUID) -> Job:
        with self.session_factory() as session:
            topic = self._owned_topic(session, principal.user_id, topic_id)
            active_jobs = session.scalars(
                select(Job).where(
                    Job.user_id == principal.user_id,
                    Job.kind == "backfill_topic",
                    Job.status.in_(("queued", "running")),
                )
            ).all()
            for job in active_jobs:
                if (job.payload or {}).get("topic_id") == str(topic.id):
                    return job
        return self.job_service.enqueue(
            principal,
            "backfill_topic",
            f"backfill_topic:{topic_id}:{uuid4().hex}",
            payload={"topic_id": str(topic_id)},
        )

    def assign_content(self, principal: Principal, content_id: UUID, topic_id: UUID) -> dict:
        with self.session_factory() as session:
            self._owned_topic(session, principal.user_id, topic_id)
            if get_owned_content(session, principal.user_id, content_id) is None:
                raise NotFoundError("内容不存在")
            vp_ids = session.scalars(
                select(Viewpoint.id).where(
                    Viewpoint.user_id == principal.user_id,
                    Viewpoint.content_id == content_id,
                )
            ).all()
            for vp_id in vp_ids:
                self._upsert_link(session, principal.user_id, vp_id, topic_id, assigned_by="user", excluded=False)
            session.commit()
            return {"content_id": content_id, "topic_id": topic_id, "assigned_viewpoints": len(vp_ids)}

    def unassign_content(self, principal: Principal, content_id: UUID, topic_id: UUID) -> dict:
        with self.session_factory() as session:
            self._owned_topic(session, principal.user_id, topic_id)
            if get_owned_content(session, principal.user_id, content_id) is None:
                raise NotFoundError("内容不存在")
            vp_ids = session.scalars(
                select(Viewpoint.id).where(
                    Viewpoint.user_id == principal.user_id,
                    Viewpoint.content_id == content_id,
                )
            ).all()
            for vp_id in vp_ids:
                self._upsert_link(session, principal.user_id, vp_id, topic_id, assigned_by="user", excluded=True)
            session.commit()
            return {"content_id": content_id, "topic_id": topic_id, "excluded_viewpoints": len(vp_ids)}

    def assign_viewpoint(self, principal: Principal, viewpoint_id: UUID, topic_id: UUID) -> dict:
        with self.session_factory() as session:
            self._owned_topic(session, principal.user_id, topic_id)
            vp = session.scalar(
                select(Viewpoint).where(Viewpoint.id == viewpoint_id, Viewpoint.user_id == principal.user_id)
            )
            if vp is None or get_owned_content(session, principal.user_id, vp.content_id) is None:
                raise NotFoundError("观点不存在")
            self._upsert_link(session, principal.user_id, vp.id, topic_id, assigned_by="user", excluded=False)
            session.commit()
            return {"viewpoint_id": viewpoint_id, "topic_id": topic_id, "excluded": False}

    def unassign_viewpoint(self, principal: Principal, viewpoint_id: UUID, topic_id: UUID) -> dict:
        with self.session_factory() as session:
            self._owned_topic(session, principal.user_id, topic_id)
            vp = session.scalar(
                select(Viewpoint).where(Viewpoint.id == viewpoint_id, Viewpoint.user_id == principal.user_id)
            )
            if vp is None or get_owned_content(session, principal.user_id, vp.content_id) is None:
                raise NotFoundError("观点不存在")
            self._upsert_link(session, principal.user_id, vp.id, topic_id, assigned_by="user", excluded=True)
            session.commit()
            return {"viewpoint_id": viewpoint_id, "topic_id": topic_id, "excluded": True}

    def get_timeline(
        self,
        principal: Principal,
        topic_id: UUID,
        *,
        source_id: UUID | None = None,
        month: str | None = None,
        only_predictions: bool = False,
        cursor: str | None = None,
        limit: int = 50,
    ) -> TopicTimelineResponse:
        if not 1 <= limit <= 100:
            raise ValueError("每页数量必须在 1 到 100 之间")
        with self.session_factory() as session:
            topic = self._owned_topic(session, principal.user_id, topic_id)
            topic_view = self._build_topic_views(session, principal.user_id, [topic])[0]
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

            fingerprint_rows = [(vp.id, vp.updated_at) for vp, _, _ in rows]
            current_fingerprint = compute_topic_fingerprint(fingerprint_rows)

            grouped: dict[UUID, tuple[Content, Source, list[Viewpoint]]] = {}
            for vp, content, source in rows:
                if content.id not in grouped:
                    grouped[content.id] = (content, source, [])
                grouped[content.id][2].append(vp)

            content_ids = list(grouped.keys())
            analyses_by_content = {
                a.content_id: a
                for a in session.scalars(
                    select(Analysis).where(
                        Analysis.user_id == principal.user_id,
                        Analysis.content_id.in_(content_ids),
                    )
                ).all()
            } if content_ids else {}

            all_vp_counts = dict(
                session.execute(
                    select(Viewpoint.content_id, func.count(Viewpoint.id))
                    .where(Viewpoint.user_id == principal.user_id, Viewpoint.content_id.in_(content_ids))
                    .group_by(Viewpoint.content_id)
                ).all()
            ) if content_ids else {}

            other_topic_rows = session.execute(
                select(Viewpoint.content_id, ViewpointTopic.topic_id)
                .select_from(ViewpointTopic)
                .join(Viewpoint, Viewpoint.id == ViewpointTopic.viewpoint_id)
                .where(
                    ViewpointTopic.user_id == principal.user_id,
                    ViewpointTopic.excluded.is_(False),
                    ViewpointTopic.topic_id != topic.id,
                    Viewpoint.content_id.in_(content_ids),
                )
            ).all() if content_ids else []
            other_topics_by_content: dict[UUID, list[UUID]] = {}
            for cid, tid in other_topic_rows:
                arr = other_topics_by_content.setdefault(cid, [])
                if tid not in arr:
                    arr.append(tid)

            months_set: set[str] = set()
            source_map: dict[UUID, tuple[Source, int]] = {}
            all_nodes: list[TopicTimelineNode] = []
            for cid, (content, source, vps) in grouped.items():
                m = self._month_of(content.published_at)
                if m:
                    months_set.add(m)
                prev_src = source_map.get(source.id)
                source_map[source.id] = (source, (prev_src[1] + 1) if prev_src else 1)

                all_count = int(all_vp_counts.get(cid, len(vps)))
                headline, primary = self._pick_headline(
                    content,
                    analyses_by_content.get(cid),
                    vps,
                    all_vp_count=all_count,
                )
                all_nodes.append(
                    TopicTimelineNode(
                        content_id=cid,
                        source_id=source.id,
                        source_name=source.name,
                        platform=content.platform,
                        title=content.title,
                        published_at=content.published_at,
                        headline=headline,
                        has_prediction=any(vp.type == "prediction" for vp in vps),
                        viewpoint_count=len(vps),
                        primary_viewpoint_id=primary.id,
                        topic_viewpoint_ids=[vp.id for vp in vps],
                        all_viewpoint_count=all_count,
                        other_topic_ids=other_topics_by_content.get(cid, []),
                    )
                )

            filtered = []
            for node in all_nodes:
                if source_id is not None and node.source_id != source_id:
                    continue
                if month and self._month_of(node.published_at) != month:
                    continue
                if only_predictions and not node.has_prediction:
                    continue
                filtered.append(node)

            start_index = 0
            if cursor is not None:
                try:
                    start_index = max(0, int(cursor))
                except ValueError as error:
                    raise ValueError("分页游标无效") from error
            page_items = filtered[start_index : start_index + limit]
            next_cursor = str(start_index + limit) if start_index + limit < len(filtered) else None

            synthesis_view: TopicSynthesisView | None = None
            if topic.synthesis_summary and topic.synthesis_generated_at is not None:
                raw = topic.synthesis_summary
                synthesis_view = TopicSynthesisView(
                    items=[TopicSynthesisItem.model_validate(item) for item in raw.get("items", [])],
                    model=str(raw.get("model", "unknown")),
                    provider=str(raw.get("provider", "unknown")),
                    generated_at=topic.synthesis_generated_at,
                    is_stale=(topic.synthesis_fingerprint != current_fingerprint),
                )

            return TopicTimelineResponse(
                topic=topic_view,
                items=page_items,
                next_cursor=next_cursor,
                available_months=sorted(months_set, reverse=True),
                available_sources=[
                    TopicSourceOption(
                        source_id=src.id,
                        source_name=src.name,
                        platform=src.platform,
                        video_count=cnt,
                    )
                    for src, cnt in sorted(source_map.values(), key=lambda x: (-x[1], x[0].name))
                ],
                synthesis=synthesis_view,
            )

    def list_pool_videos(
        self,
        principal: Principal,
        *,
        assignment: Literal["all", "unassigned", "assigned"] = "all",
        source_id: UUID | None = None,
        search: str | None = None,
        cursor: str | None = None,
        limit: int = 50,
    ) -> PoolVideoPage:
        if not 1 <= limit <= 100:
            raise ValueError("每页数量必须在 1 到 100 之间")
        with self.session_factory() as session:
            rows = session.execute(
                select(Viewpoint, Content, Source)
                .join(Content, Content.id == Viewpoint.content_id)
                .join(LibraryItem, LibraryItem.content_id == Content.id)
                .join(Source, Source.id == Content.source_id)
                .where(
                    Viewpoint.user_id == principal.user_id,
                    *accessible_content_filters(principal.user_id),
                )
                .order_by(Content.published_at.desc().nulls_last(), Content.id.desc(), Viewpoint.position.asc())
            ).all()

            grouped: dict[UUID, tuple[Content, Source, list[Viewpoint]]] = {}
            for vp, content, source in rows:
                if content.id not in grouped:
                    grouped[content.id] = (content, source, [])
                grouped[content.id][2].append(vp)

            content_ids = list(grouped.keys())
            analyses_by_content = {
                a.content_id: a
                for a in session.scalars(
                    select(Analysis).where(
                        Analysis.user_id == principal.user_id,
                        Analysis.content_id.in_(content_ids),
                    )
                ).all()
            } if content_ids else {}

            topic_rows = session.execute(
                select(Viewpoint.content_id, ResearchTopic.id, ResearchTopic.name)
                .select_from(ViewpointTopic)
                .join(Viewpoint, Viewpoint.id == ViewpointTopic.viewpoint_id)
                .join(ResearchTopic, ResearchTopic.id == ViewpointTopic.topic_id)
                .where(
                    ViewpointTopic.user_id == principal.user_id,
                    ViewpointTopic.excluded.is_(False),
                    Viewpoint.content_id.in_(content_ids),
                )
                .order_by(ResearchTopic.sort_order.asc(), ResearchTopic.name.asc())
            ).all() if content_ids else []
            topics_by_content: dict[UUID, list[ResearchTopicBriefRef]] = {}
            seen_pairs: set[tuple[UUID, UUID]] = set()
            for cid, tid, tname in topic_rows:
                if (cid, tid) in seen_pairs:
                    continue
                seen_pairs.add((cid, tid))
                topics_by_content.setdefault(cid, []).append(ResearchTopicBriefRef(id=tid, name=tname))

            query_lower = search.strip().lower() if search and search.strip() else ""
            all_items: list[PoolVideoItem] = []
            for cid, (content, source, vps) in grouped.items():
                if source_id is not None and source.id != source_id:
                    continue
                headline, _ = self._pick_headline(content, analyses_by_content.get(cid), vps)
                topic_refs = topics_by_content.get(cid, [])
                if query_lower:
                    haystack = " ".join(
                        [
                            content.title,
                            source.name,
                            headline,
                            *(vp.topic_label for vp in vps),
                            *(vp.statement for vp in vps),
                            *(t.name for t in topic_refs),
                        ]
                    ).lower()
                    if query_lower not in haystack:
                        continue
                all_items.append(
                    PoolVideoItem(
                        content_id=cid,
                        source_id=source.id,
                        source_name=source.name,
                        platform=content.platform,
                        title=content.title,
                        published_at=content.published_at,
                        headline=headline,
                        has_prediction=any(vp.type == "prediction" for vp in vps),
                        viewpoint_count=len(vps),
                        topics=topic_refs,
                    )
                )

            total_count = len(all_items)
            unassigned_count = sum(1 for item in all_items if len(item.topics) == 0)

            if assignment == "unassigned":
                filtered = [item for item in all_items if len(item.topics) == 0]
            elif assignment == "assigned":
                filtered = [item for item in all_items if len(item.topics) > 0]
            else:
                filtered = all_items

            start_index = 0
            if cursor is not None:
                try:
                    start_index = max(0, int(cursor))
                except ValueError as error:
                    raise ValueError("分页游标无效") from error
            page_items = filtered[start_index : start_index + limit]
            next_cursor = str(start_index + limit) if start_index + limit < len(filtered) else None

            return PoolVideoPage(
                items=page_items,
                next_cursor=next_cursor,
                total_count=total_count,
                unassigned_count=unassigned_count,
            )
