"""Deterministic subject framing, clamping geometry, and fill vs fit_blur decision rules."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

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
class ClampedCrop:
    """Clamped normalized crop center and equivalent CapCut transform coordinates."""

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
    """Reframe decision for a shot: either fill or half-zoom fit_blur."""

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


def clamp_reframe(
    cx: float,
    cy: float,
    zoom: float = 1.0,
    src_w: int = 1920,
    src_h: int = 1080,
    dst_w: int = 1080,
    dst_h: int = 1920,
) -> ClampedCrop:
    """Clamp (cx, cy) so the target frame never exposes black bars in fill mode.

    For 16:9 -> 9:16 fill at zoom=1.0:
      scale = (16/9) / (9/16) = 256/81 ~= 3.1604938
      half_w = min(0.5, 0.5 / scale) = 81/512 ~= 0.158203125
      cx clamped to [0.158203125, 0.841796875]
      half_h = min(0.5, 0.5 / zoom) = 0.5 -> cy = 0.5
    """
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
    """Return the bounding union box of all subject boxes, or None if empty."""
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
        # Half-zoom foreground in 9:16 canvas uses scale = effective_fit_zoom (~2.0, NOT 1.0).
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

    # Single/narrow subject -> fill mode with clamped cx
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
