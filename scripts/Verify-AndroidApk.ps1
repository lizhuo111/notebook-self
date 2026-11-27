[CmdletBinding()]
param(
    [string]$ApkPath = "web/android/app/build/outputs/apk/debug/app-debug.apk",
    [string]$BuildToolsVersion = "36.0.0"
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version 2.0
$projectRoot = Split-Path $PSScriptRoot -Parent
if (-not $env:JAVA_HOME) {
    $env:JAVA_HOME = Join-Path $projectRoot "tools/jdk"
}
if (-not $env:ANDROID_HOME) {
    $env:ANDROID_HOME = Join-Path $projectRoot "tools/android-sdk"
}
if (-not $env:ANDROID_SDK_ROOT) {
    $env:ANDROID_SDK_ROOT = $env:ANDROID_HOME
}
$apk = Resolve-Path -LiteralPath (Join-Path $projectRoot $ApkPath)
$buildTools = Join-Path $projectRoot "tools/android-sdk/build-tools/$BuildToolsVersion"
$apkSigner = Join-Path $buildTools "apksigner.bat"
$apkAnalyzer = Join-Path $projectRoot "tools/android-sdk/cmdline-tools/latest/bin/apkanalyzer.bat"
if (-not (Test-Path -LiteralPath $apkSigner -PathType Leaf)) {
    throw "apksigner was not found: $apkSigner"
}
if (-not (Test-Path -LiteralPath $apkAnalyzer -PathType Leaf)) {
    throw "apkanalyzer was not found: $apkAnalyzer"
}

& $apkSigner verify --verbose $apk.Path
if ($LASTEXITCODE -ne 0) {
    throw "APK signature verification failed"
}
$applicationId = (& $apkAnalyzer manifest application-id $apk.Path).Trim()
$minSdk = (& $apkAnalyzer manifest min-sdk $apk.Path).Trim()
$targetSdk = (& $apkAnalyzer manifest target-sdk $apk.Path).Trim()
$versionName = (& $apkAnalyzer manifest version-name $apk.Path).Trim()
if ($applicationId -ne "com.lizhuo.notebookself") {
    throw "Unexpected application ID: $applicationId"
}
if ([int]$minSdk -ne 24 -or [int]$targetSdk -ne 36) {
    throw "Unexpected SDK levels: min=$minSdk target=$targetSdk"
}

Add-Type -AssemblyName System.IO.Compression.FileSystem
$archive = [IO.Compression.ZipFile]::OpenRead($apk.Path)
try {
    $names = @($archive.Entries | ForEach-Object { $_.FullName.Replace("\", "/") })
    foreach ($required in @("assets/public/index.html", "assets/capacitor.config.json", "classes.dex")) {
        if ($names -notcontains $required) {
            throw "APK is missing required content: $required"
        }
    }
    $sensitive = @($names | Where-Object { $_ -match "(^|/)(\.env|[^/]*(cookie|secret)[^/]*)$" })
    if ($sensitive.Count -gt 0) {
        throw "APK contains sensitive-looking paths: $($sensitive -join ', ')"
    }
}
finally {
    $archive.Dispose()
}

$file = Get-Item -LiteralPath $apk.Path
$hash = Get-FileHash -Algorithm SHA256 -LiteralPath $apk.Path
[PSCustomObject]@{
    ok = $true
    path = $apk.Path
    application_id = $applicationId
    version_name = $versionName
    min_sdk = [int]$minSdk
    target_sdk = [int]$targetSdk
    size_bytes = $file.Length
    sha256 = $hash.Hash.ToLowerInvariant()
} | ConvertTo-Json
