"""Comprehensive environment diagnostics helper consumed by `cli.py doctor`."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from shorts_studio import __version__
from shorts_studio.core.settings import (
    get_app_root,
    is_portable_mode,
    load_settings,
    resolve_data_dir,
    resolve_ffmpeg_dir,
    resolve_models_dir,
    resolve_projects_dir,
)
from shorts_studio.hw.probe import probe_hardware
from shorts_studio.runtime.cli_runner import probe_all_clis


def collect_doctor_report(
    *,
    app_root: Path | None = None,
    data_dir: Path | None = None,
) -> dict[str, Any]:
    """Collect full diagnostic report for CLI `doctor --json` and `/api/health`."""
    root = app_root.resolve() if app_root is not None else get_app_root()
    resolved_data = data_dir if data_dir is not None else resolve_data_dir(root)
    settings = load_settings(resolved_data)
    projects_dir = resolve_projects_dir(settings, app_root=root, data_dir=resolved_data)
    ffmpeg_dir = resolve_ffmpeg_dir(root)
    models_dir = resolve_models_dir(root)

    hw = probe_hardware(ffmpeg_dir=ffmpeg_dir, models_dir=models_dir, settings=settings)

    return {
        "engine_version": __version__,
        "python": {
            "executable": sys.executable,
            "version": sys.version.split()[0],
        },
        "portable": {
            "is_portable": is_portable_mode(root),
            "app_root": str(root),
            "data_dir": str(resolved_data),
            "projects_dir": str(projects_dir),
        },
        "hardware": {
            "cpu_count": hw["cpu_count"],
            "memory": hw["memory"],
        },
        "ffmpeg": hw["ffmpeg"],
        "models": hw["models"],
        "capcut": hw["capcut"],
        "media_roots": dict(settings.media_roots),
        "cli_runtimes": probe_all_clis(),
    }
