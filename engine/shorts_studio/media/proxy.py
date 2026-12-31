"""Single-pass 540p GOP 0.5s local proxy builder (P1-09)."""

from __future__ import annotations

import subprocess
from pathlib import Path

from shorts_studio.media._proc import SUBPROCESS_FLAGS, probe_media, resolve_ffmpeg_exe


def build_proxy(
    master_path: str | Path,
    proxy_path: str | Path,
    width: int = 960,
    height: int = 540,
    gop_frames: int = 15,
    fps: int = 30,
) -> Path:
    """Transcode master video in a single sequential pass to a fast-seeking 540p proxy."""
    src = Path(master_path)
    if not src.is_file():
        raise FileNotFoundError(f"Master video not found: {src}")

    dst = Path(proxy_path)
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp_dst = dst.with_suffix(".tmp.mp4")

    meta = probe_media(src)
    ffmpeg = resolve_ffmpeg_exe()
    cmd = [
        str(ffmpeg),
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-threads",
        "2",
        "-i",
        str(src),
        "-vf",
        f"scale={int(width)}:{int(height)}:flags=fast_bilinear,fps={int(fps)}",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "26",
        "-pix_fmt",
        "yuv420p",
        "-g",
        str(max(1, int(gop_frames))),
        "-keyint_min",
        str(max(1, int(gop_frames))),
        "-sc_threshold",
        "0",
        "-movflags",
        "+faststart",
    ]
    if meta.get("has_audio"):
        cmd.extend(["-c:a", "aac", "-b:a", "96k", "-ac", "2"])
    else:
        cmd.append("-an")
    cmd.append(str(tmp_dst))

    subprocess.run(cmd, check=True, creationflags=SUBPROCESS_FLAGS)
    if dst.exists():
        dst.unlink()
    tmp_dst.replace(dst)
    return dst
