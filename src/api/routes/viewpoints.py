from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from src.api.deps import get_current_principal
from src.schemas.analysis import AnalysisValidationError
from src.schemas.auth import Principal
from src.schemas.viewpoints import (
    TopicSummary,
    ViewpointComparison,
    ViewpointFeedItem,
    ViewpointUpdate,
    ViewpointView,
)
from src.services.viewpoints import ViewpointNotFoundError, ViewpointService


router = APIRouter(tags=["viewpoints"])


def get_viewpoint_service(request: Request) -> ViewpointService:
    return request.app.state.viewpoint_service


@router.get("/topics", response_model=list[TopicSummary])
def list_topics(
    limit: int = Query(default=50, ge=1, le=200),
    principal: Principal = Depends(get_current_principal),
    service: ViewpointService = Depends(get_viewpoint_service),
):
    return service.list_topics(principal, limit=limit)


@router.get("/viewpoints", response_model=list[ViewpointFeedItem])
def list_viewpoints(
    topic_key: str | None = None,
    viewpoint_type: Literal["interpretation", "prediction"] | None = Query(default=None, alias="type"),
    source_id: UUID | None = None,
    q: str | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    principal: Principal = Depends(get_current_principal),
    service: ViewpointService = Depends(get_viewpoint_service),
):
    return service.list_viewpoints(
        principal,
        topic_key=topic_key,
        viewpoint_type=viewpoint_type,
        source_id=source_id,
        search=q,
        limit=limit,
    )


@router.patch("/viewpoints/{viewpoint_id}", response_model=ViewpointView)
def update_viewpoint(
    viewpoint_id: UUID,
    payload: ViewpointUpdate,
    principal: Principal = Depends(get_current_principal),
    service: ViewpointService = Depends(get_viewpoint_service),
):
    try:
        updated = service.update(principal, viewpoint_id, payload)
        return service.get_view(principal, updated.id)
    except ViewpointNotFoundError as error:
        raise HTTPException(status_code=404, detail="观点不存在") from error
    except AnalysisValidationError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.get("/viewpoints/{viewpoint_id}/comparison", response_model=ViewpointComparison | None)
def compare_viewpoint(
    viewpoint_id: UUID,
    principal: Principal = Depends(get_current_principal),
    service: ViewpointService = Depends(get_viewpoint_service),
):
    try:
        return service.compare(principal, viewpoint_id)
    except ViewpointNotFoundError as error:
        raise HTTPException(status_code=404, detail="观点不存在") from error
