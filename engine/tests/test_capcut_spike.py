"""Tests for P0-07c CapCut Free Edition (6.0-10.0) Zero-VIP & Dual-Track Half-Zoom."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
TEMPLATE_DIR = REPO_ROOT / "templates" / "capcut" / "cc-9.9"
SPIKES_CAPCUT_DIR = REPO_ROOT / "spikes" / "capcut"
FILL_SCALE_MIN = (16.0 / 9.0) ** 2 - 1e-4  # ~3.16049


def _load_spike_module(name: str) -> Any:
    mod_path = SPIKES_CAPCUT_DIR / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"capcut_spike_{name}", mod_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _build_mixed_spec(tmp_path: Path, fit_scale: float | None = None) -> dict[str, Any]:
    master = tmp_path / "master_16x9.mp4"
    vo = tmp_path / "voiceover.mp3"
    bgm = tmp_path / "bgm.mp3"
    logo = tmp_path / "logo.png"
    for p in (master, vo, bgm, logo):
        p.write_bytes(b"stub")

    fit_clip: dict[str, Any] = {
        "path": str(master),
        "src_width": 1920,
        "src_height": 1080,
        "src_duration_ms": 18000,
        "in_ms": 4000,
        "out_ms": 8000,
        "layout": "fit_blur",
        "bg_blur": 0.5,
        "sub_blur": True,
    }
    if fit_scale is not None:
        fit_clip["fit_scale"] = fit_scale

    return {
        "draft_name": "ShortsStudio-Free-Test",
        "fps": 30,
        "width": 1080,
        "height": 1920,
        "video_clips": [
            {
                "path": str(master),
                "src_width": 1920,
                "src_height": 1080,
                "src_duration_ms": 18000,
                "in_ms": 0,
                "out_ms": 4000,
                "layout": "fill",
                "cx": 0.50,
                "cy": 0.50,
                "zoom": 1.0,
                "sub_blur": True,
            },
            fit_clip,
            {
                "path": str(master),
                "src_width": 1920,
                "src_height": 1080,
                "src_duration_ms": 18000,
                "in_ms": 8000,
                "out_ms": 12000,
                "layout": "fill",
                "cx": 0.72,
                "cy": 0.50,
                "zoom": 1.0,
                "sub_blur": True,
            },
        ],
        "voiceover": {
            "path": str(vo),
            "src_duration_ms": 12000,
            "in_ms": 0,
            "out_ms": 12000,
            "at_ms": 0,
            "gain_db": 0.0,
        },
        "bgm": {
            "path": str(bgm),
            "src_duration_ms": 30000,
            "in_ms": 0,
            "out_ms": 30000,
            "at_ms": 0,
            "gain_db": -14.0,
            "fade_out_ms": 1500,
        },
        "subtitles": [
            {"start_ms": 200, "end_ms": 3800, "text": "第一段測試"},
            {"start_ms": 4200, "end_ms": 7800, "text": "第二段半放大測試"},
            {"start_ms": 8200, "end_ms": 11800, "text": "第三段測試"},
        ],
        "logo": {
            "path": str(logo),
            "width": 1920,
            "height": 1080,
            "scale": 1.77,
            "tx": -0.77,
            "ty": 0.44,
        },
    }


def test_template_blur_effect_disables_vip_mask_by_default() -> None:
    snippets = json.loads((TEMPLATE_DIR / "snippets.json").read_text(encoding="utf-8"))
    assert snippets["blur_video_effect"]["enable_mask"] is False


def test_generated_draft_is_free_edition_zero_vip_and_dual_track(tmp_path: Path) -> None:
    generator = _load_spike_module("generator")
    parser = _load_spike_module("parser")

    out_dir = tmp_path / "drafts_root" / "ShortsStudio-Free-Test"
    spec = _build_mixed_spec(tmp_path)
    generator.generate_draft(spec, TEMPLATE_DIR, out_dir, embed_media=False)

    dc_path = out_dir / "draft_content.json"
    dm_path = out_dir / "draft_meta_info.json"
    assert dc_path.is_file()
    assert dm_path.is_file()

    dc_bytes = dc_path.read_bytes()
    dc = json.loads(dc_bytes.decode("utf-8"))
    dm = json.loads(dm_path.read_text(encoding="utf-8"))

    # Byte-identical Timelines/<id>/draft_content.json
    timeline_id = dc["id"]
    tl_dc_path = out_dir / "Timelines" / timeline_id / "draft_content.json"
    assert tl_dc_path.is_file()
    assert tl_dc_path.read_bytes() == dc_bytes

    # Dynamic draft_meta_info paths
    assert dm["draft_root_path"] == out_dir.resolve().parent.as_posix()
    assert dm["draft_fold_path"] == out_dir.resolve().as_posix()

    mats = dc["materials"]
    mat_idx = parser.index_materials(dc)

    # Zero VIP effect masks & zero canvas_blur
    assert mats["video_effects"], "Expected free blur video_effects"
    for ve in mats["video_effects"]:
        assert ve["enable_mask"] is False, f"VIP effect mask enabled on {ve['id']}"

    for cv in mats["canvases"]:
        assert cv.get("type") != "canvas_blur", "Forbidden canvas_blur found in free-edition draft"

    tracks = dc["tracks"]
    # Track 0: main video track (flag=0), 100% gapless
    main_track = tracks[0]
    assert main_track["type"] == "video"
    assert main_track["flag"] == 0
    assert len(main_track["segments"]) == 3
    for i in range(1, len(main_track["segments"])):
        prev_end = (
            main_track["segments"][i - 1]["target_timerange"]["start"]
            + main_track["segments"][i - 1]["target_timerange"]["duration"]
        )
        assert main_track["segments"][i]["target_timerange"]["start"] == prev_end

    # Segment 0 & 2 are fill (>= 3.16049); segment 1 is fit_blur bottom full-bleed blur
    for seg in main_track["segments"]:
        assert seg["clip"]["scale"]["x"] >= FILL_SCALE_MIN
        assert seg["clip"]["scale"]["y"] >= FILL_SCALE_MIN

    bg_seg = main_track["segments"][1]
    assert bg_seg["volume"] == 0.0
    bg_refs = [mat_idx[r] for r in bg_seg["extra_material_refs"]]
    assert any(k == "video_effects" and v["effect_id"] == "7399464929830423813" for k, v in bg_refs)
    assert not any(k == "common_mask" for k, _ in bg_refs)

    # Track 1: fit_blur_fg (flag=2) immediately above tracks[0]
    fg_track = tracks[1]
    assert fg_track["type"] == "video"
    assert fg_track["flag"] == 2
    assert len(fg_track["segments"]) == 1
    fg_seg = fg_track["segments"][0]
    assert fg_seg["target_timerange"] == bg_seg["target_timerange"]
    assert 1.9 <= fg_seg["clip"]["scale"]["x"] <= 2.1
    assert fg_seg["clip"]["scale"]["y"] == fg_seg["clip"]["scale"]["x"]
    assert fg_seg["clip"]["transform"] == {"x": 0.0, "y": 0.0}

    # Track 2: sub_blur_overlay (flag=2) sitting above both tracks[0] and fit_blur_fg
    blur_track = tracks[2]
    assert blur_track["type"] == "video"
    assert blur_track["flag"] == 2
    assert len(blur_track["segments"]) == 3

    for idx, bseg in enumerate(blur_track["segments"]):
        b_refs = [mat_idx[r] for r in bseg["extra_material_refs"]]
        ve_items = [v for k, v in b_refs if k == "video_effects"]
        cm_items = [v for k, v in b_refs if k == "common_mask"]
        assert len(ve_items) == 1
        assert ve_items[0]["effect_id"] == "7399464929830423813"
        assert ve_items[0]["enable_mask"] is False
        assert len(cm_items) == 1
        assert cm_items[0]["resource_id"] == "7374021024985125377"

        m_cfg = cm_items[0]["config"]
        assert m_cfg["width"] >= 0.4
        if idx in (0, 2):
            # Matches fill foreground scale & transform
            assert bseg["clip"]["scale"] == main_track["segments"][idx]["clip"]["scale"]
            assert bseg["clip"]["transform"] == main_track["segments"][idx]["clip"]["transform"]
            assert m_cfg["centerY"] <= -0.70
            assert m_cfg["height"] >= 0.15
        else:
            # Matches fit_blur half-zoom foreground scale & transform
            assert bseg["clip"]["scale"] == fg_seg["clip"]["scale"]
            assert bseg["clip"]["transform"] == fg_seg["clip"]["transform"]
            assert -0.62 <= m_cfg["centerY"] <= -0.40
            assert 0.10 <= m_cfg["height"] <= 0.18

    # Top-level independent logo track
    logo_track = tracks[-1]
    assert logo_track["type"] == "video"
    assert logo_track["flag"] == 2
    assert logo_track["attribute"] == 4

    # Parser verification passes
    errors = parser.verify_draft(out_dir, require_features=True)
    assert errors == []


def test_fit_blur_supports_configurable_half_zoom_scale(tmp_path: Path) -> None:
    generator = _load_spike_module("generator")
    parser = _load_spike_module("parser")

    out_dir = tmp_path / "ShortsStudio-CustomScale"
    spec = _build_mixed_spec(tmp_path, fit_scale=1.85)
    generator.generate_draft(spec, TEMPLATE_DIR, out_dir, embed_media=False)

    dc = json.loads((out_dir / "draft_content.json").read_text(encoding="utf-8"))
    fg_seg = dc["tracks"][1]["segments"][0]
    assert abs(fg_seg["clip"]["scale"]["x"] - 1.85) < 1e-6

    sub_blur_fit_seg = dc["tracks"][2]["segments"][1]
    assert abs(sub_blur_fit_seg["clip"]["scale"]["x"] - 1.85) < 1e-6
    assert parser.verify_draft(out_dir, require_features=True) == []


def test_verify_draft_rejects_vip_mask_canvas_blur_and_scale_one(tmp_path: Path) -> None:
    generator = _load_spike_module("generator")
    parser = _load_spike_module("parser")

    base_dir = tmp_path / "base_draft"
    spec = _build_mixed_spec(tmp_path)
    generator.generate_draft(spec, TEMPLATE_DIR, base_dir, embed_media=False)
    assert parser.verify_draft(base_dir, require_features=True) == []

    # 1. Reject enable_mask == True on video_effects
    dc_vip = json.loads((base_dir / "draft_content.json").read_text(encoding="utf-8"))
    dc_vip["materials"]["video_effects"][0]["enable_mask"] = True
    raw_vip = json.dumps(dc_vip, ensure_ascii=False, separators=(",", ":"))
    (base_dir / "draft_content.json").write_text(raw_vip, encoding="utf-8")
    (base_dir / "Timelines" / dc_vip["id"] / "draft_content.json").write_text(
        raw_vip, encoding="utf-8"
    )
    errs_vip = parser.verify_draft(base_dir, require_features=True)
    assert any("enable_mask" in e for e in errs_vip), errs_vip

    # Restore clean draft for next negative check
    generator.generate_draft(spec, TEMPLATE_DIR, base_dir, embed_media=False)

    # 2. Reject canvas_blur and scale == 1.0 on 16:9 fit_blur segment
    dc_bad_fit = json.loads((base_dir / "draft_content.json").read_text(encoding="utf-8"))
    dc_bad_fit["materials"]["canvases"][0]["type"] = "canvas_blur"
    dc_bad_fit["tracks"][1]["segments"][0]["clip"]["scale"] = {"x": 1.0, "y": 1.0}
    raw_bad = json.dumps(dc_bad_fit, ensure_ascii=False, separators=(",", ":"))
    (base_dir / "draft_content.json").write_text(raw_bad, encoding="utf-8")
    (base_dir / "Timelines" / dc_bad_fit["id"] / "draft_content.json").write_text(
        raw_bad, encoding="utf-8"
    )
    errs_bad = parser.verify_draft(base_dir, require_features=True)
    assert any("canvas_blur" in e for e in errs_bad), errs_bad
    assert any("1.0" in e or "scale" in e for e in errs_bad), errs_bad
