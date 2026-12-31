"""Unified CommandBus routing all timeline and narration mutations through events.jsonl."""

from __future__ import annotations

import copy
import uuid
from typing import Any, Literal

from pydantic import BaseModel, Field

from shorts_studio.core.artifacts import atomic_write_json
from shorts_studio.core.commands.narration_ops import (
    NARRATION_OPS,
    NarrationLockedError,
    NarrationNotFoundError,
    NarrationVersionConflictError,
    apply_narration_op,
)
from shorts_studio.core.commands.timeline_ops import (
    TIMELINE_OPS,
    TimelineLockedError,
    TimelineNotFoundError,
    TimelinePreconditionError,
    apply_timeline_op,
    compute_timeline_total_ms,
)
from shorts_studio.core.events import EventLog, EventRecord
from shorts_studio.core.project import ProjectContext
from shorts_studio.core.schemas import StageState, parse_schema


class CommandError(Exception):
    """Base CommandBus error."""


class VersionConflictError(CommandError):
    def __init__(self, current_version: int, base_version: int, diff: list[str] | None = None):
        self.current_version = current_version
        self.base_version = base_version
        self.diff = diff or []
        super().__init__(
            f"版本已更新（目前版本 v{current_version}，傳入 v{base_version}），請重新同步後再試"
        )


class LockedError(CommandError):
    def __init__(self, target_id: str, message: str | None = None) -> None:
        self.target_id = target_id
        super().__init__(message or f"目標 {target_id} 已鎖定，AI 不可修改")


class PreconditionError(CommandError):
    pass


class TargetNotFoundError(CommandError):
    pass


class CommandResult(BaseModel):
    version: int
    txn_id: str
    total_ms: int = 0
    diff: list[str] = Field(default_factory=list)
    violations: list[dict[str, Any]] = Field(default_factory=list)
    user_edits_since_last_call: list[str] = Field(default_factory=list)
    data: dict[str, Any] = Field(default_factory=dict)


def _check_timeline_violations(tl: dict[str, Any]) -> list[dict[str, Any]]:
    violations: list[dict[str, Any]] = []
    for clip in tl.get("tracks", {}).get("V1", []):
        crop = clip.get("crop", {})
        if clip.get("layout") == "fill" and crop.get("mode") in ("manual", "shots"):
            cx = crop.get("cx")
            if cx is not None and (cx < 0.1582 or cx > 0.8418):
                violations.append(
                    {
                        "rule": "crop_cuts_subject",
                        "clip": clip["clip_id"],
                        "detail": "裁切中心接近畫面邊緣，可能切到主體或產生黑邊",
                    }
                )
    return violations


class CommandBus:
    """Single mutation gateway for UI, MCP, AI, and CLI operations."""

    def execute(
        self,
        ctx: ProjectContext,
        op: str,
        payload: dict[str, Any] | None = None,
        *,
        actor: Literal["user", "ai", "system"] = "user",
        base_version: int | None = None,
    ) -> CommandResult:
        args = dict(payload or {})
        log = EventLog(ctx.events_path)
        user_edits = log.recent_user_edits_since_ai() if actor == "ai" else []
        txn_id = f"txn_{uuid.uuid4().hex[:10]}"

        if op == "undo":
            return self._execute_undo(ctx, log, args, actor=actor, txn_id=txn_id)

        if op in NARRATION_OPS:
            return self._execute_narration(
                ctx,
                log,
                op,
                args,
                actor=actor,
                base_version=base_version,
                txn_id=txn_id,
                user_edits=user_edits,
            )

        if op == "batch" or op in TIMELINE_OPS:
            return self._execute_timeline(
                ctx,
                log,
                op,
                args,
                actor=actor,
                base_version=base_version,
                txn_id=txn_id,
                user_edits=user_edits,
            )

        raise CommandError(f"不支援的操作指令：{op}")

    def _execute_narration(
        self,
        ctx: ProjectContext,
        log: EventLog,
        op: str,
        args: dict[str, Any],
        *,
        actor: Literal["user", "ai", "system"],
        base_version: int | None,
        txn_id: str,
        user_edits: list[str],
    ) -> CommandResult:
        try:
            ver, target_id, summary, undo_patch, data, diff_pairs = apply_narration_op(
                ctx, op, args, actor=actor, base_version=base_version
            )
        except NarrationLockedError as exc:
            raise LockedError(exc.target_id, str(exc)) from exc
        except NarrationVersionConflictError as exc:
            raise VersionConflictError(exc.current_version, exc.base_version) from exc
        except NarrationNotFoundError as exc:
            raise TargetNotFoundError(str(exc)) from exc

        log.append(
            EventRecord(
                txn_id=txn_id,
                actor=actor,
                op=op,
                target_id=target_id,
                before_summary=f"narration/v{undo_patch.get('prev_version', ver)}",
                after_summary=summary,
                undo_patch=undo_patch,
                undoable=True,
                narration_diff_pair=diff_pairs,
            )
        )
        tl = ctx.artifacts.load_working_timeline()
        total_ms = compute_timeline_total_ms(tl) if tl else 0
        return CommandResult(
            version=ver,
            txn_id=txn_id,
            total_ms=total_ms,
            diff=[summary],
            violations=[],
            user_edits_since_last_call=user_edits,
            data=data,
        )

    def _execute_timeline(
        self,
        ctx: ProjectContext,
        log: EventLog,
        op: str,
        args: dict[str, Any],
        *,
        actor: Literal["user", "ai", "system"],
        base_version: int | None,
        txn_id: str,
        user_edits: list[str],
    ) -> CommandResult:
        current_tl = ctx.artifacts.load_working_timeline()
        if current_tl is None:
            raise PreconditionError("尚未建立時間軸，請先執行自動排片 build_timeline")

        cur_ver = int(current_tl.get("version", 0))
        if base_version is not None and base_version != cur_ver:
            raise VersionConflictError(cur_ver, base_version, [f"目前時間軸版本為 v{cur_ver}"])

        before_snapshot = copy.deepcopy(current_tl)
        working = copy.deepcopy(current_tl)
        narration = ctx.artifacts.load_artifact("narration")

        diffs: list[str] = []
        tags_snapshot: dict[str, Any] | None = None
        target_id: str | None = None
        bumped = False

        try:
            if op == "batch":
                sub_ops = list(args.get("ops") or [])
                if not sub_ops:
                    raise PreconditionError("batch 需要至少一個子操作")
                for step in sub_ops:
                    sub_op = str(step["op"])
                    sub_payload = dict(step.get("payload") or {})
                    if sub_op not in TIMELINE_OPS:
                        raise CommandError(f"batch 僅支援時間軸操作，不支援：{sub_op}")
                    t_id, summary, sub_tags, sub_bumped = apply_timeline_op(
                        working, sub_op, sub_payload, actor=actor, narration=narration
                    )
                    diffs.append(summary)
                    if sub_tags is not None:
                        tags_snapshot = sub_tags
                    if sub_bumped:
                        bumped = True
                target_id = f"batch({len(sub_ops)})"
            else:
                target_id, summary, tags_snapshot, bumped = apply_timeline_op(
                    working, op, args, actor=actor, narration=narration
                )
                diffs.append(summary)
        except TimelineLockedError as exc:
            raise LockedError(exc.target_id, str(exc)) from exc
        except TimelineNotFoundError as exc:
            raise TargetNotFoundError(str(exc)) from exc
        except TimelinePreconditionError as exc:
            raise PreconditionError(str(exc)) from exc

        if bumped:
            working["version"] = cur_ver + 1

        ctx.artifacts.save_working_timeline(working)
        new_ver = int(working["version"])
        total_ms = compute_timeline_total_ms(working)

        undo_patch = {"kind": "timeline", "prev_timeline": before_snapshot} if bumped else None
        log.append(
            EventRecord(
                txn_id=txn_id,
                actor=actor,
                op=op,
                target_id=target_id,
                before_summary=f"timeline/v{cur_ver}",
                after_summary="; ".join(diffs),
                undo_patch=undo_patch,
                undoable=bumped,
                tags_snapshot=tags_snapshot,
            )
        )
        return CommandResult(
            version=new_ver,
            txn_id=txn_id,
            total_ms=total_ms,
            diff=diffs,
            violations=_check_timeline_violations(working),
            user_edits_since_last_call=user_edits,
            data={"timeline": working},
        )

    def _execute_undo(
        self,
        ctx: ProjectContext,
        log: EventLog,
        args: dict[str, Any],
        *,
        actor: Literal["user", "ai", "system"],
        txn_id: str,
    ) -> CommandResult:
        req_txn = args.get("txn_id")
        target_evt = log.find_undoable(str(req_txn) if req_txn else None)
        if target_evt is None or target_evt.undo_patch is None:
            raise PreconditionError("目前沒有可復原的操作紀錄")

        patch = target_evt.undo_patch
        kind = patch.get("kind")
        data: dict[str, Any] = {}
        restored_ver = 0
        total_ms = 0

        if kind == "timeline":
            prev_tl = copy.deepcopy(patch["prev_timeline"])
            parse_schema(prev_tl, "timeline", version=1)
            ctx.artifacts.save_working_timeline(prev_tl)
            restored_ver = int(prev_tl["version"])
            total_ms = compute_timeline_total_ms(prev_tl)
            data = {"timeline": prev_tl}
        elif kind == "narration_inplace":
            prev_nar = copy.deepcopy(patch["prev_narration"])
            ver = int(patch["version"])
            parse_schema(prev_nar, "narration", version=1)
            atomic_write_json(ctx.artifacts.kind_dir("narration") / f"v{ver}.json", prev_nar)
            restored_ver = ver
            data = {"narration": prev_nar}
        elif kind == "narration":
            prev_ver = int(patch["prev_version"])
            cur_ver = ctx.artifacts.latest_version("narration")
            if cur_ver > prev_ver:
                for v in range(prev_ver + 1, cur_ver + 1):
                    (ctx.artifacts.kind_dir("narration") / f"v{v}.json").unlink(missing_ok=True)
            prev_nar = patch.get("prev_narration")
            if prev_nar is not None:
                atomic_write_json(
                    ctx.artifacts.kind_dir("narration") / f"v{prev_ver}.json",
                    prev_nar,
                )
            prev_stages = patch.get("prev_stages")
            if isinstance(prev_stages, dict):
                ctx.project.stages = {
                    k: StageState.model_validate(v) for k, v in prev_stages.items()
                }
                ctx.save_project()
            restored_ver = prev_ver
            data = {"narration": prev_nar}
        else:
            raise CommandError(f"不支援復原的異動類型：{kind}")

        log.append(
            EventRecord(
                txn_id=txn_id,
                actor=actor,
                op="undo",
                target_id=target_evt.txn_id,
                before_summary=target_evt.after_summary,
                after_summary=f"已復原 {target_evt.op}",
                undoable=False,
            )
        )
        return CommandResult(
            version=restored_ver,
            txn_id=txn_id,
            total_ms=total_ms,
            diff=[f"已復原操作：{target_evt.op}"],
            violations=[],
            user_edits_since_last_call=[],
            data=data,
        )
