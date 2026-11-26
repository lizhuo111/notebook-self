from datetime import date

from fastapi import APIRouter, Depends, Request, status

from src.api.deps import get_current_principal
from src.schemas.auth import Principal
from src.schemas.briefs import BriefView
from src.schemas.contents import JobView
from src.services.briefs import BriefService


router = APIRouter(tags=["briefs"])


def get_brief_service(request: Request) -> BriefService:
    return request.app.state.brief_service


@router.get("/briefs/{brief_date}", response_model=BriefView)
def get_brief(
    brief_date: date,
    principal: Principal = Depends(get_current_principal),
    service: BriefService = Depends(get_brief_service),
):
    return service.get(principal, brief_date)


@router.post("/briefs/{brief_date}/refresh", response_model=JobView, status_code=status.HTTP_202_ACCEPTED)
def refresh_brief(
    brief_date: date,
    principal: Principal = Depends(get_current_principal),
    service: BriefService = Depends(get_brief_service),
):
    return service.request_refresh(principal, brief_date)
