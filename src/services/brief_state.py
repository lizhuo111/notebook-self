from __future__ import annotations

from datetime import UTC
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.config import get_settings
from src.db.models import Content, DailyBrief


def invalidate_for_content(
    session: Session,
    user_id: UUID,
    content_id: UUID,
    *,
    timezone_name: str | None = None,
) -> None:
    content = session.get(Content, content_id)
    if content is None:
        return
    published_at = content.published_at
    if published_at is None and content.published_at_estimated:
        published_at = content.imported_at
    if published_at is None:
        return
    if published_at.tzinfo is None:
        published_at = published_at.replace(tzinfo=UTC)
    brief_date = published_at.astimezone(ZoneInfo(timezone_name or get_settings().timezone)).date()
    brief = session.scalar(
        select(DailyBrief).where(DailyBrief.user_id == user_id, DailyBrief.brief_date == brief_date)
    )
    if brief is not None:
        brief.is_stale = True
        brief.status = "stale"
