"""Preference learning store & statistical lift calculation from events.jsonl (P1-09)."""

from __future__ import annotations

import json
import math
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from shorts_studio.core.schemas import (
    NarrationExample,
    PreferenceEvidence,
    PreferenceRule,
    PreferencesV1,
    PreferenceTarget,
)


def _now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_ts(ts: str | None) -> datetime:
    if not ts:
        return datetime.now(UTC)
    clean = ts.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(clean)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt
    except ValueError:
        return datetime.now(UTC)


def load_preferences(
    prefs_path: str | Path,
    scope: Literal["global", "series", "creator", "project"] = "series",
    scope_id: str = "ebc-ai-story",
) -> PreferencesV1:
    """Load PreferencesV1 from JSON or return an empty valid PreferencesV1."""
    path = Path(prefs_path)
    if path.is_file():
        data = json.loads(path.read_text(encoding="utf-8"))
        return PreferencesV1.model_validate(data)
    return PreferencesV1(
        schema="preferences.v1",
        scope=scope,
        scope_id=scope_id,
        rules=[],
        narration_examples=[],
        pacing_stats=None,
    )


def save_preferences(prefs_path: str | Path, prefs: PreferencesV1) -> Path:
    """Persist PreferencesV1 to JSON."""
    path = Path(prefs_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            prefs.model_dump(by_alias=True, exclude_none=True), ensure_ascii=False, indent=2
        ),
        encoding="utf-8",
    )
    return path


def remember_preference(
    prefs_path: str | Path,
    field: str,
    value: str,
    role: Literal["hook", "setup", "rising", "twist", "cliffhanger"] | None = None,
    description: str | None = None,
    scope: Literal["global", "series", "creator", "project"] = "series",
    scope_id: str = "ebc-ai-story",
) -> PreferencesV1:
    """Save an explicit confirmed preference rule."""
    prefs = load_preferences(prefs_path, scope=scope, scope_id=scope_id)
    now = _now_iso()
    rule_id = f"exp_{role or 'any'}_{field}_{value}"
    existing = next((r for r in prefs.rules if r.rule_id == rule_id), None)
    if existing is not None:
        existing.status = "confirmed"
        existing.description = description or existing.description
        existing.updated_at = now
    else:
        prefs.rules.append(
            PreferenceRule(
                rule_id=rule_id,
                kind="explicit",
                status="confirmed",
                description=description or f"{role or '全片'} 偏好 {field}={value}",
                target=PreferenceTarget(role=role, field=field, value=value),
                evidence=PreferenceEvidence(samples=1, note="使用者明確指定"),
                created_at=now,
                updated_at=now,
            )
        )
    save_preferences(prefs_path, prefs)
    return prefs


def review_learned(
    prefs_path: str | Path,
    rule_id: str | None = None,
    action: Literal["confirm", "reject", "retire"] | None = None,
) -> PreferencesV1:
    """List or approve/reject/retire learned preference rules."""
    prefs = load_preferences(prefs_path)
    if rule_id is not None and action is not None:
        now = _now_iso()
        for rule in prefs.rules:
            if rule.rule_id == rule_id:
                if action == "confirm":
                    rule.status = "confirmed"
                elif action == "reject":
                    rule.status = "observing"
                elif action == "retire":
                    rule.status = "retired"
                rule.updated_at = now
                break
        save_preferences(prefs_path, prefs)
    return prefs


def record_events_and_update_stats(
    prefs_path: str | Path,
    events_path: str | Path,
    scope: Literal["global", "series", "creator", "project"] = "series",
    scope_id: str = "ebc-ai-story",
    half_life_days: float = 30.0,
) -> PreferencesV1:
    """Aggregate events.jsonl using Beta(2,2) lift + 30-day decay and update PreferencesV1."""
    prefs = load_preferences(prefs_path, scope=scope, scope_id=scope_id)
    ev_path = Path(events_path)
    if not ev_path.is_file():
        return prefs

    now_dt = datetime.now(UTC)
    now_iso = _now_iso()

    # Track weighted chosen/total appearance counts per (role, field, value)
    stats: dict[tuple[str | None, str, str], dict[str, Any]] = {}
    role_totals: dict[str | None, dict[str, float]] = {}

    for line in ev_path.read_text(encoding="utf-8").splitlines():
        raw = line.strip()
        if not raw:
            continue
        try:
            ev = json.loads(raw)
        except json.JSONDecodeError:
            continue

        nar_pair = ev.get("narration_diff_pair")
        if isinstance(nar_pair, dict):
            nar_pairs = [nar_pair]
        elif isinstance(nar_pair, list):
            nar_pairs = [p for p in nar_pair if isinstance(p, dict)]
        else:
            nar_pairs = []

        for pair in nar_pairs:
            if pair.get("before") and pair.get("after"):
                ex = NarrationExample(
                    before=str(pair["before"]),
                    after=str(pair["after"]),
                    project=str(ev.get("project") or "unknown"),
                    ts=str(ev.get("ts") or now_iso),
                )
                if not any(
                    e.before == ex.before and e.after == ex.after for e in prefs.narration_examples
                ):
                    prefs.narration_examples.append(ex)
                    prefs.narration_examples = prefs.narration_examples[-20:]

        snap = ev.get("tags_snapshot")
        if not isinstance(snap, dict):
            continue

        chosen = snap.get("chosen") or {}
        rejected_list = snap.get("rejected") or []
        role = snap.get("role") or ev.get("role")
        project_id = str(ev.get("project") or "default")
        age_days = max(0.0, (now_dt - _parse_ts(ev.get("ts"))).total_seconds() / 86400.0)
        decay = math.exp(-math.log(2.0) * (age_days / max(1.0, half_life_days)))

        rt = role_totals.setdefault(role, {"chosen_events": 0.0, "candidate_items": 0.0})
        rt["chosen_events"] += decay
        rt["candidate_items"] += decay * (1 + len(rejected_list))

        for field, val in chosen.items():
            if not val:
                continue
            key = (role, str(field), str(val))
            bucket = stats.setdefault(
                key, {"chosen_w": 0.0, "shown_w": 0.0, "samples": 0, "projects": set()}
            )
            bucket["chosen_w"] += decay
            bucket["shown_w"] += decay
            bucket["samples"] += 1
            bucket["projects"].add(project_id)

        for rej in rejected_list:
            if not isinstance(rej, dict):
                continue
            for field, val in rej.items():
                if not val:
                    continue
                key = (role, str(field), str(val))
                bucket = stats.setdefault(
                    key, {"chosen_w": 0.0, "shown_w": 0.0, "samples": 0, "projects": set()}
                )
                bucket["shown_w"] += decay
                bucket["projects"].add(project_id)

    existing_by_id = {r.rule_id: r for r in prefs.rules}
    for (role, field, val), b in stats.items():
        rt = role_totals[role]
        # Smoothed P(chosen | role, f) vs P(shown | role, f) with Beta(2,2) prior
        p_chosen = (b["chosen_w"] + 2.0) / (rt["chosen_events"] + 4.0)
        p_shown = (b["shown_w"] + 2.0) / (rt["candidate_items"] + 4.0)
        lift = round(p_chosen / max(1e-6, p_shown), 3)

        rule_id = f"stat_{role or 'any'}_{field}_{val}"
        n_samples = int(b["samples"])
        n_projects = len(b["projects"])
        target_status: Literal["observing", "pending_confirmation", "confirmed", "retired"] = (
            "pending_confirmation"
            if (n_samples >= 6 and lift >= 1.5 and n_projects >= 2)
            else "observing"
        )

        prev = existing_by_id.get(rule_id)
        if prev is not None:
            if prev.status not in ("confirmed", "retired"):
                prev.status = target_status
            prev.evidence = PreferenceEvidence(
                samples=n_samples,
                projects=n_projects,
                lift=lift,
                note=f"候選選擇統計 lift={lift}",
            )
            prev.updated_at = now_iso
        else:
            prefs.rules.append(
                PreferenceRule(
                    rule_id=rule_id,
                    kind="statistical",
                    status=target_status,
                    description=f"{role or '段落'} 偏好 {field}={val}",
                    target=PreferenceTarget(role=role, field=field, value=val),  # type: ignore[arg-type]
                    evidence=PreferenceEvidence(
                        samples=n_samples,
                        projects=n_projects,
                        lift=lift,
                        note=f"候選選擇統計 lift={lift}",
                    ),
                    created_at=now_iso,
                    updated_at=now_iso,
                )
            )

    save_preferences(prefs_path, prefs)
    return prefs
