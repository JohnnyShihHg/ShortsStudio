param(
    [string]$OutDir = "",
    [string]$ExeName = "ShortsStudio.exe"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$DesktopDir = $PSScriptRoot
if ([string]::IsNullOrWhiteSpace($OutDir)) {
    $OutDir = Join-Path $DesktopDir "out"
}

$CscCandidates = @(
    "C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe",
    "C:\Windows\Microsoft.NET\Framework\v4.0.30319\csc.exe"
)

$CscExe = $null
foreach ($c in $CscCandidates) {
    if (Test-Path $c) {
        $CscExe = $c
        break
    }
}

if (-not $CscExe) {
    throw "Could not find .NET Framework 4 csc.exe"
}

New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$SourceFile = Join-Path $DesktopDir "ShortsStudioLauncher.cs"
$TargetExe = Join-Path $OutDir $ExeName
$IconFile = Join-Path $DesktopDir "ShortsStudio.ico"

$cscArgs = @(
    "/nologo",
    "/target:winexe",
    "/optimize+",
    "/platform:anycpu",
    "/warn:4",
    "/warnaserror+",
    "/r:System.dll",
    "/r:System.Web.Extensions.dll",
    "/r:System.Windows.Forms.dll",
    "/out:$TargetExe"
)

if (Test-Path $IconFile) {
    $cscArgs += "/win32icon:$IconFile"
}

$cscArgs += $SourceFile

Write-Host "[desktop] Compiling $SourceFile -> $TargetExe"
& $CscExe @cscArgs
if ($LASTEXITCODE -ne 0) {
    throw "csc.exe failed with exit code $LASTEXITCODE"
}

Write-Host "[desktop] Built $TargetExe"
