from urllib.parse import urlparse

from src.adapters.sources.base import SourceAdapter
from src.core.errors import DomainValidationError


class UnsupportedSourceError(DomainValidationError):
    pass


class SourceRegistry:
    def __init__(self, adapters: list[SourceAdapter]):
        self.adapters = adapters

    def for_url(self, url: str) -> SourceAdapter:
        host = (urlparse(url).hostname or "").lower()
        for adapter in self.adapters:
            if any(host == candidate or host.endswith(f".{candidate}") for candidate in adapter.hosts):
                return adapter
        raise UnsupportedSourceError("不支持的来源链接；请提供 YouTube、B 站或知乎链接")

    def for_platform(self, platform: str) -> SourceAdapter:
        for adapter in self.adapters:
            if adapter.platform == platform:
                return adapter
        raise UnsupportedSourceError(f"不支持的平台：{platform}")


def default_registry(session_store=None) -> SourceRegistry:
    from src.adapters.sources.ytdlp import BilibiliSourceAdapter, YouTubeSourceAdapter
    from src.adapters.sources.zhihu import ZhihuSourceAdapter

    return SourceRegistry([
        YouTubeSourceAdapter(session_store=session_store),
        BilibiliSourceAdapter(session_store=session_store),
        ZhihuSourceAdapter(session_store=session_store),
    ])
