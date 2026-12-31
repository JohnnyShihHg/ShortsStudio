"""Offline CPU subject saliency detection and deterministic reframe geometry (P1-09)."""

from __future__ import annotations

import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import numpy as np

from shorts_studio.media._proc import SUBPROCESS_FLAGS, resolve_ffmpeg_exe

DEFAULT_FIT_ZOOM = 2.0
FIT_ZOOM_MIN = 1.6
FIT_ZOOM_MAX = 2.4
WIDE_WIDTH_THRESHOLD = 0.42
MULTI_SPREAD_THRESHOLD = 0.45


@dataclass(frozen=True)
class SubjectBox:
    """Normalized [0..1] bounding box of a detected subject."""

    x: float
    y: float
    w: float
    h: float
    score: float = 1.0
    label: str = "subject"

    @property
    def x2(self) -> float:
        return self.x + self.w

    @property
    def y2(self) -> float:
        return self.y + self.h

    @property
    def cx(self) -> float:
        return self.x + self.w * 0.5

    @property
    def cy(self) -> float:
        return self.y + self.h * 0.5

    @property
    def area(self) -> float:
        return max(0.0, self.w) * max(0.0, self.h)


@dataclass(frozen=True)
class IgnoreBox:
    """Normalized [0..1] exclusion region (burned subtitle strip, corner logo)."""

    x: float
    y: float
    w: float
    h: float


DEFAULT_IGNORE_BOXES: tuple[IgnoreBox, ...] = (
    IgnoreBox(x=0.0, y=0.78, w=1.0, h=0.22),
    IgnoreBox(x=0.79, y=0.0, w=0.21, h=0.14),
)


@dataclass(frozen=True)
class ClampedCrop:
    """Clamped normalized crop center and CapCut transform coordinates."""

    cx: float
    cy: float
    zoom: float
    scale: float
    half_w: float
    half_h: float
    transform_x: float
    transform_y: float


@dataclass(frozen=True)
class ShotCropDecision:
    """Reframe decision for a shot: fill or half-zoom fit_blur."""

    layout: Literal["fill", "fit_blur"]
    cx: float
    cy: float
    zoom: float
    fit_zoom: float | None
    scale: float
    transform_x: float
    transform_y: float
    union_width: float
    spread: float
    reason: str


@dataclass(frozen=True)
class ShotDetection:
    """Detected subject boxes for a time span [start_ms, end_ms]."""

    start_ms: int
    end_ms: int
    boxes: list[SubjectBox]
    union_box: SubjectBox | None
    elapsed_ms: float


def clamp_reframe(
    cx: float,
    cy: float,
    zoom: float = 1.0,
    src_w: int = 1920,
    src_h: int = 1080,
    dst_w: int = 1080,
    dst_h: int = 1920,
) -> ClampedCrop:
    """Clamp (cx, cy) so target 9:16 frame never exposes black bars in fill mode."""
    if zoom <= 0:
        raise ValueError(f"zoom must be > 0, got {zoom}")
    if src_w <= 0 or src_h <= 0 or dst_w <= 0 or dst_h <= 0:
        raise ValueError("Source and destination dimensions must be positive")

    src_ar = src_w / src_h
    dst_ar = dst_w / dst_h
    scale = (src_ar / dst_ar) * zoom

    half_w = min(0.5, 0.5 / scale)
    half_h = min(0.5, 0.5 / ((dst_ar / src_ar) * scale))

    clamped_cx = max(half_w, min(1.0 - half_w, float(cx)))
    clamped_cy = max(half_h, min(1.0 - half_h, float(cy)))

    transform_x = -2.0 * scale * (clamped_cx - 0.5)
    transform_y = 2.0 * zoom * (clamped_cy - 0.5)

    return ClampedCrop(
        cx=clamped_cx,
        cy=clamped_cy,
        zoom=float(zoom),
        scale=scale,
        half_w=half_w,
        half_h=half_h,
        transform_x=transform_x,
        transform_y=transform_y,
    )


def merge_subject_boxes(boxes: list[SubjectBox]) -> SubjectBox | None:
    """Return bounding union box of all subject boxes, or None if empty."""
    if not boxes:
        return None
    min_x = max(0.0, min(b.x for b in boxes))
    min_y = max(0.0, min(b.y for b in boxes))
    max_x = min(1.0, max(b.x2 for b in boxes))
    max_y = min(1.0, max(b.y2 for b in boxes))
    avg_score = sum(b.score for b in boxes) / len(boxes)
    return SubjectBox(
        x=min_x,
        y=min_y,
        w=max(0.0, max_x - min_x),
        h=max(0.0, max_y - min_y),
        score=avg_score,
        label="union",
    )


def compute_shot_crop(
    subject_boxes: list[SubjectBox],
    src_w: int = 1920,
    src_h: int = 1080,
    dst_w: int = 1080,
    dst_h: int = 1920,
    fit_zoom: float = DEFAULT_FIT_ZOOM,
    width_threshold: float = WIDE_WIDTH_THRESHOLD,
    spread_threshold: float = MULTI_SPREAD_THRESHOLD,
) -> ShotCropDecision:
    """Decide fill vs half-zoom fit_blur (scale ~= 2.0) and compute clamped crop."""
    if not subject_boxes:
        clamped = clamp_reframe(
            0.5, 0.5, zoom=1.0, src_w=src_w, src_h=src_h, dst_w=dst_w, dst_h=dst_h
        )
        return ShotCropDecision(
            layout="fill",
            cx=clamped.cx,
            cy=clamped.cy,
            zoom=clamped.zoom,
            fit_zoom=None,
            scale=clamped.scale,
            transform_x=clamped.transform_x,
            transform_y=clamped.transform_y,
            union_width=0.0,
            spread=0.0,
            reason="no_subject_fallback_center",
        )

    union = merge_subject_boxes(subject_boxes)
    assert union is not None
    centers_x = [b.cx for b in subject_boxes]
    spread = (max(centers_x) - min(centers_x)) if len(subject_boxes) >= 2 else 0.0

    is_wide = union.w >= width_threshold
    is_multi_spread = len(subject_boxes) >= 2 and spread > spread_threshold

    if is_wide or is_multi_spread:
        effective_fit_zoom = max(FIT_ZOOM_MIN, min(FIT_ZOOM_MAX, float(fit_zoom)))
        half_w_fit = min(0.5, 0.5 / effective_fit_zoom)
        clamped_cx = max(half_w_fit, min(1.0 - half_w_fit, union.cx))
        transform_x = -2.0 * effective_fit_zoom * (clamped_cx - 0.5)
        reason = (
            f"multi_subject_spread={spread:.3f}>{spread_threshold}"
            if is_multi_spread
            else f"wide_subject_w={union.w:.3f}>={width_threshold}"
        )
        return ShotCropDecision(
            layout="fit_blur",
            cx=clamped_cx,
            cy=0.5,
            zoom=1.0,
            fit_zoom=effective_fit_zoom,
            scale=effective_fit_zoom,
            transform_x=transform_x,
            transform_y=0.0,
            union_width=union.w,
            spread=spread,
            reason=reason,
        )

    total_weight = sum(max(1e-6, b.area * b.score) for b in subject_boxes)
    weighted_cx = sum(b.cx * max(1e-6, b.area * b.score) for b in subject_boxes) / total_weight
    weighted_cy = sum(b.cy * max(1e-6, b.area * b.score) for b in subject_boxes) / total_weight

    clamped = clamp_reframe(
        weighted_cx,
        weighted_cy,
        zoom=1.0,
        src_w=src_w,
        src_h=src_h,
        dst_w=dst_w,
        dst_h=dst_h,
    )
    return ShotCropDecision(
        layout="fill",
        cx=clamped.cx,
        cy=clamped.cy,
        zoom=clamped.zoom,
        fit_zoom=None,
        scale=clamped.scale,
        transform_x=clamped.transform_x,
        transform_y=clamped.transform_y,
        union_width=union.w,
        spread=spread,
        reason=f"narrow_subject_w={union.w:.3f}<{width_threshold}",
    )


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
    if radius <= 0:
        return arr
    k = 2 * radius + 1
    padded = np.pad(arr, ((radius, radius), (radius, radius)), mode="edge")
    cs = np.cumsum(padded, axis=0, dtype=np.float32)
    cs = np.pad(cs, ((1, 0), (0, 0)), mode="constant")
    vert = (cs[k:, :] - cs[:-k, :]) / float(k)
    cs2 = np.cumsum(vert, axis=1, dtype=np.float32)
    cs2 = np.pad(cs2, ((0, 0), (1, 0)), mode="constant")
    return (cs2[:, k:] - cs2[:, :-k]) / float(k)


def _contiguous_runs(active: np.ndarray, max_gap: int = 2) -> list[tuple[int, int]]:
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
    border = np.zeros((h, w), dtype=bool)
    b_top = max(2, int(0.06 * h))
    b_side = max(2, int(0.05 * w))
    border[:b_top, :] = True
    border[:, :b_side] = True
    border[:, -b_side:] = True
    border &= valid_mask

    bg_rgb = (
        np.median(img_f[border], axis=0) if np.any(border) else np.median(img_f[valid_mask], axis=0)
    )
    color_dist = np.linalg.norm(img_f - bg_rgb[None, None, :], axis=2) / np.sqrt(3.0)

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
    col_runs = _contiguous_runs(fg.sum(axis=0) >= min_col_pixels, max_gap=max(1, int(0.015 * w)))
    min_width_px = max(4, int(0.04 * w))
    min_height_px = max(4, int(0.06 * h))

    boxes: list[SubjectBox] = []
    for c0, c1 in col_runs:
        run_w = c1 - c0 + 1
        if run_w < min_width_px:
            continue
        sub_fg = fg[:, c0 : c1 + 1]
        min_row_pixels = max(2, int(0.15 * run_w))
        row_runs = _contiguous_runs(
            sub_fg.sum(axis=1) >= min_row_pixels, max_gap=max(1, int(0.02 * h))
        )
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
    res = subprocess.run(cmd, capture_output=True, check=True, creationflags=SUBPROCESS_FLAGS)
    expected_bytes = analysis_w * analysis_h * 3
    if len(res.stdout) < expected_bytes:
        raise RuntimeError(f"ffmpeg returned {len(res.stdout)} bytes at {ts_sec:.3f}s")
    return np.frombuffer(res.stdout[:expected_bytes], dtype=np.uint8).reshape(
        (analysis_h, analysis_w, 3)
    )


def detect_subject_boxes_for_video(
    video_path: str | Path,
    shots: list[tuple[int, int]],
    ignore_boxes: tuple[IgnoreBox, ...] = DEFAULT_IGNORE_BOXES,
    analysis_w: int = 320,
    analysis_h: int = 180,
) -> list[ShotDetection]:
    """Detect subject bounding boxes at the midpoint of each (start_ms, end_ms) shot."""
    ffmpeg_exe = resolve_ffmpeg_exe()
    vpath = Path(video_path)
    results: list[ShotDetection] = []
    for start_ms, end_ms in shots:
        t0 = time.perf_counter()
        mid_ms = (start_ms + end_ms) // 2
        rgb = _extract_rgb_frame(
            ffmpeg_exe,
            vpath,
            timestamp_ms=mid_ms,
            analysis_w=analysis_w,
            analysis_h=analysis_h,
        )
        boxes = detect_subjects_in_rgb(rgb, ignore_boxes=ignore_boxes)
        union_box = merge_subject_boxes(boxes)
        results.append(
            ShotDetection(
                start_ms=start_ms,
                end_ms=end_ms,
                boxes=boxes,
                union_box=union_box,
                elapsed_ms=(time.perf_counter() - t0) * 1000.0,
            )
        )
    return results
