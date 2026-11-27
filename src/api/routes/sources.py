from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status

from src.adapters.sources.registry import UnsupportedSourceError
from src.api.deps import get_current_principal
from src.schemas.auth import Principal
from src.schemas.sources import ManualSyncRequest, SourceSubscribeRequest, SourceView, SubscriptionPatch
from src.services.sources import SourceNotFoundError, SourceService


router = APIRouter(tags=["sources"])


def get_source_service(request: Request) -> SourceService:
    return request.app.state.source_service


@router.post("/sources", status_code=status.HTTP_201_CREATED)
def subscribe(
    payload: SourceSubscribeRequest,
    principal: Principal = Depends(get_current_principal),
    service: SourceService = Depends(get_source_service),
):
    try:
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
        }
    except UnsupportedSourceError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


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
    try:
        return service.update_subscription(
            principal,
            subscription_id,
            group_name=payload.group_name,
            alias=payload.alias,
            enabled=payload.enabled,
        )
    except SourceNotFoundError as error:
        raise HTTPException(status_code=404, detail="订阅不存在") from error


@router.post("/subscriptions/{subscription_id}/sync", status_code=status.HTTP_202_ACCEPTED)
def sync_subscription(
    subscription_id: UUID,
    payload: ManualSyncRequest | None = None,
    principal: Principal = Depends(get_current_principal),
    service: SourceService = Depends(get_source_service),
):
    try:
        job = service.sync_subscription(
            principal,
            subscription_id,
            request_id=payload.request_id if payload else None,
        )
        return {"id": job.id, "kind": job.kind, "status": job.status}
    except SourceNotFoundError as error:
        raise HTTPException(status_code=404, detail="订阅不存在") from error
    except UnsupportedSourceError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
