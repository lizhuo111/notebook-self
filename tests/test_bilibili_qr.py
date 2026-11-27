from __future__ import annotations

from src.adapters.auth.platforms import PlatformSessionStore
from src.services.bilibili_qr import BilibiliQRService

KEY = "synthetic-qrcode-key"
CROSS_DOMAIN = (
    "https://passport.biligame.com/crossDomain?DedeUserID=123&DedeUserID__ckMd5=md5"
    "&SESSDATA=synthetic-session&bili_jct=synthetic-csrf&refresh_token=synthetic-refresh&Expires=1900000000"
)


class FakeResponse:
    status_code = 200

    def __init__(self, payload):
        self.payload = payload

    def json(self):
        return self.payload


class FakeSession:
    def __init__(self, *poll_payloads):
        self.poll_payloads = list(poll_payloads)

    def get(self, url, **kwargs):
        if "generate" in url:
            return FakeResponse({"code": 0, "data": {"qrcode_key": KEY, "url": "https://account.bilibili.com/scan"}})
        return FakeResponse({"data": self.poll_payloads.pop(0)})


def test_qr_login_creates_image_and_saves_session_after_confirmation(tmp_path):
    store = PlatformSessionStore(tmp_path)
    service = BilibiliQRService(store, FakeSession(
        {"code": 86101, "message": "未扫码"},
        {"code": 86090, "message": "已扫码"},
        {"code": 0, "url": CROSS_DOMAIN},
    ))

    created = service.create()
    assert created["qr_code"].startswith("data:image/png;base64,")
    assert created["expires_at"] > 0
    assert KEY not in created.values()
    assert service.poll(created["id"])["status"] == "pending"
    assert service.poll(created["id"])["status"] == "scanned"

    completed = service.poll(created["id"])

    assert completed["status"] == "connected"
    assert completed["session"]["session_saved"] is True
    jar = store.cookie_jar("bilibili")
    values = {cookie.name: cookie.value for cookie in jar}
    assert values["SESSDATA"] == "synthetic-session"
    assert values["bili_jct"] == "synthetic-csrf"
    assert values["refresh_token"] == "synthetic-refresh"
    assert all(cookie.domain == ".bilibili.com" for cookie in jar)
    assert all(cookie.expires == 1900000000 for cookie in jar)


def test_qr_login_expires_and_rejects_missing_session(tmp_path):
    store = PlatformSessionStore(tmp_path)
    service = BilibiliQRService(store, FakeSession({"code": 86038}))

    created = service.create()

    assert service.poll(created["id"])["status"] == "expired"
    assert service.poll(created["id"])["status"] == "expired"
    assert store.cookie_jar("bilibili") is None
