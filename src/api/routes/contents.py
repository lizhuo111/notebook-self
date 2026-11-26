from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from src.api.deps import get_current_principal
from src.schemas.auth import Principal
from src.schemas.contents import ContentDetail, ContentFilters, ContentPage, JobView, ReanalysisRequest
from src.services.analysis import EditedAnalysisError
from src.services.content_queries import ContentNotFoundError, ContentQueryService


router = APIRouter(tags=["contents"])


def get_content_query_service(request: Request) -> ContentQueryService:
    return request.app.state.content_query_service


def _timeline(
    principal: Principal,
    service: ContentQueryService,
    source_id: UUID | None,
    q: str | None,
    unread_only: bool,
    content_type: str | None,
    cursor: str | None,
    limit: int,
):
    try:
        return service.list(
            principal,
            ContentFilters(source_id=source_id, search=q, unread_only=unread_only, content_type=content_type),
            cursor=cursor,
            limit=limit,
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.get("/contents", response_model=ContentPage)
def list_contents(
    source_id: UUID | None = None,
    q: str | None = None,
    unread_only: bool = False,
    content_type: str | None = None,
    cursor: str | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    principal: Principal = Depends(get_current_principal),
    service: ContentQueryService = Depends(get_content_query_service),
):
    return _timeline(principal, service, source_id, q, unread_only, content_type, cursor, limit)


@router.get("/sources/{source_id}/timeline", response_model=ContentPage)
def source_timeline(
    source_id: UUID,
    q: str | None = None,
    unread_only: bool = False,
    content_type: str | None = None,
    cursor: str | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    principal: Principal = Depends(get_current_principal),
    service: ContentQueryService = Depends(get_content_query_service),
):
    return _timeline(principal, service, source_id, q, unread_only, content_type, cursor, limit)


@router.get("/contents/{content_id}", response_model=ContentDetail)
def get_content(
    content_id: UUID,
    principal: Principal = Depends(get_current_principal),
    service: ContentQueryService = Depends(get_content_query_service),
):
    try:
        return service.get_detail(principal, content_id)
    except ContentNotFoundError as error:
        raise HTTPException(status_code=404, detail="内容不存在") from error


@router.post("/contents/{content_id}/read")
def mark_read(
    content_id: UUID,
    principal: Principal = Depends(get_current_principal),
    service: ContentQueryService = Depends(get_content_query_service),
):
    try:
        membership = service.mark_read(principal, content_id)
        return {"id": content_id, "read_at": membership.read_at}
    except ContentNotFoundError as error:
        raise HTTPException(status_code=404, detail="内容不存在") from error


@router.post("/sources/{source_id}/read-all")
def mark_all_read(
    source_id: UUID,
    principal: Principal = Depends(get_current_principal),
    service: ContentQueryService = Depends(get_content_query_service),
):
    return {"source_id": source_id, "updated": service.mark_all_read(principal, source_id)}


@router.post("/contents/{content_id}/reanalyze", response_model=JobView, status_code=status.HTTP_202_ACCEPTED)
def reanalyze(
    content_id: UUID,
    payload: ReanalysisRequest | None = None,
    principal: Principal = Depends(get_current_principal),
    service: ContentQueryService = Depends(get_content_query_service),
):
    try:
        return service.request_reanalysis(principal, content_id, force=payload.force if payload else False)
    except ContentNotFoundError as error:
        raise HTTPException(status_code=404, detail="内容不存在") from error
    except EditedAnalysisError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
