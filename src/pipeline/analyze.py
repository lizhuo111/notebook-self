from sqlalchemy import select

from src.db.models import Job, User
from src.schemas.auth import Principal
from src.services.analysis import AnalysisService


class AnalyzeHandler:
    def __init__(self, service: AnalysisService):
        self.service = service

    def __call__(self, job: Job) -> None:
        if job.content_id is None:
            raise ValueError("分析任务缺少 content_id")
        with self.service.session_factory() as session:
            user = session.scalar(select(User).where(User.id == job.user_id))
        if user is None:
            raise LookupError("任务用户不存在")
        self.service.analyze_content(
            Principal(user_id=user.id, display_name=user.display_name),
            job.content_id,
            force=bool(job.payload.get("force")),
            topic_hint=job.payload.get("topic_hint"),
        )
