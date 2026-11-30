from __future__ import annotations

import base64
import io
import time
from dataclasses import dataclass
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import qrcode
import requests

from src.adapters.auth.platforms import PlatformAuthError, PlatformSessionStore
from src.config import get_settings

HEADERS = {"User-Agent": "Mozilla/5.0", "Referer": "https://passport.bilibili.com/login"}
GENERATE_URL = "https://passport.bilibili.com/x/passport-login/web/qrcode/generate"
POLL_URL = "https://passport.bilibili.com/x/passport-login/web/qrcode/poll"
FINGER_URL = "https://api.bilibili.com/x/frontend/finger/spi"
COOKIE_NAMES = ("DedeUserID", "DedeUserID__ckMd5", "SESSDATA", "bili_jct", "refresh_token")


@dataclass
class QRLogin:
    key: str
    expires_at: int


class BilibiliQRService:
    def __init__(self, store: PlatformSessionStore | None = None, http_session: requests.Session | None = None):
        self.store = store or PlatformSessionStore(get_settings().auth_dir)
        self.session = http_session or requests.Session()
        if http_session is None:
            self.session.trust_env = False
        self._logins: dict[str, QRLogin] = {}

    def create(self) -> dict:
        payload = self._get(GENERATE_URL)
        data = payload.get("data") or {}
        key = data.get("qrcode_key")
        url = data.get("url")
        if payload.get("code") != 0 or not isinstance(key, str) or not isinstance(url, str):
            raise PlatformAuthError("哔哩哔哩二维码生成失败，请稍后重试")
        login_id = uuid4().hex
        self._logins[login_id] = QRLogin(key=key, expires_at=int(time.time()) + 180)
        image = qrcode.make(url)
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        return {
            "id": login_id,
            "qr_code": f"data:image/png;base64,{base64.b64encode(buffer.getvalue()).decode('ascii')}",
            "expires_at": self._logins[login_id].expires_at,
        }

    def poll(self, login_id: str) -> dict:
        login = self._logins.get(login_id)
        if login is None:
            return {"status": "expired", "message": "二维码已失效，请重新生成"}
        if time.time() >= login.expires_at:
            self._logins.pop(login_id, None)
            return {"status": "expired", "message": "二维码已过期，请重新生成"}
        payload = self._get(POLL_URL, params={"qrcode_key": login.key})
        data = payload.get("data") or {}
        code = data.get("code")
        if code == 0:
            self._save_cookies(data.get("url"))
            self._logins.pop(login_id, None)
            return {"status": "connected", "message": "哔哩哔哩已连接", "session": self.store.status("bilibili")}
        if code == 86038:
            self._logins.pop(login_id, None)
            return {"status": "expired", "message": "二维码已过期，请重新生成"}
        if code == 86090:
            return {"status": "scanned", "message": "已扫码，请在哔哩哔哩 App 中确认登录"}
        if code == 86101:
            return {"status": "pending", "message": "请使用哔哩哔哩 App 扫码"}
        message = data.get("message") if isinstance(data.get("message"), str) else "登录尚未完成，请重试"
        return {"status": "error", "message": message}

    def _get(self, url: str, **kwargs) -> dict:
        try:
            response = self.session.get(url, headers=HEADERS, timeout=15, **kwargs)
        except requests.RequestException:
            raise PlatformAuthError("无法连接哔哩哔哩登录服务，请检查网络后重试") from None
        if response.status_code != 200:
            raise PlatformAuthError(f"哔哩哔哩登录服务暂时不可用（HTTP {response.status_code}）")
        try:
            payload = response.json()
        except ValueError:
            raise PlatformAuthError("哔哩哔哩登录服务返回了无法识别的内容") from None
        if not isinstance(payload, dict):
            raise PlatformAuthError("哔哩哔哩登录服务返回了无法识别的内容")
        return payload

    def _device_cookies(self) -> list[dict]:
        try:
            payload = self._get(FINGER_URL)
        except Exception:
            return []
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, dict):
            return []
        result = []
        for api_key, cookie_name in (("b_3", "buvid3"), ("b_4", "buvid4")):
            value = data.get(api_key)
            if isinstance(value, str) and value.strip():
                result.append({
                    "name": cookie_name,
                    "value": value.strip(),
                    "domain": ".bilibili.com",
                    "path": "/",
                    "expires": -1,
                    "secure": True,
                    "httpOnly": False,
                })
        return result

    def _save_cookies(self, cross_domain_url: object) -> None:
        if not isinstance(cross_domain_url, str):
            raise PlatformAuthError("哔哩哔哩登录响应缺少会话信息")
        values = parse_qs(urlparse(cross_domain_url).query)
        expires = values.get("Expires", ["-1"])[0]
        cookies = []
        for name in COOKIE_NAMES:
            value = values.get(name, [None])[0]
            if value:
                cookies.append({
                    "name": name,
                    "value": value,
                    "domain": ".bilibili.com",
                    "path": "/",
                    "expires": int(expires) if expires.isdigit() else -1,
                    "secure": True,
                    "httpOnly": True,
                })
        if not any(cookie["name"] == "SESSDATA" for cookie in cookies):
            raise PlatformAuthError("哔哩哔哩登录响应缺少有效会话")
        existing_names = {cookie["name"] for cookie in cookies}
        for device_cookie in self._device_cookies():
            if device_cookie["name"] not in existing_names:
                cookies.append(device_cookie)
        self.store.save("bilibili", cookies)
