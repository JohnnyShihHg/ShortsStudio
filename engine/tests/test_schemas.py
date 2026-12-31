"""Validation tests for all v1 JSON Schemas and Pydantic v2 models."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import jsonschema
import pytest
import yaml
from jsonschema import Draft202012Validator
from pydantic import ValidationError
from shorts_studio.core.schemas import (
    MODEL_MAP,
    SCHEMA_DIR,
    SCHEMA_NAMES,
    load_schema,
    load_yaml_and_parse,
    parse_schema,
    validate_json,
)

EXAMPLES_DIR = SCHEMA_DIR / "examples"

TRAVERSAL_AND_ABS_PATHS = [
    "../secret.mp4",
    "a/../b.mp4",
    r"a\..\b.mp4",
    "..",
    "a/..",
    r"C:\foo\bar.mp4",
    "/etc/passwd",
    r"\\server\share\video.mp4",
]

VALID_RELATIVE_PATHS = [
    "audio/v1.mp3",
    "a..b.mp4",
    "..hidden/file.mp4",
]


def _load_example(name: str) -> dict[str, Any]:
    path = EXAMPLES_DIR / f"{name}.v1.json"
    return json.loads(path.read_text(encoding="utf-8"))


def test_stage_manifest_removed_and_media_index_registered() -> None:
    assert "stage-manifest" not in SCHEMA_NAMES
    assert ("stage-manifest", 1) not in MODEL_MAP
    assert not (SCHEMA_DIR / "stage-manifest.v1.json").exists()
    assert not (EXAMPLES_DIR / "stage-manifest.v1.json").exists()

    assert "media-index" in SCHEMA_NAMES
    assert ("media-index", 1) in MODEL_MAP
    assert (SCHEMA_DIR / "media-index.v1.json").is_file()
    assert (EXAMPLES_DIR / "media-index.v1.json").is_file()


@pytest.mark.parametrize("name", SCHEMA_NAMES)
def test_schema_is_valid_draft_2020_12(name: str) -> None:
    schema = load_schema(name, version=1)
    Draft202012Validator.check_schema(schema)
    assert (name, 1) in MODEL_MAP


@pytest.mark.parametrize("name", SCHEMA_NAMES)
def test_valid_example_round_trips(name: str) -> None:
    data = _load_example(name)
    validate_json(data, name, version=1)
    model = parse_schema(data, name, version=1)
    dumped = model.model_dump(by_alias=True, exclude_unset=True, mode="json")
    validate_json(dumped, name, version=1)


@pytest.mark.parametrize("name", ["workflow", "series"])
def test_yaml_loading_matches_json_schema(name: str, tmp_path: Path) -> None:
    data = _load_example(name)
    yaml_path = tmp_path / f"{name}.yaml"
    yaml_path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    model = load_yaml_and_parse(yaml_path, name, version=1)
    assert model is not None


@pytest.mark.parametrize("bad_path", TRAVERSAL_AND_ABS_PATHS)
def test_relative_path_rejects_traversal_and_absolute(bad_path: str) -> None:
    # project.v1 media.path & asset_requests.reference_frames
    proj = _load_example("project")
    bad_proj = copy.deepcopy(proj)
    bad_proj["media"][0]["path"] = bad_path
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad_proj, "project")
    with pytest.raises(ValidationError):
        MODEL_MAP[("project", 1)].model_validate(bad_proj)

    bad_proj_ref = copy.deepcopy(proj)
    bad_proj_ref["asset_requests"][0]["reference_frames"] = [bad_path]
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad_proj_ref, "project")
    with pytest.raises(ValidationError):
        MODEL_MAP[("project", 1)].model_validate(bad_proj_ref)

    # voiceover.v1 audio.path & segments_imported.path
    vo = _load_example("voiceover")
    bad_vo = copy.deepcopy(vo)
    bad_vo["audio"]["path"] = bad_path
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad_vo, "voiceover")
    with pytest.raises(ValidationError):
        MODEL_MAP[("voiceover", 1)].model_validate(bad_vo)

    bad_vo_seg = copy.deepcopy(vo)
    bad_vo_seg["segments_imported"] = [{"path": bad_path, "duration_ms": 1200, "order": 0}]
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad_vo_seg, "voiceover")
    with pytest.raises(ValidationError):
        MODEL_MAP[("voiceover", 1)].model_validate(bad_vo_seg)

    # timeline.v1 AudioClip RootRef path
    tl = _load_example("timeline")
    bad_tl = copy.deepcopy(tl)
    bad_tl["tracks"]["A2"][0]["src"]["path"] = bad_path
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad_tl, "timeline")
    with pytest.raises(ValidationError):
        MODEL_MAP[("timeline", 1)].model_validate(bad_tl)

    # media-index.v1 proxy_path
    mi = _load_example("media-index")
    bad_mi = copy.deepcopy(mi)
    bad_mi["proxy_path"] = bad_path
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad_mi, "media-index")
    with pytest.raises(ValidationError):
        MODEL_MAP[("media-index", 1)].model_validate(bad_mi)


@pytest.mark.parametrize("good_path", VALID_RELATIVE_PATHS)
def test_relative_path_allows_valid_paths(good_path: str) -> None:
    vo = _load_example("voiceover")
    good_vo = copy.deepcopy(vo)
    good_vo["audio"]["path"] = good_path
    parsed = parse_schema(good_vo, "voiceover")
    assert parsed is not None


def test_media_index_valid_and_invalid_cases() -> None:
    base = _load_example("media-index")
    parsed = parse_schema(base, "media-index")
    assert parsed.schema_ == "media-index.v1"  # type: ignore[attr-defined]

    # Nullable proxy_path and burned_sub_box allowed
    nullable = copy.deepcopy(base)
    nullable["proxy_ready"] = False
    nullable["proxy_path"] = None
    nullable["burned_sub_box"] = None
    nullable["lines_source"] = "none"
    parse_schema(nullable, "media-index")

    # Invalid lines_source rejected
    bad = copy.deepcopy(base)
    bad["lines_source"] = "manual"
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad, "media-index")
    with pytest.raises(ValidationError):
        MODEL_MAP[("media-index", 1)].model_validate(bad)

    # Negative shot_count rejected
    bad = copy.deepcopy(base)
    bad["shot_count"] = -1
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad, "media-index")
    with pytest.raises(ValidationError):
        MODEL_MAP[("media-index", 1)].model_validate(bad)


def test_project_p011_revisions_and_invalid_cases() -> None:
    base = _load_example("project")

    # StageState "review" removed per ADR-0009
    bad = copy.deepcopy(base)
    bad["stages"]["narrate"]["state"] = "review"
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad, "project")
    with pytest.raises(ValidationError):
        MODEL_MAP[("project", 1)].model_validate(bad)

    # Valid states: pending, active, done, stale
    for state in ("pending", "active", "done", "stale"):
        good = copy.deepcopy(base)
        good["stages"]["narrate"]["state"] = state
        parse_schema(good, "project")

    # AssetRequest reference_frames + image_prompt / veo_lite_prompt + backward-compat fields
    good = copy.deepcopy(base)
    good["asset_requests"][0]["reference_frames"] = [
        "exports/missing_shots/req_01/ref_01.png",
        "exports/missing_shots/req_01/ref_02.png",
    ]
    good["asset_requests"][0]["suggested_prompt"] = {
        "image_prompt": "9:16 anime style lantern in fog",
        "veo_lite_prompt": "Slow dolly forward toward flickering lantern",
        "image_zh": "霧中燈籠",
        "video_en": "Lantern flickering",
    }
    parsed = parse_schema(good, "project")
    assert len(parsed.asset_requests[0].reference_frames) == 2  # type: ignore[attr-defined]
    assert parsed.asset_requests[0].suggested_prompt.veo_lite_prompt is not None  # type: ignore[attr-defined]

    # reference_frames defaults to [] when omitted
    no_refs = copy.deepcopy(base)
    no_refs["asset_requests"][0].pop("reference_frames", None)
    parsed_no_refs = parse_schema(no_refs, "project")
    assert parsed_no_refs.asset_requests[0].reference_frames == []  # type: ignore[attr-defined]

    # Wrong schema version
    bad = copy.deepcopy(base)
    bad["schema"] = "project.v2"
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad, "project")
    with pytest.raises(ValidationError):
        MODEL_MAP[("project", 1)].model_validate(bad)

    # Missing required key
    bad = copy.deepcopy(base)
    del bad["title"]
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad, "project")
    with pytest.raises(ValidationError):
        MODEL_MAP[("project", 1)].model_validate(bad)


def test_script_invalid_cases() -> None:
    base = _load_example("script")

    bad = copy.deepcopy(base)
    bad["acts"][0]["scenes"][0]["items"][0]["type"] = "monologue"
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad, "script")
    with pytest.raises(ValidationError):
        MODEL_MAP[("script", 1)].model_validate(bad)

    bad = copy.deepcopy(base)
    del bad["acts"]
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad, "script")
    with pytest.raises(ValidationError):
        MODEL_MAP[("script", 1)].model_validate(bad)


def test_narration_p011_revisions_and_invalid_cases() -> None:
    base = _load_example("narration")

    # Defaults check: target_ms=55000, max_ms=180000, episode_part=1, mode="rewrite_narration"
    minimal = {
        "schema": "narration.v1",
        "based_on": {"script": "script/v1"},
        "voice": "narrator",
        "beats": [
            {
                "beat_id": "b1",
                "role": "hook",
                "lines": [{"line_id": "n01", "text": "一句測試台詞"}],
            }
        ],
        "estimated_ms": 3000,
    }
    parsed_min = parse_schema(minimal, "narration")
    assert parsed_min.mode == "rewrite_narration"  # type: ignore[attr-defined]
    assert parsed_min.episode_part == 1  # type: ignore[attr-defined]
    assert parsed_min.target_ms == 55000  # type: ignore[attr-defined]
    assert parsed_min.max_ms == 180000  # type: ignore[attr-defined]
    assert parsed_min.split_suggestion is None  # type: ignore[attr-defined]

    # Mode A condense_original + source_span + caption_text + line/beat proposal + split_suggestion
    mode_a = copy.deepcopy(base)
    mode_a["mode"] = "condense_original"
    mode_a["episode_part"] = 2
    mode_a["target_ms"] = 60000
    mode_a["max_ms"] = 180000
    mode_a["split_suggestion"] = {
        "recommended": True,
        "reason": "Total exceeds 180s; split into EP1 and EP2",
        "ep1_end_beat_id": "b1",
        "estimated_ep1_ms": 95000,
        "estimated_ep2_ms": 92000,
    }
    mode_a["beats"][0]["lines"][0]["caption_text"] = "字幕錯字修正"
    mode_a["beats"][0]["lines"][0]["source_span"] = {
        "asset_id": "m1",
        "start_ms": 12000,
        "end_ms": 14500,
    }
    mode_a["beats"][0]["lines"][0]["proposal"] = {
        "text": "如果那天深夜",
        "reason": "強化時間氛圍",
    }
    mode_a["beats"][0]["proposal"] = {
        "lines": [{"line_id": "n01", "text": "整段改寫提案"}],
        "reason": "更精簡",
    }
    parse_schema(mode_a, "narration")

    # Invalid mode rejected
    bad = copy.deepcopy(base)
    bad["mode"] = "auto_dub"
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad, "narration")
    with pytest.raises(ValidationError):
        MODEL_MAP[("narration", 1)].model_validate(bad)

    # Inverted source_span rejected by Pydantic
    bad = copy.deepcopy(mode_a)
    bad["beats"][0]["lines"][0]["source_span"] = {
        "asset_id": "m1",
        "start_ms": 5000,
        "end_ms": 5000,
    }
    with pytest.raises(ValidationError):
        parse_schema(bad, "narration")

    # max_ms < 45000 rejected
    bad = copy.deepcopy(base)
    bad["max_ms"] = 30000
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad, "narration")
    with pytest.raises(ValidationError):
        MODEL_MAP[("narration", 1)].model_validate(bad)

    # Invalid role / empty beats
    bad = copy.deepcopy(base)
    bad["beats"][0]["role"] = "outro"
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad, "narration")
    with pytest.raises(ValidationError):
        MODEL_MAP[("narration", 1)].model_validate(bad)

    bad = copy.deepcopy(base)
    bad["beats"] = []
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad, "narration")
    with pytest.raises(ValidationError):
        MODEL_MAP[("narration", 1)].model_validate(bad)


def test_voiceover_p011_revisions_and_invalid_cases() -> None:
    base = _load_example("voiceover")

    # Mode A: condense_original allows audio=None
    mode_a = copy.deepcopy(base)
    mode_a["mode"] = "condense_original"
    mode_a["audio"] = None
    mode_a["segments_imported"] = []
    parsed_a = parse_schema(mode_a, "voiceover")
    assert parsed_a.audio is None  # type: ignore[attr-defined]

    # Mode B: rewrite_narration requires audio (None rejected by both JSON Schema and Pydantic)
    bad_b = copy.deepcopy(base)
    bad_b["mode"] = "rewrite_narration"
    bad_b["audio"] = None
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad_b, "voiceover")
    with pytest.raises(ValidationError):
        MODEL_MAP[("voiceover", 1)].model_validate(bad_b)

    bad_b_omitted = copy.deepcopy(base)
    bad_b_omitted["mode"] = "rewrite_narration"
    del bad_b_omitted["audio"]
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad_b_omitted, "voiceover")
    with pytest.raises(ValidationError):
        MODEL_MAP[("voiceover", 1)].model_validate(bad_b_omitted)

    # Multi-file segments_imported valid
    multi = copy.deepcopy(base)
    multi["segments_imported"] = [
        {"path": "audio/part_01.mp3", "duration_ms": 4000, "order": 0},
        {"path": "audio/part_02.mp3", "duration_ms": 5000, "order": 1},
    ]
    parsed_multi = parse_schema(multi, "voiceover")
    assert len(parsed_multi.segments_imported) == 2  # type: ignore[attr-defined]

    # Inverted alignment range rejected by Pydantic
    bad = copy.deepcopy(base)
    bad["alignment"]["lines"][0]["start_ms"] = 2000
    bad["alignment"]["lines"][0]["end_ms"] = 1000
    with pytest.raises(ValidationError):
        parse_schema(bad, "voiceover")

    # Invalid source enum
    bad = copy.deepcopy(base)
    bad["audio"]["source"] = "recorded"
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad, "voiceover")
    with pytest.raises(ValidationError):
        MODEL_MAP[("voiceover", 1)].model_validate(bad)


def test_timeline_p011_revisions_and_invalid_cases() -> None:
    base = _load_example("timeline")

    # Old "per_shot" crop mode rejected
    bad_legacy = copy.deepcopy(base)
    bad_legacy["tracks"]["V1"][1]["crop"] = {
        "mode": "per_shot",
        "per_shot": [{"in_ms": 9000, "out_ms": 12000, "cx": 0.5, "cy": 0.5, "zoom": 1.0}],
    }
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad_legacy, "timeline")
    with pytest.raises(ValidationError):
        MODEL_MAP[("timeline", 1)].model_validate(bad_legacy)

    # CropSpec mode="shots" gapless continuity check
    # 1) Gap between shots[0].out_ms and shots[1].in_ms
    bad_gap = copy.deepcopy(base)
    bad_gap["tracks"]["V1"][1]["crop"]["shots"][1]["in_ms"] = 10600
    with pytest.raises(ValidationError):
        parse_schema(bad_gap, "timeline")

    # 2) shots[0].in_ms != clip.src.in_ms
    bad_start = copy.deepcopy(base)
    bad_start["tracks"]["V1"][1]["crop"]["shots"][0]["in_ms"] = 9100
    with pytest.raises(ValidationError):
        parse_schema(bad_start, "timeline")

    # 3) shots[-1].out_ms != clip.src.out_ms
    bad_end = copy.deepcopy(base)
    bad_end["tracks"]["V1"][1]["crop"]["shots"][1]["out_ms"] = 11900
    with pytest.raises(ValidationError):
        parse_schema(bad_end, "timeline")

    # 4) Empty shots list for mode="shots"
    bad_empty_shots = copy.deepcopy(base)
    bad_empty_shots["tracks"]["V1"][1]["crop"]["shots"] = []
    with pytest.raises(ValidationError):
        parse_schema(bad_empty_shots, "timeline")

    # CropSpec mode="manual" requires cx, cy, zoom
    bad_manual = copy.deepcopy(base)
    bad_manual["tracks"]["V1"][0]["crop"] = {"mode": "manual", "cx": 0.5}
    with pytest.raises(ValidationError):
        parse_schema(bad_manual, "timeline")

    good_manual = copy.deepcopy(base)
    good_manual["tracks"]["V1"][0]["crop"] = {"mode": "manual", "cx": 0.5, "cy": 0.5, "zoom": 1.0}
    parse_schema(good_manual, "timeline")

    # CropSpec mode="keyframes" requires non-empty monotonic keys
    bad_kf_empty = copy.deepcopy(base)
    bad_kf_empty["tracks"]["V1"][0]["crop"] = {"mode": "keyframes", "keys": []}
    with pytest.raises(ValidationError):
        parse_schema(bad_kf_empty, "timeline")

    bad_kf_nonmono = copy.deepcopy(base)
    bad_kf_nonmono["tracks"]["V1"][0]["crop"] = {
        "mode": "keyframes",
        "keys": [
            {"t": 1000, "cx": 0.5, "cy": 0.5, "zoom": 1.0},
            {"t": 500, "cx": 0.5, "cy": 0.5, "zoom": 1.1},
        ],
    }
    with pytest.raises(ValidationError):
        parse_schema(bad_kf_nonmono, "timeline")

    # VideoClip speed, fit_zoom, candidates, proposal
    rich = copy.deepcopy(base)
    rich["tracks"]["V1"][0]["speed"] = 1.25
    rich["tracks"]["V1"][0]["fit_zoom"] = 2.0
    rich["tracks"]["V1"][0]["candidates"] = [
        {
            "asset_id": "m1",
            "in_ms": 20000,
            "out_ms": 23200,
            "score": 0.88,
            "reason": "Alternative close-up",
            "tags": {"framing": "closeup", "emotion": "tense"},
        }
    ]
    rich["tracks"]["V1"][0]["proposal"] = {
        "src": {"asset_id": "m1", "in_ms": 20000, "out_ms": 23200},
        "layout": "fit_blur",
        "reason": "Use wider reaction shot",
    }
    parse_schema(rich, "timeline")

    # Invalid fit_zoom out of [1.0, 3.5]
    bad_fz = copy.deepcopy(rich)
    bad_fz["tracks"]["V1"][0]["fit_zoom"] = 0.8
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad_fz, "timeline")
    with pytest.raises(ValidationError):
        MODEL_MAP[("timeline", 1)].model_validate(bad_fz)

    # V2 clip requires non-null at_ms
    bad_v2 = copy.deepcopy(base)
    v2_clip = copy.deepcopy(base["tracks"]["V1"][0])
    v2_clip["clip_id"] = "v2_01"
    v2_clip.pop("at_ms", None)
    bad_v2["tracks"]["V2"] = [v2_clip]
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad_v2, "timeline")
    with pytest.raises(ValidationError):
        MODEL_MAP[("timeline", 1)].model_validate(bad_v2)

    good_v2 = copy.deepcopy(bad_v2)
    good_v2["tracks"]["V2"][0]["at_ms"] = 1500
    parse_schema(good_v2, "timeline")

    # AudioClip fade_in_ms / fade_out_ms and Mode A MediaRangeSrc in A1
    mode_a_tl = copy.deepcopy(base)
    mode_a_tl["tracks"]["A1"] = [
        {
            "clip_id": "a_orig_01",
            "src": {"asset_id": "m1", "in_ms": 3000, "out_ms": 6200},
            "at_ms": 0,
            "fade_in_ms": 50,
            "fade_out_ms": 100,
        }
    ]
    parse_schema(mode_a_tl, "timeline")

    bad_fade = copy.deepcopy(mode_a_tl)
    bad_fade["tracks"]["A1"][0]["fade_out_ms"] = -10
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad_fade, "timeline")
    with pytest.raises(ValidationError):
        MODEL_MAP[("timeline", 1)].model_validate(bad_fade)

    # out_ms <= in_ms rejected by Pydantic
    bad = copy.deepcopy(base)
    bad["tracks"]["V1"][0]["src"]["in_ms"] = 5000
    bad["tracks"]["V1"][0]["src"]["out_ms"] = 5000
    with pytest.raises(ValidationError):
        parse_schema(bad, "timeline")

    # Invalid layout enum
    bad = copy.deepcopy(base)
    bad["tracks"]["V1"][0]["layout"] = "stretch"
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad, "timeline")
    with pytest.raises(ValidationError):
        MODEL_MAP[("timeline", 1)].model_validate(bad)

    # Missing required track
    bad = copy.deepcopy(base)
    del bad["tracks"]["A3"]
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad, "timeline")
    with pytest.raises(ValidationError):
        MODEL_MAP[("timeline", 1)].model_validate(bad)


def test_preferences_taxonomy_and_invalid_cases() -> None:
    base = _load_example("preferences")
    # Verify example uses English taxonomy ID ("closeup") rather than Chinese ("特寫")
    assert base["rules"][0]["target"]["value"] == "closeup"

    bad = copy.deepcopy(base)
    bad["scope"] = "team"
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad, "preferences")
    with pytest.raises(ValidationError):
        MODEL_MAP[("preferences", 1)].model_validate(bad)

    bad = copy.deepcopy(base)
    bad["rules"][0]["status"] = "active"
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad, "preferences")
    with pytest.raises(ValidationError):
        MODEL_MAP[("preferences", 1)].model_validate(bad)


def test_workflow_p011_revisions_and_invalid_cases() -> None:
    base = _load_example("workflow")

    # stages is optional per ADR-0009; buttons dict supported; params.max_ms & params.outputs
    slim = {
        "id": "ai-story-short-v1",
        "name": "AI Story Short",
        "schema": 1,
        "series": "demo-story-series",
        "params": {
            "target_ms": 55000,
            "max_ms": 180000,
            "tolerance_ms": 3000,
            "taxonomy": "ai-story",
            "narration_skill": "story-narration",
            "pacing": "standard",
            "outputs": ["capcut_draft", "video_9x16", "srt"],
        },
        "buttons": {
            "narrate": [
                {
                    "id": "draft",
                    "label": "AI 擬口白",
                    "prompt": "依 story-narration 規則擬一版 Short 口白",
                }
            ]
        },
    }
    parsed = parse_schema(slim, "workflow")
    assert parsed.stages is None  # type: ignore[attr-defined]
    assert "narrate" in parsed.buttons  # type: ignore[attr-defined]
    assert parsed.params.max_ms == 180000  # type: ignore[attr-defined]
    assert parsed.params.outputs == ["capcut_draft", "video_9x16", "srt"]  # type: ignore[attr-defined]

    # Invalid output enum rejected
    bad_out = copy.deepcopy(slim)
    bad_out["params"]["outputs"] = ["premiere_xml"]
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad_out, "workflow")
    with pytest.raises(ValidationError):
        MODEL_MAP[("workflow", 1)].model_validate(bad_out)

    bad = copy.deepcopy(base)
    bad["schema"] = 2
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad, "workflow")
    with pytest.raises(ValidationError):
        MODEL_MAP[("workflow", 1)].model_validate(bad)

    bad = copy.deepcopy(base)
    bad["params"]["pacing"] = "ultra"
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad, "workflow")
    with pytest.raises(ValidationError):
        MODEL_MAP[("workflow", 1)].model_validate(bad)


def test_series_p011_revisions_and_invalid_cases() -> None:
    base = _load_example("series")

    # Defaults when optional P0-11 fields omitted
    minimal = copy.deepcopy(base)
    minimal["overlays"]["logo"].pop("enabled_default", None)
    minimal["source_masks"].pop("burned_logo", None)
    minimal.pop("layout_defaults", None)
    parsed_min = parse_schema(minimal, "series")
    assert parsed_min.overlays.logo.enabled_default is True  # type: ignore[attr-defined]
    assert parsed_min.layout_defaults.fit_blur_scale == pytest.approx(2.0)  # type: ignore[attr-defined]
    assert parsed_min.layout_defaults.min_bg_scale == pytest.approx(3.1605)  # type: ignore[attr-defined]
    assert parsed_min.layout_defaults.free_capcut_mode is True  # type: ignore[attr-defined]

    # Explicit burned_logo and layout_defaults
    full = copy.deepcopy(base)
    full["overlays"]["logo"]["enabled_default"] = False
    full["source_masks"]["burned_logo"] = {
        "detect": "fixed",
        "fallback": {"x": 0.78, "y": 0.02, "w": 0.2, "h": 0.1},
        "treatment": "blur",
    }
    full["layout_defaults"] = {
        "fit_blur_scale": 2.0,
        "min_bg_scale": 3.1605,
        "bg_blur_value": 0.5,
        "sub_blur_value": 0.5,
        "free_capcut_mode": True,
    }
    parse_schema(full, "series")

    bad = copy.deepcopy(base)
    bad["version"] = 2
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad, "series")
    with pytest.raises(ValidationError):
        MODEL_MAP[("series", 1)].model_validate(bad)

    bad = copy.deepcopy(base)
    del bad["pacing"]["presets"]["fast"]
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad, "series")
    with pytest.raises(ValidationError):
        MODEL_MAP[("series", 1)].model_validate(bad)
