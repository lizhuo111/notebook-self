[CmdletBinding()]
param(
    [string]$DestinationPath,
    [switch]$Force
)
$ErrorActionPreference = "Stop"
Set-StrictMode -Version 2.0
$projectRoot = Split-Path $PSScriptRoot -Parent
. (Join-Path $PSScriptRoot "Deployment.Common.ps1")
if (-not $DestinationPath) {
    $DestinationPath = Join-Path $projectRoot "tools/ffmpeg/ffmpeg.exe"
}
else {
    $DestinationPath = Resolve-ProjectPath -ProjectRoot $projectRoot -Path $DestinationPath
}
$existing = Resolve-FFmpegExecutable -ProjectRoot $projectRoot
if (-not $Force -and $existing) {
    Write-Host "[skip] FFmpeg is available at $existing"
    return
}
if ((Test-Path -LiteralPath $DestinationPath -PathType Leaf) -and -not (Test-ExpectedFile -Path $DestinationPath -ExpectedLength 82797568L -ExpectedSha256 "04e1307997530f9cf2fe35cba2ca7e8875ca91da02f89d6c7243df819c94ad00") -and -not $Force) {
    throw "Existing FFmpeg failed integrity checks: $DestinationPath. Back it up and remove it, or rerun with -Force."
}
$uri = "https://github.com/eugeneware/ffmpeg-static/releases/download/b6.1.1/ffmpeg-win32-x64.gz"
$archive = "$DestinationPath.gz"
$null = Save-FileWithResume -Uri $uri -DestinationPath $archive -ExpectedLength 29581307L -ExpectedSha256 "8883a3dffbd0a16cf4ef95206ea05283f78908dbfb118f73c83f4951dcc06d77" -Force:$Force
$inflated = "$DestinationPath.inflate-$([Guid]::NewGuid().ToString('N'))"
$inputStream = $null
$gzipStream = $null
$outputStream = $null
try {
    Add-Type -AssemblyName System.IO.Compression
    $inputStream = [IO.File]::OpenRead($archive)
    $gzipStream = New-Object IO.Compression.GzipStream($inputStream, [IO.Compression.CompressionMode]::Decompress)
    $outputStream = [IO.File]::Create($inflated)
    $gzipStream.CopyTo($outputStream)
    $outputStream.Dispose()
    $outputStream = $null
    $gzipStream.Dispose()
    $gzipStream = $null
    $inputStream.Dispose()
    $inputStream = $null
    if (-not (Test-ExpectedFile -Path $inflated -ExpectedLength 82797568L -ExpectedSha256 "04e1307997530f9cf2fe35cba2ca7e8875ca91da02f89d6c7243df819c94ad00")) {
        throw "The inflated FFmpeg executable failed length or SHA-256 validation."
    }
    if (Test-Path -LiteralPath $DestinationPath -PathType Leaf) {
        Remove-Item -LiteralPath $DestinationPath -Force
    }
    Move-Item -LiteralPath $inflated -Destination $DestinationPath
}
finally {
    if ($null -ne $outputStream) { $outputStream.Dispose() }
    if ($null -ne $gzipStream) { $gzipStream.Dispose() }
    if ($null -ne $inputStream) { $inputStream.Dispose() }
    if (Test-Path -LiteralPath $inflated) {
        Remove-Item -LiteralPath $inflated -Force
    }
}
$version = & $DestinationPath -version 2>&1 | Select-Object -First 1
if ($LASTEXITCODE -ne 0 -or -not $version) {
    throw "FFmpeg was downloaded but could not be executed: $DestinationPath"
}
Write-Host "[ok] $version"
Write-Host "FFmpeg installed at $DestinationPath"
