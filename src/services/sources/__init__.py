from __future__ import annotations

from datetime import date, datetime
from uuid import UUID

from sqlalchemy.orm import Session, sessionmaker

from src.adapters.sources.registry import SourceRegistry, default_registry
from src.db.models import Content, Job, Subscription
from src.db.session import get_default_session_factory
from src.jobs.service import JobService
from src.schemas.auth import Principal
from src.schemas.sources import RangeAnalyzeResponse, RangePreviewResponse, SourceView
from src.services.sources.discovery import DiscoveryService
from src.services.sources.importers import MediaImportService
from src.services.sources.store import (
    DiscoveryResult,
    SourceContentStore,
    SourceNotFoundError,
    ZhihuAnswersImportResult,
)
from src.services.sources.subscriptions import SubscriptionService


class SourceService:
    """Facade coordinating subscriptions, discovery, and one-off source imports."""

    def __init__(
        self,
        session_factory: sessionmaker[Session] | None = None,
        registry: SourceRegistry | None = None,
        job_service: JobService | None = None,
    ):
        self.session_factory = session_factory or get_default_session_factory()
        self.registry = registry or default_registry()
        self.job_service = job_service or JobService(self.session_factory)
        self.store = SourceContentStore(self.session_factory, self.job_service)
        self.subscriptions = SubscriptionService(self.session_factory, self.registry, self.job_service, self.store)
        self.discovery = DiscoveryService(self.session_factory, self.registry, self.store)
        self.importers = MediaImportService(self.session_factory, self.registry, self.store)

    def subscribe(
        self,
        principal: Principal,
        url: str,
        group_name: str = "默认",
        lookback_days: int = 7,
    ) -> Subscription:
        return self.subscriptions.subscribe(principal, url, group_name, lookback_days=lookback_days)

    def subscribe_with_job(
        self,
        principal: Principal,
        url: str,
        group_name: str = "默认",
        *,
        lookback_days: int = 7,
    ) -> tuple[Subscription, Job]:
        return self.subscriptions.subscribe_with_job(principal, url, group_name, lookback_days=lookback_days)

    def import_video(
        self,
        principal: Principal,
        url: str,
        *,
        asr_provider: str | None = None,
    ) -> Content:
        return self.importers.import_video(principal, url, asr_provider=asr_provider)

    def import_article(self, principal: Principal, url: str) -> Content:
        return self.importers.import_article(principal, url)

    def import_zhihu_answers(self, principal: Principal, name: str, limit: int = 20) -> ZhihuAnswersImportResult:
        return self.importers.import_zhihu_answers(principal, name, limit=limit)

    def discover_subscription(
        self,
        subscription_id: UUID,
        now: datetime,
        *,
        batch_id: UUID | None = None,
    ) -> DiscoveryResult:
        return self.discovery.discover_subscription(subscription_id, now, batch_id=batch_id)

    def preview_range(
        self,
        principal: Principal,
        source_id: UUID,
        start_date: date,
        end_date: date,
        *,
        limit: int = 60,
        timezone_name: str | None = None,
    ) -> RangePreviewResponse:
        return self.discovery.preview_range(
            principal,
            source_id,
            start_date,
            end_date,
            limit=limit,
            timezone_name=timezone_name,
        )

    def analyze_range(
        self,
        principal: Principal,
        source_id: UUID,
        start_date: date,
        end_date: date,
        *,
        selected_urls: list[str] | None = None,
        asr_provider: str | None = None,
        timezone_name: str | None = None,
    ) -> RangeAnalyzeResponse:
        return self.discovery.analyze_range(
            principal,
            source_id,
            start_date,
            end_date,
            selected_urls=selected_urls,
            asr_provider=asr_provider,
            timezone_name=timezone_name,
        )

    def list_sources(self, principal: Principal) -> list[SourceView]:
        return self.subscriptions.list_sources(principal)

    def update_subscription(
        self,
        principal: Principal,
        subscription_id: UUID,
        *,
        group_name: str | None = None,
        alias: str | None = None,
        enabled: bool | None = None,
    ) -> SourceView:
        return self.subscriptions.update_subscription(
            principal,
            subscription_id,
            group_name=group_name,
            alias=alias,
            enabled=enabled,
        )

    def sync_subscription(
        self,
        principal: Principal,
        subscription_id: UUID,
        *,
        request_id: str | None = None,
    ) -> Job:
        return self.subscriptions.sync_subscription(principal, subscription_id, request_id=request_id)


__all__ = [
    "DiscoveryResult",
    "DiscoveryService",
    "MediaImportService",
    "SourceContentStore",
    "SourceNotFoundError",
    "SourceService",
    "SubscriptionService",
    "ZhihuAnswersImportResult",
]
