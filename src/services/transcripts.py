from __future__ import annotations

import inspect
import shutil
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from src.adapters.asr.registry import ASRRegistry, default_asr_registry
from src.adapters.storage.base import MediaStore
from src.adapters.storage.local import LocalMediaStore
from src.config import get_settings
from src.db.models import Evidence, IngestionBatch, Job, MediaAsset, Transcript, TranscriptSegment, User
from src.db.session import get_default_session_factory
from src.jobs.progress import JobProgressTracker, default_progress_tracker
from src.jobs.service import JobService
from src.repositories.access import get_owned_content
from src.schemas.auth import Principal
from src.services.media import MediaService


class TranscriptionService:
    def __init__(
        self,
        session_factory: sessionmaker[Session] | None = None,
        store: MediaStore | None = None,
        registry: ASRRegistry | None = None,
        job_service: JobService | None = None,
        cleanup_media: bool | None = None,
        media_service: MediaService | None = None,
        progress_tracker: JobProgressTracker | None = None,
    ):
        settings = get_settings()
        self.session_factory = session_factory or get_default_session_factory()
        self.store = store or LocalMediaStore(settings.media_dir)
        self.registry = registry or default_asr_registry(settings)
        self.job_service = job_service or JobService(self.session_factory)
        self.cleanup_media = settings.cleanup_media_after_transcribe if cleanup_media is None else cleanup_media
        self.progress_tracker = progress_tracker or default_progress_tracker
        self.media_service = media_service or MediaService(
            self.session_factory,
            store=self.store,
            job_service=self.job_service,
            progress_tracker=self.progress_tracker,
        )

    def _batch_stopped(self, batch_id: UUID | None) -> bool:
        if batch_id is None:
            return False
        with self.session_factory() as session:
            status = session.scalar(select(IngestionBatch.status).where(IngestionBatch.id == batch_id))
            return status in {"stopped", "rolled_back"}

    def _ensure_analysis_job(
        self,
        session: Session,
        user_id: UUID,
        content_id: UUID,
        *,
        batch_id: UUID | None = None,
    ) -> None:
        user = session.get(User, user_id)
        if user is None:
            raise LookupError("任务用户不存在")
        key = f"analyze:{content_id}"
        existing = session.scalar(select(Job).where(Job.user_id == user.id, Job.idempotency_key == key))
        if existing is not None and existing.status == "cancelled":
            key = f"analyze:{content_id}:{uuid4().hex}"
        self.job_service.enqueue(
            Principal(user_id=user.id, display_name=user.display_name),
            "analyze",
            key,
            content_id=content_id,
            batch_id=batch_id,
            session=session,
        )

    def transcribe_content(
        self,
        content_id: UUID,
        provider_name: str | None = None,
        *,
        user_id: UUID | None = None,
        batch_id: UUID | None = None,
        job_id: UUID | None = None,
    ) -> Transcript:
        user_id = user_id or get_settings().local_user_id
        if self._batch_stopped(batch_id):
            raise PermissionError("所属导入批次已停止，跳过转写")
        provider = self.registry.get(provider_name)
        if job_id is not None:
            self.progress_tracker.update(job_id, phase="transcribing", label="正在转录", percent=None)
        with self.session_factory() as session:
            content = get_owned_content(session, user_id, content_id)
            if content is None:
                raise PermissionError("内容不存在或当前用户无权访问")
            transcript = session.scalar(select(Transcript).where(Transcript.content_id == content.id))
            if transcript is not None and provider_name is None:
                self._ensure_analysis_job(session, user_id, content.id, batch_id=batch_id)
                session.commit()
                return transcript
            asset = session.scalar(select(MediaAsset).where(MediaAsset.content_id == content.id))
            if asset is None:
                raise FileNotFoundError("没有可转写的音频；请先下载媒体")
            storage_key = asset.storage_key
            input_hash = asset.sha256
            language = content.language
        temporary_path = None
        try:
            with self.store.open(storage_key) as stored, NamedTemporaryFile(
                suffix=Path(storage_key).suffix, delete=False
            ) as temporary:
                temporary_path = Path(temporary.name)
                shutil.copyfileobj(stored, temporary)
            def _report(phase: str, label: str, percent: int | None, detail: str | None) -> None:
                if job_id is not None:
                    self.progress_tracker.update(
                        job_id,
                        phase=phase,
                        label=label,
                        percent=percent,
                        detail=detail,
                    )

            transcribe_params = inspect.signature(provider.transcribe).parameters
            if "progress_callback" in transcribe_params:
                result = provider.transcribe(temporary_path, language=language, progress_callback=_report)
            else:
                result = provider.transcribe(temporary_path, language=language)
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)
        with self.session_factory() as session:
            transcript = session.scalar(select(Transcript).where(Transcript.content_id == content.id))
            if transcript is None:
                transcript = Transcript(
                    content_id=content.id,
                    text=result.text,
                    provider=result.provider,
                    model=result.model,
                    language=result.language,
                    input_hash=input_hash,
                )
                session.add(transcript)
                session.flush()
            old_segments = session.scalars(
                select(TranscriptSegment).where(TranscriptSegment.transcript_id == transcript.id)
            ).all()
            old_by_index = {segment.index: segment for segment in old_segments}
            replacements = {segment.index: segment for segment in result.segments}
            linked_evidence = {
                segment.id: session.scalars(
                    select(Evidence).where(Evidence.transcript_segment_id == segment.id)
                ).all()
                for segment in old_segments
            }
            for old in old_segments:
                replacement = replacements.get(old.index)
                for evidence in linked_evidence[old.id]:
                    quote = " ".join(evidence.quote.split())
                    if (
                        replacement is None
                        or not quote
                        or quote not in " ".join(replacement.text.split())
                    ):
                        raise ValueError("重转写结果不再包含已有观点证据；已保留原转写")
            for old in old_segments:
                replacement = replacements.get(old.index)
                if replacement is None:
                    session.delete(old)
                else:
                    old.start_ms = replacement.start_ms
                    old.end_ms = replacement.end_ms
                    old.text = replacement.text
                    for evidence in linked_evidence[old.id]:
                        evidence.start_ms = replacement.start_ms
                        evidence.end_ms = replacement.end_ms
            for segment in result.segments:
                if segment.index not in old_by_index:
                    session.add(
                        TranscriptSegment(
                            transcript_id=transcript.id,
                            index=segment.index,
                            start_ms=segment.start_ms,
                            end_ms=segment.end_ms,
                            text=segment.text,
                        )
                    )
            transcript.text = result.text
            transcript.provider = result.provider
            transcript.model = result.model
            transcript.language = result.language
            transcript.input_hash = input_hash
            session.flush()
            session.expire(transcript, ["segments"])
            len(transcript.segments)
            if self._batch_stopped(batch_id):
                session.rollback()
                raise PermissionError("所属导入批次已停止，放弃保存转写")
            self._ensure_analysis_job(session, user_id, content.id, batch_id=batch_id)
            asset_id = session.scalar(select(MediaAsset.id).where(MediaAsset.content_id == content.id))
            session.commit()
        if self.cleanup_media and asset_id is not None:
            self.media_service.cleanup(asset_id)
        return transcript
