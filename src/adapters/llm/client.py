from __future__ import annotations

import mimetypes
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx
from openai import OpenAI
from pydantic import SecretStr


class OpenAICompatibleResponseError(RuntimeError):
    pass


def is_official_openai_base_url(value: str) -> bool:
    try:
        return (urlsplit(value).hostname or "").casefold() == "api.openai.com"
    except (TypeError, ValueError):
        return False


def _anonymous_base_url(value: str) -> str:
    if not value or any(character.isspace() for character in value):
        raise ValueError("匿名 OpenAI 兼容服务需要有效的 http(s) base URL")
    try:
        parsed = urlsplit(value)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
            raise ValueError("匿名 OpenAI 兼容服务需要有效的 http(s) base URL")
        host = parsed.hostname
        if ":" in host:
            host = f"[{host}]"
        port = parsed.port
        netloc = host if port is None else f"{host}:{port}"
        return urlunsplit((parsed.scheme.lower(), netloc, parsed.path.rstrip("/"), "", ""))
    except (TypeError, ValueError) as error:
        raise ValueError("匿名 OpenAI 兼容服务需要有效的 http(s) base URL") from error


class AnonymousOpenAICompatibleClient:
    def __init__(
        self,
        *,
        base_url: str,
        timeout: float = 120,
        transport: httpx.BaseTransport | None = None,
    ):
        self.base_url = _anonymous_base_url(base_url)
        self._http = httpx.Client(
            timeout=httpx.Timeout(timeout, connect=min(timeout, 20)),
            transport=transport,
            trust_env=False,
            follow_redirects=False,
            headers={"Accept": "application/json", "User-Agent": "notebook-self/anonymous-compatible"},
        )
        self.audio = SimpleNamespace(transcriptions=SimpleNamespace(create=self._create_transcription))
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create_chat_completion))

    def close(self) -> None:
        self._http.close()

    def __enter__(self):
        return self

    def __exit__(self, *args) -> None:
        self.close()

    def _post(self, path: str, **kwargs) -> dict[str, Any]:
        response = self._http.post(f"{self.base_url}{path}", **kwargs)
        response.raise_for_status()
        try:
            data = response.json()
        except ValueError as error:
            raise OpenAICompatibleResponseError("OpenAI 兼容服务返回的不是有效 JSON") from error
        if not isinstance(data, dict):
            raise OpenAICompatibleResponseError("OpenAI 兼容服务返回的 JSON 顶层不是对象")
        return data

    def _create_transcription(self, **kwargs):
        file = kwargs["file"]
        filename = Path(getattr(file, "name", "audio")).name
        content_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        parts = [
            ("model", (None, str(kwargs["model"]))),
            ("response_format", (None, str(kwargs.get("response_format") or "verbose_json"))),
        ]
        language = kwargs.get("language")
        if language:
            parts.append(("language", (None, str(language))))
        granularities = kwargs.get("timestamp_granularities") or []
        if isinstance(granularities, str):
            granularities = [granularities]
        for granularity in granularities:
            parts.append(("timestamp_granularities[]", (None, str(granularity))))
        parts.append(("file", (filename, file, content_type)))
        return self._post("/audio/transcriptions", files=parts)

    def _create_chat_completion(self, **kwargs):
        data = self._post(
            "/chat/completions",
            json={
                "model": kwargs["model"],
                "messages": kwargs["messages"],
                "response_format": kwargs.get("response_format") or {"type": "json_object"},
            },
        )
        return self._parse_chat_response(data)

    @staticmethod
    def _parse_chat_choice(raw_choice: Any) -> SimpleNamespace:
        if not isinstance(raw_choice, dict) or not isinstance(raw_choice.get("message"), dict):
            raise OpenAICompatibleResponseError("OpenAI 兼容聊天响应缺少 choices[].message")
        message = raw_choice["message"]
        return SimpleNamespace(message=SimpleNamespace(content=message.get("content")))

    @classmethod
    def _parse_chat_response(cls, data: dict[str, Any]) -> SimpleNamespace:
        raw_choices = data.get("choices")
        if not isinstance(raw_choices, list) or not raw_choices:
            raise OpenAICompatibleResponseError("OpenAI 兼容聊天响应缺少 choices")
        return SimpleNamespace(
            id=data.get("id"),
            created=data.get("created"),
            model=data.get("model"),
            choices=[cls._parse_chat_choice(choice) for choice in raw_choices],
        )


def _secret_value(secret: SecretStr | str | None) -> str | None:
    if isinstance(secret, SecretStr):
        return secret.get_secret_value()
    return secret


def create_openai_compatible_client(
    *,
    api_key: SecretStr | str | None,
    base_url: str,
    allow_anonymous: bool = False,
    timeout: float = 120,
    transport: httpx.BaseTransport | None = None,
):
    secret = _secret_value(api_key)
    if secret and secret.strip():
        return OpenAI(api_key=secret, base_url=base_url, timeout=timeout)
    if allow_anonymous and not is_official_openai_base_url(base_url):
        return AnonymousOpenAICompatibleClient(base_url=base_url, timeout=timeout, transport=transport)
    return None
