from functools import lru_cache
from pathlib import Path
from uuid import UUID

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


LOCAL_USER_ID = UUID("00000000-0000-0000-0000-000000000001")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

    database_url: str = "sqlite:///data/insights.db"
    host: str = "127.0.0.1"
    port: int = 8765
    timezone: str = "Asia/Shanghai"
    local_mode: bool = True
    local_user_id: UUID = LOCAL_USER_ID
    local_user_name: str = "Local User"
    mobile_access_token: SecretStr | None = None
    public_access_token_required: bool = False

    openai_api_key: SecretStr | None = None
    openai_base_url: str = "https://api.openai.com/v1"
    llm_api_key: SecretStr | None = None
    llm_base_url: str | None = None
    llm_allow_anonymous: bool = False
    llm_timeout_seconds: float = Field(default=120, gt=0)
    llm_analysis_attempts: int = Field(default=2, ge=1, le=5)
    llm_model: str = "gpt-4o-mini"
    asr_api_key: SecretStr | None = None
    asr_base_url: str | None = None
    asr_allow_anonymous: bool = False
    asr_timeout_seconds: float = Field(default=600, gt=0)
    asr_model: str = "whisper-1"
    asr_provider: str = "local"
    local_asr_concurrency: int = Field(default=1, ge=1)
    cloud_asr_concurrency: int = Field(default=2, ge=1)
    chunk_size: int = 24000
    funasr_root: Path = Path("asr")
    auth_dir: Path = Path("data/auth")

    @property
    def effective_llm_api_key(self) -> SecretStr | None:
        return self.llm_api_key if self.llm_api_key is not None else self.openai_api_key

    @property
    def effective_llm_base_url(self) -> str:
        return self.llm_base_url if self.llm_base_url is not None else self.openai_base_url

    @property
    def effective_asr_api_key(self) -> SecretStr | None:
        return self.asr_api_key if self.asr_api_key is not None else self.openai_api_key

    @property
    def effective_asr_base_url(self) -> str:
        return self.asr_base_url if self.asr_base_url is not None else self.openai_base_url

    data_dir: Path = Path("data")
    audio_dir: Path = Path("data/audio")
    media_dir: Path = Path("data/media")
    cleanup_media_after_transcribe: bool = True

    page_size: int = 50
    job_lease_seconds: int = 300
    job_heartbeat_seconds: int = 60
    scheduler_hour: int = 7
    scheduler_minute: int = 0
    scheduler_poll_seconds: int = Field(default=60, ge=1)

    @model_validator(mode="after")
    def require_loopback_without_authentication(self):
        token = self.mobile_access_token.get_secret_value().strip() if self.mobile_access_token else ""
        if token and len(token) < 32:
            raise ValueError("MOBILE_ACCESS_TOKEN must contain at least 32 characters")
        if self.host not in {"127.0.0.1", "localhost", "::1"} and not token:
            raise ValueError("Non-loopback binding requires MOBILE_ACCESS_TOKEN with at least 32 characters")
        if self.public_access_token_required and not token:
            raise ValueError("PUBLIC_ACCESS_TOKEN_REQUIRED requires MOBILE_ACCESS_TOKEN with at least 32 characters")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()


class Config:
    _settings = get_settings()
    OPENAI_API_KEY = _settings.openai_api_key.get_secret_value() if _settings.openai_api_key else None
    OPENAI_BASE_URL = _settings.openai_base_url
    LLM_API_KEY = (
        _settings.effective_llm_api_key.get_secret_value() if _settings.effective_llm_api_key else None
    )
    LLM_BASE_URL = _settings.effective_llm_base_url
    LLM_ANALYSIS_ATTEMPTS = _settings.llm_analysis_attempts
    ASR_API_KEY = (
        _settings.effective_asr_api_key.get_secret_value() if _settings.effective_asr_api_key else None
    )
    ASR_BASE_URL = _settings.effective_asr_base_url
    LLM_MODEL = _settings.llm_model
    ASR_MODEL = _settings.asr_model
    DATA_DIR = str(_settings.data_dir)
    AUDIO_DIR = str(_settings.audio_dir)

    @classmethod
    def init_dirs(cls):
        settings = get_settings()
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        settings.audio_dir.mkdir(parents=True, exist_ok=True)
        settings.media_dir.mkdir(parents=True, exist_ok=True)
