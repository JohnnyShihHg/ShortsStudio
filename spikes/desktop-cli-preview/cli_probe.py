"""CLI runtime probe & graceful fallback spike for claude / codex / gemini."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from typing import Any

OFFICIAL_CLIS = ("claude", "codex", "gemini")


def probe_cli(name: str, *, binary_override: str | None = None) -> dict[str, Any]:
    target = binary_override or name
    resolved = shutil.which(target)
    if not resolved:
        return {
            "name": name,
            "available": False,
            "path": None,
            "reason": "NOT_FOUND",
            "fallback_mode": "manual_deterministic",
        }
    return {
        "name": name,
        "available": True,
        "path": resolved,
        "reason": "OK",
        "fallback_mode": None,
    }


def probe_all_clis() -> dict[str, dict[str, Any]]:
    return {name: probe_cli(name) for name in OFFICIAL_CLIS}


def run_cli_or_mock(
    *,
    provider: str,
    prompt: str,
    engine_url: str,
    token: str,
    binary_override: str | None = None,
    command_override: list[str] | None = None,
    timeout_s: int = 15,
) -> dict[str, Any]:
    env = os.environ.copy()
    env["SHORTS_STUDIO_ENGINE_URL"] = engine_url
    env["SHORTS_STUDIO_TOKEN"] = token

    if command_override is not None:
        cmd = list(command_override)
    else:
        info = probe_cli(provider, binary_override=binary_override)
        if not info["available"]:
            return info
        cmd = [str(info["path"]), "-p", prompt]

    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        timeout=timeout_s,
        check=False,
    )
    out = proc.stdout.strip()
    parsed: dict[str, Any] = {}
    if out:
        try:
            parsed = json.loads(out)
        except json.JSONDecodeError:
            parsed = {"raw_stdout": out}
    return {
        "name": provider,
        "available": True,
        "returncode": proc.returncode,
        "stderr": proc.stderr.strip(),
        **parsed,
    }
