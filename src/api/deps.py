from secrets import compare_digest

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from src.config import get_settings
from src.db.models import User
from src.db.session import get_session
from src.schemas.auth import Principal

LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1", "::ffff:127.0.0.1"}


def require_mobile_access(request: Request, expected_token: str, *, require_for_loopback: bool = False) -> None:
    if not expected_token:
        if require_for_loopback:
            raise HTTPException(status_code=503, detail="服务端已开启令牌保护，但未配置访问令牌")
        return
    client_host = request.client.host if request.client is not None else ""
    if client_host in LOOPBACK_HOSTS and not require_for_loopback:
        return
    provided_token = request.headers.get("X-Notebook-Token", "")
    if not provided_token or not compare_digest(provided_token, expected_token):
        raise HTTPException(status_code=401, detail="移动端访问令牌缺失或无效")


def get_current_principal(session: Session = Depends(get_session)) -> Principal:
    settings = get_settings()
    user = session.get(User, settings.local_user_id)
    if user is None:
        if not settings.local_mode:
            raise HTTPException(status_code=401, detail="Authentication is required")
        user = User(
            id=settings.local_user_id,
            display_name=settings.local_user_name,
            is_local=True,
        )
        session.add(user)
        session.commit()
    return Principal(user_id=user.id, display_name=user.display_name)
