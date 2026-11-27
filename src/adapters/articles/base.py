from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol


from src.core.errors import DomainValidationError


class ArticleExtractionError(DomainValidationError):
    pass


@dataclass(frozen=True)
class ArticleDocument:
    url: str
    title: str
    author: str
    published_at: datetime | None
    paragraphs: list[str]

    @property
    def text(self) -> str:
        return "\n\n".join(self.paragraphs)


class ArticleExtractor(Protocol):
    def extract(self, url: str) -> ArticleDocument: ...
