[CmdletBinding()]
param([switch]$LoopbackOnly, [switch]$RotateToken)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version 2.0
$projectRoot = Split-Path $PSScriptRoot -Parent
$environmentFile = Join-Path $projectRoot ".env"
if (-not (Test-Path -LiteralPath $environmentFile -PathType Leaf)) {
    Copy-Item -LiteralPath (Join-Path $projectRoot ".env.example") -Destination $environmentFile
}

$lines = [Collections.Generic.List[string]][IO.File]::ReadAllLines($environmentFile)
$token = ""
foreach ($line in $lines) {
    if ($line -match "^MOBILE_ACCESS_TOKEN=(.+)$") {
        $token = $Matches[1].Trim()
    }
}
if ($RotateToken -or $token.Length -lt 32) {
    $bytes = New-Object byte[] 32
    $random = [Security.Cryptography.RandomNumberGenerator]::Create()
    try {
        $random.GetBytes($bytes)
    }
    finally {
        $random.Dispose()
    }
    $token = [Convert]::ToBase64String($bytes).TrimEnd("=").Replace("+", "-").Replace("/", "_")
}
function Set-Setting([string]$Name, [string]$Value) {
    for ($index = 0; $index -lt $lines.Count; $index++) {
        if ($lines[$index] -match "^$([regex]::Escape($Name))=") {
            $lines[$index] = "$Name=$Value"
            return
        }
    }
    $lines.Add("$Name=$Value")
}

Set-Setting "MOBILE_ACCESS_TOKEN" $token
Set-Setting "HOST" $(if ($LoopbackOnly) { "127.0.0.1" } else { "0.0.0.0" })
[IO.File]::WriteAllLines($environmentFile, $lines, [Text.UTF8Encoding]::new($false))

Write-Host "[done] Mobile access configured in .env. Existing API keys were not changed."
Write-Host "[restart] Restart start.ps1 before connecting Android."
Write-Host "[token] $token"
if (-not $LoopbackOnly) {
    Write-Host "[network] Use one of these computer addresses on the same network:"
    Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
        Where-Object { $_.IPAddress -notin @("127.0.0.1", "169.254.0.0") -and $_.PrefixOrigin -ne "WellKnown" } |
        ForEach-Object { Write-Host "  http://$($_.IPAddress):8765" }
}
