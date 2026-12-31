"""Thumbnail and contact sheet extraction from local proxy videos (P1-09 & P1-10)."""

from __future__ import annotations

import math
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from shorts_studio.media._proc import SUBPROCESS_FLAGS, resolve_ffmpeg_exe


def extract_frame_png(
    video_path: str | Path,
    timestamp_ms: int,
    out_png: str | Path,
    width: int | None = None,
) -> Path:
    """Extract a single PNG frame at timestamp_ms from video_path."""
    vpath = Path(video_path)
    if not vpath.is_file():
        raise FileNotFoundError(f"Video file not found: {vpath}")
    dst = Path(out_png)
    dst.parent.mkdir(parents=True, exist_ok=True)
    ts_s = max(0.0, float(timestamp_ms) / 1000.0)
    cmd = [
        str(resolve_ffmpeg_exe()),
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-threads",
        "2",
        "-ss",
        f"{ts_s:.3f}",
        "-i",
        str(vpath),
        "-frames:v",
        "1",
    ]
    if width is not None and width > 0:
        cmd.extend(["-vf", f"scale={int(width)}:-2"])
    cmd.append(str(dst))
    subprocess.run(cmd, check=True, creationflags=SUBPROCESS_FLAGS)
    return dst


def extract_shot_frames(
    video_path: str | Path,
    start_ms: int,
    end_ms: int,
    out_dir: str | Path,
    count: int = 4,
    prefix: str = "frame",
    width: int | None = None,
) -> list[Path]:
    """Extract `count` evenly spaced PNG frames across [start_ms, end_ms]."""
    out_base = Path(out_dir)
    out_base.mkdir(parents=True, exist_ok=True)
    n = max(1, int(count))
    span = max(100, int(end_ms) - int(start_ms))
    paths: list[Path] = []
    for idx in range(n):
        frac = 0.5 if n == 1 else (idx + 0.5) / float(n)
        ts_ms = int(round(int(start_ms) + span * frac))
        out_png = out_base / f"{prefix}_{idx + 1:02d}.png"
        extract_frame_png(video_path, ts_ms, out_png, width=width)
        paths.append(out_png)
    return paths


def generate_contact_sheets(
    proxy_path: str | Path,
    shots: Sequence[dict[str, Any]],
    sheets_dir: str | Path,
    cols: int = 4,
    rows_per_sheet: int = 4,
    thumb_w: int = 240,
    thumb_h: int = 135,
) -> dict[str, Any]:
    """Extract per-shot thumbnails from local proxy and build grid contact sheets."""
    out_dir = Path(sheets_dir)
    thumbs_dir = out_dir / "thumbs"
    thumbs_dir.mkdir(parents=True, exist_ok=True)

    thumb_map: dict[str, str] = {}
    ordered_thumbs: list[tuple[str, Path]] = []
    for sh in shots:
        shot_id = str(sh["shot_id"])
        mid_ms = (int(sh["start_ms"]) + int(sh["end_ms"])) // 2
        t_path = thumbs_dir / f"{shot_id}.png"
        if not t_path.is_file():
            extract_frame_png(proxy_path, mid_ms, t_path, width=thumb_w)
        thumb_map[shot_id] = str(t_path)
        ordered_thumbs.append((shot_id, t_path))

    per_sheet = max(1, int(cols) * int(rows_per_sheet))
    sheet_paths: list[str] = []
    for s_idx in range(0, len(ordered_thumbs), per_sheet):
        chunk = ordered_thumbs[s_idx : s_idx + per_sheet]
        n_rows = max(1, math.ceil(len(chunk) / float(cols)))
        canvas = Image.new("RGB", (cols * thumb_w, n_rows * thumb_h), (22, 19, 15))
        draw = ImageDraw.Draw(canvas)
        for idx, (shot_id, t_path) in enumerate(chunk):
            r = idx // cols
            c = idx % cols
            x0 = c * thumb_w
            y0 = r * thumb_h
            with Image.open(t_path) as im:
                resized = im.convert("RGB").resize((thumb_w, thumb_h))
                canvas.paste(resized, (x0, y0))
            draw.rectangle([x0 + 4, y0 + 4, x0 + 78, y0 + 22], fill=(22, 19, 15))
            draw.text((x0 + 8, y0 + 6), shot_id, fill=(244, 238, 227))
        sheet_file = out_dir / f"sheet_{(s_idx // per_sheet) + 1:03d}.png"
        canvas.save(sheet_file)
        sheet_paths.append(str(sheet_file))

    return {"thumbs": thumb_map, "sheets": sheet_paths}
