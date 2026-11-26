from datetime import date

from sqlalchemy import select

from src.db.models import Job, User
from src.schemas.auth import Principal
from src.services.briefs import BriefService


class BriefHandler:
    def __init__(self, service: BriefService):
        self.service = service

    def __call__(self, job: Job) -> None:
        try:
            brief_date = date.fromisoformat(job.payload["brief_date"])
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError("简报任务缺少有效的 brief_date") from error
        with self.service.session_factory() as session:
            user = session.scalar(select(User).where(User.id == job.user_id))
        if user is None:
            raise LookupError("任务用户不存在")
        self.service.generate(
            Principal(user_id=user.id, display_name=user.display_name),
            brief_date,
        )
