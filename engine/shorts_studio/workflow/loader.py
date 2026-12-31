"""Workflow and series YAML config loader validated against v1 schemas."""

from __future__ import annotations

from pathlib import Path
from typing import overload

from shorts_studio.core.schemas import (
    SeriesV1,
    WorkflowButton,
    WorkflowV1,
    load_yaml_and_parse,
)
from shorts_studio.core.settings import get_app_root


def _resolve_config_file(
    id_or_path: str | Path,
    *,
    subdir: str,
    app_root: Path | None = None,
) -> Path:
    candidate = Path(id_or_path)
    if candidate.is_file():
        return candidate.resolve()
    root = app_root.resolve() if app_root is not None else get_app_root()
    name = str(id_or_path)
    if not name.endswith((".yaml", ".yml")):
        for ext in (".yaml", ".yml"):
            p = root / subdir / f"{name}{ext}"
            if p.is_file():
                return p.resolve()
    p = root / subdir / name
    if p.is_file():
        return p.resolve()
    raise FileNotFoundError(f"找不到設定檔 ({subdir}): {id_or_path}")


def load_workflow(id_or_path: str | Path, *, app_root: Path | None = None) -> WorkflowV1:
    path = _resolve_config_file(id_or_path, subdir="workflows", app_root=app_root)
    parsed = load_yaml_and_parse(path, "workflow", version=1)
    assert isinstance(parsed, WorkflowV1)
    return parsed


def load_series(id_or_path: str | Path, *, app_root: Path | None = None) -> SeriesV1:
    path = _resolve_config_file(id_or_path, subdir="series", app_root=app_root)
    parsed = load_yaml_and_parse(path, "series", version=1)
    assert isinstance(parsed, SeriesV1)
    return parsed


@overload
def get_workflow_buttons(workflow: WorkflowV1, step: str) -> list[WorkflowButton]: ...


@overload
def get_workflow_buttons(
    workflow: WorkflowV1, step: None = None
) -> dict[str, list[WorkflowButton]]: ...


def get_workflow_buttons(
    workflow: WorkflowV1,
    step: str | None = None,
) -> dict[str, list[WorkflowButton]] | list[WorkflowButton]:
    if step is None:
        return dict(workflow.buttons)
    return list(workflow.buttons.get(step, []))
