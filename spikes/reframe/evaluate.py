"""Evaluation script for P0-08: synthetic fixture accuracy + cached draft transform audit."""

from __future__ import annotations

import argparse
import io
import json
import sys
from pathlib import Path
from typing import Any

from .detector import detect_subject_boxes_for_video
from .reframe import SubjectBox, clamp_reframe, compute_shot_crop

if isinstance(sys.stdout, io.TextIOWrapper):
    sys.stdout.reconfigure(encoding="utf-8")


def _box_iou(a: SubjectBox, b: SubjectBox) -> float:
    ix0 = max(a.x, b.x)
    iy0 = max(a.y, b.y)
    ix1 = min(a.x2, b.x2)
    iy1 = min(a.y2, b.y2)
    inter = max(0.0, ix1 - ix0) * max(0.0, iy1 - iy0)
    union = a.area + b.area - inter
    return inter / union if union > 0 else 0.0


def evaluate_fixtures(master_mp4: Path, expected_json_path: Path) -> dict[str, Any]:
    """Evaluate offline subject detector and framing rules on synthetic master_16x9.mp4."""
    expected_root = json.loads(expected_json_path.read_text(encoding="utf-8"))
    exp_video = expected_root["master_16x9"]
    expected_boxes = exp_video["subject_boxes"]

    shots = [(int(b["start_ms"]), int(b["end_ms"])) for b in expected_boxes]
    detections = detect_subject_boxes_for_video(master_mp4, shots=shots)

    per_scene: list[dict[str, Any]] = []
    cx_errors: list[float] = []
    ious: list[float] = []
    layout_matches = 0
    clamping_violations = 0

    for det, exp in zip(detections, expected_boxes, strict=True):
        exp_box = SubjectBox(x=exp["x"], y=exp["y"], w=exp["w"], h=exp["h"])
        det_union = det.union_box
        if det_union is None:
            cx_err = 1.0
            iou = 0.0
        else:
            cx_err = abs(det_union.cx - exp_box.cx)
            iou = _box_iou(det_union, exp_box)

        cx_errors.append(cx_err)
        ious.append(iou)

        decision = compute_shot_crop(det.boxes)
        expected_layout = "fit_blur" if exp["scene"] == 3 else "fill"
        if decision.layout == expected_layout:
            layout_matches += 1

        if decision.layout == "fill":
            clamped = clamp_reframe(decision.cx, decision.cy, zoom=decision.zoom)
            left_edge = clamped.transform_x - clamped.scale
            right_edge = clamped.transform_x + clamped.scale
            if left_edge > -1.0 + 1e-4 or right_edge < 1.0 - 1e-4:
                clamping_violations += 1

        per_scene.append(
            {
                "scene": exp["scene"],
                "expected_cx": round(exp_box.cx, 4),
                "detected_cx": round(det_union.cx, 4) if det_union else None,
                "cx_error": round(cx_err, 4),
                "iou": round(iou, 4),
                "expected_layout": expected_layout,
                "decided_layout": decision.layout,
                "fit_zoom": decision.fit_zoom,
                "decided_cx": round(decision.cx, 4),
                "elapsed_ms": round(det.elapsed_ms, 1),
            }
        )

    n = len(expected_boxes)
    return {
        "scene_count": n,
        "mean_cx_error": round(sum(cx_errors) / n, 5) if n else 0.0,
        "max_cx_error": round(max(cx_errors), 5) if n else 0.0,
        "mean_iou": round(sum(ious) / n, 4) if n else 0.0,
        "min_iou": round(min(ious), 4) if n else 0.0,
        "layout_accuracy": round(layout_matches / n, 4) if n else 0.0,
        "clamping_violations": clamping_violations,
        "total_elapsed_ms": round(sum(d.elapsed_ms for d in detections), 1),
        "per_scene": per_scene,
    }


def evaluate_cached_drafts(cache_root: Path) -> dict[str, Any]:
    """Read-only audit of cached historical CapCut drafts for scale/tx/ty clamping compliance."""
    if not cache_root.is_dir():
        return {"found": False, "drafts": []}

    draft_paths = [
        p for p in sorted(cache_root.rglob("draft_content.json")) if "Timelines" not in p.parts
    ]
    draft_reports: list[dict[str, Any]] = []
    for idx, p in enumerate(draft_paths):
        dc = json.loads(p.read_text(encoding="utf-8"))
        canvas = dc.get("canvas_config") or {}
        cw = int(canvas.get("width") or 1080)
        ch = int(canvas.get("height") or 1920)
        is_9_16 = cw == 1080 and ch == 1920

        tr0 = (dc.get("tracks") or [{}])[0]
        segs = tr0.get("segments") or []
        seg_checks: list[dict[str, Any]] = []
        violations = 0
        for si, seg in enumerate(segs):
            clip = seg.get("clip") or {}
            sc = float((clip.get("scale") or {}).get("x", 1.0))
            tx = float((clip.get("transform") or {}).get("x", 0.0))
            ty = float((clip.get("transform") or {}).get("y", 0.0))
            if is_9_16 and sc >= 3.1:
                zoom_est = sc / ((16.0 / 9.0) ** 2)
                cx_est = 0.5 - tx / (2.0 * sc)
                cy_est = 0.5 + ty / (2.0 * zoom_est)
                clamped = clamp_reframe(cx_est, cy_est, zoom=zoom_est)
                in_bounds = abs(clamped.cx - cx_est) < 0.015 and abs(clamped.cy - cy_est) < 0.015
                if not in_bounds:
                    violations += 1
                seg_checks.append(
                    {
                        "seg": si,
                        "scale": round(sc, 4),
                        "tx": round(tx, 4),
                        "ty": round(ty, 4),
                        "cx_est": round(cx_est, 4),
                        "cy_est": round(cy_est, 4),
                        "in_bounds": in_bounds,
                    }
                )
            else:
                seg_checks.append(
                    {
                        "seg": si,
                        "scale": round(sc, 4),
                        "tx": round(tx, 4),
                        "ty": round(ty, 4),
                    }
                )

        draft_reports.append(
            {
                "case_index": idx,
                "canvas": f"{cw}x{ch}",
                "segments": len(segs),
                "fill_clamping_violations": violations,
                "sample_transforms": seg_checks,
            }
        )

    return {"found": True, "drafts": draft_reports}


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate P0-08 reframe spike.")
    repo_root = Path(__file__).resolve().parents[2]
    parser.add_argument(
        "--master",
        type=Path,
        default=repo_root / "engine" / "tests" / "fixtures" / "generated" / "master_16x9.mp4",
    )
    parser.add_argument(
        "--expected",
        type=Path,
        default=repo_root / "engine" / "tests" / "fixtures" / "generated" / "expected.json",
    )
    parser.add_argument(
        "--cache-root",
        type=Path,
        default=repo_root / "dataset" / "cache",
    )
    args = parser.parse_args()

    fixture_report = evaluate_fixtures(args.master, args.expected)
    cache_report = evaluate_cached_drafts(args.cache_root)
    print(json.dumps({"fixtures": fixture_report, "cached_drafts": cache_report}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
