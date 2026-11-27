from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.db.models import Content, Source, Transcript, TranscriptSegment
from src.repositories.access import get_owned_content
from src.schemas.analysis import (
    AnalysisResult,
    AnalysisValidationError,
    EvidenceDocument,
    EvidenceInput,
    EvidenceItem,
)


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


def _transcript_records(
    session: Session,
    transcript: Transcript,
    content_type: str,
) -> dict[str, EvidenceRecord]:
    segments = session.scalars(
        select(TranscriptSegment)
        .where(TranscriptSegment.transcript_id == transcript.id)
        .order_by(TranscriptSegment.index)
    ).all()
    if not segments:
        if content_type != "article":
            raise AnalysisValidationError("转写没有真实时间段，不能生成带证据的观点")
        return {}
    records: dict[str, EvidenceRecord] = {}
    for segment in segments:
        item = EvidenceItem(evidence_id=f"segment:{segment.index}", text=segment.text)
        records[item.evidence_id] = EvidenceRecord(item=item, segment=segment)
    return records


def _article_records(content: Content) -> dict[str, EvidenceRecord]:
    paragraphs = (content.extra_metadata or {}).get("paragraphs")
    if not isinstance(paragraphs, list) or not all(isinstance(text, str) for text in paragraphs):
        raise AnalysisValidationError("内容缺少可定位的原文段落，不能伪造观点证据")
    records: dict[str, EvidenceRecord] = {}
    for index, text in enumerate(paragraphs):
        item = EvidenceItem(evidence_id=f"paragraph:{index}", text=text)
        records[item.evidence_id] = EvidenceRecord(item=item, paragraph_index=index)
    return records


def load_evidence_input(session: Session, user_id: UUID, content_id: UUID) -> PreparedAnalysis:
    content = get_owned_content(session, user_id, content_id)
    if content is None:
        raise PermissionError("内容不存在或当前用户无权访问")
    source = session.get(Source, content.source_id)
    transcript = session.scalar(select(Transcript).where(Transcript.content_id == content.id))
    records = (
        _transcript_records(session, transcript, content.content_type)
        if transcript is not None
        else {}
    )
    if not records:
        records = _article_records(content)
    if not records:
        raise AnalysisValidationError("内容没有可分析的原文或转写")
    return PreparedAnalysis(
        content=content,
        author=source.name if source else "未知作者",
        document=EvidenceDocument(items=[record.item for record in records.values()]),
        records=records,
    )


def validate_evidence(evidence: EvidenceInput, records: dict[str, EvidenceRecord]) -> None:
    if evidence.evidence_id not in records:
        raise AnalysisValidationError(f"观点引用了不存在的证据 ID：{evidence.evidence_id}")
    original = records[evidence.evidence_id].item.text
    normalized_quote = normalize_whitespace(evidence.quote)
    if not normalized_quote:
        raise AnalysisValidationError("观点引文不能为空，未保存分析")
    if normalized_quote not in normalize_whitespace(original):
        raise AnalysisValidationError(f"观点引文不属于证据 {evidence.evidence_id}，未保存分析")


def validate_analysis_result(result: AnalysisResult, records: dict[str, EvidenceRecord]) -> None:
    for viewpoint in result.viewpoints:
        for evidence in viewpoint.evidence:
            validate_evidence(evidence, records)
