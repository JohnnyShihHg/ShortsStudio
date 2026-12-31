"""Portable settings, directory resolution, and path-traversal safety."""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path, PurePosixPath
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class PathTraversalError(ValueError):
    """Raised when a relative path escapes its root or is absolute."""


_ABS_PATH_RE = re.compile(r"^(?:[A-Za-z]:|[\\/])")


class AppSettings(BaseModel):
    model_config = ConfigDict(extra="allow")

    media_roots: dict[str, str] = Field(default_factory=dict)
    capcut_drafts_dir: str | None = None
    preferred_cli: Literal["auto", "claude", "codex", "gemini"] = "auto"
    portable_mode: bool = False
    projects_dir: str | None = None


def get_app_root() -> Path:
    """Return portable bundle root in frozen mode or repository root in dev mode."""
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        if exe_dir.name == "engine" and (
            (exe_dir.parent / "vendor").is_dir()
            or (exe_dir.parent / "models").is_dir()
            or (exe_dir.parent / "data").is_dir()
        ):
            return exe_dir.parent
        return exe_dir
    return Path(__file__).resolve().parents[3]


def is_portable_mode(app_root: Path | None = None) -> bool:
    """Detect whether Shorts Studio runs in portable mode."""
    if os.environ.get("SHORTS_STUDIO_PORTABLE", "").strip() == "1":
        return True
    if getattr(sys, "frozen", False):
        return True
    root = app_root.resolve() if app_root is not None else get_app_root()
    return (root / "data").is_dir()


def resolve_data_dir(app_root: Path | None = None) -> Path:
    """Resolve configuration/data directory in portable-first order."""
    env_dir = os.environ.get("SHORTS_STUDIO_DATA_DIR", "").strip()
    if env_dir:
        return Path(env_dir)

    root = app_root.resolve() if app_root is not None else get_app_root()
    if is_portable_mode(root):
        return root / "data"

    appdata = os.environ.get("APPDATA", "").strip()
    if appdata:
        return Path(appdata) / "ShortsStudio"
    return Path.home() / "AppData" / "Roaming" / "ShortsStudio"


def resolve_projects_dir(
    settings: AppSettings | None = None,
    *,
    app_root: Path | None = None,
    data_dir: Path | None = None,
) -> Path:
    """Resolve default directory where new projects are created."""
    env_dir = os.environ.get("SHORTS_STUDIO_PROJECTS_DIR", "").strip()
    if env_dir:
        return Path(env_dir)

    if settings is not None and settings.projects_dir:
        return Path(settings.projects_dir)

    root = app_root.resolve() if app_root is not None else get_app_root()
    if is_portable_mode(root):
        base_data = data_dir if data_dir is not None else resolve_data_dir(root)
        return base_data / "projects"

    user_profile = os.environ.get("USERPROFILE", "").strip()
    home = Path(user_profile) if user_profile else Path.home()
    return home / "Videos" / "ShortsStudio"


def resolve_ffmpeg_dir(app_root: Path | None = None) -> Path:
    """Resolve directory containing ffmpeg.exe and ffprobe.exe."""
    env_dir = os.environ.get("SHORTS_STUDIO_FFMPEG_DIR", "").strip()
    if env_dir:
        return Path(env_dir)
    root = app_root.resolve() if app_root is not None else get_app_root()
    return root / "vendor" / "ffmpeg"


def resolve_models_dir(app_root: Path | None = None) -> Path:
    """Resolve directory containing ONNX models (silero_vad, paraformer, etc.)."""
    env_dir = os.environ.get("SHORTS_STUDIO_MODELS_DIR", "").strip()
    if env_dir:
        return Path(env_dir)
    root = app_root.resolve() if app_root is not None else get_app_root()
    if (root / "models").is_dir():
        return root / "models"
    return root / "vendor" / "models"


def resolve_fonts_dirs(app_root: Path | None = None) -> list[Path]:
    """Return candidate directories containing runtime CJK fonts."""
    root = app_root.resolve() if app_root is not None else get_app_root()
    return [root / "ui" / "fonts", root / "vendor" / "fonts"]


def settings_file_path(data_dir: Path | None = None) -> Path:
    resolved_data = data_dir if data_dir is not None else resolve_data_dir()
    return resolved_data / "settings.json"


def load_settings(data_dir: Path | None = None) -> AppSettings:
    """Load settings.json from the resolved data directory, returning defaults if absent."""
    path = settings_file_path(data_dir)
    if not path.is_file():
        return AppSettings(portable_mode=is_portable_mode())
    raw = json.loads(path.read_text(encoding="utf-8"))
    return AppSettings.model_validate(raw)


def save_settings(settings: AppSettings, data_dir: Path | None = None) -> Path:
    """Persist settings.json atomically into data_dir."""
    path = settings_file_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(".json.tmp")
    tmp_path.write_text(
        json.dumps(settings.model_dump(mode="json"), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    os.replace(tmp_path, path)
    return path


def validate_relative_path(value: str) -> str:
    """Ensure value is a non-empty relative path with no '..' traversal or drive prefix."""
    if not value or not value.strip():
        raise PathTraversalError("路徑不可為空")
    if _ABS_PATH_RE.match(value):
        raise PathTraversalError(f"不允許絕對路徑或磁碟代號：{value!r}")
    normalized = value.replace("\\", "/")
    parts = PurePosixPath(normalized).parts
    if ".." in parts:
        raise PathTraversalError(f"不允許 '..' 目錄穿越路徑：{value!r}")
    return normalized


def safe_join(base_dir: Path, rel_path: str) -> Path:
    """Join a validated relative path onto base_dir, verifying containment."""
    clean_rel = validate_relative_path(rel_path)
    base_resolved = base_dir.resolve()
    target = (base_resolved / clean_rel).resolve()
    if target != base_resolved and not target.is_relative_to(base_resolved):
        raise PathTraversalError(f"路徑超出允許目錄範圍：{rel_path!r}")
    return target
