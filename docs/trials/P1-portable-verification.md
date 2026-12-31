# P1 Portable Bundle & Real-Case End-to-End Verification Report (`P1-13` / `P1-14`)

- **Date**: 2026-12-31
- **Target Deliverable**: `dist\ShortsStudio_Portable\` (`689.6 MB`, PyInstaller `--onedir` + C# desktop launcher + bundled `vendor/ffmpeg`, ONNX models, CJK fonts, CapCut Free 6.0+ templates, and portable `data/`)
- **Verification Scope**:
  1. Isolated `%TEMP%` portable bundle runtime verification (`P1-13`)
  2. Real-case `<readonly_share>/.../1114-三國暗影錄AI` dual-mode (`condense_original` & `rewrite_narration`) end-to-end verification via `scripts\verify-real-case.ps1` (`P1-14`)

---

## 1. Portable Bundle (`dist\ShortsStudio_Portable\`) Isolated Runtime Verification

### 1.1 Bundle Structure & `_internal/` Hygiene
Verified via `scripts\build-portable.ps1` and `engine\tests\test_portable_bundle.py`:
- **Package layout**:
  - `ShortsStudio.exe` (C#/.NET 4 Edge `--app` standalone window launcher)
  - `ShortsStudio-CLI.cmd` (`SHORTS_STUDIO_PORTABLE=1` CLI wrapper)
  - `engine\shorts-studio-engine.exe` + `engine\_internal\` (PyInstaller `--onedir`)
  - `ui\index.html` (`299.12 kB` single-file Vite build) + external `ui\fonts\NotoSansTC-Bold.otf`
  - `vendor\ffmpeg\ffmpeg.exe` & `ffprobe.exe`
  - `models\silero_vad.onnx` & `models\paraformer-zh-int8\model.int8.onnx`
  - `series\`, `workflows\`, `taxonomies\`, `templates\capcut\cc-9.9\`, `plugin\skills\`, `data\settings.json` (`portable_mode: true`)
- **Required native runtimes present in `engine\_internal\`**: `onnxruntime.dll`, `sherpa-onnx-c-api.dll`, `sherpa-onnx-cxx-api.dll`, `_sherpa_onnx*.pyd`, `opencc\dictionary\*`.
- **Zero forbidden dev dependencies in `engine\_internal\`**: Confirmed absent (`torch`, `tensorflow`, `pytest`, `edge_tts`, `tkinter`, `customtkinter`, `pyright`, `ruff`, `pyinstaller`).

### 1.2 Isolated `%TEMP%` Execution (`PATH=C:\Windows\System32;C:\Windows`)
Copied `dist\ShortsStudio_Portable\` to a clean temporary directory under `%TEMP%` with `PATH` stripped to `C:\Windows\System32;C:\Windows` and all `PYTHON*`, `UV_*`, `NODE*`, and `SHORTS_STUDIO_*` environment variables cleared:
- `ShortsStudio.exe --smoke-no-browser`: **EXIT=0** (starts `shorts-studio-engine.exe serve`, verifies `/api/health`, shuts down cleanly without orphan processes).
- `shorts-studio-engine.exe doctor --json`: **PASS** (`ffmpeg_exists: true`, `ffprobe_exists: true`, `silero_vad_exists: true`, `paraformer_exists: true`, `is_portable: true`).
- `shorts-studio-engine.exe serve` lifecycle (`test_isolated_temp_bundle_doctor_and_serve_lifecycle`):
  - HTTP `GET /?token=...` -> `200 OK`
  - HTTP `GET /api/health` -> `200 OK` (`status: "ok"`, **idle RSS = `62.26 MB`** <= `150 MB` limit)
  - HTTP `GET /api/state` & `POST /api/tools/list_projects` -> `200 OK` (`isError: false`)
  - HTTP `POST /api/shutdown` -> `200 OK`, clean process exit (`psutil.pid_exists(pid) == False`).

---

## 2. Real-Case End-to-End Verification (`1114-三國暗影錄AI`)

All verification inputs were one-way read-only copied from `<readonly_share>/.../1114-三國暗影錄AI` (and series logo overlay asset) into gitignored `dataset\cache\real_e2e_verify\sanguo\`. No external share files were modified.

- **Inputs**:
  - 16:9 Master Video (`1920x1080`, `30fps`, `733.2s`, `1066.6 MB`, no `.srt` — triggering Path B ASR+alignment)
  - Script `.docx` (`7` acts, `40` spoken items)
  - Mode B narration `.txt` (`43` lines) + Mode B voiceover `.mp3` (`9.24s`)
  - Series transparent 16:9 overlay `EBC_logo.png` (`1920x1080` RGBA, top-right alpha bbox)
- **Runner**: `powershell -ExecutionPolicy Bypass -File scripts\verify-real-case.ps1 -SkipCopy` (invoking `dist\ShortsStudio_Portable\engine\shorts-studio-engine.exe` directly in gitignored `dataset\cache\real_e2e_verify\work\`).

### 2.1 Mode A (`condense_original`) Results
- **Pipeline**: `create` -> `ingest` (Path B chunked `<= 120s` ASR + script alignment, 540p proxy, scene detection, saliency reframe, contact sheets) -> `narrate --mode condense_original` -> `voice` -> `arrange` -> `call-tool create_asset_request` -> `render --kind final --logo EBC_logo.png`.
- **Deliverables** (`dataset\cache\real_e2e_verify\work\proj_mode_a\exports\`):
  - **9:16 Final MP4** (`short_final.mp4`): `1080x1920`, `30.0 fps`, `48.97s`, video + audio streams present, `volumedetect` `mean_volume = -19.6 dB` (`> -60 dB` non-silent).
  - **SRT Subtitles** (`subtitles.srt`): Valid UTF-8 SRT with monotonic timestamps and short single-line cues (`<= 14` chars).
  - **CapCut Free Edition 6.0+ Draft** (`Sanguo_ModeA-ShortsStudio-v2`):
    - `spikes\capcut\parser.py --verify`: **`VERIFY PASSED`**
    - All `materials.video_effects[].enable_mask == false` (Zero-VIP compliant)
    - Zero main-track gaps; `Timelines/<id>/draft_content.json` byte-synced with root `draft_content.json`; zero `canvas_blur`; zero `scale == 1.0` on 16:9 segments; all material paths resolvable.
  - **Missing-Shot Pack** (`missing_shots\req_0ad92657\`):
    - Extracted `3` real `.png` reference frames (`ref_01.png`..`ref_03.png`, `> 0` bytes) + `prompts.json` containing non-empty `image_prompt` (GPT/Gemini 9:16) and `veo_lite_prompt` (`Google Flow Veo 3.1-Lite`).

### 2.2 Mode B (`rewrite_narration`) Results
- **Pipeline**: `create` -> reused `proxy/` & `index/` -> `narrate --mode rewrite_narration` -> `voice --audio ...mp3` (`sherpa-onnx` forced alignment) -> `arrange` -> `render --kind final --logo EBC_logo.png`.
- **Deliverables** (`dataset\cache\real_e2e_verify\work\proj_mode_b\exports\`):
  - **9:16 Final MP4** (`short_final.mp4`): `1080x1920`, `30.0 fps`, `14.6s`, video + audio streams present, `volumedetect` `mean_volume = -20.8 dB` (`> -60 dB` non-silent).
  - **SRT Subtitles** (`subtitles.srt`): Valid UTF-8 SRT with aligned cues cleanly rendered (zero-duration unaligned cues omitted).
  - **CapCut Free Edition 6.0+ Draft** (`Sanguo_ModeB-ShortsStudio-v1`):
    - `spikes\capcut\parser.py --verify`: **`VERIFY PASSED`** (same Zero-VIP, gapless, synced checks).

### 2.3 Memory & Performance Bounds (`8 GB RAM / i5-4570` Target)
| Measurement Point | Observed RSS | Bound | Status |
|---|---|---|---|
| Idle (`serve /api/health`) | `62.26 MB` | `<= 150 MB` | PASS |
| Mode A `ingest` (733s video Path B ASR) | `449.4 MB` | `<= 700 MB` | PASS |
| Mode B `voice` (`sherpa-onnx` align + unload) | `422.3 MB` | `<= 700 MB` | PASS |
| Mode A `render --kind final` | `67.6 MB` | `<= 700 MB` | PASS |
| Mode B `render --kind final` | `62.9 MB` | `<= 700 MB` | PASS |

### 2.4 Visual Keyframe Inspection Summary
Six keyframes (`start`, `mid`, `end` per mode) were extracted into gitignored `dataset\cache\real_e2e_verify\work\frames\` and visually inspected alongside `ref_01.png`:
- **Logo Overlay**: 16:9 transparent `EBC_logo.png` top-right crop & overlay renders cleanly at top-right of `1080x1920` without clipping or over-shrinking.
- **Subtitle Rendering**: `Noto Sans TC` single-line cues (`<= 14` chars) render crisply at lower-third (`PlayResX: 1080`, `PlayResY: 1920`, `FontSize: 56`, `MarginV: 260`), aligned directly over the blurred original burned-in subtitle strip.
- **Dual-Layer Reframe**: `fit_blur` half-zoom foreground (`scale ≈ 2.0`) over full-bleed blurred background renders without black borders or fade-in black frames at sampled start/mid/end timestamps.
- **Missing-Shot Reference Frame**: `ref_01.png` confirmed valid 16:9 extracted frame matching series dark anime visual style.

---

## 3. Quality Gate Status
- `scripts\check.ps1`: **PASS** (`ruff check`, `ruff format --check`, `pyright` 0 errors, `pytest` **127 passed, 1 skipped**, UI `tsc` + `vite build`, `ffmpeg`/`ffprobe`).
- `engine\tests\test_portable_bundle.py`: **3 passed** against rebuilt `dist\ShortsStudio_Portable\`.
- `scripts\verify-real-case.ps1`: **PASS** for both Mode A and Mode B.
