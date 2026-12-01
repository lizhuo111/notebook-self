from __future__ import annotations

from src.db.models import Job
from src.jobs.progress import JobProgressTracker
from src.services.briefs import BriefService


class BriefHandler:
    """Retired brief handler: safely no-ops any legacy queued brief job without invoking LLM."""

    def __init__(self, service: BriefService, progress_tracker: JobProgressTracker | None = None):
        self.service = service
        self.progress_tracker = progress_tracker

    def __call__(self, job: Job) -> None:
        return None
