from __future__ import annotations

from threading import Thread
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from src.adapters.auth.platforms import PlatformAuthError, PlatformSessionStore
from src.api.app import create_app
from src.services.platform_auth import LoginRun, PlatformAuthService


def cookie(platform: str, name: str = "session", value: str = "synthetic-secret"):
    return {
        "name": name,
        "value": value,
        "domain": f".{platform}.com",
        "path": "/",
        "expires": -1,
        "secure": True,
        "httpOnly": True,
    }


def test_session_store_persists_and_isolates_platform_cookies(tmp_path):
    store = PlatformSessionStore(tmp_path)
    store.save("zhihu", [
        cookie("zhihu"),
        cookie("bilibili", "SESSDATA", "must-not-cross-platform"),
        cookie("google", "SID", "google-account-not-exported"),
    ])
    store.save("bilibili", [cookie("bilibili", "SESSDATA")])

    zhihu = store.cookie_jar("zhihu")
    bilibili = store.cookie_jar("bilibili")
    assert [(item.name, item.value) for item in zhihu] == [("session", "synthetic-secret")]
    assert [(item.name, item.value) for item in bilibili] == [("SESSDATA", "synthetic-secret")]
    assert store.cookie_jar("youtube") is None
    assert store.status("zhihu")["session_saved"] is True
    assert store.status("zhihu")["cookie_count"] == 1
    assert "synthetic-secret" not in str(store.status("zhihu"))


def test_session_store_uses_only_its_configured_root(tmp_path):
    project_root = tmp_path / "project"
    sessions = tmp_path / "sessions"
    store = PlatformSessionStore(sessions)
    store.save("youtube", [cookie("youtube")])

    assert (sessions / "sessions" / "youtube.json").is_file()
    assert not (project_root / ".env").exists()
    assert store.profile_dir("youtube") == sessions / "profiles" / "youtube"


def test_expired_and_empty_sessions_are_not_reused(tmp_path):
    store = PlatformSessionStore(tmp_path)
    expired = {**cookie("zhihu"), "expires": 1}
    store.save("zhihu", [expired])

    assert store.cookie_jar("zhihu") is None


def test_saving_requires_a_cookie_for_the_selected_platform(tmp_path):
    store = PlatformSessionStore(tmp_path)
    with pytest.raises(PlatformAuthError, match="尚未检测"):
        store.save("zhihu", [cookie("bilibili")])


def test_clear_session_removes_saved_cookies_and_browser_profile(tmp_path):
    store = PlatformSessionStore(tmp_path)
    store.save("bilibili", [cookie("bilibili", "SESSDATA")])
    profile = store.profile_dir("bilibili")
    profile.mkdir(parents=True)
    (profile / "Preferences").write_text("synthetic browser state", encoding="utf-8")
    service = PlatformAuthService(store)

    result = service.clear_session("bilibili")

    assert result["session_saved"] is False
    assert result["state"] == "idle"
    assert store.cookie_jar("bilibili") is None
    assert not profile.exists()


def test_session_status_reads_the_file_once(tmp_path, monkeypatch):
    store = PlatformSessionStore(tmp_path)
    store.save("zhihu", [cookie("zhihu")])
    original_read = store._read
    calls = []
    monkeypatch.setattr(store, "_read", lambda platform: calls.append(platform) or original_read(platform))

    status = store.status("zhihu")

    assert status["session_saved"] is True
    assert calls == ["zhihu"]


def test_clear_session_does_not_hold_the_service_lock_while_waiting(tmp_path):
    service = PlatformAuthService(PlatformSessionStore(tmp_path))
    run = LoginRun()
    run.done = Mock()
    run.done.is_set.return_value = False
    run.done.wait.side_effect = lambda timeout: service.status("bilibili") or True
    service._runs["bilibili"] = run
    errors = []

    def clear():
        try:
            service.clear_session("bilibili")
        except Exception as error:
            errors.append(error)

    worker = Thread(target=clear)
    worker.start()
    worker.join(timeout=1)

    assert not worker.is_alive()
    assert errors == []


def test_platform_auth_api_never_returns_cookie_values(tmp_path):
    store = PlatformSessionStore(tmp_path)
    store.save("zhihu", [cookie("zhihu")])
    service = PlatformAuthService(store)
    app = create_app()
    app.state.platform_auth_service = service
    service.start_login = lambda platform: service.status(platform)
    client = TestClient(app)

    response = client.get("/api/v1/auth/platforms")
    start = client.post("/api/v1/auth/platforms/zhihu/login")
    complete = client.post("/api/v1/auth/platforms/zhihu/login/complete")

    assert response.status_code == 200
    zhihu = next(item for item in response.json() if item["platform"] == "zhihu")
    assert zhihu["session_saved"] is True
    assert zhihu["cookie_count"] == 1
    assert "synthetic-secret" not in response.text
    assert start.status_code == 200
    assert start.json()["state"] == "idle"
    if complete.status_code == 200:
        assert complete.json()["session_saved"] is True
    else:
        assert complete.status_code == 400


def test_login_flow_saves_once_and_reuses_session_after_restart(tmp_path, monkeypatch):
    store = PlatformSessionStore(tmp_path)
    service = PlatformAuthService(store)

    def fake_browser(platform, login_url, run):
        run.state = "waiting_for_login"
        run.finish.wait(timeout=2)
        if run.save:
            store.save(platform, [cookie(platform)])
            run.state = "saved"
        run.done.set()

    monkeypatch.setattr(service, "_run_login", fake_browser)
    service.start_login("zhihu")
    duplicate = service.start_login("zhihu")
    completed = service.finish_login("zhihu")
    restarted = PlatformAuthService(store)

    assert duplicate["state"] in {"opening", "waiting_for_login"}
    assert completed["state"] == "saved"
    assert completed["session_saved"] is True
    assert restarted.status("zhihu")["session_saved"] is True
    assert [(item.name, item.value) for item in restarted.store.cookie_jar("zhihu")] == [
        ("session", "synthetic-secret")
    ]


def test_platform_auth_api_rejects_unknown_platform(tmp_path):
    app = create_app()
    app.state.platform_auth_service = PlatformAuthService(PlatformSessionStore(tmp_path))
    client = TestClient(app)

    response = client.post("/api/v1/auth/platforms/unknown/login")

    assert response.status_code == 400
    assert "仅支持" in response.json()["detail"]


def test_bilibili_guest_only_cookies_are_not_treated_as_logged_in(tmp_path):
    import json

    store = PlatformSessionStore(tmp_path)
    guest_cookies = [cookie("bilibili", "buvid3", "guest-id"), cookie("bilibili", "b_nut", "123")]
    with pytest.raises(PlatformAuthError, match="有效登录状态"):
        store.save("bilibili", guest_cookies)

    # Simulate legacy persisted file containing only guest cookies.
    session_file = tmp_path / "sessions" / "bilibili.json"
    session_file.parent.mkdir(parents=True, exist_ok=True)
    session_file.write_text(
        json.dumps({"version": 1, "saved_at": "2026-11-27T00:00:00+00:00", "cookies": guest_cookies}),
        encoding="utf-8",
    )

    assert store.cookie_jar("bilibili") is None
    assert store.status("bilibili")["session_saved"] is False
    assert store.status("bilibili")["cookie_count"] == 0

