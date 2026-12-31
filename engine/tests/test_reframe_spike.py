"""Tests for P0-08 Subject Framing, Clamping Rules, and Offline Saliency Detector."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from spikes.reframe.detector import detect_subject_boxes_for_video  # type: ignore[import-not-found]  # noqa: E402
from spikes.reframe.evaluate import evaluate_cached_drafts, evaluate_fixtures  # type: ignore[import-not-found]  # noqa: E402
from spikes.reframe.reframe import (  # type: ignore[import-not-found]  # noqa: E402
    FIT_ZOOM_MAX,
    FIT_ZOOM_MIN,
    SubjectBox,
    clamp_reframe,
    compute_shot_crop,
)

FIXTURES_DIR = REPO_ROOT / "engine" / "tests" / "fixtures" / "generated"


def test_clamping_formula_fill_mode_16x9_to_9x16() -> None:
    # At zoom=1.0, scale = (16/9)/(9/16) = 256/81 ~= 3.1604938
    # half_w = 0.5 / scale = 81/512 ~= 0.158203125
    res_left = clamp_reframe(cx=0.0, cy=0.1, zoom=1.0, src_w=1920, src_h=1080)
    assert res_left.scale == pytest.approx((16.0 / 9.0) / (9.0 / 16.0), rel=1e-6)
    assert res_left.half_w == pytest.approx(81.0 / 512.0, abs=1e-6)
    assert res_left.cx == pytest.approx(0.158203125, abs=1e-4)
    assert res_left.cy == pytest.approx(0.5, abs=1e-6)
    # CapCut left edge check: transform_x - scale == -1.0 (no black bar)
    assert res_left.transform_x - res_left.scale == pytest.approx(-1.0, abs=1e-5)

    res_right = clamp_reframe(cx=1.0, cy=0.9, zoom=1.0, src_w=1920, src_h=1080)
    assert res_right.cx == pytest.approx(1.0 - 81.0 / 512.0, abs=1e-4)
    assert res_right.cy == pytest.approx(0.5, abs=1e-6)
    # CapCut right edge check: transform_x + scale == +1.0 (no black bar)
    assert res_right.transform_x + res_right.scale == pytest.approx(1.0, abs=1e-5)

    res_mid = clamp_reframe(cx=0.5, cy=0.5, zoom=1.0, src_w=1920, src_h=1080)
    assert res_mid.cx == pytest.approx(0.5, abs=1e-6)
    assert res_mid.transform_x == pytest.approx(0.0, abs=1e-6)
    assert res_mid.transform_y == pytest.approx(0.0, abs=1e-6)


def test_clamping_formula_with_zoom_gt_1() -> None:
    res = clamp_reframe(cx=0.05, cy=0.1, zoom=2.0, src_w=1920, src_h=1080)
    expected_scale = ((16.0 / 9.0) / (9.0 / 16.0)) * 2.0
    assert res.scale == pytest.approx(expected_scale, rel=1e-6)
    assert res.half_w == pytest.approx(0.5 / expected_scale, abs=1e-6)
    assert res.half_h == pytest.approx(0.25, abs=1e-6)
    assert res.cx == pytest.approx(0.5 / expected_scale, abs=1e-6)
    assert res.cy == pytest.approx(0.25, abs=1e-6)
    assert res.transform_x - res.scale == pytest.approx(-1.0, abs=1e-5)
    assert res.transform_y + res.zoom == pytest.approx(1.0, abs=1e-5)


def test_layout_decision_fill_vs_fit_blur() -> None:
    # Narrow single subject -> fill, zoom=1.0
    single = compute_shot_crop([SubjectBox(x=0.14, y=0.20, w=0.15, h=0.48)])
    assert single.layout == "fill"
    assert single.zoom == pytest.approx(1.0)
    assert single.fit_zoom is None
    assert 0.1582 <= single.cx <= 0.8418

    # Wide single subject (w >= 0.42) -> fit_blur with fit_zoom=2.0 (NOT 1.0)
    wide = compute_shot_crop([SubjectBox(x=0.25, y=0.20, w=0.48, h=0.50)])
    assert wide.layout == "fit_blur"
    assert wide.fit_zoom == pytest.approx(2.0)

    # Two-person split (horizontal spread > 0.45) -> fit_blur with fit_zoom=2.0
    two_person = compute_shot_crop(
        [
            SubjectBox(x=0.18, y=0.22, w=0.12, h=0.45),
            SubjectBox(x=0.68, y=0.22, w=0.12, h=0.45),
        ]
    )
    assert two_person.layout == "fit_blur"
    assert two_person.fit_zoom == pytest.approx(2.0)

    # Empty boxes -> safe center fill fallback
    empty = compute_shot_crop([])
    assert empty.layout == "fill"
    assert empty.cx == pytest.approx(0.5)
    assert empty.cy == pytest.approx(0.5)
    assert empty.zoom == pytest.approx(1.0)

    # fit_zoom is bounded to [1.6, 2.4] and never 1.0
    fit_low = compute_shot_crop([SubjectBox(x=0.20, y=0.20, w=0.55, h=0.45)], fit_zoom=1.0)
    assert fit_low.layout == "fit_blur"
    assert fit_low.fit_zoom == pytest.approx(FIT_ZOOM_MIN)
    fit_high = compute_shot_crop([SubjectBox(x=0.20, y=0.20, w=0.55, h=0.45)], fit_zoom=3.5)
    assert fit_high.layout == "fit_blur"
    assert fit_high.fit_zoom == pytest.approx(FIT_ZOOM_MAX)


def test_offline_detector_locates_synthetic_subjects_in_master_fixture() -> None:
    master_mp4 = FIXTURES_DIR / "master_16x9.mp4"
    expected_path = FIXTURES_DIR / "expected.json"
    if not master_mp4.is_file() or not expected_path.is_file():
        pytest.skip("Synthetic fixtures not generated")

    expected = json.loads(expected_path.read_text(encoding="utf-8"))["master_16x9"]
    expected_boxes = expected["subject_boxes"]

    shots = [(int(b["start_ms"]), int(b["end_ms"])) for b in expected_boxes]
    detections = detect_subject_boxes_for_video(master_mp4, shots=shots)
    assert len(detections) == len(expected_boxes)

    for det, exp in zip(detections, expected_boxes, strict=True):
        exp_cx = exp["x"] + exp["w"] / 2.0
        exp_cy = exp["y"] + exp["h"] / 2.0
        assert det.union_box is not None, f"Scene {exp['scene']} failed to detect subject"

        # Verify subtitle bar (y >= 0.80) and logo corner are NOT included in detected box
        assert det.union_box.y + det.union_box.h < 0.78

        det_cx = det.union_box.x + det.union_box.w / 2.0
        det_cy = det.union_box.y + det.union_box.h / 2.0
        assert abs(det_cx - exp_cx) <= 0.05, (
            f"Scene {exp['scene']} cx mismatch: {det_cx:.4f} vs {exp_cx:.4f}"
        )
        assert abs(det_cy - exp_cy) <= 0.08, (
            f"Scene {exp['scene']} cy mismatch: {det_cy:.4f} vs {exp_cy:.4f}"
        )
        assert abs(det.union_box.w - exp["w"]) <= 0.06, (
            f"Scene {exp['scene']} width mismatch: {det.union_box.w:.4f} vs {exp['w']:.4f}"
        )

        crop = compute_shot_crop(det.boxes)
        if exp["scene"] == 3:
            assert crop.layout == "fit_blur"
            assert crop.fit_zoom == pytest.approx(2.0)
        else:
            assert crop.layout == "fill"
            assert 0.1582 <= crop.cx <= 0.8418


def test_evaluate_fixtures_accuracy_and_bounds() -> None:
    master_mp4 = FIXTURES_DIR / "master_16x9.mp4"
    expected_path = FIXTURES_DIR / "expected.json"
    if not master_mp4.is_file() or not expected_path.is_file():
        pytest.skip("Synthetic fixtures not generated")

    report = evaluate_fixtures(master_mp4, expected_path)
    assert report["scene_count"] == 6
    assert report["mean_cx_error"] <= 0.025
    assert report["mean_iou"] >= 0.70
    assert report["layout_accuracy"] == pytest.approx(1.0)
    assert report["clamping_violations"] == 0


def test_cached_historical_drafts_clamping_audit() -> None:
    cache_root = REPO_ROOT / "dataset" / "cache"
    if not cache_root.is_dir():
        pytest.skip("dataset/cache not present")
    audit = evaluate_cached_drafts(cache_root)
    assert audit["found"] is True
    assert len(audit["drafts"]) >= 1
    for draft in audit["drafts"]:
        assert draft["fill_clamping_violations"] == 0
