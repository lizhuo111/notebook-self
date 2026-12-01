from __future__ import annotations

from types import SimpleNamespace

import pytest

from src.adapters.llm.openai_compatible import OpenAICompatibleProvider
from src.schemas.analysis import (
    AnalysisResult,
    AnalysisValidationError,
    EvidenceDocument,
    EvidenceItem,
    chunk_document,
)


def test_prediction_fields_default_to_null_and_zero_viewpoints_are_valid():
    result = AnalysisResult.model_validate(
        {
            "summary": "没有额外观点",
            "viewpoints": [
                {
                    "type": "prediction",
                    "topic_label": " 财政 政策 ",
                    "statement": "若收入改善，内需可能逐步修复。",
                    "evidence": [{"evidence_id": "segment:0", "quote": "若收入改善"}],
                }
            ],
        }
    )

    viewpoint = result.viewpoints[0]
    assert viewpoint.direction is None
    assert viewpoint.time_range_start is None
    assert viewpoint.time_range_end is None
    assert viewpoint.uncertainty is None
    assert viewpoint.conditions == []
    assert AnalysisResult(summary="无观点", viewpoints=[]).viewpoints == []


def test_long_input_chunks_preserve_evidence_ids_without_truncation():
    document = EvidenceDocument(
        items=[EvidenceItem(evidence_id=f"segment:{index}", text=f"第{index}段" + "文" * 496) for index in range(60)]
    )

    chunks = chunk_document(document, max_chars=24000)

    assert len(chunks) > 1
    assert [item.evidence_id for chunk in chunks for item in chunk.items] == [
        item.evidence_id for item in document.items
    ]
    assert [item.text for chunk in chunks for item in chunk.items] == [item.text for item in document.items]
    assert chunks[-1].items[-1].evidence_id == "segment:59"
    assert all(sum(len(item.text) for item in chunk.items) <= 24000 for chunk in chunks)
    assert all(len(chunk.items) > 1 for chunk in chunks)


def test_oversized_atomic_evidence_is_rejected_instead_of_truncated():
    document = EvidenceDocument(items=[EvidenceItem(evidence_id="paragraph:0", text="不能拆断的一段话")])

    with pytest.raises(ValueError, match="超过"):
        chunk_document(document, max_chars=5)


class FakeCompletions:
    def __init__(self, content):
        self.content = content
        self.kwargs = None

    def create(self, **kwargs):
        self.kwargs = kwargs
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=self.content))])


def test_openai_provider_rejects_invalid_json():
    completions = FakeCompletions("{not valid json")
    provider = OpenAICompatibleProvider(SimpleNamespace(chat=SimpleNamespace(completions=completions)), model="test-llm")

    from src.schemas.analysis import AnalysisRequest, EvidenceDocument, EvidenceItem

    with pytest.raises(AnalysisValidationError, match="JSON"):
        provider.analyze(
            AnalysisRequest(
                title="标题",
                author="作者",
                platform="youtube",
                published_at=None,
                document=EvidenceDocument(items=[EvidenceItem(evidence_id="segment:0", text="原文")]),
            )
        )
    assert completions.kwargs["response_format"] == {"type": "json_object"}
    assert completions.kwargs["model"] == "test-llm"


def test_legacy_asr_composition_still_requires_timestamps(tmp_path):
    from src.adapters.asr.base import TimestampUnavailableError
    from src.pipeline.engine import OpenAIWhisperProvider

    audio = tmp_path / "audio.m4a"
    audio.write_bytes(b"audio")
    transcriptions = SimpleNamespace(create=lambda **kwargs: {"text": "整段文本", "segments": []})
    client = SimpleNamespace(audio=SimpleNamespace(transcriptions=transcriptions))

    with pytest.raises(TimestampUnavailableError):
        OpenAIWhisperProvider(client=client).transcribe(str(audio))


def test_legacy_summary_composition_uses_validated_analysis():
    from src.pipeline.engine import OpenAIGPTProvider

    completions = FakeCompletions('{"summary": "经过校验的摘要", "viewpoints": []}')
    client = SimpleNamespace(chat=SimpleNamespace(completions=completions))

    assert OpenAIGPTProvider(client=client).summarize("旧版正文") == "经过校验的摘要"


@pytest.mark.parametrize(
    "raw_response",
    [
        '```json\n{"summary": "围栏摘要", "viewpoints": []}\n```',
        'json\n{"summary": "围栏摘要", "viewpoints": []}\n```',
    ],
)
def test_openai_compatible_provider_strips_markdown_json_fences(raw_response):
    from src.schemas.analysis import AnalysisRequest

    completions = FakeCompletions(raw_response)
    client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    request = AnalysisRequest(
        title="测试",
        author="作者",
        platform="bilibili",
        published_at=None,
        document=EvidenceDocument(items=[EvidenceItem(evidence_id="segment:0", text="测试内容")]),
    )

    result = OpenAICompatibleProvider(client, "claude-sonnet-5-5").analyze(request)
    assert result.summary == "围栏摘要"
    assert result.viewpoints == []


def test_analysis_persists_core_takeaway_and_merges_first_non_empty(engine, principal_factory, content_factory):
    from sqlalchemy.orm import sessionmaker

    from src.db.models import LibraryItem, Transcript, TranscriptSegment
    from src.schemas.analysis import AnalysisResult
    from src.services.analysis import AnalysisService
    from src.services.content_queries import ContentQueryService

    factory = sessionmaker(bind=engine, expire_on_commit=False)
    principal = principal_factory()
    content = content_factory(content_type="video")
    with factory() as session:
        session.add(LibraryItem(user_id=principal.user_id, content_id=content.id))
        transcript = Transcript(content_id=content.id, text="保证金比例降至80%。", provider="fake", model="fake")
        session.add(transcript)
        session.flush()
        session.add(
            TranscriptSegment(
                transcript_id=transcript.id,
                index=0,
                start_ms=0,
                end_ms=3000,
                text="保证金比例降至80%。",
            )
        )
        session.commit()

    class TakeawayProvider:
        provider = "fake"
        model = "fake-model"

        def analyze(self, request):
            return AnalysisResult(
                summary="摘要",
                core_takeaway="保证金降至80%，理论打开4000亿空间",
                viewpoints=[],
            )

    service = AnalysisService(factory, provider=TakeawayProvider())
    analysis = service.analyze_content(principal, content.id)
    assert analysis.core_takeaway == "保证金降至80%，理论打开4000亿空间"

    detail = ContentQueryService(factory).get_detail(principal, content.id)
    assert detail.core_takeaway == "保证金降至80%，理论打开4000亿空间"
    assert detail.analysis is not None
    assert detail.analysis.core_takeaway == "保证金降至80%，理论打开4000亿空间"


class FakeStreamResponse:
    def __init__(self, chunks):
        self._chunks = list(chunks)
        self.closed = False

    def __iter__(self):
        return iter(self._chunks)

    def close(self):
        self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


class FakeStreamingCompletions:
    def __init__(self, chunks):
        self._chunks = chunks
        self.kwargs = None
        self.last_stream = None

    def create(self, **kwargs):
        self.kwargs = kwargs
        self.last_stream = FakeStreamResponse(self._chunks)
        return self.last_stream


def _stream_chunk(content=None, *, reasoning_content=None, empty_choices=False):
    if empty_choices:
        return SimpleNamespace(choices=[])
    delta = SimpleNamespace(content=content, reasoning_content=reasoning_content)
    return SimpleNamespace(choices=[SimpleNamespace(delta=delta)])


def test_openai_compatible_provider_streams_and_assembles_json_chunks():
    from src.schemas.analysis import AnalysisRequest

    completions = FakeStreamingCompletions(
        [
            _stream_chunk(reasoning_content="先思考分析要点"),
            _stream_chunk('{"summary": "流式'),
            _stream_chunk('摘要", "core_takeaway": "核心结论", '),
            _stream_chunk('"viewpoints": []}'),
            _stream_chunk(empty_choices=True),
        ]
    )
    client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    request = AnalysisRequest(
        title="测试",
        author="作者",
        platform="bilibili",
        published_at=None,
        document=EvidenceDocument(items=[EvidenceItem(evidence_id="segment:0", text="测试内容")]),
    )

    result = OpenAICompatibleProvider(client, "deepseek-test").analyze(request)

    assert completions.kwargs["stream"] is True
    assert completions.kwargs["response_format"] == {"type": "json_object"}
    assert completions.last_stream.closed is True
    assert result.summary == "流式摘要"
    assert result.core_takeaway == "核心结论"
    assert result.viewpoints == []


def test_openai_compatible_provider_stream_rejects_empty_content():
    from src.schemas.analysis import AnalysisRequest

    completions = FakeStreamingCompletions(
        [
            _stream_chunk(reasoning_content="只有思考没有正文"),
            _stream_chunk(None),
            _stream_chunk(empty_choices=True),
        ]
    )
    client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    request = AnalysisRequest(
        title="测试",
        author="作者",
        platform="bilibili",
        published_at=None,
        document=EvidenceDocument(items=[EvidenceItem(evidence_id="segment:0", text="测试内容")]),
    )

    with pytest.raises(AnalysisValidationError, match="没有返回 JSON 文本"):
        OpenAICompatibleProvider(client, "deepseek-test").analyze(request)
    assert completions.last_stream.closed is True


def test_openai_compatible_provider_streams_brief_classify_and_synthesize():
    from datetime import date
    from uuid import uuid4

    from src.schemas.briefs import BriefRequest
    from src.schemas.research_topics import (
        ClassificationTopicInput,
        ClassificationViewpointInput,
        TopicClassificationRequest,
        TopicSynthesisRequest,
    )

    vid = uuid4()
    tid = uuid4()

    brief_completions = FakeStreamingCompletions(
        [
            _stream_chunk('{"summary": "简报'),
            _stream_chunk(f'概览", "highlights": [{{"text": "重点", "viewpoint_id": "{vid}"}}]}}'),
        ]
    )
    brief = OpenAICompatibleProvider(
        SimpleNamespace(chat=SimpleNamespace(completions=brief_completions)),
        "deepseek-test",
    ).summarize(BriefRequest(brief_date=date(2026, 12, 1), viewpoints=[]))
    assert brief_completions.kwargs["stream"] is True
    assert brief.summary == "简报概览"
    assert brief.highlights[0].viewpoint_id == vid

    classify_completions = FakeStreamingCompletions(
        [
            _stream_chunk('{"mat'),
            _stream_chunk('ched": [1]}'),
        ]
    )
    classified = OpenAICompatibleProvider(
        SimpleNamespace(chat=SimpleNamespace(completions=classify_completions)),
        "deepseek-test",
    ).classify_topics(
        TopicClassificationRequest(
            topics=[ClassificationTopicInput(id=tid, name="房地产", description="中国房地产市场")],
            viewpoints=[
                ClassificationViewpointInput(
                    id=vid,
                    content_title="2027年中国房地产展望",
                    topic_label="五城二手房价触底",
                    statement="2027年五城二手房价将止跌回升",
                    subject=["房地产"],
                )
            ],
        )
    )
    assert classify_completions.kwargs["stream"] is True
    assert classified.assignments[0].viewpoint_id == vid
    assert classified.assignments[0].topic_ids == [tid]

    synth_completions = FakeStreamingCompletions(
        [
            _stream_chunk('{"items": [{"label": "主要分歧", "text": "花旗与高盛存在差异", '),
            _stream_chunk(f'"viewpoint_ids": ["{vid}"]}}]}}'),
        ]
    )
    synthesized = OpenAICompatibleProvider(
        SimpleNamespace(chat=SimpleNamespace(completions=synth_completions)),
        "deepseek-test",
    ).synthesize_topic(TopicSynthesisRequest(topic_name="房地产", topic_description="", viewpoints=[]))
    assert synth_completions.kwargs["stream"] is True
    assert synthesized.items[0].label == "主要分歧"


