from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from src.api.app import create_app
from src.api.deps import get_current_principal
from src.core.errors import DomainValidationError
from src.db.models import Analysis, Job, LibraryItem, ResearchTopic, Transcript, TranscriptSegment, Viewpoint, ViewpointTopic
from src.jobs.service import JobService
from src.pipeline.analyze import AnalyzeHandler
from src.pipeline.topics import BackfillTopicHandler, ClassifyTopicsHandler
from src.schemas.analysis import AnalysisResult, EvidenceInput, ViewpointInput
from src.schemas.research_topics import (
    ResearchTopicCreate,
    TopicClassificationResult,
    TopicSynthesisItem,
    TopicSynthesisResult,
    ViewpointAssignment,
)
from src.services.analysis import AnalysisService
from src.services.research_topics import ResearchTopicService
from src.services.topic_ai import TopicAIService
from tests.viewpoint_helpers import persist_viewpoint


def _seed_transcript_video(factory, principal, content, text="财政政策仍有发力空间"):
    with factory() as session:
        attached = session.merge(content)
        session.add(LibraryItem(user_id=principal.user_id, content_id=attached.id))
        tr = Transcript(content_id=attached.id, text=text, provider="fake", model="fake")
        session.add(tr)
        session.flush()
        session.add(TranscriptSegment(transcript_id=tr.id, index=0, start_ms=0, end_ms=5000, text=text))
        session.commit()


def test_analyze_enqueues_classify_topics_only_when_topics_exist_and_failure_is_isolated(
    engine, principal_factory, content_factory
):
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    principal = principal_factory()
    jobs = JobService(factory)
    c1 = content_factory(content_type="video", title="视频1")
    c2 = content_factory(content_type="video", title="视频2")
    _seed_transcript_video(factory, principal, c1)
    _seed_transcript_video(factory, principal, c2)

    class SimpleAnalyzeProvider:
        provider = "fake"
        model = "fake-model"

        def analyze(self, request):
            return AnalysisResult(
                summary="摘要",
                core_takeaway="财政政策仍有空间",
                viewpoints=[
                    ViewpointInput(
                        type="interpretation",
                        topic_label="财政发力空间",
                        statement="财政政策仍有发力空间",
                        evidence=[EvidenceInput(evidence_id="segment:0", quote="财政政策仍有发力空间")],
                    )
                ],
            )

    analysis_service = AnalysisService(factory, provider=SimpleAnalyzeProvider())
    handler = AnalyzeHandler(analysis_service, job_service=jobs)

    j1 = jobs.enqueue(principal, "analyze", f"analyze:{c1.id}", content_id=c1.id)
    handler(j1)
    with factory() as session:
        assert session.query(Job).filter_by(kind="classify_topics").count() == 0

    ResearchTopicService(factory, jobs).create_topic(
        principal, ResearchTopicCreate(name="财政政策", auto_backfill=False)
    )
    j2 = jobs.enqueue(principal, "analyze", f"analyze:{c2.id}", content_id=c2.id)
    handler(j2)
    with factory() as session:
        classify_jobs = session.scalars(select(Job).where(Job.kind == "classify_topics")).all()
        assert len(classify_jobs) == 1
        assert classify_jobs[0].content_id == c2.id

    class BrokenClassifyProvider:
        provider = "fake"
        model = "fake-model"

        def classify_topics(self, request):
            raise RuntimeError("LLM upstream timeout")

    ai_service = TopicAIService(factory, classification_provider=BrokenClassifyProvider())
    with pytest.raises(RuntimeError, match="timeout"):
        ClassifyTopicsHandler(ai_service)(classify_jobs[0])

    # Content and viewpoints remain intact despite classification failure
    with factory() as session:
        vps = session.scalars(select(Viewpoint).where(Viewpoint.content_id == c2.id)).all()
        assert len(vps) == 1


def test_backfill_prunes_stale_ai_links_per_batch_and_never_overrides_user_tombstone(
    engine, principal_factory, content_factory
):
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    principal = principal_factory()
    content = content_factory(title="测试视频")
    with factory() as session:
        attached = session.merge(content)
        session.add(LibraryItem(user_id=principal.user_id, content_id=attached.id))
        analysis = Analysis(
            user_id=principal.user_id,
            content_id=attached.id,
            summary="摘要",
            provider="fake",
            model="fake",
            prompt_version="v2",
            schema_version="v1",
            input_hash="h" * 64,
        )
        session.add(analysis)
        session.flush()
        vp1 = persist_viewpoint(session, principal, attached, topic_label="旧AI误归类", position=0, analysis=analysis)
        vp2 = persist_viewpoint(session, principal, attached, topic_label="用户手动排除", position=1, analysis=analysis)
        vp3 = persist_viewpoint(session, principal, attached, topic_label="新命中观点", position=2, analysis=analysis)
        vp4 = persist_viewpoint(session, principal, attached, topic_label="用户手动加入", position=3, analysis=analysis)
        topic = ResearchTopic(user_id=principal.user_id, name="A股流动性", normalized_name="a股流动性")
        session.add(topic)
        session.flush()
        session.add_all(
            [
                ViewpointTopic(user_id=principal.user_id, viewpoint_id=vp1.id, topic_id=topic.id, assigned_by="ai", excluded=False),
                ViewpointTopic(user_id=principal.user_id, viewpoint_id=vp2.id, topic_id=topic.id, assigned_by="user", excluded=True),
                ViewpointTopic(user_id=principal.user_id, viewpoint_id=vp4.id, topic_id=topic.id, assigned_by="user", excluded=False),
            ]
        )
        session.commit()
        topic_id = topic.id
        vp1_id, vp2_id, vp3_id, vp4_id = vp1.id, vp2.id, vp3.id, vp4.id

    class SelectiveProvider:
        provider = "fake"
        model = "fake-model"

        def classify_topics(self, request):
            return TopicClassificationResult(
                assignments=[
                    ViewpointAssignment(viewpoint_id=vp2_id, topic_ids=[topic_id]),
                    ViewpointAssignment(viewpoint_id=vp3_id, topic_ids=[topic_id]),
                ]
            )

    ai_service = TopicAIService(factory, classification_provider=SelectiveProvider())
    ai_service.backfill_topic(principal, topic_id)

    with factory() as session:
        rows = {
            row.viewpoint_id: (row.assigned_by, row.excluded)
            for row in session.scalars(select(ViewpointTopic).where(ViewpointTopic.topic_id == topic_id)).all()
        }
    assert vp1_id not in rows  # stale AI link pruned
    assert rows[vp2_id] == ("user", True)  # tombstone preserved
    assert rows[vp3_id] == ("ai", False)  # newly matched added
    assert rows[vp4_id] == ("user", False)  # manual user link preserved


def test_classify_rejects_unknown_ids_from_llm(engine, principal_factory, content_factory):
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    principal = principal_factory()
    content = content_factory()
    with factory() as session:
        attached = session.merge(content)
        session.add(LibraryItem(user_id=principal.user_id, content_id=attached.id))
        vp = persist_viewpoint(session, principal, attached, topic_label="测试")
        topic = ResearchTopic(user_id=principal.user_id, name="宏观", normalized_name="宏观")
        session.add(topic)
        session.commit()
        vp_id = vp.id

    class HallucinatingProvider:
        provider = "fake"
        model = "fake-model"

        def classify_topics(self, request):
            return TopicClassificationResult(
                assignments=[ViewpointAssignment(viewpoint_id=vp_id, topic_ids=[uuid4()])]
            )

    ai_service = TopicAIService(factory, classification_provider=HallucinatingProvider())
    with pytest.raises(DomainValidationError):
        ai_service.classify_content(principal, content.id)

    with factory() as session:
        assert session.scalars(select(ViewpointTopic)).all() == []


def test_synthesize_caches_by_fingerprint_validates_citations_and_recomputes_on_force(
    engine, principal_factory, content_factory
):
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    principal = principal_factory()
    content = content_factory(published_at=datetime(2026, 11, 30, 3, 0, tzinfo=UTC))
    with factory() as session:
        attached = session.merge(content)
        session.add(LibraryItem(user_id=principal.user_id, content_id=attached.id))
        vp = persist_viewpoint(session, principal, attached, topic_label="保证金下调")
        session.commit()
        vp_id = vp.id

    topic_service = ResearchTopicService(factory)
    topic_id = topic_service.create_topic(
        principal, ResearchTopicCreate(name="A股流动性", seed_viewpoint_id=vp_id, auto_backfill=False)
    ).topic.id

    class FakeSynthProvider:
        provider = "fake"
        model = "fake-synth"

        def __init__(self):
            self.calls = 0
            self.bad_id = False

        def synthesize_topic(self, request):
            self.calls += 1
            cited = uuid4() if self.bad_id else vp_id
            return TopicSynthesisResult(
                items=[TopicSynthesisItem(label="演变主线", text="政策逐步加码", viewpoint_ids=[cited])]
            )

    synth_provider = FakeSynthProvider()
    ai_service = TopicAIService(factory, synthesis_provider=synth_provider)

    app = create_app()
    app.state.research_topic_service = topic_service
    app.state.topic_ai_service = ai_service
    app.dependency_overrides[get_current_principal] = lambda: principal

    with TestClient(app) as client:
        first = client.post(f"/api/v1/research-topics/{topic_id}/synthesize", json={"force": False})
        assert first.status_code == 200, first.text
        assert synth_provider.calls == 1
        assert first.json()["items"][0]["label"] == "演变主线"

        second = client.post(f"/api/v1/research-topics/{topic_id}/synthesize", json={"force": False})
        assert second.status_code == 200
        assert synth_provider.calls == 1  # cached!

        forced = client.post(f"/api/v1/research-topics/{topic_id}/synthesize", json={"force": True})
        assert forced.status_code == 200
        assert synth_provider.calls == 2

        synth_provider.bad_id = True
        invalid = client.post(f"/api/v1/research-topics/{topic_id}/synthesize", json={"force": True})
        assert invalid.status_code == 422
