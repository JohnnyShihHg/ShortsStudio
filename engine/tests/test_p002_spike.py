"""P0-02 TDD spike tests: HTTP Range 206, ToolRegistry/MCP parity, CLI bridge, launcher, preview."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import psutil

REPO_ROOT = Path(__file__).resolve().parents[2]
SPIKE_DIR = REPO_ROOT / "spikes" / "desktop-cli-preview"
SERVER_SCRIPT = SPIKE_DIR / "server_spike.py"
MOCK_CLI_SCRIPT = SPIKE_DIR / "mock_cli.py"
PREVIEW_HTML = SPIKE_DIR / "preview.html"
PROTOTYPE_CS = SPIKE_DIR / "ShortsStudioPrototype.cs"
MASTER_MP4 = REPO_ROOT / "engine" / "tests" / "fixtures" / "generated" / "master_16x9.mp4"


def _add_spike_to_path() -> None:
    spike_str = str(SPIKE_DIR)
    if spike_str not in sys.path:
        sys.path.insert(0, spike_str)


def _start_server(token: str = "test-secret-token") -> tuple[subprocess.Popen[str], int]:
    assert SERVER_SCRIPT.exists(), f"Missing spike server: {SERVER_SCRIPT}"
    proc = subprocess.Popen(
        [
            sys.executable,
            str(SERVER_SCRIPT),
            "serve",
            "--port",
            "0",
            "--token",
            token,
            "--media",
            str(MASTER_MP4),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )
    assert proc.stdout is not None
    ready_line = proc.stdout.readline().strip()
    assert ready_line, (
        f"Server failed to emit ready JSON. stderr={proc.stderr.read() if proc.stderr else ''}"
    )
    ready = json.loads(ready_line)
    assert ready["status"] == "ready"
    assert isinstance(ready["port"], int) and ready["port"] > 0
    ready_pid = int(ready["pid"])
    assert ready_pid == proc.pid or psutil.Process(ready_pid).ppid() == proc.pid
    return proc, ready["port"]


def _http_request(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    body: dict[str, object] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req_headers = dict(headers or {})
    if data is not None and "Content-Type" not in req_headers:
        req_headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=5) as resp:
            return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, {k.lower(): v for k, v in exc.headers.items()}, exc.read()


def _shutdown_server(proc: subprocess.Popen[str], port: int, token: str) -> None:
    try:
        _http_request(
            f"http://127.0.0.1:{port}/api/shutdown",
            method="POST",
            headers={"X-Studio-Token": token},
            body={},
        )
    except Exception:
        pass
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5)


def test_http_server_auth_ready_and_range_206() -> None:
    assert MASTER_MP4.exists(), f"Missing fixture: {MASTER_MP4}"
    master_bytes = MASTER_MP4.read_bytes()
    total_size = len(master_bytes)
    token = "p002-range-token"

    proc, port = _start_server(token=token)
    try:
        # 1. Token auth rejects missing/wrong tokens
        status_unauth, _, _ = _http_request(f"http://127.0.0.1:{port}/api/health")
        assert status_unauth == 401

        status_media_unauth, _, _ = _http_request(f"http://127.0.0.1:{port}/media/master")
        assert status_media_unauth == 401

        # 2. Authorized health check & preview HTML serving
        status_ok, _, body_ok = _http_request(
            f"http://127.0.0.1:{port}/api/health",
            headers={"X-Studio-Token": token},
        )
        assert status_ok == 200
        health = json.loads(body_ok.decode("utf-8"))
        assert health["status"] == "ok"
        assert health["port"] == port

        status_html, html_hdrs, html_body = _http_request(
            f"http://127.0.0.1:{port}/?token={token}",
        )
        assert status_html == 200
        assert "text/html" in html_hdrs.get("content-type", "")
        assert b"bg-blur-canvas" in html_body

        # 3. Range 206 Partial Content (head slice) via query token (used by <video src>)
        status_r1, hdrs_r1, data_r1 = _http_request(
            f"http://127.0.0.1:{port}/media/master?token={token}",
            headers={"Range": "bytes=0-1023"},
        )
        assert status_r1 == 206
        assert hdrs_r1.get("accept-ranges") == "bytes"
        assert hdrs_r1.get("content-range") == f"bytes 0-1023/{total_size}"
        assert int(hdrs_r1.get("content-length", "0")) == 1024
        assert data_r1 == master_bytes[:1024]

        # 4. Range 206 middle slice
        status_r2, hdrs_r2, data_r2 = _http_request(
            f"http://127.0.0.1:{port}/media/master",
            headers={"X-Studio-Token": token, "Range": "bytes=4096-8191"},
        )
        assert status_r2 == 206
        assert hdrs_r2.get("content-range") == f"bytes 4096-8191/{total_size}"
        assert data_r2 == master_bytes[4096:8192]

        # 5. Range 206 open-ended suffix
        status_r3, hdrs_r3, data_r3 = _http_request(
            f"http://127.0.0.1:{port}/media/master",
            headers={"X-Studio-Token": token, "Range": f"bytes={total_size - 512}-"},
        )
        assert status_r3 == 206
        assert (
            hdrs_r3.get("content-range")
            == f"bytes {total_size - 512}-{total_size - 1}/{total_size}"
        )
        assert data_r3 == master_bytes[-512:]

        # 6. Out-of-bounds range -> 416
        status_416, hdrs_416, _ = _http_request(
            f"http://127.0.0.1:{port}/media/master",
            headers={"X-Studio-Token": token, "Range": f"bytes={total_size + 100}-"},
        )
        assert status_416 == 416
        assert hdrs_416.get("content-range") == f"bytes */{total_size}"
    finally:
        _shutdown_server(proc, port, token)


def test_tool_registry_http_and_mcp_stdio_parity() -> None:
    token = "p002-mcp-token"
    proc, port = _start_server(token=token)
    mcp_proc: subprocess.Popen[str] | None = None
    try:
        # HTTP tool catalog
        status_tools, _, raw_tools = _http_request(
            f"http://127.0.0.1:{port}/api/tools",
            headers={"X-Studio-Token": token},
        )
        assert status_tools == 200
        http_tools = json.loads(raw_tools.decode("utf-8"))["tools"]
        http_tool_names = {t["name"] for t in http_tools}
        assert {"get_state", "set_narration_line", "set_clip_lock"}.issubset(http_tool_names)

        # Spawn MCP stdio bridge in proxy mode against the running HTTP server
        env = os.environ.copy()
        env["SHORTS_STUDIO_ENGINE_URL"] = f"http://127.0.0.1:{port}"
        env["SHORTS_STUDIO_TOKEN"] = token
        mcp_proc = subprocess.Popen(
            [sys.executable, str(SERVER_SCRIPT), "--mcp"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            env=env,
        )
        assert mcp_proc.stdin is not None and mcp_proc.stdout is not None

        def rpc(
            req_id: int | None, method: str, params: dict[str, object] | None = None
        ) -> dict[str, object] | None:
            msg: dict[str, object] = {"jsonrpc": "2.0", "method": method}
            if req_id is not None:
                msg["id"] = req_id
            if params is not None:
                msg["params"] = params
            assert (
                mcp_proc is not None and mcp_proc.stdin is not None and mcp_proc.stdout is not None
            )
            mcp_proc.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
            mcp_proc.stdin.flush()
            if req_id is None:
                return None
            line = mcp_proc.stdout.readline().strip()
            assert line, "MCP server returned empty response"
            return json.loads(line)

        init_resp = rpc(1, "initialize", {"protocolVersion": "2024-11-05", "capabilities": {}})
        assert init_resp is not None and "result" in init_resp
        rpc(None, "notifications/initialized", {})

        list_resp = rpc(2, "tools/list", {})
        assert list_resp is not None
        mcp_tools = list_resp["result"]["tools"]  # type: ignore[index]
        mcp_tool_names = {t["name"] for t in mcp_tools}
        assert mcp_tool_names == http_tool_names

        # Mutate via MCP stdio -> observe via HTTP get_state (single-writer proxy parity)
        call_resp = rpc(
            3,
            "tools/call",
            {
                "name": "set_narration_line",
                "arguments": {"line_id": "L1", "text": "夜深了，電話突然響起。"},
            },
        )
        assert call_resp is not None
        mcp_payload = json.loads(call_resp["result"]["content"][0]["text"])  # type: ignore[index]
        assert mcp_payload["isError"] is False
        assert mcp_payload["data"]["line"]["text"] == "夜深了，電話突然響起。"

        st_code, _, st_raw = _http_request(
            f"http://127.0.0.1:{port}/api/tools/get_state",
            method="POST",
            headers={"X-Studio-Token": token},
            body={},
        )
        assert st_code == 200
        http_state = json.loads(st_raw.decode("utf-8"))
        assert http_state["data"]["lines"]["L1"]["text"] == "夜深了，電話突然響起。"

        # Lock protection parity: lock L1, then AI attempt via HTTP & MCP both blocked
        lock_code, _, _ = _http_request(
            f"http://127.0.0.1:{port}/api/tools/set_clip_lock",
            method="POST",
            headers={"X-Studio-Token": token},
            body={"target_id": "L1", "locked": True},
        )
        assert lock_code == 200

        ai_http_code, _, ai_http_raw = _http_request(
            f"http://127.0.0.1:{port}/api/tools/set_narration_line",
            method="POST",
            headers={"X-Studio-Token": token, "X-Studio-Actor": "ai"},
            body={"line_id": "L1", "text": "AI嘗試覆寫"},
        )
        assert ai_http_code == 423
        ai_http_err = json.loads(ai_http_raw.decode("utf-8"))
        assert ai_http_err["isError"] is True
        assert ai_http_err["error_code"] == "LOCKED"

        ai_mcp_resp = rpc(
            4,
            "tools/call",
            {
                "name": "set_narration_line",
                "arguments": {"line_id": "L1", "text": "AI嘗試覆寫"},
            },
        )
        assert ai_mcp_resp is not None
        assert ai_mcp_resp["result"]["isError"] is True  # type: ignore[index]
        ai_mcp_err = json.loads(ai_mcp_resp["result"]["content"][0]["text"])  # type: ignore[index]
        assert ai_mcp_err["error_code"] == "LOCKED"

        # Validation error parity
        val_code, _, val_raw = _http_request(
            f"http://127.0.0.1:{port}/api/tools/set_narration_line",
            method="POST",
            headers={"X-Studio-Token": token},
            body={"line_id": ""},
        )
        assert val_code == 400
        assert json.loads(val_raw.decode("utf-8"))["error_code"] == "VALIDATION_ERROR"
    finally:
        if mcp_proc is not None:
            if mcp_proc.stdin:
                mcp_proc.stdin.close()
            mcp_proc.wait(timeout=5)
        _shutdown_server(proc, port, token)

    # Also verify standalone MCP stdio mode (without HTTP proxy env vars)
    standalone_env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("SHORTS_STUDIO_ENGINE_URL", "SHORTS_STUDIO_TOKEN")
    }
    standalone_proc = subprocess.Popen(
        [sys.executable, str(SERVER_SCRIPT), "--mcp"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        env=standalone_env,
    )
    try:
        assert standalone_proc.stdin is not None and standalone_proc.stdout is not None
        standalone_proc.stdin.write(
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}) + "\n"
        )
        standalone_proc.stdin.flush()
        standalone_proc.stdin.close()
        line = standalone_proc.stdout.readline().strip()
        resp = json.loads(line)
        assert {t["name"] for t in resp["result"]["tools"]} == http_tool_names
    finally:
        standalone_proc.wait(timeout=5)


def test_cli_probe_graceful_degradation_and_mock_cli() -> None:
    _add_spike_to_path()
    from cli_probe import probe_all_clis, run_cli_or_mock  # type: ignore[import-not-found]

    probes = probe_all_clis()
    assert set(probes.keys()) == {"claude", "codex", "gemini"}
    for name, info in probes.items():
        if not info["available"]:
            assert info["reason"] == "NOT_FOUND", f"{name} unexpected reason: {info}"
            assert info["fallback_mode"] == "manual_deterministic"

    # Attempting to invoke a missing official CLI degrades gracefully without raising
    missing_res = run_cli_or_mock(
        provider="codex",
        prompt="測試不存在 CLI",
        engine_url="http://127.0.0.1:1",
        token="unused",
        binary_override="__definitely_missing_cli_binary__",
    )
    assert missing_res["available"] is False
    assert missing_res["reason"] == "NOT_FOUND"
    assert missing_res["fallback_mode"] == "manual_deterministic"

    # Mock CLI script exercising MCP stdio -> HTTP proxy against live spike server
    assert MOCK_CLI_SCRIPT.exists(), f"Missing mock CLI: {MOCK_CLI_SCRIPT}"
    token = "p002-mock-cli-token"
    proc, port = _start_server(token=token)
    try:
        res = run_cli_or_mock(
            provider="mock",
            prompt="修改 L2 為測試口白",
            engine_url=f"http://127.0.0.1:{port}",
            token=token,
            command_override=[
                sys.executable,
                str(MOCK_CLI_SCRIPT),
                "--server-script",
                str(SERVER_SCRIPT),
                "--line-id",
                "L2",
                "--text",
                "風雨欲來，城門緊閉。",
            ],
        )
        assert res["available"] is True
        assert res["returncode"] == 0
        assert res["mcp_result"]["isError"] is False

        st_code, _, st_raw = _http_request(
            f"http://127.0.0.1:{port}/api/tools/get_state",
            method="POST",
            headers={"X-Studio-Token": token},
            body={},
        )
        assert st_code == 200
        assert (
            json.loads(st_raw.decode("utf-8"))["data"]["lines"]["L2"]["text"]
            == "風雨欲來，城門緊閉。"
        )
    finally:
        _shutdown_server(proc, port, token)


def test_desktop_launcher_feasibility_and_job_object(tmp_path: Path) -> None:
    _add_spike_to_path()
    from launcher_probe import (  # type: ignore[import-not-found]
        compile_prototype_launcher,
        probe_desktop_toolchain,
    )

    probe = probe_desktop_toolchain()
    assert probe["csc"]["found"] is True
    assert probe["msedge"]["found"] is True
    assert probe["webview2"]["found"] is True
    assert PROTOTYPE_CS.exists(), f"Missing C# launcher prototype: {PROTOTYPE_CS}"

    out_exe = tmp_path / "ShortsStudioPrototype.exe"
    compile_res = compile_prototype_launcher(PROTOTYPE_CS, out_exe)
    assert compile_res["success"] is True, compile_res
    assert out_exe.exists()

    # 1. Smoke run: Win32 Job Object + stdout ready JSON + health + Range 206 + zero orphans
    result_file = tmp_path / "smoke_result.json"
    proc = subprocess.run(
        [
            str(out_exe),
            "--smoke-no-browser",
            "--python",
            sys.executable,
            "--server",
            str(SERVER_SCRIPT),
            "--media",
            str(MASTER_MP4),
            "--result-file",
            str(result_file),
        ],
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert proc.returncode == 0, (
        f"Launcher smoke failed: rc={proc.returncode}, stderr={proc.stderr}"
    )
    assert result_file.exists(), "Launcher did not write smoke result JSON"
    smoke = json.loads(result_file.read_text(encoding="utf-8"))
    assert smoke["job_object_assigned"] is True
    assert smoke["ready_port"] > 0
    assert smoke["health_status"] == 200
    assert smoke["range_status"] == 206
    sidecar_pid = int(smoke["sidecar_pid"])
    # Give OS a short moment to finalize Job Object termination if needed
    deadline = time.monotonic() + 3.0
    while psutil.pid_exists(sidecar_pid) and time.monotonic() < deadline:
        time.sleep(0.1)
    assert not psutil.pid_exists(sidecar_pid), (
        f"Orphan sidecar PID {sidecar_pid} survived launcher exit"
    )

    # 2. Isolated Edge --app launch & clean exit probe
    edge_result_file = tmp_path / "edge_result.json"
    edge_profile = tmp_path / "edge_profile"
    edge_proc = subprocess.run(
        [
            str(out_exe),
            "--probe-edge",
            "--auto-close-ms",
            "1500",
            "--python",
            sys.executable,
            "--server",
            str(SERVER_SCRIPT),
            "--media",
            str(MASTER_MP4),
            "--user-data-dir",
            str(edge_profile),
            "--result-file",
            str(edge_result_file),
        ],
        capture_output=True,
        text=True,
        timeout=25,
        check=False,
    )
    assert edge_proc.returncode == 0, (
        f"Edge probe failed: rc={edge_proc.returncode}, stderr={edge_proc.stderr}"
    )
    edge_res = json.loads(edge_result_file.read_text(encoding="utf-8"))
    assert edge_res["edge_launched"] is True
    assert edge_res["isolated_profile_used"] is True
    assert edge_res["health_status"] == 200
    edge_sidecar_pid = int(edge_res["sidecar_pid"])
    deadline = time.monotonic() + 3.0
    while psutil.pid_exists(edge_sidecar_pid) and time.monotonic() < deadline:
        time.sleep(0.1)
    assert not psutil.pid_exists(edge_sidecar_pid), "Orphan sidecar survived Edge probe exit"


def test_dual_buffer_preview_prototype_html() -> None:
    assert PREVIEW_HTML.exists(), f"Missing preview prototype: {PREVIEW_HTML}"
    html = PREVIEW_HTML.read_text(encoding="utf-8")

    # Hardware constraint: ZERO CSS backdrop-filter anywhere
    assert not re.search(r"backdrop-filter", html, re.IGNORECASE), (
        "backdrop-filter is strictly forbidden on preview prototype"
    )

    # Dual <video> buffers
    assert 'id="video-a"' in html and 'id="video-b"' in html
    assert html.count("<video") >= 2

    # Web Audio master clock
    assert "AudioContext" in html

    # Low-res <canvas> blur simulation for burned-sub mask and fit_blur background
    assert "<canvas" in html
    assert 'id="bg-blur-canvas"' in html
    assert 'id="sub-blur-canvas"' in html
    assert "fit_blur" in html
