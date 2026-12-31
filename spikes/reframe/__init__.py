"""P0-08 Spike: Offline Subject Framing, Reframe Clamping, and Layout Rules."""

from .detector import (
    IgnoreBox,
    ShotDetection,
    detect_subject_boxes_for_video,
    detect_subjects_in_rgb,
)
from .reframe import (
    ClampedCrop,
    ShotCropDecision,
    SubjectBox,
    clamp_reframe,
    compute_shot_crop,
)

__all__ = [
    "ClampedCrop",
    "IgnoreBox",
    "ShotCropDecision",
    "ShotDetection",
    "SubjectBox",
    "clamp_reframe",
    "compute_shot_crop",
    "detect_subject_boxes_for_video",
    "detect_subjects_in_rgb",
]
