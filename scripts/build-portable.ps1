# P1-13: Build self-contained portable Windows bundle in dist\ShortsStudio_Portable\
# Pure ASCII script for Windows PowerShell 5.1 safety.

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$EngineDir = Join-Path $RepoRoot "engine"
$UiDir = Join-Path $RepoRoot "ui"
$DesktopDir = Join-Path $RepoRoot "desktop"
$BundleDir = Join-Path $RepoRoot "dist\ShortsStudio_Portable"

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
    Write-Host "[portable] $Label"
    & $Action
    if ($LASTEXITCODE -ne 0) {
        throw "Step failed: $Label (exit code $LASTEXITCODE)"
    }
}

$UvExe = Resolve-Tool -Candidates @(
    (Join-Path $RepoRoot "vendor\uv\uv.exe"),
    (Join-Path $env:USERPROFILE ".local\bin\uv.exe")
) -CommandName "uv"

$PnpmExe = Resolve-Tool -Candidates @(
    (Join-Path $RepoRoot "vendor\pnpm\pnpm.exe")
) -CommandName "pnpm"

# 1. Build UI single-file bundle
Invoke-Step "Build UI (vite singlefile)" {
    & $PnpmExe --dir $UiDir run build
}

# 2. Build Desktop launcher
$DesktopBuildScript = Join-Path $DesktopDir "build-desktop.ps1"
$DesktopOutDir = Join-Path $DesktopDir "out"
Invoke-Step "Build Desktop launcher (ShortsStudio.exe)" {
    & powershell -ExecutionPolicy Bypass -File $DesktopBuildScript -OutDir $DesktopOutDir -ExeName "ShortsStudio.exe"
}

# 3. Clean and initialize bundle directory
if (Test-Path $BundleDir) {
    Write-Host "[portable] Cleaning existing $BundleDir"
    Remove-Item -Recurse -Force $BundleDir
}
New-Item -ItemType Directory -Force -Path $BundleDir | Out-Null

Copy-Item -Force (Join-Path $DesktopOutDir "ShortsStudio.exe") (Join-Path $BundleDir "ShortsStudio.exe")

# 4. Package engine with PyInstaller --onedir
$PyWorkRoot = Join-Path $EngineDir "build_portable"
if (Test-Path $PyWorkRoot) {
    Remove-Item -Recurse -Force $PyWorkRoot
}
$PyDistPath = Join-Path $PyWorkRoot "dist"
$PyBuildPath = Join-Path $PyWorkRoot "work"
New-Item -ItemType Directory -Force -Path $PyDistPath | Out-Null
New-Item -ItemType Directory -Force -Path $PyBuildPath | Out-Null

$Entrypoint = Join-Path $EngineDir "shorts_studio\cli.py"
$SchemasSrc = Join-Path $RepoRoot "schemas"

$PyInstallerArgs = @(
    "--directory", $EngineDir,
    "run", "--no-sync", "pyinstaller",
    "--onedir",
    "--console",
    "--noconfirm",
    "--clean",
    "--name", "shorts-studio-engine",
    "--contents-directory", "_internal",
    "--paths", $EngineDir,
    "--distpath", $PyDistPath,
    "--workpath", $PyBuildPath,
    "--specpath", $PyWorkRoot,
    "--collect-all", "sherpa_onnx",
    "--collect-all", "opencc",
    "--collect-all", "pypinyin",
    "--collect-data", "pydantic",
    "--collect-data", "jsonschema",
    "--add-data", "$SchemasSrc;schemas",
    "--hidden-import", "shorts_studio.cli",
    "--hidden-import", "shorts_studio.stages.tools",
    "--hidden-import", "shorts_studio.mcp.server",
    "--exclude-module", "torch",
    "--exclude-module", "tensorflow",
    "--exclude-module", "pytest",
    "--exclude-module", "edge_tts",
    "--exclude-module", "tkinter",
    "--exclude-module", "customtkinter",
    "--exclude-module", "pyright",
    "--exclude-module", "ruff",
    "--exclude-module", "pyinstaller",
    "--exclude-module", "PyInstaller",
    "--exclude-module", "PIL.ImageTk",
    "--exclude-module", "_tkinter",
    $Entrypoint
)

Invoke-Step "PyInstaller --onedir shorts-studio-engine" {
    & $UvExe @PyInstallerArgs
}

$BuiltEngineDir = Join-Path $PyDistPath "shorts-studio-engine"
$TargetEngineDir = Join-Path $BundleDir "engine"
New-Item -ItemType Directory -Force -Path $TargetEngineDir | Out-Null
Copy-Item -Recurse -Force (Join-Path $BuiltEngineDir "*") $TargetEngineDir

# Remove temporary PyInstaller build folder
Remove-Item -Recurse -Force $PyWorkRoot -ErrorAction SilentlyContinue

# 5. Scrub any leaked forbidden dev modules / dist-info from _internal and verify required DLLs
$InternalDir = Join-Path $TargetEngineDir "_internal"
if (-not (Test-Path $InternalDir)) {
    throw "_internal directory not created by PyInstaller: $InternalDir"
}

$ForbiddenNames = @(
    "torch",
    "tensorflow",
    "pytest",
    "edge_tts",
    "tkinter",
    "customtkinter",
    "pyright",
    "ruff",
    "pyinstaller"
)

foreach ($item in (Get-ChildItem -Force $InternalDir)) {
    $lower = $item.Name.ToLowerInvariant()
    foreach ($mod in $ForbiddenNames) {
        if (
            $lower -eq $mod -or
            $lower.StartsWith("$mod-") -or
            $lower.StartsWith("$mod`_") -or
            $lower.StartsWith("$mod.")
        ) {
            Write-Host "[portable] Removing forbidden dev artifact from _internal: $($item.Name)"
            Remove-Item -Recurse -Force $item.FullName
            break
        }
    }
}

$InternalFiles = Get-ChildItem -Recurse -File $InternalDir
$InternalNames = @{}
foreach ($f in $InternalFiles) {
    $InternalNames[$f.Name.ToLowerInvariant()] = $true
}
foreach ($reqDll in @("onnxruntime.dll", "sherpa-onnx-c-api.dll", "sherpa-onnx-cxx-api.dll")) {
    if (-not $InternalNames.ContainsKey($reqDll)) {
        throw "Required runtime DLL missing in _internal: $reqDll"
    }
}
$SherpaPyd = $InternalFiles | Where-Object { $_.Name -match "^_sherpa_onnx.*\.pyd$" }
if (-not $SherpaPyd) {
    throw "_sherpa_onnx*.pyd missing in _internal"
}

# 6. Copy UI and runtime fonts (read-only copy from local vendor or D:\AutoSub)
$TargetUiDir = Join-Path $BundleDir "ui"
$TargetFontsDir = Join-Path $TargetUiDir "fonts"
New-Item -ItemType Directory -Force -Path $TargetUiDir | Out-Null
New-Item -ItemType Directory -Force -Path $TargetFontsDir | Out-Null
Copy-Item -Recurse -Force (Join-Path $UiDir "dist\*") $TargetUiDir

$FontPairs = @(
    @{
        Name = "NotoSansTC-Bold.otf"
        Sources = @(
            (Join-Path $RepoRoot "vendor\fonts\NotoSansTC-Bold.otf"),
            "D:\AutoSub\resources\fonts\NotoSansTC-Bold.otf"
        )
    },
    @{
        Name = "NotoSerifTC-Heavy.otf"
        Sources = @(
            (Join-Path $RepoRoot "vendor\fonts\NotoSerifTC-Heavy.otf"),
            "D:\AutoSub\resources\fonts\NotoSerifTC-Heavy.otf"
        )
    }
)

foreach ($fp in $FontPairs) {
    foreach ($src in $fp.Sources) {
        if (Test-Path $src) {
            Copy-Item -Force $src (Join-Path $TargetFontsDir $fp.Name)
            Write-Host "[portable] Copied font $($fp.Name) from $src"
            break
        }
    }
}
if (-not (Test-Path (Join-Path $TargetFontsDir "NotoSansTC-Bold.otf"))) {
    throw "Required font NotoSansTC-Bold.otf not found in vendor\fonts or D:\AutoSub\resources\fonts"
}

# 7. Copy FFmpeg, ONNX models, configs, templates, and plugin skills
$TargetFfmpegDir = Join-Path $BundleDir "vendor\ffmpeg"
New-Item -ItemType Directory -Force -Path $TargetFfmpegDir | Out-Null
Copy-Item -Force (Join-Path $RepoRoot "vendor\ffmpeg\ffmpeg.exe") (Join-Path $TargetFfmpegDir "ffmpeg.exe")
Copy-Item -Force (Join-Path $RepoRoot "vendor\ffmpeg\ffprobe.exe") (Join-Path $TargetFfmpegDir "ffprobe.exe")

$TargetModelsDir = Join-Path $BundleDir "models"
New-Item -ItemType Directory -Force -Path $TargetModelsDir | Out-Null
Copy-Item -Recurse -Force (Join-Path $RepoRoot "vendor\models\*") $TargetModelsDir

foreach ($folder in @("series", "workflows", "taxonomies")) {
    $srcDir = Join-Path $RepoRoot $folder
    $dstDir = Join-Path $BundleDir $folder
    New-Item -ItemType Directory -Force -Path $dstDir | Out-Null
    Copy-Item -Recurse -Force (Join-Path $srcDir "*") $dstDir
}

$TargetCapcutDir = Join-Path $BundleDir "templates\capcut"
New-Item -ItemType Directory -Force -Path $TargetCapcutDir | Out-Null
Copy-Item -Recurse -Force (Join-Path $RepoRoot "templates\capcut\*") $TargetCapcutDir

$TargetSkillsDir = Join-Path $BundleDir "plugin\skills"
New-Item -ItemType Directory -Force -Path $TargetSkillsDir | Out-Null
Copy-Item -Recurse -Force (Join-Path $RepoRoot "plugin\skills\*") $TargetSkillsDir

# 8. Initialize portable data directory and CLI wrapper
$TargetDataDir = Join-Path $BundleDir "data"
$TargetProjectsDir = Join-Path $TargetDataDir "projects"
New-Item -ItemType Directory -Force -Path $TargetProjectsDir | Out-Null

$SettingsJson = '{"portable_mode": true, "media_roots": {}, "preferred_cli": "auto"}'
$Utf8NoBom = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText((Join-Path $TargetDataDir "settings.json"), $SettingsJson + "`n", $Utf8NoBom)

$CliCmd = "@echo off`r`nsetlocal`r`nset `"SHORTS_STUDIO_PORTABLE=1`"`r`n`"%~dp0engine\shorts-studio-engine.exe`" %*`r`nendlocal`r`n"
[System.IO.File]::WriteAllText((Join-Path $BundleDir "ShortsStudio-CLI.cmd"), $CliCmd, [System.Text.Encoding]::ASCII)

$TotalBytes = (Get-ChildItem -Recurse -File $BundleDir | Measure-Object -Property Length -Sum).Sum
$TotalMB = [math]::Round($TotalBytes / 1MB, 1)
Write-Host "[portable] Built $BundleDir ($TotalMB MB)"
