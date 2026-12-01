from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session, sessionmaker

from src.core.errors import ConflictError, NotFoundError
from src.db.base import utcnow
from src.db.models import (
    Analysis,
    Evidence,
    IngestionBatch,
    Job,
    LibraryItem,
    MediaAsset,
    Source,
    Subscription,
    Viewpoint,
    ViewpointTopic,
)
from src.db.session import get_default_session_factory
from src.schemas.auth import Principal
from src.schemas.batches import BatchView
from src.services.brief_state import invalidate_for_content
from src.services.media import MediaService


class BatchNotFoundError(NotFoundError):
    pass


class BatchService:
    """Manages ingestion batches with live stop and full rollback capabilities."""

    def __init__(
        self,
        session_factory: sessionmaker[Session] | None = None,
        media_service: MediaService | None = None,
        *,
        timezone_name: str | None = None,
    ):
        self.session_factory = session_factory or get_default_session_factory()
        self.media_service = media_service
        self.timezone_name = timezone_name

    def create_batch(
        self,
        principal: Principal,
        *,
        subscription_id: UUID | None = None,
        kind: str = "initial",
        range_start: datetime | None = None,
        range_end: datetime | None = None,
        previous_sync_cursor: dict | None = None,
    ) -> IngestionBatch:
        with self.session_factory() as session:
            batch = IngestionBatch(
                user_id=principal.user_id,
                subscription_id=subscription_id,
                kind=kind,
                status="running",
                range_start=range_start,
                range_end=range_end,
                previous_sync_cursor=previous_sync_cursor,
            )
            session.add(batch)
            session.commit()
            return batch

    def is_stopped(self, batch_id: UUID | None) -> bool:
        if batch_id is None:
            return False
        with self.session_factory() as session:
            status = session.scalar(select(IngestionBatch.status).where(IngestionBatch.id == batch_id))
            return status in {"stopped", "rolled_back"}

    def _hydrate(self, session: Session, batches: list[IngestionBatch]) -> list[BatchView]:
        if not batches:
            return []
        batch_ids = [batch.id for batch in batches]
        subscription_ids = {batch.subscription_id for batch in batches if batch.subscription_id is not None}
        source_by_sub: dict[UUID, tuple[UUID, str]] = {}
        if subscription_ids:
            rows = session.execute(
                select(Subscription.id, Source.id, Subscription.alias, Source.name)
                .join(Source, Source.id == Subscription.source_id)
                .where(Subscription.id.in_(subscription_ids))
            ).all()
            source_by_sub = {
                sub_id: (source_id, alias or name)
                for sub_id, source_id, alias, name in rows
            }

        job_counts: dict[UUID, dict[str, int]] = {}
        for batch_id, status, count in session.execute(
            select(Job.batch_id, Job.status, func.count(Job.id))
            .where(Job.batch_id.in_(batch_ids))
            .group_by(Job.batch_id, Job.status)
        ).all():
            if batch_id is not None:
                job_counts.setdefault(batch_id, {})[status] = int(count)

        item_counts: dict[UUID, int] = {
            batch_id: int(count)
            for batch_id, count in session.execute(
                select(LibraryItem.batch_id, func.count(LibraryItem.id))
                .where(LibraryItem.batch_id.in_(batch_ids), LibraryItem.deleted_at.is_(None))
                .group_by(LibraryItem.batch_id)
            ).all()
            if batch_id is not None
        }

        analyzed_counts: dict[UUID, int] = {
            batch_id: int(count)
            for batch_id, count in session.execute(
                select(LibraryItem.batch_id, func.count(func.distinct(Analysis.content_id)))
                .join(
                    Analysis,
                    (Analysis.content_id == LibraryItem.content_id) & (Analysis.user_id == LibraryItem.user_id),
                )
                .where(LibraryItem.batch_id.in_(batch_ids), LibraryItem.deleted_at.is_(None))
                .group_by(LibraryItem.batch_id)
            ).all()
            if batch_id is not None
        }

        edited_counts: dict[UUID, int] = {
            batch_id: int(count)
            for batch_id, count in session.execute(
                select(LibraryItem.batch_id, func.count(Viewpoint.id))
                .join(Viewpoint, Viewpoint.content_id == LibraryItem.content_id)
                .where(
                    LibraryItem.batch_id.in_(batch_ids),
                    LibraryItem.deleted_at.is_(None),
                    Viewpoint.user_id == LibraryItem.user_id,
                    Viewpoint.edited_by_user.is_(True),
                )
                .group_by(LibraryItem.batch_id)
            ).all()
            if batch_id is not None
        }

        views: list[BatchView] = []
        dirty = False
        for batch in batches:
            counts = job_counts.get(batch.id, {})
            queued = counts.get("queued", 0)
            running = counts.get("running", 0)
            active = queued + running
            succeeded = counts.get("succeeded", 0)
            failed = counts.get("failed", 0)
            cancelled = counts.get("cancelled", 0)
            total = active + succeeded + failed + cancelled
            effective_status = batch.status
            if batch.status == "running" and total > 0 and active == 0:
                effective_status = "completed"
                batch.status = "completed"
                batch.finished_at = batch.finished_at or utcnow()
                dirty = True
            non_cancelled = active + succeeded + failed
            if effective_status == "completed":
                progress_percent = 100
            elif effective_status == "rolled_back" or non_cancelled == 0:
                progress_percent = 0
            else:
                progress_percent = min(100, round((succeeded + failed) * 100 / non_cancelled))
            source_id, source_name = source_by_sub.get(batch.subscription_id, (None, None))
            views.append(
                BatchView(
                    id=batch.id,
                    subscription_id=batch.subscription_id,
                    source_id=source_id,
                    source_name=source_name,
                    kind=batch.kind,
                    status=effective_status,
                    range_start=batch.range_start,
                    range_end=batch.range_end,
                    total_jobs=total,
                    queued_jobs=queued,
                    running_jobs=running,
                    active_jobs=active,
                    succeeded_jobs=succeeded,
                    failed_jobs=failed,
                    cancelled_jobs=cancelled,
                    item_count=item_counts.get(batch.id, 0),
                    analyzed_item_count=analyzed_counts.get(batch.id, 0),
                    edited_viewpoint_count=edited_counts.get(batch.id, 0),
                    progress_percent=progress_percent,
                    created_at=batch.created_at,
                    finished_at=batch.finished_at,
                )
            )
        if dirty:
            session.commit()
        return views

    def list_batches(self, principal: Principal, *, limit: int = 20) -> list[BatchView]:
        if not 1 <= limit <= 100:
            raise ValueError("批次数量必须在 1 到 100 之间")
        with self.session_factory() as session:
            batches = session.scalars(
                select(IngestionBatch)
                .where(IngestionBatch.user_id == principal.user_id)
                .order_by(IngestionBatch.created_at.desc())
                .limit(limit)
            ).all()
            return self._hydrate(session, batches)

    def stop_batch(
        self,
        principal: Principal,
        batch_id: UUID,
        *,
        rollback: bool = False,
        force: bool = False,
    ) -> BatchView:
        cleanup_asset_ids: list[UUID] = []
        with self.session_factory() as session:
            batch = session.scalar(
                select(IngestionBatch).where(
                    IngestionBatch.id == batch_id,
                    IngestionBatch.user_id == principal.user_id,
                )
            )
            if batch is None:
                raise BatchNotFoundError("导入批次不存在")

            batch_content_ids = set(
                session.scalars(
                    select(LibraryItem.content_id).where(
                        LibraryItem.user_id == principal.user_id,
                        LibraryItem.batch_id == batch.id,
                    )
                ).all()
            )
            batch_content_ids.update(
                cid
                for cid in session.scalars(
                    select(Job.content_id).where(
                        Job.user_id == principal.user_id,
                        Job.batch_id == batch.id,
                        Job.content_id.is_not(None),
                    )
                ).all()
                if cid is not None
            )

            if rollback and not force and batch_content_ids:
                has_edited = session.scalar(
                    select(Viewpoint.id)
                    .where(
                        Viewpoint.user_id == principal.user_id,
                        Viewpoint.content_id.in_(batch_content_ids),
                        Viewpoint.edited_by_user.is_(True),
                    )
                    .limit(1)
                )
                if has_edited is not None:
                    raise ConflictError("本批次包含人工修订的观点，回撤将一并清除；确认后请传 force=true")

            cancel_reason = "用户已停止并回撤导入批次" if rollback else "用户已停止导入批次"
            session.execute(
                update(Job)
                .where(
                    Job.user_id == principal.user_id,
                    Job.batch_id == batch.id,
                    Job.status.in_(("queued", "running")),
                )
                .values(
                    status="cancelled",
                    lease_owner=None,
                    lease_expires_at=None,
                    last_error=cancel_reason,
                )
            )

            if rollback:
                if batch_content_ids:
                    viewpoint_ids = select(Viewpoint.id).where(
                        Viewpoint.user_id == principal.user_id,
                        Viewpoint.content_id.in_(batch_content_ids),
                    )
                    session.execute(delete(ViewpointTopic).where(ViewpointTopic.viewpoint_id.in_(viewpoint_ids)))
                    session.execute(delete(Evidence).where(Evidence.viewpoint_id.in_(viewpoint_ids)))
                    session.execute(
                        delete(Viewpoint).where(
                            Viewpoint.user_id == principal.user_id,
                            Viewpoint.content_id.in_(batch_content_ids),
                        )
                    )
                    session.execute(
                        delete(Analysis).where(
                            Analysis.user_id == principal.user_id,
                            Analysis.content_id.in_(batch_content_ids),
                        )
                    )
                    session.execute(
                        delete(LibraryItem).where(
                            LibraryItem.user_id == principal.user_id,
                            LibraryItem.batch_id == batch.id,
                        )
                    )
                    for content_id in batch_content_ids:
                        invalidate_for_content(
                            session,
                            principal.user_id,
                            content_id,
                            timezone_name=self.timezone_name,
                        )
                    cleanup_asset_ids = list(
                        session.scalars(
                            select(MediaAsset.id).where(MediaAsset.content_id.in_(batch_content_ids))
                        ).all()
                    )

                if batch.subscription_id is not None and batch.kind in {"initial", "resubscribe"}:
                    subscription = session.get(Subscription, batch.subscription_id)
                    if subscription is not None:
                        if batch.previous_sync_cursor is not None:
                            subscription.sync_cursor = dict(batch.previous_sync_cursor)
                        elif batch.kind == "initial":
                            lookback = (subscription.sync_cursor or {}).get("lookback_days", 7)
                            subscription.sync_cursor = {"lookback_days": lookback}
                            subscription.last_synced_at = None
                        subscription.last_error = None

                batch.status = "rolled_back"
                batch.finished_at = utcnow()
            else:
                if batch.status != "rolled_back":
                    batch.status = "stopped"
                    batch.finished_at = utcnow()

            session.commit()
            view = self._hydrate(session, [batch])[0]

        if rollback and self.media_service is not None:
            for asset_id in cleanup_asset_ids:
                try:
                    self.media_service.cleanup(asset_id)
                except Exception:
                    pass
        return view
