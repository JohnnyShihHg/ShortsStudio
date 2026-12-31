"""Pluggable deterministic scorers for shot search (P1-09)."""

from __future__ import annotations

import re
from typing import Any

from shorts_studio.core.schemas import PreferencesV1

_TOKEN_SPLIT_RE = re.compile(r"[\s，。！？、；：「」『』（）()…,.!?;:\-]+")


def _extract_tokens(text: str) -> set[str]:
    tokens: set[str] = set()
    for part in _TOKEN_SPLIT_RE.split(text.strip().lower()):
        if not part:
            continue
        tokens.add(part)
        if len(part) >= 2:
            for i in range(len(part) - 1):
                tokens.add(part[i : i + 2])
    return tokens


def score_semantic(
    shot: dict[str, Any], query: str, script_items: list[str] | None = None
) -> float:
    """Compute [0..1] semantic match between query/script_items and shot text/tags."""
    if script_items:
        shot_items = set(shot.get("script_items") or [])
        overlap = shot_items & set(script_items)
        if overlap:
            return min(1.0, 0.65 + 0.35 * (len(overlap) / float(len(script_items))))

    q_tokens = _extract_tokens(query)
    if not q_tokens:
        return 0.40

    doc_parts = [str(shot.get("description") or "")]
    for k, v in (shot.get("tags") or {}).items():
        doc_parts.append(f"{k} {v}")
    doc_tokens = _extract_tokens(" ".join(doc_parts))
    if not doc_tokens:
        return 0.05

    hits = sum(1 for tok in q_tokens if tok in doc_tokens)
    return min(1.0, hits / float(max(1, min(len(q_tokens), 6))))


def score_preference(
    shot: dict[str, Any],
    preferences: PreferencesV1 | None,
    role: str | None = None,
) -> float:
    """Compute [0..1] score boost from confirmed/pending PreferencesV1 rules."""
    if preferences is None or not preferences.rules:
        return 0.50

    tags = shot.get("tags") or {}
    delta = 0.0
    for rule in preferences.rules:
        if rule.status not in ("confirmed", "pending_confirmation"):
            continue
        if rule.target.role is not None and role is not None and rule.target.role != role:
            continue
        if rule.target.field and rule.target.value:
            if tags.get(rule.target.field) == rule.target.value:
                weight = 0.35 if rule.status == "confirmed" else 0.20
                delta += weight
    return min(1.0, 0.40 + delta)


def score_quality(shot: dict[str, Any], target_duration_ms: int | None = None) -> float:
    """Compute [0..1] framing & duration quality score."""
    dur_ms = max(1, int(shot["end_ms"]) - int(shot["start_ms"]))
    score = 0.60
    if 800 <= dur_ms <= 6000:
        score += 0.20
    if target_duration_ms and target_duration_ms > 0:
        ratio = min(dur_ms, target_duration_ms) / float(max(dur_ms, target_duration_ms))
        score += 0.20 * ratio
    elif shot.get("subjects"):
        score += 0.15
    return min(1.0, score)


def score_candidate(
    shot: dict[str, Any],
    query: str,
    preferences: PreferencesV1 | None = None,
    role: str | None = None,
    script_items: list[str] | None = None,
    target_duration_ms: int | None = None,
    weights: tuple[float, float, float] = (0.5, 0.3, 0.2),
) -> float:
    """Weighted total score = 0.5*semantic + 0.3*preference + 0.2*quality."""
    w_sem, w_pref, w_qual = weights
    sem = score_semantic(shot, query, script_items=script_items)
    pref = score_preference(shot, preferences, role=role)
    qual = score_quality(shot, target_duration_ms=target_duration_ms)
    # If semantic match is zero, cap below missing-shot threshold
    if (query.strip() or script_items) and sem <= 0.01:
        return round(min(0.20, w_pref * pref + w_qual * qual * 0.5), 4)
    return round(w_sem * sem + w_pref * pref + w_qual * qual, 4)
