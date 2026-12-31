"""Deterministic shot search over index/shots.sqlite (P1-09)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from shorts_studio.core.schemas import ClipCandidate, PreferencesV1
from shorts_studio.media.scenes import load_shots
from shorts_studio.search.scorers import score_candidate


def search_shots(
    db_path: str | Path,
    query: str = "",
    filters: dict[str, str] | None = None,
    preferences: PreferencesV1 | None = None,
    role: str | None = None,
    script_items: list[str] | None = None,
    target_duration_ms: int | None = None,
    k: int = 8,
) -> list[ClipCandidate]:
    """Search and rank shots from index/shots.sqlite deterministically."""
    shots = load_shots(db_path)
    if not shots:
        return []

    scored: list[tuple[float, dict[str, Any]]] = []
    for sh in shots:
        if filters:
            tags = sh.get("tags") or {}
            mismatch = False
            for fk, fv in filters.items():
                if fk == "style" and sh.get("style") != fv:
                    mismatch = True
                    break
                if fk == "motion" and sh.get("motion") != fv:
                    mismatch = True
                    break
                if fk not in ("style", "motion") and tags.get(fk) != fv:
                    mismatch = True
                    break
            if mismatch:
                continue

        sc = score_candidate(
            sh,
            query=query,
            preferences=preferences,
            role=role,
            script_items=script_items,
            target_duration_ms=target_duration_ms,
        )
        scored.append((sc, sh))

    scored.sort(key=lambda item: (-item[0], int(item[1]["start_ms"])))
    candidates: list[ClipCandidate] = []
    for sc, sh in scored[: max(1, int(k))]:
        desc = str(sh.get("description") or "").strip()
        tags = {str(tk): str(tv) for tk, tv in (sh.get("tags") or {}).items()}
        candidates.append(
            ClipCandidate(
                asset_id=str(sh["asset_id"]),
                in_ms=int(sh["start_ms"]),
                out_ms=int(sh["end_ms"]),
                score=round(float(sc), 4),
                reason=desc or f"鏡頭 {sh['shot_id']}",
                tags=tags,
            )
        )
    return candidates
