"""Deterministic timeline builder, pacing preset adjuster, and missing-shot pack (P1-10)."""

from __future__ import annotations

import copy
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal

from shorts_studio.core.schemas import (
    AssetRequest,
    AudioClip,
    CanvasFormat,
    CaptionTrackRef,
    CropShot,
    CropSpec,
    MediaRangeSrc,
    NarrationBeat,
    NarrationV1,
    PreferencesV1,
    RootRef,
    SeriesV1,
    SuggestedPrompt,
    TimelineTracks,
    TimelineUiState,
    TimelineV1,
    VideoClip,
    VideoFx,
    VoiceoverAudioRef,
    VoiceoverV1,
)
from shorts_studio.media.scenes import load_shots
from shorts_studio.media.sheets import extract_frame_png
from shorts_studio.search.shot_search import search_shots
from shorts_studio.stages.voice import prepare_original_voice_timeline

MISSING_SHOT_THRESHOLD = 0.25

PACING_PRESETS: dict[str, tuple[int, int]] = {
    "fast": (1800, 2800),
    "standard": (2200, 3500),
    "relaxed": (2800, 4500),
}


def _resolve_pacing_bounds(
    pacing: str,
    series: SeriesV1 | None = None,
) -> tuple[int, int]:
    if series is not None and pacing in ("fast", "standard", "relaxed"):
        preset = getattr(series.pacing.presets, pacing)
        return int(preset.avg_shot_ms), int(preset.max_shot_ms)
    return PACING_PRESETS.get(pacing, PACING_PRESETS["standard"])


def _build_crop_shots_for_span(
    asset_id: str,
    in_ms: int,
    out_ms: int,
    all_shots: Sequence[dict[str, Any]],
    default_crop: dict[str, Any] | None,
    max_shot_ms: int,
) -> list[CropShot]:
    """Slice underlying DB shots inside [in_ms, out_ms] into seamless CropShot items."""
    overlaps = [
        sh
        for sh in all_shots
        if str(sh.get("asset_id")) == asset_id
        and int(sh["end_ms"]) > in_ms
        and int(sh["start_ms"]) < out_ms
    ]
    overlaps.sort(key=lambda s: int(s["start_ms"]))

    raw_pieces: list[CropShot] = []
    cursor = in_ms
    for sh in overlaps:
        sh_in = max(cursor, int(sh["start_ms"]))
        sh_out = min(out_ms, int(sh["end_ms"]))
        if sh_out <= sh_in:
            continue
        if sh_in > cursor:
            raw_pieces.append(
                CropShot(
                    shot_id=f"seg_{cursor}",
                    in_ms=cursor,
                    out_ms=sh_in,
                    layout=(default_crop or {}).get("layout", "fill"),
                    cx=float((default_crop or {}).get("cx", 0.5)),
                    cy=float((default_crop or {}).get("cy", 0.5)),
                    zoom=float((default_crop or {}).get("zoom", 1.0)),
                    fit_zoom=(default_crop or {}).get("fit_zoom"),
                )
            )
        cs = sh.get("crop_suggestion") or {}
        raw_pieces.append(
            CropShot(
                shot_id=str(sh["shot_id"]),
                in_ms=sh_in,
                out_ms=sh_out,
                layout=cs.get("layout", (default_crop or {}).get("layout", "fill")),
                cx=float(cs.get("cx", (default_crop or {}).get("cx", 0.5))),
                cy=float(cs.get("cy", (default_crop or {}).get("cy", 0.5))),
                zoom=float(cs.get("zoom", (default_crop or {}).get("zoom", 1.0))),
                fit_zoom=cs.get("fit_zoom"),
            )
        )
        cursor = sh_out

    if cursor < out_ms:
        raw_pieces.append(
            CropShot(
                shot_id=f"seg_{cursor}",
                in_ms=cursor,
                out_ms=out_ms,
                layout=(default_crop or {}).get("layout", "fill"),
                cx=float((default_crop or {}).get("cx", 0.5)),
                cy=float((default_crop or {}).get("cy", 0.5)),
                zoom=float((default_crop or {}).get("zoom", 1.0)),
                fit_zoom=(default_crop or {}).get("fit_zoom"),
            )
        )

    if not raw_pieces:
        raw_pieces.append(
            CropShot(
                shot_id=f"seg_{in_ms}",
                in_ms=in_ms,
                out_ms=out_ms,
                layout=(default_crop or {}).get("layout", "fill"),
                cx=float((default_crop or {}).get("cx", 0.5)),
                cy=float((default_crop or {}).get("cy", 0.5)),
                zoom=float((default_crop or {}).get("zoom", 1.0)),
                fit_zoom=(default_crop or {}).get("fit_zoom"),
            )
        )

    # Subdivide any piece longer than max_shot_ms to respect pacing preset
    bounded: list[CropShot] = []
    for piece in raw_pieces:
        dur = piece.out_ms - piece.in_ms
        if dur <= max_shot_ms:
            bounded.append(piece)
        else:
            n_parts = max(2, (dur + max_shot_ms - 1) // max_shot_ms)
            for idx in range(n_parts):
                p_in = piece.in_ms + (idx * dur) // n_parts
                p_out = piece.in_ms + ((idx + 1) * dur) // n_parts
                if p_out > p_in:
                    bounded.append(
                        CropShot(
                            shot_id=f"{piece.shot_id}_p{idx + 1}" if idx > 0 else piece.shot_id,
                            in_ms=p_in,
                            out_ms=p_out,
                            layout=piece.layout,
                            cx=piece.cx,
                            cy=piece.cy,
                            zoom=piece.zoom,
                            fit_zoom=piece.fit_zoom,
                        )
                    )
    return bounded


def generate_missing_shot_pack(
    project_dir: str | Path,
    request_id: str,
    beat: NarrationBeat,
    duration_ms: int,
    source_video_path: str | Path | None = None,
    neighbor_timestamps_ms: Sequence[int] | None = None,
    style: Literal["anime", "photoreal", "other"] = "anime",
) -> AssetRequest:
    """Create Missing-Shot Pack: 2-3 PNG reference frames + GPT/Gemini & Flow Veo 3.1-Lite."""
    proj = Path(project_dir)
    out_dir = proj / "exports" / "missing_shots" / request_id
    out_dir.mkdir(parents=True, exist_ok=True)

    video_cand: Path | None = None
    proxy_p = proj / "proxy" / "master_540p.mp4"
    if proxy_p.is_file():
        video_cand = proxy_p
    elif source_video_path is not None and Path(source_video_path).is_file():
        video_cand = Path(source_video_path)

    ref_rel_paths: list[str] = []
    if video_cand is not None:
        stamps = list(neighbor_timestamps_ms or [1500, 4500, 7500])[:3]
        if len(stamps) < 2:
            stamps = [stamps[0], stamps[0] + 2000]
        for idx, ts in enumerate(stamps):
            fname = f"ref_{idx + 1:02d}.png"
            extract_frame_png(video_cand, max(0, int(ts)), out_dir / fname, width=960)
            ref_rel_paths.append(f"exports/missing_shots/{request_id}/{fname}")

    need = beat.picture_hint or " ".join(ln.text for ln in beat.lines)
    style_desc = {
        "anime": "cinematic dark anime style matching reference frames",
        "photoreal": "photorealistic moody film still matching reference frames",
        "other": "stylized visual frame matching reference frames",
    }[style]

    image_prompt = (
        f"Vertical 9:16 {style_desc}, depicting: {need}. "
        "Consistent character appearance, palette, and lighting with reference frames. "
        "Clean composition with no subtitles, text, or watermarks."
    )
    veo_lite_prompt = (
        "[Google Flow Veo 3.1-Lite [Lower Priority]] Vertical 9:16 image-to-video: "
        f"slow cinematic push-in and subtle atmospheric motion bringing '{need}' to life, "
        "preserving lighting and character consistency."
    )

    prompts_payload = {
        "request_id": request_id,
        "beat_id": beat.beat_id,
        "need": need,
        "duration_ms": max(500, int(duration_ms)),
        "aspect": "9:16",
        "style": style,
        "reference_frames": ref_rel_paths,
        "image_prompt": image_prompt,
        "veo_lite_prompt": veo_lite_prompt,
    }
    (out_dir / "prompts.json").write_text(
        json.dumps(prompts_payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    return AssetRequest(
        request_id=request_id,
        beat_id=beat.beat_id,
        need=need,
        duration_ms=max(500, int(duration_ms)),
        aspect="9:16",
        style=style,
        reference_frames=ref_rel_paths,
        suggested_prompt=SuggestedPrompt(
            image_prompt=image_prompt,
            veo_lite_prompt=veo_lite_prompt,
            image_zh=f"直式 9:16 補鏡生圖（依參考截圖風格）：{need}",
            video_en=veo_lite_prompt,
        ),
        status="open",
    )


def build_timeline(
    project_dir: str | Path,
    narration: NarrationV1,
    voiceover: VoiceoverV1 | None = None,
    bgm_rel_path: str | None = None,
    bgm_duration_ms: int | None = None,
    pacing: str = "standard",
    strategy: str = "auto",
    preferences: PreferencesV1 | None = None,
    existing_timeline: TimelineV1 | None = None,
    source_video_path: str | Path | None = None,
    master_asset_id: str = "m1",
    style: Literal["anime", "photoreal", "other"] = "anime",
    series: SeriesV1 | None = None,
    based_on_ref: str | None = None,
) -> tuple[TimelineV1, list[AssetRequest]]:
    """Deterministic (<1s) timeline arranger for Mode A and Mode B."""
    del strategy
    proj = Path(project_dir)
    db_path = proj / "index" / "shots.sqlite"
    all_shots = load_shots(db_path)
    _avg_shot_ms, max_shot_ms = _resolve_pacing_bounds(pacing, series=series)

    locked_by_beat: dict[str, VideoClip] = {}
    if existing_timeline is not None:
        for clip in existing_timeline.tracks.V1:
            if clip.locked and clip.beat_id:
                locked_by_beat[clip.beat_id] = copy.deepcopy(clip)

    requests: list[AssetRequest] = []
    v1_clips: list[VideoClip] = []
    a1_clips: list[AudioClip] = []
    used_shot_ranges: set[tuple[int, int]] = set()

    is_mode_a = narration.mode == "condense_original" or (
        voiceover is not None and voiceover.mode == "condense_original"
    )

    if is_mode_a:
        vo_obj, clip_spans = prepare_original_voice_timeline(narration)
        if voiceover is None:
            voiceover = vo_obj

        cursor_ms = 0
        for idx, span in enumerate(clip_spans):
            beat_id = str(span["beat_id"])
            if beat_id in locked_by_beat:
                locked_clip = locked_by_beat[beat_id]
                v1_clips.append(locked_clip)
                a1_clips.append(
                    AudioClip(
                        clip_id=f"a{idx + 1:02d}",
                        src=MediaRangeSrc(
                            asset_id=locked_clip.src.asset_id,
                            in_ms=locked_clip.src.in_ms,
                            out_ms=locked_clip.src.out_ms,
                        ),
                        at_ms=cursor_ms,
                        gain_db=0.0,
                    )
                )
                cursor_ms += max(1, locked_clip.src.out_ms - locked_clip.src.in_ms)
                continue

            aid = str(span["asset_id"])
            in_ms = int(span["in_ms"])
            out_ms = int(span["out_ms"]) + int(span.get("hold_after_ms", 0))
            crop_shots = _build_crop_shots_for_span(
                asset_id=aid,
                in_ms=in_ms,
                out_ms=out_ms,
                all_shots=all_shots,
                default_crop={"layout": "fill", "cx": 0.5, "cy": 0.5, "zoom": 1.0},
                max_shot_ms=max_shot_ms,
            )
            primary_layout = crop_shots[0].layout or "fill"
            primary_fit_zoom = crop_shots[0].fit_zoom
            if any(cs.layout == "fit_blur" for cs in crop_shots):
                primary_layout = "fit_blur"
                primary_fit_zoom = next(
                    (cs.fit_zoom for cs in crop_shots if cs.fit_zoom is not None), 2.0
                )

            cands = search_shots(
                db_path,
                query=str(span.get("picture_hint") or ""),
                preferences=preferences,
                role=span.get("role"),
                script_items=span.get("script_items") or None,
                target_duration_ms=out_ms - in_ms,
                k=5,
            )

            v1_clips.append(
                VideoClip(
                    clip_id=f"v{idx + 1:02d}",
                    beat_id=beat_id,
                    covers=list(span["line_ids"]),
                    src=MediaRangeSrc(asset_id=aid, in_ms=in_ms, out_ms=out_ms),
                    layout=primary_layout,  # type: ignore[arg-type]
                    fit_zoom=primary_fit_zoom,
                    crop=CropSpec(mode="shots", shots=crop_shots),
                    candidates=cands,
                    fx=VideoFx(sub_blur="auto"),
                    locked=bool(span.get("locked", False)),
                    by="ai",
                    reason="依模式 A 原片精華片段直接對位原片畫面與原音軌",
                )
            )
            a1_clips.append(
                AudioClip(
                    clip_id=f"a{idx + 1:02d}",
                    src=MediaRangeSrc(asset_id=aid, in_ms=in_ms, out_ms=out_ms),
                    at_ms=cursor_ms,
                    gain_db=0.0,
                )
            )
            cursor_ms += max(1, out_ms - in_ms)

        total_ms = sum(c.src.out_ms - c.src.in_ms for c in v1_clips)
        based_on = {"narration": based_on_ref or "narration/v1"}
    else:
        if voiceover is None:
            raise ValueError("Mode B (rewrite_narration) requires voiceover alignment")

        aligned_map = {ln.line_id: ln for ln in voiceover.alignment.lines}
        timeline_cursor_ms = 0
        total_vo_ms = (
            int(voiceover.audio.duration_ms)
            if voiceover.audio is not None
            else max((ln.end_ms for ln in voiceover.alignment.lines), default=1000)
        )

        for b_idx, beat in enumerate(narration.beats):
            if beat.beat_id in locked_by_beat:
                locked_clip = locked_by_beat[beat.beat_id]
                v1_clips.append(locked_clip)
                timeline_cursor_ms += locked_clip.src.out_ms - locked_clip.src.in_ms
                continue

            line_ids = [ln.line_id for ln in beat.lines]
            beat_aligned = [aligned_map[lid] for lid in line_ids if lid in aligned_map]
            is_last_beat = b_idx == len(narration.beats) - 1

            if b_idx + 1 < len(narration.beats):
                next_ids = [ln.line_id for ln in narration.beats[b_idx + 1].lines]
                next_aligned = [aligned_map[lid] for lid in next_ids if lid in aligned_map]
                next_start = next_aligned[0].start_ms if next_aligned else None
            else:
                next_start = None

            if next_start is not None and next_start > timeline_cursor_ms:
                target_end_ms = next_start
            elif is_last_beat:
                last_end = max(
                    [a.end_ms for a in beat_aligned] + [total_vo_ms, timeline_cursor_ms + 1000]
                )
                target_end_ms = last_end + int(beat.hold_ms or 0)
            else:
                last_end = max([a.end_ms for a in beat_aligned] + [timeline_cursor_ms + 1500])
                target_end_ms = last_end

            dur_ms = max(500, target_end_ms - timeline_cursor_ms)
            query = " ".join(
                part for part in [beat.picture_hint or "", *(ln.text for ln in beat.lines)] if part
            )
            cands = search_shots(
                db_path,
                query=query,
                preferences=preferences,
                role=beat.role,
                script_items=beat.script_items,
                target_duration_ms=dur_ms,
                k=5,
            )

            best = next(
                (c for c in cands if (c.in_ms, c.out_ms) not in used_shot_ranges),
                cands[0] if cands else None,
            )
            if best is not None and best.in_ms < 1000:
                alt = next(
                    (
                        c
                        for c in cands
                        if c.in_ms >= 1000
                        and (c.in_ms, c.out_ms) not in used_shot_ranges
                        and c.score >= best.score - 0.15
                    ),
                    None,
                )
                if alt is not None:
                    best = alt
            is_missing = best is None or best.score < MISSING_SHOT_THRESHOLD

            if is_missing:
                req_id = f"req_{beat.beat_id}"
                neighbors = [(sh["start_ms"] + sh["end_ms"]) // 2 for sh in all_shots[:3]] or [
                    1500,
                    4500,
                ]
                req = generate_missing_shot_pack(
                    project_dir=proj,
                    request_id=req_id,
                    beat=beat,
                    duration_ms=dur_ms,
                    source_video_path=source_video_path,
                    neighbor_timestamps_ms=neighbors,
                    style=style,
                )
                requests.append(req)
                src_in = 0
                src_out = dur_ms
                aid = master_asset_id
                reason = (
                    f"missing_shot:{req_id}:原片無對應畫面"
                    f"（最佳分數低於 {MISSING_SHOT_THRESHOLD}），已備妥補鏡截圖與提示詞"
                )
            else:
                assert best is not None
                used_shot_ranges.add((best.in_ms, best.out_ms))
                aid = best.asset_id
                src_in = (
                    1000 if (best.in_ms < 1000 and best.out_ms - 1000 >= dur_ms) else best.in_ms
                )
                src_out = src_in + dur_ms
                reason = best.reason or "依口白句界與鏡頭語意自動匹配"

            crop_shots = _build_crop_shots_for_span(
                asset_id=aid,
                in_ms=src_in,
                out_ms=src_out,
                all_shots=all_shots,
                default_crop={"layout": "fill", "cx": 0.5, "cy": 0.5, "zoom": 1.0},
                max_shot_ms=max_shot_ms,
            )
            primary_layout = crop_shots[0].layout or "fill"
            primary_fit_zoom = crop_shots[0].fit_zoom
            if any(cs.layout == "fit_blur" for cs in crop_shots):
                primary_layout = "fit_blur"
                primary_fit_zoom = next(
                    (cs.fit_zoom for cs in crop_shots if cs.fit_zoom is not None), 2.0
                )

            v1_clips.append(
                VideoClip(
                    clip_id=f"v{b_idx + 1:02d}",
                    beat_id=beat.beat_id,
                    covers=line_ids,
                    src=MediaRangeSrc(asset_id=aid, in_ms=src_in, out_ms=src_out),
                    layout=primary_layout,  # type: ignore[arg-type]
                    fit_zoom=primary_fit_zoom,
                    crop=CropSpec(mode="shots", shots=crop_shots),
                    candidates=cands,
                    fx=VideoFx(sub_blur="auto"),
                    locked=beat.locked,
                    by="ai",
                    reason=reason,
                )
            )
            timeline_cursor_ms = target_end_ms

        total_ms = max(1, timeline_cursor_ms)
        a1_clips.append(
            AudioClip(
                clip_id="a01",
                src=VoiceoverAudioRef(kind="voiceover", ref=based_on_ref or "voiceover/v1"),
                at_ms=0,
            )
        )
        based_on = {"voiceover": based_on_ref or "voiceover/v1"}

    a2_clips: list[AudioClip] = []
    if bgm_rel_path:
        bgm_dur = min(total_ms, int(bgm_duration_ms)) if bgm_duration_ms else total_ms
        a2_clips.append(
            AudioClip(
                clip_id="m01",
                src=RootRef(root="project", path=bgm_rel_path.replace("\\", "/")),
                at_ms=0,
                gain_db=-12.0 if series is None else float(series.audio.bgm_duck_db),
                duck_under="A1",
                fade_in_ms=0,
                fade_out_ms=min(1500, max(0, bgm_dur // 3)),
            )
        )

    v2_existing = copy.deepcopy(existing_timeline.tracks.V2) if existing_timeline else []
    fmt = series.canvas if series is not None else CanvasFormat(width=1080, height=1920, fps=30)
    tl = TimelineV1(
        schema="timeline.v1",
        version=(existing_timeline.version + 1) if existing_timeline else 1,
        based_on=based_on,
        format=fmt,
        tracks=TimelineTracks(
            V1=v1_clips,
            V2=v2_existing,
            A1=a1_clips,
            A2=a2_clips,
            A3=[],
            T=[
                CaptionTrackRef(
                    **{
                        "from": based_on.get("voiceover")
                        or based_on.get("narration")
                        or "voiceover/v1",
                        "style": "series",
                    }
                )
            ],
        ),
        links=[],
        ui=TimelineUiState(selected=[v1_clips[0].clip_id] if v1_clips else [], playhead_ms=0),
    )
    return tl, requests


def set_pacing(
    timeline: TimelineV1,
    pacing: Literal["fast", "standard", "relaxed"],
    project_dir: str | Path | None = None,
    series: SeriesV1 | None = None,
) -> TimelineV1:
    """Re-subdivide unlocked V1 clips to match target pacing while preserving locked clips."""
    updated = copy.deepcopy(timeline)
    _avg_ms, max_shot_ms = _resolve_pacing_bounds(pacing, series=series)
    all_shots = (
        load_shots(Path(project_dir) / "index" / "shots.sqlite") if project_dir is not None else []
    )

    for clip in updated.tracks.V1:
        if clip.locked:
            continue
        new_shots = _build_crop_shots_for_span(
            asset_id=clip.src.asset_id,
            in_ms=clip.src.in_ms,
            out_ms=clip.src.out_ms,
            all_shots=all_shots,
            default_crop={
                "layout": clip.layout,
                "cx": 0.5,
                "cy": 0.5,
                "zoom": 1.0,
                "fit_zoom": clip.fit_zoom,
            },
            max_shot_ms=max_shot_ms,
        )
        clip.crop = CropSpec(mode="shots", shots=new_shots)

    updated.version += 1
    return updated
