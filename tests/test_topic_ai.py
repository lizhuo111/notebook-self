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


def test_reanalyze_enqueues_fresh_classify_topics_job_and_reclassifies(
    engine, principal_factory, content_factory
):
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    principal = principal_factory()
    jobs = JobService(factory)
    content = content_factory(content_type="video", title="重分析测试")
    _seed_transcript_video(factory, principal, content)
    topic_id = ResearchTopicService(factory, jobs).create_topic(
        principal, ResearchTopicCreate(name="财政政策", auto_backfill=False)
    ).topic.id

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

    class AlwaysMatchProvider:
        provider = "fake"
        model = "fake-model"

        def classify_topics(self, request):
            return TopicClassificationResult(
                assignments=[ViewpointAssignment(viewpoint_id=vp.id, topic_ids=[topic_id]) for vp in request.viewpoints]
            )

    analysis_service = AnalysisService(factory, provider=SimpleAnalyzeProvider())
    ai_service = TopicAIService(factory, classification_provider=AlwaysMatchProvider())
    analyze_handler = AnalyzeHandler(analysis_service, job_service=jobs)
    classify_handler = ClassifyTopicsHandler(ai_service)

    j1 = jobs.enqueue(principal, "analyze", f"analyze:{content.id}:1", content_id=content.id)
    analyze_handler(j1)
    with factory() as session:
        cjob1 = session.scalar(select(Job).where(Job.kind == "classify_topics"))
        assert cjob1 is not None
    classify_handler(cjob1)
    with factory() as session:
        stored = session.get(Job, cjob1.id)
        stored.status = "succeeded"
        session.commit()
        assert session.query(ViewpointTopic).filter_by(topic_id=topic_id, excluded=False).count() == 1

    # Re-analyze same video with force=True while topic set is unchanged
    j2 = jobs.enqueue(principal, "analyze", f"reanalyze:{content.id}:2", content_id=content.id, payload={"force": True})
    analyze_handler(j2)
    with factory() as session:
        cjobs = session.scalars(select(Job).where(Job.kind == "classify_topics").order_by(Job.created_at)).all()
    assert len(cjobs) == 2
    classify_handler(cjobs[1])
    with factory() as session:
        assert session.query(ViewpointTopic).filter_by(topic_id=topic_id, excluded=False).count() == 1


def test_reconcile_batch_skips_deleted_viewpoints_and_deleted_topics_without_fk_error(
    tmp_path, principal_factory, content_factory
):
    from sqlalchemy import create_engine, delete as sa_delete, event
    from src.db.base import Base
    from src.db.models import Source, User

    db_engine = create_engine(f"sqlite:///{(tmp_path / 'fk_race.db').as_posix()}")

    @event.listens_for(db_engine, "connect")
    def _enable_fk(dbapi_connection, _record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(db_engine)
    factory = sessionmaker(bind=db_engine, expire_on_commit=False)

    with factory() as session:
        user = User(display_name="Local User", is_local=True)
        session.add(user)
        session.flush()
        principal = __import__("src.schemas.auth", fromlist=["Principal"]).Principal(
            user_id=user.id, display_name=user.display_name
        )
        src = Source(platform="bilibili", external_id="s-fk", canonical_url="https://b.test/s", name="博主")
        session.add(src)
        session.flush()
        c1 = __import__("src.db.models", fromlist=["Content"]).Content(
            source_id=src.id,
            platform="bilibili",
            external_id="v1",
            canonical_url="https://b.test/v1",
            title="视频1",
            content_type="video",
        )
        c2 = __import__("src.db.models", fromlist=["Content"]).Content(
            source_id=src.id,
            platform="bilibili",
            external_id="v2",
            canonical_url="https://b.test/v2",
            title="视频2",
            content_type="video",
        )
        session.add_all([c1, c2])
        session.flush()
        session.add_all([LibraryItem(user_id=user.id, content_id=c1.id), LibraryItem(user_id=user.id, content_id=c2.id)])
        vp1 = persist_viewpoint(session, principal, c1, topic_label="将被删")
        vp2 = persist_viewpoint(session, principal, c2, topic_label="保留")
        topic = ResearchTopic(user_id=user.id, name="测试议题", normalized_name="测试议题")
        session.add(topic)
        session.commit()
        vp1_id, vp2_id, topic_id, c1_id, c2_id = vp1.id, vp2.id, topic.id, c1.id, c2.id

    class DeleteMidRunProvider:
        provider = "fake"
        model = "fake-model"

        def __init__(self, delete_topic: bool = False):
            self.delete_topic = delete_topic

        def classify_topics(self, request):
            if self.delete_topic:
                ResearchTopicService(factory).delete_topic(principal, topic_id)
            else:
                from src.services.content_queries import ContentQueryService

                ContentQueryService(factory).delete_content(principal, c1_id)
            return TopicClassificationResult(
                assignments=[
                    ViewpointAssignment(viewpoint_id=vp.id, topic_ids=[request.topics[0].id])
                    for vp in request.viewpoints
                ]
            )

    # 1) Viewpoint deleted mid-backfill -> must not raise FK IntegrityError; vp2 still linked
    TopicAIService(factory, classification_provider=DeleteMidRunProvider(delete_topic=False)).backfill_topic(
        principal, topic_id
    )
    with factory() as session:
        rows = session.scalars(select(ViewpointTopic)).all()
        assert [r.viewpoint_id for r in rows] == [vp2_id]

    # 2) Topic deleted mid-classify_content -> must not raise FK IntegrityError
    TopicAIService(factory, classification_provider=DeleteMidRunProvider(delete_topic=True)).classify_content(
        principal, c2_id
    )
    with factory() as session:
        assert session.scalars(select(ViewpointTopic)).all() == []
    db_engine.dispose()


def test_openai_classify_topics_single_topic_uses_short_indices_and_matched_array():
    from types import SimpleNamespace
    from src.adapters.llm.openai_compatible import OpenAICompatibleProvider
    from src.schemas.analysis import AnalysisValidationError
    from src.schemas.research_topics import (
        ClassificationTopicInput,
        ClassificationViewpointInput,
        TopicClassificationRequest,
    )

    t1 = uuid4()
    v1, v2, v3 = uuid4(), uuid4(), uuid4()
    captured = []

    class FakeCompletions:
        def __init__(self, payload: str):
            self.payload = payload

        def create(self, **kwargs):
            captured.append(kwargs)
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=self.payload))])

    req = TopicClassificationRequest(
        topics=[ClassificationTopicInput(id=t1, name="A股", description="融资融券与稳市")],
        viewpoints=[
            ClassificationViewpointInput(id=v1, content_title="视频1", topic_label="保证金下调", statement="杠杆提升"),
            ClassificationViewpointInput(id=v2, content_title="视频2", topic_label="巴西政治", statement="南美循环"),
            ClassificationViewpointInput(id=v3, content_title="视频3", topic_label="非银流动性", statement="央行工具箱"),
        ],
    )
    client = SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions('{"matched": [1, 3]}')))
    result = OpenAICompatibleProvider(client, "deepseek-v4.1-flash-1017").classify_topics(req)

    user_msg = captured[0]["messages"][1]["content"]
    assert str(t1) not in user_msg
    assert str(v1) not in user_msg
    assert {a.viewpoint_id: a.topic_ids for a in result.assignments} == {v1: [t1], v3: [t1]}

    bad_client = SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions('{"matched": [99]}')))
    with pytest.raises(AnalysisValidationError):
        OpenAICompatibleProvider(bad_client, "deepseek-v4.1-flash-1017").classify_topics(req)


def test_openai_classify_topics_multi_topic_uses_short_indices_and_only_matched_entries():
    from types import SimpleNamespace
    from src.adapters.llm.openai_compatible import OpenAICompatibleProvider
    from src.schemas.analysis import AnalysisValidationError
    from src.schemas.research_topics import (
        ClassificationTopicInput,
        ClassificationViewpointInput,
        TopicClassificationRequest,
    )

    t1, t2 = uuid4(), uuid4()
    v1, v2 = uuid4(), uuid4()
    captured = []

    class FakeCompletions:
        def __init__(self, payload: str):
            self.payload = payload

        def create(self, **kwargs):
            captured.append(kwargs)
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=self.payload))])

    req = TopicClassificationRequest(
        topics=[
            ClassificationTopicInput(id=t1, name="A股", description="流动性"),
            ClassificationTopicInput(id=t2, name="内需", description="消费与财政"),
        ],
        viewpoints=[
            ClassificationViewpointInput(id=v1, content_title="视频1", topic_label="巴西", statement="南美政治"),
            ClassificationViewpointInput(id=v2, content_title="视频2", topic_label="稳市与内需", statement="双轮驱动"),
        ],
    )
    client = SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions('{"matches": {"2": [1, 2]}}')))
    result = OpenAICompatibleProvider(client, "deepseek-v4.1-flash-1017").classify_topics(req)

    user_msg = captured[0]["messages"][1]["content"]
    assert str(t1) not in user_msg
    assert str(v2) not in user_msg
    assert {a.viewpoint_id: a.topic_ids for a in result.assignments} == {v2: [t1, t2]}

    bad_client = SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions('{"matches": {"2": [9]}}')))
    with pytest.raises(AnalysisValidationError):
        OpenAICompatibleProvider(bad_client, "deepseek-v4.1-flash-1017").classify_topics(req)
