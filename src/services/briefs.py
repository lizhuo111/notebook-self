from __future__ import annotations

from datetime import date
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session, sessionmaker

from src.config import Settings, get_settings
from src.core.errors import FeatureDisabledError
from src.db.models import Job
from src.db.session import get_default_session_factory
from src.jobs.service import JobService
from src.schemas.auth import Principal
from src.schemas.briefs import BriefProvider, BriefView

BRIEF_DISABLED_MESSAGE = "今日简报功能已下线，请使用议题研究工作台"


class BriefService:
    """Retired daily brief service: preserves constructor compatibility while blocking all LLM/job execution."""

    def __init__(
        self,
        session_factory: sessionmaker[Session] | None = None,
        provider: BriefProvider | None = None,
        job_service: JobService | None = None,
        timezone_name: str | None = None,
        *,
        settings: Settings | None = None,
    ):
        self.session_factory = session_factory or get_default_session_factory()
        self.provider = provider
        self.job_service = job_service or JobService(self.session_factory)
        self._settings = settings
        self.timezone = ZoneInfo(timezone_name or (settings or get_settings()).timezone)

    def get(self, principal: Principal, brief_date: date) -> BriefView:
        raise FeatureDisabledError(BRIEF_DISABLED_MESSAGE)

    def generate(self, principal: Principal, brief_date: date) -> BriefView:
        raise FeatureDisabledError(BRIEF_DISABLED_MESSAGE)

    def request_refresh(self, principal: Principal, brief_date: date) -> Job:
        raise FeatureDisabledError(BRIEF_DISABLED_MESSAGE)
