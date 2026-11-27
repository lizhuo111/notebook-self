[CmdletBinding()]
param([switch]$SkipSdkPackages)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version 2.0
$projectRoot = Split-Path $PSScriptRoot -Parent
$toolsRoot = Join-Path $projectRoot "tools"
$downloadRoot = Join-Path $toolsRoot "downloads"
$jdkRoot = Join-Path $toolsRoot "jdk"
$androidRoot = Join-Path $toolsRoot "android-sdk"
$null = New-Item -ItemType Directory -Path $downloadRoot -Force

function Save-Download([string]$Uri, [string]$Destination) {
    Write-Host "[download] $Uri"
    & curl.exe -fL --connect-timeout 30 --retry 2 $Uri -o $Destination
    if ($LASTEXITCODE -ne 0) {
        throw "Download failed: $Uri"
    }
}

$jdkVersionOutput = ""
if (Test-Path -LiteralPath (Join-Path $jdkRoot "bin/java.exe") -PathType Leaf) {
    $ErrorActionPreference = "Continue"
    $jdkVersionOutput = (& (Join-Path $jdkRoot "bin/java.exe") -version 2>&1 | Out-String)
    $ErrorActionPreference = "Stop"
}
if ($jdkVersionOutput -notmatch 'version "21\.') {
    $archive = Join-Path $downloadRoot "jdk21.zip"
    Save-Download "https://mirrors.huaweicloud.com/openjdk/21.0.2/openjdk-21.0.2_windows-x64_bin.zip" $archive
    $staging = Join-Path $toolsRoot (".jdk-" + [Guid]::NewGuid().ToString("N"))
    try {
        Expand-Archive -LiteralPath $archive -DestinationPath $staging
        $javaHome = Get-ChildItem -LiteralPath $staging -Directory | Select-Object -First 1
        if ($null -eq $javaHome -or -not (Test-Path -LiteralPath (Join-Path $javaHome.FullName "bin/java.exe") -PathType Leaf)) {
            throw "The JDK archive does not contain bin/java.exe"
        }
        $null = New-Item -ItemType Directory -Path $jdkRoot -Force
        Copy-Item -Path (Join-Path $javaHome.FullName "*") -Destination $jdkRoot -Recurse -Force
    }
    finally {
        if (Test-Path -LiteralPath $staging) {
            Remove-Item -LiteralPath $staging -Recurse -Force
        }
    }
}
else {
    Write-Host "[skip] Portable JDK 21 is available"
}

$sdkManager = Join-Path $androidRoot "cmdline-tools/latest/bin/sdkmanager.bat"
if (-not (Test-Path -LiteralPath $sdkManager -PathType Leaf)) {
    $archive = Join-Path $downloadRoot "android-commandlinetools.zip"
    Save-Download "https://dl.google.com/android/repository/commandlinetools-win-13114758_latest.zip" $archive
    $staging = Join-Path $toolsRoot (".android-cli-" + [Guid]::NewGuid().ToString("N"))
    try {
        Expand-Archive -LiteralPath $archive -DestinationPath $staging
        $latest = Join-Path $androidRoot "cmdline-tools/latest"
        $null = New-Item -ItemType Directory -Path $latest -Force
        Copy-Item -Path (Join-Path $staging "cmdline-tools/*") -Destination $latest -Recurse -Force
    }
    finally {
        if (Test-Path -LiteralPath $staging) {
            Remove-Item -LiteralPath $staging -Recurse -Force
        }
    }
}
else {
    Write-Host "[skip] Android command-line tools are available"
}

$env:JAVA_HOME = $jdkRoot
$env:ANDROID_HOME = $androidRoot
$env:ANDROID_SDK_ROOT = $androidRoot
& (Join-Path $jdkRoot "bin/java.exe") -version
if ($LASTEXITCODE -ne 0) {
    throw "Portable JDK validation failed"
}

function Install-OfficialZipPackage([string]$Uri, [string]$ArchiveName, [string]$Destination, [switch]$PreserveRoot) {
    $archive = Join-Path $downloadRoot $ArchiveName
    Save-Download $Uri $archive
    $staging = Join-Path $toolsRoot (".sdk-package-" + [Guid]::NewGuid().ToString("N"))
    try {
        Expand-Archive -LiteralPath $archive -DestinationPath $staging
        $packageRoot = Get-ChildItem -LiteralPath $staging -Directory | Select-Object -First 1
        if ($null -eq $packageRoot) {
            throw "SDK package has no top-level directory: $ArchiveName"
        }
        $null = New-Item -ItemType Directory -Path $Destination -Force
        if ($PreserveRoot) {
            Copy-Item -LiteralPath $packageRoot.FullName -Destination $Destination -Recurse -Force
        }
        else {
            Copy-Item -Path (Join-Path $packageRoot.FullName "*") -Destination $Destination -Recurse -Force
        }
    }
    finally {
        if (Test-Path -LiteralPath $staging) {
            Remove-Item -LiteralPath $staging -Recurse -Force
        }
    }
}

if (-not $SkipSdkPackages) {
    1..20 | ForEach-Object { "y" } | & $sdkManager --licenses | Out-Null
    if (-not (Test-Path -LiteralPath (Join-Path $androidRoot "build-tools/36.0.0/apksigner.bat") -PathType Leaf)) {
        Install-OfficialZipPackage "https://dl.google.com/android/repository/build-tools_r36_windows.zip" "build-tools_r36_windows.zip" (Join-Path $androidRoot "build-tools/36.0.0")
    }
    if (-not (Test-Path -LiteralPath (Join-Path $androidRoot "platforms/android-36/android.jar") -PathType Leaf)) {
        Install-OfficialZipPackage "https://dl.google.com/android/repository/platform-36_r02.zip" "platform-36_r02.zip" (Join-Path $androidRoot "platforms/android-36")
    }
    if (-not (Test-Path -LiteralPath (Join-Path $androidRoot "platform-tools/adb.exe") -PathType Leaf)) {
        Install-OfficialZipPackage "https://dl.google.com/android/repository/platform-tools-latest-windows.zip" "platform-tools-windows.zip" $androidRoot -PreserveRoot
    }
}

[IO.File]::WriteAllText((Join-Path $projectRoot "web/android/local.properties"), "sdk.dir=../../tools/android-sdk`n", [Text.Encoding]::ASCII)
Write-Host "[done] Android tools are installed locally. Build with: npm --prefix web run android:build"
