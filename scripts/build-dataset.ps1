# P0-04: Read-only scanner wrapper for the colleague AI Story shared folder.
# Pure ASCII script for Windows PowerShell 5.1 compatibility.

param(
    [string]$ShareRoot = "",
    [string]$Output = "dataset\manifest.json",
    [string]$CacheDir = "dataset\cache",
    [switch]$CacheSmallFiles
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$EngineDir = Join-Path $RepoRoot "engine"
$UvExe = Join-Path $RepoRoot "vendor\uv\uv.exe"
if (-not (Test-Path $UvExe)) {
    $UvExe = Join-Path $env:USERPROFILE ".local\bin\uv.exe"
}
if (-not (Test-Path $UvExe)) {
    throw "uv.exe not found. Run scripts\setup-dev.ps1 first."
}

$ScriptPath = Join-Path $RepoRoot "scripts\build_dataset.py"
$OutputPath = Join-Path $RepoRoot $Output
$CacheDirPath = Join-Path $RepoRoot $CacheDir

$ArgsList = @(
    "--directory", $EngineDir,
    "run", "--no-sync",
    "python", $ScriptPath,
    "--output", $OutputPath,
    "--cache-dir", $CacheDirPath
)

if ($ShareRoot -ne "") {
    $ArgsList += @("--share-root", $ShareRoot)
}
if ($CacheSmallFiles) {
    $ArgsList += "--cache-small-files"
}

& $UvExe @ArgsList
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}
