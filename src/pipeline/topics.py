from __future__ import annotations

from uuid import UUID

from sqlalchemy import select

from src.db.models import Job, User
from src.jobs.progress import JobProgressTracker
from src.schemas.auth import Principal
from src.services.topic_ai import TopicAIService


class ClassifyTopicsHandler:
    def __init__(self, service: TopicAIService, progress_tracker: JobProgressTracker | None = None):
        self.service = service
        self.progress_tracker = progress_tracker

    def __call__(self, job: Job) -> None:
        if job.content_id is None:
            raise ValueError("议题归类任务缺少 content_id")
        if self.progress_tracker is not None:
            self.progress_tracker.update(job.id, phase="classifying", label="正在归类议题", percent=None)
        with self.service.session_factory() as session:
            user = session.scalar(select(User).where(User.id == job.user_id))
        if user is None:
            raise LookupError("任务用户不存在")
        self.service.classify_content(
            Principal(user_id=user.id, display_name=user.display_name),
            job.content_id,
        )


class BackfillTopicHandler:
    def __init__(self, service: TopicAIService, progress_tracker: JobProgressTracker | None = None):
        self.service = service
        self.progress_tracker = progress_tracker

    def __call__(self, job: Job) -> None:
        raw_topic_id = (job.payload or {}).get("topic_id")
        if not raw_topic_id:
            raise ValueError("历史回扫任务缺少 topic_id")
        topic_id = UUID(str(raw_topic_id))
        if self.progress_tracker is not None:
            self.progress_tracker.update(job.id, phase="backfilling", label="正在回扫历史观点", percent=0)
        with self.service.session_factory() as session:
            user = session.scalar(select(User).where(User.id == job.user_id))
        if user is None:
            raise LookupError("任务用户不存在")

        def on_progress(done: int, total: int) -> None:
            if self.progress_tracker is None:
                return
            pct = int(done * 100 / total) if total > 0 else 100
            self.progress_tracker.update(
                job.id,
                phase="backfilling",
                label="正在回扫历史观点",
                percent=min(100, pct),
                detail=f"{done}/{total} 条观点" if total > 0 else None,
            )

        self.service.backfill_topic(
            Principal(user_id=user.id, display_name=user.display_name),
            topic_id,
            progress_callback=on_progress,
        )
