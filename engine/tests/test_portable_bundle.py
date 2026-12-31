"""TDD tests for P1-13: Portable bundle layout, _internal scan, and isolated runtime."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any

import psutil

REPO_ROOT = Path(__file__).resolve().parents[2]
BUNDLE_DIR = REPO_ROOT / "dist" / "ShortsStudio_Portable"

FORBIDDEN_DEV_MODULES: tuple[str, ...] = (
    "torch",
    "tensorflow",
    "pytest",
    "edge_tts",
    "tkinter",
    "customtkinter",
    "pyright",
    "ruff",
    "pyinstaller",
)


def _isolated_env() -> dict[str, str]:
    env: dict[str, str] = {}
    for key, val in os.environ.items():
        upper = key.upper()
        if upper.startswith(("PYTHON", "UV_", "NODE")):
            continue
        env[key] = val
    env["PATH"] = r"C:\Windows\System32;C:\Windows"
    env.pop("SHORTS_STUDIO_DATA_DIR", None)
    env.pop("SHORTS_STUDIO_PROJECTS_DIR", None)
    env.pop("SHORTS_STUDIO_FFMPEG_DIR", None)
    env.pop("SHORTS_STUDIO_MODELS_DIR", None)
    env.pop("SHORTS_STUDIO_PORTABLE", None)
    return env


def _http_req(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    json_body: dict[str, Any] | None = None,
) -> tuple[int, bytes]:
    hdrs = dict(headers or {})
    data = None
    if json_body is not None:
        data = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json; charset=utf-8")
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=10) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def test_portable_bundle_structure_and_settings() -> None:
    assert BUNDLE_DIR.is_dir(), f"Portable bundle directory missing: {BUNDLE_DIR}"

    required_files = [
        "ShortsStudio.exe",
        "ShortsStudio-CLI.cmd",
        "engine/shorts-studio-engine.exe",
        "ui/index.html",
        "ui/fonts/NotoSansTC-Bold.otf",
        "vendor/ffmpeg/ffmpeg.exe",
        "vendor/ffmpeg/ffprobe.exe",
        "models/silero_vad.onnx",
        "models/paraformer-zh-int8/model.int8.onnx",
        "series/ebc-ai-story.yaml",
        "workflows/ai-story-short-v1.yaml",
        "taxonomies/ai-story.yaml",
        "templates/capcut/cc-9.9/draft_content.json",
        "plugin/skills/story-narration/SKILL.md",
        "data/settings.json",
    ]
    for rel in required_files:
        target = BUNDLE_DIR / rel
        assert target.is_file(), f"Missing portable bundle file: {target}"

    required_dirs = [
        "engine/_internal",
        "data/projects",
    ]
    for rel in required_dirs:
        target = BUNDLE_DIR / rel
        assert target.is_dir(), f"Missing portable bundle directory: {target}"

    settings = json.loads((BUNDLE_DIR / "data" / "settings.json").read_text(encoding="utf-8"))
    assert settings.get("portable_mode") is True


def test_portable_internal_runtime_dependencies_and_zero_forbidden_modules() -> None:
    internal_dir = BUNDLE_DIR / "engine" / "_internal"
    assert internal_dir.is_dir(), f"Missing _internal directory: {internal_dir}"

    all_files = [p for p in internal_dir.rglob("*") if p.is_file()]
    names_lower = {p.name.lower() for p in all_files}

    assert "onnxruntime.dll" in names_lower, "onnxruntime.dll missing from _internal"
    assert "sherpa-onnx-c-api.dll" in names_lower, "sherpa-onnx-c-api.dll missing from _internal"
    assert "sherpa-onnx-cxx-api.dll" in names_lower, (
        "sherpa-onnx-cxx-api.dll missing from _internal"
    )
    assert any(name.startswith("_sherpa_onnx") and name.endswith(".pyd") for name in names_lower), (
        "_sherpa_onnx*.pyd missing from _internal"
    )

    opencc_dicts = list((internal_dir / "opencc" / "dictionary").rglob("*"))
    assert any(p.is_file() for p in opencc_dicts), "opencc dictionary data missing from _internal"

    # Check top-level entries, dist-info metadata, and direct module files for forbidden modules
    violations: list[str] = []
    forbidden_set = set(FORBIDDEN_DEV_MODULES)

    for entry in internal_dir.iterdir():
        lname = entry.name.lower()
        stem = entry.stem.lower()
        if lname in forbidden_set or stem in forbidden_set:
            violations.append(str(entry.relative_to(internal_dir)))
            continue
        for mod in forbidden_set:
            if (
                lname.startswith(f"{mod}-")
                or lname.startswith(f"{mod}_")
                or lname.startswith(f"{mod}.")
            ):
                violations.append(str(entry.relative_to(internal_dir)))
                break

    for p in all_files:
        rel_parts = [part.lower() for part in p.relative_to(internal_dir).parts]
        for mod in forbidden_set:
            if mod in rel_parts:
                violations.append(str(p.relative_to(internal_dir)))
                break

    assert not violations, f"Forbidden dev modules found in _internal: {sorted(set(violations))}"


def test_isolated_temp_bundle_doctor_and_serve_lifecycle() -> None:
    assert BUNDLE_DIR.is_dir(), f"Portable bundle directory missing: {BUNDLE_DIR}"

    iso_root = Path(tempfile.gettempdir()) / f"ShortsStudio_Isolated_Test_{uuid.uuid4().hex[:10]}"
    shutil.copytree(BUNDLE_DIR, iso_root)
    env = _isolated_env()
    engine_exe = iso_root / "engine" / "shorts-studio-engine.exe"
    assert engine_exe.is_file()

    proc: subprocess.Popen[str] | None = None
    try:
        # 1. Verify `doctor --json` in isolated environment
        doc_res = subprocess.run(
            [str(engine_exe), "doctor", "--json"],
            cwd=str(iso_root),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
            check=False,
        )
        assert doc_res.returncode == 0, f"doctor failed: stderr={doc_res.stderr}"
        report = json.loads(doc_res.stdout)
        assert report["ffmpeg"]["ffmpeg_exists"] is True
        assert report["ffmpeg"]["ffprobe_exists"] is True
        assert report["models"]["silero_vad_exists"] is True
        assert report["models"]["paraformer_exists"] is True
        assert report["portable"]["is_portable"] is True

        # 2. Verify `serve` startup, UI, health/RSS, state, tools, and clean shutdown
        token = f"iso-tok-{uuid.uuid4().hex[:12]}"
        proc = subprocess.Popen(
            [
                str(engine_exe),
                "serve",
                "--port",
                "0",
                "--token",
                token,
                "--ui-dir",
                str(iso_root / "ui"),
                "--data-dir",
                str(iso_root / "data"),
            ],
            cwd=str(iso_root),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
        )
        assert proc.stdout is not None
        ready_line = proc.stdout.readline().strip()
        assert ready_line, (
            f"serve emitted no ready JSON; stderr={proc.stderr.read() if proc.stderr else ''}"
        )
        ready = json.loads(ready_line)
        assert ready["status"] == "ready"
        port = int(ready["port"])
        pid = int(ready["pid"])
        assert port > 0

        st_ui, raw_ui = _http_req(f"http://127.0.0.1:{port}/?token={token}")
        assert st_ui == 200
        assert b"<html" in raw_ui.lower()

        st_h, raw_h = _http_req(
            f"http://127.0.0.1:{port}/api/health",
            headers={"X-Studio-Token": token},
        )
        assert st_h == 200
        health = json.loads(raw_h.decode("utf-8"))
        assert health["status"] == "ok"
        assert float(health["rss_mb"]) <= 150.0

        st_s, raw_s = _http_req(
            f"http://127.0.0.1:{port}/api/state",
            headers={"X-Studio-Token": token},
        )
        assert st_s == 200
        state_payload = json.loads(raw_s.decode("utf-8"))
        assert "projects" in state_payload

        st_lp, raw_lp = _http_req(
            f"http://127.0.0.1:{port}/api/tools/list_projects",
            method="POST",
            headers={"X-Studio-Token": token},
            json_body={},
        )
        assert st_lp == 200
        lp_payload = json.loads(raw_lp.decode("utf-8"))
        assert lp_payload.get("isError") is False

        st_down, raw_down = _http_req(
            f"http://127.0.0.1:{port}/api/shutdown",
            method="POST",
            headers={"X-Studio-Token": token},
            json_body={},
        )
        assert st_down == 200
        assert json.loads(raw_down.decode("utf-8"))["status"] == "shutting_down"
        assert proc.wait(timeout=15) == 0
        assert not psutil.pid_exists(pid), f"Orphan process {pid} still alive after shutdown"
    finally:
        if proc is not None and proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)
        shutil.rmtree(iso_root, ignore_errors=True)
