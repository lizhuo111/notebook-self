from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlparse
from zoneinfo import ZoneInfo

import requests
from lxml import etree, html as lxml_html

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
from src.config import get_settings
from src.db.models import Content, Source

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)
CHALLENGE_MARKERS = ("人机验证", "安全验证", "完成验证", "环境异常", "captcha", "antispider")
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


class ZhihuParagraphParser(HTMLParser):
    BLOCK_TAGS = {
        "address", "article", "blockquote", "br", "div", "figcaption", "figure",
        "h1", "h2", "h3", "h4", "h5", "h6", "hr", "li", "ol", "p", "pre",
        "section", "table", "tr", "ul",
    }
    SKIP_TAGS = {"script", "style", "noscript", "svg"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.paragraphs: list[str] = []
        self.buffer: list[str] = []
        self.skip_depth = 0
        self.list_item = False

    def flush(self) -> None:
        text = " ".join("".join(self.buffer).split())
        self.buffer.clear()
        if text:
            self.paragraphs.append(f"- {text}" if self.list_item else text)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self.skip_depth:
            if tag in self.SKIP_TAGS:
                self.skip_depth += 1
            return
        if tag in self.SKIP_TAGS:
            self.skip_depth = 1
            return
        if tag in self.BLOCK_TAGS:
            self.flush()
        if tag == "li":
            self.list_item = True
        elif tag == "img":
            alt = dict(attrs).get("alt")
            if alt:
                self.buffer.append(alt)

    def handle_endtag(self, tag: str) -> None:
        if self.skip_depth:
            if tag in self.SKIP_TAGS:
                self.skip_depth -= 1
            return
        if tag in self.BLOCK_TAGS:
            self.flush()
        if tag == "li":
            self.list_item = False

    def handle_data(self, data: str) -> None:
        if not self.skip_depth:
            self.buffer.append(data)


def html_to_paragraphs(markup: str) -> list[str]:
    parser = ZhihuParagraphParser()
    parser.feed(markup)
    parser.close()
    parser.flush()
    return parser.paragraphs


def _class_nodes(node: Any, class_name: str) -> list[Any]:
    return node.xpath(f'.//*[contains(concat(" ", normalize-space(@class), " "), " {class_name} ")]')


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
        parsed = None
        try:
            parsed = urlparse(url.strip())
            valid_port = parsed.port in {None, 443}
        except (AttributeError, ValueError):
            valid_port = False
        if (
            parsed is None
            or parsed.scheme != "https"
            or (parsed.hostname or "").lower() not in {"zhihu.com", "www.zhihu.com"}
            or parsed.username is not None
            or parsed.password is not None
            or not valid_port
        ):
            raise SourceURLInvalidError("请输入有效的 https://www.zhihu.com 知乎主页或回答链接")
        profile = re.fullmatch(r"/(people|org)/([^/]+)/?", parsed.path)
        if profile:
            token = unquote(profile.group(2)).strip()
            if not token or "/" in token or token in {".", ".."}:
                raise SourceURLInvalidError("知乎主页的用户标识无效")
            return "profile", (profile.group(1), token)
        answer = re.fullmatch(r"/question/(\d+)/answer/(\d+)/?", parsed.path)
        if answer:
            return "answer", (answer.group(1), answer.group(2))
        raise SourceURLInvalidError("仅支持知乎 people/org 博主主页或 question/answer 回答链接")

    @staticmethod
    def _member_url(token: str, kind: str = "people") -> str:
        return f"https://www.zhihu.com/{kind}/{quote(token, safe='')}"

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
            challenge = any(marker in response.text.lower() for marker in CHALLENGE_MARKERS)
            detail = "知乎要求人机或安全验证，已停止采集" if challenge else "知乎接口未返回有效 JSON"
            raise SourceFetchError(f"{detail}；不会绕过风控") from None
        if not isinstance(payload, dict):
            raise SourceFetchError("知乎接口返回了无法识别的数据结构")
        error = payload.get("error")
        if error:
            message = str(error.get("message", "")) if isinstance(error, dict) else ""
            code = error.get("code", "unknown") if isinstance(error, dict) else "unknown"
            if code in {10001, 10002} or any(marker in message.lower() for marker in CHALLENGE_MARKERS):
                raise SourceFetchError("知乎要求人机或安全验证，已停止采集；不会绕过风控")
            raise SourceFetchError(f"知乎接口返回错误（code={code}）")
        return payload

    def _get_html(self, url: str) -> str:
        return self._request(
            url,
            referer="https://www.zhihu.com/",
            accept="text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        ).text

    @staticmethod
    def _timestamp(value: Any) -> datetime | None:
        try:
            return datetime.fromtimestamp(float(value), UTC) if isinstance(value, (int, float)) else None
        except (ValueError, OverflowError, OSError):
            return None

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
        external_id = str(data.get("id") or answer_id or "")
        if answer_id and external_id != answer_id:
            raise SourceFetchError("知乎返回的回答与请求不一致")
        question = data.get("question") if isinstance(data.get("question"), dict) else {}
        resolved_question_id = str(question.get("id") or question_id or "")
        if not external_id.isdigit() or not resolved_question_id.isdigit():
            raise SourceFetchError("知乎回答数据缺少有效的问题或回答标识")
        markup = data.get("content")
        if markup is not None and not isinstance(markup, str):
            raise SourceFetchError("知乎回答正文格式无法识别")
        paragraphs = html_to_paragraphs(markup or "")
        author = data.get("author") if isinstance(data.get("author"), dict) else {}
        author_token = str(author.get("url_token") or "")
        author_kind = author.get("user_type") if author.get("user_type") in {"people", "org"} else "people"
        return DiscoveryItem(
            external_id=external_id,
            canonical_url=f"https://www.zhihu.com/question/{resolved_question_id}/answer/{external_id}",
            title=str(question.get("title") or f"知乎回答 {external_id}").strip(),
            published_at=self._timestamp(data.get("created_time") or data.get("created")),
            content_type="article",
            availability="available" if paragraphs else "unavailable",
            availability_reason=None if paragraphs else "公开接口未返回完整回答正文",
            paragraphs=paragraphs,
            metadata={
                "channel_id": author_token or None,
                "channel": author.get("name"),
                "channel_url": self._member_url(author_token, author_kind) if author_token else None,
                "channel_avatar_url": author.get("avatar_url"),
                "question_id": resolved_question_id,
                "updated_time": data.get("updated_time") or data.get("updated"),
                "updated_at_text": data.get("updated_at_text"),
                "voteup_count": data.get("voteup_count"),
                "comment_count": data.get("comment_count"),
            },
        )

    @staticmethod
    def _initial_answer(tree: Any, answer_id: str) -> dict[str, Any] | None:
        for script in tree.xpath('//script[@id="js-initialData"]/text()'):
            try:
                payload = json.loads(script)
            except (json.JSONDecodeError, TypeError):
                continue
            stack = [payload]
            while stack:
                value = stack.pop()
                if isinstance(value, dict):
                    if (
                        str(value.get("id") or value.get("answerId") or "") == answer_id
                        and isinstance(value.get("content"), str)
                    ):
                        return value
                    stack.extend(value.values())
                elif isinstance(value, list):
                    stack.extend(value)
        return None

    @staticmethod
    def _zop(card: Any) -> dict[str, Any]:
        try:
            value = json.loads(card.get("data-zop") or "{}")
            return value if isinstance(value, dict) else {}
        except (json.JSONDecodeError, TypeError):
            return {}

    @staticmethod
    def _html_title(tree: Any) -> str:
        titles = _class_nodes(tree, "QuestionHeader-title")
        title = " ".join(titles[0].text_content().split()) if titles else ""
        if not title:
            title = re.sub(r"\s*-\s*知乎\s*$", "", tree.xpath("string(//title)")).strip()
        return title

    @staticmethod
    def _html_author(target: Any, zop: dict[str, Any]) -> dict[str, Any]:
        cards = _class_nodes(target, "AnswerCard")
        card = target if "AnswerCard" in (target.get("class") or "").split() else (cards[0] if cards else target)
        zop = ZhihuSourceAdapter._zop(card) or zop
        infos = _class_nodes(target, "AuthorInfo")
        info = infos[0] if infos else None
        name = info.xpath('string((.//meta[@itemprop="name"]/@content)[1])').strip() if info is not None else ""
        name = name or str(zop.get("authorName") or "")
        hrefs = info.xpath('.//a[contains(@href, "/people/") or contains(@href, "/org/")]/@href') if info is not None else []
        for href in hrefs:
            absolute = f"https:{href}" if href.startswith("//") else f"https://www.zhihu.com{href}" if href.startswith("/") else href
            parsed = urlparse(absolute)
            match = re.fullmatch(r"/(people|org)/([^/]+)/?", parsed.path)
            if (parsed.hostname or "").lower() in {"zhihu.com", "www.zhihu.com"} and match:
                return {
                    "name": name,
                    "url_token": unquote(match.group(2)),
                    "user_type": match.group(1),
                    "avatar_url": info.xpath('string((.//meta[@itemprop="image"]/@content)[1])') or None,
                }
        return {"name": name}

    @staticmethod
    def _html_timestamp(value: str | None) -> int | None:
        match = re.search(r"(\d{4}-\d{2}-\d{2})(?:[ T](\d{2}:\d{2}))?", value or "")
        if not match:
            return None
        try:
            local = datetime.strptime(f"{match.group(1)} {match.group(2) or '00:00'}", "%Y-%m-%d %H:%M")
            return int(local.replace(tzinfo=ZoneInfo("Asia/Shanghai")).timestamp())
        except ValueError:
            return None

    def _dom_answer_data(self, tree: Any, question_id: str, answer_id: str) -> dict[str, Any]:
        cards = _class_nodes(tree, "AnswerCard")
        card_zops = [(card, self._zop(card)) for card in cards]
        target = next((card for card, zop in card_zops if str(zop.get("itemId") or "") == answer_id), None)
        if target is None:
            if any(zop.get("itemId") for _, zop in card_zops):
                raise SourceUnavailableError("公开 HTML 未包含请求的目标回答")
            wrappers = _class_nodes(tree, "QuestionAnswer-content")
            if len(wrappers) != 1:
                raise SourceUnavailableError("公开 HTML 未找到目标回答；正文可能不存在或需要登录")
            target = wrappers[0]
        content_nodes = _class_nodes(target, "RichContent-inner")
        if len(content_nodes) != 1:
            raise SourceUnavailableError("目标回答没有唯一可定位的公开正文容器")
        target_text = " ".join(target.text_content().split())
        if "阅读全文" in target_text:
            raise SourceUnavailableError("公开 HTML 只有回答摘要，完整正文需要登录或展开")
        if any(marker in target_text for marker in ("内容已被删除", "回答不存在", "参数错误")):
            raise SourceUnavailableError("知乎回答已删除或不可用")
        time_nodes = _class_nodes(target, "ContentItem-time")
        time_values = []
        for node in time_nodes:
            time_values.extend(node.xpath('.//*[@data-tooltip]/@data-tooltip'))
            time_values.append(" ".join(node.text_content().split()))
        published_text = next((value for value in time_values if "发布于" in value), None)
        updated_text = next((value for value in time_values if "编辑于" in value), None)
        zop = self._zop(target)
        return {
            "id": answer_id,
            "question": {"id": question_id, "title": self._html_title(tree)},
            "author": self._html_author(target, zop),
            "content": lxml_html.tostring(content_nodes[0], encoding="unicode", method="html"),
            "created_time": self._html_timestamp(published_text),
            "updated_at_text": updated_text,
        }

    def _complete_html_item(
        self,
        data: dict[str, Any],
        question_id: str,
        answer_id: str,
    ) -> DiscoveryItem:
        question = data.get("question") if isinstance(data.get("question"), dict) else {}
        author = data.get("author") if isinstance(data.get("author"), dict) else {}
        if not str(question.get("title") or "").strip() or not str(author.get("name") or "").strip():
            raise SourceUnavailableError("公开 HTML 缺少真实问题标题或回答作者")
        item = self._answer_item(data, question_id=question_id, answer_id=answer_id)
        if not item.paragraphs:
            raise SourceUnavailableError("公开 HTML 中目标回答正文为空")
        if item.published_at is None:
            raise SourceUnavailableError("公开 HTML 缺少可识别的回答发布时间")
        return item

    def parse_answer_html(self, markup: str, url: str) -> DiscoveryItem:
        url_type, parts = self._parse_url(url)
        if url_type != "answer":
            raise SourceURLInvalidError("知乎 HTML 回退仅支持回答链接")
        question_id, answer_id = parts
        try:
            tree = lxml_html.fromstring(markup)
        except (etree.ParserError, ValueError):
            raise SourceFetchError("知乎公开 HTML 无法解析") from None
        visible_text = " ".join(tree.text_content().split())
        if any(marker in visible_text.lower() for marker in CHALLENGE_MARKERS):
            raise SourceFetchError("知乎公开 HTML 要求人机或安全验证；已停止采集")
        initial = self._initial_answer(tree, answer_id)
        initial_content = initial.get("content") if initial else None
        initial_complete = bool(
            initial
            and isinstance(initial_content, str)
            and html_to_paragraphs(initial_content)
            and not initial.get("content_need_truncated")
        )
        if initial_complete:
            data = {**initial, "id": str(initial.get("id") or answer_id)}
            question = data.get("question") if isinstance(data.get("question"), dict) else {}
            data["question"] = {**question, "id": question.get("id") or question_id, "title": question.get("title") or self._html_title(tree)}
            try:
                return self._complete_html_item(data, question_id, answer_id)
            except SourceUnavailableError:
                pass
        data = self._dom_answer_data(tree, question_id, answer_id)
        if initial_complete:
            overrides = {key: value for key, value in initial.items() if value is not None}
            data.update(overrides)
            for key in ("question", "author"):
                if isinstance(initial.get(key), dict):
                    data[key] = {**data.get(key, {}), **initial[key]}
        return self._complete_html_item(data, question_id, answer_id)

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
