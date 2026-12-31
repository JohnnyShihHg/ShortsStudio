"""Append-only event log (`events.jsonl`) for undo, auditing, and preference learning."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class EventRecord(BaseModel):
    model_config = ConfigDict(extra="allow")

    ts: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    txn_id: str
    actor: Literal["user", "ai", "system"]
    op: str
    target_id: str | None = None
    before_summary: Any = None
    after_summary: Any = None
    undo_patch: dict[str, Any] | None = None
    undoable: bool = True
    tags_snapshot: dict[str, Any] | None = None
    narration_diff_pair: list[dict[str, str]] | None = None


class EventLog:
    """Append-only reader/writer for `<project>/events.jsonl`."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def append(self, record: EventRecord) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(record.model_dump(mode="json", exclude_none=True), ensure_ascii=False)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
            fh.flush()

    def read_all(self) -> list[EventRecord]:
        if not self.path.is_file():
            return []
        records: list[EventRecord] = []
        for raw_line in self.path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line:
                continue
            records.append(EventRecord.model_validate(json.loads(line)))
        return records

    def read_recent(self, limit: int = 20) -> list[EventRecord]:
        all_records = self.read_all()
        if limit <= 0:
            return []
        return all_records[-limit:]

    def find_undoable(self, txn_id: str | None = None) -> EventRecord | None:
        records = self.read_all()
        undone_ids: set[str] = {
            r.target_id for r in records if r.op == "undo" and r.target_id is not None
        }
        for rec in reversed(records):
            if rec.op == "undo" or not rec.undoable or rec.undo_patch is None:
                continue
            if rec.txn_id in undone_ids:
                continue
            if txn_id is not None and rec.txn_id != txn_id:
                continue
            return rec
        return None

    def recent_user_edits_since_ai(self, limit: int = 10) -> list[str]:
        records = self.read_all()
        edits: list[str] = []
        for rec in reversed(records):
            if rec.actor == "ai":
                break
            if rec.actor == "user" and rec.op != "set_selection":
                target = f" {rec.target_id}" if rec.target_id else ""
                edits.append(f"使用者執行 {rec.op}{target}")
                if len(edits) >= limit:
                    break
        edits.reverse()
        return edits
