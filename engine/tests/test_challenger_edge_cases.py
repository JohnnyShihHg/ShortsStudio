"""Gate 2 Challenger empirical probes and permanent regression tests."""

from __future__ import annotations

import ast
import copy
import http.client
import importlib.util
import json
import os
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from PIL import Image
from pydantic import ValidationError
from shorts_studio.core.commands import CommandBus, LockedError
from shorts_studio.core.project import ProjectContext, ProjectStore
from shorts_studio.core.schemas import (
    MODEL_MAP,
    AlignedLine,
    AlignmentInfo,
    AudioClip,
    BlurBox,
    CanvasFormat,
    CaptionTrackRef,
    CropShot,
    CropSpec,
    MediaRangeSrc,
    NarrationBeat,
    NarrationLine,
    NarrationV1,
    ScriptAct,
    ScriptItem,
    ScriptScene,
    ScriptV1,
    SourceSpan,
    StageState,
    TimelineTracks,
    TimelineUiState,
    TimelineV1,
    VideoClip,
    VideoFx,
    VoiceoverBasedOn,
    VoiceoverV1,
    validate_json,
)
from shorts_studio.core.settings import (
    AppSettings,
    PathTraversalError,
    safe_join,
    save_settings,
    validate_relative_path,
)
from shorts_studio.core.staleness import compute_staleness
from shorts_studio.httpserver import StudioRuntimeState, start_http_server
from shorts_studio.stages.deliver.capcut import export_capcut_draft
from shorts_studio.stages.narrate import extract_condense_narration

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = REPO_ROOT / "engine" / "tests" / "fixtures" / "generated"
MASTER_MP4 = FIXTURES_DIR / "master_16x9.mp4"
TEMPLATE_DIR = REPO_ROOT / "templates" / "capcut" / "cc-9.9"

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

TRAVERSAL_INPUTS = [
    "..",
    "../secret.txt",
    "a/../b.txt",
    "a/../../secret.txt",
    r"..\secret.txt",
    r"a\..\b.txt",
    r"a\..\..\secret.txt",
    r"a/..\b.txt",
    r"a\../b.txt",
    r"C:\Windows\win.ini",
    "/etc/passwd",
    r"\\server\share\secret.mp4",
]


def _load_capcut_parser() -> Any:
    spec = importlib.util.spec_from_file_location(
        "capcut_spike_parser", REPO_ROOT / "spikes" / "capcut" / "parser.py"
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _raw_http(
    port: int,
    method: str,
    path_and_query: str,
    *,
    headers: dict[str, str] | None = None,
    body: bytes | None = None,
) -> tuple[int, dict[str, str], bytes]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request(method, path_and_query, body=body, headers=headers or {})
        resp = conn.getresponse()
        data = resp.read()
        hdrs = {k.lower(): v for k, v in resp.getheaders()}
        return resp.status, hdrs, data
    finally:
        conn.close()


def _seed_full_project(tmp_path: Path, *, mode: str = "rewrite_narration") -> ProjectContext:
    share = tmp_path / "share"
    share.mkdir(exist_ok=True)
    master = share / "ep_challenger.mp4"
    if MASTER_MP4.is_file():
        master.write_bytes(MASTER_MP4.read_bytes())
    else:
        master.write_bytes(b"0123456789ABCDEF" * 256)

    data_dir = tmp_path / "data"
    save_settings(
        AppSettings(media_roots={"share": str(share)}, projects_dir=str(tmp_path / "projects")),
        data_dir=data_dir,
    )
    store = ProjectStore(data_dir=data_dir)
    ctx = store.create_project(master_path=master, title="ChallengerTest")

    vo_audio_path = ctx.project_dir / "audio" / "vo.wav"
    vo_audio_path.parent.mkdir(parents=True, exist_ok=True)
    vo_audio_path.write_bytes(b"RIFF_FAKE_WAV")

    bgm_path = ctx.project_dir / "audio" / "bgm.mp3"
    bgm_path.write_bytes(b"FAKE_BGM_MP3")

    ctx.artifacts.save_artifact(
        "script",
        {
            "schema": "script.v1",
            "acts": [
                {
                    "act_id": "A1",
                    "title": "第一幕",
                    "scenes": [
                        {
                            "scene_id": "S1",
                            "items": [{"item_id": "I1", "type": "os", "text": "夜色低垂"}],
                        }
                    ],
                }
            ],
        },
    )

    nar_doc: dict[str, Any] = {
        "schema": "narration.v1",
        "mode": mode,
        "episode_part": 1,
        "based_on": {"script": "script/v1"},
        "target_ms": 55000,
        "max_ms": 180000,
        "voice": "narrator" if mode == "condense_original" else "first_person",
        "beats": [
            {
                "beat_id": "b1",
                "role": "hook",
                "lines": [
                    {
                        "line_id": "n01",
                        "text": "原本第一句",
                        **(
                            {"source_span": {"asset_id": "m1", "start_ms": 1000, "end_ms": 3000}}
                            if mode == "condense_original"
                            else {}
                        ),
                    },
                    {
                        "line_id": "n02",
                        "text": "原本第二句",
                        **(
                            {"source_span": {"asset_id": "m1", "start_ms": 3000, "end_ms": 5000}}
                            if mode == "condense_original"
                            else {}
                        ),
                    },
                ],
                "locked": False,
            },
            {
                "beat_id": "b2",
                "role": "cliffhanger",
                "lines": [
                    {
                        "line_id": "n03",
                        "text": "鎖定結局句",
                        **(
                            {"source_span": {"asset_id": "m1", "start_ms": 6000, "end_ms": 9000}}
                            if mode == "condense_original"
                            else {}
                        ),
                    }
                ],
                "locked": True,
                "proposal": {
                    "lines": [{"line_id": "n03", "text": "AI 試圖覆蓋鎖定段"}],
                    "reason": "測試鎖定保護",
                },
            },
        ],
        "estimated_ms": 8000,
    }
    ctx.artifacts.save_artifact("narration", nar_doc)

    vo_doc: dict[str, Any] = {
        "schema": "voiceover.v1",
        "mode": mode,
        "based_on": {"narration": "narration/v1"},
        "audio": (
            None
            if mode == "condense_original"
            else {
                "root": "project",
                "path": "audio/vo.wav",
                "duration_ms": 8000,
                "source": "import",
            }
        ),
        "segments_imported": [],
        "alignment": {
            "engine": "original_source_span" if mode == "condense_original" else "sherpa-onnx",
            "lines": [
                {"line_id": "n01", "start_ms": 0, "end_ms": 2000, "score": 1.0},
                {"line_id": "n02", "start_ms": 2000, "end_ms": 4000, "score": 1.0},
                {"line_id": "n03", "start_ms": 4000, "end_ms": 7000, "score": 1.0},
            ],
        },
        "mismatches": [],
    }
    ctx.artifacts.save_artifact("voiceover", vo_doc)

    tl_doc: dict[str, Any] = {
        "schema": "timeline.v1",
        "version": 1,
        "based_on": {"voiceover": "voiceover/v1"},
        "format": {"width": 1080, "height": 1920, "fps": 30},
        "tracks": {
            "V1": [
                {
                    "clip_id": "v01",
                    "beat_id": "b1",
                    "covers": ["n01", "n02"],
                    "src": {"asset_id": "m1", "in_ms": 1000, "out_ms": 5000},
                    "speed": 1.0,
                    "layout": "fill",
                    "crop": {
                        "mode": "shots",
                        "shots": [
                            {
                                "shot_id": "sh_1",
                                "in_ms": 1000,
                                "out_ms": 2500,
                                "layout": "fill",
                                "cx": 0.4,
                                "cy": 0.5,
                                "zoom": 1.0,
                            },
                            {
                                "shot_id": "sh_2",
                                "in_ms": 2500,
                                "out_ms": 4000,
                                "layout": "fit_blur",
                                "cx": 0.5,
                                "cy": 0.5,
                                "zoom": 1.0,
                                "fit_zoom": 2.0,
                            },
                            {
                                "shot_id": "sh_3",
                                "in_ms": 4000,
                                "out_ms": 5000,
                                "layout": "fill",
                                "cx": 0.6,
                                "cy": 0.5,
                                "zoom": 1.0,
                            },
                        ],
                    },
                    "candidates": [
                        {
                            "asset_id": "m1",
                            "in_ms": 8000,
                            "out_ms": 12000,
                            "score": 0.9,
                            "reason": "alt",
                            "tags": {"framing": "closeup"},
                        }
                    ],
                    "proposal": None,
                    "fx": {"sub_blur": "auto"},
                    "locked": False,
                    "by": "ai",
                },
                {
                    "clip_id": "v02",
                    "beat_id": "b2",
                    "covers": ["n03"],
                    "src": {"asset_id": "m1", "in_ms": 6000, "out_ms": 9000},
                    "speed": 1.0,
                    "layout": "fill",
                    "crop": {
                        "mode": "shots",
                        "shots": [
                            {
                                "shot_id": "sh_4",
                                "in_ms": 6000,
                                "out_ms": 9000,
                                "layout": "fill",
                                "cx": 0.5,
                                "cy": 0.5,
                                "zoom": 1.0,
                            }
                        ],
                    },
                    "candidates": [
                        {
                            "asset_id": "m1",
                            "in_ms": 9000,
                            "out_ms": 12000,
                            "score": 0.85,
                            "reason": "locked_cand",
                            "tags": {"framing": "wide"},
                        }
                    ],
                    "proposal": {
                        "src": {"asset_id": "m1", "in_ms": 9500, "out_ms": 12500},
                        "layout": "fit_blur",
                        "reason": "預先存在的紅筆提案",
                    },
                    "fx": {"sub_blur": "auto"},
                    "locked": True,
                    "by": "user",
                },
            ],
            "V2": [],
            "A1": [
                {
                    "clip_id": "a01",
                    "src": {"kind": "voiceover", "ref": "voiceover/v1"},
                    "at_ms": 0,
                }
            ],
            "A2": [
                {
                    "clip_id": "m01",
                    "src": {"root": "project", "path": "audio/bgm.mp3"},
                    "at_ms": 0,
                    "gain_db": -14.0,
                    "duck_under": "A1",
                    "fade_in_ms": 0,
                    "fade_out_ms": 1500,
                }
            ],
            "A3": [],
            "T": [{"from": "voiceover/v1", "style": "series"}],
        },
        "links": [],
        "ui": {"selected": ["v01"], "playhead_ms": 0},
    }
    ctx.artifacts.save_working_timeline(tl_doc)
    ctx.project.stages["narrate"] = StageState(state="done", artifact="narration/v1")
    ctx.project.stages["voice"] = StageState(state="done", artifact="voiceover/v1")
    ctx.project.stages["arrange"] = StageState(state="active", artifact="timeline/working")
    ctx.save_project()
    return ctx


# ============================================================================
# 1. Path Traversal & Boundary Security
# ============================================================================


@pytest.mark.parametrize("bad_path", TRAVERSAL_INPUTS)
def test_schemas_and_settings_reject_traversal_and_mixed_slashes(
    tmp_path: Path, bad_path: str
) -> None:
    vo_payload = {
        "schema": "voiceover.v1",
        "mode": "rewrite_narration",
        "based_on": {"narration": "narration/v1"},
        "audio": {"root": "project", "path": bad_path, "duration_ms": 1000, "source": "import"},
        "alignment": {"engine": "test", "lines": []},
        "mismatches": [],
    }
    with pytest.raises(jsonschema.ValidationError):
        validate_json(vo_payload, "voiceover", version=1)
    with pytest.raises(ValidationError):
        MODEL_MAP[("voiceover", 1)].model_validate(vo_payload)

    with pytest.raises(PathTraversalError):
        validate_relative_path(bad_path)
    with pytest.raises(PathTraversalError):
        safe_join(tmp_path, bad_path)


def test_settings_safe_join_rejects_empty_and_whitespace(tmp_path: Path) -> None:
    for blank in ("", "   ", "\t"):
        with pytest.raises(PathTraversalError):
            validate_relative_path(blank)
        with pytest.raises(PathTraversalError):
            safe_join(tmp_path, blank)


def test_http_server_blocks_traversal_on_media_fonts_ui_and_import_assets(tmp_path: Path) -> None:
    ctx = _seed_full_project(tmp_path)
    ui_dir = tmp_path / "ui"
    ui_dir.mkdir()
    (ui_dir / "index.html").write_text("<html>UI</html>", encoding="utf-8")
    fonts_dir = tmp_path / "fonts"
    fonts_dir.mkdir()
    (fonts_dir / "ok.otf").write_bytes(b"FONT")

    # Sentinel secret files outside allowed directories
    (tmp_path / "secret.txt").write_text("SECRET_LEAK", encoding="utf-8")
    (tmp_path / "secret.otf").write_bytes(b"SECRET_FONT_LEAK")

    token = "challenger-sec-tok"
    state = StudioRuntimeState(
        store=ProjectStore(data_dir=tmp_path / "data"),
        project_ctx=ctx,
        data_dir=tmp_path / "data",
        ui_dir=ui_dir,
        fonts_dirs=[fonts_dir],
    )
    server, port = start_http_server(state=state, host="127.0.0.1", port=0, token=token)
    thread = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
    )
    thread.start()
    try:
        # Raw HTTP paths (avoiding urllib client-side dot-segment normalization)
        raw_probes = [
            f"/../secret.txt?token={token}",
            f"/%2e%2e/secret.txt?token={token}",
            f"/a%5c..%5c..%5csecret.txt?token={token}",
            f"/..%5csecret.txt?token={token}",
            f"/fonts/../secret.otf?token={token}",
            f"/fonts/%2e%2e/secret.otf?token={token}",
            f"/fonts/a%5c..%5c..%5csecret.otf?token={token}",
            f"/media/m1/proxy?path=../secret.txt&token={token}",
            f"/media/m1/proxy?path=%2e%2e/secret.txt&token={token}",
            f"/media/m1/proxy?path=a%5c..%5c..%5csecret.txt&token={token}",
            f"/media/m1/ref?path=a/../../secret.txt&token={token}",
            f"/media/m1/ref?path=a%5c..%5c..%5csecret.txt&token={token}",
            f"/media/m1/thumb?path=%2e%2e%2fsecret.txt&token={token}",
            f"/media/m1/audio?path=..%5csecret.txt&token={token}",
        ]
        for raw_path in raw_probes:
            status, _, body = _raw_http(port, "GET", raw_path)
            assert status == 400, f"Expected 400 for traversal probe {raw_path}, got {status}"
            assert b"SECRET_LEAK" not in body and b"SECRET_FONT_LEAK" not in body

        # Double-encoded %252e%252e does not traverse (SPA fallback 200 or 400/404, never leaks)
        for dbl_path in (
            f"/%252e%252e/secret.txt?token={token}",
            f"/fonts/%252e%252e/secret.otf?token={token}",
            f"/media/m1/ref?path=%252e%252e%2fsecret.txt&token={token}",
        ):
            status, _, body = _raw_http(port, "GET", dbl_path)
            assert status in (200, 400, 404)
            assert b"SECRET_LEAK" not in body and b"SECRET_FONT_LEAK" not in body

        # import_assets traversal rejection
        for bad_rel in ("../secret.txt", "a/../../secret.txt", r"a\..\..\secret.txt"):
            st, _, raw = _raw_http(
                port,
                "POST",
                "/api/tools/import_assets",
                headers={
                    "X-Studio-Token": token,
                    "Content-Type": "application/json",
                },
                body=json.dumps({"paths": [bad_rel]}).encode("utf-8"),
            )
            assert st == 400
            res = json.loads(raw.decode("utf-8"))
            assert res["isError"] is True
            assert res["error_code"] == "PATH_TRAVERSAL"

        # import_assets with encoded %2e%2e never resolves parent traversal
        st_enc, _, raw_enc = _raw_http(
            port,
            "POST",
            "/api/tools/import_assets",
            headers={"X-Studio-Token": token, "Content-Type": "application/json"},
            body=json.dumps({"paths": ["%2e%2e/secret.txt"]}).encode("utf-8"),
        )
        assert st_enc in (400, 404)
        assert json.loads(raw_enc.decode("utf-8"))["isError"] is True

        # Valid import_assets (PNG into inbox) succeeds with sub_blur='off' + slow-push keyframes
        still_path = ctx.project_dir / "inbox" / "gen_shot.png"
        still_path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (1080, 1920), (30, 40, 80)).save(still_path)
        st_ok, _, raw_ok = _raw_http(
            port,
            "POST",
            "/api/tools/import_assets",
            headers={"X-Studio-Token": token, "Content-Type": "application/json"},
            body=json.dumps({"paths": ["inbox/gen_shot.png"], "origin": "ai_generated"}).encode(
                "utf-8"
            ),
        )
        assert st_ok == 200
        ok_res = json.loads(raw_ok.decode("utf-8"))
        assert ok_res["isError"] is False
        tl_after = ctx.artifacts.load_working_timeline()
        assert tl_after is not None and len(tl_after["tracks"]["V2"]) == 1
        assert tl_after["tracks"]["V2"][0]["fx"]["sub_blur"] == "off"
        assert tl_after["tracks"]["V2"][0]["crop"]["mode"] == "keyframes"
    finally:
        server.shutdown()
        server.server_close()
        ctx.close()


# ============================================================================
# 2. Command Bus / MCP / Lock / Undo Integrity
# ============================================================================


def test_batch_plus_single_undo_restores_exact_state(tmp_path: Path) -> None:
    ctx = _seed_full_project(tmp_path)
    bus = CommandBus()
    try:
        initial = copy.deepcopy(ctx.artifacts.load_working_timeline())
        res = bus.execute(
            ctx,
            "batch",
            {
                "ops": [
                    {"op": "trim", "payload": {"clip_id": "v01", "in_ms": 1500, "out_ms": 4500}},
                    {"op": "slip", "payload": {"clip_id": "v01", "delta_ms": 200}},
                    {"op": "set_layout", "payload": {"clip_id": "v01", "layout": "fit_blur"}},
                    {"op": "split_clip", "payload": {"clip_id": "v01", "split_ms": 3000}},
                    {"op": "set_music", "payload": {"gain_db": -18.0, "fade_out_ms": 900}},
                ]
            },
            actor="user",
            base_version=1,
        )
        assert res.version == 2
        assert len(res.data["timeline"]["tracks"]["V1"]) == 3

        undone = bus.execute(ctx, "undo", {}, actor="user")
        assert undone.version == 1
        assert undone.data["timeline"] == initial
        assert ctx.artifacts.load_working_timeline() == initial
    finally:
        ctx.close()


def test_trim_and_slip_preserve_shot_boundaries_and_gaplessness(tmp_path: Path) -> None:
    ctx = _seed_full_project(tmp_path)
    bus = CommandBus()
    try:
        # 1. Shrink across shot boundaries: [1000, 5000] -> [2000, 4200]
        r1 = bus.execute(
            ctx, "trim", {"clip_id": "v01", "in_ms": 2000, "out_ms": 4200}, actor="user"
        )
        c1 = r1.data["timeline"]["tracks"]["V1"][0]
        shots1 = c1["crop"]["shots"]
        assert shots1[0]["in_ms"] == c1["src"]["in_ms"] == 2000
        assert shots1[-1]["out_ms"] == c1["src"]["out_ms"] == 4200
        for idx in range(1, len(shots1)):
            assert shots1[idx]["in_ms"] == shots1[idx - 1]["out_ms"]

        # 2. Shrink entirely inside a single middle shot: [2600, 3800]
        r2 = bus.execute(
            ctx, "trim", {"clip_id": "v01", "in_ms": 2600, "out_ms": 3800}, actor="user"
        )
        c2 = r2.data["timeline"]["tracks"]["V1"][0]
        shots2 = c2["crop"]["shots"]
        assert len(shots2) == 1
        assert shots2[0]["in_ms"] == c2["src"]["in_ms"] == 2600
        assert shots2[-1]["out_ms"] == c2["src"]["out_ms"] == 3800

        # 3. Expand outward via trim: [2400, 4200]
        r3 = bus.execute(
            ctx, "trim", {"clip_id": "v01", "in_ms": 2400, "out_ms": 4200}, actor="user"
        )
        c3 = r3.data["timeline"]["tracks"]["V1"][0]
        assert c3["crop"]["shots"][0]["in_ms"] == c3["src"]["in_ms"] == 2400
        assert c3["crop"]["shots"][-1]["out_ms"] == c3["src"]["out_ms"] == 4200

        # 4. Slip negative (-400ms) -> [2000, 3800]
        r4 = bus.execute(ctx, "slip", {"clip_id": "v01", "delta_ms": -400}, actor="user")
        c4 = r4.data["timeline"]["tracks"]["V1"][0]
        assert c4["src"]["in_ms"] == 2000 and c4["src"]["out_ms"] == 3800
        assert c4["crop"]["shots"][0]["in_ms"] == 2000
        assert c4["crop"]["shots"][-1]["out_ms"] == 3800

        # 5. Slip past 0ms rejected
        with pytest.raises(ValueError):
            bus.execute(ctx, "slip", {"clip_id": "v01", "delta_ms": -5000}, actor="user")
    finally:
        ctx.close()


def test_actor_ai_rejected_on_locked_clip_and_beat_across_bus_http_and_mcp(
    tmp_path: Path,
) -> None:
    ctx = _seed_full_project(tmp_path)
    bus = CommandBus()
    token = "lock-test-tok"
    state = StudioRuntimeState(
        store=ProjectStore(data_dir=tmp_path / "data"),
        project_ctx=ctx,
        data_dir=tmp_path / "data",
    )
    server, port = start_http_server(state=state, host="127.0.0.1", port=0, token=token)
    thread = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
    )
    thread.start()
    mcp_proc: subprocess.Popen[str] | None = None
    try:
        # 1. CommandBus direct checks on locked clip v02 and locked beat b2
        for op, payload in (
            (
                "replace_src",
                {"clip_id": "v02", "src": {"asset_id": "m1", "in_ms": 0, "out_ms": 1000}},
            ),
            ("trim", {"clip_id": "v02", "in_ms": 6200, "out_ms": 8800}),
            ("slip", {"clip_id": "v02", "delta_ms": 200}),
            ("split_clip", {"clip_id": "v02", "split_ms": 7500}),
            ("set_layout", {"clip_id": "v02", "layout": "fit_blur"}),
            ("set_crop", {"clip_id": "v02", "cx": 0.4, "cy": 0.5, "zoom": 1.2}),
            ("set_fx", {"clip_id": "v02", "sub_blur": "off"}),
            ("pick_candidate", {"clip_id": "v02", "candidate_index": 0}),
            (
                "propose_clip",
                {"clip_id": "v02", "src": {"asset_id": "m1", "in_ms": 0, "out_ms": 1000}},
            ),
            ("set_lock", {"clip_id": "v02", "locked": False}),
            ("remove", {"clip_id": "v02"}),
        ):
            with pytest.raises(LockedError):
                bus.execute(ctx, op, payload, actor="ai")

        with pytest.raises(LockedError):
            bus.execute(
                ctx,
                "propose_narration",
                {"beat_id": "b2", "lines": [{"line_id": "n03", "text": "擅改"}], "reason": "r"},
                actor="ai",
            )

        # 2. HTTP X-Studio-Actor: ai returns 423 LOCKED
        for tool_name, args in (
            ("trim_clip", {"clip_id": "v02", "in_ms": 6200, "out_ms": 8800}),
            ("set_layout", {"clip_id": "v02", "layout": "fit_blur"}),
            ("set_lock", {"clip_id": "v02", "locked": False}),
            (
                "propose_narration",
                {"beat_id": "b2", "lines": [{"line_id": "n03", "text": "HTTP AI"}], "reason": "r"},
            ),
        ):
            st, _, raw = _raw_http(
                port,
                "POST",
                f"/api/tools/{tool_name}",
                headers={
                    "X-Studio-Token": token,
                    "X-Studio-Actor": "ai",
                    "Content-Type": "application/json",
                },
                body=json.dumps(args).encode("utf-8"),
            )
            assert st == 423, f"Expected 423 LOCKED for {tool_name}, got {st}: {raw!r}"
            assert json.loads(raw.decode("utf-8"))["error_code"] == "LOCKED"

        # 3. MCP proxy tools/call (always actor='ai') rejected with LOCKED
        env = os.environ.copy()
        env["SHORTS_STUDIO_ENGINE_URL"] = f"http://127.0.0.1:{port}"
        env["SHORTS_STUDIO_TOKEN"] = token
        env["SHORTS_STUDIO_DATA_DIR"] = str(tmp_path / "data")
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

        def rpc(req_id: int, method: str, params: dict[str, Any]) -> dict[str, Any]:
            assert (
                mcp_proc is not None and mcp_proc.stdin is not None and mcp_proc.stdout is not None
            )
            mcp_proc.stdin.write(
                json.dumps({"jsonrpc": "2.0", "id": req_id, "method": method, "params": params})
                + "\n"
            )
            mcp_proc.stdin.flush()
            return json.loads(mcp_proc.stdout.readline().strip())

        rpc(1, "initialize", {"capabilities": {}})
        mcp_res = rpc(
            2,
            "tools/call",
            {"name": "set_layout", "arguments": {"clip_id": "v02", "layout": "fit_blur"}},
        )
        assert mcp_res["result"]["isError"] is True
        payload = json.loads(mcp_res["result"]["content"][0]["text"])
        assert payload["error_code"] == "LOCKED"
    finally:
        if mcp_proc is not None:
            if mcp_proc.stdin:
                mcp_proc.stdin.close()
            mcp_proc.wait(timeout=5)
        server.shutdown()
        server.server_close()
        ctx.close()


def test_ai_cannot_accept_or_reject_proposal_on_locked_clip(tmp_path: Path) -> None:
    """Regression: accept_proposal / reject_proposal with actor='ai' must reject locked clips."""
    ctx = _seed_full_project(tmp_path)
    bus = CommandBus()
    try:
        with pytest.raises(LockedError):
            bus.execute(ctx, "accept_proposal", {"clip_id": "v02"}, actor="ai")
        with pytest.raises(LockedError):
            bus.execute(ctx, "reject_proposal", {"clip_id": "v02"}, actor="ai")
    finally:
        ctx.close()


def test_ai_cannot_resolve_narration_proposal_on_locked_beat(tmp_path: Path) -> None:
    """Regression: resolve_narration_proposal with actor='ai' must reject locked beats."""
    ctx = _seed_full_project(tmp_path)
    bus = CommandBus()
    try:
        with pytest.raises(LockedError):
            bus.execute(
                ctx,
                "resolve_narration_proposal",
                {"target_id": "b2", "accept": True},
                actor="ai",
            )
    finally:
        ctx.close()


@pytest.mark.parametrize("mode", ["rewrite_narration", "condense_original"])
def test_update_caption_text_keeps_voiceover_and_timeline_fresh(tmp_path: Path, mode: str) -> None:
    ctx = _seed_full_project(tmp_path, mode=mode)
    bus = CommandBus()
    try:
        before = compute_staleness(ctx)
        assert before["narration"].stale is False
        assert before["voiceover"].stale is False
        assert before["timeline"].stale is False

        res = bus.execute(
            ctx,
            "update_caption_text",
            {"line_id": "n01", "caption_text": "僅修改字幕錯別字"},
            actor="user",
        )
        assert res.version == 1
        assert ctx.artifacts.latest_version("narration") == 1

        after = compute_staleness(ctx)
        assert after["narration"].stale is False
        assert after["voiceover"].stale is False
        assert after["timeline"].stale is False
        assert ctx.project.stages["voice"].state == "done"
        assert ctx.project.stages["arrange"].state == "active"

        # Now changing spoken narration via save_narration MUST mark voiceover & timeline stale
        nar = copy.deepcopy(res.data["narration"])
        nar["beats"][0]["lines"][0]["text"] = "整個重寫配音稿"
        bus.execute(ctx, "save_narration", {"beats": nar["beats"]}, actor="user", base_version=1)
        assert ctx.artifacts.latest_version("narration") == 2
        stale_after = compute_staleness(ctx)
        assert stale_after["voiceover"].stale is True
        assert stale_after["timeline"].stale is True
    finally:
        ctx.close()


# ============================================================================
# 3. Mode A / Mode B & CapCut Free Edition Invariants
# ============================================================================


def test_over_180s_narration_emits_split_suggestion_for_ep1_ep2() -> None:
    items: list[ScriptItem] = []
    lines_json: list[dict[str, Any]] = []
    cur = 0
    for idx in range(25):
        iid = f"I{idx + 1:04d}"
        txt = f"第{idx + 1}段緊湊推進的劇情台詞"
        items.append(ScriptItem(item_id=iid, type="os", text=txt))
        lines_json.append(
            {
                "line_id": f"L{idx + 1:04d}",
                "item_id": iid,
                "start_ms": cur,
                "end_ms": cur + 9000,
                "text": txt,
            }
        )
        cur += 9500

    script = ScriptV1(
        schema="script.v1",
        acts=[
            ScriptAct(
                act_id="A1",
                title="第一幕",
                scenes=[ScriptScene(scene_id="S1", items=items)],
            )
        ],
    )
    nar = extract_condense_narration(
        script=script,
        lines_data={"source": "srt", "lines": lines_json},
        asset_id="m1",
        target_ms=55000,
        max_ms=180000,
    )
    assert nar.estimated_ms <= 180000
    assert nar.split_suggestion is not None
    assert nar.split_suggestion.recommended is True
    assert nar.split_suggestion.ep1_end_beat_id == nar.beats[-1].beat_id
    assert (nar.split_suggestion.estimated_ep1_ms or 0) > 0
    assert (nar.split_suggestion.estimated_ep2_ms or 0) > 0


def test_mode_a_multi_a1_capcut_export_auto_increments_and_free_edition_valid(
    tmp_path: Path,
) -> None:
    if not MASTER_MP4.is_file():
        pytest.skip("Synthetic master_16x9.mp4 not generated")

    proj_dir = tmp_path / "proj_cc_mode_a"
    proj_dir.mkdir()
    logo_path = proj_dir / "logo.png"
    logo = Image.new("RGBA", (1920, 1080), (0, 0, 0, 0))
    for y in range(40, 100):
        for x in range(1500, 1800):
            logo.putpixel((x, y), (200, 40, 30, 255))
    logo.save(logo_path)

    nar = NarrationV1(
        schema="narration.v1",
        mode="condense_original",
        based_on={"script": "script/v1"},
        voice="narrator",
        beats=[
            NarrationBeat(
                beat_id="b1",
                role="hook",
                lines=[
                    NarrationLine(
                        line_id="n01",
                        text="原音第一段",
                        source_span=SourceSpan(asset_id="m1", start_ms=0, end_ms=3000),
                    )
                ],
            ),
            NarrationBeat(
                beat_id="b2",
                role="twist",
                lines=[
                    NarrationLine(
                        line_id="n02",
                        text="原音第二段",
                        source_span=SourceSpan(asset_id="m1", start_ms=6000, end_ms=9000),
                    )
                ],
            ),
            NarrationBeat(
                beat_id="b3",
                role="cliffhanger",
                lines=[
                    NarrationLine(
                        line_id="n03",
                        text="原音第三段",
                        source_span=SourceSpan(asset_id="m1", start_ms=11000, end_ms=13500),
                    )
                ],
            ),
        ],
        estimated_ms=8500,
    )
    vo = VoiceoverV1(
        schema="voiceover.v1",
        mode="condense_original",
        based_on=VoiceoverBasedOn(narration="narration/v1"),
        audio=None,
        alignment=AlignmentInfo(
            engine="original_source_span",
            lines=[
                AlignedLine(line_id="n01", start_ms=0, end_ms=3000, score=1.0),
                AlignedLine(line_id="n02", start_ms=3000, end_ms=6000, score=1.0),
                AlignedLine(line_id="n03", start_ms=6000, end_ms=8500, score=1.0),
            ],
        ),
        mismatches=[],
    )
    tl = TimelineV1(
        schema="timeline.v1",
        version=1,
        based_on={"narration": "narration/v1"},
        format=CanvasFormat(width=1080, height=1920, fps=30),
        tracks=TimelineTracks(
            V1=[
                VideoClip(
                    clip_id="v01",
                    beat_id="b1",
                    covers=["n01"],
                    src=MediaRangeSrc(asset_id="m1", in_ms=0, out_ms=3000),
                    layout="fill",
                    crop=CropSpec(
                        mode="shots",
                        shots=[
                            CropShot(
                                shot_id="s1",
                                in_ms=0,
                                out_ms=3000,
                                layout="fill",
                                cx=0.35,
                                cy=0.5,
                                zoom=1.0,
                            )
                        ],
                    ),
                    fx=VideoFx(sub_blur="auto", blur_box=BlurBox(y=0.8, h=0.12)),
                    locked=False,
                    by="ai",
                ),
                VideoClip(
                    clip_id="v02",
                    beat_id="b2",
                    covers=["n02"],
                    src=MediaRangeSrc(asset_id="m1", in_ms=6000, out_ms=9000),
                    layout="fit_blur",
                    fit_zoom=2.0,
                    crop=CropSpec(
                        mode="shots",
                        shots=[
                            CropShot(
                                shot_id="s2",
                                in_ms=6000,
                                out_ms=9000,
                                layout="fit_blur",
                                cx=0.5,
                                cy=0.5,
                                zoom=1.0,
                                fit_zoom=2.0,
                            )
                        ],
                    ),
                    fx=VideoFx(sub_blur="auto", blur_box=BlurBox(y=0.8, h=0.12)),
                    locked=False,
                    by="ai",
                ),
                VideoClip(
                    clip_id="v03",
                    beat_id="b3",
                    covers=["n03"],
                    src=MediaRangeSrc(asset_id="m1", in_ms=11000, out_ms=13500),
                    layout="fill",
                    crop=CropSpec(
                        mode="shots",
                        shots=[
                            CropShot(
                                shot_id="s3",
                                in_ms=11000,
                                out_ms=13500,
                                layout="fill",
                                cx=0.65,
                                cy=0.5,
                                zoom=1.0,
                            )
                        ],
                    ),
                    fx=VideoFx(sub_blur="auto", blur_box=BlurBox(y=0.8, h=0.12)),
                    locked=False,
                    by="ai",
                ),
            ],
            V2=[],
            A1=[
                AudioClip(
                    clip_id="a01",
                    src=MediaRangeSrc(asset_id="m1", in_ms=0, out_ms=3000),
                    at_ms=0,
                ),
                AudioClip(
                    clip_id="a02",
                    src=MediaRangeSrc(asset_id="m1", in_ms=6000, out_ms=9000),
                    at_ms=3000,
                ),
                AudioClip(
                    clip_id="a03",
                    src=MediaRangeSrc(asset_id="m1", in_ms=11000, out_ms=13500),
                    at_ms=6000,
                ),
            ],
            A2=[],
            A3=[],
            T=[CaptionTrackRef(**{"from": "narration/v1", "style": "series"})],
        ),
        ui=TimelineUiState(selected=[], playhead_ms=0),
    )

    out_root = tmp_path / "drafts"
    parser = _load_capcut_parser()

    d1 = export_capcut_draft(
        timeline=tl,
        narration=nar,
        voiceover=vo,
        project_dir=proj_dir,
        media_paths={"m1": MASTER_MP4},
        out_root=out_root,
        title="ModeACase",
        logo_path=logo_path,
        include_logo=True,
        template_dir=TEMPLATE_DIR,
    )
    assert d1.name == "ModeACase-ShortsStudio-v1"
    assert parser.verify_draft(d1, require_features=True) == []

    sentinel = d1 / "sentinel.keep"
    sentinel.write_text("do-not-overwrite", encoding="utf-8")

    dc1 = json.loads((d1 / "draft_content.json").read_text(encoding="utf-8"))
    video_effects = dc1["materials"]["video_effects"]
    assert len(video_effects) >= 1
    assert all(ve.get("enable_mask") is False for ve in video_effects)
    audio_tracks = [tr for tr in dc1["tracks"] if tr["type"] == "audio"]
    assert len(audio_tracks) == 1
    assert len(audio_tracks[0]["segments"]) == 3

    d2 = export_capcut_draft(
        timeline=tl,
        narration=nar,
        voiceover=vo,
        project_dir=proj_dir,
        media_paths={"m1": MASTER_MP4},
        out_root=out_root,
        title="ModeACase",
        logo_path=logo_path,
        include_logo=True,
        template_dir=TEMPLATE_DIR,
    )
    assert d2.name == "ModeACase-ShortsStudio-v2"
    assert sentinel.read_text(encoding="utf-8") == "do-not-overwrite"
    assert parser.verify_draft(d2, require_features=True) == []


# ============================================================================
# 4. HTTP 206 Range Edge Cases & Token Auth
# ============================================================================


def test_http_206_range_edge_cases_and_401_auth(tmp_path: Path) -> None:
    ctx = _seed_full_project(tmp_path)
    ui_dir = tmp_path / "ui"
    ui_dir.mkdir()
    (ui_dir / "index.html").write_text("<html>UI</html>", encoding="utf-8")

    master_path = ctx.resolve_media_path("m1")
    master_bytes = master_path.read_bytes()
    total_size = len(master_bytes)
    assert total_size > 2048

    empty_file = ctx.project_dir / "proxy" / "empty.mp4"
    empty_file.parent.mkdir(parents=True, exist_ok=True)
    empty_file.write_bytes(b"")

    token = "range-tok-401"
    state = StudioRuntimeState(
        store=ProjectStore(data_dir=tmp_path / "data"),
        project_ctx=ctx,
        data_dir=tmp_path / "data",
        ui_dir=ui_dir,
    )
    server, port = start_http_server(state=state, host="127.0.0.1", port=0, token=token)
    thread = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
    )
    thread.start()
    try:
        # 1. bytes=0-1023
        st1, h1, b1 = _raw_http(
            port, "GET", f"/media/m1/master?token={token}", headers={"Range": "bytes=0-1023"}
        )
        assert st1 == 206
        assert h1["content-range"] == f"bytes 0-1023/{total_size}"
        assert h1["content-length"] == "1024"
        assert b1 == master_bytes[:1024]

        # 2. Open-ended bytes=512-
        st2, h2, b2 = _raw_http(
            port, "GET", f"/media/m1/master?token={token}", headers={"Range": "bytes=512-"}
        )
        assert st2 == 206
        assert h2["content-range"] == f"bytes 512-{total_size - 1}/{total_size}"
        assert h2["content-length"] == str(total_size - 512)
        assert b2 == master_bytes[512:]

        # 3. Suffix bytes=-256
        st3, h3, b3 = _raw_http(
            port, "GET", f"/media/m1/master?token={token}", headers={"Range": "bytes=-256"}
        )
        assert st3 == 206
        assert h3["content-range"] == f"bytes {total_size - 256}-{total_size - 1}/{total_size}"
        assert b3 == master_bytes[-256:]

        # 4. Invalid / out-of-bounds -> 416 Range Not Satisfiable
        for bad_range in (
            f"bytes={total_size}-",
            f"bytes={total_size + 500}-{total_size + 600}",
            "bytes=500-100",
            "bytes=-0",
            "bytes=-",
            "bytes=abc-def",
            "items=0-10",
        ):
            st_416, h_416, b_416 = _raw_http(
                port,
                "GET",
                f"/media/m1/master?token={token}",
                headers={"Range": bad_range},
            )
            assert st_416 == 416, f"Expected 416 for {bad_range!r}, got {st_416}"
            assert h_416["content-range"] == f"bytes */{total_size}"
            assert b_416 == b""

        # Empty file Range -> 416 bytes */0
        st_empty, h_empty, _ = _raw_http(
            port,
            "GET",
            f"/media/m1/proxy?path=proxy/empty.mp4&token={token}",
            headers={"Range": "bytes=0-0"},
        )
        assert st_empty == 416
        assert h_empty["content-range"] == "bytes */0"

        # 5. Missing or bad token -> 401 across endpoints
        for endpoint in ("/api/health", "/api/state", "/api/tools", "/media/m1/master", "/"):
            st_missing, _, _ = _raw_http(port, "GET", endpoint)
            assert st_missing == 401
            st_bad_hdr, _, _ = _raw_http(
                port, "GET", endpoint, headers={"X-Studio-Token": "wrong-token"}
            )
            assert st_bad_hdr == 401
            st_bad_qry, _, _ = _raw_http(port, "GET", f"{endpoint}?token=wrong-token")
            assert st_bad_qry == 401
    finally:
        server.shutdown()
        server.server_close()
        ctx.close()


# ============================================================================
# 5. Engine-UI Isolation & UI No-backdrop-filter Check
# ============================================================================


def test_engine_ast_isolation_and_no_dynamic_ui_imports() -> None:
    pkg_root = REPO_ROOT / "engine" / "shorts_studio"
    py_files = list(pkg_root.rglob("*.py"))
    assert py_files

    violations: list[str] = []
    for path in py_files:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.split(".")[0] in FORBIDDEN_UI_PREFIXES:
                        violations.append(f"{path.relative_to(pkg_root)}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                if node.module.split(".")[0] in FORBIDDEN_UI_PREFIXES:
                    violations.append(f"{path.relative_to(pkg_root)}: from {node.module}")
            elif isinstance(node, ast.Call):
                func_name = ""
                if isinstance(node.func, ast.Name):
                    func_name = node.func.id
                elif isinstance(node.func, ast.Attribute):
                    func_name = node.func.attr
                if func_name in ("import_module", "__import__") and node.args:
                    arg0 = node.args[0]
                    if isinstance(arg0, ast.Constant) and isinstance(arg0.value, str):
                        if arg0.value.split(".")[0] in FORBIDDEN_UI_PREFIXES:
                            violations.append(
                                f"{path.relative_to(pkg_root)}: dynamic {func_name}({arg0.value!r})"
                            )

    assert not violations, f"Engine must not import UI packages: {violations}"


def test_ui_src_and_dist_have_zero_backdrop_filter() -> None:
    ui_src = REPO_ROOT / "ui" / "src"
    assert ui_src.is_dir()
    hits: list[str] = []
    for p in ui_src.rglob("*"):
        if p.is_file():
            txt = p.read_text(encoding="utf-8", errors="ignore").lower()
            if "backdrop-filter" in txt or "backdropfilter" in txt:
                hits.append(str(p.relative_to(REPO_ROOT)))

    dist_index = REPO_ROOT / "ui" / "dist" / "index.html"
    assert dist_index.is_file(), "ui/dist/index.html must be built"
    dist_txt = dist_index.read_text(encoding="utf-8", errors="ignore").lower()
    if "backdrop-filter" in dist_txt or "backdropfilter" in dist_txt:
        hits.append("ui/dist/index.html")

    assert not hits, f"Forbidden backdrop-filter found in UI: {hits}"
