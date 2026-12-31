"""P0-09 spike pipeline: multi-segment concat, forced alignment, and dual-path SRT/Diff-OCR."""

from __future__ import annotations

import json
import os
import re
import struct
import subprocess
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np
import psutil

REPO_ROOT = Path(__file__).resolve().parents[2]
ENGINE_DIR = REPO_ROOT / "engine"
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

from shorts_studio.vendor.autosub.adapter import (  # noqa: E402
    AlignmentConfig,
    SubtitleItem,
    get_default_threads,
    resolve_resource,
)
from shorts_studio.vendor.autosub.aligner import align_script  # noqa: E402
from shorts_studio.vendor.autosub.asr_engine import (  # noqa: E402
    clear_recognizer_cache,
    run_asr,
)
from shorts_studio.vendor.autosub.txt_parser import decode_txt_bytes  # noqa: E402

_SRT_TIME_RE = re.compile(
    r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{3})"
)


def _creation_flags() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) | 0x00004000


def _ffmpeg_exe() -> Path:
    return resolve_resource("resources/bin/ffmpeg.exe")


def _ffprobe_exe() -> Path:
    ffmpeg = _ffmpeg_exe()
    probe = ffmpeg.parent / "ffprobe.exe"
    if probe.is_file():
        return probe
    return REPO_ROOT / "vendor" / "ffmpeg" / "ffprobe.exe"


def _rss_mb() -> float:
    return float(psutil.Process(os.getpid()).memory_info().rss) / (1024.0 * 1024.0)


def _parse_srt_ts(h: str, m: str, s: str, ms: str) -> float:
    return int(h) * 3600.0 + int(m) * 60.0 + int(s) + int(ms) / 1000.0


def parse_srt_file(srt_path: str | Path) -> list[SubtitleItem]:
    """Parse an SRT file instantly into SubtitleItem objects."""
    raw = Path(srt_path).read_bytes()
    text, _ = decode_txt_bytes(raw)
    text = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")

    items: list[SubtitleItem] = []
    for block in re.split(r"\n\s*\n", text.strip()):
        lines = [ln.strip() for ln in block.split("\n") if ln.strip()]
        if not lines:
            continue
        ts_idx = -1
        ts_match = None
        for idx, ln in enumerate(lines):
            m = _SRT_TIME_RE.search(ln)
            if m:
                ts_idx = idx
                ts_match = m
                break
        if ts_match is None:
            continue
        start_s = _parse_srt_ts(*ts_match.groups()[:4])
        end_s = _parse_srt_ts(*ts_match.groups()[4:])
        cue_text = "\n".join(lines[ts_idx + 1 :]).strip()
        items.append(
            SubtitleItem(
                index=len(items) + 1,
                enabled=True,
                start=round(start_s, 4),
                end=round(end_s, 4),
                text=cue_text,
                status="accurate",
                confidence=1.0,
            )
        )
    return items


def concat_audio_segments(
    paths: Sequence[str | Path],
    out_wav: str | Path,
    gap_ms: int = 180,
) -> Path:
    """Concatenate one or more audio files into a 16kHz mono PCM WAV with gap_ms silence."""
    src_paths = [Path(p) for p in paths]
    if not src_paths:
        raise ValueError("paths must not be empty")
    for p in src_paths:
        if not p.is_file():
            raise FileNotFoundError(f"Audio segment not found: {p}")

    dst = Path(out_wav)
    dst.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg = _ffmpeg_exe()

    if len(src_paths) == 1:
        cmd = [
            str(ffmpeg),
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-threads",
            "2",
            "-i",
            str(src_paths[0]),
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-c:a",
            "pcm_s16le",
            str(dst),
        ]
        subprocess.run(cmd, check=True, creationflags=_creation_flags())
        return dst

    cmd = [str(ffmpeg), "-y", "-hide_banner", "-loglevel", "error", "-threads", "2"]
    for p in src_paths:
        cmd.extend(["-i", str(p)])

    gap_s = max(0.0, float(gap_ms) / 1000.0)
    filter_parts: list[str] = []
    concat_inputs: list[str] = []
    for idx in range(len(src_paths)):
        filter_parts.append(
            f"[{idx}:a]aresample=16000,aformat=sample_fmts=s16:channel_layouts=mono[a{idx}]"
        )
        concat_inputs.append(f"[a{idx}]")
        if idx + 1 < len(src_paths) and gap_s > 0.0:
            filter_parts.append(f"aevalsrc=0:s=16000:c=mono:d={gap_s:.4f}[g{idx}]")
            concat_inputs.append(f"[g{idx}]")

    n_inputs = len(concat_inputs)
    filter_parts.append(f"{''.join(concat_inputs)}concat=n={n_inputs}:v=0:a=1[aout]")
    filter_complex = ";".join(filter_parts)

    cmd.extend(
        [
            "-filter_complex",
            filter_complex,
            "-map",
            "[aout]",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-c:a",
            "pcm_s16le",
            str(dst),
        ]
    )
    subprocess.run(cmd, check=True, creationflags=_creation_flags())
    return dst


def align_narration_lines(
    lines: Sequence[str],
    audio_path: str | Path,
    config: AlignmentConfig | None = None,
    cleanup_onnx: bool = True,
) -> tuple[list[SubtitleItem], dict[str, Any]]:
    """Run sherpa-onnx ASR + 2-layer forced alignment and return (items, stats)."""
    cfg = config or AlignmentConfig(max_threads=4)
    effective_threads = (
        max(1, min(4, int(cfg.num_threads)))
        if cfg.num_threads is not None
        else get_default_threads(min(4, cfg.max_threads))
    )
    bounded_cfg = AlignmentConfig(
        gap_fill_enabled=cfg.gap_fill_enabled,
        gap_threshold=cfg.gap_threshold,
        global_offset=cfg.global_offset,
        num_threads=effective_threads,
        max_threads=4,
        min_match_ratio=cfg.min_match_ratio,
        min_contiguous_hits=cfg.min_contiguous_hits,
    )

    baseline_rss = _rss_mb()
    peak_rss = baseline_rss
    t0 = time.perf_counter()

    asr_result = run_asr(audio_path, config=bounded_cfg)
    peak_rss = max(peak_rss, _rss_mb())

    items = align_script(list(lines), asr_result, config=bounded_cfg)
    peak_rss = max(peak_rss, _rss_mb())

    del asr_result
    if cleanup_onnx:
        clear_recognizer_cache()
    post_unload_rss = _rss_mb()
    elapsed_s = time.perf_counter() - t0

    return items, {
        "threads_used": effective_threads,
        "elapsed_s": round(elapsed_s, 3),
        "baseline_rss_mb": round(baseline_rss, 2),
        "peak_rss_mb": round(peak_rss, 2),
        "post_unload_rss_mb": round(post_unload_rss, 2),
    }


def _fast_mp4_duration(video_path: Path) -> float | None:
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
                            f.read(3)  # flags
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


def _probe_video(video_path: Path) -> tuple[int, int, float]:
    res = subprocess.run(
        [
            str(_ffprobe_exe()),
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(video_path),
        ],
        capture_output=True,
        text=True,
        check=True,
        creationflags=_creation_flags(),
    )
    data = json.loads(res.stdout)
    v_streams = [s for s in data.get("streams", []) if s.get("codec_type") == "video"]
    if not v_streams:
        raise RuntimeError(f"No video stream found in {video_path}")
    w = int(v_streams[0]["width"])
    h = int(v_streams[0]["height"])
    dur = float(data.get("format", {}).get("duration") or v_streams[0].get("duration") or 0.0)
    return w, h, dur


def detect_burned_sub_box(
    video_path: str | Path,
    num_samples: int = 10,
    band_y_min: float = 0.78,
    band_y_max: float = 0.95,
) -> dict[str, Any]:
    """Sample ~num_samples frames across video and localize burned subtitle {x, y, w, h}."""
    t0 = time.perf_counter()
    vpath = Path(video_path)
    dur = _fast_mp4_duration(vpath)
    if dur is None:
        _vw, _vh, dur = _probe_video(vpath)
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

    ffmpeg = _ffmpeg_exe()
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

    if len(timestamps) > 1:
        filter_parts.append(f"{''.join(stack_inputs)}vstack=inputs={len(timestamps)}[vout]")
        out_label = "[vout]"
    else:
        out_label = "[c0]"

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
    proc = subprocess.run(
        cmd,
        capture_output=True,
        check=True,
        creationflags=_creation_flags(),
    )
    frame_bytes = strip_h * strip_w
    expected_bytes = len(timestamps) * frame_bytes
    raw = proc.stdout[:expected_bytes]

    # Single-keyframe fallback (e.g. short synthetic clips with GOP > duration)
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
            fallback_cmd,
            capture_output=True,
            check=True,
            creationflags=_creation_flags(),
        )
        raw = fb_proc.stdout

    actual_frames = len(raw) // frame_bytes
    if actual_frames == 0:
        raise RuntimeError(f"Failed to sample frames from {vpath}")
    raw = raw[: actual_frames * frame_bytes]
    frames = np.frombuffer(raw, dtype=np.uint8).reshape(actual_frames, strip_h, strip_w)

    # Measure per-row subtitle glyph activity: horizontal edges + high luminance contrast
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
        r_min = int(active[0])
        r_max = int(active[-1])
        y0 = band_y_min + (float(r_min) / float(strip_h)) * band_h
        y1 = band_y_min + (float(r_max + 1) / float(strip_h)) * band_h
        pad = 0.025
        y_top = max(band_y_min, y0 - pad)
        y_bot = min(band_y_max, y1 + pad)
        box = {
            "x": 0.0,
            "y": round(y_top, 4),
            "w": 1.0,
            "h": round(max(0.06, y_bot - y_top), 4),
        }

    elapsed_s = time.perf_counter() - t0
    return {
        "burned_sub_box": box,
        "samples": actual_frames,
        "elapsed_s": round(elapsed_s, 3),
    }


def extract_longform_lines_path_a(
    master_path: str | Path,
    srt_path: str | Path,
    num_samples: int = 10,
) -> dict[str, Any]:
    """Path A: Instant SRT parse + bottom-band sampling for burned_sub_box."""
    t0 = time.perf_counter()
    srt_items = parse_srt_file(srt_path)
    box_info = detect_burned_sub_box(master_path, num_samples=num_samples)
    elapsed_s = time.perf_counter() - t0
    return {
        "source": "srt",
        "burned_sub_box": box_info["burned_sub_box"],
        "samples": box_info["samples"],
        "elapsed_s": round(elapsed_s, 3),
        "lines": [
            {
                "index": it.index,
                "start_ms": int(round((it.start or 0.0) * 1000.0)),
                "end_ms": int(round((it.end or 0.0) * 1000.0)),
                "text": it.text,
                "status": it.status,
            }
            for it in srt_items
        ],
    }


def detect_subtitle_strip_transitions(
    video_path: str | Path,
    sample_fps: float = 2.0,
    band_y_min: float = 0.78,
    band_y_max: float = 0.95,
    diff_threshold: float = 0.012,
) -> list[dict[str, Any]]:
    """Crop bottom subtitle strip and detect frame-diff transitions for Path B."""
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
        str(_ffmpeg_exe()),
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
    proc = subprocess.run(
        cmd,
        capture_output=True,
        check=True,
        creationflags=_creation_flags(),
    )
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


def extract_longform_lines_path_b(
    video_path: str | Path,
    script_lines: Sequence[str],
    sample_fps: float = 2.0,
    num_threads: int = 4,
) -> dict[str, Any]:
    """Path B: No-SRT fallback via bottom-strip diff transitions + sherpa-onnx ASR alignment."""
    effective_threads = max(1, min(4, int(num_threads)))
    box_info = detect_burned_sub_box(video_path, num_samples=10)
    transitions = detect_subtitle_strip_transitions(video_path, sample_fps=sample_fps)
    items, stats = align_narration_lines(
        script_lines,
        video_path,
        config=AlignmentConfig(num_threads=effective_threads, max_threads=4),
        cleanup_onnx=True,
    )
    return {
        "source": "asr",
        "threads_used": stats["threads_used"],
        "burned_sub_box": box_info["burned_sub_box"],
        "transitions": transitions,
        "stats": stats,
        "lines": [
            {
                "index": it.index,
                "start_ms": int(round(it.start * 1000.0)) if it.start is not None else None,
                "end_ms": int(round(it.end * 1000.0)) if it.end is not None else None,
                "text": it.text,
                "status": it.status,
                "confidence": it.confidence,
            }
            for it in items
        ],
    }
