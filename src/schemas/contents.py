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
    core_takeaway: str | None = None
    topic_ids: list[UUID] = Field(default_factory=list)
    active_job_stage: str | None = None
    active_job_progress: int | None = None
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
    core_takeaway: str | None = None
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


JobStatus = Literal["queued", "running", "failed", "succeeded", "cancelled"]


class JobView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    kind: str
    status: JobStatus
    queue_position: int | None = None
    content_id: UUID | None
    subscription_id: UUID | None
    batch_id: UUID | None = None
    payload: dict
    attempt: int
    run_after: datetime
    last_error: str | None
    last_failed_at: datetime | None
    created_at: datetime
    updated_at: datetime
    content_title: str | None = None
    source_name: str | None = None


class QueueStageSummary(BaseModel):
    kind: str
    running: int = 0
    queued: int = 0
    succeeded: int = 0
    failed: int = 0
    cancelled: int = 0


class QueueItemView(BaseModel):
    id: UUID
    kind: str
    status: JobStatus
    queue_position: int | None = None
    content_id: UUID | None = None
    content_title: str | None = None
    source_name: str | None = None
    batch_id: UUID | None = None
    attempt: int = 0
    run_after: datetime
    last_error: str | None = None
    last_failed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class QueueTaskView(BaseModel):
    job_id: UUID
    kind: str
    status: Literal["running", "queued", "failed"]
    title: str
    source_name: str | None = None
    content_id: UUID | None = None
    batch_id: UUID | None = None
    stage_label: str
    progress_percent: int | None = None
    progress_detail: str | None = None
    queue_position: int | None = None
    retry_backoff: bool = False
    run_after: datetime
    last_error: str | None = None
    updated_at: datetime


class QueueSummaryView(BaseModel):
    running: int = 0
    queued: int = 0
    active: int = 0
    succeeded: int = 0
    failed: int = 0
    cancelled: int = 0
    total: int = 0
    completed: int = 0
    progress_percent: int = 0
    wave_total: int = 0
    wave_completed: int = 0
    wave_succeeded: int = 0
    wave_failed: int = 0
    wave_active: int = 0
    wave_progress_percent: int = 0
    active_batches: int = 0
    stages: list[QueueStageSummary] = Field(default_factory=list)
    active_jobs: list[QueueItemView] = Field(default_factory=list)
    tasks: list[QueueTaskView] = Field(default_factory=list)
