from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from src.db.models import (
    Analysis,
    DailyBrief,
    Evidence,
    LibraryItem,
    Transcript,
    TranscriptSegment,
    Viewpoint,
)
from src.schemas.analysis import AnalysisResult
from src.services.analysis import AnalysisService, AnalysisValidationError, EditedAnalysisError


class FakeProvider:
    provider = "fake-llm"
    model = "fake-model"
    prompt_version = "prompt-v1"
    schema_version = "schema-v1"

    def __init__(self, results):
        self.results = list(results)
        self.requests = []

    def analyze(self, request):
        self.requests.append(request)
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


def result_with(evidence_id="segment:0", quote="财政政策", viewpoint_type="interpretation", statement="政策需要观察"):
    return AnalysisResult.model_validate(
        {
            "summary": "这是 AI 归纳摘要",
            "viewpoints": [
                {
                    "type": viewpoint_type,
                    "topic_label": "  财政   政策 ",
                    "statement": statement,
                    "rationale": "原文论据",
                    "subject": ["财政政策"],
                    "evidence": [{"evidence_id": evidence_id, "quote": quote}],
                }
            ],
        }
    )


@pytest.fixture()
def analysis_setup(engine, principal_factory, content_factory):
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    principal = principal_factory()
    content = content_factory(language="zh")
    with factory() as session:
        session.add(LibraryItem(user_id=principal.user_id, content_id=content.id))
        transcript = Transcript(
            content_id=content.id,
            text="财政政策需要观察执行节奏。",
            provider="fake-asr",
            model="fake-asr-model",
        )
        session.add(transcript)
        session.flush()
        session.add(
            TranscriptSegment(
                transcript_id=transcript.id,
                index=0,
                start_ms=610,
                end_ms=5530,
                text="财政政策需要观察执行节奏。",
            )
        )
        session.commit()
    provider = FakeProvider([result_with()])
    service = AnalysisService(factory, provider)
    return factory, principal, content, provider, service


def test_invalid_quote_or_evidence_id_never_reaches_database(analysis_setup):
    factory, principal, content, provider, service = analysis_setup
    provider.results = [result_with(quote="原文中不存在的句子")] * 2

    with pytest.raises(AnalysisValidationError, match="引文"):
        service.analyze_content(principal, content.id)

    provider.results = [result_with(evidence_id="segment:99")] * 2
    with pytest.raises(AnalysisValidationError, match="证据"):
        service.analyze_content(principal, content.id)
    provider.results = [result_with(evidence_id="paragraph:0")] * 2
    with pytest.raises(AnalysisValidationError, match="证据"):
        service.analyze_content(principal, content.id)
    with factory() as session:
        assert session.query(Analysis).count() == 0
        assert session.query(Viewpoint).count() == 0
        assert session.query(Evidence).count() == 0


def test_analysis_replaces_current_result_and_invalidates_publication_day_brief(analysis_setup):
    factory, principal, content, provider, service = analysis_setup
    with factory() as session:
        session.add(
            DailyBrief(
                user_id=principal.user_id,
                brief_date=date(2026, 11, 26),
                input_fingerprint="initial",
            )
        )
        session.commit()

    first = service.analyze_content(principal, content.id)
    provider.results = [result_with(statement="更新后的当前观点")]

    second = service.analyze_content(principal, content.id)

    assert first.id == second.id
    with factory() as session:
        analyses = session.scalars(select(Analysis)).all()
        assert len(analyses) == 1
        assert analyses[0].summary == "这是 AI 归纳摘要"
        assert analyses[0].provider == "fake-llm"
        assert analyses[0].model == "fake-model"
        assert len(analyses[0].input_hash) == 64
        viewpoints = session.scalars(select(Viewpoint)).all()
        assert len(viewpoints) == 1
        assert viewpoints[0].statement == "更新后的当前观点"
        assert viewpoints[0].topic_label == "财政 政策"
        assert viewpoints[0].topic_key == "财政 政策"
        evidence = session.scalars(select(Evidence)).one()
        assert evidence.evidence_key == "segment:0"
        assert evidence.start_ms == 610
        assert evidence.end_ms == 5530
        assert evidence.transcript_segment_id is not None
        assert evidence.paragraph_index is None
        assert evidence.quote == "财政政策"
        assert evidence.source_url == content.canonical_url
        brief = session.scalar(select(DailyBrief))
        assert brief.is_stale is True
        assert brief.status == "stale"


def test_user_edited_viewpoint_requires_force_before_replacement(analysis_setup):
    factory, principal, content, provider, service = analysis_setup
    service.analyze_content(principal, content.id)
    with factory() as session:
        viewpoint = session.scalar(select(Viewpoint))
        viewpoint.statement = "用户修改后的观点"
        viewpoint.edited_by_user = True
        session.commit()
    calls = len(provider.requests)
    provider.results = [result_with(statement="未经确认的新 AI 观点")]

    with pytest.raises(EditedAnalysisError):
        service.analyze_content(principal, content.id)
    assert len(provider.requests) == calls

    service.analyze_content(principal, content.id, force=True)

    with factory() as session:
        viewpoints = session.scalars(select(Viewpoint)).all()
        assert len(viewpoints) == 1
        assert viewpoints[0].statement == "未经确认的新 AI 观点"
        assert viewpoints[0].edited_by_user is False


def test_article_uses_original_paragraph_evidence_and_null_prediction_fields(
    engine, principal_factory, content_factory
):
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    principal = principal_factory()
    content = content_factory(
        content_type="article",
        body_text="文章第一段\n\n未来一年仍需观察收入。",
        extra_metadata={"paragraphs": ["文章第一段", "未来一年仍需观察收入。"]},
    )
    with factory() as session:
        session.add(LibraryItem(user_id=principal.user_id, content_id=content.id))
        session.commit()
    provider = FakeProvider([result_with(evidence_id="paragraph:1", quote="未来一年", viewpoint_type="prediction")])
    service = AnalysisService(factory, provider)

    service.analyze_content(principal, content.id)

    with factory() as session:
        viewpoint = session.scalar(select(Viewpoint))
        assert viewpoint.type == "prediction"
        assert viewpoint.direction is None
        assert viewpoint.time_range_start is None
        evidence = session.scalar(select(Evidence))
        assert evidence.evidence_key == "paragraph:1"
        assert evidence.paragraph_index == 1
        assert evidence.transcript_segment_id is None
        assert evidence.start_ms is None
        assert evidence.end_ms is None


def test_legacy_article_without_timestamps_uses_paragraph_evidence(
    engine, principal_factory, content_factory
):
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    principal = principal_factory()
    content = content_factory(
        content_type="article",
        body_text="历史文章第一段。\n\n未来仍需观察收入。",
        extra_metadata={"paragraphs": ["历史文章第一段。", "未来仍需观察收入。"]},
    )
    with factory() as session:
        session.add(LibraryItem(user_id=principal.user_id, content_id=content.id))
        session.add(Transcript(
            content_id=content.id,
            text=content.body_text,
            provider="legacy-import",
            model="original-text-without-timestamps",
        ))
        session.commit()
    provider = FakeProvider([result_with(evidence_id="paragraph:1", quote="观察收入")])
    service = AnalysisService(factory, provider)

    service.analyze_content(principal, content.id)

    with factory() as session:
        evidence = session.scalar(select(Evidence))
        assert evidence.evidence_key == "paragraph:1"
        assert evidence.paragraph_index == 1
        assert evidence.transcript_segment_id is None
        assert evidence.start_ms is None
        assert evidence.end_ms is None
        assert session.scalar(select(Transcript).where(Transcript.content_id == content.id)).text == content.body_text


def test_whitespace_only_quote_is_rejected_without_persistence(analysis_setup):
    factory, principal, content, provider, service = analysis_setup
    result = result_with()
    result.viewpoints[0].evidence[0].quote = " \n\t "
    provider.results = [result, result]

    with pytest.raises(AnalysisValidationError, match="引文"):
        service.analyze_content(principal, content.id)

    with factory() as session:
        assert session.query(Analysis).count() == 0
        assert session.query(Viewpoint).count() == 0
        assert session.query(Evidence).count() == 0


def test_invalid_chunk_retries_same_request_then_persists_second_valid_result(analysis_setup):
    factory, principal, content, provider, service = analysis_setup
    provider.results = [
        result_with(quote="伪造引文"),
        result_with(quote=" \n财政政策\t ", statement="第二次返回的有效观点"),
    ]

    analysis = service.analyze_content(principal, content.id)

    assert len(provider.requests) == 2
    assert provider.requests[0] is provider.requests[1]
    with factory() as session:
        assert session.get(Analysis, analysis.id) is not None
        viewpoint = session.scalar(select(Viewpoint))
        assert viewpoint.statement == "第二次返回的有效观点"
        evidence = session.scalar(select(Evidence))
        assert evidence.quote == " \n财政政策\t "
        assert session.query(Analysis).count() == 1
        assert session.query(Viewpoint).count() == 1


def test_persistent_invalid_chunk_exhausts_exact_attempts_without_persistence(analysis_setup):
    factory, principal, content, provider, service = analysis_setup
    provider.results = [result_with(quote="持续伪造引文")] * 2

    with pytest.raises(AnalysisValidationError, match="引文"):
        service.analyze_content(principal, content.id)

    assert len(provider.requests) == 2
    with factory() as session:
        assert session.query(Analysis).count() == 0
        assert session.query(Viewpoint).count() == 0
        assert session.query(Evidence).count() == 0


def test_non_validation_provider_error_is_not_retried(analysis_setup):
    factory, principal, content, provider, service = analysis_setup
    provider.results = [RuntimeError("HTTP 500")]

    with pytest.raises(RuntimeError, match="HTTP 500"):
        service.analyze_content(principal, content.id)

    assert len(provider.requests) == 1
    with factory() as session:
        assert session.query(Analysis).count() == 0
        assert session.query(Viewpoint).count() == 0
        assert session.query(Evidence).count() == 0
