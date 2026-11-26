from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from uuid import UUID

from openai import OpenAI
from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from src.adapters.llm.openai_compatible import OpenAICompatibleProvider
from src.config import get_settings
from src.db.models import (
    Analysis,
    Content,
    Evidence,
    Source,
    Transcript,
    TranscriptSegment,
    Viewpoint,
)
from src.db.session import SessionLocal
from src.schemas.analysis import (
    AnalysisProvider,
    AnalysisRequest,
    AnalysisResult,
    AnalysisValidationError,
    EvidenceDocument,
    EvidenceInput,
    EvidenceItem,
    ViewpointInput,
    chunk_document,
    normalize_topic,
)
from src.schemas.auth import Principal
from src.services.brief_state import invalidate_for_content
from src.services.media import owned_content


class EditedAnalysisError(RuntimeError):
    pass


@dataclass()
class EvidenceRecord:
    item: EvidenceItem
    segment: TranscriptSegment | None = None
    paragraph_index: int | None = None


@dataclass()
class PreparedAnalysis:
    content: Content
    author: str
    document: EvidenceDocument
    records: dict[str, EvidenceRecord]


def normalize_whitespace(value: str) -> str:
    return " ".join(value.split())


class AnalysisService:
    def __init__(
        self,
        session_factory: sessionmaker[Session] = SessionLocal,
        provider: AnalysisProvider | None = None,
        chunk_size: int | None = None,
    ):
        self.session_factory = session_factory
        self.provider = provider
        self.chunk_size = chunk_size or get_settings().chunk_size

    def _get_provider(self) -> AnalysisProvider:
        if self.provider is None:
            settings = get_settings()
            if settings.openai_api_key is None:
                raise AnalysisValidationError("尚未配置 OpenAI 兼容 LLM 的 API 密钥")
            client = OpenAI(
                api_key=settings.openai_api_key.get_secret_value(),
                base_url=settings.openai_base_url,
            )
            self.provider = OpenAICompatibleProvider(client, settings.llm_model)
        return self.provider

    def _load_input(self, principal: Principal, content_id: UUID) -> PreparedAnalysis:
        with self.session_factory() as session:
            content = owned_content(session, principal.user_id, content_id)
            if content is None:
                raise PermissionError("内容不存在或当前用户无权访问")
            source = session.get(Source, content.source_id)
            transcript = session.scalar(select(Transcript).where(Transcript.content_id == content.id))
            records: dict[str, EvidenceRecord] = {}
            if transcript is not None:
                segments = session.scalars(
                    select(TranscriptSegment)
                    .where(TranscriptSegment.transcript_id == transcript.id)
                    .order_by(TranscriptSegment.index)
                ).all()
                if not segments:
                    if content.content_type != "article":
                        raise AnalysisValidationError("转写没有真实时间段，不能生成带证据的观点")
                    transcript = None
                for segment in segments:
                    item = EvidenceItem(evidence_id=f"segment:{segment.index}", text=segment.text)
                    records[item.evidence_id] = EvidenceRecord(item=item, segment=segment)
            if transcript is None:
                paragraphs = (content.extra_metadata or {}).get("paragraphs")
                if not isinstance(paragraphs, list) or not all(isinstance(text, str) for text in paragraphs):
                    raise AnalysisValidationError("内容缺少可定位的原文段落，不能伪造观点证据")
                for index, text in enumerate(paragraphs):
                    item = EvidenceItem(evidence_id=f"paragraph:{index}", text=text)
                    records[item.evidence_id] = EvidenceRecord(item=item, paragraph_index=index)
            if not records:
                raise AnalysisValidationError("内容没有可分析的原文或转写")
            return PreparedAnalysis(
                content=content,
                author=source.name if source else "未知作者",
                document=EvidenceDocument(items=[record.item for record in records.values()]),
                records=records,
            )

    def _has_edited_viewpoint(self, principal: Principal, content_id: UUID) -> bool:
        with self.session_factory() as session:
            return session.scalar(
                select(Viewpoint.id)
                .where(
                    Viewpoint.user_id == principal.user_id,
                    Viewpoint.content_id == content_id,
                    Viewpoint.edited_by_user.is_(True),
                )
                .limit(1)
            ) is not None

    @staticmethod
    def _merge(results: list[AnalysisResult]) -> AnalysisResult:
        summaries = [result.summary.strip() for result in results if result.summary.strip()]
        viewpoints: list[ViewpointInput] = []
        seen = set()
        for result in results:
            for viewpoint in result.viewpoints:
                evidence_key = tuple(
                    sorted((evidence.evidence_id, normalize_whitespace(evidence.quote)) for evidence in viewpoint.evidence)
                )
                key = (
                    normalize_topic(viewpoint.topic_label),
                    normalize_whitespace(viewpoint.statement).casefold(),
                    evidence_key,
                )
                if key in seen:
                    continue
                seen.add(key)
                viewpoints.append(viewpoint.model_copy(update={"position": len(viewpoints)}))
        return AnalysisResult(summary="\n\n".join(summaries), viewpoints=viewpoints)

    def _validate_evidence(self, evidence: EvidenceInput, records: dict[str, EvidenceRecord]) -> None:
        if evidence.evidence_id not in records:
            raise AnalysisValidationError(f"观点引用了不存在的证据 ID：{evidence.evidence_id}")
        original = records[evidence.evidence_id].item.text
        normalized_quote = normalize_whitespace(evidence.quote)
        if not normalized_quote:
            raise AnalysisValidationError("观点引文不能为空，未保存分析")
        if normalized_quote not in normalize_whitespace(original):
            raise AnalysisValidationError(f"观点引文不属于证据 {evidence.evidence_id}，未保存分析")

    def _persist(
        self,
        principal: Principal,
        prepared: PreparedAnalysis,
        result: AnalysisResult,
        provider: AnalysisProvider,
        *,
        force: bool,
    ) -> Analysis:
        content = prepared.content
        hash_input = {
            "title": content.title,
            "author": prepared.author,
            "platform": content.platform,
            "published_at": content.published_at.isoformat() if content.published_at else None,
            "document": [asdict(item) for item in prepared.document.items],
        }
        input_hash = hashlib.sha256(
            json.dumps(hash_input, ensure_ascii=False, sort_keys=True).encode("utf-8")
        ).hexdigest()
        with self.session_factory() as session:
            if not force and session.scalar(
                select(Viewpoint.id)
                .where(
                    Viewpoint.user_id == principal.user_id,
                    Viewpoint.content_id == content.id,
                    Viewpoint.edited_by_user.is_(True),
                )
                .limit(1)
            ) is not None:
                raise EditedAnalysisError("当前观点包含人工修改；只有 force=True 才能替换")
            analysis = session.scalar(
                select(Analysis).where(Analysis.user_id == principal.user_id, Analysis.content_id == content.id)
            )
            if analysis is None:
                analysis = Analysis(
                    user_id=principal.user_id,
                    content_id=content.id,
                    summary=result.summary,
                    provider=getattr(provider, "provider", provider.__class__.__name__),
                    model=getattr(provider, "model", "unknown"),
                    prompt_version=getattr(provider, "prompt_version", "v1"),
                    schema_version=getattr(provider, "schema_version", "v1"),
                    input_hash=input_hash,
                )
                session.add(analysis)
                session.flush()
            else:
                old_viewpoint_ids = select(Viewpoint.id).where(Viewpoint.analysis_id == analysis.id)
                session.execute(delete(Evidence).where(Evidence.viewpoint_id.in_(old_viewpoint_ids)))
                session.execute(delete(Viewpoint).where(Viewpoint.analysis_id == analysis.id))
                session.flush()
                analysis.summary = result.summary
                analysis.provider = getattr(provider, "provider", provider.__class__.__name__)
                analysis.model = getattr(provider, "model", "unknown")
                analysis.prompt_version = getattr(provider, "prompt_version", "v1")
                analysis.schema_version = getattr(provider, "schema_version", "v1")
                analysis.input_hash = input_hash
            for viewpoint_input in result.viewpoints:
                viewpoint = Viewpoint(
                    analysis_id=analysis.id,
                    user_id=principal.user_id,
                    content_id=content.id,
                    type=viewpoint_input.type,
                    topic_key=normalize_topic(viewpoint_input.topic_label),
                    topic_label=viewpoint_input.topic_label,
                    statement=viewpoint_input.statement,
                    rationale=viewpoint_input.rationale,
                    subject=viewpoint_input.subject,
                    direction=viewpoint_input.direction,
                    time_range_start=viewpoint_input.time_range_start,
                    time_range_end=viewpoint_input.time_range_end,
                    conditions=viewpoint_input.conditions,
                    uncertainty=viewpoint_input.uncertainty,
                    position=viewpoint_input.position,
                    edited_by_user=False,
                )
                session.add(viewpoint)
                session.flush()
                for evidence_input in viewpoint_input.evidence:
                    self._validate_evidence(evidence_input, prepared.records)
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
                            source_url=content.canonical_url,
                        )
                    )
            invalidate_for_content(session, principal.user_id, content.id)
            session.commit()
            return analysis

    def analyze_content(
        self,
        principal: Principal,
        content_id: UUID,
        force: bool = False,
        topic_hint: str | None = None,
    ) -> Analysis:
        if not force and self._has_edited_viewpoint(principal, content_id):
            raise EditedAnalysisError("当前观点包含人工修改；重新分析前必须显式确认")
        prepared = self._load_input(principal, content_id)
        chunks = chunk_document(prepared.document, max_chars=self.chunk_size)
        provider = self._get_provider()
        results = []
        for index, chunk in enumerate(chunks):
            results.append(
                provider.analyze(
                    AnalysisRequest(
                        title=prepared.content.title,
                        author=prepared.author,
                        platform=prepared.content.platform,
                        published_at=prepared.content.published_at,
                        document=EvidenceDocument(items=chunk.items),
                        topic_hint=topic_hint,
                        part_number=index + 1,
                        part_count=len(chunks),
                    )
                )
            )
        result = self._merge(results)
        for viewpoint in result.viewpoints:
            for evidence in viewpoint.evidence:
                self._validate_evidence(evidence, prepared.records)
        return self._persist(principal, prepared, result, provider, force=force)
