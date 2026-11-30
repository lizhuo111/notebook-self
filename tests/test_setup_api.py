from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.api.app import create_app
from src.api.deps import get_current_principal
from src.config import LOCAL_USER_ID, Settings
from src.schemas.auth import Principal
from src.services.setup import LOCAL_MODELS, SetupService, redact_base_url


def make_local_runtime(root: Path, powershell: Path) -> None:
    runtime = root / "runtime" / "llama-funasr-cli.exe"
    runtime.parent.mkdir(parents=True)
    runtime.write_bytes(b"funasr runtime")
    for _, _, filename in LOCAL_MODELS:
        model = root / "gguf" / filename
        model.parent.mkdir(parents=True, exist_ok=True)
        model.write_bytes(b"non-empty test model")
    script = root / "tools" / "Extract-Audio.ps1"
    script.parent.mkdir(parents=True)
    script.write_text("# test converter", encoding="utf-8")
    powershell.write_bytes(b"test powershell")


def make_client(service: SetupService) -> TestClient:
    app = create_app()
    app.state.setup_service = service
    principal = Principal(user_id=LOCAL_USER_ID, display_name="Setup Test")
    app.dependency_overrides[get_current_principal] = lambda: principal
    return TestClient(app)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("https://api.example.com/v1", "https://api.example.com/v1"),
        ("HTTP://user:password@example.com:8080/v1?api_key=secret#fragment", "http://example.com:8080/v1"),
        ("https://[::1]:9000/v1?token=secret", "https://[::1]:9000/v1"),
        ("file:///etc/passwd", None),
        ("https:///missing-host", None),
        ("https://example.com:invalid/v1", None),
        ("https://example.com/a path", None),
        ("", None),
    ],
)
def test_base_url_redaction_removes_credentials_and_rejects_invalid_urls(raw, expected):
    assert redact_base_url(raw) == expected


def test_setup_api_reports_ready_local_asr_without_exposing_secrets(tmp_path):
    root = tmp_path / "asr"
    powershell = tmp_path / "powershell.exe"
    make_local_runtime(root, powershell)
    secret = "sk-setup-test-secret"
    settings = Settings(
        _env_file=None,
        funasr_root=root,
        openai_api_key=secret,
        openai_base_url=f"https://legacy-user:{secret}@legacy.example.com:7443/v1?api_key={secret}#private-fragment",
        llm_base_url=f"https://private-user:{secret}@example.com:8443/v1?api_key={secret}#private-fragment",
        asr_base_url=f"https://asr-private-user:{secret}@asr.example.com:9443/v1?api_key={secret}#private-fragment",
        llm_model="test-llm",
        asr_model="test-asr",
    )
    client = make_client(SetupService(settings, command_finder=lambda _: str(powershell)))

    response = client.get("/api/v1/setup")

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["status"] == "ready"
    assert payload["configuration"] == {
        "read_only": True,
        "online_update_supported": False,
        "env_file": ".env",
        "restart_required_for_env_changes": True,
        "loopback_only": True,
        "check_scope": "local_files_and_environment",
    }
    assert payload["asr"]["default_provider"] == "local"
    assert payload["asr"]["default_provider_ready"] is True
    assert payload["asr"]["local"]["ready"] is True
    assert len(payload["asr"]["local"]["models"]) == 3
    assert payload["asr"]["local"]["audio_converter"]["ready"] is True
    assert payload["llm"] == {
        "configured": True,
        "credential_configured": True,
        "model": "test-llm",
        "base_url": "https://example.com:8443/v1",
        "base_url_valid": True,
        "connection_checked": False,
    }
    assert payload["asr"]["openai"]["model"] == "test-asr"
    assert payload["asr"]["openai"]["configured"] is True
    assert payload["asr"]["openai"]["credential_configured"] is True
    assert payload["asr"]["openai"]["base_url"] == "https://asr.example.com:9443/v1"
    assert payload["asr"]["openai"]["connection_checked"] is False
    assert payload["recommendations"] == []
    assert secret not in response.text
    assert "legacy-user" not in response.text
    assert "legacy.example.com" not in response.text
    assert "private-user" not in response.text
    assert "asr-private-user" not in response.text
    assert "private-fragment" not in response.text
    assert "openai_api_key" not in payload
    assert "openai_api_key" not in payload["llm"]
    assert "openai_api_key" not in payload["asr"]["openai"]


def test_setup_api_reports_missing_local_dependencies_and_actionable_recommendations(tmp_path):
    powershell = tmp_path / "powershell.exe"
    powershell.write_bytes(b"test powershell")
    settings = Settings(_env_file=None, funasr_root=tmp_path / "missing-asr", openai_api_key="   ")
    client = make_client(SetupService(settings, command_finder=lambda _: str(powershell)))

    response = client.get("/api/v1/setup")

    assert response.status_code == 200, response.text
    payload = response.json()
    local = payload["asr"]["local"]
    assert payload["status"] == "action_required"
    assert payload["asr"]["default_provider_ready"] is False
    assert local["runtime"]["available"] is False
    assert [model["available"] for model in local["models"]] == [False, False, False]
    assert local["audio_converter"]["ready"] is False
    assert local["audio_converter"]["script"]["available"] is False
    assert local["audio_converter"]["powershell"]["available"] is True
    assert payload["llm"]["configured"] is False
    assert payload["llm"]["credential_configured"] is False
    codes = {item["code"] for item in payload["recommendations"]}
    assert codes == {
        "local_asr_runtime_missing",
        "local_asr_models_missing",
        "audio_converter_script_missing",
        "llm_credentials_missing",
    }
    assert all(item["message"] for item in payload["recommendations"])


def test_setup_api_treats_empty_files_as_unavailable(tmp_path):
    root = tmp_path / "asr"
    powershell = tmp_path / "powershell.exe"
    make_local_runtime(root, powershell)
    runtime = root / "runtime" / "llama-funasr-cli.exe"
    runtime.write_bytes(b"")
    service = SetupService(
        Settings(funasr_root=root, openai_api_key="configured"),
        command_finder=lambda _: str(powershell),
    )

    snapshot = service.snapshot()

    assert snapshot.asr.local.runtime.available is False
    assert snapshot.asr.local.runtime.size_bytes == 0
    assert "为空" in snapshot.asr.local.runtime.detail
    assert snapshot.asr.default_provider_ready is False


def test_audio_converter_requires_ffmpeg_even_when_script_and_powershell_exist(tmp_path, monkeypatch):
    monkeypatch.delenv("FFMPEG_PATH", raising=False)
    root = tmp_path / "asr"
    powershell = tmp_path / "powershell.exe"
    make_local_runtime(root, powershell)

    def find_command(command):
        return str(powershell) if command == "powershell" else None

    service = SetupService(
        Settings(funasr_root=root, openai_api_key="configured"),
        command_finder=find_command,
    )

    snapshot = service.snapshot()

    converter = snapshot.asr.local.audio_converter
    assert converter.script.available is True
    assert converter.powershell.available is True
    assert converter.ffmpeg.available is False
    assert converter.ready is False
    assert snapshot.asr.default_provider_ready is False
    assert {item.code for item in snapshot.recommendations} == {"ffmpeg_missing"}
    assert snapshot.recommendations[0].setting == "FFMPEG_PATH"

    ffmpeg = tmp_path / "ffmpeg.exe"
    ffmpeg.write_bytes(b"test ffmpeg")
    monkeypatch.setenv("FFMPEG_PATH", str(ffmpeg))
    configured = service.snapshot()
    assert configured.asr.local.audio_converter.ffmpeg.available is True
    assert configured.asr.local.audio_converter.ready is True
    assert configured.asr.default_provider_ready is True


def test_cloud_default_does_not_require_unused_local_runtime(tmp_path):
    settings = Settings(
        funasr_root=tmp_path / "not-installed",
        asr_provider="openai",
        openai_api_key="configured",
    )
    service = SetupService(settings, command_finder=lambda _: None)

    snapshot = service.snapshot()

    assert snapshot.status == "ready"
    assert snapshot.asr.default_provider_ready is True
    assert snapshot.asr.local.ready is False
    assert snapshot.asr.openai.configured is True
    assert snapshot.recommendations == []


def test_cloud_default_without_credentials_reports_only_relevant_recommendations(tmp_path):
    settings = Settings(
        _env_file=None,
        funasr_root=tmp_path / "not-installed",
        asr_provider="openai",
        openai_api_key=None,
    )
    service = SetupService(settings, command_finder=lambda _: None)

    snapshot = service.snapshot()

    assert snapshot.status == "action_required"
    assert snapshot.asr.default_provider_ready is False
    assert {item.code for item in snapshot.recommendations} == {
        "cloud_asr_credentials_missing",
        "llm_credentials_missing",
    }


def test_invalid_provider_base_url_and_models_are_safe_and_actionable(tmp_path):
    raw_url = "https://private-user:url-password@example.com:invalid/v1?api_key=query-secret"
    settings = Settings(
        _env_file=None,
        funasr_root=tmp_path / "not-installed",
        asr_provider="unsupported",
        openai_api_key="configured",
        openai_base_url="https://fallback.example.com/v1",
        llm_base_url=raw_url,
        asr_base_url=raw_url,
        llm_model=" ",
        asr_model=" ",
    )
    client = make_client(SetupService(settings, command_finder=lambda _: None))

    response = client.get("/api/v1/setup")

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["asr"]["default_provider"] == "unsupported"
    assert payload["asr"]["default_provider_ready"] is False
    assert payload["llm"]["configured"] is False
    assert payload["llm"]["base_url"] is None
    assert payload["llm"]["base_url_valid"] is False
    assert payload["llm"]["model"] == ""
    assert payload["asr"]["openai"]["model"] == ""
    assert payload["asr"]["openai"]["base_url"] is None
    assert {item["code"] for item in payload["recommendations"]} == {
        "asr_provider_unsupported",
        "llm_base_url_invalid",
        "llm_model_missing",
    }
    assert "private-user" not in response.text
    assert "url-password" not in response.text
    assert "query-secret" not in response.text
    assert "fallback.example.com" not in response.text


def test_setup_is_read_only_and_does_not_accept_arbitrary_connection_targets(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    client = make_client(SetupService(Settings(funasr_root=tmp_path / "asr")))

    response = client.post(
        "/api/v1/setup",
        json={"openai_base_url": "http://169.254.169.254/latest/meta-data", "openai_api_key": "must-not-be-written"},
    )

    assert response.status_code == 405
    assert not (tmp_path / ".env").exists()


def test_setup_refreshes_filesystem_diagnostics_on_each_request(tmp_path):
    root = tmp_path / "asr"
    powershell = tmp_path / "powershell.exe"
    client = make_client(SetupService(
        Settings(funasr_root=root, openai_api_key="configured"),
        command_finder=lambda _: str(powershell),
    ))

    before = client.get("/api/v1/setup").json()
    make_local_runtime(root, powershell)
    after = client.get("/api/v1/setup").json()

    assert before["asr"]["local"]["ready"] is False
    assert after["asr"]["local"]["ready"] is True
    assert after["status"] == "ready"


def test_setup_probe_validates_llm_and_cloud_asr_without_leaking_secrets(tmp_path):
    from types import SimpleNamespace

    import httpx

    secret = "sk-probe-secret-value"
    settings = Settings(
        _env_file=None,
        llm_api_key=secret,
        llm_base_url="https://llm.example.test/v1",
        llm_model="test-llm",
        asr_api_key=secret,
        asr_base_url="https://asr.example.test/v1",
        asr_model="whisper-1",
    )

    class FakeLLMClient:
        def __init__(self):
            self.chat = SimpleNamespace(
                completions=SimpleNamespace(
                    create=lambda **_: SimpleNamespace(
                        choices=[SimpleNamespace(message=SimpleNamespace(content='{"ok": true}'))]
                    )
                )
            )

    def fake_http_client(**kwargs):
        return httpx.Client(
            transport=httpx.MockTransport(
                lambda request: httpx.Response(200, json={"data": []})
                if request.headers.get("Authorization") == f"Bearer {secret}"
                else httpx.Response(401)
            )
        )

    client = make_client(
        SetupService(
            settings,
            client_factory=lambda **_: FakeLLMClient(),
            http_client_factory=fake_http_client,
        )
    )

    llm_probe = client.post("/api/v1/setup/probe", json={"target": "llm"})
    assert llm_probe.status_code == 200, llm_probe.text
    assert llm_probe.json()["ok"] is True
    assert secret not in llm_probe.text

    asr_probe = client.post("/api/v1/setup/probe", json={"target": "cloud_asr"})
    assert asr_probe.status_code == 200, asr_probe.text
    assert asr_probe.json()["ok"] is True
    assert secret not in asr_probe.text


def test_setup_probe_redacts_secrets_in_provider_errors(tmp_path):
    secret = "sk-error-secret-value"
    settings = Settings(
        _env_file=None,
        llm_api_key=secret,
        llm_base_url="https://llm.example.test/v1",
        llm_model="test-llm",
    )

    def failing_factory(**_):
        raise RuntimeError(f"request failed with api_key={secret}")

    client = make_client(SetupService(settings, client_factory=failing_factory))
    response = client.post("/api/v1/setup/probe", json={"target": "llm"})

    assert response.status_code == 200
    assert response.json()["ok"] is False
    assert secret not in response.text
    assert "[redacted]" in response.json()["detail"]


def test_setup_discovers_ffmpeg_in_project_tools_directory(tmp_path, monkeypatch):
    monkeypatch.delenv("FFMPEG_PATH", raising=False)
    monkeypatch.delenv("FFMPEG_BIN", raising=False)
    root = tmp_path / "asr"
    powershell = tmp_path / "powershell.exe"
    make_local_runtime(root, powershell)
    ffmpeg_bin = tmp_path / "tools" / "ffmpeg" / "ffmpeg.exe"
    ffmpeg_bin.parent.mkdir(parents=True)
    ffmpeg_bin.write_bytes(b"fake-ffmpeg-binary")

    client = make_client(
        SetupService(
            Settings(_env_file=None, funasr_root=root, openai_api_key="configured"),
            command_finder=lambda name: str(powershell) if name == "powershell" else None,
        )
    )

    payload = client.get("/api/v1/setup").json()
    ffmpeg_status = payload["asr"]["local"]["audio_converter"]["ffmpeg"]
    assert ffmpeg_status["available"] is True
    assert Path(ffmpeg_status["path"]).resolve() == ffmpeg_bin.resolve()


