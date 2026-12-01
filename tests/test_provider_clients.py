from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from src.adapters.asr.openai_asr import OpenAIASRProvider
from src.adapters.asr.registry import default_asr_registry
from src.adapters.llm.client import (
    AnonymousOpenAICompatibleClient,
    OpenAICompatibleResponseError,
    create_openai_compatible_client,
)
from src.adapters.llm.openai_compatible import OpenAICompatibleProvider
from src.config import Settings
from src.schemas.analysis import AnalysisRequest, AnalysisValidationError, EvidenceDocument, EvidenceItem
from src.services.analysis import AnalysisService
from src.services.briefs import BriefService
from src.services.setup import SetupService


def test_settings_resolve_independent_credentials_and_urls_with_legacy_fallback():
    settings = Settings(
        _env_file=None,
        openai_api_key="legacy-key",
        openai_base_url="https://legacy.example.test/v1",
        llm_api_key="llm-key",
        llm_base_url="https://llm.example.test/v1",
        asr_base_url="https://asr.example.test/v1",
    )

    assert settings.effective_llm_api_key.get_secret_value() == "llm-key"
    assert settings.effective_llm_base_url == "https://llm.example.test/v1"
    assert settings.effective_asr_api_key.get_secret_value() == "legacy-key"
    assert settings.effective_asr_base_url == "https://asr.example.test/v1"

    fallback = Settings(
        _env_file=None,
        openai_api_key="legacy-key",
        openai_base_url="https://legacy.example.test/v1",
    )
    assert fallback.effective_llm_api_key.get_secret_value() == "legacy-key"
    assert fallback.effective_asr_api_key.get_secret_value() == "legacy-key"
    assert fallback.effective_llm_base_url == fallback.effective_asr_base_url == "https://legacy.example.test/v1"


def test_analysis_attempts_defaults_to_two_and_is_bounded():
    assert Settings(_env_file=None).llm_analysis_attempts == 2
    for invalid in (0, 6):
        with pytest.raises(ValueError):
            Settings(_env_file=None, llm_analysis_attempts=invalid)


def test_keyed_client_uses_openai_sdk_even_when_anonymous_is_allowed(monkeypatch):
    captured = {}
    sentinel = object()

    def fake_openai(**kwargs):
        captured.update(kwargs)
        return sentinel

    monkeypatch.setattr("src.adapters.llm.client.OpenAI", fake_openai)
    client = create_openai_compatible_client(
        api_key="real-test-key",
        base_url="https://llm.example.test/v1",
        allow_anonymous=True,
        timeout=45,
    )

    assert client is sentinel
    assert captured == {
        "api_key": "real-test-key",
        "base_url": "https://llm.example.test/v1",
        "timeout": 45,
    }


def test_official_openai_requires_a_real_key_even_with_anonymous_flag():
    assert create_openai_compatible_client(
        api_key=None,
        base_url="https://api.openai.com/v1",
        allow_anonymous=True,
    ) is None


def test_anonymous_client_supports_project_asr_and_chat_shapes_without_authorization(tmp_path):
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        assert "authorization" not in request.headers
        assert "proxy-authorization" not in request.headers
        assert not request.url.username
        assert not request.url.password
        assert not request.url.query
        if request.url.path == "/v1/audio/transcriptions":
            return httpx.Response(200, json={
                "text": "真实片段",
                "segments": [{"start": 0.25, "end": 1.75, "text": "真实片段"}],
            })
        if request.url.path == "/v1/chat/completions":
            body = {"summary": "有效 JSON 摘要", "viewpoints": []}
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(body)}}]})
        return httpx.Response(404)

    client = AnonymousOpenAICompatibleClient(
        base_url="https://user:url-password@service.example.test/v1?api_key=query-secret",
        timeout=30,
        transport=httpx.MockTransport(handler),
    )
    audio = tmp_path / "audio.wav"
    audio.write_bytes(b"public-test-audio")

    transcript = OpenAIASRProvider(client, model="asr-test").transcribe(audio, language="zh")
    analysis = OpenAICompatibleProvider(client, "llm-test").analyze(AnalysisRequest(
        title="公开测试",
        author="测试作者",
        platform="test",
        published_at=None,
        document=EvidenceDocument(items=[EvidenceItem(evidence_id="segment:0", text="真实片段")]),
    ))

    assert transcript.segments[0].start_ms == 250
    assert transcript.segments[0].end_ms == 1750
    assert analysis.summary == "有效 JSON 摘要"
    multipart = requests[0].content
    assert b' name="model"\r\n\r\nasr-test' in multipart
    assert b' name="timestamp_granularities[]"\r\n\r\nsegment' in multipart
    assert b"public-test-audio" in multipart
    chat_body = json.loads(requests[1].content)
    assert chat_body["model"] == "llm-test"
    assert chat_body["response_format"] == {"type": "json_object"}
    assert all(b"url-password" not in request.content for request in requests)
    assert all(b"query-secret" not in request.content for request in requests)
    client.close()


def test_anonymous_client_propagates_real_http_errors(tmp_path):
    client = AnonymousOpenAICompatibleClient(
        base_url="https://service.example.test/v1",
        transport=httpx.MockTransport(lambda _: httpx.Response(429, json={"error": "rate limited"})),
    )
    audio = tmp_path / "audio.wav"
    audio.write_bytes(b"audio")

    with pytest.raises(httpx.HTTPStatusError) as captured:
        OpenAIASRProvider(client).transcribe(audio)

    assert captured.value.response.status_code == 429
    client.close()


def test_anonymous_client_rejects_invalid_success_responses():
    invalid_json = AnonymousOpenAICompatibleClient(
        base_url="https://service.example.test/v1",
        transport=httpx.MockTransport(lambda _: httpx.Response(200, text="not-json")),
    )
    with pytest.raises(OpenAICompatibleResponseError, match="JSON"):
        invalid_json.chat.completions.create(model="test", messages=[])
    invalid_json.close()

    missing_choices = AnonymousOpenAICompatibleClient(
        base_url="https://service.example.test/v1",
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json={"choices": []})),
    )
    with pytest.raises(OpenAICompatibleResponseError, match="choices"):
        missing_choices.chat.completions.create(model="test", messages=[])
    missing_choices.close()


def test_asr_registry_requires_explicit_anonymous_opt_in():
    common = {
        "_env_file": None,
        "openai_api_key": None,
        "openai_base_url": "https://api.openai.com/v1",
        "asr_base_url": "https://asr.example.test/v1",
    }
    keyed_off = default_asr_registry(Settings(**common, asr_allow_anonymous=False))
    assert set(keyed_off.providers) == {"local"}

    anonymous = default_asr_registry(Settings(**common, asr_allow_anonymous=True))
    assert isinstance(anonymous.providers["openai"].client, AnonymousOpenAICompatibleClient)
    anonymous.providers["openai"].client.close()

    official = default_asr_registry(Settings(
        _env_file=None,
        openai_api_key=None,
        openai_base_url="https://api.openai.com/v1",
        asr_allow_anonymous=True,
    ))
    assert set(official.providers) == {"local"}


def test_analysis_and_brief_services_use_independent_llm_settings(monkeypatch):
    settings = Settings(
        _env_file=None,
        openai_api_key=None,
        llm_base_url="https://llm.example.test/v1",
        llm_allow_anonymous=True,
        llm_timeout_seconds=37,
        llm_model="free-test-model",
    )
    sentinel = object()
    calls = []

    def factory(**kwargs):
        calls.append(kwargs)
        return sentinel

    monkeypatch.setattr("src.services.analysis.get_settings", lambda: settings)
    monkeypatch.setattr("src.services.analysis.create_openai_compatible_client", factory)
    analysis = AnalysisService()
    analysis_provider = analysis._get_provider()

    assert analysis_provider.client is sentinel
    assert analysis_provider.model == "free-test-model"
    assert len(calls) == 1
    assert calls[0]["api_key"] is None
    assert calls[0]["base_url"] == "https://llm.example.test/v1"
    assert calls[0]["allow_anonymous"] is True
    assert calls[0]["timeout"] == 37


def test_analysis_service_rejects_missing_credentials_without_fake_key(monkeypatch):
    settings = Settings(_env_file=None, openai_api_key=None, llm_api_key=None)
    monkeypatch.setattr("src.services.analysis.get_settings", lambda: settings)

    with pytest.raises(AnalysisValidationError, match="API 密钥"):
        AnalysisService()._get_provider()


def test_setup_remote_status_uses_redacted_legacy_url_only_as_fallback(tmp_path):
    secret = "legacy-url-secret"
    settings = Settings(
        _env_file=None,
        funasr_root=tmp_path / "not-installed",
        openai_api_key=secret,
        llm_api_key=None,
        asr_api_key=None,
        openai_base_url=f"https://legacy-user:{secret}@legacy.example.test/v1?api_key={secret}#fragment",
        llm_base_url=None,
        asr_base_url=None,
    )

    snapshot = SetupService(settings, command_finder=lambda _: None).snapshot()
    serialized = snapshot.model_dump_json()

    assert snapshot.llm.base_url == "https://legacy.example.test/v1"
    assert snapshot.asr.openai.base_url == "https://legacy.example.test/v1"
    assert snapshot.llm.credential_configured is True
    assert snapshot.asr.openai.credential_configured is True
    assert secret not in serialized
    assert "legacy-user" not in serialized
    assert "fragment" not in serialized


def test_setup_reports_separate_anonymous_urls_without_exposing_url_secrets(tmp_path):
    secret = "setup-url-secret"
    settings = Settings(
        _env_file=None,
        funasr_root=tmp_path / "not-installed",
        openai_api_key=None,
        asr_provider="openai",
        asr_allow_anonymous=True,
        asr_base_url=f"https://asr-user:{secret}@asr.example.test/v1?token={secret}",
        asr_model="asr-model",
        llm_allow_anonymous=True,
        llm_base_url=f"https://llm-user:{secret}@llm.example.test/v1?token={secret}",
        llm_model="llm-model",
    )

    snapshot = SetupService(settings, command_finder=lambda _: None).snapshot()
    serialized = snapshot.model_dump_json()

    assert snapshot.status == "ready"
    assert snapshot.asr.default_provider_ready is True
    assert snapshot.asr.openai.configured is True
    assert snapshot.asr.openai.anonymous is True
    assert snapshot.asr.openai.credential_configured is False
    assert snapshot.asr.openai.base_url == "https://asr.example.test/v1"
    assert snapshot.llm.configured is True
    assert snapshot.llm.anonymous is True
    assert snapshot.llm.base_url == "https://llm.example.test/v1"
    assert snapshot.recommendations == []
    assert secret not in serialized
    assert "asr-user" not in serialized
    assert "llm-user" not in serialized


def test_setup_does_not_treat_official_anonymous_flag_as_configured(tmp_path):
    settings = Settings(
        _env_file=None,
        funasr_root=tmp_path / "not-installed",
        openai_api_key=None,
        asr_provider="openai",
        asr_allow_anonymous=True,
        llm_allow_anonymous=True,
    )

    snapshot = SetupService(settings, command_finder=lambda _: None).snapshot()
    payload = snapshot.model_dump(mode="json")

    assert snapshot.status == "action_required"
    assert snapshot.asr.openai.configured is False
    assert snapshot.llm.configured is False
    assert "anonymous" not in payload["asr"]["openai"]
    assert "anonymous" not in payload["llm"]
    assert {item.code for item in snapshot.recommendations} == {
        "cloud_asr_credentials_missing",
        "llm_credentials_missing",
    }
    assert all("官方 API" in item.message for item in snapshot.recommendations)


def test_anonymous_client_streams_sse_chat_completions():
    captured_requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_requests.append(request)
        sse_body = "".join(
            [
                'data: {"choices":[{"delta":{"reasoning_content":"思考过程"}}]}\n\n',
                'data: {"choices":[{"delta":{"content":"{\\"summary\\": \\"SSE"}}]}\n\n',
                'data: {"choices":[{"delta":{"content":"流式摘要\\", \\"viewpoints\\": []}"}}]}\n\n',
                'data: {"choices":[]}\n\n',
                "data: [DONE]\n\n",
            ]
        )
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream; charset=utf-8"},
            content=sse_body.encode("utf-8"),
        )

    client = AnonymousOpenAICompatibleClient(
        base_url="https://service.example.test/v1",
        timeout=30,
        transport=httpx.MockTransport(handler),
    )
    analysis = OpenAICompatibleProvider(client, "llm-stream-test").analyze(
        AnalysisRequest(
            title="流式测试",
            author="测试作者",
            platform="test",
            published_at=None,
            document=EvidenceDocument(items=[EvidenceItem(evidence_id="segment:0", text="原文")]),
        )
    )

    assert analysis.summary == "SSE流式摘要"
    assert analysis.viewpoints == []
    body = json.loads(captured_requests[0].content)
    assert body["stream"] is True
    assert body["model"] == "llm-stream-test"
    client.close()


def test_anonymous_client_streaming_rejects_invalid_sse_payload_and_http_errors():
    seen_bodies = []

    def bad_sse_handler(request: httpx.Request) -> httpx.Response:
        seen_bodies.append(json.loads(request.content))
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=b'data: {"choices":[{"delta":{"content":"ok"}}]}\n\ndata: {bad-json\n\n',
        )

    bad_sse = AnonymousOpenAICompatibleClient(
        base_url="https://service.example.test/v1",
        transport=httpx.MockTransport(bad_sse_handler),
    )
    stream = bad_sse.chat.completions.create(model="test", messages=[], stream=True)
    assert seen_bodies[-1]["stream"] is True
    with pytest.raises(OpenAICompatibleResponseError, match="JSON"):
        list(stream)
    bad_sse.close()

    http_err = AnonymousOpenAICompatibleClient(
        base_url="https://service.example.test/v1",
        transport=httpx.MockTransport(lambda _: httpx.Response(500, json={"error": "upstream"})),
    )
    with pytest.raises(httpx.HTTPStatusError) as captured:
        http_err.chat.completions.create(model="test", messages=[], stream=True)
    assert captured.value.response.status_code == 500
    http_err.close()

