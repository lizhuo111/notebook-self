from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from src.api.deps import get_current_principal
from src.schemas.auth import Principal
from src.schemas.contents import JobStatus, JobView, QueueSummaryView
from src.services.content_queries import ContentQueryService


router = APIRouter(tags=["jobs"])


def get_content_query_service(request: Request) -> ContentQueryService:
    return request.app.state.content_query_service


@router.get("/jobs/summary", response_model=QueueSummaryView)
def get_queue_summary(
    active_limit: int = Query(default=50, ge=1, le=100),
    principal: Principal = Depends(get_current_principal),
    service: ContentQueryService = Depends(get_content_query_service),
):
    return service.get_queue_summary(principal, active_limit=active_limit)


@router.get("/jobs", response_model=list[JobView])
def list_jobs(
    status_filter: JobStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=100),
    principal: Principal = Depends(get_current_principal),
    service: ContentQueryService = Depends(get_content_query_service),
):
    return service.list_job_views(principal, status=status_filter, limit=limit)


@router.get("/jobs/{job_id}", response_model=JobView)
def get_job(
    job_id: UUID,
    principal: Principal = Depends(get_current_principal),
    service: ContentQueryService = Depends(get_content_query_service),
):
    job = service.get_job_view(principal, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    return job


@router.post("/jobs/{job_id}/retry", response_model=JobView, status_code=status.HTTP_202_ACCEPTED)
def retry_job(
    job_id: UUID,
    principal: Principal = Depends(get_current_principal),
    service: ContentQueryService = Depends(get_content_query_service),
):
    try:
        return service.retry_job(principal, job_id)
    except ValueError as error:
        raise HTTPException(status_code=404, detail="只有当前用户的失败任务可以重试") from error


@router.post("/jobs/{job_id}/dismiss", status_code=status.HTTP_204_NO_CONTENT)
def dismiss_job(
    job_id: UUID,
    principal: Principal = Depends(get_current_principal),
    service: ContentQueryService = Depends(get_content_query_service),
):
    try:
        service.dismiss_job(principal, job_id)
    except ValueError as error:
        raise HTTPException(status_code=404, detail="只有当前用户的失败任务可以移除") from error
