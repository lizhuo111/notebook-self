from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from src.schemas.analysis import EvidenceInput


class ViewpointUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    type: Literal["interpretation", "prediction"]
    topic_label: str = Field(min_length=1)
    statement: str = Field(min_length=1)
    rationale: str | None
    subject: list[str]
    direction: str | None
    time_range_start: str | None
    time_range_end: str | None
    conditions: list[str]
    uncertainty: str | None
    evidence: list[EvidenceInput] = Field(min_length=1)

    @field_validator("topic_label")
    @classmethod
    def normalize_label(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("主题不能为空")
        return value


class EvidenceView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    evidence_key: str
    transcript_segment_id: UUID | None
    paragraph_index: int | None
    start_ms: int | None
    end_ms: int | None
    quote: str
    source_url: str


class ViewpointView(BaseModel):
    id: UUID
    analysis_id: UUID
    content_id: UUID
    type: Literal["interpretation", "prediction"]
    topic_key: str
    topic_label: str
    statement: str
    rationale: str | None
    subject: list[str]
    direction: str | None
    time_range_start: str | None
    time_range_end: str | None
    conditions: list[str]
    uncertainty: str | None
    position: int
    edited_by_user: bool
    updated_at: datetime
    evidence: list[EvidenceView]
    topic_ids: list[UUID] = Field(default_factory=list)


class ViewpointComparison(BaseModel):
    current: ViewpointView
    previous: ViewpointView


class TopicSummary(BaseModel):
    topic_key: str
    topic_label: str
    viewpoint_count: int
    interpretation_count: int
    prediction_count: int
    source_count: int
    latest_published_at: datetime | None


class ViewpointFeedItem(ViewpointView):
    source_id: UUID
    source_name: str
    platform: str
    content_title: str
    published_at: datetime | None
    canonical_url: str
