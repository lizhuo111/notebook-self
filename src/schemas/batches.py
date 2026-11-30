from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel


BatchKind = Literal["initial", "resubscribe", "range"]
BatchStatus = Literal["running", "completed", "stopped", "rolled_back"]


class BatchStopRequest(BaseModel):
    rollback: bool = False
    force: bool = False


class BatchView(BaseModel):
    id: UUID
    subscription_id: UUID | None
    source_id: UUID | None = None
    source_name: str | None = None
    kind: str
    status: BatchStatus
    range_start: datetime | None
    range_end: datetime | None
    total_jobs: int
    queued_jobs: int = 0
    running_jobs: int = 0
    active_jobs: int
    succeeded_jobs: int
    failed_jobs: int
    cancelled_jobs: int
    item_count: int
    analyzed_item_count: int = 0
    edited_viewpoint_count: int
    progress_percent: int = 0
    created_at: datetime
    finished_at: datetime | None
