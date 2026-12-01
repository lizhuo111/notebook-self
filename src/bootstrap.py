from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from src.adapters.articles.base import ArticleExtractor
from src.adapters.asr.base import ASRProvider
from src.adapters.asr.registry import ASRRegistry, default_asr_registry
from src.adapters.auth.platforms import PlatformSessionStore
from src.adapters.sources.registry import SourceRegistry, default_registry
from src.adapters.storage.base import MediaStore
from src.adapters.storage.local import LocalMediaStore
from src.config import Settings, get_settings
from src.db.models import Job, User
from src.db.session import make_session_factory
from src.jobs.progress import JobProgressTracker
from src.jobs.scheduler import Scheduler
from src.jobs.service import JobService
from src.jobs.types import JobHandler
from src.jobs.worker import Worker
from src.pipeline.analyze import AnalyzeHandler
from src.pipeline.brief import BriefHandler
from src.pipeline.download import DownloadHandler
from src.pipeline.topics import BackfillTopicHandler, ClassifyTopicsHandler
from src.pipeline.transcribe import TranscribeHandler
from src.schemas.analysis import AnalysisProvider
from src.schemas.auth import Principal
from src.schemas.briefs import BriefProvider
from src.services.analysis import AnalysisService
from src.services.batches import BatchService
from src.services.bilibili_qr import BilibiliQRService
from src.services.briefs import BriefService
from src.services.content_queries import ContentQueryService
from src.services.health import RuntimeHealth
from src.services.imports import ImportService
from src.services.media import MediaService
from src.services.platform_auth import PlatformAuthService
from src.services.research_topics import ResearchTopicService
from src.services.setup import SetupService
from src.services.sources import SourceService
from src.services.topic_ai import TopicAIService
from src.services.transcripts import TranscriptionService
from src.services.viewpoints import ViewpointService


@dataclass(kw_only=True)
class ApplicationServices:
    settings: Settings
    session_factory: sessionmaker[Session]
    job_service: JobService
    source_service: SourceService
    import_service: ImportService
    analysis_service: AnalysisService
    viewpoint_service: ViewpointService
    content_query_service: ContentQueryService
    brief_service: BriefService
    batch_service: BatchService
    research_topic_service: ResearchTopicService
    topic_ai_service: TopicAIService
    media_service: MediaService
    transcription_service: TranscriptionService
    setup_service: SetupService
    platform_auth_service: PlatformAuthService
    bilibili_qr_service: BilibiliQRService
    scheduler: Scheduler
    worker: Worker
    handlers: dict[str, JobHandler]
    progress_tracker: JobProgressTracker = field(default_factory=JobProgressTracker)
    health: RuntimeHealth = field(default_factory=RuntimeHealth)
    engine: Engine | None = None

    def principal(self) -> Principal:
        with self.session_factory() as session:
            user = session.get(User, self.settings.local_user_id)
            if user is None:
                if not self.settings.local_mode:
                    raise PermissionError("Authentication is required")
                user = User(
                    id=self.settings.local_user_id,
                    display_name=self.settings.local_user_name,
                    is_local=True,
                )
                session.add(user)
                session.commit()
            return Principal(user_id=user.id, display_name=user.display_name)

    def close(self) -> None:
        if self.engine is not None:
            self.engine.dispose()


def build_services(
    *,
    settings: Settings | None = None,
    session_factory: sessionmaker[Session] | None = None,
    source_registry: SourceRegistry | None = None,
    asr_registry: ASRRegistry | None = None,
    analysis_provider: AnalysisProvider | None = None,
    brief_provider: BriefProvider | None = None,
    article_extractor: ArticleExtractor | None = None,
    media_store: MediaStore | None = None,
) -> ApplicationServices:
    owned_engine = None
    if settings is None:
        settings = get_settings()
    if session_factory is None:
        owned_engine, session_factory = make_session_factory(settings.database_url)
    session_store = PlatformSessionStore(settings.auth_dir)
    resolved_registry = source_registry or default_registry(session_store=session_store)
    jobs = JobService(session_factory, lease_seconds=settings.job_lease_seconds)
    sources = SourceService(session_factory, resolved_registry, jobs)
    imports = ImportService(session_factory, article_extractor, jobs)
    analysis = AnalysisService(
        session_factory,
        analysis_provider,
        settings.chunk_size,
        settings.llm_analysis_attempts,
        timezone_name=settings.timezone,
        settings=settings,
    )
    viewpoints = ViewpointService(session_factory, analysis, timezone_name=settings.timezone)
    progress_tracker = JobProgressTracker()
    store = media_store or LocalMediaStore(settings.media_dir)
    media = MediaService(session_factory, resolved_registry, store, jobs, progress_tracker=progress_tracker)
    transcription = TranscriptionService(
        session_factory,
        store,
        asr_registry or default_asr_registry(settings),
        jobs,
        settings.cleanup_media_after_transcribe,
        media,
        progress_tracker=progress_tracker,
    )
    briefs = BriefService(session_factory, brief_provider, jobs, settings.timezone, settings=settings)
    batches = BatchService(session_factory, media, timezone_name=settings.timezone)
    research_topics = ResearchTopicService(session_factory, jobs, timezone_name=settings.timezone)
    topic_ai = TopicAIService(session_factory, settings=settings)
    setup_service = SetupService(settings)
    platform_auth_service = PlatformAuthService(session_store)
    bilibili_qr_service = BilibiliQRService(session_store)

    def discover(job: Job) -> None:
        if job.subscription_id is None:
            raise ValueError("发现任务缺少 subscription_id")
        progress_tracker.update(job.id, phase="discovering", label="正在获取视频列表", percent=None)
        sources.discover_subscription(job.subscription_id, datetime.now().astimezone(), batch_id=job.batch_id)

    handlers: dict[str, JobHandler] = {
        "discover": discover,
        "download": DownloadHandler(media),
        "transcribe": TranscribeHandler(transcription),
        "analyze": AnalyzeHandler(analysis, progress_tracker, jobs),
        "classify_topics": ClassifyTopicsHandler(topic_ai, progress_tracker),
        "backfill_topic": BackfillTopicHandler(topic_ai, progress_tracker),
        "brief": BriefHandler(briefs, progress_tracker),
    }
    return ApplicationServices(
        settings=settings,
        session_factory=session_factory,
        job_service=jobs,
        source_service=sources,
        import_service=imports,
        analysis_service=analysis,
        viewpoint_service=viewpoints,
        content_query_service=ContentQueryService(
            session_factory,
            jobs,
            viewpoints,
            progress_tracker=progress_tracker,
        ),
        brief_service=briefs,
        batch_service=batches,
        research_topic_service=research_topics,
        topic_ai_service=topic_ai,
        media_service=media,
        transcription_service=transcription,
        setup_service=setup_service,
        platform_auth_service=platform_auth_service,
        bilibili_qr_service=bilibili_qr_service,
        scheduler=Scheduler(
            session_factory,
            job_service=jobs,
            timezone_name=settings.timezone,
            hour=settings.scheduler_hour,
            minute=settings.scheduler_minute,
        ),
        worker=Worker(
            jobs,
            heartbeat_interval=settings.job_heartbeat_seconds,
            progress_tracker=progress_tracker,
        ),
        handlers=handlers,
        progress_tracker=progress_tracker,
        engine=owned_engine,
    )
