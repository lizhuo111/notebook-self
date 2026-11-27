from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
import requests
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from src.adapters.sources.base import (
    SourceFetchError,
    SourceUnavailableError,
    SourceURLInvalidError,
)
from src.adapters.sources.registry import SourceRegistry, default_registry
from src.adapters.sources.zhihu import ZhihuSourceAdapter, html_to_paragraphs
from src.api.app import create_app
from src.api.deps import get_current_principal
from src.config import Settings
from src.db.models import Content, Job, Source, Subscription
from src.jobs.service import JobService
from src.schemas.sources import ZhihuAnswersImportRequest
from src.services.content_queries import ContentQueryService
from src.services.sources import SourceService

NOW = datetime(2026, 11, 26, tzinfo=UTC)
ANSWER_URL = "https://www.zhihu.com/question/10/answer/42"
PROFILE_URL = "https://www.zhihu.com/people/writer"


class FakeResponse:
    def __init__(self, payload=None, status_code=200, text=""):
        self.payload = payload
        self.status_code = status_code
        self.text = text

    def json(self):
        if self.payload is None:
            raise ValueError("not JSON")
        return self.payload


class FakeSession:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append({"url": url, **kwargs})
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def answer_data(content="<p>第一段</p><p>第二段</p>", *, created_time=None, answer_id=42):
    return {
        "id": answer_id,
        "question": {"id": 10, "title": "如何观察财政政策？"},
        "author": {
            "url_token": "writer",
            "name": "公开作者",
            "avatar_url": "https://pic.example/avatar.jpg",
        },
        "content": content,
        "created_time": int(NOW.timestamp()) if created_time is None else created_time,
        "updated_time": int(NOW.timestamp()),
        "voteup_count": 8,
        "comment_count": 2,
    }


def profile_data():
    return {
        "url_token": "writer",
        "name": "公开作者",
        "headline": "经济观察",
        "avatar_url": "https://pic.example/avatar.jpg",
        "answer_count": 2,
    }


def candidate_data(name="公开作者", token="writer"):
    return {
        "name": name,
        "url_token": token,
        "headline": "经济观察",
        "avatar_url": f"https://pic.example/{token}.jpg",
    }


def search_response(*candidates):
    return FakeResponse({"data": [{"object": candidate} for candidate in candidates]})


def visible_answer_html(content="<p>公开第一段</p><p>公开第二段</p>", *, read_more=False):
    zop = json.dumps({"itemId": 42, "authorName": "公开作者"})
    return f"""<html><head><title>如何观察财政政策？ - 知乎</title></head><body>
        <nav>关注 推荐 登录/注册</nav><h1 class="QuestionHeader-title">如何观察财政政策？</h1>
        <div class="QuestionAnswer-content"><div class="AnswerCard" data-zop='{zop}'>
            <div class="AuthorInfo"><meta itemprop="name" content="公开作者">
                <meta itemprop="image" content="https://pic.example/avatar.jpg">
                <a href="//www.zhihu.com/people/writer">公开作者</a></div>
            <div class="RichContent"><div class="RichContent-inner">{content}</div></div>
            <div class="ContentItem-time"><span data-tooltip="发布于 2024-05-28 20:48">编辑于 2024-06-15 22:21</span></div>
            {'<button>阅读全文</button>' if read_more else '<button>收起</button>'}
        </div></div>
        <div class="AnswerCard" data-zop='{{"itemId": 99, "authorName": "其他作者"}}'>
            <div class="RichContent-inner"><p>其他回答不能混入</p></div></div>
    </body></html>"""


def test_html_becomes_stable_plain_text_paragraphs():
    markup = """
        <p>第一段 &amp; 说明<br>第二行</p>
        <script>忽略脚本</script><style>忽略样式</style>
        <ul><li>项目一</li><li>项目 <a href='https://example.com'>二</a></li></ul>
        <blockquote>引用文字</blockquote><p><img alt='示意图' src='secret-url'> 图注</p>
    """

    assert html_to_paragraphs(markup) == [
        "第一段 & 说明",
        "第二行",
        "- 项目一",
        "- 项目 二",
        "引用文字",
        "示意图 图注",
    ]
    assert html_to_paragraphs("") == []


def test_visible_html_extracts_only_target_answer_with_metadata():
    adapter = ZhihuSourceAdapter(FakeSession())

    item = adapter.parse_answer_html(visible_answer_html(), ANSWER_URL)

    assert item.title == "如何观察财政政策？"
    assert item.canonical_url == ANSWER_URL
    assert item.paragraphs == ["公开第一段", "公开第二段"]
    assert item.published_at.isoformat() == "2024-05-28T12:48:00+00:00"
    assert item.metadata["channel"] == "公开作者"
    assert item.metadata["channel_id"] == "writer"
    assert item.metadata["channel_url"] == PROFILE_URL
    assert item.metadata["updated_at_text"].startswith("编辑于")
    assert all("其他回答" not in text and "关注" not in text for text in item.paragraphs)


def test_initial_data_can_supply_complete_answer_without_visible_dom():
    initial = {"initialState": {"entities": {"answers": {"42": answer_data(content="<p>数据正文一</p><p>数据正文二</p>")}}}}
    markup = f'<html><head><title>如何观察财政政策？ - 知乎</title></head><body><nav>登录/注册</nav><script id="js-initialData">{json.dumps(initial)}</script></body></html>'

    item = ZhihuSourceAdapter(FakeSession()).parse_answer_html(markup, ANSWER_URL)

    assert item.title == "如何观察财政政策？"
    assert item.metadata["channel"] == "公开作者"
    assert item.paragraphs == ["数据正文一", "数据正文二"]
    assert item.published_at == NOW


def test_api_access_denial_falls_back_to_public_answer_html():
    session = FakeSession(
        FakeResponse({}, 403),
        FakeResponse(None, 200, visible_answer_html()),
    )

    item = ZhihuSourceAdapter(session).article(ANSWER_URL)

    assert item.paragraphs == ["公开第一段", "公开第二段"]
    assert session.calls[1]["url"] == ANSWER_URL
    assert session.calls[1]["headers"]["Accept"].startswith("text/html")
    assert "Cookie" not in session.calls[1]["headers"]


@pytest.mark.parametrize(
    ("markup", "match"),
    [
        (visible_answer_html(read_more=True), "摘要"),
        ("<html><body><nav>关注 推荐 登录/注册</nav><p>登录后你可以查看正文</p></body></html>", "目标回答"),
        ("<html><body>请完成安全验证</body></html>", "验证"),
        ("<html><body><div class='AnswerCard' data-zop='{\"itemId\":99}'><div class='RichContent-inner'><p>其他回答</p></div></div></body></html>", "目标回答"),
    ],
)
def test_html_rejects_truncated_login_challenge_and_wrong_answer(markup, match):
    with pytest.raises((SourceFetchError, SourceUnavailableError), match=match):
        ZhihuSourceAdapter(FakeSession()).parse_answer_html(markup, ANSWER_URL)


@pytest.mark.parametrize(
    "url",
    [
        "http://www.zhihu.com/question/10/answer/42",
        "https://www.zhihu.com.evil.test/question/10/answer/42",
        "https://zhuanlan.zhihu.com/p/42",
        "https://www.zhihu.com/question/10",
        "https://www.zhihu.com/answer/42",
        "https://www.zhihu.com/people/writer",
        "https://user:password@www.zhihu.com/question/10/answer/42",
        "https://www.zhihu.com:8443/question/10/answer/42",
        "https://[invalid/question/10/answer/42",
    ],
)
def test_answer_url_validation_is_strict_and_precedes_network(url):
    session = FakeSession()
    adapter = ZhihuSourceAdapter(session)

    with pytest.raises(SourceURLInvalidError):
        adapter.article(url)
    assert session.calls == []


def test_profile_and_answer_urls_are_canonicalized():
    session = FakeSession(FakeResponse(profile_data()), FakeResponse(answer_data()))
    adapter = ZhihuSourceAdapter(session)

    profile = adapter.profile("https://www.zhihu.com/org/writer/?from=test")
    item = adapter.article(ANSWER_URL + "?share_code=ignored#content")

    assert profile.canonical_url == "https://www.zhihu.com/org/writer"
    assert profile.name == "公开作者"
    assert item.canonical_url == ANSWER_URL
    assert item.content_type == "article"
    assert item.paragraphs == ["第一段", "第二段"]
    with pytest.raises(SourceURLInvalidError, match="订阅"):
        adapter.profile(ANSWER_URL)


def test_saved_session_is_scoped_to_zhihu_without_manual_cookie_headers(tmp_path):
    from src.adapters.auth.platforms import PlatformSessionStore

    store = PlatformSessionStore(tmp_path)
    store.save("zhihu", [{"name": "z_c0", "value": "saved-secret", "domain": ".zhihu.com"}])
    session = FakeSession(FakeResponse(profile_data()))

    ZhihuSourceAdapter(session, session_store=store).profile(PROFILE_URL)

    assert "Cookie" not in session.calls[0]["headers"]
    jar = session.calls[0]["cookies"]
    assert [(cookie.name, cookie.value, cookie.domain) for cookie in jar] == [
        ("z_c0", "saved-secret", ".zhihu.com")
    ]


def test_default_registry_includes_zhihu_without_changing_video_platforms():
    registry = default_registry()

    assert registry.for_url(PROFILE_URL).platform == "zhihu"
    assert registry.for_url("https://youtu.be/single").platform == "youtube"
    assert registry.for_url("https://www.bilibili.com/video/BV1xx411c7XX").platform == "bilibili"


def test_name_search_prefers_unique_exact_nickname_and_deduplicates():
    exact = candidate_data()
    session = FakeSession(
        search_response(candidate_data("相似作者", "other"), exact, exact),
        search_response(exact),
    )
    adapter = ZhihuSourceAdapter(session)

    candidates = adapter.search_profiles("公开作者")
    resolved = adapter.resolve_profile("公开作者")

    assert [profile.external_id for profile in candidates] == ["writer", "other"]
    assert resolved.external_id == "writer"
    assert resolved.canonical_url == PROFILE_URL
    assert session.calls[0]["params"] == {"t": "people", "q": "公开作者", "limit": 10}


@pytest.mark.parametrize(
    ("candidates", "match"),
    [
        ([candidate_data(), candidate_data(token="writer-2")], "多个完全同名"),
        ([candidate_data("相似作者", "other")], "完全匹配"),
        ([], "候选：无"),
    ],
)
def test_name_resolution_never_silently_selects_ambiguous_or_inexact_candidate(candidates, match):
    session = FakeSession(search_response(*candidates))
    adapter = ZhihuSourceAdapter(session)

    with pytest.raises(SourceUnavailableError, match=match) as captured:
        adapter.resolve_profile("公开作者")
    assert len(session.calls) == 1
    if candidates:
        assert "https://www.zhihu.com/people/" in str(captured.value)


@pytest.mark.parametrize(
    ("response", "match"),
    [
        (FakeResponse({}, 401), "平台登录"),
        (FakeResponse({}, 403), "平台登录"),
        (FakeResponse({}, 429), "稍后重试"),
        (FakeResponse(None, 200, "<html>请完成安全验证</html>"), "验证"),
        (FakeResponse({"error": {"code": 10001, "message": "需要人机验证"}}), "验证"),
        (FakeResponse(None, 200, "<html>unexpected</html>"), "JSON"),
    ],
)
def test_access_errors_are_explicit_and_do_not_leak_cookie(tmp_path, response, match):
    responses = (response, response) if response.status_code in {401, 403} else (response,)
    session = FakeSession(*responses)
    from src.adapters.auth.platforms import PlatformSessionStore

    store = PlatformSessionStore(tmp_path)
    store.save("zhihu", [{"name": "z_c0", "value": "do-not-leak", "domain": ".zhihu.com"}])
    adapter = ZhihuSourceAdapter(session, session_store=store)

    with pytest.raises(SourceFetchError, match=match) as captured:
        adapter.article(ANSWER_URL)
    assert "do-not-leak" not in str(captured.value)


def test_not_found_network_and_cursor_errors_are_not_hidden():
    with pytest.raises(SourceUnavailableError, match="不存在"):
        ZhihuSourceAdapter(FakeSession(FakeResponse({}, 404))).article(ANSWER_URL)
    with pytest.raises(SourceFetchError, match="无法连接"):
        ZhihuSourceAdapter(FakeSession(requests.ConnectionError("private detail"))).article(ANSWER_URL)

    source = Source(platform="zhihu", external_id="writer", canonical_url=PROFILE_URL, name="公开作者")
    session = FakeSession()
    with pytest.raises(SourceFetchError, match="游标"):
        ZhihuSourceAdapter(session).discover(source, NOW, cursor="unexpected")
    assert session.calls == []


def test_truncated_discovery_fetches_full_answer_instead_of_saving_excerpt():
    truncated = answer_data(content="<p>摘要</p>")
    truncated["content_need_truncated"] = True
    session = FakeSession(
        FakeResponse({"data": [truncated], "paging": {"is_end": True}}),
        FakeResponse(answer_data(content="<p>完整第一段</p><p>完整第二段</p>")),
    )
    source = Source(platform="zhihu", external_id="writer", canonical_url=PROFILE_URL, name="公开作者")

    page = ZhihuSourceAdapter(session).discover(source, NOW - timedelta(days=365))

    assert page.items[0].paragraphs == ["完整第一段", "完整第二段"]
    assert "/api/v4/answers/42" in session.calls[1]["url"]


def test_discovery_paginates_preserves_365_day_boundary_and_enqueues_analysis(
    engine, principal_factory
):
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    principal = principal_factory()
    since = NOW - timedelta(days=365)
    session = FakeSession(
        FakeResponse({
            "data": [answer_data(created_time=int(since.timestamp()))],
            "paging": {
                "is_end": False,
                "next": "http://www.zhihu.com/api/v4/members/writer/answers?offset=1&limit=20",
            },
        }),
        FakeResponse({
            "data": [answer_data(answer_id=43, created_time=int((since - timedelta(seconds=1)).timestamp()))],
            "paging": {"is_end": False, "next": "https://www.zhihu.com/api/v4/members/writer/answers?offset=2"},
        }),
    )
    adapter = ZhihuSourceAdapter(session)
    service = SourceService(factory, SourceRegistry([adapter]), JobService(factory))
    with factory() as db:
        source = Source(platform="zhihu", external_id="writer", canonical_url=PROFILE_URL, name="公开作者")
        db.add(source)
        db.flush()
        subscription = Subscription(user_id=principal.user_id, source_id=source.id, subscribed_at=NOW)
        db.add(subscription)
        db.commit()
        subscription_id = subscription.id

    result = service.discover_subscription(subscription_id, NOW)

    assert [call["params"]["offset"] for call in session.calls] == [0, 1]
    assert [item.external_id for item in result.processable] == ["42"]
    assert len(result.analysis_jobs) == 1
    assert result.analysis_jobs[0].kind == "analyze"
    assert result.download_jobs == []
    with factory() as db:
        content = db.scalar(select(Content).where(Content.external_id == "42"))
        assert content.body_text == "第一段\n\n第二段"
        assert content.extra_metadata["paragraphs"] == ["第一段", "第二段"]
        assert db.scalar(select(Job).where(Job.content_id == content.id)).kind == "analyze"
        assert db.scalar(select(Content).where(Content.external_id == "43")) is None


def test_author_answer_batch_import_paginates_and_enqueues_only_analysis(engine, principal_factory):
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    session = FakeSession(
        search_response(candidate_data()),
        FakeResponse({
            "data": [answer_data(answer_id=100), answer_data(answer_id=101)],
            "paging": {"is_end": False, "next": "https://www.zhihu.com/api/v4/members/writer/answers?offset=2&limit=2"},
        }),
        FakeResponse({
            "data": [answer_data(answer_id=102)],
            "paging": {"is_end": True},
        }),
    )
    adapter = ZhihuSourceAdapter(session, page_size=2)
    service = SourceService(factory, SourceRegistry([adapter]), JobService(factory))

    result = service.import_zhihu_answers(principal_factory(), "公开作者", limit=3)

    assert result.source.name == "公开作者"
    assert result.source.canonical_url == PROFILE_URL
    assert [item.external_id for item in result.items] == ["100", "101", "102"]
    assert result.errors == []
    assert [call["params"]["offset"] for call in session.calls[1:]] == [0, 2]
    with factory() as db:
        contents = db.scalars(select(Content).order_by(Content.external_id)).all()
        assert [content.body_text for content in contents] == ["第一段\n\n第二段"] * 3
        assert all(content.published_at == NOW for content in contents)
        jobs = db.scalars(select(Job)).all()
        assert len(jobs) == 3
        assert {job.kind for job in jobs} == {"analyze"}
        assert db.query(Subscription).count() == 0


def test_changed_answer_body_does_not_invalidate_existing_evidence(engine, principal_factory):
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    session = FakeSession(FakeResponse(answer_data()))
    adapter = ZhihuSourceAdapter(session)
    service = SourceService(factory, SourceRegistry([adapter]), JobService(factory))
    principal = principal_factory()
    original = service.import_article(principal, ANSWER_URL)
    session.responses.append(FakeResponse(answer_data(content="<p>已经变化的正文</p>")))

    with pytest.raises(SourceUnavailableError, match="正文已变化"):
        service.import_article(principal, ANSWER_URL)

    with factory() as db:
        saved = db.get(Content, original.id)
        assert saved.body_text == "第一段\n\n第二段"
        assert saved.extra_metadata["paragraphs"] == ["第一段", "第二段"]
        assert db.query(Job).filter(Job.content_id == original.id).count() == 1


def test_zhihu_api_subscribes_through_sources_and_imports_readable_article(engine, principal_factory):
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    session = FakeSession(FakeResponse(profile_data()), FakeResponse(answer_data()))
    adapter = ZhihuSourceAdapter(session)
    source_service = SourceService(factory, SourceRegistry([adapter]), JobService(factory))
    app = create_app(
        source_service=source_service,
        content_query_service=ContentQueryService(factory),
    )
    principal = principal_factory()
    app.dependency_overrides[get_current_principal] = lambda: principal

    with TestClient(app) as client:
        subscribed = client.post("/api/v1/sources", json={"url": PROFILE_URL, "group_name": "知乎"})
        assert subscribed.status_code == 201, subscribed.text
        response = client.post("/api/v1/imports/zhihu", json={"url": ANSWER_URL})
        assert response.status_code == 201, response.text
        payload = response.json()
        assert set(payload) == {
            "id", "source_id", "external_id", "title", "canonical_url", "availability", "content_type",
        }
        assert payload["external_id"] == "42"
        assert payload["source_id"] == subscribed.json()["source_id"]
        assert payload["content_type"] == "article"

        detail = client.get(f"/api/v1/contents/{payload['id']}")
        assert detail.status_code == 200, detail.text
        assert detail.json()["body_text"] == "第一段\n\n第二段"
        assert detail.json()["paragraphs"] == ["第一段", "第二段"]
        invalid = client.post("/api/v1/imports/zhihu", json={"url": PROFILE_URL})
        assert invalid.status_code == 400

    with factory() as db:
        content_jobs = db.scalars(select(Job).where(Job.content_id == UUID(payload["id"]))).all()
        assert [job.kind for job in content_jobs] == ["analyze"]


def test_author_answers_batch_api_returns_items_errors_and_readable_paragraphs(engine, principal_factory):
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    session = FakeSession(
        search_response(candidate_data()),
        FakeResponse({
            "data": [answer_data(answer_id=200), answer_data(answer_id=201, content="")],
            "paging": {"is_end": True},
        }),
    )
    adapter = ZhihuSourceAdapter(session)
    service = SourceService(factory, SourceRegistry([adapter]), JobService(factory))
    app = create_app(source_service=service, content_query_service=ContentQueryService(factory))
    principal = principal_factory()
    app.dependency_overrides[get_current_principal] = lambda: principal

    with TestClient(app) as client:
        response = client.post("/api/v1/imports/zhihu/answers", json={"name": "公开作者", "limit": 2})
        assert response.status_code == 201, response.text
        payload = response.json()
        assert set(payload) == {"source", "items", "errors"}
        assert set(payload["source"]) == {"source_id", "name", "canonical_url"}
        assert payload["source"]["name"] == "公开作者"
        assert [item["external_id"] for item in payload["items"]] == ["200"]
        assert payload["items"][0]["content_type"] == "article"
        assert payload["errors"][0]["url"].endswith("/answer/201")
        assert "正文" in payload["errors"][0]["error"]

        detail = client.get(f"/api/v1/contents/{payload['items'][0]['id']}")
        assert detail.status_code == 200
        assert detail.json()["source_name"] == "公开作者"
        assert detail.json()["paragraphs"] == ["第一段", "第二段"]
        assert client.post("/api/v1/imports/zhihu/answers", json={"name": "公开作者", "limit": 0}).status_code == 422
        assert client.post("/api/v1/imports/zhihu/answers", json={"name": "公开作者", "limit": 101}).status_code == 422

        session.responses.append(search_response(candidate_data("相似作者", "other")))
        ambiguous = client.post("/api/v1/imports/zhihu/answers", json={"name": "公开作者", "limit": 2})
        assert ambiguous.status_code == 422
        assert "完全匹配" in ambiguous.json()["detail"]

    schema = ZhihuAnswersImportRequest.model_fields["limit"]
    assert schema.default == 20
    assert "本次" in schema.description and "365" in schema.description
    with factory() as db:
        jobs = db.scalars(select(Job)).all()
        assert len(jobs) == 1
        assert jobs[0].kind == "analyze"
