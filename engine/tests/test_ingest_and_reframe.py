"""TDD tests for P1-09: Ingest (proxy, scenes, sheets, reframe, annotate, search, prefs)."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest
from shorts_studio.core.schemas import (
    MediaIndexV1,
    PreferenceEvidence,
    PreferenceRule,
    PreferencesV1,
    PreferenceTarget,
    ScriptAct,
    ScriptItem,
    ScriptScene,
    ScriptV1,
    parse_schema,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = REPO_ROOT / "engine" / "tests" / "fixtures" / "generated"


def test_build_proxy_540p_gop_05s_and_contact_sheets(tmp_path: Path) -> None:
    from shorts_studio.media._proc import probe_media
    from shorts_studio.media.proxy import build_proxy
    from shorts_studio.media.sheets import generate_contact_sheets

    master_mp4 = FIXTURES_DIR / "master_16x9.mp4"
    if not master_mp4.is_file():
        pytest.skip("Synthetic master_16x9.mp4 not generated")

    proxy_path = tmp_path / "proxy" / "master_540p.mp4"
    res = build_proxy(master_mp4, proxy_path)
    assert res == proxy_path
    assert proxy_path.is_file()

    meta = probe_media(proxy_path)
    assert meta["width"] == 960
    assert meta["height"] == 540

    sheets_dir = tmp_path / "index" / "sheets"
    shots = [
        {"shot_id": "sh_001", "start_ms": 0, "end_ms": 3000},
        {"shot_id": "sh_002", "start_ms": 3000, "end_ms": 6000},
        {"shot_id": "sh_003", "start_ms": 9000, "end_ms": 12000},
    ]
    sheet_info = generate_contact_sheets(proxy_path, shots, sheets_dir)
    assert len(sheet_info["thumbs"]) == 3
    for t in sheet_info["thumbs"].values():
        assert Path(t).is_file()
    assert len(sheet_info["sheets"]) >= 1
    assert Path(sheet_info["sheets"][0]).is_file()


def test_scenes_reframe_and_ingest_manifest(tmp_path: Path) -> None:
    from shorts_studio.stages.ingest import run_ingest

    master_mp4 = FIXTURES_DIR / "master_16x9.mp4"
    expected_path = FIXTURES_DIR / "expected.json"
    if not master_mp4.is_file() or not expected_path.is_file():
        pytest.skip("Synthetic fixtures not generated")

    srt_path = tmp_path / "master_16x9.srt"
    srt_path.write_text(
        "1\n00:00:00,200 --> 00:00:02,800\n昏黃紙燈籠在濃霧中晃動\n\n"
        "2\n00:00:03,200 --> 00:00:05,800\n末班車停在舊月台\n\n"
        "3\n00:00:09,200 --> 00:00:11,800\n兩個人影在月台對峙\n",
        encoding="utf-8",
    )
    script = ScriptV1(
        schema="script.v1",
        acts=[
            ScriptAct(
                act_id="A1",
                title="第一幕",
                scenes=[
                    ScriptScene(
                        scene_id="S1.1",
                        place="舊月台",
                        time="深夜",
                        items=[
                            ScriptItem(item_id="I01", type="os", text="昏黃紙燈籠在濃霧中晃動"),
                            ScriptItem(item_id="I02", type="os", text="末班車停在舊月台"),
                            ScriptItem(
                                item_id="I03",
                                type="dialogue",
                                speaker="A",
                                text="兩個人影在月台對峙",
                            ),
                        ],
                    )
                ],
            )
        ],
    )

    proj_dir = tmp_path / "proj_ingest"
    proj_dir.mkdir()
    manifest = run_ingest(
        master_path=master_mp4,
        project_dir=proj_dir,
        asset_id="m1",
        fingerprint="size:1234+head64k:abc+tail64k:def",
        srt_path=srt_path,
        script=script,
    )

    assert isinstance(manifest, MediaIndexV1)
    parse_schema(manifest.model_dump(by_alias=True, exclude_none=True), "media-index", 1)
    assert manifest.proxy_ready is True
    assert manifest.lines_source == "srt"
    assert manifest.shot_count >= 4
    assert (proj_dir / "index" / "manifest.json").is_file()
    assert (proj_dir / "index" / "shots.sqlite").is_file()

    # Check sqlite rows & reframe decisions
    conn = sqlite3.connect(proj_dir / "index" / "shots.sqlite")
    conn.row_factory = sqlite3.Row
    rows = conn.execute("SELECT * FROM shots ORDER BY start_ms").fetchall()
    conn.close()
    assert len(rows) == manifest.shot_count

    layouts = {json.loads(r["crop_suggestion"])["layout"] for r in rows}
    assert "fill" in layouts
    # Scene 3 (9000..12000) in master_16x9 is wide/two-person -> fit_blur (fit_zoom ~= 2.0)
    wide_rows = [r for r in rows if r["start_ms"] <= 10500 <= r["end_ms"]]
    assert wide_rows
    wide_crop = json.loads(wide_rows[0]["crop_suggestion"])
    assert wide_crop["layout"] == "fit_blur"
    assert 1.8 <= wide_crop["fit_zoom"] <= 2.2


def test_lazy_annotation_taxonomy_validation_and_search_scoring(tmp_path: Path) -> None:
    from shorts_studio.media.annotate import get_untagged_shots, write_shot_annotations
    from shorts_studio.media.scenes import init_shots_db, load_shots, save_shots
    from shorts_studio.search.shot_search import search_shots

    db_path = tmp_path / "index" / "shots.sqlite"
    init_shots_db(db_path)
    save_shots(
        db_path,
        [
            {
                "shot_id": "sh_001",
                "asset_id": "m1",
                "start_ms": 0,
                "end_ms": 3000,
                "description": "",
                "script_items": ["I01"],
                "tags": {},
                "subjects": [{"label": "lantern", "x": 0.4, "y": 0.2, "w": 0.15, "h": 0.4}],
                "crop_suggestion": {"layout": "fill", "cx": 0.475, "cy": 0.5, "zoom": 1.0},
                "burned_sub": {"y": 0.8, "h": 0.12},
                "style": "anime",
                "motion": "static",
                "asset_kind": "master",
                "origin": "master",
            },
            {
                "shot_id": "sh_002",
                "asset_id": "m1",
                "start_ms": 3000,
                "end_ms": 6000,
                "description": "陽光草地遠景",
                "script_items": [],
                "tags": {"framing": "wide", "emotion": "warm", "subject": "environment"},
                "subjects": [],
                "crop_suggestion": {
                    "layout": "fit_blur",
                    "cx": 0.5,
                    "cy": 0.5,
                    "zoom": 1.0,
                    "fit_zoom": 2.0,
                },
                "burned_sub": {"y": 0.8, "h": 0.12},
                "style": "anime",
                "motion": "pan",
                "asset_kind": "master",
                "origin": "master",
            },
        ],
    )

    untagged = get_untagged_shots(db_path, batch=12)
    assert [s["shot_id"] for s in untagged] == ["sh_001"]

    # Reject invalid/Chinese taxonomy tag
    with pytest.raises(ValueError):
        write_shot_annotations(
            db_path,
            [
                {
                    "shot_id": "sh_001",
                    "description": "霧中紙燈籠特寫",
                    "tags": {"framing": "特寫"},
                }
            ],
        )

    written = write_shot_annotations(
        db_path,
        [
            {
                "shot_id": "sh_001",
                "description": "深夜濃霧裡搖晃的紙燈籠特寫",
                "tags": {"framing": "closeup", "emotion": "horror", "subject": "object"},
                "subjects": [{"label": "lantern", "x": 0.41, "y": 0.2, "w": 0.14, "h": 0.4}],
            }
        ],
    )
    assert written == 1
    assert get_untagged_shots(db_path, batch=12) == []

    shots = load_shots(db_path)
    assert shots[0]["tags"]["framing"] == "closeup"

    prefs = PreferencesV1(
        schema="preferences.v1",
        scope="series",
        scope_id="ebc-ai-story",
        rules=[
            PreferenceRule(
                rule_id="r1",
                kind="explicit",
                status="confirmed",
                target=PreferenceTarget(role="hook", field="framing", value="closeup"),
                evidence=PreferenceEvidence(samples=10),
                updated_at="2026-12-31T00:00:00Z",
            )
        ],
        narration_examples=[],
    )
    hits = search_shots(db_path, query="紙燈籠 特寫", preferences=prefs, role="hook", k=5)
    assert hits[0].asset_id == "m1"
    assert hits[0].in_ms == 0
    assert hits[0].score > hits[1].score


def test_preferences_lift_promotion_from_events_jsonl(tmp_path: Path) -> None:
    from shorts_studio.prefs.store import record_events_and_update_stats, remember_preference

    prefs_path = tmp_path / "preferences.json"
    events_path = tmp_path / "events.jsonl"
    now_iso = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    # 8 events across 2 projects where hook + framing=closeup is strongly chosen over wide
    events = []
    for i in range(8):
        proj = f"prj_{i % 2}"
        events.append(
            {
                "ts": now_iso,
                "actor": "user",
                "op": "pick_candidate",
                "role": "hook",
                "project": proj,
                "tags_snapshot": {
                    "chosen": {"framing": "closeup", "emotion": "tense"},
                    "rejected": [{"framing": "wide", "emotion": "calm"}],
                },
            }
        )
    events_path.write_text(
        "\n".join(json.dumps(e, ensure_ascii=False) for e in events) + "\n",
        encoding="utf-8",
    )

    prefs = record_events_and_update_stats(
        prefs_path, events_path, scope="series", scope_id="ebc-ai-story"
    )
    parse_schema(prefs.model_dump(by_alias=True, exclude_none=True), "preferences", 1)

    closeup_rules = [
        r
        for r in prefs.rules
        if r.target.role == "hook" and r.target.field == "framing" and r.target.value == "closeup"
    ]
    assert closeup_rules
    assert closeup_rules[0].status == "pending_confirmation"
    assert (closeup_rules[0].evidence.lift or 0.0) >= 1.5

    # Explicit preference remember
    prefs2 = remember_preference(
        prefs_path,
        role="hook",
        field="emotion",
        value="horror",
        description="開場偏好恐怖情緒",
        scope="series",
        scope_id="ebc-ai-story",
    )
    assert any(r.status == "confirmed" and r.target.value == "horror" for r in prefs2.rules)


def test_preferences_parses_command_bus_diff_list_and_tags_snapshot_role(tmp_path: Path) -> None:
    from shorts_studio.prefs.store import record_events_and_update_stats

    prefs_path = tmp_path / "preferences.json"
    events_path = tmp_path / "events.jsonl"
    now_iso = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    events: list[dict[str, object]] = [
        # CommandBus emits narration_diff_pair as list[dict]
        {
            "ts": now_iso,
            "txn_id": "txn_nar_list",
            "actor": "user",
            "op": "save_narration",
            "project": "prj_a",
            "narration_diff_pair": [
                {"line_id": "n01", "before": "舊開頭甲", "after": "新開頭甲"},
                {"line_id": "n02", "before": "舊開頭乙", "after": "新開頭乙"},
            ],
        },
        # Legacy dict format should also remain supported
        {
            "ts": now_iso,
            "txn_id": "txn_nar_dict",
            "actor": "user",
            "op": "save_narration",
            "project": "prj_b",
            "narration_diff_pair": {"before": "舊結尾", "after": "新結尾"},
        },
    ]

    # CommandBus pick_candidate stores role inside tags_snapshot["role"], not top-level ev["role"]
    for i in range(8):
        events.append(
            {
                "ts": now_iso,
                "txn_id": f"txn_pick_{i}",
                "actor": "user",
                "op": "pick_candidate",
                "target_id": "v01",
                "project": f"prj_{i % 2}",
                "tags_snapshot": {
                    "role": "hook",
                    "chosen": {"framing": "closeup", "emotion": "tense"},
                    "rejected": [{"framing": "wide", "emotion": "calm"}],
                },
            }
        )

    events_path.write_text(
        "\n".join(json.dumps(e, ensure_ascii=False) for e in events) + "\n",
        encoding="utf-8",
    )

    prefs = record_events_and_update_stats(
        prefs_path, events_path, scope="series", scope_id="ebc-ai-story"
    )
    example_pairs = {(e.before, e.after) for e in prefs.narration_examples}
    assert ("舊開頭甲", "新開頭甲") in example_pairs
    assert ("舊開頭乙", "新開頭乙") in example_pairs
    assert ("舊結尾", "新結尾") in example_pairs

    hook_closeup = [
        r
        for r in prefs.rules
        if r.target.role == "hook" and r.target.field == "framing" and r.target.value == "closeup"
    ]
    assert hook_closeup, "Expected pick_candidate role from tags_snapshot['role'] to be aggregated"
    assert hook_closeup[0].status == "pending_confirmation"
