"""TDD tests for in-app runtime package bootstrapper (ffmpeg, ONNX models, CJK fonts)."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tarfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from shorts_studio.core.bootstrap import BootstrapManager
from shorts_studio.core.project import ProjectStore
from shorts_studio.core.settings import AppSettings, save_settings
from shorts_studio.httpserver import StudioRuntimeState, start_http_server


def _http_req(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    json_body: dict[str, Any] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    hdrs = dict(headers or {})
    data: bytes | None = None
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


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        return


def _make_fixtures(serve_dir: Path, *, bad_tar: bool = False) -> dict[str, dict[str, Any]]:
    serve_dir.mkdir(parents=True, exist_ok=True)

    # 1. Fake ffmpeg zip with nested bin/
    ff_zip = serve_dir / "ffmpeg.zip"
    with zipfile.ZipFile(ff_zip, "w", compression=zipfile.ZIP_STORED) as zf:
        zf.writestr("ffmpeg-build/bin/ffmpeg.exe", b"MZ" + b"F" * 2048)
        zf.writestr("ffmpeg-build/bin/ffprobe.exe", b"MZ" + b"P" * 2048)

    # 2. Fake silero_vad.onnx (>100 KB required check)
    vad_path = serve_dir / "silero_vad.onnx"
    vad_path.write_bytes(b"ONNX" + b"\x00" * 120_000)

    # 3. Fake paraformer tar.bz2
    pf_tar = serve_dir / "paraformer.tar.bz2"
    with tarfile.open(pf_tar, "w:bz2") as tf:
        if bad_tar:
            evil_data = b"evil"
            info = tarfile.TarInfo(name="../escape.txt")
            info.size = len(evil_data)
            tf.addfile(info, io.BytesIO(evil_data))
        else:
            model_bytes = b"MODEL" + b"\x01" * 2048
            m_info = tarfile.TarInfo(name="sherpa-onnx-paraformer-zh/model.int8.onnx")
            m_info.size = len(model_bytes)
            tf.addfile(m_info, io.BytesIO(model_bytes))

            tok_bytes = b"<blank> 0\n"
            t_info = tarfile.TarInfo(name="sherpa-onnx-paraformer-zh/tokens.txt")
            t_info.size = len(tok_bytes)
            tf.addfile(t_info, io.BytesIO(tok_bytes))

    # 4. Fake CJK fonts
    sans = serve_dir / "NotoSansCJKtc-Bold.otf"
    sans.write_bytes(b"OTTO" + b"S" * 4096)
    serif = serve_dir / "NotoSerifCJKtc-Black.otf"
    serif.write_bytes(b"OTTO" + b"H" * 4096)

    return {
        "ffmpeg": {"zip": ff_zip},
        "silero_vad": {"file": vad_path},
        "paraformer_zh": {"tar": pf_tar},
        "cjk_fonts": {"sans": sans, "serif": serif},
    }


def _serve_directory(serve_dir: Path) -> tuple[ThreadingHTTPServer, int]:
    handler = partial(_QuietHandler, directory=str(serve_dir))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    port = int(srv.server_address[1])
    t = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    t.start()
    return srv, port


def test_inspect_status_missing_in_empty_root(tmp_path: Path) -> None:
    app_root = tmp_path / "empty_app"
    app_root.mkdir()
    mgr = BootstrapManager(app_root=app_root)
    status = mgr.inspect_status()

    assert status["ready"] is False
    assert status["installing"] is False
    assert set(status["missing_required"]) == {
        "ffmpeg",
        "silero_vad",
        "paraformer_zh",
        "cjk_fonts",
    }
    pkg_map = {p["id"]: p for p in status["packages"]}
    for pid in ("ffmpeg", "silero_vad", "paraformer_zh", "cjk_fonts"):
        assert pkg_map[pid]["status"] == "missing"
        assert pkg_map[pid]["required"] is True


def test_install_packages_from_http_and_idempotent_skip(tmp_path: Path) -> None:
    app_root = tmp_path / "app"
    (app_root / "ui").mkdir(parents=True)
    serve_dir = tmp_path / "fixtures"
    _make_fixtures(serve_dir)
    srv, port = _serve_directory(serve_dir)
    try:
        sources = {
            "ffmpeg": {
                "url": f"http://127.0.0.1:{port}/ffmpeg.zip",
                "local_paths": [],
            },
            "silero_vad": {
                "url": f"http://127.0.0.1:{port}/silero_vad.onnx",
                "local_paths": [],
            },
            "paraformer_zh": {
                "url": f"http://127.0.0.1:{port}/paraformer.tar.bz2",
                "local_paths": [],
            },
            "cjk_fonts": {
                "sans_url": f"http://127.0.0.1:{port}/NotoSansCJKtc-Bold.otf",
                "serif_url": f"http://127.0.0.1:{port}/NotoSerifCJKtc-Black.otf",
                "local_sans_paths": [],
                "local_serif_paths": [],
            },
        }
        events: list[dict[str, Any]] = []
        mgr = BootstrapManager(
            app_root=app_root,
            package_sources=sources,
            on_update=lambda p: events.append(p),
        )
        result = mgr.install_packages()

        assert result["ready"] is True
        assert result["missing_required"] == []
        assert (app_root / "vendor" / "ffmpeg" / "ffmpeg.exe").is_file()
        assert (app_root / "vendor" / "ffmpeg" / "ffprobe.exe").is_file()
        assert (app_root / "vendor" / "models" / "silero_vad.onnx").is_file()
        assert (app_root / "vendor" / "models" / "paraformer-zh-int8" / "model.int8.onnx").is_file()
        assert (app_root / "vendor" / "models" / "paraformer-zh-int8" / "tokens.txt").is_file()
        assert (app_root / "ui" / "fonts" / "NotoSansTC-Bold.otf").is_file()
        assert (app_root / "ui" / "fonts" / "NotoSerifTC-Heavy.otf").is_file()

        assert any(e.get("overall_progress", 0) > 0 for e in events)
        assert events[-1]["overall_progress"] == 100
        assert events[-1]["ready"] is True

        # Idempotent second run should skip already installed packages
        events.clear()
        second = mgr.install_packages()
        assert second["ready"] is True
        assert all(p["status"] == "ready" for p in second["packages"])
    finally:
        srv.shutdown()
        srv.server_close()


def test_install_packages_rejects_tar_traversal(tmp_path: Path) -> None:
    app_root = tmp_path / "app"
    app_root.mkdir()
    serve_dir = tmp_path / "bad_fixtures"
    _make_fixtures(serve_dir, bad_tar=True)
    srv, port = _serve_directory(serve_dir)
    try:
        sources = {
            "paraformer_zh": {
                "url": f"http://127.0.0.1:{port}/paraformer.tar.bz2",
                "local_paths": [],
            }
        }
        mgr = BootstrapManager(app_root=app_root, package_sources=sources)
        result = mgr.install_packages(package_ids=["paraformer_zh"])
        pkg = next(p for p in result["packages"] if p["id"] == "paraformer_zh")
        assert pkg["status"] == "error"
        assert pkg["error"]
        assert not (app_root / "vendor" / "escape.txt").exists()
        assert not (app_root / "escape.txt").exists()
    finally:
        srv.shutdown()
        srv.server_close()


def test_install_packages_local_fast_path(tmp_path: Path) -> None:
    app_root = tmp_path / "app"
    (app_root / "ui").mkdir(parents=True)
    local_dir = tmp_path / "autosub_local"
    local_vad = local_dir / "models" / "silero_vad.onnx"
    local_vad.parent.mkdir(parents=True)
    local_vad.write_bytes(b"VAD" + b"\x00" * 120_000)

    local_pf = local_dir / "models" / "paraformer-zh-int8"
    local_pf.mkdir(parents=True)
    (local_pf / "model.int8.onnx").write_bytes(b"PF" * 1024)
    (local_pf / "tokens.txt").write_bytes(b"<blank> 0\n")

    local_fonts = local_dir / "fonts"
    local_fonts.mkdir(parents=True)
    (local_fonts / "NotoSansTC-Bold.otf").write_bytes(b"SANS" * 512)
    (local_fonts / "NotoSerifTC-Heavy.otf").write_bytes(b"SERIF" * 512)

    sources = {
        "silero_vad": {"url": "http://127.0.0.1:1/never-used", "local_paths": [local_vad]},
        "paraformer_zh": {"url": "http://127.0.0.1:1/never-used", "local_paths": [local_pf]},
        "cjk_fonts": {
            "sans_url": "http://127.0.0.1:1/never-used",
            "serif_url": "http://127.0.0.1:1/never-used",
            "local_sans_paths": [local_fonts / "NotoSansTC-Bold.otf"],
            "local_serif_paths": [local_fonts / "NotoSerifTC-Heavy.otf"],
        },
    }
    mgr = BootstrapManager(app_root=app_root, package_sources=sources)
    res = mgr.install_packages(package_ids=["silero_vad", "paraformer_zh", "cjk_fonts"])
    pkg_map = {p["id"]: p for p in res["packages"]}
    assert pkg_map["silero_vad"]["status"] == "ready"
    assert pkg_map["paraformer_zh"]["status"] == "ready"
    assert pkg_map["cjk_fonts"]["status"] == "ready"


def test_start_install_deduplicates_and_finishes(tmp_path: Path) -> None:
    app_root = tmp_path / "app"
    (app_root / "ui").mkdir(parents=True)
    serve_dir = tmp_path / "fixtures"
    _make_fixtures(serve_dir)
    srv, port = _serve_directory(serve_dir)
    try:
        sources = {
            "ffmpeg": {"url": f"http://127.0.0.1:{port}/ffmpeg.zip", "local_paths": []},
            "silero_vad": {"url": f"http://127.0.0.1:{port}/silero_vad.onnx", "local_paths": []},
            "paraformer_zh": {
                "url": f"http://127.0.0.1:{port}/paraformer.tar.bz2",
                "local_paths": [],
            },
            "cjk_fonts": {
                "sans_url": f"http://127.0.0.1:{port}/NotoSansCJKtc-Bold.otf",
                "serif_url": f"http://127.0.0.1:{port}/NotoSerifCJKtc-Black.otf",
                "local_sans_paths": [],
                "local_serif_paths": [],
            },
        }
        mgr = BootstrapManager(app_root=app_root, package_sources=sources)
        started1 = mgr.start_install()
        started2 = mgr.start_install()
        assert started1["started"] is True
        assert started2["installing"] in (True, False)

        deadline = time.time() + 10.0
        while time.time() < deadline:
            st = mgr.inspect_status()
            if st["ready"] and not st["installing"]:
                break
            time.sleep(0.05)

        final_st = mgr.inspect_status()
        assert final_st["ready"] is True
        assert final_st["installing"] is False

        # Already ready -> start_install should report already_ready
        again = mgr.start_install()
        assert again["started"] is False
        assert again["status"]["ready"] is True
    finally:
        srv.shutdown()
        srv.server_close()


def test_http_setup_endpoints_and_sse(tmp_path: Path) -> None:
    app_root = tmp_path / "app"
    (app_root / "ui").mkdir(parents=True)
    serve_dir = tmp_path / "fixtures"
    _make_fixtures(serve_dir)
    srv, fx_port = _serve_directory(serve_dir)

    data_dir = tmp_path / "data"
    save_settings(AppSettings(projects_dir=str(tmp_path / "projects")), data_dir=data_dir)
    store = ProjectStore(data_dir=data_dir, app_root=app_root)
    state = StudioRuntimeState(store=store, data_dir=data_dir, ui_dir=app_root / "ui")
    sources = {
        "ffmpeg": {"url": f"http://127.0.0.1:{fx_port}/ffmpeg.zip", "local_paths": []},
        "silero_vad": {"url": f"http://127.0.0.1:{fx_port}/silero_vad.onnx", "local_paths": []},
        "paraformer_zh": {
            "url": f"http://127.0.0.1:{fx_port}/paraformer.tar.bz2",
            "local_paths": [],
        },
        "cjk_fonts": {
            "sans_url": f"http://127.0.0.1:{fx_port}/NotoSansCJKtc-Bold.otf",
            "serif_url": f"http://127.0.0.1:{fx_port}/NotoSerifCJKtc-Black.otf",
            "local_sans_paths": [],
            "local_serif_paths": [],
        },
    }
    state.bootstrap = BootstrapManager(
        app_root=app_root,
        package_sources=sources,
        on_update=state._on_setup_update,  # type: ignore[attr-defined]
    )

    token = "setup-tok"
    http_srv, port = start_http_server(state=state, host="127.0.0.1", port=0, token=token)
    thread = threading.Thread(
        target=http_srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
    )
    thread.start()
    try:
        # Auth required
        c_unauth, _, _ = _http_req(f"http://127.0.0.1:{port}/api/setup/status")
        assert c_unauth == 401

        hdrs = {"X-Studio-Token": token}
        # Health & state include setup fields
        c_h, _, b_h = _http_req(f"http://127.0.0.1:{port}/api/health", headers=hdrs)
        assert c_h == 200
        assert json.loads(b_h.decode("utf-8"))["setup_ready"] is False

        c_s, _, b_s = _http_req(f"http://127.0.0.1:{port}/api/state", headers=hdrs)
        assert c_s == 200
        assert json.loads(b_s.decode("utf-8"))["setup_status"]["ready"] is False

        # Subscribe to SSE queue to capture setup_progress
        sse_q = state.register_sse_client()
        try:
            c_inst, _, b_inst = _http_req(
                f"http://127.0.0.1:{port}/api/setup/install",
                method="POST",
                headers=hdrs,
                json_body={},
            )
            assert c_inst == 202
            assert json.loads(b_inst.decode("utf-8"))["started"] is True

            deadline = time.time() + 10.0
            while time.time() < deadline:
                _, _, b_st = _http_req(f"http://127.0.0.1:{port}/api/setup/status", headers=hdrs)
                st_obj = json.loads(b_st.decode("utf-8"))
                if st_obj["ready"] and not st_obj["installing"]:
                    break
                time.sleep(0.05)

            assert st_obj["ready"] is True  # type: ignore[possibly-undefined]
            seen_setup_event = False
            while not sse_q.empty():
                frame = sse_q.get_nowait()
                if frame and "event: setup_progress" in frame:
                    seen_setup_event = True
                    break
            assert seen_setup_event is True
        finally:
            state.unregister_sse_client(sse_q)

        # Already ready -> POST returns 200
        c_done, _, b_done = _http_req(
            f"http://127.0.0.1:{port}/api/setup/install",
            method="POST",
            headers=hdrs,
            json_body={},
        )
        assert c_done == 200
        assert json.loads(b_done.decode("utf-8"))["started"] is False

        # Health now reports setup_ready == True
        c_h2, _, b_h2 = _http_req(f"http://127.0.0.1:{port}/api/health", headers=hdrs)
        assert c_h2 == 200
        assert json.loads(b_h2.decode("utf-8"))["setup_ready"] is True
    finally:
        http_srv.shutdown()
        http_srv.server_close()
        state.close()
        srv.shutdown()
        srv.server_close()


def test_cli_setup_check_json(tmp_path: Path) -> None:
    env = os.environ.copy()
    env["SHORTS_STUDIO_DATA_DIR"] = str(tmp_path / "data")
    proc = subprocess.run(
        [sys.executable, "-m", "shorts_studio.cli", "setup", "--check", "--json"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        timeout=15,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert "ready" in payload
    assert "packages" in payload
    assert isinstance(payload["packages"], list)


@pytest.mark.parametrize("pkg_id", ["ffmpeg", "silero_vad", "paraformer_zh", "cjk_fonts"])
def test_default_package_ids_present(tmp_path: Path, pkg_id: str) -> None:
    mgr = BootstrapManager(app_root=tmp_path)
    ids = {p["id"] for p in mgr.inspect_status()["packages"]}
    assert pkg_id in ids
