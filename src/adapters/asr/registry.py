from __future__ import annotations

from src.adapters.asr.base import ASRError, ASRProvider
from src.adapters.asr.local_funasr import LocalFunASRProvider
from src.adapters.asr.openai_asr import OpenAIASRProvider
from src.adapters.llm.client import create_openai_compatible_client
from src.config import Settings, get_settings


class ASRRegistry:
    def __init__(self, providers: dict[str, ASRProvider], default_name: str = "local"):
        self.providers = providers
        self.default_name = default_name

    def get(self, name: str | None = None) -> ASRProvider:
        selected = name or self.default_name
        try:
            return self.providers[selected]
        except KeyError as error:
            raise ASRError(f"ASR Provider 不可用：{selected}；请检查配置和凭据") from error


def default_asr_registry(settings: Settings | None = None) -> ASRRegistry:
    settings = settings or get_settings()
    providers: dict[str, ASRProvider] = {
        "local": LocalFunASRProvider(settings.funasr_root, lock_path=settings.data_dir / "funasr.lock")
    }
    client = create_openai_compatible_client(
        api_key=settings.effective_asr_api_key,
        base_url=settings.effective_asr_base_url,
        allow_anonymous=settings.asr_allow_anonymous,
        timeout=settings.asr_timeout_seconds,
    )
    if client is not None:
        providers["openai"] = OpenAIASRProvider(client, model=settings.asr_model)
    return ASRRegistry(providers, default_name=settings.asr_provider)
