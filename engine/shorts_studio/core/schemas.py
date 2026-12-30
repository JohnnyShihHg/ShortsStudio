"""Versioned JSON Schema loading, validation, and Pydantic v2 models."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Annotated, Any, Literal

import jsonschema
import yaml
from jsonschema import Draft202012Validator
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

SCHEMA_DIR = Path(__file__).resolve().parents[3] / "schemas"

SCHEMA_NAMES: tuple[str, ...] = (
    "project",
    "script",
    "narration",
    "voiceover",
    "timeline",
    "preferences",
    "workflow",
    "stage-manifest",
    "series",
)

_ABS_PATH_RE = re.compile(r"^(?:[A-Za-z]:|[\\/])")


def _validate_relative_path(value: str) -> str:
    if not value or _ABS_PATH_RE.match(value):
        raise ValueError(f"Path must be relative, got: {value!r}")
    return value


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _ExtensibleModel(BaseModel):
    model_config = ConfigDict(extra="allow")


# --- project.v1 ---


class RootRef(_StrictModel):
    root: str = Field(min_length=1)
    path: str = Field(min_length=1)

    @field_validator("path")
    @classmethod
    def check_relative_path(cls, value: str) -> str:
        return _validate_relative_path(value)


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
    path: str = Field(min_length=1)
    kind: Literal["master", "external_video", "still", "audio"]
    origin: Literal["master", "external", "ai_generated"]
    fingerprint: str | None = None
    duration_ms: int | None = Field(default=None, ge=0)
    width: int | None = Field(default=None, ge=1)
    height: int | None = Field(default=None, ge=1)
    fps: float | None = Field(default=None, gt=0)
    provenance: AssetProvenance | None = None

    @field_validator("path")
    @classmethod
    def check_relative_path(cls, value: str) -> str:
        return _validate_relative_path(value)


class StageState(_StrictModel):
    state: Literal["pending", "active", "review", "done", "stale"]
    artifact: str | None = None


class SuggestedPrompt(_StrictModel):
    video_en: str | None = None
    image_zh: str | None = None


class AssetRequest(_StrictModel):
    request_id: str = Field(min_length=1)
    beat_id: str = Field(min_length=1)
    need: str = Field(min_length=1)
    duration_ms: int = Field(ge=1)
    aspect: Literal["9:16", "16:9", "1:1"]
    style: Literal["anime", "photoreal", "other"] | None = None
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


class NarrationLine(_StrictModel):
    line_id: str = Field(min_length=1)
    text: str = Field(min_length=1)


class NarrationBeat(_StrictModel):
    beat_id: str = Field(min_length=1)
    role: Literal["hook", "setup", "rising", "twist", "cliffhanger"]
    lines: list[NarrationLine] = Field(min_length=1)
    picture_hint: str | None = None
    script_items: list[str] | None = None
    locked: bool = False
    hold_ms: int | None = Field(default=None, ge=0)


class NarrationV1(_StrictModel):
    schema_: Literal["narration.v1"] = Field(alias="schema")
    based_on: dict[str, Any]
    target_ms: int = Field(ge=1000)
    voice: Literal["first_person", "third_person", "narrator"]
    beats: list[NarrationBeat] = Field(min_length=1)
    estimated_ms: int = Field(ge=0)
    ai_reason: str | None = None


# --- voiceover.v1 ---


class VoiceoverBasedOn(_StrictModel):
    narration: str = Field(min_length=1)


class VoiceoverAudio(_StrictModel):
    root: str = Field(min_length=1)
    path: str = Field(min_length=1)
    duration_ms: int = Field(ge=1)
    source: Literal["import", "tts"]

    @field_validator("path")
    @classmethod
    def check_relative_path(cls, value: str) -> str:
        return _validate_relative_path(value)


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
    based_on: VoiceoverBasedOn
    audio: VoiceoverAudio
    alignment: AlignmentInfo
    mismatches: list[AlignmentMismatch]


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


class PerShotCrop(_StrictModel):
    in_ms: int = Field(ge=0)
    out_ms: int = Field(ge=1)
    cx: float = Field(ge=0.0, le=1.0)
    cy: float = Field(ge=0.0, le=1.0)
    zoom: float = Field(gt=0.0)

    @model_validator(mode="after")
    def check_range(self) -> PerShotCrop:
        if self.out_ms <= self.in_ms:
            raise ValueError(f"out_ms ({self.out_ms}) must be > in_ms ({self.in_ms})")
        return self


class CropSpec(_StrictModel):
    mode: Literal["center", "manual", "keyframes", "per_shot"]
    cx: float | None = Field(default=None, ge=0.0, le=1.0)
    cy: float | None = Field(default=None, ge=0.0, le=1.0)
    zoom: float | None = Field(default=None, gt=0.0)
    keys: list[CropKey] | None = None
    per_shot: list[PerShotCrop] | None = None


class BlurBox(_StrictModel):
    y: float = Field(ge=0.0, le=1.0)
    h: float = Field(gt=0.0, le=1.0)


class VideoFx(_StrictModel):
    sub_blur: Literal["auto", "off", "manual"]
    blur_box: BlurBox | None = None


class VideoClip(_StrictModel):
    clip_id: str = Field(min_length=1)
    beat_id: str | None = None
    covers: list[str] | None = None
    at_ms: int | None = Field(default=None, ge=0)
    src: MediaRangeSrc
    layout: Literal["fill", "fit_blur", "fit_black"]
    crop: CropSpec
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
    tolerance_ms: int = Field(ge=0)
    taxonomy: str = Field(min_length=1)
    narration_skill: str = Field(min_length=1)
    pacing: Literal["fast", "standard", "relaxed"]


class BackgroundStage(_StrictModel):
    stage: str = Field(min_length=1)


class WorkflowStageDef(_StrictModel):
    id: str = Field(min_length=1)
    stage: str = Field(min_length=1)
    owner: Literal["human", "ai", "human_with_ai", "system"]
    gate: Literal["none", "review", "approve"]
    params: dict[str, Any] | None = None


class WorkflowV1(_StrictModel):
    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    schema_: Literal[1] = Field(alias="schema")
    series: str = Field(min_length=1)
    params: WorkflowParams
    background: list[BackgroundStage] | None = None
    stages: list[WorkflowStageDef] = Field(min_length=1)


# --- stage-manifest.v1 ---


class StageButton(_StrictModel):
    id: str = Field(min_length=1)
    label: str = Field(min_length=1)
    prompt: str = Field(min_length=1)


class StageManifestV1(_StrictModel):
    id: str = Field(min_length=1)
    version: Literal[1]
    inputs: list[str]
    optional_inputs: list[str]
    outputs: list[str]
    owner_kinds: list[Literal["human", "ai", "human_with_ai", "system"]] = Field(min_length=1)
    view: str | None
    tools: list[str]
    skills: list[str]
    buttons: list[StageButton]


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
    capcut: CapcutTransform


class SeriesOverlays(_StrictModel):
    logo: LogoOverlay


class BurnedSubMask(_StrictModel):
    detect: Literal["auto", "fixed", "off"]
    fallback: BlurBox
    treatment: Literal["blur", "mask", "none"]


class SeriesSourceMasks(_StrictModel):
    burned_sub: BurnedSubMask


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
    target_ms: int = Field(ge=1000)
    pacing: SeriesPacing
    overlays: SeriesOverlays
    source_masks: SeriesSourceMasks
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
    ("stage-manifest", 1): StageManifestV1,
    ("series", 1): SeriesV1,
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
