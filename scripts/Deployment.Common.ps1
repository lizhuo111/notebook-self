Set-StrictMode -Version 2.0

if ([Environment]::OSVersion.Platform -eq [PlatformID]::Win32NT) {
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
}

function Resolve-ProjectPath {
    param(
        [Parameter(Mandatory = $true)][string]$ProjectRoot,
        [Parameter(Mandatory = $true)][string]$Path
    )
    if ([IO.Path]::IsPathRooted($Path)) {
        return [IO.Path]::GetFullPath($Path)
    }
    return [IO.Path]::GetFullPath((Join-Path $ProjectRoot $Path))
}

function Test-ExpectedFile {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [Parameter(Mandatory = $true)][long]$ExpectedLength,
        [Parameter(Mandatory = $true)][string]$ExpectedSha256,
        [switch]$GGUF
    )
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        return $false
    }
    $item = Get-Item -LiteralPath $Path
    if ($item.Length -ne $ExpectedLength) {
        return $false
    }
    if ($GGUF) {
        $stream = $null
        try {
            $stream = [IO.File]::Open($item.FullName, [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::ReadWrite)
            $magic = New-Object byte[] 4
            if ($stream.Read($magic, 0, 4) -ne 4 -or [Text.Encoding]::ASCII.GetString($magic) -ne "GGUF") {
                return $false
            }
        }
        catch {
            return $false
        }
        finally {
            if ($null -ne $stream) {
                $stream.Dispose()
            }
        }
    }
    try {
        return (Get-FileHash -LiteralPath $item.FullName -Algorithm SHA256).Hash -ieq $ExpectedSha256
    }
    catch {
        return $false
    }
}

function Save-FileWithResume {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory = $true)][string]$Uri,
        [Parameter(Mandatory = $true)][string]$DestinationPath,
        [Parameter(Mandatory = $true)][long]$ExpectedLength,
        [Parameter(Mandatory = $true)][string]$ExpectedSha256,
        [ValidateRange(1, 10)][int]$MaxRetries = 4,
        [ValidateRange(10, 600)][int]$TimeoutSeconds = 120,
        [switch]$GGUF,
        [switch]$Force
    )
    $uriObject = [Uri]$Uri
    if ($uriObject.Scheme -notin @("http", "https") -or $uriObject.UserInfo) {
        throw "Only HTTP(S) URLs without embedded credentials are supported."
    }
    $displayUri = $uriObject.GetLeftPart([UriPartial]::Path)
    $destination = [IO.Path]::GetFullPath($DestinationPath)
    $parent = [IO.Path]::GetDirectoryName($destination)
    $partial = "$destination.part"
    if (-not (Test-Path -LiteralPath $parent -PathType Container)) {
        New-Item -ItemType Directory -Path $parent -Force | Out-Null
    }
    if (Test-Path -LiteralPath $destination -PathType Leaf) {
        if (-not $Force -and (Test-ExpectedFile -Path $destination -ExpectedLength $ExpectedLength -ExpectedSha256 $ExpectedSha256 -GGUF:$GGUF)) {
            Write-Host "[skip] $(Split-Path $destination -Leaf) is complete and verified."
            return $destination
        }
        if (-not $Force) {
            throw "Existing file failed integrity checks: $destination. Back it up and remove it, or rerun with -Force to resume it as a partial download."
        }
        if (Test-Path -LiteralPath $partial) {
            throw "Cannot use -Force while a partial download exists: $partial. Keep or remove that partial file first."
        }
        Move-Item -LiteralPath $destination -Destination $partial
    }

    Add-Type -AssemblyName System.Net.Http
    $client = New-Object Net.Http.HttpClient
    $client.Timeout = [TimeSpan]::FromSeconds($TimeoutSeconds)
    $client.DefaultRequestHeaders.UserAgent.ParseAdd("notebook-self-setup/1.0")
    $lastError = "unknown error"
    try {
        for ($attempt = 1; $attempt -le $MaxRetries; $attempt++) {
            $request = $null
            $response = $null
            $inputStream = $null
            $outputStream = $null
            try {
                $offset = 0
                if (Test-Path -LiteralPath $partial -PathType Leaf) {
                    $offset = (Get-Item -LiteralPath $partial).Length
                }
                if ($offset -gt $ExpectedLength) {
                    Remove-Item -LiteralPath $partial -Force
                    $offset = 0
                }
                if ($offset -eq $ExpectedLength) {
                    if (Test-ExpectedFile -Path $partial -ExpectedLength $ExpectedLength -ExpectedSha256 $ExpectedSha256 -GGUF:$GGUF) {
                        Move-Item -LiteralPath $partial -Destination $destination
                        Write-Host "[ok] $(Split-Path $destination -Leaf) is complete and verified."
                        return $destination
                    }
                    Remove-Item -LiteralPath $partial -Force
                    $offset = 0
                }

                $request = New-Object Net.Http.HttpRequestMessage([Net.Http.HttpMethod]::Get, $uriObject)
                if ($offset -gt 0) {
                    $request.Headers.TryAddWithoutValidation("Range", "bytes=$offset-") | Out-Null
                    Write-Host "[resume] $(Split-Path $destination -Leaf) at $offset bytes (attempt $attempt/$MaxRetries)."
                }
                else {
                    Write-Host "[download] $displayUri (attempt $attempt/$MaxRetries)."
                }
                $response = $client.SendAsync($request, [Net.Http.HttpCompletionOption]::ResponseHeadersRead).GetAwaiter().GetResult()
                if ($offset -gt 0 -and $response.StatusCode -eq [Net.HttpStatusCode]::OK) {
                    Write-Warning "The server ignored the Range header; restarting this partial download from byte zero."
                }
                if (-not $response.IsSuccessStatusCode) {
                    throw "HTTP $([int]$response.StatusCode) $($response.ReasonPhrase)"
                }
                $append = $offset -gt 0 -and $response.StatusCode -eq [Net.HttpStatusCode]::PartialContent
                if ($offset -gt 0 -and $response.StatusCode -eq [Net.HttpStatusCode]::PartialContent) {
                    $contentRange = $response.Content.Headers.ContentRange
                    if ($null -eq $contentRange -or $contentRange.From -ne $offset) {
                        throw "The server returned an invalid Content-Range for offset $offset."
                    }
                }
                if (-not $append) {
                    $offset = 0
                }
                $remoteLength = $null
                $contentRange = $response.Content.Headers.ContentRange
                if ($null -ne $contentRange -and $contentRange.HasLength) {
                    $remoteLength = [long]$contentRange.Length
                }
                elseif ($null -ne $response.Content.Headers.ContentLength) {
                    $remoteLength = $offset + [long]$response.Content.Headers.ContentLength
                }
                if ($null -ne $remoteLength -and $remoteLength -ne $ExpectedLength) {
                    throw "Remote length $remoteLength does not match expected length $ExpectedLength. The pinned upstream file may have changed."
                }

                $mode = if ($append) { [IO.FileMode]::Append } else { [IO.FileMode]::Create }
                $outputStream = New-Object IO.FileStream($partial, $mode, [IO.FileAccess]::Write, [IO.FileShare]::None)
                $inputStream = $response.Content.ReadAsStreamAsync().GetAwaiter().GetResult()
                $buffer = New-Object byte[] (1MB)
                $progressTimer = [Diagnostics.Stopwatch]::StartNew()
                while ($true) {
                    $readTask = $inputStream.ReadAsync($buffer, 0, $buffer.Length)
                    if (-not $readTask.Wait([TimeSpan]::FromSeconds($TimeoutSeconds))) {
                        throw "No download data received within $TimeoutSeconds seconds."
                    }
                    $read = $readTask.Result
                    if ($read -le 0) {
                        break
                    }
                    $outputStream.Write($buffer, 0, $read)
                    if ($progressTimer.Elapsed.TotalSeconds -ge 2) {
                        $written = $outputStream.Length
                        $percent = [Math]::Min(100, [Math]::Floor(($written * 100.0) / $ExpectedLength))
                        Write-Progress -Activity "Downloading $(Split-Path $destination -Leaf)" -Status ("{0:N1} / {1:N1} MiB" -f ($written / 1MB), ($ExpectedLength / 1MB)) -PercentComplete $percent
                        $progressTimer.Restart()
                    }
                }
                $outputStream.Dispose()
                $outputStream = $null
                $inputStream.Dispose()
                $inputStream = $null
                $response.Dispose()
                $response = $null
                $request.Dispose()
                $request = $null
                Write-Progress -Activity "Downloading $(Split-Path $destination -Leaf)" -Completed

                if ((Get-Item -LiteralPath $partial).Length -ne $ExpectedLength) {
                    throw "The connection ended before the expected file length was received."
                }
                if (-not (Test-ExpectedFile -Path $partial -ExpectedLength $ExpectedLength -ExpectedSha256 $ExpectedSha256 -GGUF:$GGUF)) {
                    throw "SHA-256 or GGUF validation failed after download."
                }
                Move-Item -LiteralPath $partial -Destination $destination
                Write-Host "[ok] $(Split-Path $destination -Leaf) downloaded and verified."
                return $destination
            }
            catch {
                $lastError = $_.Exception.Message
                if ($attempt -lt $MaxRetries) {
                    Write-Warning "Download attempt $attempt failed: $lastError"
                    Start-Sleep -Seconds ([Math]::Min(15, [Math]::Pow(2, $attempt)))
                }
            }
            finally {
                if ($null -ne $outputStream) { $outputStream.Dispose() }
                if ($null -ne $inputStream) { $inputStream.Dispose() }
                if ($null -ne $response) { $response.Dispose() }
                if ($null -ne $request) { $request.Dispose() }
                Write-Progress -Activity "Downloading $(Split-Path $destination -Leaf)" -Completed
            }
        }
    }
    finally {
        $client.Dispose()
    }
    throw "Download failed after $MaxRetries attempts: $lastError. URL: $displayUri. Resume file: $partial"
}

function Resolve-FFmpegExecutable {
    param([Parameter(Mandatory = $true)][string]$ProjectRoot)
    $candidates = @()
    if ($env:FFMPEG_PATH) {
        $environmentPath = $env:FFMPEG_PATH
        if (Test-Path -LiteralPath $environmentPath -PathType Container) {
            $environmentPath = Join-Path $environmentPath "ffmpeg.exe"
        }
        $candidates += $environmentPath
    }
    $candidates += @(
        (Join-Path $ProjectRoot "tools/ffmpeg/ffmpeg.exe"),
        (Join-Path $ProjectRoot "data/tools/ffmpeg.exe"),
        (Join-Path $ProjectRoot "asr/tools/ffmpeg.exe"),
        (Join-Path (Split-Path $ProjectRoot -Parent) ".tools/ffmpeg/node_modules/ffmpeg-static/ffmpeg.exe")
    )
    $command = Get-Command ffmpeg.exe -CommandType Application -ErrorAction SilentlyContinue
    if ($null -ne $command) {
        $candidates += $command.Source
    }
    $seen = @{}
    foreach ($candidate in $candidates) {
        if (-not $candidate -or $seen.ContainsKey($candidate) -or -not (Test-Path -LiteralPath $candidate -PathType Leaf)) {
            continue
        }
        $seen[$candidate] = $true
        try {
            $version = & $candidate -version 2>$null | Select-Object -First 1
            if ($LASTEXITCODE -eq 0 -and $version) {
                return (Resolve-Path -LiteralPath $candidate).Path
            }
        }
        catch {
        }
    }
    return $null
}
