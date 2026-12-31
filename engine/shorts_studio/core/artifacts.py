"""Versioned project artifact persistence backed by v1 schema validation."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from shorts_studio.core.schemas import parse_schema

ARTIFACT_SCHEMA_MAP: dict[str, str] = {
    "script": "script",
    "narration": "narration",
    "voiceover": "voiceover",
    "timeline": "timeline",
}

_VERSION_FILE_RE = re.compile(r"^v(\d+)\.json$")


def atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f"{path.name}.tmp.{os.getpid()}")
    tmp_path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    os.replace(tmp_path, path)


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


class ArtifactStore:
    """Read/write versioned artifacts inside `<project>/artifacts/`."""

    def __init__(self, project_dir: Path) -> None:
        self.project_dir = project_dir.resolve()
        self.artifacts_dir = self.project_dir / "artifacts"
        self.index_dir = self.project_dir / "index"

    def kind_dir(self, kind: str) -> Path:
        if kind not in ARTIFACT_SCHEMA_MAP:
            raise ValueError(f"Unsupported artifact kind: {kind!r}")
        return self.artifacts_dir / kind

    def list_versions(self, kind: str) -> list[int]:
        d = self.kind_dir(kind)
        if not d.is_dir():
            return []
        versions: list[int] = []
        for entry in d.iterdir():
            if entry.is_file():
                m = _VERSION_FILE_RE.match(entry.name)
                if m:
                    versions.append(int(m.group(1)))
        return sorted(versions)

    def latest_version(self, kind: str) -> int:
        versions = self.list_versions(kind)
        return versions[-1] if versions else 0

    def latest_ref(self, kind: str) -> str | None:
        ver = self.latest_version(kind)
        if ver <= 0:
            return None
        return f"{kind}/v{ver}"

    def _validate(self, kind: str, data: dict[str, Any]) -> dict[str, Any]:
        schema_name = ARTIFACT_SCHEMA_MAP[kind]
        parsed = parse_schema(data, schema_name, version=1)
        return parsed.model_dump(by_alias=True, exclude_none=False, mode="json")

    def save_artifact(
        self,
        kind: str,
        data: dict[str, Any],
        *,
        version: int | None = None,
    ) -> tuple[str, Path]:
        """Validate and save a versioned artifact (`vN.json`). Returns `(ref, path)`."""
        schema_name = ARTIFACT_SCHEMA_MAP[kind]
        parse_schema(data, schema_name, version=1)

        ver = version if version is not None else self.latest_version(kind) + 1
        out_path = self.kind_dir(kind) / f"v{ver}.json"
        atomic_write_json(out_path, data)
        return f"{kind}/v{ver}", out_path

    def save_working_timeline(self, data: dict[str, Any]) -> Path:
        """Validate and save working timeline (`artifacts/timeline/working.json`)."""
        parse_schema(data, "timeline", version=1)
        out_path = self.kind_dir("timeline") / "working.json"
        atomic_write_json(out_path, data)
        return out_path

    def load_working_timeline(self) -> dict[str, Any] | None:
        """Load `artifacts/timeline/working.json`, falling back to latest `vN.json` if absent."""
        working_path = self.kind_dir("timeline") / "working.json"
        if working_path.is_file():
            return read_json(working_path)
        latest = self.latest_version("timeline")
        if latest > 0:
            return self.load_artifact("timeline", version=latest)
        return None

    def commit_timeline_version(self, data: dict[str, Any] | None = None) -> tuple[str, Path]:
        """Snapshot working timeline (or provided dict) into `artifacts/timeline/vN.json`."""
        payload = data if data is not None else self.load_working_timeline()
        if payload is None:
            raise FileNotFoundError("目前尚未建立時間軸草稿")
        return self.save_artifact("timeline", payload)

    def load_artifact(
        self,
        ref_or_kind: str,
        *,
        version: int | None = None,
    ) -> dict[str, Any] | None:
        """Load artifact by ref (`'narration/v2'`, `'timeline/working'`) or kind + version."""
        if "/" in ref_or_kind:
            kind, tag = ref_or_kind.split("/", 1)
            if kind == "timeline" and tag == "working":
                return self.load_working_timeline()
            m = re.match(r"^v(\d+)$", tag)
            if not m:
                raise ValueError(f"Invalid artifact reference: {ref_or_kind!r}")
            ver = int(m.group(1))
            target = self.kind_dir(kind) / f"v{ver}.json"
            return read_json(target) if target.is_file() else None

        kind = ref_or_kind
        if kind == "timeline" and version is None:
            return self.load_working_timeline()
        ver = version if version is not None else self.latest_version(kind)
        if ver <= 0:
            return None
        target = self.kind_dir(kind) / f"v{ver}.json"
        return read_json(target) if target.is_file() else None

    def save_media_index(self, data: dict[str, Any]) -> Path:
        parse_schema(data, "media-index", version=1)
        out_path = self.index_dir / "manifest.json"
        atomic_write_json(out_path, data)
        return out_path

    def load_media_index(self) -> dict[str, Any] | None:
        path = self.index_dir / "manifest.json"
        return read_json(path) if path.is_file() else None
