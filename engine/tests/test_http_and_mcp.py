"""TDD tests for P1-04: httpserver (Range 206, SSE, upload, auth), MCP proxy, CLI runner, doctor."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from shorts_studio.core.jobs import JobManager
from shorts_studio.core.project import ProjectStore
from shorts_studio.core.settings import AppSettings, save_settings
from shorts_studio.doctor import collect_doctor_report
from shorts_studio.httpserver import StudioRuntimeState, start_http_server
from shorts_studio.hw import probe_hardware
from shorts_studio.runtime import CliRunner, probe_all_clis

REPO_ROOT = Path(__file__).resolve().parents[2]
MASTER_MP4 = REPO_ROOT / "engine" / "tests" / "fixtures" / "generated" / "master_16x9.mp4"


def _http_req(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    raw_body: bytes | None = None,
    json_body: dict[str, object] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    hdrs = dict(headers or {})
    data = raw_body
    if json_body is not None:
        data = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json; charset=utf-8")
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=5) as resp:
            return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, {k.lower(): v for k, v in exc.headers.items()}, exc.read()


def _create_test_project(tmp_path: Path):
    share = tmp_path / "share"
    share.mkdir()
    master = share / "master_16x9.mp4"
    master.write_bytes(MASTER_MP4.read_bytes())

    data_dir = tmp_path / "data"
    save_settings(
        AppSettings(media_roots={"share": str(share)}, projects_dir=str(tmp_path / "projects")),
        data_dir=data_dir,
    )
    store = ProjectStore(data_dir=data_dir)
    ctx = store.create_project(master_path=master, title="HTTP Test")
    ctx.artifacts.save_artifact(
        "narration",
        {
            "schema": "narration.v1",
            "mode": "rewrite_narration",
            "episode_part": 1,
            "based_on": {"script": "script/v1"},
            "target_ms": 55000,
            "max_ms": 180000,
            "voice": "first_person",
            "beats": [
                {
                    "beat_id": "b1",
                    "role": "hook",
                    "lines": [{"line_id": "n01", "text": "初始台詞"}],
                    "locked": False,
                }
            ],
            "estimated_ms": 2000,
        },
    )
    return data_dir, store, ctx


def test_http_server_endpoints_range_206_sse_and_upload(tmp_path: Path) -> None:
    data_dir, store, ctx = _create_test_project(tmp_path)
    ui_dir = tmp_path / "ui"
    ui_dir.mkdir()
    (ui_dir / "index.html").write_text(
        "<html><body>Shorts Studio UI</body></html>", encoding="utf-8"
    )
    fonts_dir = tmp_path / "fonts"
    fonts_dir.mkdir()
    (fonts_dir / "test_font.otf").write_bytes(b"OTTO_FONT_BYTES")

    token = "secret-studio-tok"
    state = StudioRuntimeState(
        store=store,
        project_ctx=ctx,
        data_dir=data_dir,
        ui_dir=ui_dir,
        fonts_dirs=[fonts_dir],
    )
    server, port = start_http_server(state=state, host="127.0.0.1", port=0, token=token)
    thread = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
    )
    thread.start()

    try:
        # 1. Auth required
        st_401, _, _ = _http_req(f"http://127.0.0.1:{port}/api/health")
        assert st_401 == 401

        # 2. Health, state, and UI serving
        st_h, _, raw_h = _http_req(
            f"http://127.0.0.1:{port}/api/health",
            headers={"X-Studio-Token": token},
        )
        assert st_h == 200
        health = json.loads(raw_h.decode("utf-8"))
        assert health["status"] == "ok"
        assert health["active_sse_clients"] == 0

        st_ui, _, raw_ui = _http_req(f"http://127.0.0.1:{port}/?token={token}")
        assert st_ui == 200
        assert b"Shorts Studio UI" in raw_ui

        st_state, _, raw_state = _http_req(
            f"http://127.0.0.1:{port}/api/state",
            headers={"X-Studio-Token": token},
        )
        assert st_state == 200
        snap = json.loads(raw_state.decode("utf-8"))
        assert snap["project"]["title"] == "HTTP Test"
        assert snap["narration"]["beats"][0]["lines"][0]["text"] == "初始台詞"

        # 3. Range 206 Partial Content on /media/<asset_id>/master
        master_bytes = MASTER_MP4.read_bytes()
        st_r, hdrs_r, body_r = _http_req(
            f"http://127.0.0.1:{port}/media/m1/master?token={token}",
            headers={"Range": "bytes=0-1023"},
        )
        assert st_r == 206
        assert hdrs_r["accept-ranges"] == "bytes"
        assert hdrs_r["content-range"] == f"bytes 0-1023/{len(master_bytes)}"
        assert body_r == master_bytes[:1024]

        # 4. File upload into inbox/ (raw binary + traversal rejection)
        st_bad_up, _, _ = _http_req(
            f"http://127.0.0.1:{port}/api/upload?filename=../evil.mp3",
            method="POST",
            headers={"X-Studio-Token": token},
            raw_body=b"bad",
        )
        assert st_bad_up == 400

        st_up, _, raw_up = _http_req(
            f"http://127.0.0.1:{port}/api/upload?filename=voice_01.mp3",
            method="POST",
            headers={"X-Studio-Token": token},
            raw_body=b"FAKE_MP3_DATA",
        )
        assert st_up == 200
        up_json = json.loads(raw_up.decode("utf-8"))
        assert up_json["path"] == "inbox/voice_01.mp3"
        assert (ctx.project_dir / "inbox" / "voice_01.mp3").read_bytes() == b"FAKE_MP3_DATA"

        # 4b. Multipart upload + fonts endpoint + AI prompt graceful fallback
        boundary = "----ShortsStudioBoundary"
        mp_body = (
            f"--{boundary}\r\n"
            'Content-Disposition: form-data; name="file"; filename="bgm.mp3"\r\n'
            "Content-Type: audio/mpeg\r\n\r\n"
            "BGM_BYTES\r\n"
            f"--{boundary}--\r\n"
        ).encode()
        st_mp, _, raw_mp = _http_req(
            f"http://127.0.0.1:{port}/api/upload",
            method="POST",
            headers={
                "X-Studio-Token": token,
                "Content-Type": f"multipart/form-data; boundary={boundary}",
            },
            raw_body=mp_body,
        )
        assert st_mp == 200
        assert json.loads(raw_mp.decode("utf-8"))["path"] == "inbox/bgm.mp3"
        assert (ctx.project_dir / "inbox" / "bgm.mp3").read_bytes() == b"BGM_BYTES"

        st_font, _, raw_font = _http_req(
            f"http://127.0.0.1:{port}/fonts/test_font.otf?token={token}"
        )
        assert st_font == 200
        assert raw_font == b"OTTO_FONT_BYTES"

        st_font_bad, _, _ = _http_req(f"http://127.0.0.1:{port}/fonts/../secret.otf?token={token}")
        assert st_font_bad == 400

        st_ai, _, raw_ai = _http_req(
            f"http://127.0.0.1:{port}/api/ai/prompt",
            method="POST",
            headers={"X-Studio-Token": token},
            json_body={
                "prompt": "幫我想開頭",
                "provider": "codex",
                "binary_override": "__missing_cli__",
            },
        )
        assert st_ai == 202
        assert json.loads(raw_ai.decode("utf-8"))["accepted"] is True

        # 5. SSE stream receives state_changed when tool mutates state
        sse_events: list[str] = []

        def _read_sse() -> None:
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/events?token={token}",
                method="GET",
            )
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(req, timeout=5) as resp:
                while len(sse_events) < 4:
                    line = resp.readline()
                    if not line:
                        break
                    decoded = line.decode("utf-8", errors="replace").strip()
                    if decoded:
                        sse_events.append(decoded)
                    if decoded.startswith("data:") and "state_changed" in "\n".join(sse_events):
                        break

        sse_thread = threading.Thread(target=_read_sse, daemon=True)
        sse_thread.start()
        time.sleep(0.15)

        st_tool, _, _ = _http_req(
            f"http://127.0.0.1:{port}/api/tools/update_caption_text",
            method="POST",
            headers={"X-Studio-Token": token, "X-Studio-Actor": "user"},
            json_body={"line_id": "n01", "caption_text": "SSE 更新測試"},
        )
        assert st_tool == 200
        sse_thread.join(timeout=3)
        assert any("state_changed" in item for item in sse_events)
    finally:
        server.shutdown()
        server.server_close()
        ctx.close()


def test_mcp_stdio_proxy_and_standalone_parity(tmp_path: Path) -> None:
    data_dir, store, ctx = _create_test_project(tmp_path)
    token = "mcp-proxy-token"
    state = StudioRuntimeState(store=store, project_ctx=ctx, data_dir=data_dir)
    server, port = start_http_server(state=state, host="127.0.0.1", port=0, token=token)
    thread = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
    )
    thread.start()

    mcp_proc: subprocess.Popen[str] | None = None
    try:
        env = os.environ.copy()
        env["SHORTS_STUDIO_ENGINE_URL"] = f"http://127.0.0.1:{port}"
        env["SHORTS_STUDIO_TOKEN"] = token
        env["SHORTS_STUDIO_DATA_DIR"] = str(data_dir)

        mcp_proc = subprocess.Popen(
            [sys.executable, "-m", "shorts_studio.mcp.server"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            env=env,
        )
        assert mcp_proc.stdin is not None and mcp_proc.stdout is not None

        def rpc(
            req_id: int, method: str, params: dict[str, object] | None = None
        ) -> dict[str, object]:
            assert (
                mcp_proc is not None and mcp_proc.stdin is not None and mcp_proc.stdout is not None
            )
            msg = {"jsonrpc": "2.0", "id": req_id, "method": method, "params": params or {}}
            mcp_proc.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
            mcp_proc.stdin.flush()
            return json.loads(mcp_proc.stdout.readline().strip())

        init_r = rpc(1, "initialize", {"capabilities": {}})
        assert "result" in init_r

        list_r = rpc(2, "tools/list", {})
        mcp_names = {t["name"] for t in list_r["result"]["tools"]}  # type: ignore[index]

        _, _, raw_http_tools = _http_req(
            f"http://127.0.0.1:{port}/api/tools",
            headers={"X-Studio-Token": token},
        )
        http_names = {t["name"] for t in json.loads(raw_http_tools.decode("utf-8"))["tools"]}
        assert mcp_names == http_names

        call_r = rpc(
            3,
            "tools/call",
            {
                "name": "propose_narration",
                "arguments": {
                    "beat_id": "b1",
                    "lines": [{"line_id": "n01", "text": "MCP 紅筆提案"}],
                    "reason": "MCP 代理寫入測試",
                },
            },
        )
        payload = json.loads(call_r["result"]["content"][0]["text"])  # type: ignore[index]
        assert payload["isError"] is False

        # HTTP state sees the MCP mutation immediately (single writer!)
        _, _, raw_state = _http_req(
            f"http://127.0.0.1:{port}/api/state",
            headers={"X-Studio-Token": token},
        )
        snap = json.loads(raw_state.decode("utf-8"))
        assert snap["narration"]["beats"][0]["proposal"]["lines"][0]["text"] == "MCP 紅筆提案"
    finally:
        if mcp_proc is not None:
            if mcp_proc.stdin:
                mcp_proc.stdin.close()
            mcp_proc.wait(timeout=5)
        server.shutdown()
        server.server_close()
        ctx.close()


def test_cli_runner_graceful_fallback_jobs_hw_and_doctor() -> None:
    probes = probe_all_clis()
    assert set(probes.keys()) == {"claude", "codex", "gemini"}

    runner = CliRunner()
    res = runner.run_prompt(
        prompt="測試不存在 CLI",
        provider="codex",
        engine_url="http://127.0.0.1:1",
        token="unused",
        binary_override="__missing_official_cli__",
    )
    assert res["available"] is False
    assert res["reason"] == "CLI_NOT_FOUND"
    assert res["fallback_mode"] == "manual_deterministic"

    # JobManager executes and tracks progress
    jm = JobManager()
    try:
        job = jm.submit("test_job", lambda report: report(1.0, "done") or {"ok": True})
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            cur = jm.get(job.job_id)
            if cur and cur.status == "completed":
                break
            time.sleep(0.05)
        final = jm.get(job.job_id)
        assert final is not None and final.status == "completed"
        assert final.result == {"ok": True}
    finally:
        jm.shutdown()

    hw = probe_hardware()
    assert hw["cpu_count"] >= 1
    assert hw["memory"]["rss_mb"] > 0

    report = collect_doctor_report()
    assert "engine_version" in report
    assert "cli_runtimes" in report
    assert "capcut" in report
    assert "hardware" in report


def test_http_ui_parity_ai_status_snapshot_fields_and_external_proxy(
    tmp_path: Path, monkeypatch
) -> None:
    import shorts_studio.httpserver.server as http_srv

    data_dir, store, ctx = _create_test_project(tmp_path)
    # Seed an external asset in project.media + project/assets/
    ext_file = ctx.project_dir / "assets" / "ai_clip_01.mp4"
    ext_file.parent.mkdir(parents=True, exist_ok=True)
    ext_bytes = b"EXTERNAL_MP4_CLIP_DATA_123456"
    ext_file.write_bytes(ext_bytes)

    from shorts_studio.core.schemas import MediaAsset

    ctx.project.media.append(
        MediaAsset(
            asset_id="ext_002",
            root="project",
            path="assets/ai_clip_01.mp4",
            kind="external_video",
            origin="ai_generated",
        )
    )
    ctx.save_project()

    # Seed proxy for m1 and a working timeline so set_pacing can run
    proxy_file = ctx.project_dir / "proxy" / "master_540p.mp4"
    proxy_file.parent.mkdir(parents=True, exist_ok=True)
    proxy_bytes = b"PRIMARY_PROXY_540P_BYTES"
    proxy_file.write_bytes(proxy_bytes)

    ctx.artifacts.save_working_timeline(
        {
            "schema": "timeline.v1",
            "version": 1,
            "based_on": {"narration": "narration/v1"},
            "format": {"width": 1080, "height": 1920, "fps": 30},
            "tracks": {
                "V1": [
                    {
                        "clip_id": "v01",
                        "beat_id": "b1",
                        "covers": ["n01"],
                        "src": {"asset_id": "m1", "in_ms": 0, "out_ms": 6000},
                        "speed": 1.0,
                        "layout": "fill",
                        "crop": {
                            "mode": "shots",
                            "shots": [
                                {
                                    "shot_id": "sh_1",
                                    "in_ms": 0,
                                    "out_ms": 6000,
                                    "layout": "fill",
                                    "cx": 0.5,
                                    "cy": 0.5,
                                    "zoom": 1.0,
                                }
                            ],
                        },
                        "fx": {"sub_blur": "auto"},
                        "locked": False,
                        "by": "ai",
                    }
                ],
                "V2": [],
                "A1": [],
                "A2": [],
                "A3": [],
                "T": [{"from": "narration/v1", "style": "series"}],
            },
            "links": [],
            "ui": {"selected": ["v01"], "playhead_ms": 0},
        }
    )

    unavailable_clis = {
        "claude": {
            "name": "claude",
            "available": False,
            "path": None,
            "reason": "CLI_NOT_FOUND",
            "fallback_mode": "manual_deterministic",
        },
        "codex": {
            "name": "codex",
            "available": False,
            "path": None,
            "reason": "CLI_NOT_FOUND",
            "fallback_mode": "manual_deterministic",
        },
        "gemini": {
            "name": "gemini",
            "available": False,
            "path": None,
            "reason": "CLI_NOT_FOUND",
            "fallback_mode": "manual_deterministic",
        },
    }
    monkeypatch.setattr(http_srv, "probe_all_clis", lambda: unavailable_clis)

    token = "parity-test-tok"
    state = StudioRuntimeState(store=store, project_ctx=ctx, data_dir=data_dir)
    assert state.ai_status["state"] == "unavailable"
    assert state.ai_status.get("cli") is None
    assert state.ai_status["reason"] == "CLI_NOT_FOUND"

    server, port = start_http_server(state=state, host="127.0.0.1", port=0, token=token)
    thread = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
    )
    thread.start()

    try:
        # 1. GET /api/state includes cli_runtimes, pacing, active_step
        st_s, _, raw_s = _http_req(
            f"http://127.0.0.1:{port}/api/state",
            headers={"X-Studio-Token": token},
        )
        assert st_s == 200
        snap = json.loads(raw_s.decode("utf-8"))
        assert snap["cli_runtimes"] == unavailable_clis
        assert snap["pacing"] == "standard"
        assert snap["active_step"] is None

        # 2. focus_studio updates active_step, set_pacing updates pacing
        st_f, _, _ = _http_req(
            f"http://127.0.0.1:{port}/api/tools/focus_studio",
            method="POST",
            headers={"X-Studio-Token": token},
            json_body={"step": "arrange", "focus_id": "v01"},
        )
        assert st_f == 200

        st_p, _, _ = _http_req(
            f"http://127.0.0.1:{port}/api/tools/set_pacing",
            method="POST",
            headers={"X-Studio-Token": token},
            json_body={"pacing": "fast"},
        )
        assert st_p == 200

        _, _, raw_s2 = _http_req(
            f"http://127.0.0.1:{port}/api/state",
            headers={"X-Studio-Token": token},
        )
        snap2 = json.loads(raw_s2.decode("utf-8"))
        assert snap2["active_step"] == "arrange"
        assert snap2["pacing"] == "fast"

        # 3. _handle_ai_prompt sets ai_status back to unavailable on CLI_NOT_FOUND
        st_ai, _, _ = _http_req(
            f"http://127.0.0.1:{port}/api/ai/prompt",
            method="POST",
            headers={"X-Studio-Token": token},
            json_body={
                "prompt": "幫我分析",
                "provider": "codex",
                "binary_override": "__missing_cli__",
            },
        )
        assert st_ai == 202
        deadline = time.monotonic() + 2.0
        ai_st: dict[str, object] = {}
        while time.monotonic() < deadline:
            _, _, raw_s3 = _http_req(
                f"http://127.0.0.1:{port}/api/state",
                headers={"X-Studio-Token": token},
            )
            ai_st = json.loads(raw_s3.decode("utf-8"))["ai_status"]
            if ai_st.get("state") != "running":
                break
            time.sleep(0.05)
        assert ai_st.get("state") == "unavailable"
        assert ai_st.get("reason") == "CLI_NOT_FOUND"

        # 4. /media/<asset_id>/proxy serves external asset's own file when asset_id != m1
        st_m1, _, body_m1 = _http_req(
            f"http://127.0.0.1:{port}/media/m1/proxy?token={token}",
        )
        assert st_m1 == 200
        assert body_m1 == proxy_bytes

        st_ext, _, body_ext = _http_req(
            f"http://127.0.0.1:{port}/media/ext_002/proxy?token={token}",
        )
        assert st_ext == 200
        assert body_ext == ext_bytes
    finally:
        server.shutdown()
        server.server_close()
        ctx.close()
