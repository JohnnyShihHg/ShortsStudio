"""Non-blocking media ingest stage: proxy, scenes, lines, reframe, annotate, manifest (P1-09)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from shorts_studio.core.schemas import BlurBox, MediaIndexV1, ScriptV1
from shorts_studio.media.annotate import count_annotated_shots, match_script_to_shots
from shorts_studio.media.lines import extract_longform_lines
from shorts_studio.media.proxy import build_proxy
from shorts_studio.media.reframe import compute_shot_crop, detect_subject_boxes_for_video
from shorts_studio.media.scenes import detect_scenes, save_shots
from shorts_studio.media.sheets import generate_contact_sheets


def run_ingest(
    master_path: str | Path,
    project_dir: str | Path,
    asset_id: str = "m1",
    fingerprint: str = "size:0+head64k:0+tail64k:0",
    srt_path: str | Path | None = None,
    script: ScriptV1 | None = None,
    style: str = "anime",
    index_id: str = "idx_main",
) -> MediaIndexV1:
    """Execute single-pass 540p proxy, scene detection, line extraction, reframe, and sheets."""
    master = Path(master_path)
    proj = Path(project_dir)
    index_dir = proj / "index"
    index_dir.mkdir(parents=True, exist_ok=True)

    proxy_rel = "proxy/master_540p.mp4"
    proxy_abs = proj / proxy_rel
    build_proxy(master, proxy_abs)

    # Run scene detection on the local 540p proxy (zero duplicate network reads)
    scene_spans = detect_scenes(proxy_abs)

    # Extract longform lines (Path A SRT instant or Path B ASR)
    lines_res = extract_longform_lines(master, proj, srt_path=srt_path, script=script)
    raw_box = lines_res.get("burned_sub_box")
    burned_box = (
        BlurBox(y=float(raw_box["y"]), h=float(raw_box["h"]))
        if isinstance(raw_box, dict) and "y" in raw_box and "h" in raw_box
        else None
    )

    # Detect subject saliency on local 540p proxy and compute clamped fill / fit_blur crop
    detections = detect_subject_boxes_for_video(proxy_abs, shots=scene_spans)
    shot_rows: list[dict[str, Any]] = []
    for idx, ((st, ed), det) in enumerate(zip(scene_spans, detections, strict=True)):
        crop_dec = compute_shot_crop(det.boxes)
        crop_dict: dict[str, Any] = {
            "layout": crop_dec.layout,
            "cx": round(crop_dec.cx, 4),
            "cy": round(crop_dec.cy, 4),
            "zoom": round(crop_dec.zoom, 4),
        }
        if crop_dec.fit_zoom is not None:
            crop_dict["fit_zoom"] = round(crop_dec.fit_zoom, 4)

        shot_rows.append(
            {
                "shot_id": f"sh_{idx + 1:03d}",
                "asset_id": asset_id,
                "start_ms": st,
                "end_ms": ed,
                "description": "",
                "script_items": [],
                "tags": {},
                "subjects": [
                    {
                        "label": b.label,
                        "x": round(b.x, 4),
                        "y": round(b.y, 4),
                        "w": round(b.w, 4),
                        "h": round(b.h, 4),
                    }
                    for b in det.boxes
                ],
                "crop_suggestion": crop_dict,
                "burned_sub": raw_box,
                "style": style,
                "motion": "static",
                "asset_kind": "master",
                "origin": "master",
            }
        )

    shot_rows = match_script_to_shots(shot_rows, lines_res, script=script)
    db_path = index_dir / "shots.sqlite"
    save_shots(db_path, shot_rows)

    # Generate thumbnails & contact sheets strictly from local 540p proxy
    generate_contact_sheets(proxy_abs, shot_rows, index_dir / "sheets")

    total_shots, annotated_shots = count_annotated_shots(db_path)
    lines_src_raw = str(lines_res.get("source") or "none")
    lines_source = lines_src_raw if lines_src_raw in ("srt", "ocr", "asr") else "none"

    manifest = MediaIndexV1(
        schema="media-index.v1",
        index_id=index_id,
        asset_id=asset_id,
        fingerprint=fingerprint,
        proxy_ready=proxy_abs.is_file(),
        proxy_path=proxy_rel if proxy_abs.is_file() else None,
        lines_source=lines_source,  # type: ignore[arg-type]
        burned_sub_box=burned_box,
        shot_count=total_shots,
        annotated_shot_count=annotated_shots,
        updated_at=datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    )
    (index_dir / "manifest.json").write_text(
        json.dumps(
            manifest.model_dump(by_alias=True, exclude_none=True), ensure_ascii=False, indent=2
        ),
        encoding="utf-8",
    )
    return manifest
