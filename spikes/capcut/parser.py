"""CapCut draft reader, geometry inspector, and integrity verifier (P0-07a).

Strictly read-only when inspecting drafts. Supports CLI `--verify` mode for
automated self-checks of generated drafts.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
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

    tl_dc_path = draft_dir / "Timelines" / timeline_id / "draft_content.json"
    tl_synced: bool | None = None
    if tl_dc_path.is_file():
        tl_synced = tl_dc_path.read_bytes() == dc_raw

    tracks_summary: list[dict[str, Any]] = []
    main_gaps: list[dict[str, int]] = []
    misaligned: list[dict[str, Any]] = []
    dangling_refs: list[dict[str, Any]] = []
    has_blur_mask = False
    has_fit_blur = False
    has_logo_track = False
    kf_segments = 0

    for ti, tr in enumerate(dc.get("tracks") or []):
        segs = tr.get("segments") or []
        tr_type = tr.get("type")
        prev_end = 0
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
            if mat_id and mat_id not in mat_idx:
                dangling_refs.append({"track": ti, "seg": si, "kind": "material_id", "ref": mat_id})
            ref_kinds: list[str] = []
            for ref in seg.get("extra_material_refs") or []:
                entry = mat_idx.get(str(ref))
                if entry is None:
                    dangling_refs.append({"track": ti, "seg": si, "kind": "extra_ref", "ref": ref})
                else:
                    ref_kinds.append(entry[0])
                    if entry[0] == "canvases" and entry[1].get("type") == "canvas_blur":
                        has_fit_blur = True
            if "video_effects" in ref_kinds and "common_mask" in ref_kinds:
                has_blur_mask = True
            if seg.get("common_keyframes"):
                kf_segments += 1
            if tr_type == "video" and ti > 0 and mat_id in mat_idx:
                m_type, m_obj = mat_idx[mat_id]
                if m_type == "videos" and m_obj.get("type") == "photo":
                    total_dur = int(dc.get("duration") or 0)
                    if total_dur > 0 and du >= total_dur:
                        has_logo_track = True

        tracks_summary.append(
            {
                "index": ti,
                "type": tr_type,
                "flag": tr.get("flag"),
                "segments": len(segs),
            }
        )

    # Check A2/audio duration <= timeline duration
    total_dur = int(dc.get("duration") or 0)
    audio_overflows: list[dict[str, Any]] = []
    for ti, tr in enumerate(dc.get("tracks") or []):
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
        "app_version": (dc.get("platform") or {}).get("app_version"),
        "last_modified_app_version": (dc.get("last_modified_platform") or {}).get("app_version"),
        "new_version": dc.get("new_version"),
        "canvas": dc.get("canvas_config"),
        "fps": fps,
        "duration_us": total_dur,
        "meta_duration_us": dm.get("tm_duration"),
        "timeline_copy_synced": tl_synced,
        "tracks": tracks_summary,
        "main_track_gaps": main_gaps,
        "misaligned_segments": misaligned,
        "dangling_refs": dangling_refs,
        "audio_overflows": audio_overflows,
        "has_blur_mask": has_blur_mask,
        "has_fit_blur_canvas": has_fit_blur,
        "has_logo_track": has_logo_track,
        "keyframe_segments": kf_segments,
        "companion_files": companions,
        "materials_counts": {
            k: len(v) for k, v in (dc.get("materials") or {}).items() if isinstance(v, list) and v
        },
    }


def verify_draft(draft_dir: Path, require_features: bool = False) -> list[str]:
    """Run strict structural and seamlessness checks. Returns list of errors."""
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
    if summary["meta_duration_us"] != summary["duration_us"]:
        errors.append(
            f"meta duration mismatch: {summary['meta_duration_us']} != {summary['duration_us']}"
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
        if not summary["has_fit_blur_canvas"]:
            errors.append("Expected at least one fit_blur (canvas_blur) segment")
        if not summary["has_blur_mask"]:
            errors.append("Expected blur + mirror mask overlay for burned-in subtitles")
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
        help="Also assert fit_blur, blur mask overlay, and logo track exist.",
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
