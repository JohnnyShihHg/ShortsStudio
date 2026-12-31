"""TDD tests for P1-03: ToolRegistry, workflow/series YAML configs, and staleness tracking."""

from __future__ import annotations

from pathlib import Path

from shorts_studio.core.commands import CommandBus
from shorts_studio.core.project import ProjectStore
from shorts_studio.core.schemas import SCHEMA_DIR, load_yaml_and_parse
from shorts_studio.core.settings import AppSettings, save_settings
from shorts_studio.core.staleness import compute_staleness
from shorts_studio.core.tool_registry import ToolRegistry, build_core_registry
from shorts_studio.workflow import get_workflow_buttons, load_series, load_workflow

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_workflow_and_series_yamls_validate_against_v1_schemas() -> None:
    wf_path = REPO_ROOT / "workflows" / "ai-story-short-v1.yaml"
    sr_path = REPO_ROOT / "series" / "ebc-ai-story.yaml"
    assert wf_path.is_file()
    assert sr_path.is_file()

    wf_model = load_yaml_and_parse(wf_path, "workflow", version=1)
    sr_model = load_yaml_and_parse(sr_path, "series", version=1)
    assert wf_model is not None
    assert sr_model is not None

    wf = load_workflow("ai-story-short-v1", app_root=REPO_ROOT)
    sr = load_series("ebc-ai-story", app_root=REPO_ROOT)
    assert wf.series == "ebc-ai-story"
    assert sr.layout_defaults.free_capcut_mode is True
    assert sr.layout_defaults.fit_blur_scale == 2.0

    narrate_buttons = get_workflow_buttons(wf, step="narrate")
    assert isinstance(narrate_buttons, list) and len(narrate_buttons) >= 2


def test_tool_registry_static_catalog_validation_lock_and_extension_seam(tmp_path: Path) -> None:
    assert (SCHEMA_DIR / "project.v1.json").is_file()

    share = tmp_path / "share"
    share.mkdir()
    master = share / "ep01.mp4"
    master.write_bytes(b"V" * 2048)

    data_dir = tmp_path / "data"
    save_settings(
        AppSettings(media_roots={"share": str(share)}, projects_dir=str(tmp_path / "projects")),
        data_dir=data_dir,
    )
    store = ProjectStore(data_dir=data_dir)
    ctx = store.create_project(master_path=master, title="Registry Test")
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
                    "lines": [{"line_id": "n01", "text": "原句"}],
                    "locked": True,
                }
            ],
            "estimated_ms": 2000,
        },
    )

    try:
        registry = build_core_registry(store=store, current_project_getter=lambda: ctx)
        names = {t["name"] for t in registry.list_tools()}

        # Static full registration (ADR-0009): core + domain tools always present
        expected_core = {
            "list_projects",
            "open_project",
            "create_project",
            "get_project",
            "sync",
            "job_status",
            "focus_studio",
            "search_shots",
            "inspect_frames",
            "get_preferences",
            "remember_preference",
            "review_learned",
            "import_assets",
            "create_asset_request",
            "list_asset_requests",
            "ingest_status",
            "get_untagged_shots",
            "write_shot_annotations",
            "get_script",
            "get_story_lines",
            "propose_narration",
            "save_narration",
            "resolve_narration_proposal",
            "estimate_narration_duration",
            "export_narration_text",
            "import_voiceover",
            "align_voiceover",
            "get_alignment",
            "update_caption_text",
            "build_timeline",
            "get_timeline",
            "set_pacing",
            "propose_clip_replacement",
            "replace_src",
            "pick_candidate",
            "split_clip",
            "trim_clip",
            "slip_clip",
            "set_layout",
            "set_crop",
            "set_fx",
            "set_music",
            "set_lock",
            "undo",
            "export_capcut_draft",
            "export_srt",
            "render_video",
            "get_qc_report",
        }
        assert expected_core.issubset(names)

        # Validation error -> plain Chinese message
        code, bad_res = registry.call("save_narration", {"beats": "not-a-list"}, actor="user")
        assert code == 400
        assert bad_res["isError"] is True
        assert bad_res["error_code"] == "VALIDATION_ERROR"

        # Locked protection for actor="ai"
        code_lock, lock_res = registry.call(
            "save_narration",
            {
                "beats": [
                    {
                        "beat_id": "b1",
                        "role": "hook",
                        "lines": [{"line_id": "n01", "text": "AI想改"}],
                        "locked": True,
                    }
                ],
                "base_version": 1,
            },
            actor="ai",
        )
        assert code_lock == 423
        assert lock_res["isError"] is True
        assert lock_res["error_code"] == "LOCKED"

        # Extension seam allows Track B to attach/override domain handler cleanly
        def register_mock_domain(reg: ToolRegistry) -> None:
            reg.add_tool(
                name="build_timeline",
                description="Override build_timeline",
                input_model=reg.get_tool("build_timeline").input_model,
                mutating=True,
                handler=lambda args, actor: {
                    "overridden": True,
                    "strategy": getattr(args, "strategy", None),
                },
            )

        register_mock_domain(registry)
        code_ext, ext_res = registry.call("build_timeline", {"strategy": "auto"}, actor="user")
        assert code_ext == 200
        assert ext_res["data"]["overridden"] is True
    finally:
        ctx.close()


def test_staleness_caption_text_fresh_vs_narration_save_stale(tmp_path: Path) -> None:
    share = tmp_path / "share"
    share.mkdir()
    master = share / "ep01.mp4"
    master.write_bytes(b"V" * 2048)

    data_dir = tmp_path / "data"
    save_settings(
        AppSettings(media_roots={"share": str(share)}, projects_dir=str(tmp_path / "projects")),
        data_dir=data_dir,
    )
    store = ProjectStore(data_dir=data_dir)
    ctx = store.create_project(master_path=master, title="Staleness Test")
    try:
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
                        "lines": [{"line_id": "n01", "text": "他走了進來"}],
                        "locked": False,
                    }
                ],
                "estimated_ms": 2000,
            },
        )
        ctx.artifacts.save_artifact(
            "voiceover",
            {
                "schema": "voiceover.v1",
                "mode": "rewrite_narration",
                "based_on": {"narration": "narration/v1"},
                "audio": {
                    "root": "project",
                    "path": "audio/v1.mp3",
                    "duration_ms": 2000,
                    "source": "import",
                },
                "segments_imported": [],
                "alignment": {
                    "engine": "sherpa-onnx/paraformer-zh",
                    "lines": [{"line_id": "n01", "start_ms": 0, "end_ms": 1800, "score": 0.95}],
                },
                "mismatches": [],
            },
        )
        ctx.artifacts.save_working_timeline(
            {
                "schema": "timeline.v1",
                "version": 1,
                "based_on": {"voiceover": "voiceover/v1"},
                "format": {"width": 1080, "height": 1920, "fps": 30},
                "tracks": {
                    "V1": [],
                    "V2": [],
                    "A1": [],
                    "A2": [],
                    "A3": [],
                    "T": [{"from": "voiceover/v1", "style": "series"}],
                },
                "ui": {"selected": [], "playhead_ms": 0},
            }
        )

        # Fresh initially
        st0 = compute_staleness(ctx)
        assert st0["voiceover"].stale is False
        assert st0["timeline"].stale is False

        # update_caption_text does NOT mark voiceover/timeline stale
        bus = CommandBus()
        bus.execute(
            ctx,
            "update_caption_text",
            {"line_id": "n01", "caption_text": "她走了進來"},
            actor="user",
        )
        st1 = compute_staleness(ctx)
        assert st1["voiceover"].stale is False
        assert st1["timeline"].stale is False

        # save_narration creates narration/v2 -> marks voiceover & timeline stale
        bus.execute(
            ctx,
            "save_narration",
            {
                "beats": [
                    {
                        "beat_id": "b1",
                        "role": "hook",
                        "lines": [{"line_id": "n01", "text": "完全重寫的新台詞"}],
                        "locked": False,
                    }
                ]
            },
            actor="user",
            base_version=1,
        )
        st2 = compute_staleness(ctx)
        assert st2["voiceover"].stale is True
        assert st2["timeline"].stale is True
    finally:
        ctx.close()
