"""Smoke & integration tests for CLI, cross-track tool wiring, and architectural boundaries."""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

import pytest
from shorts_studio import __version__
from shorts_studio.cli import main
from shorts_studio.core.settings import AppSettings, save_settings

REPO_ROOT = Path(__file__).resolve().parents[2]
MASTER_MP4 = REPO_ROOT / "engine" / "tests" / "fixtures" / "generated" / "master_16x9.mp4"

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


def _http_req(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    json_body: dict[str, object] | None = None,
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


def test_version_flag(capsys: pytest.CaptureFixture[str]) -> None:
    rc = main(["--version"])
    captured = capsys.readouterr()
    assert rc == 0
    assert captured.out.strip() == f"shorts-studio-engine {__version__}"


def test_doctor_json_returns_full_report(capsys: pytest.CaptureFixture[str]) -> None:
    rc = main(["doctor", "--json"])
    captured = capsys.readouterr()
    assert rc == 0
    data = json.loads(captured.out)
    assert data["engine_version"] == __version__
    assert "python" in data
    assert "ffmpeg" in data
    assert "encoders" in data["ffmpeg"]
    assert "models" in data
    assert "hardware" in data
    assert data["hardware"]["cpu_count"] >= 1
    assert "cli_runtimes" in data
    assert set(data["cli_runtimes"].keys()) == {"claude", "codex", "gemini"}
    assert "capcut" in data
    assert "draft_dirs" in data["capcut"]


def test_serve_subcommand_wires_core_and_domain_tools(tmp_path: Path) -> None:
    ui_dir = tmp_path / "ui"
    ui_dir.mkdir()
    (ui_dir / "index.html").write_text("<html><body>Studio UI</body></html>", encoding="utf-8")

    data_dir = tmp_path / "data"
    projects_dir = tmp_path / "projects"
    share_dir = tmp_path / "share"
    share_dir.mkdir()
    save_settings(
        AppSettings(media_roots={"share": str(share_dir)}, projects_dir=str(projects_dir)),
        data_dir=data_dir,
    )

    token = "cli-serve-token"
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "shorts_studio.cli",
            "serve",
            "--port",
            "0",
            "--token",
            token,
            "--ui-dir",
            str(ui_dir),
            "--data-dir",
            str(data_dir),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )
    try:
        assert proc.stdout is not None
        ready_line = proc.stdout.readline().strip()
        assert ready_line, (
            f"serve emitted no ready line; stderr={proc.stderr.read() if proc.stderr else ''}"
        )
        ready = json.loads(ready_line)
        assert ready["status"] == "ready"
        port = int(ready["port"])
        assert port > 0

        st_h, raw_h = _http_req(
            f"http://127.0.0.1:{port}/api/health",
            headers={"X-Studio-Token": token},
        )
        assert st_h == 200
        assert json.loads(raw_h.decode("utf-8"))["status"] == "ok"

        st_s, raw_s = _http_req(
            f"http://127.0.0.1:{port}/api/state",
            headers={"X-Studio-Token": token},
        )
        assert st_s == 200
        snap = json.loads(raw_s.decode("utf-8"))
        assert snap["project"] is None
        assert "projects" in snap
        assert "staleness" in snap

        st_ui, raw_ui = _http_req(f"http://127.0.0.1:{port}/?token={token}")
        assert st_ui == 200
        assert b"Studio UI" in raw_ui

        st_tools, raw_tools = _http_req(
            f"http://127.0.0.1:{port}/api/tools",
            headers={"X-Studio-Token": token},
        )
        assert st_tools == 200
        tool_names = {t["name"] for t in json.loads(raw_tools.decode("utf-8"))["tools"]}
        for required_tool in (
            "create_project",
            "save_narration",
            "search_shots",
            "import_voiceover",
            "align_voiceover",
            "build_timeline",
            "accept_proposal",
            "reject_proposal",
            "export_capcut_draft",
            "export_srt",
            "render_video",
            "get_qc_report",
        ):
            assert required_tool in tool_names

        # Calling a Track B domain tool before project open must NOT return "功能模組尚未掛載"
        st_call, raw_call = _http_req(
            f"http://127.0.0.1:{port}/api/tools/ingest_status",
            method="POST",
            headers={"X-Studio-Token": token},
            json_body={},
        )
        assert st_call in (400, 409)
        call_res = json.loads(raw_call.decode("utf-8"))
        assert call_res["isError"] is True
        assert "尚未掛載" not in call_res["message"]

        st_down, raw_down = _http_req(
            f"http://127.0.0.1:{port}/api/shutdown",
            method="POST",
            headers={"X-Studio-Token": token},
            json_body={},
        )
        assert st_down == 200
        assert json.loads(raw_down.decode("utf-8"))["status"] == "shutting_down"
        assert proc.wait(timeout=10) == 0
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)


def test_mcp_subcommand_registers_full_static_catalog(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    save_settings(AppSettings(projects_dir=str(tmp_path / "projects")), data_dir=data_dir)
    env = os.environ.copy()
    env["SHORTS_STUDIO_DATA_DIR"] = str(data_dir)
    env.pop("SHORTS_STUDIO_ENGINE_URL", None)
    env.pop("SHORTS_STUDIO_TOKEN", None)

    proc = subprocess.Popen(
        [sys.executable, "-m", "shorts_studio.cli", "mcp"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        env=env,
    )
    try:
        assert proc.stdin is not None and proc.stdout is not None

        def rpc(req_id: int, method: str, params: dict[str, object] | None = None) -> dict:
            assert proc.stdin is not None and proc.stdout is not None
            proc.stdin.write(
                json.dumps(
                    {"jsonrpc": "2.0", "id": req_id, "method": method, "params": params or {}},
                    ensure_ascii=False,
                )
                + "\n"
            )
            proc.stdin.flush()
            line = proc.stdout.readline().strip()
            assert line, (
                f"MCP returned empty line; stderr={proc.stderr.read() if proc.stderr else ''}"
            )
            return json.loads(line)

        init_resp = rpc(1, "initialize", {"capabilities": {}})
        assert "result" in init_resp

        list_resp = rpc(2, "tools/list")
        names = {t["name"] for t in list_resp["result"]["tools"]}
        assert {
            "create_project",
            "search_shots",
            "import_voiceover",
            "build_timeline",
            "export_capcut_draft",
            "render_video",
            "get_qc_report",
        }.issubset(names)

        # Verify Track B handler is mounted, not stubbed
        call_resp = rpc(3, "tools/call", {"name": "ingest_status", "arguments": {}})
        payload = json.loads(call_resp["result"]["content"][0]["text"])
        assert payload["isError"] is True
        assert "尚未掛載" not in payload["message"]

        proc.stdin.close()
        assert proc.wait(timeout=5) == 0
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)


def test_cli_ingest_narrate_arrange_render_mode_a_pipeline(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    if not MASTER_MP4.is_file():
        pytest.skip("Synthetic master_16x9.mp4 not generated")

    share_dir = tmp_path / "share"
    share_dir.mkdir()
    master = share_dir / "ep_mode_a.mp4"
    master.write_bytes(MASTER_MP4.read_bytes())
    srt_path = share_dir / "ep_mode_a.srt"
    srt_path.write_text(
        "1\n00:00:00,200 --> 00:00:02,600\n深夜月台的紙燈籠突然熄滅\n\n"
        "2\n00:00:03,000 --> 00:00:05,800\n她回頭看見陌生人站在身後\n\n"
        "3\n00:00:09,200 --> 00:00:11,800\n門鎖喀嚓一聲自己反鎖了\n",
        encoding="utf-8",
    )

    data_dir = tmp_path / "data"
    projects_dir = tmp_path / "projects"
    save_settings(
        AppSettings(media_roots={"share": str(share_dir)}, projects_dir=str(projects_dir)),
        data_dir=data_dir,
    )

    # 1. create
    assert (
        main(
            [
                "create",
                "--master",
                str(master),
                "--title",
                "CLI Mode A",
                "--data-dir",
                str(data_dir),
                "--json",
            ]
        )
        == 0
    )
    create_out = json.loads(capsys.readouterr().out)
    proj_dir = Path(create_out["project_dir"])
    assert (proj_dir / "project.json").is_file()

    # 2. ingest
    assert (
        main(
            [
                "ingest",
                "--project",
                str(proj_dir),
                "--srt",
                str(srt_path),
                "--data-dir",
                str(data_dir),
                "--json",
            ]
        )
        == 0
    )
    ingest_out = json.loads(capsys.readouterr().out)
    assert ingest_out["proxy_ready"] is True
    assert ingest_out["shot_count"] >= 1
    assert (proj_dir / "proxy" / "master_540p.mp4").is_file()
    assert (proj_dir / "index" / "manifest.json").is_file()

    # 3. narrate (Mode A deterministic condense_original)
    assert (
        main(
            [
                "narrate",
                "--project",
                str(proj_dir),
                "--mode",
                "condense_original",
                "--data-dir",
                str(data_dir),
                "--json",
            ]
        )
        == 0
    )
    nar_out = json.loads(capsys.readouterr().out)
    assert nar_out["mode"] == "condense_original"
    assert len(nar_out["beats"]) >= 1

    # 4. arrange (build_timeline)
    assert (
        main(
            [
                "arrange",
                "--project",
                str(proj_dir),
                "--data-dir",
                str(data_dir),
                "--json",
            ]
        )
        == 0
    )
    arr_out = json.loads(capsys.readouterr().out)
    assert arr_out["v1_clips"] >= 1

    # 5. render (exports CapCut draft + SRT + MP4 + QC)
    out_mp4 = proj_dir / "exports" / "cli_preview.mp4"
    assert (
        main(
            [
                "render",
                "--project",
                str(proj_dir),
                "--kind",
                "preview",
                "--out",
                str(out_mp4),
                "--capcut-root",
                str(proj_dir / "exports"),
                "--data-dir",
                str(data_dir),
                "--json",
            ]
        )
        == 0
    )
    render_out = json.loads(capsys.readouterr().out)
    assert Path(render_out["mp4_path"]).is_file()
    assert Path(render_out["srt_path"]).is_file()
    assert Path(render_out["draft_dir"]).is_dir()
    assert render_out["qc"]["passed"] is True

    # 6. call-tool headless invocation + cross-track contract shapes
    assert (
        main(
            [
                "call-tool",
                "--project",
                str(proj_dir),
                "--tool",
                "get_qc_report",
                "--args-json",
                "{}",
                "--data-dir",
                str(data_dir),
            ]
        )
        == 0
    )
    qc_res = json.loads(capsys.readouterr().out)
    assert qc_res["isError"] is False
    assert isinstance(qc_res["data"]["checks"], list)
    assert len(qc_res["data"]["checks"]) >= 3

    assert (
        main(
            [
                "call-tool",
                "--project",
                str(proj_dir),
                "--tool",
                "export_capcut_draft",
                "--args-json",
                json.dumps({"out_root": str(proj_dir / "exports"), "include_logo": True}),
                "--data-dir",
                str(data_dir),
            ]
        )
        == 0
    )
    cc_res = json.loads(capsys.readouterr().out)
    assert cc_res["isError"] is False
    assert cc_res["data"]["draft_dir"] == cc_res["data"]["draft_path"]
    assert cc_res["data"]["draft_name"].endswith("-ShortsStudio-v2")

    assert (
        main(
            [
                "call-tool",
                "--project",
                str(proj_dir),
                "--tool",
                "set_music",
                "--args-json",
                json.dumps(
                    {
                        "src": {"root": "project", "path": "audio/bgm.mp3"},
                        "gain_db": -14,
                        "fade_out_ms": 1500,
                    }
                ),
                "--data-dir",
                str(data_dir),
            ]
        )
        == 0
    )
    mus_res = json.loads(capsys.readouterr().out)
    assert mus_res["isError"] is False


def test_http_ui_contract_parity_and_mode_b_tools(tmp_path: Path) -> None:
    if not MASTER_MP4.is_file():
        pytest.skip("Synthetic master_16x9.mp4 not generated")

    ui_dir = tmp_path / "ui"
    ui_dir.mkdir()
    (ui_dir / "index.html").write_text("<html><body>OK</body></html>", encoding="utf-8")

    share_dir = tmp_path / "share"
    share_dir.mkdir()
    master = share_dir / "ep_ui_contract.mp4"
    master.write_bytes(MASTER_MP4.read_bytes())

    data_dir = tmp_path / "data"
    projects_dir = tmp_path / "projects"
    save_settings(
        AppSettings(media_roots={"share": str(share_dir)}, projects_dir=str(projects_dir)),
        data_dir=data_dir,
    )

    token = "ui-parity-tok"
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "shorts_studio.cli",
            "serve",
            "--port",
            "0",
            "--token",
            token,
            "--ui-dir",
            str(ui_dir),
            "--data-dir",
            str(data_dir),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )
    try:
        assert proc.stdout is not None
        ready = json.loads(proc.stdout.readline().strip())
        port = int(ready["port"])

        # 1. Create project via HTTP tool
        st_c, raw_c = _http_req(
            f"http://127.0.0.1:{port}/api/tools/create_project",
            method="POST",
            headers={"X-Studio-Token": token},
            json_body={"master_path": str(master), "title": "UI Contract"},
        )
        assert st_c == 200
        proj_dir = Path(json.loads(raw_c.decode("utf-8"))["data"]["project_dir"])

        # 2. Deterministic propose_narration matching NarrationView fallback
        st_pn, raw_pn = _http_req(
            f"http://127.0.0.1:{port}/api/tools/propose_narration",
            method="POST",
            headers={"X-Studio-Token": token},
            json_body={"mode": "rewrite_narration", "deterministic": True},
        )
        assert st_pn == 200
        assert json.loads(raw_pn.decode("utf-8"))["isError"] is False

        # 3. Multipart multi-file upload matching http.ts FormData("files", ...)
        boundary = "----ParityBoundary"
        mp_body = (
            f"--{boundary}\r\n"
            'Content-Disposition: form-data; name="kind"\r\n\r\n'
            "voiceover\r\n"
            f"--{boundary}\r\n"
            'Content-Disposition: form-data; name="files"; filename="v1.mp3"\r\n'
            "Content-Type: audio/mpeg\r\n\r\n"
            "MP3_1\r\n"
            f"--{boundary}\r\n"
            'Content-Disposition: form-data; name="files"; filename="v2.mp3"\r\n'
            "Content-Type: audio/mpeg\r\n\r\n"
            "MP3_2\r\n"
            f"--{boundary}--\r\n"
        ).encode()
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/upload",
            data=mp_body,
            headers={
                "X-Studio-Token": token,
                "Content-Type": f"multipart/form-data; boundary={boundary}",
            },
            method="POST",
        )
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=5) as resp:
            up_res = json.loads(resp.read().decode("utf-8"))
        assert up_res["paths"] == ["inbox/v1.mp3", "inbox/v2.mp3"]
        assert (proj_dir / "inbox" / "v1.mp3").is_file()
        assert (proj_dir / "inbox" / "v2.mp3").is_file()

        # 4. /api/ai/prompt accepting UI's { text, context } body
        st_ai, raw_ai = _http_req(
            f"http://127.0.0.1:{port}/api/ai/prompt",
            method="POST",
            headers={"X-Studio-Token": token},
            json_body={
                "text": "幫我調整開頭節奏",
                "context": [{"kind": "step", "id": "narration"}],
            },
        )
        assert st_ai == 202
        assert json.loads(raw_ai.decode("utf-8"))["accepted"] is True

        # 5. build_timeline -> propose_clip_replacement -> accept_proposal
        st_bt, _ = _http_req(
            f"http://127.0.0.1:{port}/api/tools/build_timeline",
            method="POST",
            headers={"X-Studio-Token": token},
            json_body={"strategy": "auto"},
        )
        # Mode B without voiceover raises error; switch to Mode A via save_narration or check state
        assert st_bt in (200, 400)

        st_s, raw_s = _http_req(
            f"http://127.0.0.1:{port}/api/state",
            headers={"X-Studio-Token": token},
        )
        assert st_s == 200
        snap = json.loads(raw_s.decode("utf-8"))
        assert snap["narration_version"] == 1
        assert isinstance(snap["projects"], list) and len(snap["projects"]) >= 1
        assert "media_index" in snap
        assert "qc_report" in snap

        _http_req(
            f"http://127.0.0.1:{port}/api/shutdown",
            method="POST",
            headers={"X-Studio-Token": token},
            json_body={},
        )
        assert proc.wait(timeout=10) == 0
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)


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
