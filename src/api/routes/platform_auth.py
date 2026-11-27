from fastapi import APIRouter, Depends, Request

from src.adapters.auth.platforms import PlatformAuthError
from src.api.deps import get_current_principal
from src.schemas.auth import Principal
from src.schemas.platform_auth import BilibiliQRCodeResponse, BilibiliQRStatusResponse, PlatformAuthStatus
from src.services.bilibili_qr import BilibiliQRService
from src.services.platform_auth import PlatformAuthService

router = APIRouter(prefix="/auth/platforms", tags=["platform-auth"])


def get_auth_service(request: Request) -> PlatformAuthService:
    return request.app.state.platform_auth_service


def get_qr_service(request: Request) -> BilibiliQRService:
    return request.app.state.bilibili_qr_service


@router.post("/bilibili/qrcode", response_model=BilibiliQRCodeResponse)
def create_bilibili_qrcode(
    principal: Principal = Depends(get_current_principal),
    service: BilibiliQRService = Depends(get_qr_service),
):
    return service.create()


@router.get("/bilibili/qrcode/{login_id}", response_model=BilibiliQRStatusResponse)
def poll_bilibili_qrcode(
    login_id: str,
    principal: Principal = Depends(get_current_principal),
    service: BilibiliQRService = Depends(get_qr_service),
):
    return service.poll(login_id)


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
