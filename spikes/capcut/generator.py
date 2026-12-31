"""Template-based CapCut Desktop 6.0-10.0 Free-Edition draft generator (P0-07c).

Reads the anonymized skeleton from `templates/capcut/cc-9.9/` and emits a
complete CapCut Free Edition (6.0-10.0) compliant draft directory with:
- Frame-aligned microsecond timestamps (`(n * 1_000_000) // fps`)
- Seamless adjacent tracks[0] (`flag: 0`) main track: `fill` segments with
  clamped `cx/cy/zoom`, and `fit_blur` full-bleed background (`scale >= 3.1605`
  + free basic blur `enable_mask: false`, NO `canvas_blur`)
- `fit_blur_fg` (`flag: 2`) immediately above `tracks[0]` holding centered
  half-zoom foreground (`scale ~= 2.0`, configurable `1.6..2.4`, NO `scale == 1.0`)
- `sub_blur_overlay` (`flag: 2`) above both `tracks[0]` and `fit_blur_fg`,
  holding duplicated video segment + free basic blur (`7399464929830423813`,
  `enable_mask: false`) + segment-level `common_mask` (`7374021024985125377`)
  matching `fill` vs `fit_blur` geometry
- A1 voiceover audio track and A2 BGM audio track auto-trimmed with fade-out
- T subtitle track styled per `Shorts-設定.txt`
- Independent top-level logo track (`flag: 2, attribute: 4`) spanning full duration
- Dynamic `draft_meta_info.json` `draft_root_path` / `draft_fold_path`
- Byte-identical root & `Timelines/<id>/draft_content.json` plus companion files
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import io
import json
import math
import shutil
import sys
import time
import uuid
from pathlib import Path
from typing import Any

if isinstance(sys.stdout, io.TextIOWrapper):
    sys.stdout.reconfigure(encoding="utf-8")
if isinstance(sys.stderr, io.TextIOWrapper):
    sys.stderr.reconfigure(encoding="utf-8")

FILL_SCALE_16_9_IN_9_16 = (16.0 / 9.0) ** 2  # 256 / 81 ~= 3.160493827
DEFAULT_FIT_BLUR_SCALE = 2.0
FIT_BLUR_SCALE_MIN = 1.6
FIT_BLUR_SCALE_MAX = 2.4


def new_uuid() -> str:
    return str(uuid.uuid4()).upper()


def new_lower_uuid() -> str:
    return str(uuid.uuid4()).lower()


def new_hex32(seed: str) -> str:
    return hashlib.md5(seed.encode("utf-8")).hexdigest()


def ms_to_frames(ms: float, fps: int = 30) -> int:
    return max(0, int(round(ms * fps / 1000.0)))


def frame_to_us(frame: int, fps: int = 30) -> int:
    """Exact integer microsecond position matching CapCut 30fps grid (33333/33333/33334)."""
    return (frame * 1_000_000) // fps


def db_to_linear(db: float) -> float:
    return float(10.0 ** (db / 20.0))


def compute_fill_transform(
    cx: float = 0.5,
    cy: float = 0.5,
    zoom: float = 1.0,
    src_w: int = 1920,
    src_h: int = 1080,
    canvas_w: int = 1080,
    canvas_h: int = 1920,
) -> tuple[float, float, float]:
    """Convert normalized crop center (cx, cy, zoom) into CapCut (scale, tx, ty).

    Assumes 16:9 video in 9:16 canvas (where CapCut scale=1.0 fits width).
    Clamps cx/cy so no black bars appear during `fill` mode.
    """
    zoom = max(1.0, float(zoom))
    src_ar = src_w / src_h
    canvas_ar = canvas_w / canvas_h
    base_fill = src_ar / canvas_ar
    scale = base_fill * zoom

    # Half-width of 9:16 window expressed in normalized master coordinates [0..1]
    half_w = min(0.5, 0.5 / scale)
    half_h = min(0.5, 0.5 / zoom)
    cx_clamped = max(half_w, min(1.0 - half_w, float(cx)))
    cy_clamped = max(half_h, min(1.0 - half_h, float(cy)))

    tx = -2.0 * scale * (cx_clamped - 0.5)
    ty = 2.0 * zoom * (cy_clamped - 0.5)
    return scale, tx, ty


def clamp_fit_blur_scale(raw_scale: float | None) -> float:
    """Clamp half-zoom scale for `fit_blur` foreground into [1.6, 2.4]."""
    val = DEFAULT_FIT_BLUR_SCALE if raw_scale is None else float(raw_scale)
    return max(FIT_BLUR_SCALE_MIN, min(FIT_BLUR_SCALE_MAX, val))


def default_sub_blur_mask_config(
    layout: str, fit_scale: float = DEFAULT_FIT_BLUR_SCALE
) -> dict[str, Any]:
    """Return `common_mask.config` matching foreground `fill` vs `fit_blur` geometry."""
    if layout == "fit_blur":
        ratio = fit_scale / FILL_SCALE_16_9_IN_9_16
        center_y = round(-0.78 * ratio, 4)
        height = 0.14
    else:
        center_y = -0.78
        height = 0.18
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


def format_media_path(raw: str) -> str:
    """Normalize local or UNC paths to CapCut forward-slash style."""
    if raw.startswith("##_draftpath_placeholder_"):
        return raw
    return raw.replace("\\", "/")


def generate_draft(
    spec: dict[str, Any],
    template_dir: Path,
    out_dir: Path,
    embed_media: bool = False,
    capcut_root_hint: str | None = None,
) -> Path:
    """Build a CapCut Free Edition (6.0-10.0) compliant draft directory from a JSON spec."""
    snippets = json.loads((template_dir / "snippets.json").read_text(encoding="utf-8"))
    dc = json.loads((template_dir / "draft_content.json").read_text(encoding="utf-8"))
    dm = json.loads((template_dir / "draft_meta_info.json").read_text(encoding="utf-8"))
    tl_proj = json.loads((template_dir / "Timelines_project.json").read_text(encoding="utf-8"))
    tl_layout = json.loads((template_dir / "timeline_layout.json").read_text(encoding="utf-8"))
    draft_settings_tpl = (template_dir / "draft_settings.ini").read_text(encoding="utf-8")

    draft_name = str(spec["draft_name"])
    fps = int(spec.get("fps", 30))
    canvas_w = int(spec.get("width", 1080))
    canvas_h = int(spec.get("height", 1920))
    placeholder = str(snippets["draft_path_placeholder"])

    draft_id = new_uuid()
    timeline_id = new_uuid()
    tl_proj_id = new_uuid()
    now_sec = int(time.time())
    now_us = now_sec * 1_000_000

    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    resolved_out = out_dir.resolve()
    media_embed_dir = out_dir / "Resources" / "media"
    embedded_map: dict[str, str] = {}

    def resolve_path(src_path: str) -> str:
        if not embed_media:
            return format_media_path(src_path)
        src_p = Path(src_path)
        if not src_p.is_file():
            return format_media_path(src_path)
        key = str(src_p.resolve())
        if key not in embedded_map:
            media_embed_dir.mkdir(parents=True, exist_ok=True)
            dst_name = src_p.name
            shutil.copy2(src_p, media_embed_dir / dst_name)
            embedded_map[key] = f"{placeholder}/Resources/media/{dst_name}"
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
        local_src: str | None = None,
    ) -> None:
        nonlocal total_size_bytes
        if path_str in seen_meta_paths:
            return
        seen_meta_paths.add(path_str)
        item = copy.deepcopy(snippets["meta_material_item"])
        item["id"] = new_lower_uuid()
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
        if local_src and not str(local_src).startswith("//"):
            try:
                p = Path(local_src)
                if p.is_file():
                    total_size_bytes += p.stat().st_size
            except OSError:
                pass

    def make_blur_effect(blur_value: float = 0.5) -> dict[str, Any]:
        ve = copy.deepcopy(snippets["blur_video_effect"])
        ve["id"] = new_uuid()
        # Free-edition hard rule: never enable effect-level VIP mask
        ve["enable_mask"] = False
        if ve.get("adjust_params"):
            ve["adjust_params"][0]["value"] = float(blur_value)
        return ve

    def make_video_bundle(
        src_path: str,
        duration_us: int,
        width: int,
        height: int,
        mat_type: str = "video",
        blur_value: float = 0.5,
        add_blur_effect: bool = False,
        add_blur_mask: bool = False,
        mask_cfg: dict[str, Any] | None = None,
    ) -> tuple[str, list[str]]:
        resolved = resolve_path(src_path)
        name = Path(src_path).name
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
        vm["id"] = new_uuid()
        vm["unique_id"] = new_hex32(f"{vm['id']}:{name}")
        vm["type"] = mat_type
        vm["path"] = resolved
        vm["material_name"] = name
        vm["duration"] = duration_us
        vm["width"] = width
        vm["height"] = height
        vm["has_audio"] = mat_type == "video"
        mats["videos"].append(vm)

        spd = copy.deepcopy(snippets["speed"])
        spd["id"] = new_uuid()
        mats["speeds"].append(spd)

        phi = copy.deepcopy(snippets["placeholder_info"])
        phi["id"] = new_uuid()
        mats["placeholder_infos"].append(phi)

        # Always use canvas_color (never canvas_blur) for Free Edition 6.0-10.0 parity
        cv = copy.deepcopy(snippets["canvas_color"])
        cv["id"] = new_uuid()
        mats["canvases"].append(cv)

        anim = copy.deepcopy(snippets["material_animation"])
        anim["id"] = new_uuid()
        mats["material_animations"].append(anim)

        scm = copy.deepcopy(snippets["sound_channel_mapping"])
        scm["id"] = new_uuid()
        mats["sound_channel_mappings"].append(scm)

        mc = copy.deepcopy(snippets["material_color"])
        mc["id"] = new_uuid()
        mats["material_colors"].append(mc)

        vs = copy.deepcopy(snippets["vocal_separation"])
        vs["id"] = new_uuid()
        mats["vocal_separations"].append(vs)

        refs = [spd["id"], phi["id"], cv["id"], anim["id"], scm["id"], mc["id"], vs["id"]]

        if add_blur_effect or add_blur_mask:
            ve = make_blur_effect(blur_value=blur_value)
            mats["video_effects"].append(ve)
            refs.append(ve["id"])

        if add_blur_mask:
            cm = copy.deepcopy(snippets["mirror_mask"])
            cm["id"] = new_uuid()
            cm["constant_material_id"] = new_uuid()
            if mask_cfg:
                cm["config"].update(mask_cfg)
            mats["common_mask"].append(cm)
            refs.append(cm["id"])

        return vm["id"], refs

    # Track 0: V1 main track (flag=0, 100% gapless)
    # Track 1 (when fit_blur used): fit_blur_fg (flag=2)
    # Track above both: sub_blur_overlay (flag=2)
    v1_track = copy.deepcopy(snippets["video_track"])
    v1_track["id"] = new_uuid()
    fit_blur_fg_track = copy.deepcopy(snippets["video_track"])
    fit_blur_fg_track["id"] = new_uuid()
    fit_blur_fg_track["flag"] = 2
    blur_track = copy.deepcopy(snippets["video_track"])
    blur_track["id"] = new_uuid()
    blur_track["flag"] = 2

    cur_frame = 0
    for clip in spec.get("video_clips", []):
        src_path = str(clip["path"])
        src_w = int(clip.get("src_width", 1920))
        src_h = int(clip.get("src_height", 1080))
        src_dur_frames = ms_to_frames(float(clip.get("src_duration_ms", clip["out_ms"])), fps)
        src_dur_us = frame_to_us(src_dur_frames, fps)

        in_f = ms_to_frames(float(clip["in_ms"]), fps)
        out_f = ms_to_frames(float(clip["out_ms"]), fps)
        dur_f = max(1, out_f - in_f)

        src_start_us = frame_to_us(in_f, fps)
        tgt_start_us = frame_to_us(cur_frame, fps)
        dur_us = frame_to_us(cur_frame + dur_f, fps) - tgt_start_us
        cur_frame += dur_f

        layout = str(clip.get("layout", "fill"))
        fit_scale = clamp_fit_blur_scale(clip.get("fit_scale", clip.get("fit_zoom")))

        if layout == "fit_blur":
            # Bottom full-bleed background on tracks[0] with free basic blur
            bg_scale, bg_tx, bg_ty = compute_fill_transform(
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
                blur_value=float(clip.get("bg_blur", 0.5)),
                add_blur_effect=True,
                add_blur_mask=False,
            )
            bg_seg = copy.deepcopy(snippets["video_segment"])
            bg_seg["id"] = new_uuid()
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

            # Half-zoom centered foreground on fit_blur_fg track immediately above tracks[0]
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
            fg_seg["id"] = new_uuid()
            fg_seg["material_id"] = fg_mat_id
            fg_seg["extra_material_refs"] = fg_refs
            fg_seg["source_timerange"] = {"start": src_start_us, "duration": dur_us}
            fg_seg["target_timerange"] = {"start": tgt_start_us, "duration": dur_us}
            fg_seg["volume"] = float(clip.get("volume", 0.0))
            fg_seg["clip"]["scale"] = {"x": fit_scale, "y": fit_scale}
            fg_seg["clip"]["transform"] = {"x": 0.0, "y": 0.0}
            fit_blur_fg_track["segments"].append(fg_seg)

            overlay_scale, overlay_tx, overlay_ty = fit_scale, 0.0, 0.0
        else:
            scale, tx, ty = compute_fill_transform(
                cx=float(clip.get("cx", 0.5)),
                cy=float(clip.get("cy", 0.5)),
                zoom=float(clip.get("zoom", 1.0)),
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
            seg["id"] = new_uuid()
            seg["material_id"] = mat_id
            seg["extra_material_refs"] = refs
            seg["source_timerange"] = {"start": src_start_us, "duration": dur_us}
            seg["target_timerange"] = {"start": tgt_start_us, "duration": dur_us}
            seg["volume"] = float(clip.get("volume", 0.0))
            seg["clip"]["scale"] = {"x": scale, "y": scale}
            seg["clip"]["transform"] = {"x": tx, "y": ty}
            seg["render_index"] = 0
            seg["track_render_index"] = 0
            v1_track["segments"].append(seg)

            overlay_scale, overlay_tx, overlay_ty = scale, tx, ty

        # Burned-in subtitle blur overlay (free basic blur enable_mask=false + common_mask)
        if clip.get("sub_blur", True):
            sub_mask_cfg = clip.get("sub_blur_mask") or default_sub_blur_mask_config(
                layout=layout, fit_scale=fit_scale
            )
            b_mat_id, b_refs = make_video_bundle(
                src_path=src_path,
                duration_us=max(src_dur_us, src_start_us + dur_us),
                width=src_w,
                height=src_h,
                mat_type="video",
                blur_value=float(clip.get("sub_blur_value", 0.5)),
                add_blur_mask=True,
                mask_cfg=sub_mask_cfg,
            )
            bseg = copy.deepcopy(snippets["video_segment"])
            bseg["id"] = new_uuid()
            bseg["material_id"] = b_mat_id
            bseg["extra_material_refs"] = b_refs
            bseg["source_timerange"] = {"start": src_start_us, "duration": dur_us}
            bseg["target_timerange"] = {"start": tgt_start_us, "duration": dur_us}
            bseg["volume"] = 0.0
            bseg["clip"]["scale"] = {"x": overlay_scale, "y": overlay_scale}
            bseg["clip"]["transform"] = {"x": overlay_tx, "y": overlay_ty}
            blur_track["segments"].append(bseg)

    total_frames = max(1, cur_frame)
    total_us = frame_to_us(total_frames, fps)
    dc["duration"] = total_us

    # Enforce exact video track ordering:
    # tracks[0] (main), fit_blur_fg (immediately above tracks[0]), sub_blur_overlay (above both)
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

    # Subtitle track (T)
    if spec.get("subtitles"):
        t_idx = len(tracks)
        text_track = copy.deepcopy(snippets["text_track"])
        text_track["id"] = new_uuid()
        for sub in spec["subtitles"]:
            st_f = ms_to_frames(float(sub["start_ms"]), fps)
            ed_f = min(total_frames, ms_to_frames(float(sub["end_ms"]), fps))
            if ed_f <= st_f:
                continue
            st_us = frame_to_us(st_f, fps)
            du_us = frame_to_us(ed_f, fps) - st_us

            txt_str = str(sub["text"])
            tmat = copy.deepcopy(snippets["text_material"])
            tmat["id"] = new_uuid()
            content_obj = json.loads(tmat["content"])
            content_obj["text"] = txt_str
            if content_obj.get("styles"):
                content_obj["styles"][0]["range"] = [0, len(txt_str)]
            tmat["content"] = json.dumps(content_obj, ensure_ascii=False)
            mats["texts"].append(tmat)

            anim = copy.deepcopy(snippets["material_animation"])
            anim["id"] = new_uuid()
            mats["material_animations"].append(anim)

            tseg = copy.deepcopy(snippets["text_segment"])
            tseg["id"] = new_uuid()
            tseg["material_id"] = tmat["id"]
            tseg["extra_material_refs"] = [anim["id"]]
            tseg["target_timerange"] = {"start": st_us, "duration": du_us}
            tseg["render_index"] = 14000
            tseg["track_render_index"] = t_idx
            text_track["segments"].append(tseg)
        if text_track["segments"]:
            tracks.append(text_track)

    # Helper to append an audio track (A1 voiceover, A2 trimmed BGM)
    def add_audio_track(audio_spec: dict[str, Any], trim_to_draft: bool = False) -> None:
        a_idx = len(tracks)
        a_track = copy.deepcopy(snippets["audio_track"])
        a_track["id"] = new_uuid()

        src_path = str(audio_spec["path"])
        resolved = resolve_path(src_path)
        name = Path(src_path).name
        src_dur_f = ms_to_frames(float(audio_spec["src_duration_ms"]), fps)
        src_dur_us = frame_to_us(src_dur_f, fps)
        register_meta_material(resolved, name, "extract_music", src_dur_us, local_src=src_path)

        in_f = ms_to_frames(float(audio_spec.get("in_ms", 0)), fps)
        raw_out_ms = float(audio_spec.get("out_ms", audio_spec["src_duration_ms"]))
        out_f = ms_to_frames(raw_out_ms, fps)
        at_f = ms_to_frames(float(audio_spec.get("at_ms", 0)), fps)

        dur_f = max(1, out_f - in_f)
        if trim_to_draft or (at_f + dur_f > total_frames):
            dur_f = max(1, min(dur_f, total_frames - at_f))

        src_start_us = frame_to_us(in_f, fps)
        tgt_start_us = frame_to_us(at_f, fps)
        dur_us = frame_to_us(at_f + dur_f, fps) - tgt_start_us

        amat = copy.deepcopy(snippets["audio_material"])
        amat["id"] = new_uuid()
        amat["unique_id"] = new_hex32(f"{amat['id']}:{name}")
        amat["path"] = resolved
        amat["name"] = name
        amat["duration"] = src_dur_us
        mats["audios"].append(amat)

        spd = copy.deepcopy(snippets["speed"])
        spd["id"] = new_uuid()
        mats["speeds"].append(spd)

        phi = copy.deepcopy(snippets["placeholder_info"])
        phi["id"] = new_uuid()
        mats["placeholder_infos"].append(phi)

        scm = copy.deepcopy(snippets["sound_channel_mapping"])
        scm["id"] = new_uuid()
        mats["sound_channel_mappings"].append(scm)

        vs = copy.deepcopy(snippets["vocal_separation"])
        vs["id"] = new_uuid()
        mats["vocal_separations"].append(vs)

        refs = [spd["id"], phi["id"], scm["id"], vs["id"]]

        fade_in_ms = float(audio_spec.get("fade_in_ms", 0))
        fade_out_ms = float(audio_spec.get("fade_out_ms", 0))
        if fade_in_ms > 0 or fade_out_ms > 0:
            af = copy.deepcopy(snippets["audio_fade"])
            af["id"] = new_uuid()
            af["fade_in_duration"] = int(round(fade_in_ms * 1000))
            af["fade_out_duration"] = int(round(fade_out_ms * 1000))
            mats["audio_fades"].append(af)
            refs.append(af["id"])

        aseg = copy.deepcopy(snippets["audio_segment"])
        aseg["id"] = new_uuid()
        aseg["material_id"] = amat["id"]
        aseg["extra_material_refs"] = refs
        aseg["source_timerange"] = {"start": src_start_us, "duration": dur_us}
        aseg["target_timerange"] = {"start": tgt_start_us, "duration": dur_us}
        aseg["volume"] = db_to_linear(float(audio_spec.get("gain_db", 0.0)))
        aseg["last_nonzero_volume"] = aseg["volume"]
        aseg["track_render_index"] = a_idx
        a_track["segments"].append(aseg)
        tracks.append(a_track)

    if spec.get("voiceover"):
        add_audio_track(spec["voiceover"], trim_to_draft=True)
    if spec.get("bgm"):
        add_audio_track(spec["bgm"], trim_to_draft=True)

    # Independent top-level logo track (easy one-click toggle in CapCut)
    if spec.get("logo"):
        logo_spec = spec["logo"]
        l_idx = len(tracks)
        logo_track = copy.deepcopy(snippets["video_track"])
        logo_track["id"] = new_uuid()
        logo_track["flag"] = 2
        logo_track["attribute"] = 4

        l_path = str(logo_spec["path"])
        l_w = int(logo_spec.get("width", 1920))
        l_h = int(logo_spec.get("height", 1080))
        l_mat_id, l_refs = make_video_bundle(
            src_path=l_path,
            duration_us=total_us,
            width=l_w,
            height=l_h,
            mat_type="photo",
        )
        lseg = copy.deepcopy(snippets["video_segment"])
        lseg["id"] = new_uuid()
        lseg["material_id"] = l_mat_id
        lseg["extra_material_refs"] = l_refs
        lseg["source_timerange"] = {"start": 0, "duration": total_us}
        lseg["target_timerange"] = {"start": 0, "duration": total_us}
        l_scale = float(logo_spec.get("scale", 1.77))
        lseg["clip"]["scale"] = {"x": l_scale, "y": l_scale}
        lseg["clip"]["transform"] = {
            "x": float(logo_spec.get("tx", -0.77)),
            "y": float(logo_spec.get("ty", 0.44)),
        }
        lseg["render_index"] = l_idx
        lseg["track_render_index"] = l_idx
        lseg["track_attribute"] = 4
        logo_track["segments"].append(lseg)
        tracks.append(logo_track)

    dc["tracks"] = tracks

    # Populate draft_meta_info.json dynamically from resolved output dir
    if capcut_root_hint is not None:
        root_norm = capcut_root_hint.replace("\\", "/").rstrip("/")
        fold_norm = f"{root_norm}/{draft_name}"
    else:
        root_norm = resolved_out.parent.as_posix()
        fold_norm = resolved_out.as_posix()

    dm["draft_id"] = draft_id
    dm["draft_name"] = draft_name
    dm["draft_root_path"] = root_norm
    dm["draft_fold_path"] = fold_norm
    dm["tm_duration"] = total_us
    dm["tm_draft_create"] = now_us
    dm["tm_draft_modified"] = now_us
    dm["draft_timeline_materials_size_"] = total_size_bytes
    for group in dm["draft_materials"]:
        if group.get("type") == 0:
            group["value"] = meta_mats_type0

    # Populate Timelines/project.json & timeline_layout.json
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

    # Write draft_content.json byte-identically to root and Timelines/<id>/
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
        shutil.copy2(template_dir / companion, out_dir / companion)

    # Create standard empty subdirs expected by CapCut Desktop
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


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Generate a CapCut draft from a JSON spec.")
    p.add_argument("spec_json", type=Path, help="Input draft specification JSON.")
    p.add_argument(
        "--template-dir",
        type=Path,
        default=Path("templates/capcut/cc-9.9"),
        help="Path to anonymized CapCut skeleton template.",
    )
    p.add_argument("--out-dir", type=Path, required=True, help="Output draft folder path.")
    p.add_argument(
        "--embed-media",
        action="store_true",
        help="Copy referenced media into draft Resources/media/ using draftpath placeholder.",
    )
    return p.parse_args()


def main() -> int:
    args = parse_args()
    spec = json.loads(args.spec_json.read_text(encoding="utf-8"))
    out = generate_draft(spec, args.template_dir, args.out_dir, embed_media=args.embed_media)
    print(
        f"[generator] Wrote draft: {out} (fps={spec.get('fps', 30)}, embedded={args.embed_media})"
    )
    if math.isnan(0.0):  # pragma: no cover
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
