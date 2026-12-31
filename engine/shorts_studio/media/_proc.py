"""Shared subprocess, FFmpeg/FFprobe resolution, and RSS helpers for media modules."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import psutil

from shorts_studio.vendor.autosub.adapter import resolve_resource

BELOW_NORMAL_PRIORITY_CLASS = 0x00004000 if sys.platform == "win32" else 0
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
SUBPROCESS_FLAGS = CREATE_NO_WINDOW | BELOW_NORMAL_PRIORITY_CLASS


def resolve_ffmpeg_exe() -> Path:
    """Locate ffmpeg.exe from SHORTS_STUDIO_FFMPEG_DIR or bundled vendor/ffmpeg."""
    cand = resolve_resource("resources/bin/ffmpeg.exe")
    if cand.is_file():
        return cand
    repo_cand = Path(__file__).resolve().parents[3] / "vendor" / "ffmpeg" / "ffmpeg.exe"
    if repo_cand.is_file():
        return repo_cand
    raise FileNotFoundError(f"ffmpeg.exe not found (checked {cand} and {repo_cand})")


def resolve_ffprobe_exe() -> Path:
    """Locate ffprobe.exe alongside ffmpeg.exe."""
    ffmpeg = resolve_ffmpeg_exe()
    cand = ffmpeg.parent / "ffprobe.exe"
    if cand.is_file():
        return cand
    repo_cand = Path(__file__).resolve().parents[3] / "vendor" / "ffmpeg" / "ffprobe.exe"
    if repo_cand.is_file():
        return repo_cand
    raise FileNotFoundError(f"ffprobe.exe not found (checked {cand} and {repo_cand})")


def rss_mb() -> float:
    """Return current process RSS in megabytes."""
    return float(psutil.Process(os.getpid()).memory_info().rss) / (1024.0 * 1024.0)


def probe_media(media_path: str | Path) -> dict[str, Any]:
    """Run ffprobe and return normalized metadata + raw streams/format."""
    path = Path(media_path)
    if not path.is_file():
        raise FileNotFoundError(f"Media file not found: {path}")
    res = subprocess.run(
        [
            str(resolve_ffprobe_exe()),
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(path),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=SUBPROCESS_FLAGS,
    )
    data = json.loads(res.stdout)
    streams = data.get("streams") or []
    fmt = data.get("format") or {}
    v_streams = [s for s in streams if s.get("codec_type") == "video"]
    a_streams = [s for s in streams if s.get("codec_type") == "audio"]

    width = int(v_streams[0]["width"]) if v_streams else 0
    height = int(v_streams[0]["height"]) if v_streams else 0
    fps = 0.0
    if v_streams:
        rate = str(v_streams[0].get("avg_frame_rate") or v_streams[0].get("r_frame_rate") or "30/1")
        if "/" in rate:
            num, den = rate.split("/", 1)
            fps = float(num) / max(1.0, float(den))
        else:
            fps = float(rate)

    dur_s = float(
        fmt.get("duration") or (v_streams[0].get("duration") if v_streams else 0.0) or 0.0
    )
    return {
        "width": width,
        "height": height,
        "fps": round(fps, 3) if fps > 0 else 30.0,
        "duration_ms": int(round(dur_s * 1000.0)),
        "has_audio": bool(a_streams),
        "has_video": bool(v_streams),
        "streams": streams,
        "format": fmt,
    }
