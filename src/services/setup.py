from __future__ import annotations

import os
import shutil
import time
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit, urlunsplit

import httpx

from src.adapters.llm.client import create_openai_compatible_client, is_official_openai_base_url
from src.adapters.media.ffmpeg import ffmpeg_candidate_paths
from src.config import Settings, get_settings
from src.core.sanitize import sanitize_error
from src.schemas.setup import (
    ASRSettingsStatus,
    AudioConverterStatus,
    LocalASRStatus,
    RemoteSettingsStatus,
    SetupComponentStatus,
    SetupConfigurationStatus,
    SetupProbeResult,
    SetupRecommendation,
    SetupStatus,
)


LOCAL_MODELS = (
    ("encoder", "FunASR Encoder", "funasr-encoder-f16.gguf"),
    ("decoder", "Qwen3 0.6B", "qwen3-0.6b-q8_0.gguf"),
    ("vad", "FSMN VAD", "fsmn-vad.gguf"),
)


def redact_base_url(value: str) -> str | None:
    if not value or any(character.isspace() for character in value):
        return None
    try:
        parsed = urlsplit(value)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
            return None
        host = parsed.hostname
        if ":" in host:
            host = f"[{host}]"
        port = parsed.port
        netloc = host if port is None else f"{host}:{port}"
        return urlunsplit((parsed.scheme.lower(), netloc, parsed.path, "", ""))
    except (TypeError, ValueError):
        return None


class SetupService:
    def __init__(
        self,
        settings: Settings | None = None,
        *,
        command_finder: Callable[[str], str | None] = shutil.which,
        client_factory: Callable[..., object] = create_openai_compatible_client,
        http_client_factory: Callable[..., httpx.Client] = httpx.Client,
    ):
        self.settings = settings or get_settings()
        self.command_finder = command_finder
        self.client_factory = client_factory
        self.http_client_factory = http_client_factory

    @staticmethod
    def _file_status(component_id: str, label: str, path: Path) -> SetupComponentStatus:
        try:
            size = path.stat().st_size if path.is_file() else None
        except OSError:
            size = None
        available = size is not None and size > 0
        if available:
            detail = "文件存在且非空；尚未执行程序或加载模型"
        elif size == 0:
            detail = "文件为空，请重新安装或下载"
        else:
            detail = "文件不存在或不可访问"
        return SetupComponentStatus(
            id=component_id,
            label=label,
            path=str(path),
            available=available,
            size_bytes=size,
            detail=detail,
        )

    def _command_status(self, component_id: str, label: str, command: str) -> SetupComponentStatus:
        try:
            found = self.command_finder(command)
        except OSError:
            found = None
        if found is None:
            return SetupComponentStatus(
                id=component_id,
                label=label,
                path=None,
                available=False,
                detail="未在 PATH 中找到命令",
            )
        return self._file_status(component_id, label, Path(found))

    def _ffmpeg_status(self, root: Path) -> SetupComponentStatus:
        for candidate in ffmpeg_candidate_paths(root.parent):
            try:
                candidate = candidate.resolve()
            except OSError:
                candidate = candidate.absolute()
            status = self._file_status("ffmpeg", "FFmpeg", candidate)
            if status.size_bytes is not None:
                return status
        for command_name in ("ffmpeg.exe", "ffmpeg"):
            try:
                found = self.command_finder(command_name)
            except OSError:
                found = None
            if found is not None:
                return self._file_status("ffmpeg", "FFmpeg", Path(found))
        return SetupComponentStatus(
            id="ffmpeg",
            label="FFmpeg",
            path=None,
            available=False,
            detail="未在 FFMPEG_PATH、项目或工作区工具目录、PATH 中找到 ffmpeg",
        )

    def _local_status(self) -> LocalASRStatus:
        root = Path(self.settings.funasr_root).expanduser()
        try:
            root = root.resolve()
        except OSError:
            root = root.absolute()
        runtime = self._file_status(
            "funasr_runtime",
            "llama-funasr-cli",
            root / "runtime" / "llama-funasr-cli.exe",
        )
        models = [
            self._file_status(f"funasr_model_{model_id}", label, root / "gguf" / filename)
            for model_id, label, filename in LOCAL_MODELS
        ]
        script = self._file_status(
            "audio_converter_script",
            "Extract-Audio.ps1",
            root / "tools" / "Extract-Audio.ps1",
        )
        powershell = self._command_status("powershell", "Windows PowerShell", "powershell")
        ffmpeg = self._ffmpeg_status(root)
        converter = AudioConverterStatus(
            kind="windows_powershell",
            ready=script.available and powershell.available and ffmpeg.available,
            script=script,
            powershell=powershell,
            ffmpeg=ffmpeg,
        )
        return LocalASRStatus(
            ready=runtime.available and all(model.available for model in models) and converter.ready,
            root=str(root),
            runtime=runtime,
            models=models,
            audio_converter=converter,
        )

    def _remote_status(self, capability: str) -> RemoteSettingsStatus:
        if capability == "llm":
            secret = self.settings.effective_llm_api_key
            raw_base_url = self.settings.effective_llm_base_url
            allow_anonymous = self.settings.llm_allow_anonymous
            model = self.settings.llm_model
        else:
            secret = self.settings.effective_asr_api_key
            raw_base_url = self.settings.effective_asr_base_url
            allow_anonymous = self.settings.asr_allow_anonymous
            model = self.settings.asr_model
        credential_configured = bool(secret and secret.get_secret_value().strip())
        base_url = redact_base_url(raw_base_url)
        anonymous = (
            allow_anonymous
            and not credential_configured
            and base_url is not None
            and not is_official_openai_base_url(raw_base_url)
        )
        model = model.strip()
        return RemoteSettingsStatus(
            configured=(credential_configured or anonymous) and base_url is not None and bool(model),
            credential_configured=credential_configured,
            model=model,
            base_url=base_url,
            base_url_valid=base_url is not None,
            anonymous=True if anonymous else None,
        )

    @staticmethod
    def _local_recommendations(local: LocalASRStatus) -> list[SetupRecommendation]:
        recommendations = []
        if not local.runtime.available:
            recommendations.append(SetupRecommendation(
                code="local_asr_runtime_missing",
                message="安装非空的 llama-funasr-cli.exe，或将 FUNASR_ROOT 指向包含 runtime 的目录，然后重启服务。",
                setting="FUNASR_ROOT",
            ))
        missing_models = [model.label for model in local.models if not model.available]
        if missing_models:
            recommendations.append(SetupRecommendation(
                code="local_asr_models_missing",
                message=f"补齐非空 GGUF 模型（{'、'.join(missing_models)}），或将 FUNASR_ROOT 指向包含 gguf 的目录，然后重启服务。",
                setting="FUNASR_ROOT",
            ))
        if not local.audio_converter.script.available:
            recommendations.append(SetupRecommendation(
                code="audio_converter_script_missing",
                message="当前本地转写需要非空的 tools/Extract-Audio.ps1；仅安装 FFmpeg 不会替代该脚本。补齐后重启服务。",
                setting="FUNASR_ROOT",
            ))
        if not local.audio_converter.powershell.available:
            recommendations.append(SetupRecommendation(
                code="powershell_missing",
                message="安装 Windows PowerShell 并确保 powershell 命令在 PATH 中，然后重启服务。",
            ))
        if not local.audio_converter.ffmpeg.available:
            recommendations.append(SetupRecommendation(
                code="ffmpeg_missing",
                message="安装非空的 ffmpeg.exe，并设置进程环境变量 FFMPEG_PATH 或将其加入 PATH，然后重启服务。",
                setting="FFMPEG_PATH",
            ))
        return recommendations

    @staticmethod
    def _remote_recommendations(
        remote: RemoteSettingsStatus,
        *,
        capability: str,
        allow_anonymous: bool,
        official_base_url: bool,
    ) -> list[SetupRecommendation]:
        recommendations = []
        prefix = "LLM" if capability == "llm" else "ASR"
        credential_setting = f"{prefix}_API_KEY"
        base_url_setting = f"{prefix}_BASE_URL"
        anonymous_setting = f"{prefix}_ALLOW_ANONYMOUS"
        if not remote.credential_configured and not remote.anonymous:
            if allow_anonymous and official_base_url:
                message = (
                    f"OpenAI 官方 API 必须配置真实密钥；请设置 {credential_setting} "
                    "（未设置时回退 OPENAI_API_KEY），匿名开关不会用于官方 API。"
                )
            elif allow_anonymous and not remote.base_url_valid:
                message = ""
            else:
                message = (
                    f"在项目 .env 中配置 {credential_setting}（未设置时回退 OPENAI_API_KEY），"
                    f"或为非官方兼容服务配置 {base_url_setting} 并显式设置 {anonymous_setting}=true；"
                    "密钥不会通过此接口读取或修改。"
                )
            if message:
                recommendations.append(SetupRecommendation(
                    code=f"{capability}_credentials_missing",
                    message=message,
                    setting=credential_setting,
                ))
        if not remote.base_url_valid:
            recommendations.append(SetupRecommendation(
                code=f"{capability}_base_url_invalid",
                message=(
                    f"将 {base_url_setting}（未设置时回退 OPENAI_BASE_URL）设置为有效的 http(s) 地址，"
                    "不要携带账号、密码或查询参数密钥，然后重启服务。"
                ),
                setting=base_url_setting,
            ))
        if not remote.model:
            setting = "LLM_MODEL" if capability == "llm" else "ASR_MODEL"
            recommendations.append(SetupRecommendation(
                code=f"{capability}_model_missing",
                message=f"在项目 .env 中配置 {setting}，保存后重启服务。",
                setting=setting,
            ))
        return recommendations

    def snapshot(self) -> SetupStatus:
        local = self._local_status()
        cloud_asr = self._remote_status("cloud_asr")
        llm = self._remote_status("llm")
        provider = self.settings.asr_provider
        if provider == "local":
            default_provider_ready = local.ready
            recommendations = self._local_recommendations(local)
        elif provider == "openai":
            default_provider_ready = cloud_asr.configured
            recommendations = self._remote_recommendations(
                cloud_asr,
                capability="cloud_asr",
                allow_anonymous=self.settings.asr_allow_anonymous,
                official_base_url=is_official_openai_base_url(self.settings.effective_asr_base_url),
            )
        else:
            default_provider_ready = False
            recommendations = [SetupRecommendation(
                code="asr_provider_unsupported",
                message="ASR_PROVIDER 仅支持 local 或 openai；修正 .env 后重启服务。",
                setting="ASR_PROVIDER",
            )]
        recommendations.extend(self._remote_recommendations(
            llm,
            capability="llm",
            allow_anonymous=self.settings.llm_allow_anonymous,
            official_base_url=is_official_openai_base_url(self.settings.effective_llm_base_url),
        ))
        ready = default_provider_ready and llm.configured
        return SetupStatus(
            status="ready" if ready else "action_required",
            configuration=SetupConfigurationStatus(loopback_only=self.settings.host in {"127.0.0.1", "localhost", "::1"}),
            asr=ASRSettingsStatus(
                default_provider=provider,
                default_provider_ready=default_provider_ready,
                local=local,
                openai=cloud_asr,
            ),
            llm=llm,
            recommendations=recommendations,
        )

    def probe(self, target: str) -> SetupProbeResult:
        if target not in {"llm", "cloud_asr"}:
            raise ValueError("仅支持验证 llm 或 cloud_asr 连通性")
        status = self._remote_status(target)
        if not status.configured or status.base_url is None:
            return SetupProbeResult(
                target=target,
                ok=False,
                latency_ms=0,
                detail="当前配置不完整，请先补齐服务地址、模型与凭据或匿名开关",
                model=status.model,
                base_url=status.base_url,
            )
        started = time.perf_counter()
        if target == "llm":
            return self._probe_llm(status, started)
        return self._probe_cloud_asr(status, started)

    def _probe_llm(self, status: RemoteSettingsStatus, started: float) -> SetupProbeResult:
        try:
            client = self.client_factory(
                api_key=self.settings.effective_llm_api_key,
                base_url=self.settings.effective_llm_base_url,
                allow_anonymous=self.settings.llm_allow_anonymous,
                timeout=min(self.settings.llm_timeout_seconds, 15),
            )
            if client is None:
                return SetupProbeResult(
                    target="llm",
                    ok=False,
                    latency_ms=0,
                    detail="尚未配置可用的 LLM 凭据或匿名模式",
                    model=status.model,
                    base_url=status.base_url,
                )
            response = client.chat.completions.create(
                model=status.model,
                messages=[{"role": "user", "content": 'Reply with JSON: {"ok": true}'}],
                response_format={"type": "json_object"},
            )
            content = response.choices[0].message.content if getattr(response, "choices", None) else None
            latency_ms = max(1, round((time.perf_counter() - started) * 1000))
            if not isinstance(content, str) or not content.strip():
                return SetupProbeResult(
                    target="llm",
                    ok=False,
                    latency_ms=latency_ms,
                    detail="LLM 响应为空，请确认所选模型支持 JSON 输出",
                    model=status.model,
                    base_url=status.base_url,
                )
            return SetupProbeResult(
                target="llm",
                ok=True,
                latency_ms=latency_ms,
                detail=f"LLM 连通正常，已返回有效响应（{latency_ms} ms）",
                model=status.model,
                base_url=status.base_url,
            )
        except Exception as error:
            latency_ms = max(1, round((time.perf_counter() - started) * 1000))
            return SetupProbeResult(
                target="llm",
                ok=False,
                latency_ms=latency_ms,
                detail=f"LLM 连通性验证失败：{sanitize_error(error)}",
                model=status.model,
                base_url=status.base_url,
            )

    def _probe_cloud_asr(self, status: RemoteSettingsStatus, started: float) -> SetupProbeResult:
        headers = {"Accept": "application/json"}
        secret = self.settings.effective_asr_api_key
        if secret and secret.get_secret_value().strip():
            headers["Authorization"] = f"Bearer {secret.get_secret_value().strip()}"
        endpoint = f"{status.base_url.rstrip('/')}/models"
        try:
            with self.http_client_factory(
                timeout=min(self.settings.asr_timeout_seconds, 15),
                trust_env=False,
                follow_redirects=False,
            ) as http_client:
                response = http_client.get(endpoint, headers=headers)
            latency_ms = max(1, round((time.perf_counter() - started) * 1000))
            if response.status_code in {401, 403}:
                return SetupProbeResult(
                    target="cloud_asr",
                    ok=False,
                    latency_ms=latency_ms,
                    detail=f"网络 ASR 认证失败（HTTP {response.status_code}），请检查 ASR_API_KEY",
                    model=status.model,
                    base_url=status.base_url,
                )
            if 200 <= response.status_code < 400 or response.status_code == 404:
                note = "服务端点可达且认证通过" if response.status_code < 400 else "服务端点可达（/models 未公开，实际转写能力以任务结果为准）"
                return SetupProbeResult(
                    target="cloud_asr",
                    ok=True,
                    latency_ms=latency_ms,
                    detail=f"网络 ASR 验证通过：{note}（{latency_ms} ms）",
                    model=status.model,
                    base_url=status.base_url,
                )
            return SetupProbeResult(
                target="cloud_asr",
                ok=False,
                latency_ms=latency_ms,
                detail=f"网络 ASR 返回异常状态（HTTP {response.status_code}）",
                model=status.model,
                base_url=status.base_url,
            )
        except Exception as error:
            latency_ms = max(1, round((time.perf_counter() - started) * 1000))
            return SetupProbeResult(
                target="cloud_asr",
                ok=False,
                latency_ms=latency_ms,
                detail=f"网络 ASR 连通性验证失败：{sanitize_error(error)}",
                model=status.model,
                base_url=status.base_url,
            )
