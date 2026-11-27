[CmdletBinding()]
param(
    [int]$Port = 8765,
    [switch]$NoTunnel
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version 2.0
$projectRoot = Split-Path $PSScriptRoot -Parent
. (Join-Path $PSScriptRoot "Deployment.Common.ps1")
$dataRoot = Join-Path $projectRoot "data/public-access"
$null = New-Item -ItemType Directory -Path $dataRoot -Force
$accessFile = Join-Path $dataRoot "access.json"

if (Test-Path -LiteralPath $accessFile -PathType Leaf) {
    $access = Get-Content -LiteralPath $accessFile -Raw | ConvertFrom-Json
    $token = $access.token
}
else {
    $bytes = New-Object byte[] 32
    $random = [Security.Cryptography.RandomNumberGenerator]::Create()
    try {
        $random.GetBytes($bytes)
    }
    finally {
        $random.Dispose()
    }
    $token = [Convert]::ToBase64String($bytes).TrimEnd("=").Replace("+", "-").Replace("/", "_")
    [PSCustomObject]@{
        token = $token
        created_at = [DateTimeOffset]::Now.ToString("o")
    } | ConvertTo-Json | Set-Content -LiteralPath $accessFile -Encoding UTF8
}
if ($token.Length -lt 32) {
    throw "The public access token is invalid. Delete data/public-access/access.json and retry."
}

$env:MOBILE_ACCESS_TOKEN = $token
$env:PUBLIC_ACCESS_TOKEN_REQUIRED = "true"
$env:HOST = "127.0.0.1"
$env:PORT = "$Port"
$env:PYTHONIOENCODING = "utf-8"
$ffmpeg = Resolve-FFmpegExecutable -ProjectRoot $projectRoot
if ($ffmpeg) {
    $ffmpegDirectory = Split-Path $ffmpeg -Parent
    if (($env:PATH -split [IO.Path]::PathSeparator) -notcontains $ffmpegDirectory) {
        $env:PATH = "$ffmpegDirectory$([IO.Path]::PathSeparator)$env:PATH"
    }
    $env:FFMPEG_PATH = $ffmpeg
    $env:FFMPEG_BIN = $ffmpeg
}
$python = Join-Path $projectRoot ".venv/Scripts/python.exe"
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw "Run setup.ps1 first."
}

Push-Location $projectRoot
try {
    $backend = Start-Process -FilePath $python `
        -ArgumentList @("main.py", "start") `
        -WorkingDirectory $projectRoot `
        -WindowStyle Hidden `
        -RedirectStandardOutput (Join-Path $dataRoot "backend.out.log") `
        -RedirectStandardError (Join-Path $dataRoot "backend.err.log") `
        -PassThru
    Write-Host "[backend] PID $($backend.Id), http://127.0.0.1:$Port"

    $tunnelPid = $null
    if (-not $NoTunnel) {
        $cloudflared = Join-Path $projectRoot "tools/cloudflared.exe"
        if (-not (Test-Path -LiteralPath $cloudflared -PathType Leaf)) {
            throw "cloudflared is missing: $cloudflared"
        }
        $tunnelOutLog = Join-Path $dataRoot "tunnel.out.log"
        $tunnelErrLog = Join-Path $dataRoot "tunnel.err.log"
        $tunnel = Start-Process -FilePath $cloudflared `
            -ArgumentList @("tunnel", "--url", "http://127.0.0.1:$Port", "--no-autoupdate") `
            -WorkingDirectory $projectRoot `
            -WindowStyle Hidden `
            -RedirectStandardOutput $tunnelOutLog `
            -RedirectStandardError $tunnelErrLog `
            -PassThru
        $tunnelPid = $tunnel.Id
        Write-Host "[tunnel] PID $($tunnel.Id), waiting for public URL"
        $publicUrl = $null
        for ($attempt = 0; $attempt -lt 60; $attempt++) {
            Start-Sleep -Seconds 1
            if ($tunnel.HasExited) {
                throw "cloudflared exited early. See data/public-access/tunnel.log"
            }
            if ((Test-Path -LiteralPath $tunnelOutLog -PathType Leaf) -or (Test-Path -LiteralPath $tunnelErrLog -PathType Leaf)) {
                $content = @(
                    Get-Content -LiteralPath $tunnelOutLog -Raw -ErrorAction SilentlyContinue
                    Get-Content -LiteralPath $tunnelErrLog -Raw -ErrorAction SilentlyContinue
                ) | Out-String
                if ($content -match "https://[a-z0-9-]+\.trycloudflare\.com") {
                    $publicUrl = $Matches[0]
                    break
                }
            }
        }
        if (-not $publicUrl) {
            throw "Timed out waiting for the public URL. See data/public-access/tunnel.log"
        }
        Write-Host "[url] $publicUrl"
    }
    [PSCustomObject]@{
        backend_pid = $backend.Id
        tunnel_pid = $tunnelPid
    } | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $dataRoot "process.json") -Encoding UTF8
    Write-Host "[token] $token"
    Write-Host "[note] Keep this device, backend, and tunnel running. The token is only stored in data/public-access/access.json."
}
finally {
    Pop-Location
}
