from datetime import date

from sqlalchemy import select

from src.db.models import Job, User
from src.jobs.progress import JobProgressTracker
from src.schemas.auth import Principal
from src.services.briefs import BriefService


class BriefHandler:
    def __init__(self, service: BriefService, progress_tracker: JobProgressTracker | None = None):
        self.service = service
        self.progress_tracker = progress_tracker

    def __call__(self, job: Job) -> None:
        try:
            brief_date = date.fromisoformat(job.payload["brief_date"])
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError("简报任务缺少有效的 brief_date") from error
        if self.progress_tracker is not None:
            self.progress_tracker.update(job.id, phase="briefing", label="正在生成简报", percent=None)
        with self.service.session_factory() as session:
            user = session.scalar(select(User).where(User.id == job.user_id))
        if user is None:
            raise LookupError("任务用户不存在")
        self.service.generate(
            Principal(user_id=user.id, display_name=user.display_name),
            brief_date,
        )
