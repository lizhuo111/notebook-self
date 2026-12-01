from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, field_validator

from src.core.errors import DomainValidationError


class AnalysisValidationError(DomainValidationError):
    pass


@dataclass(frozen=True)
class EvidenceItem:
    evidence_id: str
    text: str

    def __post_init__(self):
        if re.fullmatch(r"(?:segment|paragraph):\d+", self.evidence_id) is None:
            raise ValueError("证据 ID 必须是 segment:{index} 或 paragraph:{index}")
        if not self.text.strip():
            raise ValueError("证据原文不能为空")


@dataclass(frozen=True)
class EvidenceDocument:
    items: list[EvidenceItem]


@dataclass(frozen=True)
class EvidenceChunk:
    items: list[EvidenceItem]


def chunk_document(document: EvidenceDocument, max_chars: int = 24000) -> list[EvidenceChunk]:
    if max_chars <= 0:
        raise ValueError("分块字符上限必须大于零")
    chunks = []
    current: list[EvidenceItem] = []
    size = 0
    for item in document.items:
        item_size = len(item.evidence_id) + len(item.text)
        if item_size > max_chars:
            raise ValueError(f"单条证据 {item.evidence_id} 超过 {max_chars} 字符，不能截断")
        if current and size + item_size > max_chars:
            chunks.append(EvidenceChunk(items=current))
            current = []
            size = 0
        current.append(item)
        size += item_size
    if current:
        chunks.append(EvidenceChunk(items=current))
    return chunks


class AnalysisRequest(BaseModel):
    title: str
    author: str
    platform: str
    published_at: datetime | None
    document: EvidenceDocument
    topic_hint: str | None = None
    part_number: int = Field(default=1, ge=1)
    part_count: int = Field(default=1, ge=1)


class EvidenceInput(BaseModel):
    evidence_id: str
    quote: str = Field(min_length=1)

    @field_validator("quote")
    @classmethod
    def quote_is_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("证据引文不能为空")
        return value


class ViewpointInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    type: Literal["interpretation", "prediction"]
    topic_label: str = Field(min_length=1)
    statement: str = Field(min_length=1)
    rationale: str | None = None
    subject: list[str] = Field(default_factory=list)
    direction: str | None = None
    time_range_start: str | None = None
    time_range_end: str | None = None
    conditions: list[str] = Field(default_factory=list)
    uncertainty: str | None = None
    position: int = Field(default=0, ge=0)
    evidence: list[EvidenceInput] = Field(min_length=1)

    @field_validator("topic_label")
    @classmethod
    def normalize_label(cls, value: str) -> str:
        label = " ".join(value.split())
        if not label:
            raise ValueError("主题不能为空")
        return label

    @field_validator("rationale", "direction", "time_range_start", "time_range_end", "uncertainty", mode="before")
    @classmethod
    def empty_optional_text_is_null(cls, value):
        if value is None:
            return None
        value = str(value).strip()
        return value or None


class AnalysisResult(BaseModel):
    summary: str = ""
    core_takeaway: str | None = None
    viewpoints: list[ViewpointInput] = Field(default_factory=list)

    @field_validator("core_takeaway", mode="before")
    @classmethod
    def empty_core_takeaway_is_null(cls, value):
        if value is None:
            return None
        cleaned = " ".join(str(value).split())
        return cleaned or None


class AnalysisProvider(Protocol):
    def analyze(self, request: AnalysisRequest) -> AnalysisResult: ...


def normalize_topic(value: str) -> str:
    return " ".join(value.strip().split()).casefold()
