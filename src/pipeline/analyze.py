from __future__ import annotations

import hashlib
from sqlalchemy import select

from src.db.models import Job, ResearchTopic, User
from src.jobs.progress import JobProgressTracker
from src.jobs.service import JobService
from src.schemas.auth import Principal
from src.services.analysis import AnalysisService


class AnalyzeHandler:
    def __init__(
        self,
        service: AnalysisService,
        progress_tracker: JobProgressTracker | None = None,
        job_service: JobService | None = None,
    ):
        self.service = service
        self.progress_tracker = progress_tracker
        self.job_service = job_service

    def __call__(self, job: Job) -> None:
        if job.content_id is None:
            raise ValueError("分析任务缺少 content_id")
        if self.progress_tracker is not None:
            self.progress_tracker.update(job.id, phase="analyzing", label="正在总结", percent=None)
        with self.service.session_factory() as session:
            user = session.scalar(select(User).where(User.id == job.user_id))
        if user is None:
            raise LookupError("任务用户不存在")
        principal = Principal(user_id=user.id, display_name=user.display_name)
        self.service.analyze_content(
            principal,
            job.content_id,
            force=bool(job.payload.get("force")),
            topic_hint=job.payload.get("topic_hint"),
            batch_id=job.batch_id,
        )
        if self.job_service is not None:
            with self.service.session_factory() as session:
                topic_ids = session.scalars(
                    select(ResearchTopic.id)
                    .where(ResearchTopic.user_id == principal.user_id)
                    .order_by(ResearchTopic.id)
                ).all()
            if topic_ids:
                topics_hash = hashlib.sha256(",".join(str(tid) for tid in topic_ids).encode("utf-8")).hexdigest()[:12]
                self.job_service.enqueue(
                    principal,
                    "classify_topics",
                    f"classify_topics:{job.content_id}:{job.id}:{topics_hash}",
                    content_id=job.content_id,
                    batch_id=job.batch_id,
                )
