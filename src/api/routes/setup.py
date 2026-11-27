from fastapi import APIRouter, Depends, Request

from src.api.deps import get_current_principal
from src.schemas.auth import Principal
from src.schemas.setup import SetupProbeRequest, SetupProbeResult, SetupStatus
from src.services.setup import SetupService


router = APIRouter(tags=["setup"])


def get_setup_service(request: Request) -> SetupService:
    return request.app.state.setup_service


@router.get("/setup", response_model=SetupStatus)
def get_setup_status(
    principal: Principal = Depends(get_current_principal),
    service: SetupService = Depends(get_setup_service),
) -> SetupStatus:
    return service.snapshot()


@router.post("/setup/probe", response_model=SetupProbeResult)
def probe_setup_connection(
    payload: SetupProbeRequest,
    principal: Principal = Depends(get_current_principal),
    service: SetupService = Depends(get_setup_service),
) -> SetupProbeResult:
    return service.probe(payload.target)
