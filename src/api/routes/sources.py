from uuid import UUID

from fastapi import APIRouter, Depends, Request, status

from src.api.deps import get_current_principal
from src.schemas.auth import Principal
from src.schemas.sources import (
    ManualSyncRequest,
    RangeAnalyzeRequest,
    RangeAnalyzeResponse,
    RangePreviewRequest,
    RangePreviewResponse,
    SourceSubscribeRequest,
    SourceView,
    SubscriptionPatch,
)
from src.services.sources import SourceService


router = APIRouter(tags=["sources"])


def get_source_service(request: Request) -> SourceService:
    return request.app.state.source_service


@router.post("/sources", status_code=status.HTTP_201_CREATED)
def subscribe(
    payload: SourceSubscribeRequest,
    principal: Principal = Depends(get_current_principal),
    service: SourceService = Depends(get_source_service),
):
    subscription, job = service.subscribe_with_job(
        principal,
        payload.url,
        payload.group_name,
        lookback_days=payload.lookback_days,
    )
    return {
        "subscription_id": subscription.id,
        "source_id": subscription.source_id,
        "discovery_job_id": job.id,
        "batch_id": job.batch_id,
    }


@router.get("/sources", response_model=list[SourceView])
def list_sources(
    principal: Principal = Depends(get_current_principal),
    service: SourceService = Depends(get_source_service),
):
    return service.list_sources(principal)


@router.patch("/subscriptions/{subscription_id}", response_model=SourceView)
def update_subscription(
    subscription_id: UUID,
    payload: SubscriptionPatch,
    principal: Principal = Depends(get_current_principal),
    service: SourceService = Depends(get_source_service),
):
    return service.update_subscription(
        principal,
        subscription_id,
        group_name=payload.group_name,
        alias=payload.alias,
        enabled=payload.enabled,
    )


@router.post("/subscriptions/{subscription_id}/sync", status_code=status.HTTP_202_ACCEPTED)
def sync_subscription(
    subscription_id: UUID,
    payload: ManualSyncRequest | None = None,
    principal: Principal = Depends(get_current_principal),
    service: SourceService = Depends(get_source_service),
):
    job = service.sync_subscription(
        principal,
        subscription_id,
        request_id=payload.request_id if payload else None,
    )
    return {"id": job.id, "kind": job.kind, "status": job.status}


@router.post("/sources/{source_id}/history/preview", response_model=RangePreviewResponse)
def preview_source_history(
    source_id: UUID,
    payload: RangePreviewRequest,
    request: Request,
    principal: Principal = Depends(get_current_principal),
    service: SourceService = Depends(get_source_service),
):
    settings = getattr(request.app.state, "settings", None)
    return service.preview_range(
        principal,
        source_id,
        payload.start_date,
        payload.end_date,
        limit=payload.limit,
        timezone_name=settings.timezone if settings is not None else None,
    )


@router.post(
    "/sources/{source_id}/history/analyze",
    response_model=RangeAnalyzeResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def analyze_source_history(
    source_id: UUID,
    payload: RangeAnalyzeRequest,
    request: Request,
    principal: Principal = Depends(get_current_principal),
    service: SourceService = Depends(get_source_service),
):
    settings = getattr(request.app.state, "settings", None)
    return service.analyze_range(
        principal,
        source_id,
        payload.start_date,
        payload.end_date,
        selected_urls=payload.selected_urls,
        asr_provider=payload.asr_provider,
        timezone_name=settings.timezone if settings is not None else None,
    )
