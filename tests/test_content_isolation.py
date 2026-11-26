from __future__ import annotations

from datetime import datetime

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from src.adapters.articles.base import ArticleDocument
from src.db.models import Content, Job, LibraryItem, Source
from src.jobs.service import JobService
from src.schemas.auth import Principal
from src.services.imports import ImportService


class FakeExtractor:
    def extract(self, url):
        return ArticleDocument(
            url=url,
            title="公开文章",
            author="公开机构",
            published_at=datetime.fromisoformat("2026-11-25T00:00:00+00:00"),
            paragraphs=["公开段落一", "公开段落二"],
        )


@pytest.fixture()
def import_service(engine):
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    return ImportService(factory, FakeExtractor(), JobService(factory))


@pytest.fixture()
def principal_b(user_factory):
    user = user_factory("Second User")
    return Principal(user_id=user.id, display_name=user.display_name)


def test_public_url_is_shared_but_each_user_gets_library_and_analysis(
    import_service, principal_factory, principal_b
):
    principal_a = principal_factory()

    first = import_service.import_wechat(principal_a, "https://mp.weixin.qq.com/s/shared")
    second = import_service.import_wechat(principal_b, "https://mp.weixin.qq.com/s/shared")

    assert first.id == second.id
    assert first.visibility == "public"
    assert first.owner_user_id is None
    with import_service.session_factory() as session:
        assert session.query(Content).count() == 1
        memberships = session.scalars(select(LibraryItem)).all()
        assert {membership.user_id for membership in memberships} == {principal_a.user_id, principal_b.user_id}
        jobs = session.scalars(select(Job)).all()
        assert {job.user_id for job in jobs} == {principal_a.user_id, principal_b.user_id}
        assert all(job.kind == "analyze" for job in jobs)


def test_private_import_cannot_be_read_or_reused_by_other_user(
    import_service, principal_factory, principal_b
):
    principal_a = principal_factory()

    content_a = import_service.import_local(principal_a, "note.txt", "第一段\n第二段", "个人材料")
    repeated_a = import_service.import_local(principal_a, "note.txt", "第一段\n第二段", "个人材料")
    content_b = import_service.import_local(principal_b, "note.txt", "第一段\n第二段", "个人材料")

    assert repeated_a.id == content_a.id
    assert content_b.id != content_a.id
    assert content_b.owner_user_id == principal_b.user_id
    assert import_service.get_for_principal(principal_b, content_a.id) is None
    assert import_service.get_for_principal(principal_a, content_a.id).id == content_a.id
    with import_service.session_factory() as session:
        assert session.query(Content).count() == 2
        assert session.query(LibraryItem).count() == 2
        assert session.query(Job).count() == 2
        sources = session.scalars(select(Source)).all()
        assert {source.owner_user_id for source in sources} == {principal_a.user_id, principal_b.user_id}
        assert all(source.visibility == "private" for source in sources)
