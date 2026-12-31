"""Bottom-band burned-in subtitle box localization and diff-strip detection (P1-06)."""

from __future__ import annotations

import struct
import subprocess
import time
from pathlib import Path
from typing import Any

import numpy as np

from shorts_studio.media._proc import SUBPROCESS_FLAGS, probe_media, resolve_ffmpeg_exe


def fast_mp4_duration_s(video_path: Path) -> float | None:
    """Read duration in seconds from MP4 moov/mvhd box in < 1 ms without spawning ffprobe."""
    try:
        file_size = video_path.stat().st_size
        with video_path.open("rb") as f:
            pos = 0
            while pos + 8 <= file_size:
                f.seek(pos)
                hdr = f.read(8)
                if len(hdr) < 8:
                    break
                size, box_type = struct.unpack(">I4s", hdr)
                hdr_len = 8
                if size == 1:
                    ext = f.read(8)
                    if len(ext) < 8:
                        break
                    size = struct.unpack(">Q", ext)[0]
                    hdr_len = 16
                elif size == 0:
                    size = file_size - pos
                if size < hdr_len:
                    break
                if box_type == b"moov":
                    moov_end = pos + size
                    sub_pos = pos + hdr_len
                    while sub_pos + 8 <= moov_end:
                        f.seek(sub_pos)
                        shdr = f.read(8)
                        if len(shdr) < 8:
                            break
                        ssize, stype = struct.unpack(">I4s", shdr)
                        shdr_len = 8
                        if ssize == 1:
                            sext = f.read(8)
                            if len(sext) < 8:
                                break
                            ssize = struct.unpack(">Q", sext)[0]
                            shdr_len = 16
                        elif ssize == 0:
                            ssize = moov_end - sub_pos
                        if ssize < shdr_len:
                            break
                        if stype == b"mvhd":
                            f.seek(sub_pos + shdr_len)
                            ver_byte = f.read(1)
                            if not ver_byte:
                                return None
                            version = ver_byte[0]
                            f.read(3)
                            if version == 1:
                                data = f.read(28)
                                if len(data) < 28:
                                    return None
                                _c, _m, timescale, duration = struct.unpack(">QQIQ", data)
                            else:
                                data = f.read(16)
                                if len(data) < 16:
                                    return None
                                _c, _m, timescale, duration = struct.unpack(">IIII", data)
                            if timescale > 0 and duration > 0:
                                return float(duration) / float(timescale)
                            return None
                        sub_pos += ssize
                    return None
                pos += size
    except OSError:
        return None
    return None


def detect_burned_sub_box(
    video_path: str | Path,
    num_samples: int = 10,
    band_y_min: float = 0.78,
    band_y_max: float = 0.95,
) -> dict[str, Any]:
    """Sample ~num_samples frames across video and localize burned subtitle {x, y, w, h}."""
    t0 = time.perf_counter()
    vpath = Path(video_path)
    dur = fast_mp4_duration_s(vpath)
    if dur is None:
        dur = float(probe_media(vpath)["duration_ms"]) / 1000.0

    n = max(2, int(num_samples))
    strip_w = 320
    strip_h = 96
    band_h = max(0.05, band_y_max - band_y_min)

    if dur <= 0.2:
        timestamps = [0.0]
    else:
        lo = min(dur * 0.04, max(0.0, dur - 0.1))
        hi = max(lo, dur * 0.96)
        timestamps = np.linspace(lo, hi, n).tolist()

    ffmpeg = resolve_ffmpeg_exe()
    cmd = [str(ffmpeg), "-y", "-hide_banner", "-loglevel", "error", "-threads", "2"]
    filter_parts: list[str] = []
    stack_inputs: list[str] = []
    for idx, ts in enumerate(timestamps):
        cmd.extend(
            ["-skip_frame", "nokey", "-ss", f"{ts:.3f}", "-noaccurate_seek", "-i", str(vpath)]
        )
        filter_parts.append(
            f"[{idx}:v]crop=iw:ih*{band_h:.4f}:0:ih*{band_y_min:.4f},"
            f"scale={strip_w}:{strip_h}:flags=bilinear[c{idx}]"
        )
        stack_inputs.append(f"[c{idx}]")

    out_label = "[vout]" if len(timestamps) > 1 else "[c0]"
    if len(timestamps) > 1:
        filter_parts.append(f"{''.join(stack_inputs)}vstack=inputs={len(timestamps)}[vout]")

    cmd.extend(
        [
            "-an",
            "-filter_complex",
            ";".join(filter_parts),
            "-map",
            out_label,
            "-frames:v",
            "1",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "gray",
            "pipe:1",
        ]
    )
    proc = subprocess.run(cmd, capture_output=True, check=True, creationflags=SUBPROCESS_FLAGS)
    frame_bytes = strip_h * strip_w
    raw = proc.stdout[: len(timestamps) * frame_bytes]

    if len(raw) < frame_bytes:
        fallback_cmd = [
            str(ffmpeg),
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-threads",
            "2",
            "-skip_frame",
            "nokey",
            "-i",
            str(vpath),
            "-an",
            "-fps_mode",
            "passthrough",
            "-vf",
            f"crop=iw:ih*{band_h:.4f}:0:ih*{band_y_min:.4f},scale={strip_w}:{strip_h}:flags=bilinear",
            "-frames:v",
            str(n),
            "-f",
            "rawvideo",
            "-pix_fmt",
            "gray",
            "pipe:1",
        ]
        fb_proc = subprocess.run(
            fallback_cmd, capture_output=True, check=True, creationflags=SUBPROCESS_FLAGS
        )
        raw = fb_proc.stdout

    actual_frames = len(raw) // frame_bytes
    if actual_frames == 0:
        raise RuntimeError(f"Failed to sample frames from {vpath}")
    raw = raw[: actual_frames * frame_bytes]
    frames = np.frombuffer(raw, dtype=np.uint8).reshape(actual_frames, strip_h, strip_w)

    horiz_grad = np.abs(np.diff(frames.astype(np.float32), axis=2))
    row_edge = horiz_grad.mean(axis=2).max(axis=0)
    row_contrast = (np.percentile(frames, 95, axis=2) - np.percentile(frames, 10, axis=2)).max(
        axis=0
    )

    def _norm(arr: np.ndarray) -> np.ndarray:
        mx = float(arr.max())
        mn = float(arr.min())
        if mx - mn < 1e-6:
            return np.zeros_like(arr, dtype=np.float32)
        return (arr - mn) / (mx - mn)

    score = 0.65 * _norm(row_edge) + 0.35 * _norm(row_contrast)
    max_score = float(score.max()) if len(score) else 0.0
    if max_score <= 0.05:
        box = {"x": 0.0, "y": round(band_y_min, 4), "w": 1.0, "h": round(band_h, 4)}
    else:
        active = np.where(score >= 0.30 * max_score)[0]
        y0 = band_y_min + (float(active[0]) / float(strip_h)) * band_h
        y1 = band_y_min + (float(active[-1] + 1) / float(strip_h)) * band_h
        pad = 0.025
        y_top = max(band_y_min, y0 - pad)
        y_bot = min(band_y_max, y1 + pad)
        box = {
            "x": 0.0,
            "y": round(y_top, 4),
            "w": 1.0,
            "h": round(max(0.06, y_bot - y_top), 4),
        }

    return {
        "burned_sub_box": box,
        "samples": actual_frames,
        "elapsed_s": round(time.perf_counter() - t0, 3),
    }


def detect_subtitle_strip_transitions(
    video_path: str | Path,
    sample_fps: float = 2.0,
    band_y_min: float = 0.78,
    band_y_max: float = 0.95,
    diff_threshold: float = 0.012,
) -> list[dict[str, Any]]:
    """Crop bottom subtitle strip and detect pixel-diff transition timestamps."""
    vpath = Path(video_path)
    strip_w = 320
    strip_h = 64
    band_h = max(0.05, band_y_max - band_y_min)
    vf = (
        f"fps={sample_fps:.3f},"
        f"crop=iw:ih*{band_h:.4f}:0:ih*{band_y_min:.4f},"
        f"scale={strip_w}:{strip_h}:flags=bilinear"
    )
    cmd = [
        str(resolve_ffmpeg_exe()),
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-threads",
        "2",
        "-i",
        str(vpath),
        "-vf",
        vf,
        "-f",
        "rawvideo",
        "-pix_fmt",
        "gray",
        "pipe:1",
    ]
    proc = subprocess.run(cmd, capture_output=True, check=True, creationflags=SUBPROCESS_FLAGS)
    frame_size = strip_w * strip_h
    n_frames = len(proc.stdout) // frame_size
    if n_frames < 2:
        return []

    frames = np.frombuffer(proc.stdout[: n_frames * frame_size], dtype=np.uint8).reshape(
        n_frames, strip_h, strip_w
    )
    transitions: list[dict[str, Any]] = []
    last_t = -1.0
    prev_f = frames[0].astype(np.float32)
    prev_b = (frames[0] > 180).astype(np.float32)
    for idx in range(1, n_frames):
        curr_f = frames[idx].astype(np.float32)
        curr_b = (frames[idx] > 180).astype(np.float32)
        luma_diff = float(np.mean(np.abs(curr_f - prev_f)) / 255.0)
        bright_diff = float(np.mean(np.abs(curr_b - prev_b)))
        score = max(luma_diff, bright_diff)
        ts = float(idx) / float(sample_fps)
        if score >= diff_threshold and (last_t < 0.0 or ts - last_t >= 0.4):
            transitions.append({"timestamp_s": round(ts, 3), "diff_score": round(score, 4)})
            last_t = ts
        prev_f = curr_f
        prev_b = curr_b
    return transitions
