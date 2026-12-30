"""Validation tests for all v1 JSON Schemas and Pydantic v2 models."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import jsonschema
import pytest
import yaml
from jsonschema import Draft202012Validator
from pydantic import ValidationError
from shorts_studio.core.schemas import (
    MODEL_MAP,
    SCHEMA_DIR,
    SCHEMA_NAMES,
    load_schema,
    load_yaml_and_parse,
    parse_schema,
    validate_json,
)

EXAMPLES_DIR = SCHEMA_DIR / "examples"


def _load_example(name: str) -> dict[str, Any]:
    path = EXAMPLES_DIR / f"{name}.v1.json"
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.mark.parametrize("name", SCHEMA_NAMES)
def test_schema_is_valid_draft_2020_12(name: str) -> None:
    schema = load_schema(name, version=1)
    Draft202012Validator.check_schema(schema)
    assert (name, 1) in MODEL_MAP


@pytest.mark.parametrize("name", SCHEMA_NAMES)
def test_valid_example_round_trips(name: str) -> None:
    data = _load_example(name)
    validate_json(data, name, version=1)
    model = parse_schema(data, name, version=1)
    dumped = model.model_dump(by_alias=True, exclude_unset=True, mode="json")
    validate_json(dumped, name, version=1)


@pytest.mark.parametrize("name", ["workflow", "stage-manifest", "series"])
def test_yaml_loading_matches_json_schema(name: str, tmp_path: Path) -> None:
    data = _load_example(name)
    yaml_path = tmp_path / f"{name}.yaml"
    yaml_path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    model = load_yaml_and_parse(yaml_path, name, version=1)
    assert model is not None


def test_project_invalid_cases() -> None:
    base = _load_example("project")

    # Wrong schema version
    bad = copy.deepcopy(base)
    bad["schema"] = "project.v2"
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad, "project")
    with pytest.raises(ValidationError):
        MODEL_MAP[("project", 1)].model_validate(bad)

    # Absolute Windows path forbidden
    bad = copy.deepcopy(base)
    bad["media"][0]["path"] = r"C:\Users\demo\video.mp4"
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad, "project")
    with pytest.raises(ValidationError):
        MODEL_MAP[("project", 1)].model_validate(bad)

    # Missing required key
    bad = copy.deepcopy(base)
    del bad["title"]
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad, "project")
    with pytest.raises(ValidationError):
        MODEL_MAP[("project", 1)].model_validate(bad)


def test_script_invalid_cases() -> None:
    base = _load_example("script")

    bad = copy.deepcopy(base)
    bad["acts"][0]["scenes"][0]["items"][0]["type"] = "monologue"
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad, "script")
    with pytest.raises(ValidationError):
        MODEL_MAP[("script", 1)].model_validate(bad)

    bad = copy.deepcopy(base)
    del bad["acts"]
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad, "script")
    with pytest.raises(ValidationError):
        MODEL_MAP[("script", 1)].model_validate(bad)


def test_narration_invalid_cases() -> None:
    base = _load_example("narration")

    bad = copy.deepcopy(base)
    bad["beats"][0]["role"] = "outro"
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad, "narration")
    with pytest.raises(ValidationError):
        MODEL_MAP[("narration", 1)].model_validate(bad)

    bad = copy.deepcopy(base)
    bad["beats"] = []
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad, "narration")
    with pytest.raises(ValidationError):
        MODEL_MAP[("narration", 1)].model_validate(bad)


def test_voiceover_invalid_cases() -> None:
    base = _load_example("voiceover")

    # Absolute path rejected
    bad = copy.deepcopy(base)
    bad["audio"]["path"] = "/abs/audio.mp3"
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad, "voiceover")
    with pytest.raises(ValidationError):
        MODEL_MAP[("voiceover", 1)].model_validate(bad)

    # Inverted alignment range rejected by Pydantic
    bad = copy.deepcopy(base)
    bad["alignment"]["lines"][0]["start_ms"] = 2000
    bad["alignment"]["lines"][0]["end_ms"] = 1000
    with pytest.raises(ValidationError):
        parse_schema(bad, "voiceover")

    # Invalid source enum
    bad = copy.deepcopy(base)
    bad["audio"]["source"] = "recorded"
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad, "voiceover")
    with pytest.raises(ValidationError):
        MODEL_MAP[("voiceover", 1)].model_validate(bad)


def test_timeline_invalid_cases() -> None:
    base = _load_example("timeline")

    # out_ms <= in_ms rejected by Pydantic
    bad = copy.deepcopy(base)
    bad["tracks"]["V1"][0]["src"]["in_ms"] = 5000
    bad["tracks"]["V1"][0]["src"]["out_ms"] = 5000
    with pytest.raises(ValidationError):
        parse_schema(bad, "timeline")

    # Invalid layout enum
    bad = copy.deepcopy(base)
    bad["tracks"]["V1"][0]["layout"] = "stretch"
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad, "timeline")
    with pytest.raises(ValidationError):
        MODEL_MAP[("timeline", 1)].model_validate(bad)

    # Invalid sub_blur enum
    bad = copy.deepcopy(base)
    bad["tracks"]["V1"][0]["fx"]["sub_blur"] = "heavy"
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad, "timeline")
    with pytest.raises(ValidationError):
        MODEL_MAP[("timeline", 1)].model_validate(bad)

    # Missing required track
    bad = copy.deepcopy(base)
    del bad["tracks"]["A3"]
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad, "timeline")
    with pytest.raises(ValidationError):
        MODEL_MAP[("timeline", 1)].model_validate(bad)


def test_preferences_invalid_cases() -> None:
    base = _load_example("preferences")

    bad = copy.deepcopy(base)
    bad["scope"] = "team"
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad, "preferences")
    with pytest.raises(ValidationError):
        MODEL_MAP[("preferences", 1)].model_validate(bad)

    bad = copy.deepcopy(base)
    bad["rules"][0]["status"] = "active"
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad, "preferences")
    with pytest.raises(ValidationError):
        MODEL_MAP[("preferences", 1)].model_validate(bad)


def test_workflow_invalid_cases() -> None:
    base = _load_example("workflow")

    bad = copy.deepcopy(base)
    bad["schema"] = 2
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad, "workflow")
    with pytest.raises(ValidationError):
        MODEL_MAP[("workflow", 1)].model_validate(bad)

    bad = copy.deepcopy(base)
    bad["params"]["pacing"] = "ultra"
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad, "workflow")
    with pytest.raises(ValidationError):
        MODEL_MAP[("workflow", 1)].model_validate(bad)


def test_stage_manifest_invalid_cases() -> None:
    base = _load_example("stage-manifest")

    bad = copy.deepcopy(base)
    bad["version"] = 2
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad, "stage-manifest")
    with pytest.raises(ValidationError):
        MODEL_MAP[("stage-manifest", 1)].model_validate(bad)

    bad = copy.deepcopy(base)
    del bad["buttons"][0]["prompt"]
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad, "stage-manifest")
    with pytest.raises(ValidationError):
        MODEL_MAP[("stage-manifest", 1)].model_validate(bad)


def test_series_invalid_cases() -> None:
    base = _load_example("series")

    bad = copy.deepcopy(base)
    bad["version"] = 2
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad, "series")
    with pytest.raises(ValidationError):
        MODEL_MAP[("series", 1)].model_validate(bad)

    bad = copy.deepcopy(base)
    del bad["pacing"]["presets"]["fast"]
    with pytest.raises(jsonschema.ValidationError):
        validate_json(bad, "series")
    with pytest.raises(ValidationError):
        MODEL_MAP[("series", 1)].model_validate(bad)
