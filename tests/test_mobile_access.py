from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from src.api.app import create_app
from src.api.deps import require_mobile_access
from src.config import Settings

TOKEN = "synthetic-mobile-token-32-characters-long"


def test_non_loopback_binding_requires_a_long_mobile_token():
    with pytest.raises(ValueError, match="MOBILE_ACCESS_TOKEN"):
        Settings(host="0.0.0.0")
    with pytest.raises(ValueError, match="at least 32"):
        Settings(mobile_access_token="short")
    assert Settings(host="0.0.0.0", mobile_access_token=TOKEN).host == "0.0.0.0"


def test_loopback_requests_do_not_need_mobile_token():
    request = SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"), headers={})
    require_mobile_access(request, TOKEN)


def test_public_tunnel_requires_token_even_for_loopback_clients():
    request = SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"), headers={})
    with pytest.raises(HTTPException) as captured:
        require_mobile_access(request, TOKEN, require_for_loopback=True)
    assert captured.value.status_code == 401


def test_mobile_token_uses_constant_time_comparison_and_rejects_missing_or_wrong_values():
    for headers in ({}, {"X-Notebook-Token": "wrong"}):
        request = SimpleNamespace(client=SimpleNamespace(host="192.168.1.20"), headers=headers)
        with pytest.raises(HTTPException) as captured:
            require_mobile_access(request, TOKEN)
        assert captured.value.status_code == 401
        assert TOKEN not in captured.value.detail


def test_mobile_api_guard_and_capacitor_cors(monkeypatch):
    settings = Settings(mobile_access_token=TOKEN)
    monkeypatch.setattr("src.api.app.get_settings", lambda: settings)
    client = TestClient(create_app())

    missing = client.get("/api/v1/health")
    wrong = client.get("/api/v1/health", headers={"X-Notebook-Token": "wrong"})
    valid = client.get("/api/v1/health", headers={"X-Notebook-Token": TOKEN})
    preflight = client.options("/api/v1/health", headers={
        "Origin": "https://localhost",
        "Access-Control-Request-Method": "GET",
        "Access-Control-Request-Headers": "X-Notebook-Token",
    })

    assert missing.status_code == 401
    assert wrong.status_code == 401
    assert valid.status_code == 200
    assert valid.json()["status"] == "ok"
    assert preflight.status_code == 200
    assert preflight.headers["access-control-allow-origin"] == "https://localhost"
    assert "x-notebook-token" in preflight.headers["access-control-allow-headers"].lower()
    rejected_origin = client.options("/api/v1/health", headers={
        "Origin": "https://untrusted.example",
        "Access-Control-Request-Method": "GET",
    })
    assert rejected_origin.status_code == 400
    assert "access-control-allow-origin" not in rejected_origin.headers
    assert TOKEN not in missing.text + wrong.text + valid.text + preflight.text


def test_mobile_unauthorized_response_includes_cors_headers_for_capacitor_origin(monkeypatch):
    settings = Settings(mobile_access_token=TOKEN)
    monkeypatch.setattr("src.api.app.get_settings", lambda: settings)
    client = TestClient(create_app())

    unauthorized = client.get(
        "/api/v1/health",
        headers={"Origin": "https://localhost", "X-Notebook-Token": "wrong"},
    )
    untrusted = client.get(
        "/api/v1/health",
        headers={"Origin": "https://untrusted.example", "X-Notebook-Token": "wrong"},
    )

    assert unauthorized.status_code == 401
    assert unauthorized.headers.get("access-control-allow-origin") == "https://localhost"
    assert untrusted.status_code == 401
    assert "access-control-allow-origin" not in untrusted.headers


def test_public_access_token_required_fails_closed_without_token():
    with pytest.raises(ValueError, match="PUBLIC_ACCESS_TOKEN_REQUIRED"):
        Settings(public_access_token_required=True)

    request = SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"), headers={})
    with pytest.raises(HTTPException) as captured:
        require_mobile_access(request, "", require_for_loopback=True)
    assert captured.value.status_code == 503

