"""Scene cut detection and shots.sqlite storage (P1-09)."""

from __future__ import annotations

import json
import re
import sqlite3
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from shorts_studio.media._proc import SUBPROCESS_FLAGS, probe_media, resolve_ffmpeg_exe

_PTS_TIME_RE = re.compile(r"pts_time:([0-9]+(?:\.[0-9]+)?)")


def detect_scenes(
    video_path: str | Path,
    min_scene_len_ms: int = 800,
    threshold: float = 0.08,
) -> list[tuple[int, int]]:
    """Detect shot boundaries in video_path and return contiguous (start_ms, end_ms) spans."""
    vpath = Path(video_path)
    meta = probe_media(vpath)
    total_ms = max(1, int(meta["duration_ms"]))

    cmd = [
        str(resolve_ffmpeg_exe()),
        "-hide_banner",
        "-loglevel",
        "info",
        "-threads",
        "2",
        "-i",
        str(vpath),
        "-an",
        "-vf",
        f"select='gt(scene,{threshold:.3f})',showinfo",
        "-f",
        "null",
        "-",
    ]
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        creationflags=SUBPROCESS_FLAGS,
    )
    output = (proc.stderr or "") + "\n" + (proc.stdout or "")

    cuts_ms: list[int] = [0]
    for match in _PTS_TIME_RE.finditer(output):
        t_ms = int(round(float(match.group(1)) * 1000.0))
        if t_ms <= 0 or t_ms >= total_ms - 200:
            continue
        if t_ms - cuts_ms[-1] >= min_scene_len_ms:
            cuts_ms.append(t_ms)

    if total_ms - cuts_ms[-1] < 200 and len(cuts_ms) > 1:
        cuts_ms[-1] = total_ms
    else:
        cuts_ms.append(total_ms)

    spans: list[tuple[int, int]] = []
    for i in range(len(cuts_ms) - 1):
        st, ed = cuts_ms[i], cuts_ms[i + 1]
        if ed > st:
            spans.append((st, ed))

    if not spans:
        spans.append((0, total_ms))
    return spans


def init_shots_db(db_path: str | Path) -> Path:
    """Create or migrate the index/shots.sqlite schema."""
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS shots (
                shot_id TEXT PRIMARY KEY,
                asset_id TEXT NOT NULL,
                start_ms INTEGER NOT NULL,
                end_ms INTEGER NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                script_items TEXT NOT NULL DEFAULT '[]',
                tags TEXT NOT NULL DEFAULT '{}',
                subjects TEXT NOT NULL DEFAULT '[]',
                crop_suggestion TEXT NOT NULL DEFAULT '{}',
                burned_sub TEXT,
                style TEXT NOT NULL DEFAULT 'anime',
                motion TEXT NOT NULL DEFAULT 'static',
                asset_kind TEXT NOT NULL DEFAULT 'master',
                origin TEXT NOT NULL DEFAULT 'master'
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_shots_asset_time ON shots (asset_id, start_ms)"
        )
        conn.commit()
    return path


def save_shots(db_path: str | Path, shots: Sequence[dict[str, Any]]) -> None:
    """Upsert shot rows into index/shots.sqlite."""
    path = init_shots_db(db_path)
    with sqlite3.connect(path) as conn:
        for sh in shots:
            conn.execute(
                """
                INSERT OR REPLACE INTO shots (
                    shot_id, asset_id, start_ms, end_ms, description,
                    script_items, tags, subjects, crop_suggestion,
                    burned_sub, style, motion, asset_kind, origin
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(sh["shot_id"]),
                    str(sh.get("asset_id", "m1")),
                    int(sh["start_ms"]),
                    int(sh["end_ms"]),
                    str(sh.get("description") or ""),
                    json.dumps(sh.get("script_items") or [], ensure_ascii=False),
                    json.dumps(sh.get("tags") or {}, ensure_ascii=False),
                    json.dumps(sh.get("subjects") or [], ensure_ascii=False),
                    json.dumps(sh.get("crop_suggestion") or {}, ensure_ascii=False),
                    (
                        json.dumps(sh["burned_sub"], ensure_ascii=False)
                        if sh.get("burned_sub") is not None
                        else None
                    ),
                    str(sh.get("style") or "anime"),
                    str(sh.get("motion") or "static"),
                    str(sh.get("asset_kind") or "master"),
                    str(sh.get("origin") or "master"),
                ),
            )
        conn.commit()


def load_shots(db_path: str | Path, asset_id: str | None = None) -> list[dict[str, Any]]:
    """Load shot rows with decoded JSON columns ordered by start_ms."""
    path = Path(db_path)
    if not path.is_file():
        return []
    with sqlite3.connect(path) as conn:
        conn.row_factory = sqlite3.Row
        if asset_id is not None:
            rows = conn.execute(
                "SELECT * FROM shots WHERE asset_id = ? ORDER BY start_ms ASC",
                (asset_id,),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM shots ORDER BY start_ms ASC").fetchall()

    results: list[dict[str, Any]] = []
    for r in rows:
        results.append(
            {
                "shot_id": r["shot_id"],
                "asset_id": r["asset_id"],
                "start_ms": int(r["start_ms"]),
                "end_ms": int(r["end_ms"]),
                "description": r["description"],
                "script_items": json.loads(r["script_items"] or "[]"),
                "tags": json.loads(r["tags"] or "{}"),
                "subjects": json.loads(r["subjects"] or "[]"),
                "crop_suggestion": json.loads(r["crop_suggestion"] or "{}"),
                "burned_sub": json.loads(r["burned_sub"]) if r["burned_sub"] else None,
                "style": r["style"],
                "motion": r["motion"],
                "asset_kind": r["asset_kind"],
                "origin": r["origin"],
            }
        )
    return results
