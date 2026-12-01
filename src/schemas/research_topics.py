from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Literal, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


def compute_topic_fingerprint(rows: list[tuple[UUID, datetime]]) -> str:
    payload = [
        {"id": str(vid), "updated_at": (ts.replace(tzinfo=UTC) if ts.tzinfo is None else ts.astimezone(UTC)).isoformat()}
        for vid, ts in sorted(rows, key=lambda item: str(item[0]))
    ]
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()


class ResearchTopicCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=1000)
    seed_content_id: UUID | None = None
    seed_viewpoint_id: UUID | None = None
    auto_backfill: bool = True

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("议题名称不能为空")
        return cleaned


class ResearchTopicUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=1000)
    sort_order: int | None = None
    rescan: bool = False

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("议题名称不能为空")
        return cleaned


class ResearchTopicBriefRef(BaseModel):
    id: UUID
    name: str


class ResearchTopicView(BaseModel):
    id: UUID
    name: str
    description: str
    sort_order: int
    video_count: int
    viewpoint_count: int
    backfill_running: bool = False
    synthesis_generated_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class ResearchTopicMutationResponse(BaseModel):
    topic: ResearchTopicView
    backfill_job_id: UUID | None = None


class TopicSourceOption(BaseModel):
    source_id: UUID
    source_name: str
    platform: str
    video_count: int


SynthesisLabel = Literal["演变主线", "核心共识", "主要分歧", "风险边界"]


class TopicSynthesisItem(BaseModel):
    label: str = Field(min_length=1, max_length=40)
    text: str = Field(min_length=1)
    viewpoint_ids: list[UUID] = Field(min_length=1)


class TopicSynthesisView(BaseModel):
    items: list[TopicSynthesisItem]
    model: str
    provider: str
    generated_at: datetime
    is_stale: bool = False


class TopicTimelineNode(BaseModel):
    content_id: UUID
    source_id: UUID
    source_name: str
    platform: str
    title: str
    published_at: datetime | None
    headline: str
    has_prediction: bool
    viewpoint_count: int
    primary_viewpoint_id: UUID
    topic_viewpoint_ids: list[UUID]
    all_viewpoint_count: int
    other_topic_ids: list[UUID] = Field(default_factory=list)


class TopicTimelineResponse(BaseModel):
    topic: ResearchTopicView
    items: list[TopicTimelineNode]
    next_cursor: str | None = None
    available_months: list[str]
    available_sources: list[TopicSourceOption]
    synthesis: TopicSynthesisView | None = None


class PoolVideoItem(BaseModel):
    content_id: UUID
    source_id: UUID
    source_name: str
    platform: str
    title: str
    published_at: datetime | None
    headline: str
    has_prediction: bool
    viewpoint_count: int
    topics: list[ResearchTopicBriefRef] = Field(default_factory=list)


class PoolVideoPage(BaseModel):
    items: list[PoolVideoItem]
    next_cursor: str | None = None
    total_count: int
    unassigned_count: int


class SynthesizeTopicRequest(BaseModel):
    force: bool = False


class ClassificationTopicInput(BaseModel):
    id: UUID
    name: str
    description: str


class ClassificationViewpointInput(BaseModel):
    id: UUID
    content_title: str
    topic_label: str
    statement: str
    subject: list[str] = Field(default_factory=list)


class TopicClassificationRequest(BaseModel):
    topics: list[ClassificationTopicInput]
    viewpoints: list[ClassificationViewpointInput]


class ViewpointAssignment(BaseModel):
    viewpoint_id: UUID
    topic_ids: list[UUID] = Field(default_factory=list)


class TopicClassificationResult(BaseModel):
    assignments: list[ViewpointAssignment] = Field(default_factory=list)


class SynthesisViewpointInput(BaseModel):
    viewpoint_id: UUID
    content_id: UUID
    source_name: str
    content_title: str
    published_at: datetime | None
    type: Literal["interpretation", "prediction"]
    topic_label: str
    statement: str
    rationale: str | None = None
    quote: str | None = None


class TopicSynthesisRequest(BaseModel):
    topic_name: str
    topic_description: str
    viewpoints: list[SynthesisViewpointInput]


class TopicSynthesisResult(BaseModel):
    items: list[TopicSynthesisItem] = Field(default_factory=list)


class TopicClassificationProvider(Protocol):
    provider: str
    model: str

    def classify_topics(self, request: TopicClassificationRequest) -> TopicClassificationResult: ...


class TopicSynthesisProvider(Protocol):
    provider: str
    model: str

    def synthesize_topic(self, request: TopicSynthesisRequest) -> TopicSynthesisResult: ...
