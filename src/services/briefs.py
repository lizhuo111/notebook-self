from __future__ import annotations

import hashlib
import json
from datetime import UTC, date, datetime, time
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import case, select
from sqlalchemy.orm import Session, sessionmaker

from src.adapters.llm.client import create_openai_compatible_client
from src.adapters.llm.openai_compatible import OpenAICompatibleProvider
from src.config import Settings, get_settings
from src.db.base import utcnow
from src.db.models import Content, DailyBrief, Job, LibraryItem, Source, Viewpoint
from src.db.session import get_default_session_factory
from src.jobs.service import JobService
from src.repositories.access import accessible_content_filters
from src.schemas.auth import Principal
from src.schemas.briefs import (
    BriefHighlight,
    BriefProvider,
    BriefRequest,
    BriefValidationError,
    BriefView,
    BriefViewpointInput,
)


class BriefService:
    def __init__(
        self,
        session_factory: sessionmaker[Session] | None = None,
        provider: BriefProvider | None = None,
        job_service: JobService | None = None,
        timezone_name: str | None = None,
        *,
        settings: Settings | None = None,
    ):
        self.session_factory = session_factory or get_default_session_factory()
        self.provider = provider
        self.job_service = job_service or JobService(self.session_factory)
        self._settings = settings
        self.timezone = ZoneInfo(timezone_name or (settings or get_settings()).timezone)

    def _get_provider(self) -> BriefProvider:
        if self.provider is None:
            settings = self._settings or get_settings()
            client = create_openai_compatible_client(
                api_key=settings.effective_llm_api_key,
                base_url=settings.effective_llm_base_url,
                allow_anonymous=settings.llm_allow_anonymous,
                timeout=settings.llm_timeout_seconds,
            )
            if client is None:
                raise BriefValidationError(
                    "尚未配置 OpenAI 兼容 LLM 的 API 密钥；非官方兼容服务可显式设置 "
                    "LLM_ALLOW_ANONYMOUS=true 使用匿名模式"
                )
            self.provider = OpenAICompatibleProvider(client, settings.llm_model)
        return self.provider

    def _load(self, principal: Principal, brief_date: date):
        start = datetime.combine(brief_date, time.min, self.timezone).astimezone(UTC)
        end = datetime.combine(brief_date.fromordinal(brief_date.toordinal() + 1), time.min, self.timezone).astimezone(UTC)
        effective_date = case(
            (Content.published_at.is_not(None), Content.published_at),
            (Content.published_at_estimated.is_(True), Content.imported_at),
            else_=None,
        )
        with self.session_factory() as session:
            rows = session.execute(
                select(Content, Source)
                .join(LibraryItem, LibraryItem.content_id == Content.id)
                .join(Source, Source.id == Content.source_id)
                .where(
                    *accessible_content_filters(principal.user_id),
                    effective_date >= start,
                    effective_date < end,
                )
                .order_by(effective_date.desc(), Content.id.desc())
            ).all()
            content_ids = [content.id for content, _ in rows]
            viewpoints = session.scalars(
                select(Viewpoint)
                .where(Viewpoint.user_id == principal.user_id, Viewpoint.content_id.in_(content_ids))
                .order_by(Viewpoint.content_id, Viewpoint.position)
            ).all() if content_ids else []
            names = {content.id: (source.name, content.title) for content, source in rows}
        inputs = [
            BriefViewpointInput(
                viewpoint_id=viewpoint.id,
                content_id=viewpoint.content_id,
                source_name=names[viewpoint.content_id][0],
                title=names[viewpoint.content_id][1],
                type=viewpoint.type,
                topic_label=viewpoint.topic_label,
                statement=viewpoint.statement,
                edited_by_user=viewpoint.edited_by_user,
            )
            for viewpoint in viewpoints
        ]
        fingerprint = hashlib.sha256(
            json.dumps(
                {
                    "content_ids": [str(content_id) for content_id in content_ids],
                    "viewpoints": [
                        {"id": str(item.id), "updated_at": item.updated_at.astimezone(UTC).isoformat()}
                        for item in viewpoints
                    ],
                },
                sort_keys=True,
            ).encode("utf-8")
        ).hexdigest()
        return rows, inputs, fingerprint

    def _view(
        self,
        brief: DailyBrief | None,
        brief_date: date,
        *,
        rows: list | None = None,
        inputs: list[BriefViewpointInput] | None = None,
        stale: bool = False,
    ) -> BriefView:
        source_names = {str(content.id): source.name for content, source in (rows or [])}
        if brief is None:
            content_ids = [content.id for content, _ in (rows or [])]
            viewpoints = inputs or []
            return BriefView(
                id=None,
                brief_date=brief_date,
                status="missing",
                summary="",
                highlights=[],
                content_ids=content_ids,
                content_count=len(content_ids),
                interpretation_count=sum(item.type == "interpretation" for item in viewpoints),
                prediction_count=sum(item.type == "prediction" for item in viewpoints),
                is_stale=False,
                generated_at=None,
                timezone=self.timezone.key,
                source_names=source_names,
            )
        return BriefView(
            id=brief.id,
            brief_date=brief.brief_date,
            status="stale" if stale or brief.is_stale else "ready",
            summary=brief.summary,
            highlights=brief.highlights,
            content_ids=brief.content_ids,
            content_count=brief.content_count,
            interpretation_count=brief.interpretation_count,
            prediction_count=brief.prediction_count,
            is_stale=stale or brief.is_stale,
            generated_at=brief.generated_at,
            timezone=self.timezone.key,
            source_names=source_names,
        )

    def get(self, principal: Principal, brief_date: date) -> BriefView:
        rows, inputs, fingerprint = self._load(principal, brief_date)
        with self.session_factory() as session:
            brief = session.scalar(
                select(DailyBrief).where(
                    DailyBrief.user_id == principal.user_id, DailyBrief.brief_date == brief_date
                )
            )
            return self._view(
                brief,
                brief_date,
                rows=rows,
                inputs=inputs,
                stale=brief is not None and brief.input_fingerprint != fingerprint,
            )

    def generate(self, principal: Principal, brief_date: date) -> BriefView:
        rows, inputs, fingerprint = self._load(principal, brief_date)
        if inputs:
            result = self._get_provider().summarize(BriefRequest(brief_date=brief_date, viewpoints=inputs))
            by_id = {item.viewpoint_id: item for item in inputs}
            highlights = []
            for highlight in result.highlights:
                source = by_id.get(highlight.viewpoint_id)
                if source is None:
                    raise BriefValidationError("简报重点缺少有效的当前用户、当日观点引用，未保存简报")
                highlights.append(
                    BriefHighlight(
                        text=highlight.text,
                        viewpoint_id=source.viewpoint_id,
                        content_id=source.content_id,
                    )
                )
            summary = result.summary
        else:
            summary = ""
            highlights = []
        with self.session_factory() as session:
            brief = session.scalar(
                select(DailyBrief).where(
                    DailyBrief.user_id == principal.user_id, DailyBrief.brief_date == brief_date
                )
            )
            if brief is None:
                brief = DailyBrief(user_id=principal.user_id, brief_date=brief_date)
                session.add(brief)
            brief.status = "ready"
            brief.summary = summary
            brief.highlights = [highlight.model_dump(mode="json") for highlight in highlights]
            brief.content_ids = [str(content.id) for content, _ in rows]
            brief.content_count = len(rows)
            brief.interpretation_count = sum(item.type == "interpretation" for item in inputs)
            brief.prediction_count = sum(item.type == "prediction" for item in inputs)
            brief.input_fingerprint = fingerprint
            brief.is_stale = False
            brief.last_error = None
            brief.generated_at = utcnow()
            session.commit()
        return self.get(principal, brief_date)

    def request_refresh(self, principal: Principal, brief_date: date) -> Job:
        with self.session_factory() as session:
            active = session.scalar(
                select(Job)
                .where(
                    Job.user_id == principal.user_id,
                    Job.kind == "brief",
                    Job.status.in_(["queued", "running"]),
                    Job.payload["brief_date"].as_string() == brief_date.isoformat(),
                )
                .order_by(Job.created_at.desc())
                .limit(1)
            )
            if active is not None:
                return active
        return self.job_service.enqueue(
            principal,
            "brief",
            f"brief-refresh:{principal.user_id}:{brief_date.isoformat()}:{uuid4()}",
            payload={"brief_date": brief_date.isoformat()},
        )
