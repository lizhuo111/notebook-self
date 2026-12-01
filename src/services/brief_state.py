from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session


def invalidate_for_content(
    session: Session,
    user_id: UUID,
    content_id: UUID,
    *,
    timezone_name: str | None = None,
) -> None:
    """No-op: daily briefs have been retired in favor of research topics."""
    return None
