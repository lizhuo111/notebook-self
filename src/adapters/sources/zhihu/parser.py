from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from html.parser import HTMLParser
from typing import Any
from urllib.parse import unquote, urlparse
from zoneinfo import ZoneInfo

from lxml import etree, html as lxml_html

from src.adapters.sources.base import (
    DiscoveryItem,
    SourceFetchError,
    SourceUnavailableError,
    SourceURLInvalidError,
)
from src.adapters.sources.zhihu.url import member_url, parse_zhihu_url

CHALLENGE_MARKERS = ("人机验证", "安全验证", "完成验证", "环境异常", "captcha", "antispider")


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


def class_nodes(node: Any, class_name: str) -> list[Any]:
    return node.xpath(f'.//*[contains(concat(" ", normalize-space(@class), " "), " {class_name} ")]')


def timestamp_to_datetime(value: Any) -> datetime | None:
    try:
        return datetime.fromtimestamp(float(value), UTC) if isinstance(value, (int, float)) else None
    except (ValueError, OverflowError, OSError):
        return None


def answer_item_from_dict(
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
        published_at=timestamp_to_datetime(data.get("created_time") or data.get("created")),
        content_type="article",
        availability="available" if paragraphs else "unavailable",
        availability_reason=None if paragraphs else "公开接口未返回完整回答正文",
        paragraphs=paragraphs,
        metadata={
            "channel_id": author_token or None,
            "channel": author.get("name"),
            "channel_url": member_url(author_token, author_kind) if author_token else None,
            "channel_avatar_url": author.get("avatar_url"),
            "question_id": resolved_question_id,
            "updated_time": data.get("updated_time") or data.get("updated"),
            "updated_at_text": data.get("updated_at_text"),
            "voteup_count": data.get("voteup_count"),
            "comment_count": data.get("comment_count"),
        },
    )


def initial_answer(tree: Any, answer_id: str) -> dict[str, Any] | None:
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


def parse_zop(card: Any) -> dict[str, Any]:
    try:
        value = json.loads(card.get("data-zop") or "{}")
        return value if isinstance(value, dict) else {}
    except (json.JSONDecodeError, TypeError):
        return {}


def html_title(tree: Any) -> str:
    titles = class_nodes(tree, "QuestionHeader-title")
    title = " ".join(titles[0].text_content().split()) if titles else ""
    if not title:
        title = re.sub(r"\s*-\s*知乎\s*$", "", tree.xpath("string(//title)")).strip()
    return title


def html_author(target: Any, zop: dict[str, Any]) -> dict[str, Any]:
    cards = class_nodes(target, "AnswerCard")
    card = target if "AnswerCard" in (target.get("class") or "").split() else (cards[0] if cards else target)
    zop = parse_zop(card) or zop
    infos = class_nodes(target, "AuthorInfo")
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


def html_timestamp(value: str | None) -> int | None:
    match = re.search(r"(\d{4}-\d{2}-\d{2})(?:[ T](\d{2}:\d{2}))?", value or "")
    if not match:
        return None
    try:
        local = datetime.strptime(f"{match.group(1)} {match.group(2) or '00:00'}", "%Y-%m-%d %H:%M")
        return int(local.replace(tzinfo=ZoneInfo("Asia/Shanghai")).timestamp())
    except ValueError:
        return None


def dom_answer_data(tree: Any, question_id: str, answer_id: str) -> dict[str, Any]:
    cards = class_nodes(tree, "AnswerCard")
    card_zops = [(card, parse_zop(card)) for card in cards]
    target = next((card for card, zop in card_zops if str(zop.get("itemId") or "") == answer_id), None)
    if target is None:
        if any(zop.get("itemId") for _, zop in card_zops):
            raise SourceUnavailableError("公开 HTML 未包含请求的目标回答")
        wrappers = class_nodes(tree, "QuestionAnswer-content")
        if len(wrappers) != 1:
            raise SourceUnavailableError("公开 HTML 未找到目标回答；正文可能不存在或需要登录")
        target = wrappers[0]
    content_nodes = class_nodes(target, "RichContent-inner")
    if len(content_nodes) != 1:
        raise SourceUnavailableError("目标回答没有唯一可定位的公开正文容器")
    target_text = " ".join(target.text_content().split())
    if "阅读全文" in target_text:
        raise SourceUnavailableError("公开 HTML 只有回答摘要，完整正文需要登录或展开")
    if any(marker in target_text for marker in ("内容已被删除", "回答不存在", "参数错误")):
        raise SourceUnavailableError("知乎回答已删除或不可用")
    time_nodes = class_nodes(target, "ContentItem-time")
    time_values = []
    for node in time_nodes:
        time_values.extend(node.xpath('.//*[@data-tooltip]/@data-tooltip'))
        time_values.append(" ".join(node.text_content().split()))
    published_text = next((value for value in time_values if "发布于" in value), None)
    updated_text = next((value for value in time_values if "编辑于" in value), None)
    zop = parse_zop(target)
    return {
        "id": answer_id,
        "question": {"id": question_id, "title": html_title(tree)},
        "author": html_author(target, zop),
        "content": lxml_html.tostring(content_nodes[0], encoding="unicode", method="html"),
        "created_time": html_timestamp(published_text),
        "updated_at_text": updated_text,
    }


def complete_html_item(
    data: dict[str, Any],
    question_id: str,
    answer_id: str,
) -> DiscoveryItem:
    question = data.get("question") if isinstance(data.get("question"), dict) else {}
    author = data.get("author") if isinstance(data.get("author"), dict) else {}
    if not str(question.get("title") or "").strip() or not str(author.get("name") or "").strip():
        raise SourceUnavailableError("公开 HTML 缺少真实问题标题或回答作者")
    item = answer_item_from_dict(data, question_id=question_id, answer_id=answer_id)
    if not item.paragraphs:
        raise SourceUnavailableError("公开 HTML 中目标回答正文为空")
    if item.published_at is None:
        raise SourceUnavailableError("公开 HTML 缺少可识别的回答发布时间")
    return item


def parse_answer_html(markup: str, url: str) -> DiscoveryItem:
    url_type, parts = parse_zhihu_url(url)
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
    initial = initial_answer(tree, answer_id)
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
        data["question"] = {**question, "id": question.get("id") or question_id, "title": question.get("title") or html_title(tree)}
        try:
            return complete_html_item(data, question_id, answer_id)
        except SourceUnavailableError:
            pass
    data = dom_answer_data(tree, question_id, answer_id)
    if initial_complete:
        overrides = {key: value for key, value in initial.items() if value is not None}
        data.update(overrides)
        for key in ("question", "author"):
            if isinstance(initial.get(key), dict):
                data[key] = {**data.get(key, {}), **initial[key]}
    return complete_html_item(data, question_id, answer_id)
