from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request

from src.api.deps import get_current_principal
from src.schemas.auth import Principal
from src.schemas.batches import BatchStopRequest, BatchView
from src.services.batches import BatchService

router = APIRouter(tags=["batches"])


def get_batch_service(request: Request) -> BatchService:
    return request.app.state.batch_service


@router.get("/batches", response_model=list[BatchView])
def list_batches(
    limit: int = Query(default=20, ge=1, le=100),
    principal: Principal = Depends(get_current_principal),
    service: BatchService = Depends(get_batch_service),
):
    return service.list_batches(principal, limit=limit)


@router.post("/batches/{batch_id}/stop", response_model=BatchView)
def stop_batch(
    batch_id: UUID,
    payload: BatchStopRequest | None = None,
    principal: Principal = Depends(get_current_principal),
    service: BatchService = Depends(get_batch_service),
):
    request = payload or BatchStopRequest()
    return service.stop_batch(principal, batch_id, rollback=request.rollback, force=request.force)
