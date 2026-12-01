from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from src.db.models import Job, LibraryItem, Transcript, TranscriptSegment
from src.schemas.auth import Principal
from src.schemas.contents import ContentFilters
from src.services.content_queries import ContentNotFoundError, ContentQueryService
from tests.viewpoint_helpers import persist_viewpoint


@pytest.fixture()
def query_setup(engine, principal_factory, source_factory):
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    principal = principal_factory()
    source = source_factory()
    return factory, principal, source, ContentQueryService(factory)


def test_keyset_pagination_is_stable_at_equal_publication_timestamps(
    query_setup, content_factory, source_factory
):
    factory, principal, source, service = query_setup
    published_at = datetime(2026, 11, 25, 12, tzinfo=UTC)
    contents = [content_factory(source=source, published_at=published_at) for _ in range(60)]
    unlisted = content_factory(source=source, published_at=published_at, title="未加入当前用户内容库")
    with factory() as session:
        session.add_all([LibraryItem(user_id=principal.user_id, content_id=content.id) for content in contents])
        session.commit()

    first = service.list(principal, ContentFilters(), limit=50)
    second = service.list(principal, ContentFilters(), cursor=first.next_cursor, limit=50)

    assert len(first.items) == 50
    assert len(second.items) == 10
    assert second.next_cursor is None
    identifiers = [item.id for item in [*first.items, *second.items]]
    assert len(set(identifiers)) == 60
    assert unlisted.id not in identifiers
    assert identifiers == sorted(identifiers, reverse=True)
    filtered = service.list(principal, ContentFilters(source_id=source.id), limit=50)
    assert len(filtered.items) == 50
    assert service.list(principal, ContentFilters(source_id=source_factory().id)).items == []
    with pytest.raises(ValueError, match="游标"):
        service.list(principal, ContentFilters(), cursor="not-a-valid-cursor")


def test_search_detail_and_ordered_evidence(query_setup, content_factory):
    factory, principal, source, service = query_setup
    content = content_factory(source=source, title="财政政策标题", language="zh")
    other = content_factory(source=source, title="不相关内容")
    with factory() as session:
        session.add_all(
            [
                LibraryItem(user_id=principal.user_id, content_id=content.id),
                LibraryItem(user_id=principal.user_id, content_id=other.id),
            ]
        )
        transcript = Transcript(content_id=content.id, text="消费修复转写", provider="fake", model="fake")
        session.add(transcript)
        session.flush()
        session.add_all(
            [
                TranscriptSegment(transcript_id=transcript.id, index=1, start_ms=1000, end_ms=2000, text="第二段"),
                TranscriptSegment(transcript_id=transcript.id, index=0, start_ms=0, end_ms=1000, text="第一段"),
            ]
        )
        first = persist_viewpoint(session, principal, content, statement="内需逐步修复")
        first.analysis.summary = "就业形势摘要"
        persist_viewpoint(session, principal, content, statement="财政执行节奏", position=1, analysis=first.analysis)
        session.commit()
        content_id = content.id

    for term in ("财政", "就业", "内需", "消费"):
        assert [item.id for item in service.list(principal, ContentFilters(search=term)).items] == [content_id]
    assert service.list(principal, ContentFilters(search="不存在的关键词")).items == []
    detail = service.get_detail(principal, content_id)
    assert detail.canonical_url == content.canonical_url
    assert [segment.index for segment in detail.transcript.segments] == [0, 1]
    assert len(detail.viewpoints) == 2
    assert detail.viewpoints[0].evidence[0].quote == "原文"
    assert detail.analysis.summary == "就业形势摘要"
    assert detail.unread is True


def test_search_does_not_match_another_users_analysis(query_setup, content_factory, user_factory):
    factory, principal, source, service = query_setup
    other_user = user_factory("Other Analyst")
    other = Principal(user_id=other_user.id, display_name=other_user.display_name)
    content = content_factory(source=source, title="双方共同收藏的公开视频")
    with factory() as session:
        session.add_all(
            [
                LibraryItem(user_id=principal.user_id, content_id=content.id),
                LibraryItem(user_id=other.user_id, content_id=content.id),
            ]
        )
        viewpoint = persist_viewpoint(session, principal, content, statement="他人的私有观点")
        viewpoint.user_id = other.user_id
        viewpoint.analysis.user_id = other.user_id
        viewpoint.analysis.summary = "他人的私有摘要"
        session.commit()

    assert service.list(principal, ContentFilters(search="他人的私有观点")).items == []
    assert service.list(principal, ContentFilters(search="他人的私有摘要")).items == []
    assert service.list(other, ContentFilters(search="他人的私有观点")).items[0].id == content.id


def test_private_and_unlisted_public_content_are_not_accessible_to_other_user(
    query_setup, content_factory, source_factory, user_factory
):
    factory, principal, source, service = query_setup
    other = user_factory("Second")
    other_principal = Principal(user_id=other.id, display_name=other.display_name)
    private_source = source_factory(
        platform="local",
        name="个人材料",
        visibility="private",
        owner_user_id=principal.user_id,
    )
    private = content_factory(
        source=private_source,
        platform="local",
        visibility="private",
        owner_user_id=principal.user_id,
    )
    public = content_factory(source=source)
    with factory() as session:
        session.add(LibraryItem(user_id=principal.user_id, content_id=private.id))
        session.commit()

    assert service.list(other_principal, ContentFilters()).items == []
    with pytest.raises(ContentNotFoundError):
        service.get_detail(other_principal, private.id)
    with pytest.raises(ContentNotFoundError):
        service.get_detail(other_principal, public.id)
    with pytest.raises(ContentNotFoundError):
        service.mark_read(other_principal, private.id)


def test_read_state_and_reanalysis_are_scoped_and_explicit(
    query_setup, content_factory, user_factory
):
    factory, principal, source, service = query_setup
    other = user_factory("Second")
    other_principal = Principal(user_id=other.id, display_name=other.display_name)
    content = content_factory(source=source)
    with factory() as session:
        session.add_all(
            [
                LibraryItem(user_id=principal.user_id, content_id=content.id),
                LibraryItem(user_id=other.id, content_id=content.id),
            ]
        )
        viewpoint = persist_viewpoint(session, principal, content)
        viewpoint.edited_by_user = True
        session.commit()

    with pytest.raises(Exception, match="force"):
        service.request_reanalysis(principal, content.id, force=False)
    job = service.request_reanalysis(principal, content.id, force=True)
    assert job.kind == "analyze"
    assert job.payload == {"force": True}
    assert job.status == "queued"
    assert service.request_reanalysis(principal, content.id, force=True).id == job.id

    service.mark_read(principal, content.id)
    with factory() as session:
        memberships = session.query(LibraryItem).all()
        assert all(item.read_at is not None for item in memberships if item.user_id == principal.user_id)
        assert all(item.read_at is None for item in memberships if item.user_id == other.id)
    with factory() as session:
        another = content_factory(source=source)
        session.add(LibraryItem(user_id=principal.user_id, content_id=another.id))
        session.commit()
    assert service.mark_all_read(principal, source.id) == 1
    with factory() as session:
        assert session.query(LibraryItem).filter_by(user_id=other.id).one().read_at is None


def test_content_list_batches_evidence_queries_without_n_plus_one(engine, query_setup, content_factory):
    from sqlalchemy import event

    factory, principal, source, service = query_setup
    for index in range(10):
        content = content_factory(source=source, title=f"内容 {index}")
        with factory() as session:
            session.add(LibraryItem(user_id=principal.user_id, content_id=content.id))
            first = persist_viewpoint(session, principal, content, topic_label=f"主题 {index} A", position=0)
            persist_viewpoint(session, principal, content, topic_label=f"主题 {index} B", position=1, analysis=first.analysis)
            session.commit()

    executed = []

    def count_queries(conn, cursor, statement, parameters, context, executemany):
        executed.append(statement)

    event.listen(engine, "before_cursor_execute", count_queries)
    try:
        page = service.list(principal, ContentFilters(), limit=50)
    finally:
        event.remove(engine, "before_cursor_execute", count_queries)

    assert len(page.items) == 10
    assert all(len(item.viewpoints) == 2 and len(item.viewpoints[0].evidence) == 1 for item in page.items)
    # 1 contents + 1 analyses + 1 viewpoints + 1 batched evidence + 1 batched topics + 1 batched jobs = 6 queries (O(1), not N+1).
    assert len(executed) <= 7


def test_delete_content_soft_deletes_cancels_jobs_and_prevents_auto_reingest(
    query_setup, content_factory
):
    from datetime import UTC, datetime

    from src.adapters.sources.base import DiscoveryPage
    from src.adapters.sources.registry import SourceRegistry
    from src.db.models import Analysis, Job, Viewpoint
    from src.jobs.service import JobService
    from src.services.sources import SourceService
    from tests.source_fakes import FakeSourceAdapter, make_video_item

    factory, principal, source, service = query_setup
    now = datetime(2026, 11, 30, 4, 0, tzinfo=UTC)
    adapter = FakeSourceAdapter()
    job_service = JobService(factory)
    source_service = SourceService(factory, SourceRegistry([adapter]), job_service)
    subscription = source_service.subscribe(principal, "https://www.youtube.com/@macro", lookback_days=7)
    adapter.pages = [DiscoveryPage([make_video_item("vid-del", now)], None)]
    discovered = source_service.discover_subscription(subscription.id, now)
    content = discovered.processable[0]

    with factory() as session:
        persist_viewpoint(session, principal, content)
        session.commit()

    deleted = service.delete_content(principal, content.id)
    assert deleted["deleted"] is True
    assert deleted["was_unread"] is True
    assert service.list(principal, ContentFilters()).items == []
    with pytest.raises(ContentNotFoundError):
        service.get_detail(principal, content.id)
    with factory() as session:
        assert session.query(Viewpoint).filter_by(content_id=content.id).count() == 0
        assert session.query(Analysis).filter_by(content_id=content.id).count() == 0
        dl_job = session.query(Job).filter_by(content_id=content.id, kind="download").one()
        assert dl_job.status == "cancelled"

    # Subsequent automatic discovery skips the deleted item instead of pulling it back.
    adapter.pages = [DiscoveryPage([make_video_item("vid-del", now)], None)]
    again = source_service.discover_subscription(subscription.id, now)
    assert again.processable == []
    assert service.list(principal, ContentFilters()).items == []

    # Explicit manual single-video import restores it.
    adapter.video = lambda url: make_video_item("vid-del", now)
    source_service.import_video(principal, "https://www.youtube.com/watch?v=vid-del")
    assert [item.id for item in service.list(principal, ContentFilters()).items] == [content.id]


def test_reanalyze_blocked_when_manual_topic_assignment_exists_without_force(
    engine, principal_factory, content_factory
):
    from sqlalchemy import select
    from sqlalchemy.orm import sessionmaker

    from src.db.models import Analysis, LibraryItem, ResearchTopic, Transcript, TranscriptSegment, Viewpoint, ViewpointTopic
    from src.schemas.analysis import AnalysisResult
    from src.services.analysis import AnalysisService, EditedAnalysisError

    factory = sessionmaker(bind=engine, expire_on_commit=False)
    principal = principal_factory()
    content = content_factory(content_type="video")
    with factory() as session:
        session.add(LibraryItem(user_id=principal.user_id, content_id=content.id))
        transcript = Transcript(content_id=content.id, text="原文", provider="fake", model="fake")
        session.add(transcript)
        session.flush()
        session.add(TranscriptSegment(transcript_id=transcript.id, index=0, start_ms=0, end_ms=1000, text="原文"))
        analysis = Analysis(
            user_id=principal.user_id,
            content_id=content.id,
            summary="旧摘要",
            provider="fake",
            model="fake",
            prompt_version="v1",
            schema_version="v1",
            input_hash="h" * 64,
        )
        session.add(analysis)
        session.flush()
        vp = Viewpoint(
            analysis_id=analysis.id,
            user_id=principal.user_id,
            content_id=content.id,
            type="interpretation",
            topic_key="topic",
            topic_label="Topic",
            statement="旧观点",
            edited_by_user=False,
            position=0,
        )
        topic = ResearchTopic(user_id=principal.user_id, name="A股流动性", normalized_name="a股流动性")
        session.add_all([vp, topic])
        session.flush()
        session.add(
            ViewpointTopic(
                user_id=principal.user_id,
                viewpoint_id=vp.id,
                topic_id=topic.id,
                assigned_by="user",
                excluded=True,
            )
        )
        session.commit()

    class SimpleProvider:
        provider = "fake"
        model = "fake"

        def analyze(self, request):
            return AnalysisResult(summary="新摘要", core_takeaway="新主观点", viewpoints=[])

    query_service = ContentQueryService(factory)
    analysis_service = AnalysisService(factory, provider=SimpleProvider())

    with pytest.raises(EditedAnalysisError):
        query_service.request_reanalysis(principal, content.id, force=False)
    with pytest.raises(EditedAnalysisError):
        analysis_service.analyze_content(principal, content.id, force=False)

    analysis_service.analyze_content(principal, content.id, force=True)
    with factory() as session:
        assert session.scalars(select(ViewpointTopic)).all() == []


def test_content_list_exposes_active_job_stage_progress_and_topic_ids(
    engine, principal_factory, content_factory
):
    from sqlalchemy.orm import sessionmaker

    from src.db.models import Analysis, LibraryItem, ResearchTopic, Viewpoint, ViewpointTopic
    from src.jobs.progress import JobProgressTracker
    from src.jobs.service import JobService

    factory = sessionmaker(bind=engine, expire_on_commit=False)
    principal = principal_factory()
    content = content_factory(content_type="video")
    tracker = JobProgressTracker()
    jobs = JobService(factory)

    with factory() as session:
        session.add(LibraryItem(user_id=principal.user_id, content_id=content.id))
        analysis = Analysis(
            user_id=principal.user_id,
            content_id=content.id,
            summary="摘要",
            core_takeaway="核心主观点",
            provider="fake",
            model="fake",
            prompt_version="v1",
            schema_version="v1",
            input_hash="h" * 64,
        )
        session.add(analysis)
        session.flush()
        vp = Viewpoint(
            analysis_id=analysis.id,
            user_id=principal.user_id,
            content_id=content.id,
            type="interpretation",
            topic_key="k",
            topic_label="标签",
            statement="观点",
            position=0,
        )
        topic_active = ResearchTopic(user_id=principal.user_id, name="议题A", normalized_name="议题a")
        topic_excluded = ResearchTopic(user_id=principal.user_id, name="议题B", normalized_name="议题b")
        session.add_all([vp, topic_active, topic_excluded])
        session.flush()
        session.add_all(
            [
                ViewpointTopic(
                    user_id=principal.user_id,
                    viewpoint_id=vp.id,
                    topic_id=topic_active.id,
                    assigned_by="ai",
                    excluded=False,
                ),
                ViewpointTopic(
                    user_id=principal.user_id,
                    viewpoint_id=vp.id,
                    topic_id=topic_excluded.id,
                    assigned_by="user",
                    excluded=True,
                ),
            ]
        )
        session.commit()
        active_topic_id = topic_active.id

    job = jobs.enqueue(principal, "transcribe", f"transcribe:{content.id}", content_id=content.id)
    with factory() as session:
        stored = session.get(Job, job.id)
        stored.status = "running"
        session.commit()
    tracker.update(job.id, phase="transcribing", label="正在转录", percent=64)

    service = ContentQueryService(factory, job_service=jobs, progress_tracker=tracker)
    page = service.list(principal, ContentFilters())
    assert len(page.items) == 1
    item = page.items[0]
    assert item.core_takeaway == "核心主观点"
    assert item.active_job_stage == "正在转录"
    assert item.active_job_progress == 64
    assert item.topic_ids == [active_topic_id]
    assert item.viewpoints[0].topic_ids == [active_topic_id]



