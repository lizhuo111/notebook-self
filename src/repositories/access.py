from __future__ import annotations

from collections.abc import Iterable
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from src.db.models import Content, Evidence, LibraryItem, Source


def accessible_source_filter(user_id: UUID):
    return or_(Source.visibility == "public", Source.owner_user_id == user_id)


def accessible_content_filters(user_id: UUID):
    return (
        LibraryItem.user_id == user_id,
        LibraryItem.deleted_at.is_(None),
        or_(Content.visibility == "public", Content.owner_user_id == user_id),
        accessible_source_filter(user_id),
    )


def get_owned_content(session: Session, user_id: UUID, content_id: UUID) -> Content | None:
    return session.scalar(
        select(Content)
        .join(LibraryItem, LibraryItem.content_id == Content.id)
        .join(Source, Source.id == Content.source_id)
        .where(Content.id == content_id, *accessible_content_filters(user_id))
    )


def batch_evidence_by_viewpoint(
    session: Session,
    viewpoint_ids: Iterable[UUID],
) -> dict[UUID, list[Evidence]]:
    ids = list(viewpoint_ids)
    if not ids:
        return {}
    rows = session.scalars(
        select(Evidence)
        .where(Evidence.viewpoint_id.in_(ids))
        .order_by(Evidence.viewpoint_id, Evidence.created_at, Evidence.id)
    ).all()
    grouped: dict[UUID, list[Evidence]] = {}
    for item in rows:
        grouped.setdefault(item.viewpoint_id, []).append(item)
    return grouped
