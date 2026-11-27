from typing import Literal

from pydantic import BaseModel, model_serializer


class SetupComponentStatus(BaseModel):
    id: str
    label: str
    path: str | None
    available: bool
    size_bytes: int | None = None
    detail: str


class AudioConverterStatus(BaseModel):
    kind: Literal["windows_powershell"]
    ready: bool
    script: SetupComponentStatus
    powershell: SetupComponentStatus
    ffmpeg: SetupComponentStatus


class LocalASRStatus(BaseModel):
    ready: bool
    root: str
    runtime: SetupComponentStatus
    models: list[SetupComponentStatus]
    audio_converter: AudioConverterStatus


class RemoteSettingsStatus(BaseModel):
    configured: bool
    credential_configured: bool
    model: str
    base_url: str | None
    base_url_valid: bool
    anonymous: bool | None = None
    connection_checked: Literal[False] = False

    @model_serializer(mode="wrap")
    def omit_keyed_anonymous_field(self, handler):
        data = handler(self)
        if self.anonymous is None:
            data.pop("anonymous", None)
        return data


class ASRSettingsStatus(BaseModel):
    default_provider: str
    default_provider_ready: bool
    local: LocalASRStatus
    openai: RemoteSettingsStatus


class SetupConfigurationStatus(BaseModel):
    read_only: Literal[True] = True
    online_update_supported: Literal[False] = False
    env_file: str = ".env"
    restart_required_for_env_changes: Literal[True] = True
    loopback_only: bool
    check_scope: Literal["local_files_and_environment"] = "local_files_and_environment"


class SetupRecommendation(BaseModel):
    code: str
    message: str
    setting: str | None = None


class SetupStatus(BaseModel):
    status: Literal["ready", "action_required"]
    configuration: SetupConfigurationStatus
    asr: ASRSettingsStatus
    llm: RemoteSettingsStatus
    recommendations: list[SetupRecommendation]


class SetupProbeRequest(BaseModel):
    target: Literal["llm", "cloud_asr"]


class SetupProbeResult(BaseModel):
    target: Literal["llm", "cloud_asr"]
    ok: bool
    latency_ms: int
    detail: str
    model: str
    base_url: str | None
