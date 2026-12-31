"""Shorts Studio adapter replacing AutoSub core.config globals and resource paths."""

from __future__ import annotations

import ctypes
import os
import shutil
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

SubtitleStatus = Literal["accurate", "unaligned", "edited"]

MAX_ASR_THREADS = 4


@dataclass
class SubtitleItem:
    index: int
    enabled: bool = True
    start: float | None = None
    end: float | None = None
    text: str = ""
    status: SubtitleStatus = "accurate"
    confidence: float = 1.0
    original_line_idx: int | None = None
    effects: dict[str, Any] = field(default_factory=dict)


@dataclass
class CharTimestamp:
    char: str
    start: float
    end: float
    display_char: str = ""
    continuing: bool = False


@dataclass
class ASRResult:
    chars: list[CharTimestamp]
    raw_text: str
    duration: float
    vad_segments: list[tuple[float, float]]


@dataclass
class AlignmentConfig:
    gap_fill_enabled: bool = True
    gap_threshold: float = 0.35
    global_offset: float = 0.0
    num_threads: int | None = None
    max_threads: int = MAX_ASR_THREADS
    min_match_ratio: float = 0.30
    min_contiguous_hits: int = 2


def get_app_root() -> Path:
    """Return application root (portable bundle root in frozen mode, repo root in dev)."""
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        # Portable layout places shorts-studio-engine.exe inside <bundle>/engine/
        if exe_dir.name == "engine" and (
            (exe_dir.parent / "vendor").is_dir() or (exe_dir.parent / "models").is_dir()
        ):
            return exe_dir.parent
        return exe_dir
    return Path(__file__).resolve().parents[4]


def _resolve_in_candidates(candidates: list[Path]) -> Path:
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[0]


def resolve_resource(rel_path: str | Path) -> Path:
    """Map AutoSub resource paths (resources/bin/*, resources/models/*) to Shorts Studio paths."""
    p = Path(rel_path)
    if p.is_absolute() and p.exists():
        return p

    norm = p.as_posix().lstrip("./")
    app_root = get_app_root()

    if norm.startswith("resources/bin/"):
        sub = norm[len("resources/bin/") :]
        candidates: list[Path] = []
        env_ffmpeg = os.environ.get("SHORTS_STUDIO_FFMPEG_DIR")
        if env_ffmpeg:
            candidates.append(Path(env_ffmpeg) / sub)
        candidates.append(app_root / "vendor" / "ffmpeg" / sub)
        return _resolve_in_candidates(candidates)

    if norm.startswith("resources/models/"):
        sub = norm[len("resources/models/") :]
        candidates = []
        env_models = os.environ.get("SHORTS_STUDIO_MODELS_DIR")
        if env_models:
            candidates.append(Path(env_models) / sub)
        candidates.append(app_root / "models" / sub)
        candidates.append(app_root / "vendor" / "models" / sub)
        return _resolve_in_candidates(candidates)

    if norm.startswith("resources/fonts/"):
        sub = norm[len("resources/fonts/") :]
        return _resolve_in_candidates(
            [
                app_root / "ui" / "fonts" / sub,
                app_root / "vendor" / "fonts" / sub,
            ]
        )

    candidates = [app_root / p]
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / p)
    return _resolve_in_candidates(candidates)


def get_default_threads(max_threads: int = MAX_ASR_THREADS) -> int:
    """Return bounded CPU worker count (hard-capped at <= 4)."""
    cap = max(1, min(MAX_ASR_THREADS, int(max_threads)))
    return min(cap, max(1, (os.cpu_count() or 2) // 2))


def _is_ascii_no_space(path: Path) -> bool:
    s = str(path)
    return s.isascii() and (" " not in s) and ("\t" not in s)


def _is_unc_path(path: Path | str) -> bool:
    s = str(path)
    return s.startswith("\\\\") or s.startswith("//")


def _win32_short_path(path: Path) -> str | None:
    if sys.platform != "win32":
        return None
    try:
        kernel32 = getattr(ctypes, "windll", None)
        kernel32 = getattr(kernel32, "kernel32", None) if kernel32 is not None else None
        if kernel32 is None:
            return None
        get_short = kernel32.GetShortPathNameW
        long_str = str(path)
        needed = get_short(long_str, None, 0)
        if not needed:
            return None
        buf = ctypes.create_unicode_buffer(needed)
        written = get_short(long_str, buf, needed)
        if written and buf.value:
            return buf.value
    except Exception:
        return None
    return None


def get_ascii_temp_dir(prefix: str = "shorts_studio_") -> Path:
    """Create and return an ASCII-only, space-free, non-UNC temporary directory."""
    sys_tmp = Path(tempfile.mkdtemp(prefix=prefix))
    if _is_ascii_no_space(sys_tmp) and not _is_unc_path(sys_tmp):
        return sys_tmp

    if not _is_unc_path(sys_tmp):
        short_str = _win32_short_path(sys_tmp)
        if short_str:
            short_p = Path(short_str)
            if _is_ascii_no_space(short_p) and not _is_unc_path(short_p):
                return short_p

    shutil.rmtree(sys_tmp, ignore_errors=True)
    candidates: list[Path] = []
    app_root = get_app_root()
    if (not _is_unc_path(app_root)) and _is_ascii_no_space(app_root):
        candidates.append(app_root / "_tmp")
    sys_drive = os.environ.get("SystemDrive", "C:")
    candidates.append(Path(f"{sys_drive}\\ShortsStudio_Tmp"))
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        candidates.append(Path(local_app_data) / "ShortsStudio_Tmp")
    candidates.append(Path("C:\\Users\\Public\\ShortsStudio_Tmp"))

    safe_prefix = prefix if (prefix.isascii() and " " not in prefix) else "shorts_studio_"
    for base in candidates:
        if _is_unc_path(base) or not _is_ascii_no_space(base):
            continue
        try:
            base.mkdir(parents=True, exist_ok=True)
            created = Path(tempfile.mkdtemp(prefix=safe_prefix, dir=str(base)))
            if (not _is_unc_path(created)) and _is_ascii_no_space(created):
                return created
            shutil.rmtree(created, ignore_errors=True)
        except OSError:
            continue

    raise RuntimeError("無法建立純 ASCII 且無空白的暫存工作目錄給 FFmpeg 使用")
