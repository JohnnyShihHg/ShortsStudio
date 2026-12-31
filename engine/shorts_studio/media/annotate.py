"""Deterministic script-to-shot matching and candidate-only VLM annotation (P1-09)."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import yaml

from shorts_studio.core.schemas import ScriptV1
from shorts_studio.core.settings import get_app_root
from shorts_studio.media.scenes import load_shots, save_shots


def _resolve_default_taxonomy_path() -> Path:
    cand = get_app_root() / "taxonomies" / "ai-story.yaml"
    if cand.is_file():
        return cand
    return Path(__file__).resolve().parents[3] / "taxonomies" / "ai-story.yaml"


DEFAULT_TAXONOMY_PATH = _resolve_default_taxonomy_path()


def load_taxonomy(taxonomy_path: str | Path | None = None) -> dict[str, Any]:
    """Load taxonomies/ai-story.yaml."""
    path = Path(taxonomy_path) if taxonomy_path else DEFAULT_TAXONOMY_PATH
    if not path.is_file():
        raise FileNotFoundError(f"Taxonomy YAML not found: {path}")
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def validate_taxonomy_tags(
    tags: dict[str, Any],
    taxonomy_path: str | Path | None = None,
) -> dict[str, str]:
    """Validate that every taxonomy tag key/value uses English stable IDs."""
    tax = load_taxonomy(taxonomy_path)
    fields: dict[str, Any] = tax.get("fields") or {}
    cleaned: dict[str, str] = {}
    for field_name, raw_val in tags.items():
        if field_name not in fields:
            raise ValueError(f"Unknown taxonomy field: {field_name!r}")
        val_str = str(raw_val).strip()
        if not val_str:
            continue
        allowed = fields[field_name].get("values")
        if isinstance(allowed, dict) and val_str not in allowed:
            raise ValueError(
                f"Invalid taxonomy value {val_str!r} for field {field_name!r}; "
                f"expected one of {sorted(allowed.keys())}"
            )
        cleaned[str(field_name)] = val_str
    return cleaned


def match_script_to_shots(
    shots: Sequence[dict[str, Any]],
    lines_data: dict[str, Any] | Sequence[dict[str, Any]],
    script: ScriptV1 | None = None,
) -> list[dict[str, Any]]:
    """Deterministically link shots with overlapping lines.json / ScriptV1 items."""
    lines = lines_data["lines"] if isinstance(lines_data, dict) else list(lines_data)

    # Build script item lookup + neighboring visual cues per scene
    item_visual_hint: dict[str, str] = {}
    if script is not None:
        for act in script.acts:
            for scene in act.scenes:
                last_visual = ""
                for it in scene.items:
                    if it.type == "visual":
                        last_visual = it.text
                    elif it.type in ("dialogue", "os") and last_visual:
                        item_visual_hint[it.item_id] = last_visual

    enriched: list[dict[str, Any]] = []
    for sh in shots:
        s_copy = dict(sh)
        st = int(s_copy["start_ms"])
        ed = int(s_copy["end_ms"])
        script_ids: list[str] = list(s_copy.get("script_items") or [])
        desc_parts: list[str] = []

        for ln in lines:
            l_st = ln.get("start_ms")
            l_ed = ln.get("end_ms")
            if l_st is None or l_ed is None:
                continue
            overlap = min(ed, int(l_ed)) - max(st, int(l_st))
            if overlap > 0:
                if ln.get("item_id") and str(ln["item_id"]) not in script_ids:
                    script_ids.append(str(ln["item_id"]))
                txt = str(ln.get("text") or "").strip()
                if txt:
                    desc_parts.append(txt)
                if ln.get("item_id") and str(ln["item_id"]) in item_visual_hint:
                    hint = item_visual_hint[str(ln["item_id"])]
                    if hint not in desc_parts:
                        desc_parts.insert(0, hint)

        s_copy["script_items"] = script_ids
        if not s_copy.get("description") and desc_parts:
            s_copy["description"] = "；".join(desc_parts[:2])

        # Populate deterministic layout_difficulty tag from crop_suggestion / subjects
        tags = dict(s_copy.get("tags") or {})
        crop = s_copy.get("crop_suggestion") or {}
        subjects = s_copy.get("subjects") or []
        if "layout_difficulty" not in tags:
            if crop.get("layout") == "fit_blur":
                tags["layout_difficulty"] = "two_split" if len(subjects) >= 2 else "wide_scene"
            elif subjects:
                cx = float(subjects[0].get("x", 0.5)) + float(subjects[0].get("w", 0.0)) * 0.5
                tags["layout_difficulty"] = "centered" if 0.35 <= cx <= 0.65 else "off_center"
        if "style" not in tags and s_copy.get("style"):
            tags["style"] = str(s_copy["style"])
        s_copy["tags"] = tags
        enriched.append(s_copy)

    return enriched


def get_untagged_shots(
    db_path: str | Path,
    shot_ids: Sequence[str] | None = None,
    batch: int = 12,
    sheets_dir: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Return candidate shots missing VLM framing/emotion/description annotations."""
    shots = load_shots(db_path)
    wanted = set(shot_ids) if shot_ids else None
    thumbs_dir = Path(sheets_dir) / "thumbs" if sheets_dir else None

    out: list[dict[str, Any]] = []
    for sh in shots:
        if wanted is not None and sh["shot_id"] not in wanted:
            continue
        tags = sh.get("tags") or {}
        has_vlm_tags = bool(tags.get("framing") and tags.get("emotion"))
        has_desc = bool(str(sh.get("description") or "").strip())
        if not (has_vlm_tags and has_desc):
            item = dict(sh)
            if thumbs_dir is not None:
                thumb = thumbs_dir / f"{sh['shot_id']}.png"
                if thumb.is_file():
                    item["thumb_path"] = str(thumb)
            out.append(item)
            if len(out) >= max(1, int(batch)):
                break
    return out


def write_shot_annotations(
    db_path: str | Path,
    items: Sequence[dict[str, Any]],
    taxonomy_path: str | Path | None = None,
) -> int:
    """Persist validated VLM descriptions, English taxonomy tags, and subject boxes."""
    path = Path(db_path)
    if not path.is_file():
        raise FileNotFoundError(f"shots.sqlite not found: {path}")

    existing = {sh["shot_id"]: sh for sh in load_shots(path)}
    updated: list[dict[str, Any]] = []
    for item in items:
        shot_id = str(item["shot_id"])
        if shot_id not in existing:
            raise KeyError(f"Shot not found in shots.sqlite: {shot_id}")
        row = dict(existing[shot_id])
        if item.get("description") is not None:
            row["description"] = str(item["description"]).strip()
        if item.get("tags") is not None:
            validated_tags = validate_taxonomy_tags(dict(item["tags"]), taxonomy_path=taxonomy_path)
            merged_tags = dict(row.get("tags") or {})
            merged_tags.update(validated_tags)
            row["tags"] = merged_tags
        if item.get("subjects") is not None:
            row["subjects"] = list(item["subjects"])
        if item.get("style") is not None:
            row["style"] = str(item["style"])
        if item.get("motion") is not None:
            row["motion"] = str(item["motion"])
        updated.append(row)

    if updated:
        save_shots(path, updated)
    return len(updated)


def count_annotated_shots(db_path: str | Path) -> tuple[int, int]:
    """Return (total_shots, vlm_annotated_shots) from shots.sqlite."""
    path = Path(db_path)
    if not path.is_file():
        return 0, 0
    with sqlite3.connect(path) as conn:
        rows = conn.execute("SELECT description, tags FROM shots").fetchall()
    total = len(rows)
    annotated = 0
    for desc, tags_raw in rows:
        tags = json.loads(tags_raw or "{}")
        if str(desc or "").strip() and tags.get("framing") and tags.get("emotion"):
            annotated += 1
    return total, annotated
