# P0-06: Generate deterministic synthetic media fixtures offline (Windows PowerShell 5.1).
# Pure ASCII script to avoid PS 5.1 UTF-8 encoding issues.

param(
    [switch]$Force
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$FfmpegExe = Join-Path $RepoRoot "vendor\ffmpeg\ffmpeg.exe"
$FfprobeExe = Join-Path $RepoRoot "vendor\ffmpeg\ffprobe.exe"
$OutDir = Join-Path $RepoRoot "engine\tests\fixtures\generated"

if (-not (Test-Path $FfmpegExe)) {
    throw "vendor\ffmpeg\ffmpeg.exe not found. Run scripts\setup-dev.ps1 first."
}
if (-not (Test-Path $FfprobeExe)) {
    throw "vendor\ffmpeg\ffprobe.exe not found. Run scripts\setup-dev.ps1 first."
}

New-Item -ItemType Directory -Force -Path $OutDir | Out-Null

$MasterMp4 = Join-Path $OutDir "master_16x9.mp4"
$VoShortWav = Join-Path $OutDir "voiceover_short.wav"
$VoShortMp3 = Join-Path $OutDir "voiceover_short.mp3"
$Vo60sWav = Join-Path $OutDir "voiceover_60s.wav"
$NarrationTxt = Join-Path $OutDir "narration_sample.txt"
$ExpectedJson = Join-Path $OutDir "expected.json"

function Invoke-Ffmpeg {
    param(
        [Parameter(Mandatory = $true)][string[]]$ArgsList,
        [Parameter(Mandatory = $true)][string]$Label
    )
    Write-Host "[fixtures] $Label"
    & $FfmpegExe @ArgsList
    if ($LASTEXITCODE -ne 0) {
        throw "ffmpeg failed for $Label (exit code $LASTEXITCODE)"
    }
}

# 1. master_16x9.mp4: 1920x1080, 30fps, 18s, 6 scenes x 3s
#    - Distinct background color + positioned subject box per scene
#    - Fake burned-in subtitle bar at bottom (y=0.80*H=864, h=0.12*H=130)
#    - Fake top-right logo (x=0.82*W=1574, y=0.04*H=43, w=0.14*W=269, h=0.07*H=76)
if ($Force -or (-not (Test-Path $MasterMp4))) {
    $filterComplex = @(
        "color=c=0x1e3a5f:s=1920x1080:r=30:d=3,drawbox=x=260:y=220:w=280:h=520:color=0xf59e0b@1:t=fill[s0]",
        "color=c=0x3b1f2b:s=1920x1080:r=30:d=3,drawbox=x=820:y=180:w=280:h=560:color=0xef4444@1:t=fill[s1]",
        "color=c=0x1b4332:s=1920x1080:r=30:d=3,drawbox=x=1360:y=210:w=280:h=530:color=0x10b981@1:t=fill[s2]",
        "color=c=0x312e81:s=1920x1080:r=30:d=3,drawbox=x=380:y=240:w=240:h=480:color=0x38bdf8@1:t=fill,drawbox=x=1280:y=240:w=240:h=480:color=0xa78bfa@1:t=fill[s3]",
        "color=c=0x4a2c2a:s=1920x1080:r=30:d=3,drawbox=x=700:y=160:w=520:h=580:color=0xfbbf24@1:t=fill[s4]",
        "color=c=0x0f172a:s=1920x1080:r=30:d=3,drawbox=x=860:y=280:w=200:h=420:color=0xf8fafc@1:t=fill[s5]",
        "[s0][s1][s2][s3][s4][s5]concat=n=6:v=1:a=0,drawbox=x=0:y=864:w=1920:h=130:color=black@0.75:t=fill,drawbox=x=520:y=904:w=880:h=18:color=white@0.92:t=fill,drawbox=x=640:y=940:w=640:h=18:color=white@0.85:t=fill,drawbox=x=1574:y=43:w=269:h=76:color=0xdc2626@0.92:t=fill,drawbox=x=1596:y=65:w=225:h=32:color=white@0.95:t=fill,format=yuv420p[vout]"
    ) -join ";"

    Invoke-Ffmpeg -Label "master_16x9.mp4" -ArgsList @(
        "-y", "-hide_banner", "-loglevel", "error",
        "-filter_complex", $filterComplex,
        "-f", "lavfi", "-i", "aevalsrc=exprs=0.12*sin(2*PI*220*t)+0.06*sin(2*PI*440*t):s=48000:c=stereo:d=18",
        "-map", "[vout]",
        "-map", "0:a",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "24", "-r", "30",
        "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2",
        "-shortest",
        "-movflags", "+faststart",
        $MasterMp4
    )
} else {
    Write-Host "[fixtures] master_16x9.mp4 already exists (use -Force to regenerate)"
}

# 2. voiceover_short.wav & voiceover_short.mp3: 12s, 16kHz mono 16-bit PCM
#    4 voiced segments: [500,2500], [3000,5500], [6000,8500], [9000,11500] ms
if ($Force -or (-not (Test-Path $VoShortWav))) {
    $exprShort = "(between(t,0.5,2.5)*0.35*sin(2*PI*260*t)+between(t,3.0,5.5)*0.35*sin(2*PI*300*t)+between(t,6.0,8.5)*0.35*sin(2*PI*240*t)+between(t,9.0,11.5)*0.35*sin(2*PI*320*t))*(0.75+0.25*sin(2*PI*6*t))"
    Invoke-Ffmpeg -Label "voiceover_short.wav" -ArgsList @(
        "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "aevalsrc=exprs='${exprShort}':s=16000:c=mono:d=12",
        "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le",
        $VoShortWav
    )
} else {
    Write-Host "[fixtures] voiceover_short.wav already exists"
}

if ($Force -or (-not (Test-Path $VoShortMp3))) {
    Invoke-Ffmpeg -Label "voiceover_short.mp3" -ArgsList @(
        "-y", "-hide_banner", "-loglevel", "error",
        "-i", $VoShortWav,
        "-ar", "16000", "-ac", "1", "-c:a", "libmp3lame", "-b:a", "64k",
        $VoShortMp3
    )
} else {
    Write-Host "[fixtures] voiceover_short.mp3 already exists"
}

# 3. voiceover_60s.wav: 60s, 16kHz mono 16-bit PCM offline speech-cadence fallback
if ($Force -or (-not (Test-Path $Vo60sWav))) {
    $expr60 = "lt(mod(t,4.0),3.2)*0.32*(sin(2*PI*(210+55*sin(2*PI*1.3*t))*t)+0.25*sin(2*PI*440*t))*(0.65+0.35*sin(2*PI*5.2*t))"
    Invoke-Ffmpeg -Label "voiceover_60s.wav" -ArgsList @(
        "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "aevalsrc=exprs='${expr60}':s=16000:c=mono:d=60",
        "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le",
        $Vo60sWav
    )
} else {
    Write-Host "[fixtures] voiceover_60s.wav already exists"
}

# 4. narration_sample.txt: 4-line synthetic narration (UTF-8 without BOM)
if ($Force -or (-not (Test-Path $NarrationTxt))) {
    $lines = @(
        "If one day",
        "The last train stops",
        "Only one lantern glows",
        "And it starts moving toward me..."
    )
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($NarrationTxt, ($lines -join "`n") + "`n", $utf8NoBom)
    Write-Host "[fixtures] narration_sample.txt"
}

# 5. expected.json: machine-readable ground truth
if ($Force -or (-not (Test-Path $ExpectedJson))) {
    $expected = [ordered]@{
        schema = "fixture.expected.v1"
        master_16x9 = [ordered]@{
            file = "master_16x9.mp4"
            width = 1920
            height = 1080
            fps = 30
            duration_ms = 18000
            has_audio = $true
            scene_cuts_ms = @(0, 3000, 6000, 9000, 12000, 15000)
            burned_sub_box = [ordered]@{ x = 0.0; y = 0.80; w = 1.0; h = 0.12 }
            logo_box = [ordered]@{ x = 0.82; y = 0.04; w = 0.14; h = 0.07 }
            subject_boxes = @(
                [ordered]@{ scene = 0; start_ms = 0; end_ms = 3000; x = 0.1354; y = 0.2037; w = 0.1458; h = 0.4815 },
                [ordered]@{ scene = 1; start_ms = 3000; end_ms = 6000; x = 0.4271; y = 0.1667; w = 0.1458; h = 0.5185 },
                [ordered]@{ scene = 2; start_ms = 6000; end_ms = 9000; x = 0.7083; y = 0.1944; w = 0.1458; h = 0.4907 },
                [ordered]@{ scene = 3; start_ms = 9000; end_ms = 12000; x = 0.1979; y = 0.2222; w = 0.5938; h = 0.4444 },
                [ordered]@{ scene = 4; start_ms = 12000; end_ms = 15000; x = 0.3646; y = 0.1481; w = 0.2708; h = 0.5370 },
                [ordered]@{ scene = 5; start_ms = 15000; end_ms = 18000; x = 0.4479; y = 0.2593; w = 0.1042; h = 0.3889 }
            )
        }
        voiceover_short = [ordered]@{
            wav_file = "voiceover_short.wav"
            mp3_file = "voiceover_short.mp3"
            sample_rate = 16000
            channels = 1
            duration_ms = 12000
            segments_ms = @(
                [ordered]@{ index = 0; start_ms = 500; end_ms = 2500 },
                [ordered]@{ index = 1; start_ms = 3000; end_ms = 5500 },
                [ordered]@{ index = 2; start_ms = 6000; end_ms = 8500 },
                [ordered]@{ index = 3; start_ms = 9000; end_ms = 11500 }
            )
        }
        voiceover_60s = [ordered]@{
            wav_file = "voiceover_60s.wav"
            sample_rate = 16000
            channels = 1
            duration_ms = 60000
        }
        narration_sample = [ordered]@{
            file = "narration_sample.txt"
            line_count = 4
        }
    }
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    $jsonText = $expected | ConvertTo-Json -Depth 6
    [System.IO.File]::WriteAllText($ExpectedJson, $jsonText + "`n", $utf8NoBom)
    Write-Host "[fixtures] expected.json"
}

Write-Host "[fixtures] All fixtures ready at: $OutDir"
