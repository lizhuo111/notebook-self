from __future__ import annotations

import re
from datetime import datetime
from typing import Callable

import requests
import trafilatura
from lxml import etree, html

from src.adapters.articles.base import ArticleDocument, ArticleExtractionError, ArticleExtractor


BLOCKED_MARKERS = ("环境异常", "访问过于频繁", "完成验证", "操作频繁", "内容已被删除")


def normalize_paragraphs(values: list[str]) -> list[str]:
    result = []
    for value in values:
        text = " ".join(value.split())
        if text:
            result.append(text)
    return result


def local_paragraphs(text: str, filename: str) -> list[str]:
    looks_like_html = filename.lower().endswith((".html", ".htm")) or bool(
        re.search(r"<(?:html|body|article|div|section|p|script|style)\b", text, re.IGNORECASE)
    )
    if not looks_like_html:
        return normalize_paragraphs(text.splitlines())
    tree = html.fromstring(text)
    for element in tree.xpath("//script | //style | //noscript"):
        element.drop_tree()
    return normalize_paragraphs(
        [element.text_content() for element in tree.xpath("//p | //li | //section[not(.//p) and not(.//li)]")]
    )


class WeChatArticleExtractor(ArticleExtractor):
    def __init__(self, fetcher: Callable[..., requests.Response] | None = None, timeout: float = 20):
        self.fetcher = fetcher or requests.get
        self.timeout = timeout

    def extract(self, url: str) -> ArticleDocument:
        try:
            response = self.fetcher(url, timeout=self.timeout)
            response.raise_for_status()
        except requests.RequestException as error:
            raise ArticleExtractionError("无法获取公众号文章，请检查链接、网络或改用本地 HTML 导入") from error
        return self.parse(response.text, url)

    @staticmethod
    def _metadata(tree, *names: str) -> str | None:
        for name in names:
            values = tree.xpath(f"//meta[@property='{name}' or @name='{name}']/@content")
            if values and values[0].strip():
                return values[0].strip()
        return None

    def parse(self, markup: str, url: str) -> ArticleDocument:
        try:
            tree = html.fromstring(markup)
        except (etree.ParserError, ValueError) as error:
            raise ArticleExtractionError("文章不是有效的 HTML，请重新保存后再导入") from error
        paragraphs: list[str] = []
        extracted = trafilatura.extract(
            markup,
            output_format="xml",
            include_comments=False,
            include_tables=True,
            favor_recall=True,
        )
        if extracted:
            extracted_tree = etree.fromstring(extracted.encode("utf-8"))
            paragraphs = normalize_paragraphs(
                ["".join(element.itertext()) for element in extracted_tree.xpath("//p | //item")]
            )
        containers = tree.xpath("//*[@id='js_content']") or [tree]
        for container in containers:
            for element in container.xpath("//script | //style | //noscript"):
                element.drop_tree()
            container_paragraphs = normalize_paragraphs(
                [
                    element.text_content()
                    for element in container.xpath(".//p | .//li | .//section[not(.//p) and not(.//li)]")
                ]
            )
            if container_paragraphs and (
                not paragraphs or all(paragraph in paragraphs for paragraph in container_paragraphs)
            ):
                paragraphs = container_paragraphs
            if paragraphs:
                break
        if not paragraphs:
            visible_text = " ".join(tree.text_content().split())
            if any(marker in visible_text for marker in BLOCKED_MARKERS):
                raise ArticleExtractionError("公众号要求访问验证或文章不可访问，请稍后重试或手动导入 HTML")
            raise ArticleExtractionError("未能提取文章正文，请检查链接或手动导入 HTML／文本")
        title = self._metadata(tree, "og:title", "twitter:title")
        if not title:
            title_values = tree.xpath("//title/text()")
            title = title_values[0].strip() if title_values else "未命名公众号文章"
        author = self._metadata(tree, "author", "og:article:author")
        if not author:
            author_values = [value.strip() for value in tree.xpath("//*[@id='js_name']//text()") if value.strip()]
            author = " ".join(author_values) if author_values else "公众号文章"
        published_value = self._metadata(tree, "article:published_time", "publishdate")
        try:
            published_at = datetime.fromisoformat(published_value) if published_value else None
        except ValueError:
            published_at = None
        return ArticleDocument(
            url=url,
            title=title,
            author=author,
            published_at=published_at,
            paragraphs=paragraphs,
        )
