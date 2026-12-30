"""Smoke tests for CLI and engine architectural boundaries."""

from __future__ import annotations

import ast
import json
from pathlib import Path

from shorts_studio import __version__
from shorts_studio.cli import main

FORBIDDEN_UI_PREFIXES = (
    "tkinter",
    "customtkinter",
    "webview",
    "pywebview",
    "PyQt",
    "PySide",
    "tauri",
    "ext_apps",
)


def test_version_flag(capsys) -> None:
    rc = main(["--version"])
    captured = capsys.readouterr()
    assert rc == 0
    assert captured.out.strip() == f"shorts-studio-engine {__version__}"


def test_doctor_json(capsys) -> None:
    rc = main(["doctor", "--json"])
    captured = capsys.readouterr()
    assert rc == 0
    data = json.loads(captured.out)
    assert data["engine_version"] == __version__
    assert "python" in data
    assert "ffmpeg" in data
    assert "models" in data


def test_engine_does_not_import_ui_packages() -> None:
    pkg_root = Path(__file__).resolve().parents[1] / "shorts_studio"
    py_files = list(pkg_root.rglob("*.py"))
    assert py_files

    violations: list[str] = []
    for path in py_files:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    if top in FORBIDDEN_UI_PREFIXES:
                        violations.append(f"{path.relative_to(pkg_root)}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                top = node.module.split(".")[0]
                if top in FORBIDDEN_UI_PREFIXES:
                    violations.append(f"{path.relative_to(pkg_root)}: from {node.module}")

    assert not violations, f"Engine must not import UI packages: {violations}"
