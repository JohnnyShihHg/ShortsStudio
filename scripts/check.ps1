# P0-01: Run all quality checks for engine, UI, and bundled ffmpeg (Windows PowerShell 5.1).
# Pure ASCII script to avoid PS 5.1 UTF-8 encoding issues.

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$EngineDir = Join-Path $RepoRoot "engine"
$UiDir = Join-Path $RepoRoot "ui"

function Resolve-Tool {
    param(
        [Parameter(Mandatory = $true)][string[]]$Candidates,
        [Parameter(Mandatory = $true)][string]$CommandName
    )
    foreach ($candidate in $Candidates) {
        if (Test-Path $candidate) {
            return $candidate
        }
    }
    $cmd = Get-Command $CommandName -ErrorAction SilentlyContinue
    if ($cmd) {
        return $cmd.Source
    }
    throw "$CommandName not found. Run scripts\setup-dev.ps1 first."
}

function Invoke-Step {
    param(
        [Parameter(Mandatory = $true)][string]$Label,
        [Parameter(Mandatory = $true)][scriptblock]$Action
    )
    Write-Host "[check] $Label"
    & $Action
    if ($LASTEXITCODE -ne 0) {
        throw "Check failed: $Label (exit code $LASTEXITCODE)"
    }
}

$UvExe = Resolve-Tool -Candidates @(
    (Join-Path $RepoRoot "vendor\uv\uv.exe"),
    (Join-Path $env:USERPROFILE ".local\bin\uv.exe")
) -CommandName "uv"

$PnpmExe = Resolve-Tool -Candidates @(
    (Join-Path $RepoRoot "vendor\pnpm\pnpm.exe")
) -CommandName "pnpm"

$FfmpegExe = Join-Path $RepoRoot "vendor\ffmpeg\ffmpeg.exe"
$FfprobeExe = Join-Path $RepoRoot "vendor\ffmpeg\ffprobe.exe"
if (-not (Test-Path $FfmpegExe)) {
    throw "vendor\ffmpeg\ffmpeg.exe not found. Run scripts\setup-dev.ps1 first."
}
if (-not (Test-Path $FfprobeExe)) {
    throw "vendor\ffmpeg\ffprobe.exe not found. Run scripts\setup-dev.ps1 first."
}

Invoke-Step "engine CLI --version" {
    & $UvExe --directory $EngineDir run --no-sync shorts-studio-engine --version
}

Invoke-Step "ruff check" {
    & $UvExe --directory $EngineDir run --no-sync ruff check shorts_studio tests
}

Invoke-Step "ruff format --check" {
    & $UvExe --directory $EngineDir run --no-sync ruff format --check shorts_studio tests
}

Invoke-Step "pyright" {
    & $UvExe --directory $EngineDir run --no-sync pyright
}

Invoke-Step "pytest" {
    & $UvExe --directory $EngineDir run --no-sync pytest
}

Invoke-Step "ui typecheck" {
    & $PnpmExe --dir $UiDir run typecheck
}

Invoke-Step "ui build" {
    & $PnpmExe --dir $UiDir run build
}

Invoke-Step "vendor ffmpeg -version" {
    $out = & $FfmpegExe -version
    if ($LASTEXITCODE -ne 0) { return }
    Write-Host ($out[0])
}

Invoke-Step "vendor ffprobe -version" {
    $out = & $FfprobeExe -version
    if ($LASTEXITCODE -ne 0) { return }
    Write-Host ($out[0])
}

Write-Host "[check] All checks passed."
