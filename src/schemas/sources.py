from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field


class SourceSubscribeRequest(BaseModel):
    url: str = Field(min_length=1)
    group_name: str = "默认"
    lookback_days: Literal[7, 30, 90, 365] = 365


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
