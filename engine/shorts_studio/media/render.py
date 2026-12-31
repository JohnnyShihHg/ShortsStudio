"""SRT exporter and 9:16 fallback MP4 renderer with CapCut visual parity (P1-12)."""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path
from typing import Any, Literal

from PIL import Image

from shorts_studio.core.schemas import (
    MediaRangeSrc,
    NarrationV1,
    RootRef,
    TimelineV1,
    VoiceoverAudioRef,
    VoiceoverV1,
)
from shorts_studio.media._proc import SUBPROCESS_FLAGS, probe_media, resolve_ffmpeg_exe
from shorts_studio.vendor.autosub.adapter import get_app_root


def _format_srt_ts(ms: int) -> str:
    ms = max(0, int(ms))
    h = ms // 3_600_000
    m = (ms % 3_600_000) // 60_000
    s = (ms % 60_000) // 1000
    rem = ms % 1000
    return f"{h:02d}:{m:02d}:{s:02d},{rem:03d}"


def _format_ass_ts(ms: int) -> str:
    ms = max(0, int(ms))
    h = ms // 3_600_000
    m = (ms % 3_600_000) // 60_000
    s = (ms % 60_000) // 1000
    cs = (ms % 1000) // 10
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _escape_ass_text(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace("{", "\\{")
        .replace("}", "\\}")
        .replace("\r\n", "\n")
        .replace("\r", "\n")
        .replace("\n", "\\N")
    )


def _collect_subtitle_cues(
    narration: NarrationV1,
    voiceover: VoiceoverV1 | None,
) -> list[tuple[int, int, str]]:
    line_text_map = {
        ln.line_id: (ln.caption_text if ln.caption_text is not None else ln.text).strip()
        for beat in narration.beats
        for ln in beat.lines
    }

    cues: list[tuple[int, int, str]] = []
    if voiceover is not None and voiceover.alignment.lines:
        for al in voiceover.alignment.lines:
            txt = line_text_map.get(al.line_id, "")
            if not txt:
                continue
            st = int(al.start_ms)
            raw_ed = int(al.end_ms)
            if raw_ed <= st and float(al.score) <= 0.0:
                continue
            ed = max(st + 200, raw_ed)
            cues.append((st, ed, txt))

    if not cues:
        cursor = 0
        for beat in narration.beats:
            for ln in beat.lines:
                txt = (ln.caption_text if ln.caption_text is not None else ln.text).strip()
                if not txt:
                    continue
                dur = (
                    (ln.source_span.end_ms - ln.source_span.start_ms)
                    if ln.source_span is not None
                    else max(1200, len(txt) * 220)
                )
                cues.append((cursor, cursor + dur, txt))
                cursor += dur
    return cues


def export_srt(
    narration: NarrationV1,
    voiceover: VoiceoverV1 | None,
    out_srt_path: str | Path,
) -> Path:
    """Export UTF-8 SRT using caption_text or text and Short-relative timestamps."""
    out_p = Path(out_srt_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    cues = _collect_subtitle_cues(narration, voiceover)
    blocks = [
        f"{idx}\n{_format_srt_ts(st)} --> {_format_srt_ts(ed)}\n{txt}\n"
        for idx, (st, ed, txt) in enumerate(cues, start=1)
    ]
    out_p.write_text("\n".join(blocks), encoding="utf-8")
    return out_p


def export_ass(
    narration: NarrationV1,
    voiceover: VoiceoverV1 | None,
    out_ass_path: str | Path,
    width: int = 1080,
    height: int = 1920,
    font_name: str = "Noto Sans TC",
    font_size: int = 56,
    margin_v: int = 260,
) -> Path:
    """Export resolution-exact ASS subtitles anchored in the lower third."""
    out_p = Path(out_ass_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    cues = _collect_subtitle_cues(narration, voiceover)
    header = "\n".join(
        [
            "[Script Info]",
            "ScriptType: v4.00+",
            f"PlayResX: {int(width)}",
            f"PlayResY: {int(height)}",
            "WrapStyle: 0",
            "ScaledBorderAndShadow: yes",
            "",
            "[V4+ Styles]",
            (
                "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
                "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
                "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
                "Alignment, MarginL, MarginR, MarginV, Encoding"
            ),
            (
                f"Style: Default,{font_name},{int(font_size)},"
                "&H00FFFFFF,&H000000FF,&H00000000,&H80000000,"
                f"-1,0,0,0,100,100,0,0,1,3,1,2,60,60,{int(margin_v)},1"
            ),
            "",
            "[Events]",
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
        ]
    )
    events = [
        (
            f"Dialogue: 0,{_format_ass_ts(st)},{_format_ass_ts(ed)},"
            f"Default,,0,0,0,,{_escape_ass_text(txt)}"
        )
        for st, ed, txt in cues
    ]
    out_p.write_text(header + "\n" + "\n".join(events) + "\n", encoding="utf-8")
    return out_p


def _resolve_fonts_dir(fonts_dir: str | Path | None = None) -> Path | None:
    if fonts_dir is not None and Path(fonts_dir).is_dir():
        return Path(fonts_dir)
    app_root = get_app_root()
    for cand in (
        app_root / "ui" / "fonts",
        app_root / "vendor" / "fonts",
        Path(__file__).resolve().parents[3] / "vendor" / "fonts",
    ):
        if cand.is_dir():
            return cand
    return None


def _escape_ffmpeg_filter_path(path: Path) -> str:
    s = path.resolve().as_posix()
    return s.replace(":", "\\:").replace("'", "\\'")


def render_video(
    timeline: TimelineV1,
    narration: NarrationV1,
    voiceover: VoiceoverV1 | None,
    project_dir: str | Path,
    media_paths: dict[str, Path],
    out_mp4_path: str | Path,
    kind: Literal["preview", "final"] = "final",
    logo_path: str | Path | None = None,
    include_logo: bool = True,
    fonts_dir: str | Path | None = None,
) -> Path:
    """Render 1080x1920 30fps MP4 matching CapCut fill/fit_blur, sub_blur, logo, SRT, -16 LUFS."""
    proj = Path(project_dir)
    out_mp4 = Path(out_mp4_path)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    tmp_mp4 = out_mp4.with_suffix(".tmp.mp4")

    canvas_w = int(timeline.format.width or 1080)
    canvas_h = int(timeline.format.height or 1920)
    fps = int(round(float(timeline.format.fps or 30.0)))
    crf = "26" if kind == "preview" else "20"
    preset = "ultrafast" if kind == "preview" else "veryfast"

    # Build ordered flat list of V1 shot segments
    shot_segs: list[dict[str, Any]] = []
    for clip in timeline.tracks.V1:
        src_path = media_paths.get(clip.src.asset_id)
        if src_path is None or not src_path.is_file():
            raise FileNotFoundError(f"Missing media file for asset_id={clip.src.asset_id!r}")
        pmeta = probe_media(src_path)
        src_w = int(pmeta.get("width") or 1920)
        src_h = int(pmeta.get("height") or 1080)
        blur_box = (
            {"y": float(clip.fx.blur_box.y), "h": float(clip.fx.blur_box.h)}
            if clip.fx.blur_box is not None
            else {"y": 0.78, "h": 0.14}
        )
        if clip.crop.mode == "shots" and clip.crop.shots:
            for sh in clip.crop.shots:
                shot_segs.append(
                    {
                        "path": src_path,
                        "src_w": src_w,
                        "src_h": src_h,
                        "in_ms": sh.in_ms,
                        "out_ms": sh.out_ms,
                        "layout": sh.layout or clip.layout,
                        "cx": sh.cx,
                        "cy": sh.cy,
                        "zoom": sh.zoom,
                        "fit_zoom": sh.fit_zoom or clip.fit_zoom or 2.0,
                        "sub_blur": clip.fx.sub_blur != "off",
                        "blur_box": blur_box,
                    }
                )
        else:
            shot_segs.append(
                {
                    "path": src_path,
                    "src_w": src_w,
                    "src_h": src_h,
                    "in_ms": clip.src.in_ms,
                    "out_ms": clip.src.out_ms,
                    "layout": clip.layout,
                    "cx": clip.crop.cx if clip.crop.cx is not None else 0.5,
                    "cy": clip.crop.cy if clip.crop.cy is not None else 0.5,
                    "zoom": clip.crop.zoom if clip.crop.zoom is not None else 1.0,
                    "fit_zoom": clip.fit_zoom or 2.0,
                    "sub_blur": clip.fx.sub_blur != "off",
                    "blur_box": blur_box,
                }
            )

    if not shot_segs:
        raise ValueError("Timeline has no V1 video clips to render")

    total_ms = sum(max(1, s["out_ms"] - s["in_ms"]) for s in shot_segs)
    total_s = float(total_ms) / 1000.0

    with tempfile.TemporaryDirectory(prefix="ss_render_") as tmp:
        tmp_dir = Path(tmp)
        fdir = _resolve_fonts_dir(fonts_dir)
        fonts_opt = f":fontsdir='{_escape_ffmpeg_filter_path(fdir)}'" if fdir is not None else ""
        font_name = (
            "Noto Sans TC"
            if (fdir is not None and any(fdir.glob("NotoSansTC*")))
            else "Microsoft JhengHei"
        )
        ass_font_size = max(24, int(round(canvas_h * 56.0 / 1920.0)))
        ass_margin_v = max(60, int(round(canvas_h * 260.0 / 1920.0)))
        ass_file = export_ass(
            narration,
            voiceover,
            tmp_dir / "subs.ass",
            width=canvas_w,
            height=canvas_h,
            font_name=font_name,
            font_size=ass_font_size,
            margin_v=ass_margin_v,
        )

        ffmpeg = resolve_ffmpeg_exe()
        cmd: list[str] = [str(ffmpeg), "-y", "-hide_banner", "-loglevel", "error", "-threads", "2"]

        next_input_idx = 0

        def _add_clip_input(
            p: Path, start_s: float | None = None, dur_s: float | None = None
        ) -> int:
            nonlocal next_input_idx
            if start_s is not None and dur_s is not None:
                cmd.extend(["-ss", f"{max(0.0, start_s):.3f}", "-t", f"{max(0.04, dur_s):.3f}"])
            cmd.extend(["-i", str(p)])
            idx = next_input_idx
            next_input_idx += 1
            return idx

        seg_input_indices: list[int] = []
        for seg in shot_segs:
            st_s = seg["in_ms"] / 1000.0
            dur_s = max(0.04, (seg["out_ms"] - seg["in_ms"]) / 1000.0)
            seg_input_indices.append(_add_clip_input(seg["path"], start_s=st_s, dur_s=dur_s))

        # Prepare A1 inputs
        a1_specs: list[tuple[int, float, float, float]] = []  # (in_idx, dur_s, at_s, gain_db)
        for ac in timeline.tracks.A1:
            if isinstance(ac.src, VoiceoverAudioRef):
                if voiceover is None or voiceover.audio is None:
                    continue
                ap = proj / voiceover.audio.path
                if ap.is_file():
                    dur_s = min(total_s, voiceover.audio.duration_ms / 1000.0)
                    idx = _add_clip_input(ap, start_s=0.0, dur_s=dur_s)
                    a1_specs.append((idx, dur_s, ac.at_ms / 1000.0, float(ac.gain_db or 0.0)))
            elif isinstance(ac.src, MediaRangeSrc):
                ap = media_paths.get(ac.src.asset_id)
                if ap is not None and ap.is_file():
                    st_s = ac.src.in_ms / 1000.0
                    dur_s = max(0.05, (ac.src.out_ms - ac.src.in_ms) / 1000.0)
                    idx = _add_clip_input(ap, start_s=st_s, dur_s=dur_s)
                    a1_specs.append((idx, dur_s, ac.at_ms / 1000.0, float(ac.gain_db or 0.0)))
            elif isinstance(ac.src, RootRef):
                ap = proj / ac.src.path
                if ap.is_file():
                    idx = _add_clip_input(ap, start_s=0.0, dur_s=total_s)
                    a1_specs.append((idx, total_s, ac.at_ms / 1000.0, float(ac.gain_db or 0.0)))

        # Prepare A2 (BGM) input if present
        a2_spec: tuple[int, float, float, float, float] | None = (
            None  # (in_idx, dur_s, gain_db, fade_in_s, fade_out_s)
        )
        if timeline.tracks.A2:
            bgm_clip = timeline.tracks.A2[0]
            if isinstance(bgm_clip.src, RootRef):
                bp = proj / bgm_clip.src.path
                if bp.is_file():
                    b_idx = _add_clip_input(bp, start_s=0.0, dur_s=total_s)
                    a2_spec = (
                        b_idx,
                        total_s,
                        float(bgm_clip.gain_db if bgm_clip.gain_db is not None else -12.0),
                        float(bgm_clip.fade_in_ms) / 1000.0,
                        float(bgm_clip.fade_out_ms) / 1000.0,
                    )

        logo_idx: int | None = None
        logo_dims: tuple[int, int] | None = None
        if include_logo and logo_path is not None and Path(logo_path).is_file():
            lp = Path(logo_path)
            logo_idx = _add_clip_input(lp)
            try:
                with Image.open(lp) as lim:
                    logo_dims = (int(lim.width), int(lim.height))
            except Exception:
                lmeta = probe_media(lp)
                logo_dims = (int(lmeta.get("width") or 0), int(lmeta.get("height") or 0))

        filter_parts: list[str] = []
        v_seg_labels: list[str] = []

        for idx, seg in enumerate(shot_segs):
            in_idx = seg_input_indices[idx]
            dur_s = max(0.04, (seg["out_ms"] - seg["in_ms"]) / 1000.0)
            src_w = seg["src_w"]
            src_h = seg["src_h"]

            trim_lbl = f"vt{idx}"
            filter_parts.append(
                f"[{in_idx}:v]trim=duration={dur_s:.3f},setpts=PTS-STARTPTS,"
                f"fps={fps},format=yuv420p[{trim_lbl}]"
            )

            # Apply optional subtitle blur on the source frame prior to portrait reframe
            if seg["sub_blur"]:
                by = max(0.5, min(0.92, float(seg["blur_box"]["y"])))
                bh = max(0.06, min(0.28, float(seg["blur_box"]["h"])))
                sub_lbl = f"vs{idx}"
                filter_parts.append(
                    f"[{trim_lbl}]split[vb_main{idx}][vb_crop{idx}];"
                    f"[vb_crop{idx}]crop=iw:max(8\\,ih*{bh:.4f}):0:ih*{by:.4f},"
                    f"boxblur=8:2[vb_blur{idx}];"
                    f"[vb_main{idx}][vb_blur{idx}]overlay=0:H*{by:.4f}[{sub_lbl}]"
                )
            else:
                sub_lbl = trim_lbl

            out_lbl = f"vseg{idx}"
            if seg["layout"] == "fit_blur":
                fit_zoom = max(1.6, min(2.4, float(seg["fit_zoom"])))
                fg_h = int(round((canvas_w * fit_zoom * src_h) / float(src_w)))
                fg_h = max(2, fg_h - (fg_h % 2))
                fg_scaled_w = int(round(canvas_w * fit_zoom))
                fg_scaled_w = max(canvas_w, fg_scaled_w - (fg_scaled_w % 2))
                fg_y = max(0, (canvas_h - fg_h) // 2)
                filter_parts.append(
                    f"[{sub_lbl}]split[bgsrc{idx}][fgsrc{idx}];"
                    f"[bgsrc{idx}]scale=-2:{canvas_h}:flags=bilinear,"
                    f"crop={canvas_w}:{canvas_h}:(iw-{canvas_w})/2:0,setsar=1,gblur=sigma=22[bg{idx}];"
                    f"[fgsrc{idx}]scale={fg_scaled_w}:{fg_h}:flags=bicubic,"
                    f"crop={canvas_w}:{fg_h}:(iw-{canvas_w})/2:0,setsar=1[fg{idx}];"
                    f"[bg{idx}][fg{idx}]overlay=0:{fg_y},setsar=1[{out_lbl}]"
                )
            else:
                zoom = max(1.0, float(seg["zoom"]))
                scale_h = int(round(canvas_h * zoom))
                scale_h = max(canvas_h, scale_h - (scale_h % 2))
                scale_w = int(round((scale_h * src_w) / float(src_h)))
                scale_w = max(canvas_w, scale_w - (scale_w % 2))
                crop_x = max(
                    0, min(scale_w - canvas_w, int(round(seg["cx"] * scale_w - canvas_w / 2.0)))
                )
                crop_y = max(
                    0, min(scale_h - canvas_h, int(round(seg["cy"] * scale_h - canvas_h / 2.0)))
                )
                filter_parts.append(
                    f"[{sub_lbl}]scale={scale_w}:{scale_h}:flags=bicubic,"
                    f"crop={canvas_w}:{canvas_h}:{crop_x}:{crop_y},setsar=1[{out_lbl}]"
                )
            v_seg_labels.append(f"[{out_lbl}]")

        if len(v_seg_labels) > 1:
            filter_parts.append(
                f"{''.join(v_seg_labels)}concat=n={len(v_seg_labels)}:v=1:a=0[vcat]"
            )
            v_cur = "vcat"
        else:
            v_cur = "vseg0"

        if logo_idx is not None:
            logo_w, logo_h = logo_dims or (0, 0)
            if logo_w > canvas_w and (logo_h == 1080 or logo_w >= 1600):
                half_w = logo_w // 2
                max_crop_w = max(320, canvas_w - 40)
                scale_chain = f",scale={max_crop_w}:-2:flags=lanczos" if half_w > max_crop_w else ""
                filter_parts.append(
                    f"[{logo_idx}:v]format=rgba,crop=iw/2:ih/2:iw/2:0{scale_chain}[logo_s];"
                    f"[{v_cur}][logo_s]overlay=W-w-20:24[vlogo]"
                )
            else:
                max_badge_w = max(240, int(round(canvas_w * 0.45)))
                scale_chain = (
                    f",scale={max_badge_w}:-2:flags=lanczos" if logo_w > max_badge_w else ""
                )
                filter_parts.append(
                    f"[{logo_idx}:v]format=rgba{scale_chain}[logo_s];"
                    f"[{v_cur}][logo_s]overlay=W-w-20:24[vlogo]"
                )
            v_cur = "vlogo"

        # Burned-in ASS subtitles (PlayRes 1080x1920, lower-third MarginV=260)
        ass_esc = _escape_ffmpeg_filter_path(ass_file)
        filter_parts.append(f"[{v_cur}]subtitles='{ass_esc}'{fonts_opt}[vout]")

        # Build audio graph
        if a1_specs:
            a1_labels: list[str] = []
            for a_i, (in_idx, dur_s, at_s, gain_db) in enumerate(a1_specs):
                delay_ms = max(0, int(round(at_s * 1000.0)))
                lbl = f"a1seg{a_i}"
                filter_parts.append(
                    f"[{in_idx}:a]atrim=duration={dur_s:.3f},"
                    f"asetpts=PTS-STARTPTS,aresample=48000,aformat=channel_layouts=stereo,"
                    f"volume={gain_db:.2f}dB,adelay={delay_ms}|{delay_ms}[{lbl}]"
                )
                a1_labels.append(f"[{lbl}]")
            if len(a1_labels) > 1:
                filter_parts.append(
                    f"{''.join(a1_labels)}amix=inputs={len(a1_labels)}:duration=longest:normalize=0,"
                    f"apad,atrim=0:{total_s:.3f}[a1mix]"
                )
            else:
                filter_parts.append(f"{a1_labels[0]}apad,atrim=0:{total_s:.3f}[a1mix]")

            filter_parts.append("[a1mix]loudnorm=I=-16:TP=-1.5:LRA=11[a1norm]")

            if a2_spec is not None:
                b_idx, b_dur, b_gain, b_fi, b_fo = a2_spec
                fade_chain = ""
                if b_fi > 0:
                    fade_chain += f",afade=t=in:st=0:d={b_fi:.3f}"
                if b_fo > 0 and b_dur > b_fo:
                    fade_chain += f",afade=t=out:st={max(0.0, b_dur - b_fo):.3f}:d={b_fo:.3f}"
                filter_parts.append(
                    f"[{b_idx}:a]atrim=0:{b_dur:.3f},asetpts=PTS-STARTPTS,"
                    f"aresample=48000,aformat=channel_layouts=stereo,"
                    f"volume={b_gain:.2f}dB{fade_chain}[a2bgm];"
                    f"[a1norm][a2bgm]amix=inputs=2:duration=first:normalize=0[aout]"
                )
            else:
                filter_parts.append("[a1norm]acopy[aout]")
        else:
            filter_parts.append(f"anullsrc=r=48000:cl=stereo,atrim=0:{total_s:.3f}[aout]")

        cmd.extend(
            [
                "-filter_complex",
                ";".join(filter_parts),
                "-map",
                "[vout]",
                "-map",
                "[aout]",
                "-c:v",
                "libx264",
                "-preset",
                preset,
                "-crf",
                crf,
                "-pix_fmt",
                "yuv420p",
                "-r",
                str(fps),
                "-c:a",
                "aac",
                "-b:a",
                "160k",
                "-movflags",
                "+faststart",
                str(tmp_mp4),
            ]
        )

        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            creationflags=SUBPROCESS_FLAGS,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"ffmpeg render failed (code {proc.returncode}): {proc.stderr or proc.stdout}"
            )

    if out_mp4.exists():
        out_mp4.unlink()
    tmp_mp4.replace(out_mp4)
    return out_mp4
