"""Automated QC verification for rendered 9:16 MP4 and CapCut Free Edition drafts (P1-12)."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

from shorts_studio.core.schemas import TimelineV1
from shorts_studio.media._proc import SUBPROCESS_FLAGS, probe_media, resolve_ffmpeg_exe

_MEAN_VOL_RE = re.compile(r"mean_volume:\s*([-\d.]+)\s*dB")
_BLACK_RUN_RE = re.compile(r"black_duration:([0-9.]+)")
_FILL_SCALE_MIN = (16.0 / 9.0) ** 2 - 1e-3
_BLUR_EFFECT_ID = "7399464929830423813"
_MIRROR_MASK_ID = "7374021024985125377"


def verify_rendered_video_qc(
    mp4_path: str | Path,
    expected_w: int = 1080,
    expected_h: int = 1920,
    expected_fps: float = 30.0,
) -> dict[str, Any]:
    """Verify MP4 dimensions, fps, non-silent audio, and absence of >=1s black runs."""
    path = Path(mp4_path)
    meta = probe_media(path)
    ffmpeg = resolve_ffmpeg_exe()

    vol_proc = subprocess.run(
        [
            str(ffmpeg),
            "-hide_banner",
            "-threads",
            "2",
            "-i",
            str(path),
            "-af",
            "volumedetect",
            "-vn",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        creationflags=SUBPROCESS_FLAGS,
    )
    vol_out = (vol_proc.stderr or "") + "\n" + (vol_proc.stdout or "")
    vol_match = _MEAN_VOL_RE.search(vol_out)
    mean_vol = float(vol_match.group(1)) if vol_match else -91.0

    blk_proc = subprocess.run(
        [
            str(ffmpeg),
            "-hide_banner",
            "-threads",
            "2",
            "-i",
            str(path),
            "-vf",
            "blackdetect=d=1.0:pic_th=0.98",
            "-an",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        creationflags=SUBPROCESS_FLAGS,
    )
    blk_out = (blk_proc.stderr or "") + "\n" + (blk_proc.stdout or "")
    black_runs = [float(m.group(1)) for m in _BLACK_RUN_RE.finditer(blk_out)]

    video_ok = (
        int(meta["width"]) == expected_w
        and int(meta["height"]) == expected_h
        and abs(float(meta["fps"]) - expected_fps) <= 0.5
        and int(meta["duration_ms"]) > 0
        and not black_runs
    )
    audio_ok = bool(meta["has_audio"]) and mean_vol > -60.0

    return {
        "video": {
            "width": int(meta["width"]),
            "height": int(meta["height"]),
            "fps": float(meta["fps"]),
            "duration_ms": int(meta["duration_ms"]),
            "black_runs_s": black_runs,
            "ok": video_ok,
        },
        "audio": {
            "has_audio": bool(meta["has_audio"]),
            "mean_volume_db": mean_vol,
            "non_silent": audio_ok,
        },
        "passed": video_ok and audio_ok,
    }


def verify_capcut_draft_qc(draft_dir: str | Path) -> list[str]:
    """Verify CapCut Free Edition (6.0-10.0) Zero-VIP & structural compliance."""
    ddir = Path(draft_dir)
    errors: list[str] = []
    dc_path = ddir / "draft_content.json"
    dm_path = ddir / "draft_meta_info.json"
    if not dc_path.is_file():
        return [f"Missing draft_content.json in {ddir}"]

    dc_raw = dc_path.read_bytes()
    dc = json.loads(dc_raw.decode("utf-8"))
    dm = json.loads(dm_path.read_text(encoding="utf-8")) if dm_path.is_file() else {}
    timeline_id = str(dc.get("id") or "")
    tl_dc = ddir / "Timelines" / timeline_id / "draft_content.json"
    if not tl_dc.is_file():
        errors.append("Missing Timelines/<id>/draft_content.json")
    elif tl_dc.read_bytes() != dc_raw:
        errors.append("Timelines/<id>/draft_content.json differs from root draft_content.json")

    mats = dc.get("materials") or {}
    for ve in mats.get("video_effects") or []:
        if ve.get("enable_mask") is True:
            errors.append(f"VIP effect mask enabled on {ve.get('id')}")
    for cv in mats.get("canvases") or []:
        if cv.get("type") == "canvas_blur":
            errors.append(f"Forbidden canvas_blur found: {cv.get('id')}")

    tracks = dc.get("tracks") or []
    if not tracks or tracks[0].get("type") != "video" or tracks[0].get("flag") != 0:
        errors.append("tracks[0] must be main video track (flag=0)")
    else:
        prev_end = 0
        for idx, seg in enumerate(tracks[0].get("segments") or []):
            tgt = seg.get("target_timerange") or {}
            st = int(tgt.get("start") or 0)
            du = int(tgt.get("duration") or 0)
            if idx > 0 and st != prev_end:
                errors.append(f"Main track gap at segment {idx}: {st} != {prev_end}")
            prev_end = st + du
            sx = float(((seg.get("clip") or {}).get("scale") or {}).get("x") or 1.0)
            if sx < _FILL_SCALE_MIN:
                errors.append(f"Main track segment {idx} scale {sx} < {_FILL_SCALE_MIN:.3f}")

    if not dm.get("draft_root_path") or not dm.get("draft_fold_path"):
        errors.append("draft_meta_info.json missing dynamic root/fold paths")

    return errors


def run_qc_report(
    mp4_path: str | Path | None = None,
    draft_dir: str | Path | None = None,
    timeline: TimelineV1 | None = None,
    srt_path: str | Path | None = None,
    out_qc_path: str | Path | None = None,
) -> dict[str, Any]:
    """Run unified QC checks across MP4, CapCut draft, SRT, and TimelineV1."""
    report: dict[str, Any] = {"passed": True}

    if mp4_path is not None:
        vqc = verify_rendered_video_qc(mp4_path)
        report["video"] = vqc["video"]
        report["audio"] = vqc["audio"]
        if not vqc["passed"]:
            report["passed"] = False

    if draft_dir is not None:
        cc_errs = verify_capcut_draft_qc(draft_dir)
        report["capcut"] = {"draft_dir": str(draft_dir), "errors": cc_errs}
        if cc_errs:
            report["passed"] = False

    if srt_path is not None:
        sp = Path(srt_path)
        srt_ok = sp.is_file() and sp.stat().st_size > 0
        report["srt"] = {"path": str(sp), "ok": srt_ok}
        if not srt_ok:
            report["passed"] = False

    if timeline is not None:
        report["timeline"] = {
            "v1_clips": len(timeline.tracks.V1),
            "v2_clips": len(timeline.tracks.V2),
            "a1_clips": len(timeline.tracks.A1),
            "a2_clips": len(timeline.tracks.A2),
        }

    if out_qc_path is not None:
        qcp = Path(out_qc_path)
        qcp.parent.mkdir(parents=True, exist_ok=True)
        qcp.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    return report
