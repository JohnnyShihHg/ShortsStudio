# P0-01: Idempotent dev environment setup for Shorts Studio (Windows PowerShell 5.1).
# Pure ASCII script to avoid PS 5.1 UTF-8 encoding issues.

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$VendorDir = Join-Path $RepoRoot "vendor"
$UvDir = Join-Path $VendorDir "uv"
$UvExe = Join-Path $UvDir "uv.exe"
$PnpmDir = Join-Path $VendorDir "pnpm"
$PnpmExe = Join-Path $PnpmDir "pnpm.exe"
$FfmpegDir = Join-Path $VendorDir "ffmpeg"
$FfmpegExe = Join-Path $FfmpegDir "ffmpeg.exe"
$FfprobeExe = Join-Path $FfmpegDir "ffprobe.exe"
$TmpDir = Join-Path $env:TEMP "shorts-studio-setup"

New-Item -ItemType Directory -Force -Path $VendorDir, $UvDir, $PnpmDir, $FfmpegDir, $TmpDir | Out-Null

function Download-File {
    param(
        [Parameter(Mandatory = $true)][string]$Url,
        [Parameter(Mandatory = $true)][string]$OutFile
    )
    Write-Host "[setup] Downloading $Url"
    $curl = Get-Command "curl.exe" -ErrorAction SilentlyContinue
    if ($curl) {
        & $curl.Source -L --fail --silent --show-error -o $OutFile $Url
        if ($LASTEXITCODE -ne 0) {
            throw "curl.exe failed downloading $Url (exit $LASTEXITCODE)"
        }
    } else {
        Invoke-WebRequest -Uri $Url -OutFile $OutFile -UseBasicParsing
    }
}

# 1. Install uv into vendor/uv/uv.exe (and copy to ~/.local/bin/uv.exe)
if (-not (Test-Path $UvExe)) {
    $uvZip = Join-Path $TmpDir "uv.zip"
    $uvExtract = Join-Path $TmpDir "uv_extract"
    if (Test-Path $uvExtract) { Remove-Item -Recurse -Force $uvExtract }
    Download-File -Url "https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-pc-windows-msvc.zip" -OutFile $uvZip
    Expand-Archive -Path $uvZip -DestinationPath $uvExtract -Force
    $foundUv = Get-ChildItem -Path $uvExtract -Filter "uv.exe" -Recurse | Select-Object -First 1
    if (-not $foundUv) { throw "uv.exe not found inside downloaded archive" }
    Copy-Item -Path $foundUv.FullName -Destination $UvExe -Force
    $foundUvx = Get-ChildItem -Path $uvExtract -Filter "uvx.exe" -Recurse | Select-Object -First 1
    if ($foundUvx) { Copy-Item -Path $foundUvx.FullName -Destination (Join-Path $UvDir "uvx.exe") -Force }
} else {
    Write-Host "[setup] uv already present: $UvExe"
}

$LocalBin = Join-Path $env:USERPROFILE ".local\bin"
New-Item -ItemType Directory -Force -Path $LocalBin | Out-Null
$LocalUvExe = Join-Path $LocalBin "uv.exe"
if (-not (Test-Path $LocalUvExe)) {
    Copy-Item -Path $UvExe -Destination $LocalUvExe -Force
}
$userPath = [Environment]::GetEnvironmentVariable("Path", "User")
if (-not $userPath) { $userPath = "" }
if ($userPath -notlike "*$LocalBin*") {
    $newUserPath = if ($userPath.Trim().Length -gt 0) { "$userPath;$LocalBin" } else { $LocalBin }
    [Environment]::SetEnvironmentVariable("Path", $newUserPath, "User")
    Write-Host "[setup] Added $LocalBin to user PATH"
}

# 2. Install standalone pnpm.exe into vendor/pnpm/pnpm.exe
if (-not (Test-Path $PnpmExe)) {
    $pnpmZip = Join-Path $TmpDir "pnpm.zip"
    $pnpmExtract = Join-Path $TmpDir "pnpm_extract"
    if (Test-Path $pnpmExtract) { Remove-Item -Recurse -Force $pnpmExtract }
    Download-File -Url "https://github.com/pnpm/pnpm/releases/latest/download/pnpm-win32-x64.zip" -OutFile $pnpmZip
    Expand-Archive -Path $pnpmZip -DestinationPath $pnpmExtract -Force
    $foundPnpm = Get-ChildItem -Path $pnpmExtract -Filter "pnpm.exe" -Recurse | Select-Object -First 1
    if (-not $foundPnpm) { throw "pnpm.exe not found inside downloaded archive" }
    Copy-Item -Path $foundPnpm.FullName -Destination $PnpmExe -Force
} else {
    Write-Host "[setup] pnpm already present: $PnpmExe"
}

# 3. Download ffmpeg/ffprobe GPL win64 build into vendor/ffmpeg/
if ((-not (Test-Path $FfmpegExe)) -or (-not (Test-Path $FfprobeExe))) {
    $ffZip = Join-Path $TmpDir "ffmpeg.zip"
    $ffExtract = Join-Path $TmpDir "ffmpeg_extract"
    if (Test-Path $ffExtract) { Remove-Item -Recurse -Force $ffExtract }
    Download-File -Url "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip" -OutFile $ffZip
    Expand-Archive -Path $ffZip -DestinationPath $ffExtract -Force
    $foundFfmpeg = Get-ChildItem -Path $ffExtract -Filter "ffmpeg.exe" -Recurse | Select-Object -First 1
    $foundFfprobe = Get-ChildItem -Path $ffExtract -Filter "ffprobe.exe" -Recurse | Select-Object -First 1
    if ((-not $foundFfmpeg) -or (-not $foundFfprobe)) {
        throw "ffmpeg.exe or ffprobe.exe not found inside downloaded archive"
    }
    Copy-Item -Path $foundFfmpeg.FullName -Destination $FfmpegExe -Force
    Copy-Item -Path $foundFfprobe.FullName -Destination $FfprobeExe -Force
} else {
    Write-Host "[setup] ffmpeg and ffprobe already present: $FfmpegDir"
}

# 4. Sync Python engine with managed standalone CPython 3.11 (ignore broken PATH python)
Write-Host "[setup] Running uv sync for engine/"
& $UvExe sync --directory (Join-Path $RepoRoot "engine") --python 3.11 --python-preference managed
if ($LASTEXITCODE -ne 0) {
    throw "uv sync failed with exit code $LASTEXITCODE"
}

# 5. Install UI dependencies with standalone pnpm.exe
Write-Host "[setup] Running pnpm install for ui/"
& $PnpmExe --dir (Join-Path $RepoRoot "ui") install
if ($LASTEXITCODE -ne 0) {
    throw "pnpm install failed with exit code $LASTEXITCODE"
}

# Clean temp download cache
if (Test-Path $TmpDir) {
    Remove-Item -Recurse -Force $TmpDir -ErrorAction SilentlyContinue
}

# 6. Print versions
Write-Host "[setup] Installed tool versions:"
Write-Host ("  uv     : " + (& $UvExe --version))
Write-Host ("  pnpm   : " + (& $PnpmExe --version))
$ffVer = (& $FfmpegExe -version)[0]
$fpVer = (& $FfprobeExe -version)[0]
Write-Host ("  ffmpeg : " + $ffVer)
Write-Host ("  ffprobe: " + $fpVer)
Write-Host ("  engine : " + (& $UvExe --directory (Join-Path $RepoRoot "engine") run --no-sync shorts-studio-engine --version))
Write-Host "[setup] Done."
