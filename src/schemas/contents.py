from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from src.schemas.viewpoints import ViewpointView


class ContentFilters(BaseModel):
    source_id: UUID | None = None
    search: str | None = Field(default=None, max_length=200)
    unread_only: bool = False
    content_type: Literal["video", "article"] | None = None


class ContentListItem(BaseModel):
    id: UUID
    source_id: UUID
    source_name: str
    platform: str
    title: str
    content_type: str
    published_at: datetime | None
    published_at_estimated: bool
    canonical_url: str
    availability: str
    availability_reason: str | None
    summary: str | None
    viewpoints: list[ViewpointView]
    unread: bool
    added_at: datetime
    read_at: datetime | None


class ContentPage(BaseModel):
    items: list[ContentListItem]
    next_cursor: str | None


class TranscriptSegmentView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    index: int
    start_ms: int
    end_ms: int
    text: str


class TranscriptView(BaseModel):
    id: UUID
    text: str
    provider: str
    model: str
    language: str | None
    segments: list[TranscriptSegmentView]


class AnalysisView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    summary: str
    provider: str
    model: str
    prompt_version: str
    schema_version: str
    input_hash: str
    updated_at: datetime


class ContentDetail(ContentListItem):
    body_text: str | None
    paragraphs: list[str]
    language: str | None
    duration_ms: int | None
    transcript: TranscriptView | None
    analysis: AnalysisView | None


class ReanalysisRequest(BaseModel):
    force: bool = False


JobStatus = Literal["queued", "running", "failed", "succeeded"]


class JobView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    kind: str
    status: JobStatus
    content_id: UUID | None
    subscription_id: UUID | None
    payload: dict
    attempt: int
    run_after: datetime
    last_error: str | None
    last_failed_at: datetime | None
    created_at: datetime
    updated_at: datetime
    content_title: str | None = None
    source_name: str | None = None
