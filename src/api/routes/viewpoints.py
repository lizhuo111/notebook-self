from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request

from src.api.deps import get_current_principal
from src.schemas.analysis import AnalysisValidationError
from src.schemas.auth import Principal
from src.schemas.viewpoints import ViewpointComparison, ViewpointUpdate, ViewpointView
from src.services.viewpoints import ViewpointNotFoundError, ViewpointService


router = APIRouter(tags=["viewpoints"])


def get_viewpoint_service(request: Request) -> ViewpointService:
    return request.app.state.viewpoint_service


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
