from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class WeChatImportRequest(BaseModel):
    urls: list[str] = Field(min_length=1)


class ImportedContentView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    source_id: UUID
    title: str
    canonical_url: str
    visibility: str


class WeChatImportResult(BaseModel):
    url: str
    content: ImportedContentView | None
    error: str | None
