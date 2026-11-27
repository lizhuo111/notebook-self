[CmdletBinding()]
param([string]$DriveLetter = "N:", [switch]$RerunTasks)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version 2.0
$projectRoot = Split-Path $PSScriptRoot -Parent
$buildRoot = $projectRoot
$mapped = $false

if ($projectRoot -notmatch '^[\x20-\x7E]+$') {
    if (Get-PSDrive -Name $DriveLetter.TrimEnd(':') -ErrorAction SilentlyContinue) {
        throw "Drive $DriveLetter is already in use. Pass -DriveLetter with an unused letter."
    }
    & subst $DriveLetter $projectRoot
    if ($LASTEXITCODE -ne 0) {
        throw "Could not create an ASCII build drive"
    }
    $mapped = $true
    $buildRoot = $DriveLetter
}

$env:JAVA_HOME = Join-Path $buildRoot "tools/jdk"
$env:ANDROID_HOME = Join-Path $buildRoot "tools/android-sdk"
$env:ANDROID_SDK_ROOT = $env:ANDROID_HOME
$env:GRADLE_USER_HOME = Join-Path $buildRoot "tools/gradle-home"
$env:GRADLE_OPTS = "-Dorg.gradle.daemon=false"
$applicationExitCode = 1

Push-Location (Join-Path $buildRoot "web/android")
try {
    $gradleArguments = @("testDebugUnitTest", "lintDebug")
    if ($RerunTasks) {
        $gradleArguments += "--rerun-tasks"
    }
    & (Join-Path $buildRoot "web/android/gradlew.bat") @gradleArguments
    $applicationExitCode = $LASTEXITCODE
}
finally {
    Pop-Location
    if ($mapped) {
        & subst $DriveLetter /D | Out-Null
    }
}
exit $applicationExitCode
