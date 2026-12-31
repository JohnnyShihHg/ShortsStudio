"""Versioned JSON Schema loading, validation, and Pydantic v2 models."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path, PurePosixPath
from typing import Annotated, Any, Literal

import jsonschema
import yaml
from jsonschema import Draft202012Validator
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    model_validator,
)


def _resolve_schema_dir() -> Path:
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        cand = Path(meipass) / "schemas"
        if cand.is_dir():
            return cand
    if getattr(sys, "frozen", False):
        exe_parent = Path(sys.executable).resolve().parent
        for cand in (exe_parent.parent / "schemas", exe_parent / "schemas"):
            if cand.is_dir():
                return cand
    return Path(__file__).resolve().parents[3] / "schemas"


SCHEMA_DIR = _resolve_schema_dir()

SCHEMA_NAMES: tuple[str, ...] = (
    "project",
    "script",
    "narration",
    "voiceover",
    "timeline",
    "preferences",
    "workflow",
    "series",
    "media-index",
)

_ABS_PATH_RE = re.compile(r"^(?:[A-Za-z]:|[\\/])")


def _validate_relative_path(value: str) -> str:
    if not value or _ABS_PATH_RE.match(value):
        raise ValueError(f"Path must be relative, got: {value!r}")
    normalized = value.replace("\\", "/")
    if ".." in PurePosixPath(normalized).parts:
        raise ValueError(f"Path must not contain '..' traversal, got: {value!r}")
    return value


RelativePath = Annotated[str, Field(min_length=1), AfterValidator(_validate_relative_path)]


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _ExtensibleModel(BaseModel):
    model_config = ConfigDict(extra="allow")


# --- shared ---


class BlurBox(_StrictModel):
    y: float = Field(ge=0.0, le=1.0)
    h: float = Field(gt=0.0, le=1.0)


class NormalizedBox(_StrictModel):
    x: float = Field(ge=0.0, le=1.0)
    y: float = Field(ge=0.0, le=1.0)
    w: float = Field(gt=0.0, le=1.0)
    h: float = Field(gt=0.0, le=1.0)


# --- project.v1 ---


class RootRef(_StrictModel):
    root: str = Field(min_length=1)
    path: RelativePath


class WorkflowRef(_StrictModel):
    id: str = Field(min_length=1)
    version: int = Field(ge=1)
    params_override: dict[str, Any] = Field(default_factory=dict)


class SeriesRef(_StrictModel):
    id: str = Field(min_length=1)
    version: int = Field(ge=1)


class AssetProvenance(_StrictModel):
    tool: str | None = None
    prompt: str | None = None
    created_by: str | None = None
    request_id: str | None = None


class MediaAsset(_StrictModel):
    asset_id: str = Field(min_length=1)
    root: str = Field(min_length=1)
    path: RelativePath
    kind: Literal["master", "external_video", "still", "audio"]
    origin: Literal["master", "external", "ai_generated"]
    fingerprint: str | None = None
    duration_ms: int | None = Field(default=None, ge=0)
    width: int | None = Field(default=None, ge=1)
    height: int | None = Field(default=None, ge=1)
    fps: float | None = Field(default=None, gt=0)
    provenance: AssetProvenance | None = None


class StageState(_StrictModel):
    state: Literal["pending", "active", "done", "stale"]
    artifact: str | None = None


class SuggestedPrompt(_StrictModel):
    image_prompt: str | None = None
    veo_lite_prompt: str | None = None
    image_zh: str | None = None
    video_en: str | None = None


class AssetRequest(_StrictModel):
    request_id: str = Field(min_length=1)
    beat_id: str = Field(min_length=1)
    need: str = Field(min_length=1)
    duration_ms: int = Field(ge=1)
    aspect: Literal["9:16", "16:9", "1:1"]
    style: Literal["anime", "photoreal", "other"] | None = None
    reference_frames: list[RelativePath] = Field(default_factory=list)
    suggested_prompt: SuggestedPrompt | None = None
    status: Literal["open", "fulfilled", "cancelled"]


class ProjectV1(_StrictModel):
    schema_: Literal["project.v1"] = Field(alias="schema")
    id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    workflow: WorkflowRef
    series: SeriesRef
    media: list[MediaAsset]
    sources: dict[str, RootRef] | None = None
    stages: dict[str, StageState] = Field(min_length=1)
    asset_requests: list[AssetRequest] | None = None
    created_by: str = Field(min_length=1)
    app_version: str = Field(min_length=1)


# --- media-index.v1 ---


class MediaIndexV1(_StrictModel):
    schema_: Literal["media-index.v1"] = Field(alias="schema")
    index_id: str = Field(min_length=1)
    asset_id: str = Field(min_length=1)
    fingerprint: str = Field(min_length=1)
    proxy_ready: bool
    proxy_path: RelativePath | None = None
    lines_source: Literal["srt", "ocr", "asr", "none"]
    burned_sub_box: BlurBox | None = None
    shot_count: int = Field(ge=0)
    annotated_shot_count: int = Field(ge=0)
    updated_at: str = Field(min_length=1)


# --- script.v1 ---


class ScriptItem(_StrictModel):
    item_id: str = Field(min_length=1)
    type: Literal["visual", "dialogue", "sfx", "os", "text"]
    speaker: str | None = None
    text: str = Field(min_length=1)


class ScriptScene(_StrictModel):
    scene_id: str = Field(min_length=1)
    place: str | None = None
    time: str | None = None
    items: list[ScriptItem]


class ScriptAct(_StrictModel):
    act_id: str = Field(min_length=1)
    title: str
    scenes: list[ScriptScene]


class ScriptV1(_StrictModel):
    schema_: Literal["script.v1"] = Field(alias="schema")
    acts: list[ScriptAct]


# --- narration.v1 ---


class SourceSpan(_StrictModel):
    asset_id: str = Field(min_length=1)
    start_ms: int = Field(ge=0)
    end_ms: int = Field(ge=1)

    @model_validator(mode="after")
    def check_range(self) -> SourceSpan:
        if self.end_ms <= self.start_ms:
            raise ValueError(f"end_ms ({self.end_ms}) must be > start_ms ({self.start_ms})")
        return self


class LineProposal(_StrictModel):
    text: str = Field(min_length=1)
    reason: str | None = None


class NarrationLine(_StrictModel):
    line_id: str = Field(min_length=1)
    text: str = Field(min_length=1)
    caption_text: str | None = None
    source_span: SourceSpan | None = None
    proposal: LineProposal | None = None


class BeatProposal(_StrictModel):
    lines: list[NarrationLine] = Field(min_length=1)
    reason: str | None = None


class NarrationBeat(_StrictModel):
    beat_id: str = Field(min_length=1)
    role: Literal["hook", "setup", "rising", "twist", "cliffhanger"]
    lines: list[NarrationLine] = Field(min_length=1)
    picture_hint: str | None = None
    script_items: list[str] | None = None
    locked: bool = False
    hold_ms: int | None = Field(default=None, ge=0)
    proposal: BeatProposal | None = None


class SplitSuggestion(_StrictModel):
    recommended: bool
    reason: str
    ep1_end_beat_id: str | None = Field(default=None, min_length=1)
    estimated_ep1_ms: int | None = Field(default=None, ge=0)
    estimated_ep2_ms: int | None = Field(default=None, ge=0)


class NarrationV1(_StrictModel):
    schema_: Literal["narration.v1"] = Field(alias="schema")
    mode: Literal["condense_original", "rewrite_narration"] = "rewrite_narration"
    episode_part: int = Field(default=1, ge=1)
    based_on: dict[str, Any]
    target_ms: int = Field(default=55000, ge=1000)
    max_ms: int = Field(default=180000, ge=45000)
    voice: Literal["first_person", "third_person", "narrator"]
    beats: list[NarrationBeat] = Field(min_length=1)
    estimated_ms: int = Field(ge=0)
    split_suggestion: SplitSuggestion | None = None
    ai_reason: str | None = None


# --- voiceover.v1 ---


class VoiceoverBasedOn(_StrictModel):
    narration: str = Field(min_length=1)


class VoiceoverAudio(_StrictModel):
    root: str = Field(min_length=1)
    path: RelativePath
    duration_ms: int = Field(ge=1)
    source: Literal["import", "tts"]


class VoiceoverSegmentImport(_StrictModel):
    path: RelativePath
    duration_ms: int = Field(ge=1)
    order: int = Field(ge=0)


class AlignedLine(_StrictModel):
    line_id: str = Field(min_length=1)
    start_ms: int = Field(ge=0)
    end_ms: int = Field(ge=0)
    score: float = Field(ge=0.0, le=1.0)

    @model_validator(mode="after")
    def check_range(self) -> AlignedLine:
        if self.end_ms < self.start_ms:
            raise ValueError(f"end_ms ({self.end_ms}) must be >= start_ms ({self.start_ms})")
        return self


class AlignmentInfo(_StrictModel):
    engine: str = Field(min_length=1)
    lines: list[AlignedLine]


class AlignmentMismatch(_StrictModel):
    line_id: str = Field(min_length=1)
    kind: Literal["missing", "misread", "low_confidence", "extra"]
    detail: str


class VoiceoverV1(_StrictModel):
    schema_: Literal["voiceover.v1"] = Field(alias="schema")
    mode: Literal["condense_original", "rewrite_narration"] = "rewrite_narration"
    based_on: VoiceoverBasedOn
    audio: VoiceoverAudio | None = None
    segments_imported: list[VoiceoverSegmentImport] = Field(default_factory=list)
    alignment: AlignmentInfo
    mismatches: list[AlignmentMismatch]

    @model_validator(mode="after")
    def check_audio_for_mode(self) -> VoiceoverV1:
        if self.mode == "rewrite_narration" and self.audio is None:
            raise ValueError("audio is required when mode is 'rewrite_narration'")
        return self


# --- timeline.v1 ---


class CanvasFormat(_StrictModel):
    width: int = Field(ge=1)
    height: int = Field(ge=1)
    fps: float = Field(gt=0)


class MediaRangeSrc(_StrictModel):
    asset_id: str = Field(min_length=1)
    in_ms: int = Field(ge=0)
    out_ms: int = Field(ge=1)

    @model_validator(mode="after")
    def check_range(self) -> MediaRangeSrc:
        if self.out_ms <= self.in_ms:
            raise ValueError(f"out_ms ({self.out_ms}) must be > in_ms ({self.in_ms})")
        return self


class VoiceoverAudioRef(_StrictModel):
    kind: Literal["voiceover"]
    ref: str = Field(min_length=1)


class CropKey(_StrictModel):
    t: int = Field(ge=0)
    cx: float = Field(ge=0.0, le=1.0)
    cy: float = Field(ge=0.0, le=1.0)
    zoom: float = Field(gt=0.0)


class CropShot(_StrictModel):
    shot_id: str = Field(min_length=1)
    in_ms: int = Field(ge=0)
    out_ms: int = Field(ge=1)
    layout: Literal["fill", "fit_blur", "fit_black"] | None = None
    cx: float = Field(ge=0.0, le=1.0)
    cy: float = Field(ge=0.0, le=1.0)
    zoom: float = Field(gt=0.0)
    fit_zoom: float | None = Field(default=None, ge=1.0, le=3.5)

    @model_validator(mode="after")
    def check_range(self) -> CropShot:
        if self.out_ms <= self.in_ms:
            raise ValueError(f"out_ms ({self.out_ms}) must be > in_ms ({self.in_ms})")
        return self


class CropSpec(_StrictModel):
    mode: Literal["center", "manual", "keyframes", "shots"]
    cx: float | None = Field(default=None, ge=0.0, le=1.0)
    cy: float | None = Field(default=None, ge=0.0, le=1.0)
    zoom: float | None = Field(default=None, gt=0.0)
    keys: list[CropKey] | None = None
    shots: list[CropShot] | None = None

    @model_validator(mode="after")
    def check_mode_fields(self) -> CropSpec:
        if self.mode == "manual":
            if self.cx is None or self.cy is None or self.zoom is None:
                raise ValueError("CropSpec with mode='manual' requires cx, cy, and zoom")
        elif self.mode == "keyframes":
            if not self.keys:
                raise ValueError("CropSpec with mode='keyframes' requires non-empty keys")
            for idx in range(1, len(self.keys)):
                if self.keys[idx].t < self.keys[idx - 1].t:
                    raise ValueError(
                        "CropSpec keyframes 't' values must be monotonically increasing"
                    )
        elif self.mode == "shots":
            if not self.shots:
                raise ValueError("CropSpec with mode='shots' requires non-empty shots")
            for idx in range(1, len(self.shots)):
                if self.shots[idx].in_ms != self.shots[idx - 1].out_ms:
                    raise ValueError(
                        f"CropSpec shots must be gapless: shot[{idx}].in_ms "
                        f"({self.shots[idx].in_ms}) != shot[{idx - 1}].out_ms "
                        f"({self.shots[idx - 1].out_ms})"
                    )
        return self


class VideoFx(_StrictModel):
    sub_blur: Literal["auto", "off", "manual"]
    blur_box: BlurBox | None = None


class ClipCandidate(_StrictModel):
    asset_id: str = Field(min_length=1)
    in_ms: int = Field(ge=0)
    out_ms: int = Field(ge=1)
    score: float
    reason: str | None = None
    tags: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def check_range(self) -> ClipCandidate:
        if self.out_ms <= self.in_ms:
            raise ValueError(f"out_ms ({self.out_ms}) must be > in_ms ({self.in_ms})")
        return self


class ClipProposal(_StrictModel):
    src: MediaRangeSrc
    layout: str | None = None
    reason: str | None = None


class VideoClip(_StrictModel):
    clip_id: str = Field(min_length=1)
    beat_id: str | None = None
    covers: list[str] | None = None
    at_ms: int | None = Field(default=None, ge=0)
    src: MediaRangeSrc
    speed: float = Field(default=1.0, gt=0.0, le=4.0)
    layout: Literal["fill", "fit_blur", "fit_black"]
    fit_zoom: float | None = Field(default=None, ge=1.0, le=3.5)
    crop: CropSpec
    candidates: list[ClipCandidate] = Field(default_factory=list)
    proposal: ClipProposal | None = None
    fx: VideoFx
    locked: bool
    by: Literal["ai", "user", "system"]
    reason: str | None = None


AudioClipSrc = Annotated[
    VoiceoverAudioRef | RootRef | MediaRangeSrc,
    Field(union_mode="left_to_right"),
]


class AudioClip(_StrictModel):
    clip_id: str = Field(min_length=1)
    src: AudioClipSrc
    at_ms: int = Field(ge=0)
    gain_db: float | None = None
    duck_under: str | None = None
    fade_in_ms: int = Field(default=0, ge=0)
    fade_out_ms: int = Field(default=0, ge=0)


class CaptionTrackRef(_StrictModel):
    from_: str = Field(alias="from", min_length=1)
    style: str = Field(min_length=1)


class TimelineTracks(_StrictModel):
    V1: list[VideoClip]
    V2: list[VideoClip]
    A1: list[AudioClip]
    A2: list[AudioClip]
    A3: list[AudioClip]
    T: list[CaptionTrackRef]


class ClipLink(_StrictModel):
    link_id: str = Field(min_length=1)
    clip_ids: list[str] = Field(min_length=2)


class TimelineUiState(_StrictModel):
    selected: list[str]
    playhead_ms: int = Field(ge=0)


class TimelineV1(_StrictModel):
    schema_: Literal["timeline.v1"] = Field(alias="schema")
    version: int = Field(ge=0)
    based_on: dict[str, Any]
    format: CanvasFormat
    tracks: TimelineTracks
    links: list[ClipLink] | None = None
    ui: TimelineUiState

    @model_validator(mode="after")
    def check_track_invariants(self) -> TimelineV1:
        for clip in self.tracks.V1:
            if clip.crop.mode == "shots":
                shots = clip.crop.shots
                assert shots  # guaranteed by CropSpec validator
                if shots[0].in_ms != clip.src.in_ms:
                    raise ValueError(
                        f"V1 clip {clip.clip_id}: shots[0].in_ms ({shots[0].in_ms}) "
                        f"must equal src.in_ms ({clip.src.in_ms})"
                    )
                if shots[-1].out_ms != clip.src.out_ms:
                    raise ValueError(
                        f"V1 clip {clip.clip_id}: shots[-1].out_ms ({shots[-1].out_ms}) "
                        f"must equal src.out_ms ({clip.src.out_ms})"
                    )
        for clip in self.tracks.V2:
            if clip.at_ms is None:
                raise ValueError(f"V2 clip {clip.clip_id} must define at_ms")
        return self


# --- preferences.v1 ---


class PreferenceTarget(_StrictModel):
    role: Literal["hook", "setup", "rising", "twist", "cliffhanger"] | None = None
    field: str | None = Field(default=None, min_length=1)
    value: str | None = Field(default=None, min_length=1)


class PreferenceEvidence(_StrictModel):
    samples: int | None = Field(default=None, ge=0)
    projects: int | None = Field(default=None, ge=0)
    lift: float | None = Field(default=None, ge=0.0)
    note: str | None = None


class PreferenceRule(_StrictModel):
    rule_id: str = Field(min_length=1)
    kind: Literal["explicit", "statistical"]
    status: Literal["observing", "pending_confirmation", "confirmed", "retired"]
    description: str | None = None
    target: PreferenceTarget
    evidence: PreferenceEvidence
    created_at: str | None = None
    updated_at: str = Field(min_length=1)


class NarrationExample(_StrictModel):
    before: str = Field(min_length=1)
    after: str = Field(min_length=1)
    project: str = Field(min_length=1)
    ts: str = Field(min_length=1)


class PacingStats(_StrictModel):
    median_shot_ms_by_role: dict[str, float] | None = None
    fit_blur_ratio: float | None = Field(default=None, ge=0.0, le=1.0)


class PreferencesV1(_StrictModel):
    schema_: Literal["preferences.v1"] = Field(alias="schema")
    scope: Literal["global", "series", "creator", "project"]
    scope_id: str = Field(min_length=1)
    rules: list[PreferenceRule]
    narration_examples: list[NarrationExample]
    pacing_stats: PacingStats | None = None


# --- workflow.v1 ---


class WorkflowParams(_ExtensibleModel):
    target_ms: int = Field(ge=1000)
    max_ms: int = Field(default=180000, ge=45000)
    tolerance_ms: int = Field(ge=0)
    taxonomy: str = Field(min_length=1)
    narration_skill: str = Field(min_length=1)
    pacing: Literal["fast", "standard", "relaxed"]
    outputs: list[Literal["capcut_draft", "video_9x16", "srt"]] = Field(
        default_factory=lambda: ["capcut_draft", "video_9x16", "srt"]
    )


class BackgroundStage(_StrictModel):
    stage: str = Field(min_length=1)


class WorkflowStageDef(_StrictModel):
    id: str = Field(min_length=1)
    stage: str = Field(min_length=1)
    owner: Literal["human", "ai", "human_with_ai", "system"]
    gate: Literal["none", "review", "approve"] = "none"
    params: dict[str, Any] | None = None


class WorkflowButton(_StrictModel):
    id: str = Field(min_length=1)
    label: str = Field(min_length=1)
    prompt: str = Field(min_length=1)


class WorkflowV1(_StrictModel):
    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    schema_: Literal[1] = Field(alias="schema")
    series: str = Field(min_length=1)
    params: WorkflowParams
    background: list[BackgroundStage] | None = None
    stages: list[WorkflowStageDef] | None = None
    buttons: dict[str, list[WorkflowButton]] = Field(default_factory=dict)


# --- series.v1 ---


class PacingPreset(_StrictModel):
    avg_shot_ms: int = Field(ge=300)
    max_shot_ms: int = Field(ge=500)


class SeriesPacingPresets(_StrictModel):
    fast: PacingPreset
    standard: PacingPreset
    relaxed: PacingPreset


class SeriesPacing(_StrictModel):
    default: Literal["fast", "standard", "relaxed"]
    presets: SeriesPacingPresets


class CapcutTransform(_StrictModel):
    scale: float = Field(gt=0)
    x: float
    y: float


class LogoOverlay(_StrictModel):
    file: str | None
    enabled_default: bool = True
    capcut: CapcutTransform


class SeriesOverlays(_StrictModel):
    logo: LogoOverlay


class BurnedSubMask(_StrictModel):
    detect: Literal["auto", "fixed", "off"]
    fallback: BlurBox
    treatment: Literal["blur", "mask", "none"]


class BurnedLogoMask(_StrictModel):
    detect: Literal["auto", "fixed", "off"]
    fallback: NormalizedBox
    treatment: Literal["blur", "mask", "none"]


class SeriesSourceMasks(_StrictModel):
    burned_sub: BurnedSubMask
    burned_logo: BurnedLogoMask | None = None


class LayoutDefaults(_StrictModel):
    fit_blur_scale: float = Field(default=2.0, ge=1.0, le=3.5)
    min_bg_scale: float = Field(default=3.1605, gt=0.0)
    bg_blur_value: float = Field(default=0.5, ge=0.0, le=1.0)
    sub_blur_value: float = Field(default=0.5, ge=0.0, le=1.0)
    free_capcut_mode: bool = True


class CapcutPosition(_StrictModel):
    x: float
    y: float


class SeriesCaptions(_ExtensibleModel):
    font: str = Field(min_length=1)
    size_capcut: float = Field(gt=0)
    bold: bool
    style_preset: int = Field(ge=1)
    scale_range: tuple[float, float] | None = None
    position_capcut: CapcutPosition
    bubble_style: dict[str, Any] | None = None


class SeriesEndCard(_StrictModel):
    file: str | None
    duration_ms: int = Field(ge=0)


class SeriesAudio(_StrictModel):
    narration_lufs: float
    bgm_duck_db: float


class SeriesV1(_StrictModel):
    id: str = Field(min_length=1)
    version: Literal[1]
    canvas: CanvasFormat
    target_ms: int = Field(default=55000, ge=1000)
    pacing: SeriesPacing
    overlays: SeriesOverlays
    source_masks: SeriesSourceMasks
    layout_defaults: LayoutDefaults = Field(default_factory=LayoutDefaults)
    captions: SeriesCaptions
    end_card: SeriesEndCard
    audio: SeriesAudio


MODEL_MAP: dict[tuple[str, int], type[BaseModel]] = {
    ("project", 1): ProjectV1,
    ("script", 1): ScriptV1,
    ("narration", 1): NarrationV1,
    ("voiceover", 1): VoiceoverV1,
    ("timeline", 1): TimelineV1,
    ("preferences", 1): PreferencesV1,
    ("workflow", 1): WorkflowV1,
    ("series", 1): SeriesV1,
    ("media-index", 1): MediaIndexV1,
}


def load_schema(name: str, version: int = 1) -> dict[str, Any]:
    """Load a JSON Schema document from schemas/<name>.v<version>.json."""
    path = SCHEMA_DIR / f"{name}.v{version}.json"
    if not path.is_file():
        raise FileNotFoundError(f"Schema not found: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def validate_json(data: Any, name: str, version: int = 1) -> None:
    """Validate arbitrary JSON-compatible data against the named schema."""
    schema = load_schema(name, version=version)
    Draft202012Validator.check_schema(schema)
    jsonschema.validate(instance=data, schema=schema, cls=Draft202012Validator)


def parse_schema(data: Any, name: str, version: int = 1) -> BaseModel:
    """Validate data via JSON Schema and parse into its typed Pydantic v2 model."""
    validate_json(data, name, version=version)
    model_cls = MODEL_MAP.get((name, version))
    if model_cls is None:
        raise ValueError(f"No Pydantic model registered for {name}.v{version}")
    return model_cls.model_validate(data)


def load_yaml_and_parse(path: Path, name: str, version: int = 1) -> BaseModel:
    """Load a YAML file and validate/parse it against the given schema."""
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return parse_schema(data, name, version=version)
