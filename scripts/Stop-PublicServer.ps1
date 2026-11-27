[CmdletBinding()]
$ErrorActionPreference = "Stop"
Set-StrictMode -Version 2.0
$projectRoot = Split-Path $PSScriptRoot -Parent
$processFile = Join-Path $projectRoot "data/public-access/process.json"
if (-not (Test-Path -LiteralPath $processFile -PathType Leaf)) {
    Write-Host "No public server process record was found."
    exit 0
}
$record = Get-Content -LiteralPath $processFile -Raw | ConvertFrom-Json
foreach ($name in @("backend_pid", "tunnel_pid")) {
    $processId = $record.$name
    if ($null -eq $processId) {
        continue
    }
    $process = Get-Process -Id $processId -ErrorAction SilentlyContinue
    if ($null -ne $process -and $process.Path -like "$projectRoot*") {
        Stop-Process -Id $processId -Force
        Write-Host "Stopped $name ($processId)"
    }
}
Remove-Item -LiteralPath $processFile -Force
