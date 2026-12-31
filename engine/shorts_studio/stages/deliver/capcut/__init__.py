"""CapCut Free Edition (6.0-10.0) zero-VIP draft exporter (P1-12)."""

from __future__ import annotations

import copy
import hashlib
import json
import re
import shutil
import time
import uuid
from pathlib import Path
from typing import Any

from shorts_studio.core.schemas import (
    MediaRangeSrc,
    NarrationV1,
    RootRef,
    SeriesV1,
    TimelineV1,
    VoiceoverAudioRef,
    VoiceoverV1,
)
from shorts_studio.media._proc import probe_media
from shorts_studio.vendor.autosub.adapter import get_app_root

FILL_SCALE_16_9_IN_9_16 = (16.0 / 9.0) ** 2  # ~3.1604938
DEFAULT_FIT_BLUR_SCALE = 2.0
FIT_BLUR_SCALE_MIN = 1.6
FIT_BLUR_SCALE_MAX = 2.4


def _new_uuid() -> str:
    return str(uuid.uuid4()).upper()


def _new_lower_uuid() -> str:
    return str(uuid.uuid4()).lower()


def _new_hex32(seed: str) -> str:
    return hashlib.md5(seed.encode("utf-8")).hexdigest()


def _ms_to_frames(ms: float, fps: int = 30) -> int:
    return max(0, int(round(ms * fps / 1000.0)))


def _frame_to_us(frame: int, fps: int = 30) -> int:
    return (frame * 1_000_000) // fps


def _db_to_linear(db: float) -> float:
    return float(10.0 ** (db / 20.0))


def _clamp_fit_blur_scale(raw_scale: float | None) -> float:
    val = DEFAULT_FIT_BLUR_SCALE if raw_scale is None else float(raw_scale)
    return max(FIT_BLUR_SCALE_MIN, min(FIT_BLUR_SCALE_MAX, val))


def _compute_fill_transform(
    cx: float = 0.5,
    cy: float = 0.5,
    zoom: float = 1.0,
    src_w: int = 1920,
    src_h: int = 1080,
    canvas_w: int = 1080,
    canvas_h: int = 1920,
) -> tuple[float, float, float]:
    zoom = max(1.0, float(zoom))
    scale = ((src_w / src_h) / (canvas_w / canvas_h)) * zoom
    half_w = min(0.5, 0.5 / scale)
    half_h = min(0.5, 0.5 / zoom)
    cx_clamped = max(half_w, min(1.0 - half_w, float(cx)))
    cy_clamped = max(half_h, min(1.0 - half_h, float(cy)))
    tx = -2.0 * scale * (cx_clamped - 0.5)
    ty = 2.0 * zoom * (cy_clamped - 0.5)
    return scale, tx, ty


def _default_sub_blur_mask_config(
    layout: str,
    fit_scale: float = DEFAULT_FIT_BLUR_SCALE,
    blur_box: dict[str, float] | None = None,
) -> dict[str, Any]:
    if layout == "fit_blur":
        ratio = fit_scale / FILL_SCALE_16_9_IN_9_16
        center_y = round(-0.78 * ratio, 4)
        height = 0.14
    else:
        center_y = -0.78
        height = 0.18
        if blur_box and "y" in blur_box and "h" in blur_box:
            # Map normalized [0..1] top-down box to CapCut [-1..+1] bottom-negative centerY
            mid_y = float(blur_box["y"]) + float(blur_box["h"]) * 0.5
            center_y = round(max(-0.92, min(-0.55, 1.0 - 2.0 * mid_y)), 4)
            height = round(max(0.10, min(0.28, float(blur_box["h"]) * 1.35)), 4)

    return {
        "width": 0.5,
        "height": height,
        "centerX": 0.0,
        "centerY": center_y,
        "rotation": 0.0,
        "feather": 0.2,
        "expansion": 0.0,
        "roundCorner": 0.0,
        "invert": False,
        "aspectRatio": 1.0,
    }


def resolve_capcut_template_dir(template_dir: str | Path | None = None) -> Path:
    """Resolve templates/capcut/cc-9.9 across dev repo and portable bundle."""
    if template_dir is not None:
        p = Path(template_dir)
        if p.is_dir():
            return p
    app_root = get_app_root()
    for cand in (
        app_root / "templates" / "capcut" / "cc-9.9",
        Path(__file__).resolve().parents[4] / "templates" / "capcut" / "cc-9.9",
    ):
        if cand.is_dir():
            return cand
    raise FileNotFoundError("CapCut template directory templates/capcut/cc-9.9 not found")


def next_versioned_draft_dir(out_root: str | Path, title: str) -> Path:
    """Return non-existing <out_root>/<title>-ShortsStudio-v<N> directory path."""
    root = Path(out_root)
    root.mkdir(parents=True, exist_ok=True)
    safe_title = re.sub(r'[<>:"/\\|?*]+', "_", title.strip()) or "ShortsStudio"
    prefix = f"{safe_title}-ShortsStudio-v"
    max_v = 0
    for item in root.iterdir():
        if item.is_dir() and item.name.startswith(prefix):
            suffix = item.name[len(prefix) :]
            if suffix.isdigit():
                max_v = max(max_v, int(suffix))
    return root / f"{prefix}{max_v + 1}"


def export_capcut_draft(
    timeline: TimelineV1,
    narration: NarrationV1,
    voiceover: VoiceoverV1 | None,
    project_dir: str | Path,
    media_paths: dict[str, Path],
    out_root: str | Path | None = None,
    title: str = "ShortsStudio",
    logo_path: str | Path | None = None,
    include_logo: bool = True,
    series: SeriesV1 | None = None,
    template_dir: str | Path | None = None,
    embed_media: bool = False,
    capcut_root_hint: str | None = None,
) -> Path:
    """Export TimelineV1 to a CapCut Free Edition (6.0-10.0) compliant draft folder."""
    tpl_dir = resolve_capcut_template_dir(template_dir)
    proj = Path(project_dir)
    target_root = Path(out_root) if out_root is not None else (proj / "exports")
    out_dir = next_versioned_draft_dir(target_root, title)
    out_dir.mkdir(parents=True, exist_ok=True)
    resolved_out = out_dir.resolve()

    snippets = json.loads((tpl_dir / "snippets.json").read_text(encoding="utf-8"))
    dc = json.loads((tpl_dir / "draft_content.json").read_text(encoding="utf-8"))
    dm = json.loads((tpl_dir / "draft_meta_info.json").read_text(encoding="utf-8"))
    tl_proj = json.loads((tpl_dir / "Timelines_project.json").read_text(encoding="utf-8"))
    tl_layout = json.loads((tpl_dir / "timeline_layout.json").read_text(encoding="utf-8"))
    draft_settings_tpl = (tpl_dir / "draft_settings.ini").read_text(encoding="utf-8")

    fps = int(round(float(timeline.format.fps or 30.0)))
    canvas_w = int(timeline.format.width or 1080)
    canvas_h = int(timeline.format.height or 1920)
    placeholder = str(snippets["draft_path_placeholder"])

    draft_id = _new_uuid()
    timeline_id = _new_uuid()
    tl_proj_id = _new_uuid()
    now_sec = int(time.time())
    now_us = now_sec * 1_000_000

    media_embed_dir = out_dir / "Resources" / "media"
    embedded_map: dict[str, str] = {}
    probe_cache: dict[str, dict[str, Any]] = {}

    def _probe(path: Path) -> dict[str, Any]:
        key = str(path.resolve())
        if key not in probe_cache:
            try:
                probe_cache[key] = probe_media(path)
            except Exception:
                probe_cache[key] = {"width": 1920, "height": 1080, "duration_ms": 180000}
        return probe_cache[key]

    def _resolve_media_ref(src_path: Path) -> str:
        if not embed_media:
            return src_path.resolve().as_posix()
        if not src_path.is_file():
            return src_path.as_posix()
        key = str(src_path.resolve())
        if key not in embedded_map:
            media_embed_dir.mkdir(parents=True, exist_ok=True)
            dst = media_embed_dir / src_path.name
            if not dst.exists():
                shutil.copy2(src_path, dst)
            embedded_map[key] = f"{placeholder}/Resources/media/{src_path.name}"
        return embedded_map[key]

    dc["id"] = timeline_id
    dc["fps"] = float(fps)
    dc["create_time"] = now_us
    dc["update_time"] = now_us
    dc["canvas_config"] = {
        "ratio": "9:16" if (canvas_w == 1080 and canvas_h == 1920) else "custom",
        "width": canvas_w,
        "height": canvas_h,
        "background": None,
    }

    mats = dc["materials"]
    meta_mats_type0: list[dict[str, Any]] = []
    seen_meta_paths: set[str] = set()
    total_size_bytes = 0

    def register_meta_material(
        path_str: str,
        name: str,
        metetype: str,
        duration_us: int,
        width: int = 0,
        height: int = 0,
        local_src: Path | None = None,
    ) -> None:
        nonlocal total_size_bytes
        if path_str in seen_meta_paths:
            return
        seen_meta_paths.add(path_str)
        item = copy.deepcopy(snippets["meta_material_item"])
        item["id"] = _new_lower_uuid()
        item["create_time"] = now_sec
        item["import_time"] = now_sec
        item["import_time_ms"] = now_us
        item["duration"] = duration_us
        item["extra_info"] = name
        item["file_Path"] = path_str
        item["metetype"] = metetype
        item["width"] = width
        item["height"] = height
        item["roughcut_time_range"] = {"duration": duration_us, "start": 0}
        meta_mats_type0.append(item)
        if local_src and local_src.is_file():
            try:
                total_size_bytes += local_src.stat().st_size
            except OSError:
                pass

    def make_blur_effect(blur_value: float = 0.5) -> dict[str, Any]:
        ve = copy.deepcopy(snippets["blur_video_effect"])
        ve["id"] = _new_uuid()
        ve["enable_mask"] = False
        if ve.get("adjust_params"):
            ve["adjust_params"][0]["value"] = float(blur_value)
        return ve

    def make_video_bundle(
        src_path: Path,
        duration_us: int,
        width: int,
        height: int,
        mat_type: str = "video",
        blur_value: float = 0.5,
        add_blur_effect: bool = False,
        add_blur_mask: bool = False,
        mask_cfg: dict[str, Any] | None = None,
    ) -> tuple[str, list[str]]:
        resolved = _resolve_media_ref(src_path)
        name = src_path.name
        register_meta_material(
            resolved,
            name,
            "photo" if mat_type == "photo" else "video",
            duration_us,
            width,
            height,
            local_src=src_path,
        )
        vm = copy.deepcopy(snippets["video_material"])
        vm["id"] = _new_uuid()
        vm["unique_id"] = _new_hex32(f"{vm['id']}:{name}")
        vm["type"] = mat_type
        vm["path"] = resolved
        vm["material_name"] = name
        vm["duration"] = duration_us
        vm["width"] = width
        vm["height"] = height
        vm["has_audio"] = mat_type == "video"
        mats["videos"].append(vm)

        spd = copy.deepcopy(snippets["speed"])
        spd["id"] = _new_uuid()
        mats["speeds"].append(spd)

        phi = copy.deepcopy(snippets["placeholder_info"])
        phi["id"] = _new_uuid()
        mats["placeholder_infos"].append(phi)

        cv = copy.deepcopy(snippets["canvas_color"])
        cv["id"] = _new_uuid()
        mats["canvases"].append(cv)

        anim = copy.deepcopy(snippets["material_animation"])
        anim["id"] = _new_uuid()
        mats["material_animations"].append(anim)

        scm = copy.deepcopy(snippets["sound_channel_mapping"])
        scm["id"] = _new_uuid()
        mats["sound_channel_mappings"].append(scm)

        mc = copy.deepcopy(snippets["material_color"])
        mc["id"] = _new_uuid()
        mats["material_colors"].append(mc)

        vs = copy.deepcopy(snippets["vocal_separation"])
        vs["id"] = _new_uuid()
        mats["vocal_separations"].append(vs)

        refs = [spd["id"], phi["id"], cv["id"], anim["id"], scm["id"], mc["id"], vs["id"]]
        if add_blur_effect or add_blur_mask:
            ve = make_blur_effect(blur_value=blur_value)
            mats["video_effects"].append(ve)
            refs.append(ve["id"])

        if add_blur_mask:
            cm = copy.deepcopy(snippets["mirror_mask"])
            cm["id"] = _new_uuid()
            cm["constant_material_id"] = _new_uuid()
            if mask_cfg:
                cm["config"].update(mask_cfg)
            mats["common_mask"].append(cm)
            refs.append(cm["id"])

        return vm["id"], refs

    default_fit_scale = (
        float(series.layout_defaults.fit_blur_scale)
        if series is not None
        else DEFAULT_FIT_BLUR_SCALE
    )
    bg_blur_val = float(series.layout_defaults.bg_blur_value) if series is not None else 0.5
    sub_blur_val = float(series.layout_defaults.sub_blur_value) if series is not None else 0.5

    v1_track = copy.deepcopy(snippets["video_track"])
    v1_track["id"] = _new_uuid()
    fit_blur_fg_track = copy.deepcopy(snippets["video_track"])
    fit_blur_fg_track["id"] = _new_uuid()
    fit_blur_fg_track["flag"] = 2
    blur_track = copy.deepcopy(snippets["video_track"])
    blur_track["id"] = _new_uuid()
    blur_track["flag"] = 2

    cur_frame = 0
    for clip in timeline.tracks.V1:
        src_path = media_paths.get(clip.src.asset_id)
        if src_path is None:
            raise FileNotFoundError(f"Missing media path for asset_id={clip.src.asset_id!r}")
        pmeta = _probe(src_path)
        src_w = int(pmeta.get("width") or 1920)
        src_h = int(pmeta.get("height") or 1080)
        src_dur_frames = _ms_to_frames(float(pmeta.get("duration_ms") or clip.src.out_ms), fps)
        src_dur_us = _frame_to_us(src_dur_frames, fps)

        if clip.crop.mode == "shots" and clip.crop.shots:
            shot_items = [
                {
                    "in_ms": sh.in_ms,
                    "out_ms": sh.out_ms,
                    "layout": sh.layout or clip.layout,
                    "cx": sh.cx,
                    "cy": sh.cy,
                    "zoom": sh.zoom,
                    "fit_zoom": sh.fit_zoom if sh.fit_zoom is not None else clip.fit_zoom,
                }
                for sh in clip.crop.shots
            ]
        else:
            shot_items = [
                {
                    "in_ms": clip.src.in_ms,
                    "out_ms": clip.src.out_ms,
                    "layout": clip.layout,
                    "cx": clip.crop.cx if clip.crop.cx is not None else 0.5,
                    "cy": clip.crop.cy if clip.crop.cy is not None else 0.5,
                    "zoom": clip.crop.zoom if clip.crop.zoom is not None else 1.0,
                    "fit_zoom": clip.fit_zoom,
                }
            ]

        blur_box_dict = (
            {"y": clip.fx.blur_box.y, "h": clip.fx.blur_box.h}
            if clip.fx.blur_box is not None
            else None
        )

        for sh in shot_items:
            in_f = _ms_to_frames(float(sh["in_ms"]), fps)
            out_f = _ms_to_frames(float(sh["out_ms"]), fps)
            dur_f = max(1, out_f - in_f)

            src_start_us = _frame_to_us(in_f, fps)
            tgt_start_us = _frame_to_us(cur_frame, fps)
            dur_us = _frame_to_us(cur_frame + dur_f, fps) - tgt_start_us
            cur_frame += dur_f

            layout = str(sh["layout"])
            fit_scale = _clamp_fit_blur_scale(
                sh["fit_zoom"] if sh["fit_zoom"] is not None else default_fit_scale
            )

            if layout == "fit_blur":
                bg_scale, bg_tx, bg_ty = _compute_fill_transform(
                    cx=0.5,
                    cy=0.5,
                    zoom=1.0,
                    src_w=src_w,
                    src_h=src_h,
                    canvas_w=canvas_w,
                    canvas_h=canvas_h,
                )
                bg_mat_id, bg_refs = make_video_bundle(
                    src_path=src_path,
                    duration_us=max(src_dur_us, src_start_us + dur_us),
                    width=src_w,
                    height=src_h,
                    mat_type="video",
                    blur_value=bg_blur_val,
                    add_blur_effect=True,
                    add_blur_mask=False,
                )
                bg_seg = copy.deepcopy(snippets["video_segment"])
                bg_seg["id"] = _new_uuid()
                bg_seg["material_id"] = bg_mat_id
                bg_seg["extra_material_refs"] = bg_refs
                bg_seg["source_timerange"] = {"start": src_start_us, "duration": dur_us}
                bg_seg["target_timerange"] = {"start": tgt_start_us, "duration": dur_us}
                bg_seg["volume"] = 0.0
                bg_seg["clip"]["scale"] = {"x": bg_scale, "y": bg_scale}
                bg_seg["clip"]["transform"] = {"x": bg_tx, "y": bg_ty}
                bg_seg["render_index"] = 0
                bg_seg["track_render_index"] = 0
                v1_track["segments"].append(bg_seg)

                fg_mat_id, fg_refs = make_video_bundle(
                    src_path=src_path,
                    duration_us=max(src_dur_us, src_start_us + dur_us),
                    width=src_w,
                    height=src_h,
                    mat_type="video",
                    add_blur_effect=False,
                    add_blur_mask=False,
                )
                fg_seg = copy.deepcopy(snippets["video_segment"])
                fg_seg["id"] = _new_uuid()
                fg_seg["material_id"] = fg_mat_id
                fg_seg["extra_material_refs"] = fg_refs
                fg_seg["source_timerange"] = {"start": src_start_us, "duration": dur_us}
                fg_seg["target_timerange"] = {"start": tgt_start_us, "duration": dur_us}
                fg_seg["volume"] = 0.0
                fg_seg["clip"]["scale"] = {"x": fit_scale, "y": fit_scale}
                fg_seg["clip"]["transform"] = {"x": 0.0, "y": 0.0}
                fit_blur_fg_track["segments"].append(fg_seg)

                overlay_scale, overlay_tx, overlay_ty = fit_scale, 0.0, 0.0
            else:
                scale, tx, ty = _compute_fill_transform(
                    cx=float(sh["cx"]),
                    cy=float(sh["cy"]),
                    zoom=float(sh["zoom"]),
                    src_w=src_w,
                    src_h=src_h,
                    canvas_w=canvas_w,
                    canvas_h=canvas_h,
                )
                mat_id, refs = make_video_bundle(
                    src_path=src_path,
                    duration_us=max(src_dur_us, src_start_us + dur_us),
                    width=src_w,
                    height=src_h,
                    mat_type="video",
                    add_blur_effect=False,
                    add_blur_mask=False,
                )
                seg = copy.deepcopy(snippets["video_segment"])
                seg["id"] = _new_uuid()
                seg["material_id"] = mat_id
                seg["extra_material_refs"] = refs
                seg["source_timerange"] = {"start": src_start_us, "duration": dur_us}
                seg["target_timerange"] = {"start": tgt_start_us, "duration": dur_us}
                seg["volume"] = 0.0
                seg["clip"]["scale"] = {"x": scale, "y": scale}
                seg["clip"]["transform"] = {"x": tx, "y": ty}
                seg["render_index"] = 0
                seg["track_render_index"] = 0
                v1_track["segments"].append(seg)

                overlay_scale, overlay_tx, overlay_ty = scale, tx, ty

            if clip.fx.sub_blur != "off":
                mask_cfg = _default_sub_blur_mask_config(
                    layout=layout, fit_scale=fit_scale, blur_box=blur_box_dict
                )
                b_mat_id, b_refs = make_video_bundle(
                    src_path=src_path,
                    duration_us=max(src_dur_us, src_start_us + dur_us),
                    width=src_w,
                    height=src_h,
                    mat_type="video",
                    blur_value=sub_blur_val,
                    add_blur_mask=True,
                    mask_cfg=mask_cfg,
                )
                bseg = copy.deepcopy(snippets["video_segment"])
                bseg["id"] = _new_uuid()
                bseg["material_id"] = b_mat_id
                bseg["extra_material_refs"] = b_refs
                bseg["source_timerange"] = {"start": src_start_us, "duration": dur_us}
                bseg["target_timerange"] = {"start": tgt_start_us, "duration": dur_us}
                bseg["volume"] = 0.0
                bseg["clip"]["scale"] = {"x": overlay_scale, "y": overlay_scale}
                bseg["clip"]["transform"] = {"x": overlay_tx, "y": overlay_ty}
                blur_track["segments"].append(bseg)

    total_frames = max(1, cur_frame)
    total_us = _frame_to_us(total_frames, fps)
    dc["duration"] = total_us

    # Exact video track ordering: tracks[0], fit_blur_fg, sub_blur_overlay
    tracks: list[dict[str, Any]] = [v1_track]
    if fit_blur_fg_track["segments"]:
        fg_idx = len(tracks)
        for seg in fit_blur_fg_track["segments"]:
            seg["render_index"] = fg_idx
            seg["track_render_index"] = fg_idx
        tracks.append(fit_blur_fg_track)
    if blur_track["segments"]:
        b_idx = len(tracks)
        for seg in blur_track["segments"]:
            seg["render_index"] = b_idx
            seg["track_render_index"] = b_idx
        tracks.append(blur_track)

    # V2 external overlays (e.g. AI-generated 9:16 videos or stills)
    if timeline.tracks.V2:
        v2_idx = len(tracks)
        v2_track = copy.deepcopy(snippets["video_track"])
        v2_track["id"] = _new_uuid()
        v2_track["flag"] = 2
        for v2_clip in timeline.tracks.V2:
            v2_src = media_paths.get(v2_clip.src.asset_id)
            if v2_src is None or not v2_src.is_file():
                continue
            is_still = v2_src.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
            pmeta = _probe(v2_src) if not is_still else {"width": 1080, "height": 1920}
            in_f = _ms_to_frames(float(v2_clip.src.in_ms), fps)
            out_f = _ms_to_frames(float(v2_clip.src.out_ms), fps)
            at_f = _ms_to_frames(float(v2_clip.at_ms or 0), fps)
            dur_f = max(1, out_f - in_f)
            src_start_us = _frame_to_us(in_f, fps)
            tgt_start_us = _frame_to_us(at_f, fps)
            dur_us = _frame_to_us(at_f + dur_f, fps) - tgt_start_us
            mat_id, refs = make_video_bundle(
                src_path=v2_src,
                duration_us=max(dur_us, src_start_us + dur_us),
                width=int(pmeta.get("width") or 1080),
                height=int(pmeta.get("height") or 1920),
                mat_type="photo" if is_still else "video",
            )
            seg = copy.deepcopy(snippets["video_segment"])
            seg["id"] = _new_uuid()
            seg["material_id"] = mat_id
            seg["extra_material_refs"] = refs
            seg["source_timerange"] = {"start": src_start_us, "duration": dur_us}
            seg["target_timerange"] = {"start": tgt_start_us, "duration": dur_us}
            seg["volume"] = 0.0
            seg["render_index"] = v2_idx
            seg["track_render_index"] = v2_idx
            v2_track["segments"].append(seg)
        if v2_track["segments"]:
            tracks.append(v2_track)

    # Subtitle track (T): use caption_text or text with voiceover Short-relative offsets
    if voiceover is not None and voiceover.alignment.lines:
        line_text_map = {
            ln.line_id: (ln.caption_text if ln.caption_text is not None else ln.text)
            for beat in narration.beats
            for ln in beat.lines
        }
        t_idx = len(tracks)
        text_track = copy.deepcopy(snippets["text_track"])
        text_track["id"] = _new_uuid()
        for al in voiceover.alignment.lines:
            txt_str = line_text_map.get(al.line_id, "").strip()
            if not txt_str:
                continue
            st_f = _ms_to_frames(float(al.start_ms), fps)
            ed_f = min(total_frames, _ms_to_frames(float(al.end_ms), fps))
            if ed_f <= st_f:
                continue
            st_us = _frame_to_us(st_f, fps)
            du_us = _frame_to_us(ed_f, fps) - st_us

            tmat = copy.deepcopy(snippets["text_material"])
            tmat["id"] = _new_uuid()
            content_obj = json.loads(tmat["content"])
            content_obj["text"] = txt_str
            if content_obj.get("styles"):
                content_obj["styles"][0]["range"] = [0, len(txt_str)]
            tmat["content"] = json.dumps(content_obj, ensure_ascii=False)
            mats["texts"].append(tmat)

            anim = copy.deepcopy(snippets["material_animation"])
            anim["id"] = _new_uuid()
            mats["material_animations"].append(anim)

            tseg = copy.deepcopy(snippets["text_segment"])
            tseg["id"] = _new_uuid()
            tseg["material_id"] = tmat["id"]
            tseg["extra_material_refs"] = [anim["id"]]
            tseg["target_timerange"] = {"start": st_us, "duration": du_us}
            tseg["render_index"] = 14000
            tseg["track_render_index"] = t_idx
            text_track["segments"].append(tseg)
        if text_track["segments"]:
            tracks.append(text_track)

    def _emit_audio_track(clips_list: list[Any], trim_to_draft: bool = True) -> None:
        if not clips_list:
            return
        a_idx = len(tracks)
        a_track = copy.deepcopy(snippets["audio_track"])
        a_track["id"] = _new_uuid()

        for aclip in clips_list:
            src_obj = aclip.src
            if isinstance(src_obj, VoiceoverAudioRef):
                if voiceover is None or voiceover.audio is None:
                    continue
                src_path = proj / voiceover.audio.path
                in_ms = 0
                out_ms = int(voiceover.audio.duration_ms)
            elif isinstance(src_obj, RootRef):
                src_path = (
                    proj / src_obj.path
                    if src_obj.root == "project"
                    else media_paths.get(src_obj.path, proj / src_obj.path)
                )
                pmeta = _probe(src_path)
                in_ms = 0
                out_ms = int(pmeta.get("duration_ms") or total_frames * 1000 // fps)
            elif isinstance(src_obj, MediaRangeSrc):
                src_path = media_paths.get(src_obj.asset_id)
                if src_path is None:
                    continue
                in_ms = int(src_obj.in_ms)
                out_ms = int(src_obj.out_ms)
            else:
                continue

            if not src_path.is_file():
                continue

            pmeta = _probe(src_path)
            src_dur_f = _ms_to_frames(float(pmeta.get("duration_ms") or out_ms), fps)
            src_dur_us = _frame_to_us(src_dur_f, fps)
            resolved = _resolve_media_ref(src_path)
            register_meta_material(
                resolved,
                src_path.name,
                "extract_music",
                src_dur_us,
                local_src=src_path,
            )

            in_f = _ms_to_frames(float(in_ms), fps)
            out_f = _ms_to_frames(float(out_ms), fps)
            at_f = _ms_to_frames(float(aclip.at_ms), fps)
            dur_f = max(1, out_f - in_f)
            if trim_to_draft or (at_f + dur_f > total_frames):
                dur_f = max(1, min(dur_f, total_frames - at_f))
            if at_f >= total_frames:
                continue

            src_start_us = _frame_to_us(in_f, fps)
            tgt_start_us = _frame_to_us(at_f, fps)
            dur_us = _frame_to_us(at_f + dur_f, fps) - tgt_start_us

            amat = copy.deepcopy(snippets["audio_material"])
            amat["id"] = _new_uuid()
            amat["unique_id"] = _new_hex32(f"{amat['id']}:{src_path.name}")
            amat["path"] = resolved
            amat["name"] = src_path.name
            amat["duration"] = src_dur_us
            mats["audios"].append(amat)

            spd = copy.deepcopy(snippets["speed"])
            spd["id"] = _new_uuid()
            mats["speeds"].append(spd)

            phi = copy.deepcopy(snippets["placeholder_info"])
            phi["id"] = _new_uuid()
            mats["placeholder_infos"].append(phi)

            scm = copy.deepcopy(snippets["sound_channel_mapping"])
            scm["id"] = _new_uuid()
            mats["sound_channel_mappings"].append(scm)

            vs = copy.deepcopy(snippets["vocal_separation"])
            vs["id"] = _new_uuid()
            mats["vocal_separations"].append(vs)

            refs = [spd["id"], phi["id"], scm["id"], vs["id"]]
            if aclip.fade_in_ms > 0 or aclip.fade_out_ms > 0:
                af = copy.deepcopy(snippets["audio_fade"])
                af["id"] = _new_uuid()
                af["fade_in_duration"] = int(round(aclip.fade_in_ms * 1000))
                af["fade_out_duration"] = int(round(aclip.fade_out_ms * 1000))
                mats["audio_fades"].append(af)
                refs.append(af["id"])

            aseg = copy.deepcopy(snippets["audio_segment"])
            aseg["id"] = _new_uuid()
            aseg["material_id"] = amat["id"]
            aseg["extra_material_refs"] = refs
            aseg["source_timerange"] = {"start": src_start_us, "duration": dur_us}
            aseg["target_timerange"] = {"start": tgt_start_us, "duration": dur_us}
            vol = _db_to_linear(float(aclip.gain_db or 0.0))
            aseg["volume"] = vol
            aseg["last_nonzero_volume"] = vol
            aseg["track_render_index"] = a_idx
            a_track["segments"].append(aseg)

        if a_track["segments"]:
            tracks.append(a_track)

    _emit_audio_track(timeline.tracks.A1, trim_to_draft=True)
    _emit_audio_track(timeline.tracks.A2, trim_to_draft=True)

    # Top-level independent toggleable logo track
    if include_logo and logo_path is not None and Path(logo_path).is_file():
        l_path = Path(logo_path)
        l_idx = len(tracks)
        logo_track = copy.deepcopy(snippets["video_track"])
        logo_track["id"] = _new_uuid()
        logo_track["flag"] = 2
        logo_track["attribute"] = 4

        l_mat_id, l_refs = make_video_bundle(
            src_path=l_path,
            duration_us=total_us,
            width=1920,
            height=1080,
            mat_type="photo",
        )
        lseg = copy.deepcopy(snippets["video_segment"])
        lseg["id"] = _new_uuid()
        lseg["material_id"] = l_mat_id
        lseg["extra_material_refs"] = l_refs
        lseg["source_timerange"] = {"start": 0, "duration": total_us}
        lseg["target_timerange"] = {"start": 0, "duration": total_us}
        l_scale = float(series.overlays.logo.capcut.scale) if series else 1.77
        l_tx = -0.77
        l_ty = 0.44
        lseg["clip"]["scale"] = {"x": l_scale, "y": l_scale}
        lseg["clip"]["transform"] = {"x": l_tx, "y": l_ty}
        lseg["render_index"] = l_idx
        lseg["track_render_index"] = l_idx
        lseg["track_attribute"] = 4
        logo_track["segments"].append(lseg)
        tracks.append(logo_track)

    dc["tracks"] = tracks

    if capcut_root_hint is not None:
        root_norm = capcut_root_hint.replace("\\", "/").rstrip("/")
        fold_norm = f"{root_norm}/{out_dir.name}"
    else:
        root_norm = resolved_out.parent.as_posix()
        fold_norm = resolved_out.as_posix()

    dm["draft_id"] = draft_id
    dm["draft_name"] = out_dir.name
    dm["draft_root_path"] = root_norm
    dm["draft_fold_path"] = fold_norm
    dm["tm_duration"] = total_us
    dm["tm_draft_create"] = now_us
    dm["tm_draft_modified"] = now_us
    dm["draft_timeline_materials_size_"] = total_size_bytes
    for group in dm["draft_materials"]:
        if group.get("type") == 0:
            group["value"] = meta_mats_type0

    tl_proj["id"] = tl_proj_id
    tl_proj["main_timeline_id"] = timeline_id
    tl_proj["create_time"] = now_us
    tl_proj["update_time"] = now_us
    tl_proj["timelines"] = [
        {
            "create_time": now_us,
            "id": timeline_id,
            "is_marked_delete": False,
            "name": "時間軸 01",
            "update_time": now_us,
        }
    ]
    tl_layout["dockItems"][0]["timelineIds"] = [timeline_id]

    dc_text = json.dumps(dc, ensure_ascii=False, separators=(",", ":"))
    (out_dir / "draft_content.json").write_text(dc_text, encoding="utf-8")
    (out_dir / "draft_content.json.bak").write_text(dc_text, encoding="utf-8")
    tl_sub = out_dir / "Timelines" / timeline_id
    tl_sub.mkdir(parents=True, exist_ok=True)
    (tl_sub / "draft_content.json").write_text(dc_text, encoding="utf-8")
    (out_dir / "Timelines" / "project.json").write_text(
        json.dumps(tl_proj, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )
    (out_dir / "draft_meta_info.json").write_text(
        json.dumps(dm, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )
    (out_dir / "timeline_layout.json").write_text(
        json.dumps(tl_layout, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )
    (out_dir / "draft_settings").write_text(
        draft_settings_tpl.replace("__NOW_SEC__", str(now_sec)), encoding="utf-8"
    )
    for companion in (
        "draft_virtual_store.json",
        "draft_biz_config.json",
        "performance_opt_info.json",
    ):
        shutil.copy2(tpl_dir / companion, out_dir / companion)

    for sub in (
        "adjust_mask",
        "common_attachment",
        "matting",
        "qr_upload",
        "smart_crop",
        "subdraft",
    ):
        (out_dir / sub).mkdir(exist_ok=True)

    return out_dir
