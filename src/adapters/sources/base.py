from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

from src.core.errors import UpstreamUnavailableError
from src.db.models import Content, Source


class SourceError(UpstreamUnavailableError):
    status_code = 502


class SourceFetchError(SourceError):
    pass


class SourceUnavailableError(SourceError):
    status_code = 422


class SourceURLInvalidError(SourceError):
    status_code = 400


@dataclass()
class SourceProfile:
    platform: str
    external_id: str
    name: str
    canonical_url: str
    avatar_url: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass()
class DiscoveryItem:
    external_id: str
    canonical_url: str
    title: str
    published_at: datetime | None
    content_type: str = "video"
    availability: str = "available"
    availability_reason: str | None = None
    duration_ms: int | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    paragraphs: list[str] = field(default_factory=list)


@dataclass()
class DiscoveryPage:
    items: list[DiscoveryItem]
    next_cursor: str | None = None


class SourceAdapter(Protocol):
    platform: str
    hosts: tuple[str, ...]

    def profile(self, url: str) -> SourceProfile: ...

    def discover(self, source: Source, since: datetime, cursor: str | None = None) -> DiscoveryPage: ...

    def video(self, url: str) -> DiscoveryItem: ...

    def download(self, content: Content, destination: Path) -> Path: ...


class ArticleSourceAdapter(SourceAdapter, Protocol):
    def article(self, url: str) -> DiscoveryItem: ...
