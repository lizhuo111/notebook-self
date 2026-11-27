from __future__ import annotations

from datetime import date, datetime
from typing import Literal, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class BriefValidationError(ValueError):
    pass


class BriefViewpointInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    viewpoint_id: UUID
    content_id: UUID
    source_name: str
    title: str
    type: Literal["interpretation", "prediction"]
    topic_label: str
    statement: str
    edited_by_user: bool


class BriefRequest(BaseModel):
    brief_date: date
    viewpoints: list[BriefViewpointInput]


class BriefHighlightInput(BaseModel):
    text: str = Field(min_length=1)
    viewpoint_id: UUID


class BriefResult(BaseModel):
    summary: str = ""
    highlights: list[BriefHighlightInput] = Field(default_factory=list)


class BriefProvider(Protocol):
    def summarize(self, request: BriefRequest) -> BriefResult: ...


class BriefHighlight(BaseModel):
    text: str
    viewpoint_id: UUID
    content_id: UUID


class BriefView(BaseModel):
    id: UUID | None
    brief_date: date
    status: Literal["missing", "ready", "stale"]
    summary: str
    highlights: list[BriefHighlight]
    content_ids: list[UUID]
    content_count: int
    interpretation_count: int
    prediction_count: int
    is_stale: bool
    generated_at: datetime | None
    timezone: str | None = None
    source_names: dict[str, str] = Field(default_factory=dict)
