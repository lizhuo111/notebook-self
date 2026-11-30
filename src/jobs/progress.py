from __future__ import annotations

from dataclasses import dataclass, field
from threading import Lock
import time
from uuid import UUID


@dataclass(frozen=True)
class JobProgress:
    phase: str
    label: str
    percent: int | None = None
    detail: str | None = None
    updated_at: float = field(default_factory=time.monotonic)


class JobProgressTracker:
    """Thread-safe in-memory tracker for live per-job stage progress."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._entries: dict[UUID, JobProgress] = {}

    def update(
        self,
        job_id: UUID | None,
        *,
        phase: str,
        label: str,
        percent: int | None = None,
        detail: str | None = None,
    ) -> None:
        if job_id is None:
            return
        clamped = None if percent is None else max(0, min(100, int(percent)))
        entry = JobProgress(phase=phase, label=label, percent=clamped, detail=detail)
        with self._lock:
            self._entries[job_id] = entry

    def get(self, job_id: UUID) -> JobProgress | None:
        with self._lock:
            return self._entries.get(job_id)

    def clear(self, job_id: UUID | None) -> None:
        if job_id is None:
            return
        with self._lock:
            self._entries.pop(job_id, None)


default_progress_tracker = JobProgressTracker()
