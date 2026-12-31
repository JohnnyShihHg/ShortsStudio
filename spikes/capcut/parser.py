"""CapCut draft reader, geometry inspector, and integrity verifier (P0-07c).

Strictly read-only when inspecting drafts. Supports CLI `--verify` mode for
automated Free Edition (6.0-10.0) Zero-VIP self-checks of generated drafts.
"""

from __future__ import annotations

import argparse
import io
import json
import sys
from pathlib import Path
from typing import Any

if isinstance(sys.stdout, io.TextIOWrapper):
    sys.stdout.reconfigure(encoding="utf-8")
if isinstance(sys.stderr, io.TextIOWrapper):
    sys.stderr.reconfigure(encoding="utf-8")

FORBIDDEN_TEMPLATE_TOKENS = [
    "羅令媛",
    "etuser",
    "10.3.19.234",
    "外送",
    "三國",
    "天空",
    "月桂",
    "玫瑰",
    "鐘梓銘",
    "鍾梓銘",
    "蔡林翰",
    "黃浩哲",
    "漢境",
    "游亞星",
    "db87bed5",
    "87f4fde5",
    "c1642e27",
    "ebc logo",
    "亡靈",
    "天秤",
]

FILL_SCALE_16_9_IN_9_16 = (16.0 / 9.0) ** 2  # 256 / 81 ~= 3.1604938
BLUR_EFFECT_ID = "7399464929830423813"
MIRROR_MASK_RESOURCE_ID = "7374021024985125377"


def index_materials(dc: dict[str, Any]) -> dict[str, tuple[str, dict[str, Any]]]:
    """Index every material dict in draft_content.json by its `id`."""
    idx: dict[str, tuple[str, dict[str, Any]]] = {}
    for mat_key, items in (dc.get("materials") or {}).items():
        if isinstance(items, list):
            for item in items:
                if isinstance(item, dict) and item.get("id"):
                    idx[str(item["id"])] = (mat_key, item)
    return idx


def is_frame_aligned(us: int, fps: float, tolerance_us: int = 2) -> bool:
    """Return True if microsecond timestamp aligns to an integer frame boundary."""
    frame_idx = round(us * fps / 1_000_000)
    expected_us = (frame_idx * 1_000_000) // int(round(fps))
    return abs(us - expected_us) <= tolerance_us


def summarize_draft(draft_dir: Path) -> dict[str, Any]:
    """Parse a CapCut draft directory and return a structured summary."""
    dc_path = draft_dir / "draft_content.json"
    dm_path = draft_dir / "draft_meta_info.json"
    if not dc_path.is_file():
        raise FileNotFoundError(f"Missing draft_content.json in {draft_dir}")

    dc_raw = dc_path.read_bytes()
    dc = json.loads(dc_raw.decode("utf-8"))
    dm = json.loads(dm_path.read_text(encoding="utf-8")) if dm_path.is_file() else {}
    fps = float(dc.get("fps") or 30.0)
    timeline_id = str(dc.get("id") or "")
    mat_idx = index_materials(dc)
    mats = dc.get("materials") or {}
    canvas = dc.get("canvas_config") or {}
    canvas_w = int(canvas.get("width") or 1080)
    canvas_h = int(canvas.get("height") or 1920)
    is_portrait_canvas = canvas_h > canvas_w

    tl_dc_path = draft_dir / "Timelines" / timeline_id / "draft_content.json"
    tl_synced: bool | None = None
    if tl_dc_path.is_file():
        tl_synced = tl_dc_path.read_bytes() == dc_raw

    vip_mask_effects = [
        str(ve.get("id"))
        for ve in (mats.get("video_effects") or [])
        if isinstance(ve, dict) and ve.get("enable_mask") is True
    ]
    canvas_blur_items = [
        str(cv.get("id"))
        for cv in (mats.get("canvases") or [])
        if isinstance(cv, dict) and cv.get("type") == "canvas_blur"
    ]

    tracks_summary: list[dict[str, Any]] = []
    main_gaps: list[dict[str, int]] = []
    misaligned: list[dict[str, Any]] = []
    dangling_refs: list[dict[str, Any]] = []
    scale_one_16x9_segments: list[dict[str, Any]] = []
    has_blur_mask = False
    has_fit_blur_canvas = bool(canvas_blur_items)
    has_logo_track = False
    kf_segments = 0

    main_blur_ranges: list[tuple[int, int]] = []
    fit_blur_fg_indices: list[int] = []
    sub_blur_overlay_indices: list[int] = []

    for ti, tr in enumerate(dc.get("tracks") or []):
        segs = tr.get("segments") or []
        tr_type = tr.get("type")
        tr_flag = tr.get("flag")
        tr_attr = tr.get("attribute")
        prev_end = 0
        track_has_fit_fg = False
        track_has_sub_blur = False

        for si, seg in enumerate(segs):
            tgt = seg.get("target_timerange") or {}
            st = int(tgt.get("start") or 0)
            du = int(tgt.get("duration") or 0)
            if ti == 0 and tr_type == "video":
                if si > 0 and st != prev_end:
                    main_gaps.append({"seg_index": si, "gap_us": st - prev_end})
                prev_end = st + du
            if not is_frame_aligned(st, fps) or not is_frame_aligned(du, fps):
                misaligned.append({"track": ti, "seg": si, "start_us": st, "dur_us": du})

            mat_id = str(seg.get("material_id") or "")
            mat_entry = mat_idx.get(mat_id)
            if mat_id and mat_entry is None:
                dangling_refs.append({"track": ti, "seg": si, "kind": "material_id", "ref": mat_id})

            ref_entries: list[tuple[str, dict[str, Any]]] = []
            for ref in seg.get("extra_material_refs") or []:
                entry = mat_idx.get(str(ref))
                if entry is None:
                    dangling_refs.append({"track": ti, "seg": si, "kind": "extra_ref", "ref": ref})
                else:
                    ref_entries.append(entry)

            clip_cfg = seg.get("clip") or {}
            scale_cfg = clip_cfg.get("scale") or {}
            sx = float(scale_cfg.get("x") or 1.0)
            sy = float(scale_cfg.get("y") or 1.0)

            is_logo_seg = (
                tr_type == "video"
                and ti > 0
                and tr_attr == 4
                and mat_entry is not None
                and mat_entry[0] == "videos"
                and mat_entry[1].get("type") == "photo"
            )
            if is_logo_seg:
                total_dur = int(dc.get("duration") or 0)
                if total_dur > 0 and du >= total_dur:
                    has_logo_track = True

            # Reject scale == 1.0 on 16:9 video segments in portrait canvas
            if (
                tr_type == "video"
                and not is_logo_seg
                and is_portrait_canvas
                and mat_entry is not None
                and mat_entry[0] == "videos"
                and mat_entry[1].get("type") == "video"
            ):
                mw = int(mat_entry[1].get("width") or 0)
                mh = int(mat_entry[1].get("height") or 0)
                if mw > mh and (abs(sx - 1.0) < 0.05 or abs(sy - 1.0) < 0.05):
                    scale_one_16x9_segments.append(
                        {"track": ti, "seg": si, "scale_x": sx, "scale_y": sy}
                    )

            ve_refs = [obj for kind, obj in ref_entries if kind == "video_effects"]
            cm_refs = [obj for kind, obj in ref_entries if kind == "common_mask"]

            has_free_blur = any(
                ve.get("effect_id") == BLUR_EFFECT_ID and ve.get("enable_mask") is False
                for ve in ve_refs
            )
            has_mirror_mask = any(
                cm.get("resource_id") == MIRROR_MASK_RESOURCE_ID for cm in cm_refs
            )

            if ti == 0 and tr_type == "video":
                if (
                    sx >= FILL_SCALE_16_9_IN_9_16 - 1e-3
                    and has_free_blur
                    and not cm_refs
                    and float(seg.get("volume") or 0.0) == 0.0
                ):
                    main_blur_ranges.append((st, st + du))
            elif tr_type == "video" and tr_flag == 2 and not is_logo_seg:
                if has_free_blur and has_mirror_mask:
                    has_blur_mask = True
                    track_has_sub_blur = True
                elif not ve_refs and not cm_refs and 1.6 <= sx <= 2.4 and abs(sx - sy) < 1e-4:
                    track_has_fit_fg = True

            if seg.get("common_keyframes"):
                kf_segments += 1

        if track_has_fit_fg:
            fit_blur_fg_indices.append(ti)
        if track_has_sub_blur:
            sub_blur_overlay_indices.append(ti)

        tracks_summary.append(
            {
                "index": ti,
                "type": tr_type,
                "flag": tr_flag,
                "attribute": tr_attr,
                "segments": len(segs),
            }
        )

    # Verify dual-track fit_blur pairing: tracks[0] full-bleed blur + tracks[1] half-zoom fg
    has_fit_blur_dual_track = False
    if fit_blur_fg_indices == [1] and main_blur_ranges:
        fg_segs = (dc.get("tracks") or [])[1].get("segments") or []
        fg_ranges = [
            (
                int((s.get("target_timerange") or {}).get("start") or 0),
                int((s.get("target_timerange") or {}).get("start") or 0)
                + int((s.get("target_timerange") or {}).get("duration") or 0),
            )
            for s in fg_segs
        ]
        if all(r in main_blur_ranges for r in fg_ranges) and len(fg_ranges) == len(
            main_blur_ranges
        ):
            has_fit_blur_dual_track = True

    # Verify video track ordering:
    # tracks[0] (flag=0), fit_blur_fg at tracks[1], sub_blur_overlay strictly above both
    tracks_list = dc.get("tracks") or []
    track_order_valid = bool(
        tracks_list and tracks_list[0].get("type") == "video" and tracks_list[0].get("flag") == 0
    )
    if fit_blur_fg_indices and fit_blur_fg_indices != [1]:
        track_order_valid = False
    if sub_blur_overlay_indices:
        min_expected = 2 if fit_blur_fg_indices else 1
        if any(idx < min_expected for idx in sub_blur_overlay_indices):
            track_order_valid = False

    # Check A2/audio duration <= timeline duration
    total_dur = int(dc.get("duration") or 0)
    audio_overflows: list[dict[str, Any]] = []
    for ti, tr in enumerate(tracks_list):
        if tr.get("type") == "audio":
            for si, seg in enumerate(tr.get("segments") or []):
                tgt = seg.get("target_timerange") or {}
                end_us = int(tgt.get("start") or 0) + int(tgt.get("duration") or 0)
                if total_dur > 0 and end_us > total_dur + 2:
                    audio_overflows.append(
                        {"track": ti, "seg": si, "end_us": end_us, "draft_us": total_dur}
                    )

    companions = sorted(f.name for f in draft_dir.iterdir() if f.is_file())
    return {
        "draft_dir": str(draft_dir),
        "timeline_id": timeline_id,
        "draft_id": dm.get("draft_id"),
        "draft_name": dm.get("draft_name"),
        "draft_root_path": dm.get("draft_root_path"),
        "draft_fold_path": dm.get("draft_fold_path"),
        "app_version": (dc.get("platform") or {}).get("app_version"),
        "last_modified_app_version": (dc.get("last_modified_platform") or {}).get("app_version"),
        "new_version": dc.get("new_version"),
        "canvas": canvas,
        "fps": fps,
        "duration_us": total_dur,
        "meta_duration_us": dm.get("tm_duration"),
        "timeline_copy_synced": tl_synced,
        "tracks": tracks_summary,
        "track_order_valid": track_order_valid,
        "main_track_gaps": main_gaps,
        "misaligned_segments": misaligned,
        "dangling_refs": dangling_refs,
        "audio_overflows": audio_overflows,
        "vip_mask_effects": vip_mask_effects,
        "canvas_blur_items": canvas_blur_items,
        "scale_one_16x9_segments": scale_one_16x9_segments,
        "has_blur_mask": has_blur_mask,
        "has_fit_blur_canvas": has_fit_blur_canvas,
        "has_fit_blur_dual_track": has_fit_blur_dual_track,
        "has_logo_track": has_logo_track,
        "keyframe_segments": kf_segments,
        "companion_files": companions,
        "materials_counts": {k: len(v) for k, v in mats.items() if isinstance(v, list) and v},
    }


def verify_draft(draft_dir: Path, require_features: bool = False) -> list[str]:
    """Run strict Free Edition (6.0-10.0) structural and compliance checks."""
    errors: list[str] = []
    try:
        summary = summarize_draft(draft_dir)
    except Exception as exc:
        return [f"Failed to parse draft: {exc}"]

    if summary["timeline_copy_synced"] is False:
        errors.append("Timelines/<id>/draft_content.json differs from root draft_content.json")
    if summary["timeline_copy_synced"] is None:
        errors.append("Missing Timelines/<id>/draft_content.json")

    tl_proj_path = draft_dir / "Timelines" / "project.json"
    if not tl_proj_path.is_file():
        errors.append("Missing Timelines/project.json")
    else:
        tl_proj = json.loads(tl_proj_path.read_text(encoding="utf-8"))
        if tl_proj.get("main_timeline_id") != summary["timeline_id"]:
            errors.append(
                f"Timelines/project.json main_timeline_id mismatch: "
                f"{tl_proj.get('main_timeline_id')} != {summary['timeline_id']}"
            )

    tl_layout_path = draft_dir / "timeline_layout.json"
    if not tl_layout_path.is_file():
        errors.append("Missing timeline_layout.json")
    else:
        layout = json.loads(tl_layout_path.read_text(encoding="utf-8"))
        tids = (layout.get("dockItems") or [{}])[0].get("timelineIds") or []
        if summary["timeline_id"] not in tids:
            errors.append("timeline_layout.json missing main timeline ID")

    if not summary["draft_id"] or not summary["draft_name"]:
        errors.append("draft_meta_info.json missing draft_id or draft_name")
    root_path = str(summary.get("draft_root_path") or "")
    fold_path = str(summary.get("draft_fold_path") or "")
    if not root_path or "<user>" in root_path or "__DRAFT_" in root_path:
        errors.append(f"draft_meta_info.json invalid draft_root_path: {root_path!r}")
    if not fold_path or "<user>" in fold_path or "__DRAFT_" in fold_path:
        errors.append(f"draft_meta_info.json invalid draft_fold_path: {fold_path!r}")
    if summary["meta_duration_us"] != summary["duration_us"]:
        errors.append(
            f"meta duration mismatch: {summary['meta_duration_us']} != {summary['duration_us']}"
        )

    if summary["vip_mask_effects"]:
        errors.append(
            f"Free-edition VIP violation: video_effects.enable_mask == True: "
            f"{summary['vip_mask_effects']}"
        )
    if summary["canvas_blur_items"]:
        errors.append(
            f"Free-edition violation: forbidden canvas_blur used: {summary['canvas_blur_items']}"
        )
    if summary["scale_one_16x9_segments"]:
        errors.append(
            f"Free-edition violation: 16:9 fit_blur segment has scale == 1.0: "
            f"{summary['scale_one_16x9_segments']}"
        )
    if not summary["track_order_valid"]:
        errors.append(
            "Invalid video track order: expected tracks[0] (flag=0), "
            "fit_blur_fg at tracks[1], and sub_blur_overlay above both"
        )

    if summary["main_track_gaps"]:
        errors.append(f"Main track has gaps/overlaps: {summary['main_track_gaps']}")
    if summary["misaligned_segments"]:
        errors.append(f"Segments not aligned to frame grid: {summary['misaligned_segments']}")
    if summary["dangling_refs"]:
        errors.append(f"Dangling material refs: {summary['dangling_refs'][:5]}")
    if summary["audio_overflows"]:
        errors.append(f"Audio extends beyond draft duration: {summary['audio_overflows']}")

    if require_features:
        if not summary["has_fit_blur_dual_track"]:
            errors.append(
                "Expected dual-track fit_blur (tracks[0] full-bleed blur + "
                "tracks[1] half-zoom foreground)"
            )
        if not summary["has_blur_mask"]:
            errors.append(
                "Expected free blur (enable_mask=false) + common_mask overlay "
                "for burned-in subtitles"
            )
        if not summary["has_logo_track"]:
            errors.append("Expected independent full-duration logo track")

    return errors


def check_template_deidentified(template_dir: Path) -> list[str]:
    """Ensure template directory contains no forbidden personal/episode tokens."""
    leaks: list[str] = []
    for path in sorted(template_dir.rglob("*")):
        if not path.is_file():
            continue
        txt = path.read_text(encoding="utf-8").lower()
        for tok in FORBIDDEN_TEMPLATE_TOKENS:
            if tok.lower() in txt:
                leaks.append(f"{path.name}: contains '{tok}'")
    return leaks


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Parse and verify a CapCut draft directory.")
    p.add_argument("draft_dir", type=Path, help="Path to CapCut draft directory.")
    p.add_argument("--verify", action="store_true", help="Fail non-zero if checks fail.")
    p.add_argument(
        "--require-features",
        action="store_true",
        help="Also assert dual-track fit_blur, blur mask overlay, and logo track exist.",
    )
    return p.parse_args()


def main() -> int:
    args = parse_args()
    summary = summarize_draft(args.draft_dir)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if args.verify:
        errors = verify_draft(args.draft_dir, require_features=args.require_features)
        if errors:
            print("VERIFY FAILED:", file=sys.stderr)
            for err in errors:
                print(f"  - {err}", file=sys.stderr)
            return 1
        print("[parser] VERIFY PASSED", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
