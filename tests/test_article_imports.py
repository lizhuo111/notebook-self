from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from src.adapters.articles.base import ArticleDocument
from src.adapters.articles.wechat import ArticleExtractionError, WeChatArticleExtractor
from src.api.app import create_app
from src.api.deps import get_current_principal
from src.db.models import Job
from src.jobs.service import JobService
from src.services.imports import ImportService


@pytest.fixture()
def session_factory(engine):
    return sessionmaker(bind=engine, expire_on_commit=False)


@pytest.fixture()
def document():
    return ArticleDocument(
        url="https://mp.weixin.qq.com/s/article-1",
        title="财政政策观察",
        author="宏观研究所",
        published_at=datetime.fromisoformat("2026-11-25T08:30:00+08:00"),
        paragraphs=["财政政策需要观察执行节奏。", "收入情况会影响政策效果。"],
    )


class FakeExtractor:
    def __init__(self, document):
        self.document = document

    def extract(self, url):
        if url.endswith("blocked"):
            raise ArticleExtractionError("公众号要求访问验证，请稍后重试或手动导入 HTML")
        return self.document


@pytest.fixture()
def import_service(session_factory, document):
    return ImportService(session_factory, FakeExtractor(document), JobService(session_factory))


def test_wechat_extractor_keeps_paragraphs_and_metadata():
    html = Path("tests/fixtures/wechat_article.html").read_text(encoding="utf-8")

    document = WeChatArticleExtractor().parse(html, "https://mp.weixin.qq.com/s/article-1")

    assert document.title == "财政政策的三个观察点"
    assert document.author == "宏观研究所"
    assert document.published_at == datetime.fromisoformat("2026-11-25T08:30:00+08:00")
    assert document.paragraphs == [
        "第一段：财政扩张需要观察执行节奏。",
        "第二段：若收入偏弱，政策效果仍有不确定性。",
    ]


def test_blocked_wechat_page_has_actionable_error():
    with pytest.raises(ArticleExtractionError, match="手动导入"):
        WeChatArticleExtractor().parse(
            "<html><body>环境异常，完成验证后即可继续访问</body></html>",
            "https://mp.weixin.qq.com/s/blocked",
        )


def test_local_html_becomes_private_plain_text_and_reuses_import(import_service, principal_factory):
    principal = principal_factory()

    first = import_service.import_local(
        principal,
        "会议笔记.html",
        "<h1>内部标题</h1><p>第一段</p><script>不应保存</script><p>第二段</p>",
        "个人材料",
    )
    second = import_service.import_local(
        principal,
        "另一个名字.html",
        "<p>第一段</p><p>第二段</p>",
        "个人材料",
    )

    assert first.id == second.id
    assert first.visibility == "private"
    assert first.owner_user_id == principal.user_id
    assert first.title == "会议笔记"
    assert first.body_text == "第一段\n\n第二段"
    assert first.extra_metadata["paragraphs"] == ["第一段", "第二段"]
    assert "<p>" not in first.body_text
    assert "不应保存" not in first.body_text
    with import_service.session_factory() as session:
        jobs = session.scalars(select(Job)).all()
        assert len(jobs) == 1
        assert jobs[0].kind == "analyze"
        assert jobs[0].content_id == first.id


def test_import_api_returns_each_batch_result_and_accepts_utf8_upload(
    session_factory, import_service, principal_factory
):
    app = create_app(import_service=import_service)
    app.dependency_overrides[get_current_principal] = principal_factory
    with TestClient(app) as client:
        batch = client.post(
            "/api/v1/imports/wechat",
            json={"urls": ["https://mp.weixin.qq.com/s/article-1", "https://mp.weixin.qq.com/s/blocked"]},
        )
        upload = client.post(
            "/api/v1/imports/local",
            data={"source_name": "线下资料"},
            files={"file": ("笔记.txt", "第一段\n第二段".encode("utf-8"), "text/plain")},
        )

    assert batch.status_code == 200, batch.text
    results = batch.json()
    assert results[0]["content"]["title"] == "财政政策观察"
    assert results[0]["error"] is None
    assert results[1]["content"] is None
    assert "手动导入" in results[1]["error"]
    assert upload.status_code == 201, upload.text
    assert upload.json()["visibility"] == "private"
    assert "html" not in upload.json()


def test_changed_wechat_article_does_not_invalidate_existing_evidence(import_service, document, principal_factory):
    from src.db.models import Content

    principal = principal_factory()
    original = import_service.import_wechat(principal, document.url)
    import_service.extractor.document = ArticleDocument(
        url=document.url,
        title=document.title,
        author=document.author,
        published_at=document.published_at,
        paragraphs=["公众号原文已更新，段落位置可能不同。"],
    )

    with pytest.raises(ArticleExtractionError, match="本地文章"):
        import_service.import_wechat(principal, document.url)

    with import_service.session_factory() as session:
        saved = session.get(Content, original.id)
        assert saved.body_text == "财政政策需要观察执行节奏。\n\n收入情况会影响政策效果。"
        assert saved.extra_metadata["paragraphs"] == document.paragraphs
