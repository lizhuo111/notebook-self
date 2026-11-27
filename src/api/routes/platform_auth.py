from fastapi import APIRouter, Depends, Request

from src.adapters.auth.platforms import PlatformAuthError
from src.api.deps import get_current_principal
from src.schemas.auth import Principal
from src.schemas.platform_auth import PlatformAuthStatus
from src.services.platform_auth import PlatformAuthService

router = APIRouter(prefix="/auth/platforms", tags=["platform-auth"])


def get_auth_service(request: Request) -> PlatformAuthService:
    return request.app.state.platform_auth_service


@router.get("", response_model=list[PlatformAuthStatus])
def list_platform_auth(
    principal: Principal = Depends(get_current_principal),
    service: PlatformAuthService = Depends(get_auth_service),
):
    return service.list_status()


@router.post("/{platform}/login", response_model=PlatformAuthStatus)
def start_platform_login(
    platform: str,
    principal: Principal = Depends(get_current_principal),
    service: PlatformAuthService = Depends(get_auth_service),
):
    return service.start_login(platform)


@router.post("/{platform}/login/complete", response_model=PlatformAuthStatus)
def finish_platform_login(
    platform: str,
    principal: Principal = Depends(get_current_principal),
    service: PlatformAuthService = Depends(get_auth_service),
):
    return service.finish_login(platform)


@router.delete("/{platform}/session", response_model=PlatformAuthStatus)
def clear_platform_session(
    platform: str,
    principal: Principal = Depends(get_current_principal),
    service: PlatformAuthService = Depends(get_auth_service),
):
    return service.clear_session(platform)
