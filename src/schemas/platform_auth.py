from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class PlatformAuthStatus(BaseModel):
    platform: Literal["bilibili", "youtube", "zhihu"]
    label: str
    state: Literal["idle", "opening", "waiting_for_login", "saving", "saved", "error"]
    session_saved: bool
    cookie_count: int
    saved_at: datetime | None
    error: str | None


class BilibiliQRCodeResponse(BaseModel):
    id: str
    qr_code: str
    expires_at: int


class BilibiliQRStatusResponse(BaseModel):
    status: Literal["pending", "scanned", "connected", "expired", "error"]
    message: str
    session: PlatformAuthStatus | None = None
