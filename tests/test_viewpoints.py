from __future__ import annotations

from datetime import UTC, date, datetime

import pytest
from sqlalchemy import inspect, select
from sqlalchemy.orm import sessionmaker

from src.db.models import DailyBrief, Evidence, LibraryItem, Transcript, TranscriptSegment, Viewpoint
from src.schemas.analysis import AnalysisValidationError
from src.services.viewpoints import ViewpointService
from tests.viewpoint_helpers import persist_viewpoint, valid_update


@pytest.fixture()
def viewpoint_setup(engine, principal_factory, content_factory):
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    principal = principal_factory()
    content = content_factory()
    with factory() as session:
        session.add(LibraryItem(user_id=principal.user_id, content_id=content.id))
        transcript = Transcript(content_id=content.id, text="原始转写", provider="fake", model="fake")
        session.add(transcript)
        session.flush()
        segment = TranscriptSegment(
            transcript_id=transcript.id, index=0, start_ms=100, end_ms=1000, text="原文段落"
        )
        session.add(segment)
        session.flush()
        viewpoint = persist_viewpoint(session, principal, content)
        viewpoint.evidence[0].transcript_segment_id = segment.id
        session.add(DailyBrief(user_id=principal.user_id, brief_date=date(2026, 11, 26), input_fingerprint="initial"))
        session.commit()
        transcript_id = transcript.id
    return factory, principal, content, viewpoint, transcript_id, ViewpointService(factory)


def test_update_overwrites_current_row_without_history_and_preserves_original(viewpoint_setup):
    factory, principal, content, viewpoint, transcript_id, service = viewpoint_setup
    original_url = content.canonical_url

    updated = service.update(principal, viewpoint.id, valid_update())

    assert updated.id == viewpoint.id
    assert updated.edited_by_user is True
    with factory() as session:
        assert session.query(Viewpoint).count() == 1
        assert not inspect(session.get_bind()).has_table("viewpoint_versions")
        saved = session.get(Viewpoint, viewpoint.id)
        assert saved.statement == "修订后的观点"
        assert saved.topic_key == "财政 政策"
        assert saved.conditions == ["收入增长"]
        evidence = session.scalars(select(Evidence)).one()
        assert evidence.quote == "原文"
        assert evidence.start_ms == 100
        assert evidence.end_ms == 1000
        assert session.get(Transcript, transcript_id).text == "原始转写"
        brief = session.scalar(select(DailyBrief))
        assert brief is not None
        assert brief.is_stale is False
    with factory() as session:
        assert session.get(type(content), content.id).canonical_url == original_url


def test_update_rejects_invalid_replacement_evidence(viewpoint_setup):
    factory, principal, content, viewpoint, transcript_id, service = viewpoint_setup

    with pytest.raises(AnalysisValidationError):
        service.update(principal, viewpoint.id, valid_update(evidence=[{"evidence_id": "segment:0", "quote": "伪造引文"}]))
    with pytest.raises(AnalysisValidationError):
        service.update(principal, viewpoint.id, valid_update(evidence=[{"evidence_id": "paragraph:0", "quote": "原文"}]))

    with factory() as session:
        assert session.get(Viewpoint, viewpoint.id).edited_by_user is False
        assert session.get(Viewpoint, viewpoint.id).statement == "当前研判"
        assert session.query(Evidence).count() == 1


def test_comparison_uses_nearest_exact_topic_and_last_position(
    engine, principal_factory, content_factory, source_factory
):
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    principal = principal_factory()
    source = source_factory()
    current = content_factory(
        source=source,
        content_type="article",
        published_at=datetime(2026, 11, 25, tzinfo=UTC),
        extra_metadata={"paragraphs": ["当前原文"]},
    )
    nearest = content_factory(
        source=source,
        content_type="article",
        published_at=datetime(2026, 11, 24, tzinfo=UTC),
        extra_metadata={"paragraphs": ["最近原文"]},
    )
    older = content_factory(
        source=source,
        content_type="article",
        published_at=datetime(2026, 11, 23, tzinfo=UTC),
        extra_metadata={"paragraphs": ["较早原文"]},
    )
    fuzzy = content_factory(
        source=source,
        content_type="article",
        published_at=datetime(2026, 11, 24, tzinfo=UTC),
        extra_metadata={"paragraphs": ["模糊主题原文"]},
    )
    with factory() as session:
        session.add_all(
            [
                LibraryItem(user_id=principal.user_id, content_id=item.id)
                for item in (current, nearest, older, fuzzy)
            ]
        )
        current_viewpoint = persist_viewpoint(session, principal, current, topic_label=" 财政   政策 ")
        nearest_analysis = persist_viewpoint(session, principal, nearest, statement="同一内容的第一条").analysis
        expected = persist_viewpoint(
            session,
            principal,
            nearest,
            statement="同一内容的最后一条",
            position=1,
            analysis=nearest_analysis,
        )
        persist_viewpoint(session, principal, older, statement="不应跨过最近内容")
        persist_viewpoint(session, principal, fuzzy, topic_label="财政政策宽松", statement="不匹配")
        session.commit()
        current_id, expected_id = current_viewpoint.id, expected.id

    comparison = ViewpointService(factory).compare(principal, current_id)

    assert comparison.previous.id == expected_id
    assert comparison.previous.statement == "同一内容的最后一条"
    assert comparison.current.id == current_id
    assert comparison.previous.evidence[0].quote == "原文"
    assert comparison.current.evidence[0].quote == "原文"


def test_comparison_has_no_fuzzy_or_non_prediction_match(viewpoint_setup):
    factory, principal, content, viewpoint, transcript_id, service = viewpoint_setup

    assert service.compare(principal, viewpoint.id) is None
    with factory() as session:
        saved = session.get(Viewpoint, viewpoint.id)
        saved.type = "interpretation"
        session.commit()
    assert service.compare(principal, viewpoint.id) is None
