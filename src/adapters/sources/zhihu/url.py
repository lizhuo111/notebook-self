from __future__ import annotations

import re
from urllib.parse import quote, unquote, urlparse

from src.adapters.sources.base import SourceURLInvalidError

ZHIHU_HOSTS = frozenset({"zhihu.com", "www.zhihu.com"})


def parse_zhihu_url(url: str) -> tuple[str, tuple[str, ...]]:
    parsed = None
    try:
        parsed = urlparse(url.strip())
        valid_port = parsed.port in {None, 443}
    except (AttributeError, ValueError):
        valid_port = False
    if (
        parsed is None
        or parsed.scheme != "https"
        or (parsed.hostname or "").lower() not in ZHIHU_HOSTS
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


def member_url(token: str, kind: str = "people") -> str:
    return f"https://www.zhihu.com/{kind}/{quote(token, safe='')}"
