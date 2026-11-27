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
    # 1 contents + 1 analyses + 1 viewpoints + 1 batched evidence = 4 queries (not 24).
    assert len(executed) <= 5

