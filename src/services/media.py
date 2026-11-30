from __future__ import annotations

import inspect
import mimetypes
from tempfile import TemporaryDirectory
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from src.adapters.sources.registry import SourceRegistry, default_registry
from src.adapters.storage.base import MediaStore
from src.adapters.storage.local import LocalMediaStore
from src.config import get_settings
from src.core.file_lock import FileLock
from src.db.models import Content, IngestionBatch, Job, MediaAsset, User
from src.db.session import get_default_session_factory
from src.jobs.progress import JobProgressTracker, default_progress_tracker
from src.jobs.service import JobService
from src.repositories.access import get_owned_content as owned_content
from src.schemas.auth import Principal


class MediaService:
    def __init__(
        self,
        session_factory: sessionmaker[Session] | None = None,
        registry: SourceRegistry | None = None,
        store: MediaStore | None = None,
        job_service: JobService | None = None,
        progress_tracker: JobProgressTracker | None = None,
    ):
        from pathlib import Path

        settings = get_settings()
        self.session_factory = session_factory or get_default_session_factory()
        self.registry = registry or default_registry()
        self.store = store or LocalMediaStore(settings.media_dir)
        self.job_service = job_service or JobService(self.session_factory)
        self.progress_tracker = progress_tracker or default_progress_tracker
        lock_root = self.store.root if isinstance(self.store, LocalMediaStore) else settings.media_dir
        self._reference_lock = FileLock(Path(lock_root) / ".references.lock")

    def _batch_stopped(self, batch_id: UUID | None) -> bool:
        if batch_id is None:
            return False
        with self.session_factory() as session:
            status = session.scalar(select(IngestionBatch.status).where(IngestionBatch.id == batch_id))
            return status in {"stopped", "rolled_back"}

    def download_content(
        self,
        content_id: UUID,
        user_id: UUID,
        *,
        asr_provider: str | None = None,
        batch_id: UUID | None = None,
        job_id: UUID | None = None,
    ) -> MediaAsset:
        if asr_provider not in {None, "local", "openai"}:
            raise ValueError(f"不支持的 ASR Provider：{asr_provider}")
        if self._batch_stopped(batch_id):
            raise PermissionError("所属导入批次已停止，跳过下载")
        with self.session_factory() as session:
            content = owned_content(session, user_id, content_id)
            if content is None:
                raise PermissionError("内容不存在或当前用户无权访问")
            user = session.get(User, user_id)
            if content.availability != "available":
                raise ValueError(f"内容当前不可下载：{content.availability_reason or content.availability}")
            adapter = self.registry.for_platform(content.platform)
        if job_id is not None:
            self.progress_tracker.update(job_id, phase="downloading", label="正在下载", percent=0)
        with TemporaryDirectory(prefix="insights-download-") as directory:
            from pathlib import Path

            def _report(percent: int | None, detail: str | None) -> None:
                if job_id is not None:
                    self.progress_tracker.update(
                        job_id,
                        phase="downloading",
                        label="正在下载",
                        percent=percent,
                        detail=detail,
                    )

            download_params = inspect.signature(adapter.download).parameters
            if "progress_callback" in download_params:
                downloaded = adapter.download(content, Path(directory), progress_callback=_report)
            else:
                downloaded = adapter.download(content, Path(directory))
            if self._batch_stopped(batch_id):
                raise PermissionError("所属导入批次已停止，放弃保存下载文件")
            with self._reference_lock:
                stored = self.store.put(downloaded)
                with self.session_factory() as session:
                    asset = session.scalar(select(MediaAsset).where(MediaAsset.content_id == content.id))
                    if asset is None:
                        asset = MediaAsset(content_id=content.id, kind="audio")
                        session.add(asset)
                    asset.storage_key = stored.storage_key
                    asset.original_url = content.canonical_url
                    asset.mime_type = mimetypes.guess_type(downloaded.name)[0]
                    asset.sha256 = stored.sha256
                    asset.size_bytes = stored.size_bytes
                    session.commit()
        transcribe_key = f"transcribe:{content.id}"
        with self.session_factory() as session:
            existing_transcribe = session.scalar(
                select(Job).where(
                    Job.user_id == user.id,
                    Job.idempotency_key == transcribe_key,
                )
            )
        if existing_transcribe is not None and (
            existing_transcribe.status == "cancelled"
            or (
                asr_provider is not None
                and existing_transcribe.status not in {"queued", "running"}
                and existing_transcribe.payload.get("asr_provider") != asr_provider
            )
        ):
            transcribe_key = f"transcribe:{content.id}:{asr_provider or 'default'}:{uuid4().hex}"
        self.job_service.enqueue(
            Principal(user_id=user.id, display_name=user.display_name),
            "transcribe",
            transcribe_key,
            content_id=content.id,
            batch_id=batch_id,
            payload={"asr_provider": asr_provider} if asr_provider is not None else None,
        )
        return asset

    def cleanup(self, asset_id: UUID) -> None:
        with self._reference_lock:
            with self.session_factory() as session:
                asset = session.get(MediaAsset, asset_id)
                if asset is None:
                    return
                storage_key = asset.storage_key
                remaining_reference = session.scalar(
                    select(MediaAsset.id)
                    .where(MediaAsset.storage_key == storage_key, MediaAsset.id != asset.id)
                    .limit(1)
                )
                delete_file = remaining_reference is None
                session.delete(asset)
                session.commit()
            if delete_file:
                self.store.delete(storage_key)
