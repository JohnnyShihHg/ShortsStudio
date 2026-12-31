"""TDD tests for P1-02: Command Bus, events.jsonl, shots[] sync, locks, batch/undo."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
from shorts_studio.core.commands import (
    CommandBus,
    LockedError,
    VersionConflictError,
)
from shorts_studio.core.events import EventLog
from shorts_studio.core.project import ProjectStore
from shorts_studio.core.settings import AppSettings, save_settings


def _seed_project(tmp_path: Path):
    share = tmp_path / "share"
    share.mkdir()
    master = share / "ep01.mp4"
    master.write_bytes(b"M" * 2048)

    data_dir = tmp_path / "data"
    save_settings(
        AppSettings(media_roots={"share": str(share)}, projects_dir=str(tmp_path / "projects")),
        data_dir=data_dir,
    )
    store = ProjectStore(data_dir=data_dir)
    ctx = store.create_project(master_path=master, title="Cmd Test")

    narration = {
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
                "lines": [
                    {"line_id": "n01", "text": "如果有一天"},
                    {"line_id": "n02", "text": "燈籠自己動了"},
                ],
                "locked": False,
            },
            {
                "beat_id": "b2",
                "role": "cliffhanger",
                "lines": [{"line_id": "n03", "text": "門後有人影"}],
                "locked": True,
            },
        ],
        "estimated_ms": 6000,
    }
    ctx.artifacts.save_artifact("narration", narration)

    timeline = {
        "schema": "timeline.v1",
        "version": 1,
        "based_on": {"narration": "narration/v1"},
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
                                "shot_id": "sh_01",
                                "in_ms": 1000,
                                "out_ms": 3000,
                                "layout": "fill",
                                "cx": 0.5,
                                "cy": 0.5,
                                "zoom": 1.0,
                            },
                            {
                                "shot_id": "sh_02",
                                "in_ms": 3000,
                                "out_ms": 5000,
                                "layout": "fit_blur",
                                "cx": 0.45,
                                "cy": 0.5,
                                "zoom": 1.0,
                                "fit_zoom": 2.0,
                            },
                        ],
                    },
                    "candidates": [
                        {
                            "asset_id": "m1",
                            "in_ms": 12000,
                            "out_ms": 16000,
                            "score": 0.91,
                            "reason": "緊張特寫",
                            "tags": {"framing": "closeup", "emotion": "tense"},
                        },
                        {
                            "asset_id": "m1",
                            "in_ms": 20000,
                            "out_ms": 24000,
                            "score": 0.65,
                            "reason": "平靜遠景",
                            "tags": {"framing": "wide", "emotion": "calm"},
                        },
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
                    "crop": {"mode": "center"},
                    "candidates": [],
                    "proposal": None,
                    "fx": {"sub_blur": "auto"},
                    "locked": True,
                    "by": "user",
                },
            ],
            "V2": [],
            "A1": [],
            "A2": [
                {
                    "clip_id": "m01",
                    "src": {"root": "project", "path": "audio/bgm.mp3"},
                    "at_ms": 0,
                    "gain_db": -15.0,
                    "duck_under": "A1",
                    "fade_in_ms": 0,
                    "fade_out_ms": 1500,
                }
            ],
            "A3": [],
            "T": [{"from": "narration/v1", "style": "series"}],
        },
        "links": [],
        "ui": {"selected": ["v01"], "playhead_ms": 0},
    }
    ctx.artifacts.save_working_timeline(timeline)
    return ctx


def test_trim_and_slip_auto_slice_shots_and_validate(tmp_path: Path) -> None:
    ctx = _seed_project(tmp_path)
    bus = CommandBus()
    try:
        # Trim v01 inward from [1000, 5000] -> [1500, 4200]
        res = bus.execute(
            ctx,
            "trim",
            {"clip_id": "v01", "in_ms": 1500, "out_ms": 4200},
            actor="user",
            base_version=1,
        )
        assert res.version == 2
        v01 = res.data["timeline"]["tracks"]["V1"][0]
        assert v01["src"] == {"asset_id": "m1", "in_ms": 1500, "out_ms": 4200}
        shots = v01["crop"]["shots"]
        assert shots[0]["in_ms"] == 1500
        assert shots[0]["out_ms"] == 3000
        assert shots[1]["in_ms"] == 3000
        assert shots[1]["out_ms"] == 4200

        # Slip v01 by +500ms -> [2000, 4700], shots shift seamlessly
        res2 = bus.execute(
            ctx,
            "slip",
            {"clip_id": "v01", "delta_ms": 500},
            actor="user",
            base_version=2,
        )
        assert res2.version == 3
        v01_s = res2.data["timeline"]["tracks"]["V1"][0]
        assert v01_s["src"]["in_ms"] == 2000
        assert v01_s["src"]["out_ms"] == 4700
        assert v01_s["crop"]["shots"][0]["in_ms"] == 2000
        assert v01_s["crop"]["shots"][-1]["out_ms"] == 4700
    finally:
        ctx.close()


def test_version_conflict_locked_protection_and_proposals(tmp_path: Path) -> None:
    ctx = _seed_project(tmp_path)
    bus = CommandBus()
    try:
        # Stale base_version raises VersionConflictError
        with pytest.raises(VersionConflictError) as exc_info:
            bus.execute(
                ctx,
                "set_layout",
                {"clip_id": "v01", "layout": "fit_blur", "fit_zoom": 2.0},
                actor="user",
                base_version=99,
            )
        assert exc_info.value.current_version == 1

        # AI cannot touch locked v02
        with pytest.raises(LockedError):
            bus.execute(
                ctx,
                "replace_src",
                {"clip_id": "v02", "src": {"asset_id": "m1", "in_ms": 100, "out_ms": 500}},
                actor="ai",
                base_version=1,
            )

        # AI proposes clip replacement on unlocked v01, then user accepts
        r_prop = bus.execute(
            ctx,
            "propose_clip",
            {
                "clip_id": "v01",
                "src": {"asset_id": "m1", "in_ms": 12000, "out_ms": 16000},
                "layout": "fit_blur",
                "reason": "改用緊張特寫",
            },
            actor="ai",
            base_version=1,
        )
        assert r_prop.data["timeline"]["tracks"]["V1"][0]["proposal"] is not None

        r_acc = bus.execute(ctx, "accept_proposal", {"clip_id": "v01"}, actor="user")
        v01 = r_acc.data["timeline"]["tracks"]["V1"][0]
        assert v01["proposal"] is None
        assert v01["src"]["in_ms"] == 12000
        assert v01["layout"] == "fit_blur"

        # Reject proposal workflow
        bus.execute(
            ctx,
            "propose_clip",
            {
                "clip_id": "v01",
                "src": {"asset_id": "m1", "in_ms": 20000, "out_ms": 24000},
                "reason": "另一備案",
            },
            actor="ai",
        )
        r_rej = bus.execute(ctx, "reject_proposal", {"clip_id": "v01"}, actor="user")
        assert r_rej.data["timeline"]["tracks"]["V1"][0]["proposal"] is None
        assert r_rej.data["timeline"]["tracks"]["V1"][0]["src"]["in_ms"] == 12000
    finally:
        ctx.close()


def test_pick_candidate_logs_tags_snapshot_and_set_selection_non_versioning(
    tmp_path: Path,
) -> None:
    ctx = _seed_project(tmp_path)
    bus = CommandBus()
    try:
        # set_selection MUST NOT bump version
        r_sel = bus.execute(
            ctx,
            "set_selection",
            {"selected": ["v02"], "playhead_ms": 3500},
            actor="user",
        )
        assert r_sel.version == 1
        assert r_sel.data["timeline"]["ui"] == {"selected": ["v02"], "playhead_ms": 3500}

        # pick_candidate logs chosen + rejected tags snapshot to events.jsonl
        r_pick = bus.execute(
            ctx,
            "pick_candidate",
            {"clip_id": "v01", "candidate_index": 0},
            actor="user",
            base_version=1,
        )
        assert r_pick.version == 2
        assert r_pick.data["timeline"]["tracks"]["V1"][0]["src"]["in_ms"] == 12000

        events = EventLog(ctx.events_path).read_all()
        pick_evt = [e for e in events if e.op == "pick_candidate"][-1]
        assert pick_evt.tags_snapshot is not None
        assert pick_evt.tags_snapshot["chosen"] == {"framing": "closeup", "emotion": "tense"}
        assert pick_evt.tags_snapshot["rejected"] == [{"framing": "wide", "emotion": "calm"}]
        assert pick_evt.tags_snapshot["role"] == "hook"
    finally:
        ctx.close()


def test_batch_single_undo_restores_exact_initial_state(tmp_path: Path) -> None:
    ctx = _seed_project(tmp_path)
    bus = CommandBus()
    try:
        initial = copy.deepcopy(ctx.artifacts.load_working_timeline())

        r_batch = bus.execute(
            ctx,
            "batch",
            {
                "ops": [
                    {"op": "set_layout", "payload": {"clip_id": "v01", "layout": "fit_black"}},
                    {"op": "split_clip", "payload": {"clip_id": "v01", "split_ms": 3000}},
                    {"op": "set_music", "payload": {"gain_db": -12.0, "fade_out_ms": 1200}},
                ]
            },
            actor="user",
            base_version=1,
        )
        assert r_batch.version == 2
        assert len(r_batch.data["timeline"]["tracks"]["V1"]) == 3

        # Single undo restores exact initial state
        r_undo = bus.execute(ctx, "undo", {}, actor="user")
        restored = r_undo.data["timeline"]
        assert restored == initial
    finally:
        ctx.close()


def test_narration_ops_and_caption_text_no_bump(tmp_path: Path) -> None:
    ctx = _seed_project(tmp_path)
    bus = CommandBus()
    try:
        # update_caption_text does NOT bump narration version
        r_cap = bus.execute(
            ctx,
            "update_caption_text",
            {"line_id": "n01", "caption_text": "假如有天"},
            actor="user",
        )
        assert ctx.artifacts.latest_version("narration") == 1
        assert r_cap.data["narration"]["beats"][0]["lines"][0]["caption_text"] == "假如有天"

        # AI propose_narration cannot touch locked b2
        with pytest.raises(LockedError):
            bus.execute(
                ctx,
                "propose_narration",
                {
                    "beat_id": "b2",
                    "lines": [{"line_id": "n03", "text": "擅自改寫鎖定段落"}],
                    "reason": "測試鎖定",
                },
                actor="ai",
            )

        # AI propose_narration on unlocked b1 -> user accepts -> bumps to v2
        bus.execute(
            ctx,
            "propose_narration",
            {
                "beat_id": "b1",
                "lines": [
                    {"line_id": "n01", "text": "深夜十二點"},
                    {"line_id": "n02", "text": "燈籠自己飄了起來"},
                ],
                "reason": "更具體",
            },
            actor="ai",
        )
        r_res = bus.execute(
            ctx,
            "resolve_narration_proposal",
            {"target_id": "b1", "accept": True},
            actor="user",
        )
        assert ctx.artifacts.latest_version("narration") == 2
        assert r_res.data["narration"]["beats"][0]["lines"][0]["text"] == "深夜十二點"

        # save_narration with finalize=True records narration_diff_pair
        new_beats: list[dict[str, Any]] = copy.deepcopy(r_res.data["narration"]["beats"])
        new_beats[0]["lines"][0]["text"] = "凌晨一點鐘"
        bus.execute(
            ctx,
            "save_narration",
            {"beats": new_beats, "finalize": True},
            actor="user",
            base_version=2,
        )
        assert ctx.artifacts.latest_version("narration") == 3
        events = EventLog(ctx.events_path).read_all()
        save_evt = [e for e in events if e.op == "save_narration"][-1]
        assert save_evt.narration_diff_pair is not None
        assert save_evt.narration_diff_pair[0]["before"] == "如果有一天"
        assert save_evt.narration_diff_pair[0]["after"] == "凌晨一點鐘"
    finally:
        ctx.close()
