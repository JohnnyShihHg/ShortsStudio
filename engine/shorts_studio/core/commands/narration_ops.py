"""Narration command operations executed inside CommandBus."""

from __future__ import annotations

import copy
from typing import Any

from shorts_studio.core.artifacts import atomic_write_json
from shorts_studio.core.project import ProjectContext
from shorts_studio.core.schemas import StageState, parse_schema

NARRATION_OPS = frozenset(
    {
        "save_narration",
        "propose_narration",
        "resolve_narration_proposal",
        "update_caption_text",
    }
)


class NarrationCommandError(Exception):
    pass


class NarrationLockedError(NarrationCommandError):
    def __init__(self, target_id: str, message: str | None = None) -> None:
        self.target_id = target_id
        super().__init__(message or f"口白段落 {target_id} 已鎖定，AI 不可直接修改")


class NarrationVersionConflictError(NarrationCommandError):
    def __init__(self, current_version: int, base_version: int) -> None:
        self.current_version = current_version
        self.base_version = base_version
        super().__init__(
            f"口白版本已更新（目前 v{current_version}，傳入 v{base_version}），請重新讀取後再儲存"
        )


class NarrationNotFoundError(NarrationCommandError):
    pass


def estimate_ms_from_beats(beats: list[dict[str, Any]]) -> int:
    total_chars = sum(
        len(str(line.get("text", "")).strip()) for beat in beats for line in beat.get("lines", [])
    )
    hold_ms = sum(int(beat.get("hold_ms") or 0) for beat in beats)
    return max(1000, total_chars * 230 + hold_ms)


def _mark_downstream_stale(ctx: ProjectContext) -> None:
    changed = False
    for stage_key in ("voice", "arrange"):
        st = ctx.project.stages.get(stage_key)
        if st is not None and st.state in ("done", "active"):
            ctx.project.stages[stage_key] = StageState(state="stale", artifact=st.artifact)
            changed = True
    if changed:
        ctx.save_project()


def _extract_diff_pairs(
    v1_narration: dict[str, Any] | None,
    new_beats: list[dict[str, Any]],
) -> list[dict[str, str]]:
    if not v1_narration:
        return []
    old_by_id: dict[str, str] = {}
    for beat in v1_narration.get("beats", []):
        for line in beat.get("lines", []):
            old_by_id[str(line["line_id"])] = str(line["text"])
    pairs: list[dict[str, str]] = []
    for beat in new_beats:
        for line in beat.get("lines", []):
            lid = str(line["line_id"])
            after = str(line["text"])
            before = old_by_id.get(lid)
            if before is not None and before != after:
                pairs.append({"line_id": lid, "before": before, "after": after})
    return pairs


def apply_narration_op(
    ctx: ProjectContext,
    op: str,
    payload: dict[str, Any],
    *,
    actor: str,
    base_version: int | None = None,
) -> tuple[int, str | None, str, dict[str, Any], dict[str, Any], list[dict[str, str]] | None]:
    """Execute a narration command and persist artifact changes.

    Returns `(version, target_id, summary, undo_patch, data, narration_diff_pair)`.
    """
    current_ver = ctx.artifacts.latest_version("narration")
    current_narration = (
        ctx.artifacts.load_artifact("narration", version=current_ver) if current_ver > 0 else None
    )

    if op == "save_narration":
        if base_version is not None and base_version != current_ver:
            raise NarrationVersionConflictError(current_ver, base_version)

        beats = copy.deepcopy(payload["beats"])
        if actor == "ai" and current_narration is not None:
            old_beats = {b["beat_id"]: b for b in current_narration.get("beats", [])}
            new_beats_map = {b["beat_id"]: b for b in beats}
            for bid, old_b in old_beats.items():
                if bool(old_b.get("locked", False)):
                    new_b = new_beats_map.get(bid)
                    if new_b is None or new_b.get("lines") != old_b.get("lines"):
                        raise NarrationLockedError(bid)

        base_template = copy.deepcopy(current_narration) if current_narration else {}
        new_doc = {
            "schema": "narration.v1",
            "mode": payload.get("mode", base_template.get("mode", "rewrite_narration")),
            "episode_part": int(payload.get("episode_part", base_template.get("episode_part", 1))),
            "based_on": payload.get(
                "based_on",
                base_template.get(
                    "based_on",
                    {"script": ctx.artifacts.latest_ref("script") or "script/v1"},
                ),
            ),
            "target_ms": int(payload.get("target_ms", base_template.get("target_ms", 55000))),
            "max_ms": int(payload.get("max_ms", base_template.get("max_ms", 180000))),
            "voice": payload.get("voice", base_template.get("voice", "first_person")),
            "beats": beats,
            "estimated_ms": int(payload.get("estimated_ms") or estimate_ms_from_beats(beats)),
            "split_suggestion": payload.get(
                "split_suggestion", base_template.get("split_suggestion")
            ),
            "ai_reason": payload.get("ai_reason", base_template.get("ai_reason")),
        }

        diff_pairs: list[dict[str, str]] | None = None
        if payload.get("finalize"):
            v1_doc = ctx.artifacts.load_artifact("narration", version=1)
            extracted = _extract_diff_pairs(v1_doc, beats)
            if extracted:
                diff_pairs = extracted

        undo_patch = {
            "kind": "narration",
            "prev_version": current_ver,
            "prev_narration": copy.deepcopy(current_narration),
            "prev_stages": {k: v.model_dump(mode="json") for k, v in ctx.project.stages.items()},
        }
        ref, _ = ctx.artifacts.save_artifact("narration", new_doc)
        new_ver = ctx.artifacts.latest_version("narration")
        ctx.project.stages["narrate"] = StageState(state="done", artifact=ref)
        ctx.save_project()
        _mark_downstream_stale(ctx)
        return (
            new_ver,
            ref,
            f"儲存口白 {ref}",
            undo_patch,
            {"narration": new_doc, "ref": ref},
            diff_pairs,
        )

    if current_narration is None:
        raise NarrationNotFoundError("尚未建立口白內容，請先擬稿或建立口白")

    if op == "propose_narration":
        if base_version is not None and base_version != current_ver:
            raise NarrationVersionConflictError(current_ver, base_version)
        working = copy.deepcopy(current_narration)
        reason = payload.get("reason", "")
        target_id: str | None = None

        if payload.get("beat_id"):
            bid = str(payload["beat_id"])
            target_id = bid
            matched = False
            for beat in working["beats"]:
                if beat["beat_id"] == bid:
                    if actor == "ai" and bool(beat.get("locked", False)):
                        raise NarrationLockedError(bid)
                    beat["proposal"] = {
                        "lines": copy.deepcopy(payload["lines"]),
                        "reason": reason,
                    }
                    matched = True
            if not matched:
                raise NarrationNotFoundError(f"找不到口白段落：{bid}")
        elif payload.get("line_id"):
            lid = str(payload["line_id"])
            target_id = lid
            matched = False
            for beat in working["beats"]:
                for line in beat["lines"]:
                    if line["line_id"] == lid:
                        if actor == "ai" and bool(beat.get("locked", False)):
                            raise NarrationLockedError(beat["beat_id"])
                        line["proposal"] = {"text": str(payload["text"]), "reason": reason}
                        matched = True
            if not matched:
                raise NarrationNotFoundError(f"找不到口白句子：{lid}")
        else:
            raise ValueError("propose_narration 需要提供 beat_id 或 line_id")

        parse_schema(working, "narration", version=1)
        undo_patch = {
            "kind": "narration_inplace",
            "version": current_ver,
            "prev_narration": copy.deepcopy(current_narration),
        }
        out_path = ctx.artifacts.kind_dir("narration") / f"v{current_ver}.json"
        atomic_write_json(out_path, working)
        return (
            current_ver,
            target_id,
            f"為 {target_id} 寫入副導紅筆建議",
            undo_patch,
            {"narration": working},
            None,
        )

    if op == "resolve_narration_proposal":
        target_id = str(payload["target_id"])
        accept = bool(payload["accept"])
        working = copy.deepcopy(current_narration)
        found = False
        for beat in working["beats"]:
            if beat["beat_id"] == target_id and beat.get("proposal"):
                if actor == "ai" and bool(beat.get("locked", False)):
                    raise NarrationLockedError(beat["beat_id"])
                if accept:
                    beat["lines"] = copy.deepcopy(beat["proposal"]["lines"])
                beat["proposal"] = None
                found = True
                break
            for line in beat["lines"]:
                if line["line_id"] == target_id and line.get("proposal"):
                    if actor == "ai" and bool(beat.get("locked", False)):
                        raise NarrationLockedError(beat["beat_id"])
                    if accept:
                        line["text"] = line["proposal"]["text"]
                    line["proposal"] = None
                    found = True
                    break
            if found:
                break
        if not found:
            raise NarrationNotFoundError(f"找不到 {target_id} 的待處理紅筆提案")

        if accept:
            working["estimated_ms"] = estimate_ms_from_beats(working["beats"])
            undo_patch = {
                "kind": "narration",
                "prev_version": current_ver,
                "prev_narration": copy.deepcopy(current_narration),
                "prev_stages": {
                    k: v.model_dump(mode="json") for k, v in ctx.project.stages.items()
                },
            }
            ref, _ = ctx.artifacts.save_artifact("narration", working)
            new_ver = ctx.artifacts.latest_version("narration")
            ctx.project.stages["narrate"] = StageState(state="done", artifact=ref)
            ctx.save_project()
            _mark_downstream_stale(ctx)
            return (
                new_ver,
                target_id,
                f"已採用 {target_id} 紅筆建議並升版為 {ref}",
                undo_patch,
                {"narration": working, "ref": ref},
                None,
            )

        parse_schema(working, "narration", version=1)
        undo_patch = {
            "kind": "narration_inplace",
            "version": current_ver,
            "prev_narration": copy.deepcopy(current_narration),
        }
        out_path = ctx.artifacts.kind_dir("narration") / f"v{current_ver}.json"
        atomic_write_json(out_path, working)
        return (
            current_ver,
            target_id,
            f"已拒絕 {target_id} 紅筆建議",
            undo_patch,
            {"narration": working},
            None,
        )

    if op == "update_caption_text":
        line_id = str(payload["line_id"])
        caption_text = payload.get("caption_text")
        working = copy.deepcopy(current_narration)
        found = False
        for beat in working["beats"]:
            for line in beat["lines"]:
                if line["line_id"] == line_id:
                    line["caption_text"] = caption_text
                    found = True
                    break
            if found:
                break
        if not found:
            raise NarrationNotFoundError(f"找不到口白句子：{line_id}")

        # Validate in-place update WITHOUT bumping version or marking voiceover/timeline stale!
        parse_schema(working, "narration", version=1)
        undo_patch = {
            "kind": "narration_inplace",
            "version": current_ver,
            "prev_narration": copy.deepcopy(current_narration),
        }
        out_path = ctx.artifacts.kind_dir("narration") / f"v{current_ver}.json"
        atomic_write_json(out_path, working)
        return (
            current_ver,
            line_id,
            f"僅更新 {line_id} 字幕顯示文字（不觸發重配音）",
            undo_patch,
            {"narration": working},
            None,
        )

    raise ValueError(f"未知的口白操作：{op}")
