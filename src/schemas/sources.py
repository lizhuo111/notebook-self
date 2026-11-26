from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class SourceSubscribeRequest(BaseModel):
    url: str = Field(min_length=1)
    group_name: str = "默认"


class SubscriptionPatch(BaseModel):
    group_name: str | None = None
    alias: str | None = None
    enabled: bool | None = None


class VideoImportRequest(BaseModel):
    url: str = Field(min_length=1)


class ManualSyncRequest(BaseModel):
    request_id: str | None = None


class SourceView(BaseModel):
    source_id: UUID
    subscription_id: UUID
    platform: str
    name: str
    alias: str | None
    group_name: str
    enabled: bool
    canonical_url: str
    unread_count: int
    last_error: str | None
    last_synced_at: datetime | None
