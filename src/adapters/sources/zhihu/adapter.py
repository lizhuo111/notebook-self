from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, urlparse

import requests

from src.adapters.auth.platforms import PlatformSessionStore
from src.adapters.sources.base import (
    DiscoveryItem,
    DiscoveryPage,
    SourceError,
    SourceFetchError,
    SourceProfile,
    SourceUnavailableError,
    SourceURLInvalidError,
)
from src.adapters.sources.zhihu import parser as zhihu_parser
from src.adapters.sources.zhihu import url as zhihu_url
from src.config import get_settings
from src.db.models import Content, Source

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)
ANSWER_INCLUDE = ",".join(
    [
        "data[*].content",
        "data[*].created_time",
        "data[*].updated_time",
        "data[*].voteup_count",
        "data[*].comment_count",
        "data[*].question.id",
        "data[*].question.title",
    ]
)


class ZhihuAccessError(SourceFetchError):
    pass


class ZhihuSourceAdapter:
    platform = "zhihu"
    hosts = ("zhihu.com", "www.zhihu.com")

    def __init__(
        self,
        http_session: requests.Session | None = None,
        *,
        timeout: float = 30,
        page_size: int = 20,
        session_store: PlatformSessionStore | None = None,
    ) -> None:
        if not 1 <= page_size <= 20:
            raise ValueError("知乎回答分页大小必须在 1 到 20 之间")
        self.page_size = page_size
        self.session = http_session or requests.Session()
        if http_session is None:
            self.session.trust_env = False
        self.session_store = session_store or PlatformSessionStore(get_settings().auth_dir)
        self.timeout = timeout

    @staticmethod
    def _parse_url(url: str) -> tuple[str, tuple[str, ...]]:
        return zhihu_url.parse_zhihu_url(url)

    @staticmethod
    def _member_url(token: str, kind: str = "people") -> str:
        return zhihu_url.member_url(token, kind)

    def _request(
        self,
        url: str,
        *,
        referer: str,
        accept: str,
        params: dict[str, Any] | None = None,
    ):
        headers = {
            "User-Agent": USER_AGENT,
            "Accept": accept,
            "Accept-Language": "zh-CN,zh;q=0.9",
            "Referer": referer,
        }
        if accept.startswith("application/json"):
            headers["X-Requested-With"] = "fetch"
        cookie_jar = self.session_store.cookie_jar(self.platform)
        try:
            response = self.session.get(
                url,
                params=params,
                headers=headers,
                timeout=self.timeout,
                allow_redirects=False,
                cookies=cookie_jar,
            )
        except requests.RequestException:
            raise SourceFetchError("无法连接知乎公开接口，请检查网络后重试") from None
        status_code = response.status_code
        if status_code in {401, 403}:
            raise ZhihuAccessError(
                f"知乎拒绝访问（HTTP {status_code}）；可在“设置 / 平台登录”登录一次后重试，不会绕过访问限制"
            )
        if status_code == 404:
            raise SourceUnavailableError("知乎用户或回答不存在、已删除或不可公开访问")
        if status_code == 429:
            raise SourceFetchError("知乎访问受限或要求验证（HTTP 429），请稍后重试；不会绕过风控")
        if status_code != 200:
            raise SourceFetchError(f"知乎接口请求失败或返回验证跳转（HTTP {status_code}）")
        return response

    def _get_json(
        self,
        url: str,
        *,
        referer: str,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        response = self._request(
            url,
            referer=referer,
            accept="application/json, text/plain, */*",
            params=params,
        )
        try:
            payload = response.json()
        except ValueError:
            challenge = any(marker in response.text.lower() for marker in zhihu_parser.CHALLENGE_MARKERS)
            detail = "知乎要求人机或安全验证，已停止采集" if challenge else "知乎接口未返回有效 JSON"
            raise SourceFetchError(f"{detail}；不会绕过风控") from None
        if not isinstance(payload, dict):
            raise SourceFetchError("知乎接口返回了无法识别的数据结构")
        error = payload.get("error")
        if error:
            message = str(error.get("message", "")) if isinstance(error, dict) else ""
            code = error.get("code", "unknown") if isinstance(error, dict) else "unknown"
            if code in {10001, 10002} or any(marker in message.lower() for marker in zhihu_parser.CHALLENGE_MARKERS):
                raise SourceFetchError("知乎要求人机或安全验证，已停止采集；不会绕过风控")
            raise SourceFetchError(f"知乎接口返回错误（code={code}）")
        return payload

    def _get_html(self, url: str) -> str:
        return self._request(
            url,
            referer="https://www.zhihu.com/",
            accept="text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        ).text

    def search_profiles(self, name: str, *, limit: int = 10) -> list[SourceProfile]:
        name = name.strip()
        if not name:
            raise SourceURLInvalidError("知乎博主昵称不能为空")
        if not 1 <= limit <= 20:
            raise ValueError("知乎博主搜索数量必须在 1 到 20 之间")
        payload = self._get_json(
            "https://www.zhihu.com/api/v4/search_v3",
            referer="https://www.zhihu.com/search?type=people",
            params={"t": "people", "q": name, "limit": limit},
        )
        rows = payload.get("data") or []
        if not isinstance(rows, list):
            raise SourceFetchError("知乎博主搜索数据结构无法识别")
        profiles: dict[str, SourceProfile] = {}
        for row in rows:
            if not isinstance(row, dict):
                continue
            value = row.get("object") if isinstance(row.get("object"), dict) else row
            author = value.get("author") if isinstance(value.get("author"), dict) else {}
            candidate_name = str(value.get("name") or author.get("name") or "").strip()
            token = str(value.get("url_token") or author.get("url_token") or "").strip()
            if not candidate_name or not token:
                continue
            profiles.setdefault(
                token,
                SourceProfile(
                    platform=self.platform,
                    external_id=token,
                    name=candidate_name,
                    canonical_url=self._member_url(token),
                    avatar_url=value.get("avatar_url") or author.get("avatar_url"),
                    metadata={"headline": value.get("headline") or author.get("headline")},
                ),
            )
        return sorted(profiles.values(), key=lambda profile: profile.name != name)

    def resolve_profile(self, name: str) -> SourceProfile:
        name = name.strip()
        candidates = self.search_profiles(name)
        exact = [profile for profile in candidates if profile.name == name]
        if len(exact) == 1:
            return exact[0]
        if len(exact) > 1:
            urls = "、".join(profile.canonical_url for profile in exact)
            raise SourceUnavailableError(f"存在多个完全同名的知乎博主，未自动选择；候选：{urls}")
        urls = "、".join(profile.canonical_url for profile in candidates[:5]) or "无"
        raise SourceUnavailableError(f"没有找到昵称完全匹配的知乎博主“{name}”，未自动选择其他账号；候选：{urls}")

    def profile(self, url: str) -> SourceProfile:
        url_type, parts = self._parse_url(url)
        if url_type != "profile":
            raise SourceURLInvalidError("知乎订阅仅支持 people/org 博主主页")
        kind, token = parts
        canonical_url = self._member_url(token, kind)
        data = self._get_json(
            f"https://www.zhihu.com/api/v4/members/{quote(token, safe='')}",
            referer=canonical_url,
            params={"include": "name,headline,avatar_url,answer_count,url_token"},
        )
        external_id = str(data.get("url_token") or token)
        return SourceProfile(
            platform=self.platform,
            external_id=external_id,
            name=str(data.get("name") or external_id),
            canonical_url=self._member_url(external_id, kind),
            avatar_url=data.get("avatar_url"),
            metadata={
                "headline": data.get("headline"),
                "answer_count": data.get("answer_count"),
            },
        )

    def _answer_detail(self, answer_id: str, referer: str) -> dict[str, Any]:
        return self._get_json(
            f"https://www.zhihu.com/api/v4/answers/{answer_id}",
            referer=referer,
            params={"include": "content,question,author,created_time,updated_time,voteup_count,comment_count"},
        )

    def _answer_item(
        self,
        data: dict[str, Any],
        *,
        question_id: str | None = None,
        answer_id: str | None = None,
    ) -> DiscoveryItem:
        return zhihu_parser.answer_item_from_dict(data, question_id=question_id, answer_id=answer_id)

    def parse_answer_html(self, markup: str, url: str) -> DiscoveryItem:
        return zhihu_parser.parse_answer_html(markup, url)

    @staticmethod
    def _next_cursor(paging: dict[str, Any], offset: int, item_count: int) -> str | None:
        if paging.get("is_end", not paging.get("next")) or not item_count:
            return None
        next_url = paging.get("next")
        if isinstance(next_url, str):
            values = parse_qs(urlparse(next_url).query).get("offset", [])
            if values and values[0].isdigit():
                return values[0]
        return str(offset + item_count)

    def discover(self, source: Source, since: datetime, cursor: str | None = None) -> DiscoveryPage:
        token = source.external_id or self._parse_url(source.canonical_url)[1][1]
        if cursor is not None and not cursor.isdigit():
            raise SourceFetchError("知乎回答分页游标无效")
        offset = int(cursor or 0)
        profile_url = source.canonical_url
        payload = self._get_json(
            f"https://www.zhihu.com/api/v4/members/{quote(token, safe='')}/answers",
            referer=profile_url,
            params={"include": ANSWER_INCLUDE, "offset": offset, "limit": self.page_size, "sort_by": "created"},
        )
        raw_items = payload.get("data") or []
        paging = payload.get("paging") or {}
        if not isinstance(raw_items, list) or not isinstance(paging, dict):
            raise SourceFetchError("知乎回答分页数据结构无法识别")
        items = []
        for raw in raw_items:
            if not isinstance(raw, dict):
                raise SourceFetchError("知乎回答条目结构无法识别")
            if raw.get("content_need_truncated") or raw.get("is_truncated"):
                answer_id = str(raw.get("id") or "")
                detail = self._answer_detail(answer_id, profile_url)
                raw = {**raw, **detail, "content": detail.get("content") or ""}
            items.append(self._answer_item(raw))
        reached_since = any(item.published_at is not None and item.published_at < since for item in items)
        next_cursor = None if reached_since else self._next_cursor(paging, offset, len(items))
        return DiscoveryPage(items=items, next_cursor=next_cursor)

    def article(self, url: str) -> DiscoveryItem:
        url_type, parts = self._parse_url(url)
        if url_type != "answer":
            raise SourceURLInvalidError("单条知乎导入仅支持 question/answer 回答链接")
        question_id, answer_id = parts
        canonical_url = f"https://www.zhihu.com/question/{question_id}/answer/{answer_id}"
        try:
            data = self._answer_detail(answer_id, canonical_url)
        except ZhihuAccessError as api_error:
            try:
                item = self.parse_answer_html(self._get_html(canonical_url), canonical_url)
            except SourceError as html_error:
                raise SourceFetchError(f"{api_error}；公开 HTML 回退失败：{html_error}") from None
            return item
        item = self._answer_item(data, question_id=question_id, answer_id=answer_id)
        if not item.paragraphs:
            raise SourceUnavailableError("知乎回答没有可导入的公开正文，可能已删除或需要授权")
        return item

    def video(self, url: str) -> DiscoveryItem:
        raise SourceURLInvalidError("知乎回答请使用文章导入，不进入视频下载流程")

    def download(self, content: Content, destination: Path) -> Path:
        raise SourceUnavailableError("知乎回答是文章，不支持媒体下载")
