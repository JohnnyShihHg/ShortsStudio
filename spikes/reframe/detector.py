"""Lightweight offline CPU subject/saliency detector using ffmpeg + numpy."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .reframe import SubjectBox, merge_subject_boxes

REPO_ROOT = Path(__file__).resolve().parents[2]
BELOW_NORMAL_PRIORITY_CLASS = 0x00004000 if sys.platform == "win32" else 0


@dataclass(frozen=True)
class IgnoreBox:
    """Normalized [0..1] exclusion region (e.g. burned-in subtitle band or logo)."""

    x: float
    y: float
    w: float
    h: float


DEFAULT_IGNORE_BOXES: tuple[IgnoreBox, ...] = (
    # Bottom burned-in subtitle band
    IgnoreBox(x=0.0, y=0.78, w=1.0, h=0.22),
    # Top-right channel logo corner
    IgnoreBox(x=0.79, y=0.0, w=0.21, h=0.14),
)


@dataclass(frozen=True)
class ShotDetection:
    """Detected subject boxes for a time span [start_ms, end_ms]."""

    start_ms: int
    end_ms: int
    boxes: list[SubjectBox]
    union_box: SubjectBox | None
    elapsed_ms: float


def resolve_ffmpeg_exe() -> Path:
    """Locate ffmpeg.exe from env or bundled vendor/ffmpeg directory."""
    env_dir = os.environ.get("SHORTS_STUDIO_FFMPEG_DIR")
    if env_dir:
        cand = Path(env_dir) / "ffmpeg.exe"
        if cand.is_file():
            return cand
    vendor_cand = REPO_ROOT / "vendor" / "ffmpeg" / "ffmpeg.exe"
    if vendor_cand.is_file():
        return vendor_cand
    raise FileNotFoundError(f"ffmpeg.exe not found at {vendor_cand}")


def _build_valid_mask(height: int, width: int, ignore_boxes: tuple[IgnoreBox, ...]) -> np.ndarray:
    mask = np.ones((height, width), dtype=bool)
    for box in ignore_boxes:
        x0 = max(0, min(width, int(np.floor(box.x * width))))
        x1 = max(0, min(width, int(np.ceil((box.x + box.w) * width))))
        y0 = max(0, min(height, int(np.floor(box.y * height))))
        y1 = max(0, min(height, int(np.ceil((box.y + box.h) * height))))
        if x1 > x0 and y1 > y0:
            mask[y0:y1, x0:x1] = False
    return mask


def _box_blur_2d(arr: np.ndarray, radius: int) -> np.ndarray:
    """Fast 2D separable box blur via numpy cumulative sums (no scipy/cv2)."""
    if radius <= 0:
        return arr
    k = 2 * radius + 1
    padded = np.pad(arr, ((radius, radius), (radius, radius)), mode="edge")
    cs = np.cumsum(padded, axis=0, dtype=np.float32)
    cs = np.pad(cs, ((1, 0), (0, 0)), mode="constant")
    vert = (cs[k:, :] - cs[:-k, :]) / float(k)
    cs2 = np.cumsum(vert, axis=1, dtype=np.float32)
    cs2 = np.pad(cs2, ((0, 0), (1, 0)), mode="constant")
    horiz = (cs2[:, k:] - cs2[:, :-k]) / float(k)
    return horiz


def _contiguous_runs(active: np.ndarray, max_gap: int = 2) -> list[tuple[int, int]]:
    """Find contiguous True index intervals [start, end] merging gaps <= max_gap."""
    idx = np.flatnonzero(active)
    if idx.size == 0:
        return []
    runs: list[tuple[int, int]] = []
    start = int(idx[0])
    prev = int(idx[0])
    for cur_raw in idx[1:]:
        cur = int(cur_raw)
        if cur - prev - 1 <= max_gap:
            prev = cur
        else:
            runs.append((start, prev))
            start = cur
            prev = cur
    runs.append((start, prev))
    return runs


def detect_subjects_in_rgb(
    rgb: np.ndarray,
    ignore_boxes: tuple[IgnoreBox, ...] = DEFAULT_IGNORE_BOXES,
) -> list[SubjectBox]:
    """Detect salient foreground subject boxes from a uint8 RGB frame (H, W, 3)."""
    if rgb.ndim != 3 or rgb.shape[2] != 3:
        raise ValueError(f"Expected (H, W, 3) RGB array, got {rgb.shape}")

    h, w, _ = rgb.shape
    valid_mask = _build_valid_mask(h, w, ignore_boxes)
    if not np.any(valid_mask):
        return []

    img_f = rgb.astype(np.float32) / 255.0

    # Border mask inside valid region to estimate dominant background color
    border = np.zeros((h, w), dtype=bool)
    b_top = max(2, int(0.06 * h))
    b_side = max(2, int(0.05 * w))
    border[:b_top, :] = True
    border[:, :b_side] = True
    border[:, -b_side:] = True
    border &= valid_mask

    if np.any(border):
        bg_rgb = np.median(img_f[border], axis=0)
    else:
        bg_rgb = np.median(img_f[valid_mask], axis=0)

    # Cue 1: Euclidean RGB contrast against background estimate
    color_dist = np.linalg.norm(img_f - bg_rgb[None, None, :], axis=2) / np.sqrt(3.0)

    # Cue 2: Local edge/gradient energy (smoothed) for textured subjects
    gray = 0.299 * img_f[:, :, 0] + 0.587 * img_f[:, :, 1] + 0.114 * img_f[:, :, 2]
    gx = np.abs(np.diff(gray, axis=1, prepend=gray[:, :1]))
    gy = np.abs(np.diff(gray, axis=0, prepend=gray[:1, :]))
    grad = _box_blur_2d(gx + gy, radius=max(2, int(min(h, w) * 0.02)))
    grad_max = float(np.max(grad[valid_mask]))
    grad_norm = grad / max(grad_max, 1e-4) if grad_max > 0.03 else np.zeros_like(grad)

    saliency = (0.78 * color_dist + 0.22 * grad_norm) * valid_mask.astype(np.float32)

    valid_vals = saliency[valid_mask]
    peak = float(np.max(valid_vals))
    if peak < 0.08:
        return []

    bg_floor = float(np.percentile(valid_vals, 55))
    thr = max(0.14, bg_floor + 0.28 * (peak - bg_floor))
    fg = (saliency >= thr) & valid_mask

    min_col_pixels = max(3, int(0.05 * h))
    col_counts = fg.sum(axis=0)
    col_runs = _contiguous_runs(col_counts >= min_col_pixels, max_gap=max(1, int(0.015 * w)))

    min_width_px = max(4, int(0.04 * w))
    min_height_px = max(4, int(0.06 * h))

    boxes: list[SubjectBox] = []
    for c0, c1 in col_runs:
        run_w = c1 - c0 + 1
        if run_w < min_width_px:
            continue
        sub_fg = fg[:, c0 : c1 + 1]
        min_row_pixels = max(2, int(0.15 * run_w))
        row_counts = sub_fg.sum(axis=1)
        row_runs = _contiguous_runs(row_counts >= min_row_pixels, max_gap=max(1, int(0.02 * h)))
        if not row_runs:
            continue
        r0 = min(r[0] for r in row_runs)
        r1 = max(r[1] for r in row_runs)
        run_h = r1 - r0 + 1
        if run_h < min_height_px:
            continue

        patch_sal = float(np.mean(saliency[r0 : r1 + 1, c0 : c1 + 1]))
        boxes.append(
            SubjectBox(
                x=c0 / float(w),
                y=r0 / float(h),
                w=run_w / float(w),
                h=run_h / float(h),
                score=min(1.0, max(0.0, patch_sal)),
                label="subject",
            )
        )

    boxes.sort(key=lambda b: b.x)
    return boxes


def _extract_rgb_frame(
    ffmpeg_exe: Path,
    video_path: Path,
    timestamp_ms: int,
    analysis_w: int = 320,
    analysis_h: int = 180,
) -> np.ndarray:
    """Extract one downscaled RGB24 frame from video_path via ffmpeg pipe."""
    ts_sec = max(0.0, timestamp_ms / 1000.0)
    cmd = [
        str(ffmpeg_exe),
        "-hide_banner",
        "-loglevel",
        "error",
        "-threads",
        "2",
        "-ss",
        f"{ts_sec:.3f}",
        "-i",
        str(video_path),
        "-frames:v",
        "1",
        "-vf",
        f"scale={analysis_w}:{analysis_h}",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "pipe:1",
    ]
    res = subprocess.run(
        cmd,
        capture_output=True,
        check=True,
        creationflags=BELOW_NORMAL_PRIORITY_CLASS,
    )
    expected_bytes = analysis_w * analysis_h * 3
    if len(res.stdout) < expected_bytes:
        raise RuntimeError(
            f"ffmpeg returned {len(res.stdout)} bytes (< {expected_bytes}) at {ts_sec:.3f}s"
        )
    arr = np.frombuffer(res.stdout[:expected_bytes], dtype=np.uint8)
    return arr.reshape((analysis_h, analysis_w, 3))


def detect_subject_boxes_for_video(
    video_path: Path,
    shots: list[tuple[int, int]],
    ignore_boxes: tuple[IgnoreBox, ...] = DEFAULT_IGNORE_BOXES,
    analysis_w: int = 320,
    analysis_h: int = 180,
) -> list[ShotDetection]:
    """Detect subject bounding boxes for each (start_ms, end_ms) shot."""
    ffmpeg_exe = resolve_ffmpeg_exe()
    results: list[ShotDetection] = []
    for start_ms, end_ms in shots:
        t0 = time.perf_counter()
        mid_ms = (start_ms + end_ms) // 2
        rgb = _extract_rgb_frame(
            ffmpeg_exe,
            video_path,
            timestamp_ms=mid_ms,
            analysis_w=analysis_w,
            analysis_h=analysis_h,
        )
        boxes = detect_subjects_in_rgb(rgb, ignore_boxes=ignore_boxes)
        union_box = merge_subject_boxes(boxes)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        results.append(
            ShotDetection(
                start_ms=start_ms,
                end_ms=end_ms,
                boxes=boxes,
                union_box=union_box,
                elapsed_ms=elapsed_ms,
            )
        )
    return results
