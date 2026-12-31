"""Hardware, FFmpeg encoders, ONNX models, and CapCut draft directory probe."""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from typing import Any

import psutil

from shorts_studio.core.settings import (
    AppSettings,
    load_settings,
    resolve_ffmpeg_dir,
    resolve_models_dir,
)

_INTERESTING_ENCODERS = ("h264_qsv", "h264_nvenc", "h264_amf", "libx264", "aac")


def get_cpu_count() -> int:
    return os.cpu_count() or 1


def get_memory_info() -> dict[str, float]:
    vm = psutil.virtual_memory()
    proc = psutil.Process(os.getpid())
    rss_bytes = proc.memory_info().rss
    return {
        "total_mb": round(vm.total / (1024 * 1024), 1),
        "available_mb": round(vm.available / (1024 * 1024), 1),
        "rss_mb": round(rss_bytes / (1024 * 1024), 2),
    }


def probe_ffmpeg_encoders(ffmpeg_exe: Path) -> list[str]:
    if not ffmpeg_exe.is_file():
        return []
    try:
        proc = subprocess.run(
            [str(ffmpeg_exe), "-hide_banner", "-encoders"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return []

    found: list[str] = []
    text = proc.stdout or ""
    for enc in _INTERESTING_ENCODERS:
        if re.search(rf"\b{re.escape(enc)}\b", text):
            found.append(enc)
    return found


def detect_capcut_drafts_dirs(settings: AppSettings | None = None) -> dict[str, Any]:
    """Detect CapCut and JianYing draft directories on Windows."""
    candidates: list[Path] = []
    if settings and settings.capcut_drafts_dir:
        candidates.append(Path(settings.capcut_drafts_dir))

    local_app_data = os.environ.get("LOCALAPPDATA", "").strip()
    if local_app_data:
        lad = Path(local_app_data)
        candidates.extend(
            [
                lad / "JianyingPro" / "User Data" / "Projects" / "com.lveditor.draft",
                lad / "CapCut" / "User Data" / "Projects" / "com.lveditor.draft",
            ]
        )

    existing = [str(p) for p in candidates if p.is_dir()]
    active = existing[0] if existing else (str(candidates[0]) if candidates else None)
    return {
        "draft_dirs": existing,
        "candidates": [str(p) for p in candidates],
        "active_draft_dir": active,
    }


def probe_hardware(
    *,
    ffmpeg_dir: Path | None = None,
    models_dir: Path | None = None,
    settings: AppSettings | None = None,
) -> dict[str, Any]:
    resolved_ffmpeg = ffmpeg_dir if ffmpeg_dir is not None else resolve_ffmpeg_dir()
    resolved_models = models_dir if models_dir is not None else resolve_models_dir()
    loaded_settings = settings if settings is not None else load_settings()

    ffmpeg_exe = resolved_ffmpeg / "ffmpeg.exe"
    ffprobe_exe = resolved_ffmpeg / "ffprobe.exe"
    encoders = probe_ffmpeg_encoders(ffmpeg_exe)

    return {
        "cpu_count": get_cpu_count(),
        "memory": get_memory_info(),
        "ffmpeg": {
            "dir": str(resolved_ffmpeg),
            "ffmpeg_exists": ffmpeg_exe.is_file(),
            "ffprobe_exists": ffprobe_exe.is_file(),
            "encoders": encoders,
        },
        "models": {
            "dir": str(resolved_models),
            "silero_vad_exists": (resolved_models / "silero_vad.onnx").is_file(),
            "paraformer_exists": (
                resolved_models / "paraformer-zh-int8" / "model.int8.onnx"
            ).is_file(),
        },
        "capcut": detect_capcut_drafts_dirs(loaded_settings),
    }
