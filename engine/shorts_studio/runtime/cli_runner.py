"""On-demand official CLI runner (`claude` / `codex` / `gemini`) with graceful fallback."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from shorts_studio.core.settings import get_app_root

OFFICIAL_CLIS: tuple[str, ...] = ("claude", "codex", "gemini")


def probe_cli(name: str, *, binary_override: str | None = None) -> dict[str, Any]:
    """Detect whether an official CLI binary is available on PATH."""
    target = binary_override or name
    resolved = shutil.which(target)
    if not resolved:
        return {
            "name": name,
            "available": False,
            "path": None,
            "reason": "CLI_NOT_FOUND",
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


def _select_provider(preferred: str = "auto") -> dict[str, Any]:
    if preferred != "auto":
        return probe_cli(preferred)
    for name in OFFICIAL_CLIS:
        info = probe_cli(name)
        if info["available"]:
            return info
    return {
        "name": "auto",
        "available": False,
        "path": None,
        "reason": "CLI_NOT_FOUND",
        "fallback_mode": "manual_deterministic",
    }


def _build_mcp_command() -> tuple[str, list[str]]:
    if getattr(sys, "frozen", False):
        return str(Path(sys.executable).resolve()), ["mcp"]
    return sys.executable, ["-m", "shorts_studio.mcp.server"]


def _load_skills_summary(app_root: Path) -> str:
    skills_dir = app_root / "plugin" / "skills"
    if not skills_dir.is_dir():
        return ""
    chunks: list[str] = []
    for skill_md in sorted(skills_dir.glob("*/SKILL.md")):
        try:
            chunks.append(f"## {skill_md.parent.name}\n{skill_md.read_text(encoding='utf-8')}")
        except OSError:
            continue
    return "\n\n".join(chunks)


class CliRunner:
    """Invoke official AI CLI on demand with MCP proxy env and clean subprocess disposal."""

    def __init__(self, *, app_root: Path | None = None) -> None:
        self.app_root = app_root if app_root is not None else get_app_root()

    def run_prompt(
        self,
        *,
        prompt: str,
        provider: str = "auto",
        engine_url: str,
        token: str,
        context: list[dict[str, Any]] | None = None,
        project_dir: Path | None = None,
        binary_override: str | None = None,
        command_override: list[str] | None = None,
        timeout_s: int = 120,
    ) -> dict[str, Any]:
        if command_override is not None:
            cmd = list(command_override)
            provider_name = provider
            resolved_path: str | None = cmd[0] if cmd else None
        else:
            info = (
                probe_cli(provider, binary_override=binary_override)
                if binary_override is not None or provider != "auto"
                else _select_provider("auto")
            )
            if not info["available"]:
                return info
            provider_name = str(info["name"])
            resolved_path = str(info["path"])
            cmd = [resolved_path]

        env = os.environ.copy()
        env["SHORTS_STUDIO_ENGINE_URL"] = engine_url
        env["SHORTS_STUDIO_TOKEN"] = token
        if project_dir is not None:
            env["SHORTS_STUDIO_PROJECT_DIR"] = str(project_dir)

        mcp_cmd, mcp_args = _build_mcp_command()
        mcp_cfg = {
            "mcpServers": {
                "shorts-studio": {
                    "command": mcp_cmd,
                    "args": mcp_args,
                    "env": {
                        "SHORTS_STUDIO_ENGINE_URL": engine_url,
                        "SHORTS_STUDIO_TOKEN": token,
                    },
                }
            }
        }

        context_text = ""
        if context:
            context_text = "\n[目前工作台上下文]\n" + json.dumps(context, ensure_ascii=False) + "\n"
        skills_text = _load_skills_summary(self.app_root)
        full_prompt = prompt + context_text
        if skills_text and command_override is None:
            full_prompt = f"{skills_text}\n\n---\n{full_prompt}"

        with tempfile.TemporaryDirectory(prefix="ss_cli_") as tmp_dir:
            cfg_path = Path(tmp_dir) / "mcp.json"
            cfg_path.write_text(
                json.dumps(mcp_cfg, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

            run_cmd = list(cmd)
            if command_override is None:
                if provider_name == "claude":
                    run_cmd.extend(
                        [
                            "-p",
                            full_prompt,
                            "--mcp-config",
                            str(cfg_path),
                            "--output-format",
                            "json",
                        ]
                    )
                elif provider_name == "codex":
                    run_cmd.extend(["exec", full_prompt])
                else:
                    run_cmd.extend(["-p", full_prompt])

            try:
                proc = subprocess.run(
                    run_cmd,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    env=env,
                    timeout=timeout_s,
                    check=False,
                )
            except subprocess.TimeoutExpired:
                return {
                    "name": provider_name,
                    "available": True,
                    "returncode": -1,
                    "reason": "TIMEOUT",
                    "fallback_mode": "manual_deterministic",
                    "stderr": "CLI 執行逾時，已自動中止釋放資源。",
                }
            except OSError as exc:
                return {
                    "name": provider_name,
                    "available": False,
                    "reason": "LAUNCH_FAILED",
                    "fallback_mode": "manual_deterministic",
                    "stderr": str(exc),
                }

        stdout_text = (proc.stdout or "").strip()
        stderr_text = (proc.stderr or "").strip()
        lower_err = stderr_text.lower()
        if proc.returncode != 0 and any(
            kw in lower_err for kw in ("not logged in", "unauthorized", "login", "authenticate")
        ):
            return {
                "name": provider_name,
                "available": False,
                "path": resolved_path,
                "returncode": proc.returncode,
                "reason": "NOT_AUTHENTICATED",
                "fallback_mode": "manual_deterministic",
                "stderr": stderr_text,
            }

        parsed: dict[str, Any] = {}
        if stdout_text:
            try:
                obj = json.loads(stdout_text)
                if isinstance(obj, dict):
                    parsed = obj
                else:
                    parsed = {"result": obj}
            except json.JSONDecodeError:
                parsed = {"raw_stdout": stdout_text}

        return {
            "name": provider_name,
            "available": True,
            "returncode": proc.returncode,
            "reason": "OK" if proc.returncode == 0 else "CLI_ERROR",
            "stderr": stderr_text,
            **parsed,
        }
