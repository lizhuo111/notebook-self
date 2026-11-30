from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field


class SourceSubscribeRequest(BaseModel):
    url: str = Field(min_length=1)
    group_name: str = "默认"
    lookback_days: Literal[7, 30, 90, 365] = 7


class SubscriptionPatch(BaseModel):
    group_name: str | None = None
    alias: str | None = None
    enabled: bool | None = None


class VideoImportRequest(BaseModel):
    url: str = Field(min_length=1)
    asr_provider: Literal["local", "openai"] | None = None


class ZhihuImportRequest(BaseModel):
    url: str = Field(min_length=1)


class ZhihuAnswersImportRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    limit: int = Field(
        default=20,
        ge=1,
        le=100,
        description="本次最多处理的回答数量；不影响订阅发现的时间边界（默认 365 天）",
    )


class ManualSyncRequest(BaseModel):
    request_id: str | None = None


class SourceView(BaseModel):
    source_id: UUID
    subscription_id: UUID | None
    platform: str
    name: str
    alias: str | None
    group_name: str
    enabled: bool
    canonical_url: str
    unread_count: int
    last_error: str | None
    last_synced_at: datetime | None
    subscribed: bool = True
    syncable: bool = True


class RangePreviewRequest(BaseModel):
    start_date: date
    end_date: date
    limit: int = Field(default=60, ge=1, le=100)


class RangeCandidateItem(BaseModel):
    external_id: str
    canonical_url: str
    title: str
    published_at: datetime | None
    duration_ms: int | None
    content_type: str
    availability: str
    already_in_library: bool
    already_analyzed: bool


class RangePreviewResponse(BaseModel):
    source_id: UUID
    start_date: date
    end_date: date
    items: list[RangeCandidateItem]
    total_duration_ms: int


class RangeAnalyzeRequest(BaseModel):
    start_date: date
    end_date: date
    selected_urls: list[str] | None = None
    asr_provider: Literal["local", "openai"] | None = None


class RangeAnalyzeResponse(BaseModel):
    batch_id: UUID
    queued_count: int
    skipped_count: int
