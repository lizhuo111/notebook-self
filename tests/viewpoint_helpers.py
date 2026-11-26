from __future__ import annotations

from src.db.models import Analysis, Evidence, Viewpoint
from src.schemas.analysis import normalize_topic


def persist_viewpoint(
    session,
    principal,
    content,
    *,
    topic_label="财政 政策",
    statement="当前研判",
    viewpoint_type="prediction",
    position=0,
    analysis=None,
):
    if analysis is None:
        analysis = Analysis(
            user_id=principal.user_id,
            content_id=content.id,
            summary="摘要",
            provider="fake",
            model="fake-model",
            prompt_version="v1",
            schema_version="v1",
            input_hash="a" * 64,
        )
        session.add(analysis)
        session.flush()
    viewpoint = Viewpoint(
        analysis_id=analysis.id,
        user_id=principal.user_id,
        content_id=content.id,
        type=viewpoint_type,
        topic_key=normalize_topic(topic_label),
        topic_label=topic_label,
        statement=statement,
        rationale=None,
        subject=[],
        direction=None,
        time_range_start=None,
        time_range_end=None,
        conditions=[],
        uncertainty=None,
        position=position,
    )
    session.add(viewpoint)
    session.flush()
    evidence_key = "segment:0" if content.content_type == "video" else "paragraph:0"
    session.add(
        Evidence(
            viewpoint_id=viewpoint.id,
            evidence_key=evidence_key,
            paragraph_index=None if content.content_type == "video" else 0,
            start_ms=100 if content.content_type == "video" else None,
            end_ms=1000 if content.content_type == "video" else None,
            quote="原文",
            source_url=content.canonical_url,
        )
    )
    session.flush()
    return viewpoint


def valid_update(**overrides):
    from src.schemas.viewpoints import ViewpointUpdate

    values = {
        "type": "prediction",
        "topic_label": "财政 政策",
        "statement": "修订后的观点",
        "rationale": "修订后的论据",
        "subject": ["财政", "内需"],
        "direction": "conditional",
        "time_range_start": "2027 年",
        "time_range_end": None,
        "conditions": ["收入增长"],
        "uncertainty": "执行节奏仍不确定",
        "evidence": [{"evidence_id": "segment:0", "quote": "原文"}],
    }
    values.update(overrides)
    return ViewpointUpdate(**values)
