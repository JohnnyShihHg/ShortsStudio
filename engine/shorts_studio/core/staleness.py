"""Causal `based_on` staleness tracking across script, narration, voiceover, and timeline."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from shorts_studio.core.project import ProjectContext


class StaleStatus(BaseModel):
    stage: str
    stale: bool = False
    reason: str | None = None
    artifact: str | None = None
    based_on: dict[str, Any] = Field(default_factory=dict)
    expected: dict[str, Any] = Field(default_factory=dict)


def compute_staleness(ctx: ProjectContext) -> dict[str, StaleStatus]:
    """Compute causal staleness for `narration`, `voiceover`, and `timeline`."""
    script_ref = ctx.artifacts.latest_ref("script")
    narration_ref = ctx.artifacts.latest_ref("narration")
    voiceover_ref = ctx.artifacts.latest_ref("voiceover")

    narration_doc = ctx.artifacts.load_artifact("narration")
    voiceover_doc = ctx.artifacts.load_artifact("voiceover")
    timeline_doc = ctx.artifacts.load_working_timeline()

    nar_mode = (
        narration_doc.get("mode", "rewrite_narration") if narration_doc else "rewrite_narration"
    )

    # 1. narration vs script
    nar_stale = False
    nar_reason: str | None = None
    nar_based_on = dict(narration_doc.get("based_on", {})) if narration_doc else {}
    nar_expected: dict[str, Any] = {}
    if narration_doc and script_ref:
        dep_script = nar_based_on.get("script")
        if dep_script and dep_script != script_ref:
            nar_stale = True
            nar_reason = "長片劇本已有更新版本"
            nar_expected["script"] = script_ref

    # 2. voiceover vs narration
    vo_stale = False
    vo_reason: str | None = None
    vo_based_on = dict(voiceover_doc.get("based_on", {})) if voiceover_doc else {}
    vo_expected: dict[str, Any] = {}
    if voiceover_doc and narration_ref:
        dep_nar = vo_based_on.get("narration")
        if dep_nar != narration_ref:
            vo_stale = True
            vo_reason = "口白內容已改版，請重新對齊配音"
            vo_expected["narration"] = narration_ref
    elif nar_mode == "rewrite_narration" and narration_doc and not voiceover_doc:
        vo_stale = False

    # 3. timeline vs voiceover (Mode B) or narration (Mode A / direct)
    tl_stale = False
    tl_reason: str | None = None
    tl_based_on = dict(timeline_doc.get("based_on", {})) if timeline_doc else {}
    tl_expected: dict[str, Any] = {}
    if timeline_doc:
        dep_vo = tl_based_on.get("voiceover")
        dep_nar = tl_based_on.get("narration")
        if dep_vo is not None:
            if voiceover_ref and dep_vo != voiceover_ref:
                tl_stale = True
                tl_reason = "配音已更新，建議重新同步時間軸"
                tl_expected["voiceover"] = voiceover_ref
            elif vo_stale:
                tl_stale = True
                tl_reason = "口白已改版且尚未重新配音對齊"
                tl_expected["narration"] = narration_ref
        elif dep_nar is not None and narration_ref and dep_nar != narration_ref:
            tl_stale = True
            tl_reason = "剪輯腳本已改版，建議重新同步時間軸"
            tl_expected["narration"] = narration_ref

    return {
        "narration": StaleStatus(
            stage="narration",
            stale=nar_stale,
            reason=nar_reason,
            artifact=narration_ref,
            based_on=nar_based_on,
            expected=nar_expected,
        ),
        "voiceover": StaleStatus(
            stage="voiceover",
            stale=vo_stale,
            reason=vo_reason,
            artifact=voiceover_ref,
            based_on=vo_based_on,
            expected=vo_expected,
        ),
        "timeline": StaleStatus(
            stage="timeline",
            stale=tl_stale,
            reason=tl_reason,
            artifact=(
                f"timeline/v{timeline_doc['version']}"
                if timeline_doc and "version" in timeline_doc
                else None
            ),
            based_on=tl_based_on,
            expected=tl_expected,
        ),
    }
