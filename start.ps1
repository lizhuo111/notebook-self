[CmdletBinding()]
param([string]$VenvPath = ".venv")
$ErrorActionPreference = "Stop"
Set-StrictMode -Version 2.0
$projectRoot = $PSScriptRoot
. (Join-Path $PSScriptRoot "scripts/Deployment.Common.ps1")
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"

function Invoke-PythonQuiet {
    param(
        [Parameter(Mandatory = $true)][string]$Executable,
        [Parameter(Mandatory = $true)][string[]]$Arguments
    )
    $ErrorActionPreference = "Continue"
    $output = & $Executable @Arguments 2>$null
    $exitCode = $LASTEXITCODE
    return [PSCustomObject]@{ Output = $output; ExitCode = $exitCode }
}

$venvDirectory = Resolve-ProjectPath -ProjectRoot $projectRoot -Path $VenvPath
$venvPython = Join-Path $venvDirectory "Scripts/python.exe"
if (-not (Test-Path -LiteralPath $venvPython -PathType Leaf)) {
    throw "Virtual environment not found: $venvDirectory. Run setup.ps1 first."
}
if (-not (Test-Path -LiteralPath (Join-Path $projectRoot "web/dist/index.html") -PathType Leaf)) {
    throw "Frontend build not found. Run setup.ps1, or run: npm --prefix web ci; npm --prefix web run build"
}

Push-Location $projectRoot
try {
    $dependencyCheck = Invoke-PythonQuiet -Executable $venvPython -Arguments @("-c", "import alembic, fastapi, playwright, pydantic, sqlalchemy, uvicorn, yt_dlp")
    if ($dependencyCheck.ExitCode -ne 0) {
        throw "Python dependencies are incomplete. Rerun setup.ps1."
    }
    $settingsCode = @"
import json
from src.adapters.llm.client import is_official_openai_base_url
from src.config import get_settings
s = get_settings()
configured = lambda value: value is not None and bool(value.get_secret_value().strip())
print(json.dumps({
    'host': s.host,
    'port': s.port,
    'asr_provider': s.asr_provider,
    'funasr_root': str(s.funasr_root),
    'has_llm_api_key': configured(getattr(s, 'effective_llm_api_key', s.openai_api_key)),
    'has_asr_api_key': configured(getattr(s, 'effective_asr_api_key', s.openai_api_key)),
    'llm_allow_anonymous': bool(getattr(s, 'llm_allow_anonymous', False)),
    'asr_allow_anonymous': bool(getattr(s, 'asr_allow_anonymous', False)),
    'llm_official_base_url': is_official_openai_base_url(getattr(s, 'effective_llm_base_url', s.openai_base_url)),
    'asr_official_base_url': is_official_openai_base_url(getattr(s, 'effective_asr_base_url', s.openai_base_url)),
}))
"@
    $settingsResult = Invoke-PythonQuiet -Executable $venvPython -Arguments @("-c", $settingsCode)
    if ($settingsResult.ExitCode -ne 0) {
        throw "Could not load application settings. Check .env without sharing its credentials."
    }
    $settings = $settingsResult.Output | Select-Object -Last 1 | ConvertFrom-Json
    if ($settings.asr_provider -notin @("local", "openai")) {
        throw "ASR_PROVIDER must be 'local' or 'openai'; current value: $($settings.asr_provider)"
    }
    if ($settings.asr_provider -eq "openai" -and -not $settings.has_asr_api_key) {
        if ($settings.asr_official_base_url) {
            throw "The official OpenAI API requires ASR_API_KEY (or legacy OPENAI_API_KEY); ASR_ALLOW_ANONYMOUS cannot enable anonymous official access."
        }
        if (-not $settings.asr_allow_anonymous) {
            throw "ASR_PROVIDER=openai requires ASR_API_KEY (or legacy OPENAI_API_KEY) unless ASR_ALLOW_ANONYMOUS=true for a non-official compatible service."
        }
        Write-Warning "Anonymous network ASR is enabled. Use only content you are authorized to send to the configured service."
    }
    if ($settings.asr_provider -eq "local") {
        $asrRoot = Resolve-ProjectPath -ProjectRoot $projectRoot -Path $settings.funasr_root
        $required = @(
            "runtime/llama-funasr-cli.exe",
            "gguf/funasr-encoder-f16.gguf",
            "gguf/qwen3-0.6b-q8_0.gguf",
            "gguf/fsmn-vad.gguf",
            "tools/Extract-Audio.ps1"
        )
        $missing = @($required | Where-Object { -not (Test-Path -LiteralPath (Join-Path $asrRoot $_) -PathType Leaf) })
        if ($missing.Count -gt 0) {
            throw "Local ASR is incomplete. Run scripts/Install-LocalASR.ps1 for runtime/models. Missing: $($missing -join ', '). Extract-Audio.ps1 is an application component, not part of the upstream runtime archive."
        }
        $ffmpeg = Resolve-FFmpegExecutable -ProjectRoot $projectRoot
        if (-not $ffmpeg) {
            throw "FFmpeg was not found or is not executable. Run scripts/Install-FFmpeg.ps1, or install FFmpeg and add it to PATH."
        }
        $ffmpegDirectory = Split-Path $ffmpeg -Parent
        if (($env:PATH -split [IO.Path]::PathSeparator) -notcontains $ffmpegDirectory) {
            $env:PATH = "$ffmpegDirectory$([IO.Path]::PathSeparator)$env:PATH"
        }
        $env:FFMPEG_PATH = $ffmpeg
        $env:FFMPEG_BIN = $ffmpeg
        Write-Host "[start] FFmpeg: $ffmpeg"
    }
    if (-not $settings.has_llm_api_key) {
        if ($settings.llm_official_base_url) {
            Write-Warning "The official OpenAI API requires LLM_API_KEY (or legacy OPENAI_API_KEY). Download and local transcription can run, but LLM analysis and brief generation will fail; LLM_ALLOW_ANONYMOUS cannot enable anonymous official access."
        }
        elseif ($settings.llm_allow_anonymous) {
            Write-Warning "Anonymous LLM access is enabled. Use only content you are authorized to send to the configured service."
        }
        else {
            Write-Warning "LLM_API_KEY is not configured and LLM_ALLOW_ANONYMOUS=false. Download and local transcription can run, but LLM analysis and brief generation will fail until an OpenAI-compatible API is configured."
        }
    }
    $displayHost = $settings.host
    if ($displayHost.Contains(":")) {
        $displayHost = "[$displayHost]"
    }
    $baseUrl = "http://${displayHost}:$($settings.port)"
    Write-Host "[start] Web UI: $baseUrl"
    Write-Host "[start] API docs: $baseUrl/docs"
    Write-Host "[start] Health: $baseUrl/api/v1/health"
    Write-Host "[start] Setup diagnostics: $baseUrl/api/v1/setup"
    Write-Host "[start] Press Ctrl+C to stop."
    & $venvPython (Join-Path $projectRoot "main.py") start
    $applicationExitCode = $LASTEXITCODE
}
finally {
    Pop-Location
}
exit $applicationExitCode
