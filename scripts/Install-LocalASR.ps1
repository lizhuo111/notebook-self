[CmdletBinding()]
param(
    [string]$AsrRoot,
    [switch]$RuntimeOnly,
    [switch]$ModelsOnly,
    [switch]$Force
)
$ErrorActionPreference = "Stop"
Set-StrictMode -Version 2.0
if ($RuntimeOnly -and $ModelsOnly) {
    throw "-RuntimeOnly and -ModelsOnly cannot be used together."
}
$projectRoot = Split-Path $PSScriptRoot -Parent
. (Join-Path $PSScriptRoot "Deployment.Common.ps1")
if (-not $AsrRoot) {
    $AsrRoot = "asr"
}
$asrDirectory = Resolve-ProjectPath -ProjectRoot $projectRoot -Path $AsrRoot
$runtimeDirectory = Join-Path $asrDirectory "runtime"
$modelDirectory = Join-Path $asrDirectory "gguf"
$installRuntime = -not $ModelsOnly
$installModels = -not $RuntimeOnly

if ($installModels) {
    $models = @(
        @{
            Name = "funasr-encoder-f16.gguf"
            Repository = "Fun-ASR-Nano-GGUF"
            Length = 469331008L
            Sha256 = "f92f91d01a24fbed6c863495b2ee8c6a6788144a02858b75743f0946668de8a2"
        },
        @{
            Name = "qwen3-0.6b-q8_0.gguf"
            Repository = "Fun-ASR-Nano-GGUF"
            Length = 804753280L
            Sha256 = "819f385dc0e035dccc3d9e7edaf6b7b044b8ba7ace63cbcbf84c7e397eecbf27"
        },
        @{
            Name = "fsmn-vad.gguf"
            Repository = "fsmn-vad-GGUF"
            Length = 1720512L
            Sha256 = "1270f2559c495f4e7b6e739541151027d360761a3fda43fc147034f5719f5479"
        }
    )
    foreach ($model in $models) {
        $uri = "https://www.modelscope.cn/models/FunAudioLLM/$($model.Repository)/resolve/master/$($model.Name)"
        $destination = Join-Path $modelDirectory $model.Name
        $null = Save-FileWithResume -Uri $uri -DestinationPath $destination -ExpectedLength $model.Length -ExpectedSha256 $model.Sha256 -GGUF -Force:$Force
    }
}

if ($installRuntime) {
    $runtimeFiles = @(
        "llama-funasr-cli.exe",
        "llama-funasr-embd.exe",
        "llama-funasr-encoder.exe",
        "llama-funasr-paraformer.exe",
        "llama-funasr-sensevoice.exe",
        "llama-funasr-vad.exe"
    )
    $missingRuntime = @($runtimeFiles | Where-Object {
        $path = Join-Path $runtimeDirectory $_
        -not (Test-Path -LiteralPath $path -PathType Leaf) -or (Get-Item -LiteralPath $path).Length -eq 0
    })
    if (-not $Force -and $missingRuntime.Count -eq 0) {
        Write-Host "[skip] FunASR runtime v0.2.1 is already present."
    }
    else {
        if (-not (Test-Path -LiteralPath $runtimeDirectory -PathType Container)) {
            New-Item -ItemType Directory -Path $runtimeDirectory -Force | Out-Null
        }
        $archive = Join-Path $runtimeDirectory "runtime.zip"
        $runtimeUri = "https://github.com/modelscope/FunASR/releases/download/runtime-llamacpp-v0.2.1/funasr-llamacpp-windows-x64.zip"
        $null = Save-FileWithResume -Uri $runtimeUri -DestinationPath $archive -ExpectedLength 4958452L -ExpectedSha256 "b8f2b8f241b57921d82d64068d9b5695629779f3db5f3205a730cb3810232bb4" -Force:$Force
        $staging = Join-Path $runtimeDirectory (".extract-" + [Guid]::NewGuid().ToString("N"))
        try {
            New-Item -ItemType Directory -Path $staging | Out-Null
            Expand-Archive -LiteralPath $archive -DestinationPath $staging
            $cli = @(Get-ChildItem -LiteralPath $staging -Filter "llama-funasr-cli.exe" -File -Recurse)
            if ($cli.Count -ne 1) {
                throw "The verified runtime archive does not contain exactly one llama-funasr-cli.exe."
            }
            $packageRoot = $cli[0].Directory.FullName
            Copy-Item -Path (Join-Path $packageRoot "*") -Destination $runtimeDirectory -Recurse -Force
            $stillMissing = @($runtimeFiles | Where-Object {
                $path = Join-Path $runtimeDirectory $_
                -not (Test-Path -LiteralPath $path -PathType Leaf) -or (Get-Item -LiteralPath $path).Length -eq 0
            })
            if ($stillMissing.Count -gt 0) {
                throw "Runtime extraction is incomplete: $($stillMissing -join ', ')"
            }
            Write-Host "[ok] FunASR runtime v0.2.1 extracted to $runtimeDirectory"
        }
        finally {
            if (Test-Path -LiteralPath $staging) {
                Remove-Item -LiteralPath $staging -Recurse -Force
            }
        }
    }
}
