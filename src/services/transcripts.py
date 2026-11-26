from __future__ import annotations

import shutil
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from src.adapters.asr.registry import ASRRegistry, default_asr_registry
from src.adapters.storage.base import MediaStore
from src.adapters.storage.local import LocalMediaStore
from src.config import get_settings
from src.db.models import Job, MediaAsset, Transcript, TranscriptSegment, User
from src.db.session import SessionLocal
from src.jobs.service import JobService
from src.schemas.auth import Principal
from src.services.media import MediaService, owned_content


class TranscriptionService:
    def __init__(
        self,
        session_factory: sessionmaker[Session] = SessionLocal,
        store: MediaStore | None = None,
        registry: ASRRegistry | None = None,
        job_service: JobService | None = None,
        cleanup_media: bool | None = None,
        media_service: MediaService | None = None,
    ):
        settings = get_settings()
        self.session_factory = session_factory
        self.store = store or LocalMediaStore(settings.media_dir)
        self.registry = registry or default_asr_registry(settings)
        self.job_service = job_service or JobService(session_factory)
        self.cleanup_media = settings.cleanup_media_after_transcribe if cleanup_media is None else cleanup_media
        self.media_service = media_service or MediaService(session_factory, store=self.store, job_service=self.job_service)

    def transcribe_content(
        self,
        content_id: UUID,
        provider_name: str | None = None,
        *,
        user_id: UUID | None = None,
    ) -> Transcript:
        user_id = user_id or get_settings().local_user_id
        provider = self.registry.get(provider_name)
        with self.session_factory() as session:
            content = owned_content(session, user_id, content_id)
            if content is None:
                raise PermissionError("内容不存在或当前用户无权访问")
            transcript = session.scalar(select(Transcript).where(Transcript.content_id == content.id))
            if transcript is not None and provider_name is None:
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
            else:
                session.execute(delete(TranscriptSegment).where(TranscriptSegment.transcript_id == transcript.id))
                transcript.text = result.text
                transcript.provider = result.provider
                transcript.model = result.model
                transcript.language = result.language
                transcript.input_hash = input_hash
            for segment in result.segments:
                session.add(
                    TranscriptSegment(
                        transcript_id=transcript.id,
                        index=segment.index,
                        start_ms=segment.start_ms,
                        end_ms=segment.end_ms,
                        text=segment.text,
                    )
                )
            session.commit()
            asset_id = session.scalar(select(MediaAsset.id).where(MediaAsset.content_id == content.id))
        user = None
        with self.session_factory() as session:
            user = session.get(User, user_id)
        if user is None:
            raise LookupError("任务用户不存在")
        self.job_service.enqueue(
            Principal(user_id=user.id, display_name=user.display_name),
            "analyze",
            f"analyze:{content.id}",
            content_id=content.id,
        )
        if self.cleanup_media and asset_id is not None:
            self.media_service.cleanup(asset_id)
        return transcript
