[CmdletBinding()]
param(
    [string]$PythonPath,
    [string]$NodePath,
    [string]$VenvPath = ".venv",
    [string]$PortablePythonArchive,
    [string]$GetPipPath,
    [switch]$IncludeDev,
    [switch]$SkipFrontend,
    [switch]$SkipLocalAsr,
    [switch]$SkipFFmpeg,
    [switch]$SkipLoginBrowser,
    [switch]$NoStart
)
$ErrorActionPreference = "Stop"
Set-StrictMode -Version 2.0
$projectRoot = $PSScriptRoot
. (Join-Path $PSScriptRoot "scripts/Deployment.Common.ps1")
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"

function Get-PythonInfo {
    param(
        [Parameter(Mandatory = $true)][string]$Executable,
        [string[]]$Arguments = @()
    )
    try {
        $output = & $Executable @Arguments -c "import sys; print('.'.join(map(str, sys.version_info[:3])))" 2>$null
        if ($LASTEXITCODE -ne 0) {
            return $null
        }
        $version = [Version](($output | Select-Object -Last 1).ToString().Trim())
        if ($version -lt [Version]"3.11") {
            return $null
        }
        return [PSCustomObject]@{
            Executable = (Resolve-Path -LiteralPath $Executable).Path
            Arguments = $Arguments
            Version = $version
            Portable = $false
        }
    }
    catch {
        return $null
    }
}

function Find-Python {
    if ($PythonPath) {
        $command = Get-Command $PythonPath -CommandType Application -ErrorAction SilentlyContinue
        if ($null -eq $command) {
            throw "Python executable not found: $PythonPath"
        }
        $info = Get-PythonInfo -Executable $command.Source
        if ($null -eq $info) {
            throw "The selected Python is unusable or older than 3.11: $($command.Source)"
        }
        return $info
    }
    $candidates = @(
        @{ Name = "python.exe"; Arguments = @() },
        @{ Name = "python3.exe"; Arguments = @() },
        @{ Name = "py.exe"; Arguments = @("-3") },
        @{ Name = "py.exe"; Arguments = @("-3.11") }
    )
    foreach ($candidate in $candidates) {
        $command = Get-Command $candidate.Name -CommandType Application -ErrorAction SilentlyContinue
        if ($null -ne $command) {
            $info = Get-PythonInfo -Executable $command.Source -Arguments $candidate.Arguments
            if ($null -ne $info) {
                return $info
            }
        }
    }
    $portableExecutable = Join-Path $projectRoot "tools/python/python.exe"
    if (Test-Path -LiteralPath $portableExecutable -PathType Leaf) {
        $info = Get-PythonInfo -Executable $portableExecutable
        if ($null -ne $info) {
            $info.Portable = $true
            return $info
        }
    }
    return $null
}

function Enable-EmbeddedPythonSite {
    param([Parameter(Mandatory = $true)][string]$PortableRoot)
    $pathFiles = @(Get-ChildItem -LiteralPath $PortableRoot -Filter "python*._pth" -File)
    foreach ($pathFile in $pathFiles) {
        $lines = [IO.File]::ReadAllLines($pathFile.FullName)
        for ($index = 0; $index -lt $lines.Length; $index++) {
            if ($lines[$index] -match "^#\s*import site\s*$") {
                $lines[$index] = "import site"
            }
        }
        [IO.File]::WriteAllLines($pathFile.FullName, $lines, [Text.Encoding]::ASCII)
    }
}

function Resolve-GetPip {
    if ($script:GetPipPath) {
        if (-not (Test-Path -LiteralPath $script:GetPipPath -PathType Leaf)) {
            throw "The selected get-pip.py was not found: $script:GetPipPath"
        }
    }
    else {
        $workspaceTools = Join-Path (Split-Path $projectRoot -Parent) ".tools"
        $candidate = Join-Path $workspaceTools "get-pip.py"
        if (Test-Path -LiteralPath $candidate -PathType Leaf) {
            $script:GetPipPath = $candidate
        }
    }
    if (-not $script:GetPipPath) {
        throw "A portable Python runtime needs get-pip.py. Pass -GetPipPath <path>; download it from https://bootstrap.pypa.io/get-pip.py."
    }
    $script:GetPipPath = (Resolve-Path -LiteralPath $script:GetPipPath).Path
    return $script:GetPipPath
}

function Install-PortablePython {
    $workspaceTools = Join-Path (Split-Path $projectRoot -Parent) ".tools"
    if (-not $PortablePythonArchive) {
        $candidate = Join-Path $workspaceTools "python-npmmirror.zip"
        if (Test-Path -LiteralPath $candidate -PathType Leaf) {
            $PortablePythonArchive = $candidate
        }
    }
    if (-not $PortablePythonArchive -or -not (Test-Path -LiteralPath $PortablePythonArchive -PathType Leaf)) {
        throw @"
Python 3.11+ was not found. Install Python 3.12, then rerun this script:
  winget install --exact --id Python.Python.3.12 --scope user
Alternatively pass -PortablePythonArchive <python-3.11+-embed-amd64.zip> -GetPipPath <get-pip.py>.
The official downloads are https://www.python.org/downloads/windows/ and https://bootstrap.pypa.io/get-pip.py.
"@
    }
    $null = Resolve-GetPip
    $portableRoot = Join-Path $projectRoot "tools/python"
    $portableExecutable = Join-Path $portableRoot "python.exe"
    if (-not (Test-Path -LiteralPath $portableExecutable -PathType Leaf)) {
        if (Test-Path -LiteralPath $portableRoot) {
            throw "Portable Python directory exists but is incomplete: $portableRoot. Back it up and remove it before retrying."
        }
        $toolsRoot = Join-Path $projectRoot "tools"
        New-Item -ItemType Directory -Path $toolsRoot -Force | Out-Null
        $staging = Join-Path $toolsRoot (".python-" + [Guid]::NewGuid().ToString("N"))
        try {
            New-Item -ItemType Directory -Path $staging | Out-Null
            Expand-Archive -LiteralPath $PortablePythonArchive -DestinationPath $staging
            $executables = @(Get-ChildItem -LiteralPath $staging -Filter "python.exe" -File -Recurse)
            if ($executables.Count -ne 1) {
                throw "The portable Python archive must contain exactly one python.exe."
            }
            $packageRoot = $executables[0].Directory.FullName
            New-Item -ItemType Directory -Path $portableRoot | Out-Null
            Copy-Item -Path (Join-Path $packageRoot "*") -Destination $portableRoot -Recurse -Force
        }
        finally {
            if (Test-Path -LiteralPath $staging) {
                Remove-Item -LiteralPath $staging -Recurse -Force
            }
        }
    }
    Enable-EmbeddedPythonSite -PortableRoot $portableRoot
    $info = Get-PythonInfo -Executable $portableExecutable
    if ($null -eq $info) {
        throw "The portable archive does not provide a working Python 3.11+ runtime."
    }
    $info.Portable = $true
    return $info
}

function Initialize-VirtualEnvironment {
    param([Parameter(Mandatory = $true)][PSCustomObject]$Python)
    $venvDirectory = Resolve-ProjectPath -ProjectRoot $projectRoot -Path $VenvPath
    $venvPython = Join-Path $venvDirectory "Scripts/python.exe"
    if (Test-Path -LiteralPath $venvPython -PathType Leaf) {
        $venvInfo = Get-PythonInfo -Executable $venvPython
        if ($null -eq $venvInfo) {
            throw "The existing virtual environment is broken or older than Python 3.11: $venvDirectory"
        }
        Write-Host "[skip] Using virtual environment Python $($venvInfo.Version) at $venvDirectory"
        return $venvInfo.Executable
    }
    if (Test-Path -LiteralPath $venvDirectory) {
        throw "Virtual environment path exists but has no Scripts/python.exe: $venvDirectory. Back it up and remove it before retrying."
    }
    Write-Host "[setup] Creating virtual environment at $venvDirectory"
    if ($Python.Portable) {
        & $Python.Executable @($Python.Arguments) -m pip --version | Out-Null
        if ($LASTEXITCODE -ne 0) {
            $getPip = Resolve-GetPip
            & $Python.Executable @($Python.Arguments) $getPip --no-cache-dir | Out-Host
            if ($LASTEXITCODE -ne 0) {
                throw "get-pip.py failed for the portable Python runtime."
            }
            & $Python.Executable @($Python.Arguments) -m pip --version | Out-Null
            if ($LASTEXITCODE -ne 0) {
                throw "get-pip.py completed but pip is still unavailable in the portable Python runtime."
            }
        }
        & $Python.Executable @($Python.Arguments) -m pip install --no-cache-dir --disable-pip-version-check "virtualenv>=20.26,<21" | Out-Host
        if ($LASTEXITCODE -ne 0) {
            throw "Could not install virtualenv for the portable Python runtime."
        }
        & $Python.Executable @($Python.Arguments) -m virtualenv --no-seed $venvDirectory | Out-Host
    }
    else {
        & $Python.Executable @($Python.Arguments) -m venv $venvDirectory | Out-Host
    }
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $venvPython -PathType Leaf)) {
        throw "Virtual environment creation failed."
    }
    $venvInfo = Get-PythonInfo -Executable $venvPython
    if ($null -eq $venvInfo) {
        throw "The new virtual environment is not a working Python 3.11+ environment."
    }
    & $venvPython -m pip --version | Out-Null
    if ($LASTEXITCODE -ne 0) {
        $getPip = Resolve-GetPip
        & $venvPython $getPip --no-cache-dir | Out-Host
        if ($LASTEXITCODE -ne 0) {
            throw "pip installation failed in the new virtual environment."
        }
        & $venvPython -m pip --version | Out-Null
        if ($LASTEXITCODE -ne 0) {
            throw "get-pip.py completed but pip is still unavailable in the new virtual environment."
        }
    }
    return $venvInfo.Executable
}

function Find-Node {
    if (-not $SkipFrontend) {
        $nodeCommand = if ($NodePath) {
            Get-Command $NodePath -CommandType Application -ErrorAction SilentlyContinue
        }
        else {
            Get-Command node.exe -CommandType Application -ErrorAction SilentlyContinue
        }
        if ($null -eq $nodeCommand) {
            throw @"
Node.js 20.19+ and npm were not found. Install Node.js LTS, then rerun this script:
  winget install --exact --id OpenJS.NodeJS.LTS --scope user
Or pass -NodePath <path-to-node.exe>. Use -SkipFrontend only when web/dist is already built.
"@
        }
        $nodeVersionText = (& $nodeCommand.Source --version | Select-Object -Last 1).ToString().Trim().TrimStart("v")
        $nodeVersion = [Version]$nodeVersionText
        if ($nodeVersion -lt [Version]"20.19") {
            throw "Node.js 20.19+ is required by Vite 7; found $nodeVersion. Install current Node.js LTS or pass -NodePath."
        }
        $npmSibling = Join-Path (Split-Path $nodeCommand.Source -Parent) "npm.cmd"
        $npmCommand = $null
        if (Test-Path -LiteralPath $npmSibling -PathType Leaf) {
            $npmCommand = Get-Command $npmSibling -CommandType Application -ErrorAction SilentlyContinue
        }
        else {
            $npmCommand = Get-Command npm.cmd -CommandType Application -ErrorAction SilentlyContinue
        }
        if ($null -eq $npmCommand) {
            $npmCommand = Get-Command npm -CommandType Application -ErrorAction SilentlyContinue
        }
        if ($null -eq $npmCommand) {
            throw "npm was not found next to Node.js. Reinstall Node.js LTS with npm."
        }
        return [PSCustomObject]@{ Node = $nodeCommand.Source; Npm = $npmCommand.Source; Version = $nodeVersion }
    }
    return $null
}

Push-Location $projectRoot
try {
    $python = Find-Python
    if ($null -eq $python) {
        $python = Install-PortablePython
    }
    Write-Host "[setup] Python $($python.Version): $($python.Executable)"
    $node = Find-Node
    if ($null -ne $node) {
        Write-Host "[setup] Node.js $($node.Version): $($node.Node)"
    }

    $environmentFile = Join-Path $projectRoot ".env"
    if (-not (Test-Path -LiteralPath $environmentFile -PathType Leaf)) {
        Copy-Item -LiteralPath (Join-Path $projectRoot ".env.example") -Destination $environmentFile
        Write-Host "[setup] Created .env from .env.example. No credentials were added."
    }
    else {
        Write-Host "[skip] Keeping existing .env"
    }

    $venvPython = Initialize-VirtualEnvironment -Python $python
    & $venvPython -m pip install --no-cache-dir --disable-pip-version-check -r (Join-Path $projectRoot "scripts/requirements-windows.txt")
    if ($LASTEXITCODE -ne 0) {
        throw "Python dependency installation failed. Check the package index/network error above and rerun setup.ps1."
    }
    if ($IncludeDev) {
        & $venvPython -m pip install --no-cache-dir --disable-pip-version-check -r (Join-Path $projectRoot "requirements-dev.txt")
        if ($LASTEXITCODE -ne 0) {
            throw "Python development dependency installation failed."
        }
    }
    if (-not $SkipLoginBrowser) {
        & (Join-Path $projectRoot "scripts/Install-LoginBrowser.ps1") -VenvPath $VenvPath
        if ($LASTEXITCODE -ne 0) {
            throw "Login browser installation failed."
        }
    }

    if (-not $SkipFrontend) {
        $webRoot = Join-Path $projectRoot "web"
        $nodeModules = Join-Path $webRoot "node_modules"
        if (Test-Path -LiteralPath $nodeModules -PathType Container) {
            Write-Host "[setup] Checking existing frontend dependencies without replacing them"
            & $node.Npm ls --depth=0 --prefix $webRoot | Out-Host
            if ($LASTEXITCODE -ne 0) {
                throw "Existing web/node_modules is incomplete or inconsistent. Back it up before reinstalling; setup.ps1 will not overwrite it automatically."
            }
            Write-Host "[skip] Reusing existing web/node_modules"
        }
        else {
            Write-Host "[setup] Installing locked frontend dependencies"
            & $node.Npm ci --prefix $webRoot
            if ($LASTEXITCODE -ne 0) {
                throw "npm ci failed. Check the registry/network error above and rerun setup.ps1."
            }
        }
        Write-Host "[setup] Building frontend"
        & $node.Npm run build --prefix (Join-Path $projectRoot "web")
        if ($LASTEXITCODE -ne 0) {
            throw "Frontend typecheck/build failed."
        }
    }

    if (-not $SkipLocalAsr) {
        & (Join-Path $projectRoot "scripts/Install-LocalASR.ps1")
        if ($LASTEXITCODE -ne 0) {
            throw "Local ASR installation failed."
        }
    }
    if (-not $SkipFFmpeg) {
        $ffmpeg = Resolve-FFmpegExecutable -ProjectRoot $projectRoot
        if (-not $ffmpeg) {
            & (Join-Path $projectRoot "scripts/Install-FFmpeg.ps1")
            if ($LASTEXITCODE -ne 0) {
                throw "FFmpeg installation failed."
            }
        }
        else {
            Write-Host "[skip] FFmpeg is available at $ffmpeg"
        }
    }

    Write-Host "[setup] Applying database migrations without deleting existing data"
    & $venvPython -c "from main import prepare_database; from src.config import get_settings; prepare_database(get_settings()); print('Database is ready.')"
    if ($LASTEXITCODE -ne 0) {
        throw "Database initialization failed. Check DATABASE_URL and directory permissions in .env."
    }

    if ($NoStart) {
        Write-Host "[done] Setup complete. Start with: powershell -ExecutionPolicy Bypass -File .\start.ps1"
    }
    else {
        & (Join-Path $projectRoot "start.ps1") -VenvPath $VenvPath
    }
}
finally {
    Pop-Location
}
