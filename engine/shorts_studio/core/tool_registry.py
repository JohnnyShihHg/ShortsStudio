"""Single-source ToolRegistry (ADR-0009): Pydantic validation, lock protection, static catalog."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from shorts_studio.core.commands import (
    CommandBus,
    CommandError,
    LockedError,
    PreconditionError,
    TargetNotFoundError,
    VersionConflictError,
)
from shorts_studio.core.commands.narration_ops import estimate_ms_from_beats
from shorts_studio.core.events import EventLog
from shorts_studio.core.project import ProjectContext, ProjectLockedError, ProjectStore
from shorts_studio.core.schemas import AssetRequest, SuggestedPrompt
from shorts_studio.core.settings import PathTraversalError
from shorts_studio.core.staleness import compute_staleness


class _ToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EmptyInput(_ToolInput):
    pass


class OpenProjectInput(_ToolInput):
    path: str = Field(min_length=1)


class CreateProjectInput(_ToolInput):
    master_path: str = Field(min_length=1)
    script_docx_path: str | None = None
    title: str | None = None
    project_dir: str | None = None


class SyncInput(_ToolInput):
    since_version: int | None = None


class JobStatusInput(_ToolInput):
    job_id: str | None = None
    cancel: bool = False


class FocusStudioInput(_ToolInput):
    step: Literal["narrate", "voice", "arrange", "deliver"] | None = None
    focus_id: str | None = None
    play_range: dict[str, int] | None = None


class SearchShotsInput(_ToolInput):
    query: str = ""
    filters: dict[str, Any] = Field(default_factory=dict)
    k: int = Field(default=8, ge=1, le=50)


class InspectFramesInput(_ToolInput):
    shot_id: str | None = None
    range_ms: dict[str, int] | None = None
    n: int = Field(default=4, ge=1, le=12)


class GetPreferencesInput(_ToolInput):
    scope: str | None = None


class RememberPreferenceInput(_ToolInput):
    rule: dict[str, Any]
    scope: str = "series"


class ImportAssetsInput(_ToolInput):
    paths: list[str] = Field(min_length=1)
    origin: Literal["external", "ai_generated"] = "external"
    provenance: dict[str, Any] | None = None
    request_id: str | None = None


class CreateAssetRequestInput(_ToolInput):
    beat_id: str = Field(min_length=1)
    need: str = Field(min_length=1)
    duration_ms: int = Field(default=3000, ge=1)
    aspect: Literal["9:16", "16:9", "1:1"] = "9:16"
    style: Literal["anime", "photoreal", "other"] | None = None
    reference_frames: list[str] = Field(default_factory=list)
    suggested_prompt: dict[str, Any] | None = None


class GetScriptInput(_ToolInput):
    range: dict[str, Any] | None = None


class GetStoryLinesInput(_ToolInput):
    range: dict[str, int] | None = None


class ProposeNarrationInput(_ToolInput):
    beat_id: str | None = None
    line_id: str | None = None
    lines: list[dict[str, Any]] | None = None
    text: str | None = None
    reason: str = ""
    base_version: int | None = None


class SaveNarrationInput(_ToolInput):
    beats: list[dict[str, Any]]
    base_version: int | None = None
    mode: Literal["condense_original", "rewrite_narration"] | None = None
    target_ms: int | None = Field(default=None, ge=1000)
    max_ms: int | None = Field(default=None, ge=45000)
    episode_part: int | None = Field(default=None, ge=1)
    voice: Literal["first_person", "third_person", "narrator"] | None = None
    ai_reason: str | None = None
    finalize: bool = False


class ResolveNarrationProposalInput(_ToolInput):
    target_id: str = Field(min_length=1)
    accept: bool


class ExportNarrationTextInput(_ToolInput):
    mode: Literal["subtitle_lines", "tts_paragraphs"] = "subtitle_lines"


class ImportVoiceoverInput(_ToolInput):
    paths: list[str] = Field(min_length=1)
    gap_ms: int = Field(default=180, ge=0, le=3000)


class UpdateCaptionTextInput(_ToolInput):
    line_id: str = Field(min_length=1)
    caption_text: str | None = None


class GetUntaggedShotsInput(_ToolInput):
    shot_ids: list[str] | None = None
    batch: int = Field(default=12, ge=1, le=36)


class WriteShotAnnotationsInput(_ToolInput):
    items: list[dict[str, Any]]


class BuildTimelineInput(_ToolInput):
    strategy: Literal["auto", "sequential", "selective"] = "auto"
    pacing: Literal["fast", "standard", "relaxed"] | None = None


class SetPacingInput(_ToolInput):
    pacing: Literal["fast", "standard", "relaxed"]
    base_version: int | None = None


class ProposeClipReplacementInput(_ToolInput):
    clip_id: str = Field(min_length=1)
    src: dict[str, Any]
    layout: str | None = None
    reason: str = ""
    base_version: int | None = None


class ReplaceSrcInput(_ToolInput):
    clip_id: str = Field(min_length=1)
    src: dict[str, Any]
    layout: Literal["fill", "fit_blur", "fit_black"] | None = None
    fit_zoom: float | None = Field(default=None, ge=1.0, le=3.5)
    crop: dict[str, Any] | None = None
    reason: str | None = None
    base_version: int | None = None


class PickCandidateInput(_ToolInput):
    clip_id: str = Field(min_length=1)
    candidate_index: int = Field(ge=0)
    base_version: int | None = None


class SplitClipInput(_ToolInput):
    clip_id: str = Field(min_length=1)
    split_ms: int | None = Field(default=None, ge=0)
    offset_ms: int | None = Field(default=None, ge=1)
    at_line_id: str | None = None
    base_version: int | None = None


class TrimClipInput(_ToolInput):
    clip_id: str = Field(min_length=1)
    in_ms: int | None = Field(default=None, ge=0)
    out_ms: int | None = Field(default=None, ge=1)
    base_version: int | None = None


class SlipClipInput(_ToolInput):
    clip_id: str = Field(min_length=1)
    delta_ms: int | None = None
    in_ms: int | None = Field(default=None, ge=0)
    base_version: int | None = None


class SetLayoutInput(_ToolInput):
    clip_id: str = Field(min_length=1)
    layout: Literal["fill", "fit_blur", "fit_black"]
    shot_id: str | None = None
    fit_zoom: float | None = Field(default=None, ge=1.0, le=3.5)
    base_version: int | None = None


class SetCropInput(_ToolInput):
    clip_id: str = Field(min_length=1)
    shot_id: str | None = None
    crop: dict[str, Any] | None = None
    cx: float | None = Field(default=None, ge=0.0, le=1.0)
    cy: float | None = Field(default=None, ge=0.0, le=1.0)
    zoom: float | None = Field(default=None, gt=0.0)
    fit_zoom: float | None = Field(default=None, ge=1.0, le=3.5)
    base_version: int | None = None


class SetFxInput(_ToolInput):
    clip_id: str = Field(min_length=1)
    sub_blur: Literal["auto", "off", "manual"] | None = None
    blur_box: dict[str, float] | None = None
    base_version: int | None = None


class SetMusicInput(_ToolInput):
    src: dict[str, Any] | None = None
    gain_db: float | None = None
    duck_under: str | None = None
    fade_in_ms: int | None = Field(default=None, ge=0)
    fade_out_ms: int | None = Field(default=None, ge=0)
    at_ms: int | None = Field(default=None, ge=0)
    clear: bool = False
    base_version: int | None = None


class SetLockInput(_ToolInput):
    clip_id: str = Field(min_length=1)
    locked: bool
    base_version: int | None = None


class UndoInput(_ToolInput):
    txn: str | None = None


class ExportCapcutInput(_ToolInput):
    include_logo: bool | None = None
    output_dir: str | None = None


class RenderVideoInput(_ToolInput):
    kind: Literal["preview", "final"] = "final"
    include_logo: bool | None = None


class ToolResult(BaseModel):
    isError: bool = False
    error_code: str | None = None
    message: str = "ok"
    data: dict[str, Any] | None = None


@dataclass(frozen=True)
class ToolDef:
    name: str
    description: str
    input_model: type[BaseModel]
    mutating: bool
    handler: Callable[[BaseModel, str], dict[str, Any] | ToolResult]


class ToolRegistry:
    """Unified tool catalog shared identically by HTTP API and MCP server."""

    def __init__(self) -> None:
        self._tools: dict[str, ToolDef] = {}

    def register(self, tool: ToolDef, *, overwrite: bool = True) -> None:
        if not overwrite and tool.name in self._tools:
            raise ValueError(f"Duplicate tool registration: {tool.name}")
        self._tools[tool.name] = tool

    def add_tool(
        self,
        *,
        name: str,
        description: str,
        input_model: type[BaseModel],
        handler: Callable[[BaseModel, str], dict[str, Any] | ToolResult],
        mutating: bool = False,
        overwrite: bool = True,
    ) -> None:
        self.register(
            ToolDef(
                name=name,
                description=description,
                input_model=input_model,
                mutating=mutating,
                handler=handler,
            ),
            overwrite=overwrite,
        )

    def get_tool(self, name: str) -> ToolDef:
        if name not in self._tools:
            raise KeyError(f"找不到工具：{name}")
        return self._tools[name]

    def list_tools(self) -> list[dict[str, Any]]:
        return [
            {
                "name": t.name,
                "description": t.description,
                "mutating": t.mutating,
                "inputSchema": t.input_model.model_json_schema(),
            }
            for t in self._tools.values()
        ]

    def call(
        self,
        name: str,
        raw_args: dict[str, Any] | None = None,
        *,
        actor: Literal["user", "ai", "system"] = "user",
    ) -> tuple[int, dict[str, Any]]:
        tool = self._tools.get(name)
        if tool is None:
            return (
                404,
                ToolResult(
                    isError=True,
                    error_code="TOOL_NOT_FOUND",
                    message=f"找不到工具：{name}",
                ).model_dump(mode="json"),
            )

        try:
            validated = tool.input_model.model_validate(raw_args or {})
        except ValidationError as exc:
            first = exc.errors()[0] if exc.errors() else {}
            loc = ".".join(str(p) for p in first.get("loc", []))
            msg = first.get("msg", "參數格式錯誤")
            detail = f"{loc}: {msg}" if loc else msg
            return (
                400,
                ToolResult(
                    isError=True,
                    error_code="VALIDATION_ERROR",
                    message=f"參數格式不正確（{detail}）",
                ).model_dump(mode="json"),
            )

        try:
            out = tool.handler(validated, actor)
            if isinstance(out, ToolResult):
                status = 409 if out.isError else 200
                return status, out.model_dump(mode="json")
            return (
                200,
                ToolResult(
                    isError=False,
                    error_code=None,
                    message="ok",
                    data=out,
                ).model_dump(mode="json"),
            )
        except LockedError as exc:
            return (
                423,
                ToolResult(
                    isError=True,
                    error_code="LOCKED",
                    message=str(exc),
                ).model_dump(mode="json"),
            )
        except ProjectLockedError as exc:
            return (
                423,
                ToolResult(
                    isError=True,
                    error_code="PROJECT_LOCKED",
                    message=str(exc),
                ).model_dump(mode="json"),
            )
        except VersionConflictError as exc:
            return (
                409,
                ToolResult(
                    isError=True,
                    error_code="VERSION_CONFLICT",
                    message=str(exc),
                    data={"current_version": exc.current_version, "diff": exc.diff},
                ).model_dump(mode="json"),
            )
        except PreconditionError as exc:
            return (
                409,
                ToolResult(
                    isError=True,
                    error_code="PRECONDITION_NOT_MET",
                    message=str(exc),
                ).model_dump(mode="json"),
            )
        except PathTraversalError as exc:
            return (
                400,
                ToolResult(
                    isError=True,
                    error_code="PATH_TRAVERSAL",
                    message=str(exc),
                ).model_dump(mode="json"),
            )
        except (TargetNotFoundError, FileNotFoundError) as exc:
            return (
                404,
                ToolResult(
                    isError=True,
                    error_code="NOT_FOUND",
                    message=str(exc),
                ).model_dump(mode="json"),
            )
        except (CommandError, ValueError) as exc:
            return (
                400,
                ToolResult(
                    isError=True,
                    error_code="COMMAND_ERROR",
                    message=str(exc),
                ).model_dump(mode="json"),
            )


def build_core_registry(
    *,
    store: ProjectStore | None = None,
    current_project_getter: Callable[[], ProjectContext | None] | None = None,
    project_opener: Callable[[Path], ProjectContext] | None = None,
    project_creator: Callable[[CreateProjectInput], ProjectContext] | None = None,
    job_manager: Any | None = None,
    focus_handler: Callable[[dict[str, Any]], None] | None = None,
    extra_registrars: list[Callable[[ToolRegistry], None]] | None = None,
) -> ToolRegistry:
    """Create ToolRegistry with all ADR-0009 tools statically registered."""
    reg = ToolRegistry()
    bus = CommandBus()
    active_store = store or ProjectStore()

    def _ctx() -> ProjectContext:
        ctx = current_project_getter() if current_project_getter else None
        if ctx is None:
            raise PreconditionError("尚未開啟專案，請先建立或開啟專案")
        return ctx

    def _not_mounted(feature: str) -> Callable[[BaseModel, str], dict[str, Any]]:
        def _handler(_args: BaseModel, _actor: str) -> dict[str, Any]:
            raise PreconditionError(f"功能模組尚未掛載：{feature}")

        return _handler

    # --- Project & general tools ---
    def _list_projects(_args: BaseModel, _actor: str) -> dict[str, Any]:
        return {"projects": active_store.list_projects()}

    def _open_project(args: BaseModel, _actor: str) -> dict[str, Any]:
        assert isinstance(args, OpenProjectInput)
        target = Path(args.path)
        ctx = project_opener(target) if project_opener else active_store.open_project(target)
        return {
            "project": ctx.project.model_dump(by_alias=True, exclude_none=True, mode="json"),
            "project_dir": str(ctx.project_dir),
            "relocated_media": ctx.relocated_media,
        }

    def _create_project(args: BaseModel, _actor: str) -> dict[str, Any]:
        assert isinstance(args, CreateProjectInput)
        if project_creator:
            ctx = project_creator(args)
        else:
            ctx = active_store.create_project(
                master_path=args.master_path,
                script_docx_path=args.script_docx_path,
                title=args.title,
                project_dir=args.project_dir,
            )
        return {
            "project": ctx.project.model_dump(by_alias=True, exclude_none=True, mode="json"),
            "project_dir": str(ctx.project_dir),
        }

    def _get_project(_args: BaseModel, _actor: str) -> dict[str, Any]:
        ctx = _ctx()
        return {
            "project": ctx.project.model_dump(by_alias=True, exclude_none=True, mode="json"),
            "project_dir": str(ctx.project_dir),
            "staleness": {k: v.model_dump(mode="json") for k, v in compute_staleness(ctx).items()},
        }

    def _sync(args: BaseModel, _actor: str) -> dict[str, Any]:
        assert isinstance(args, SyncInput)
        ctx = _ctx()
        tl = ctx.artifacts.load_working_timeline()
        nar = ctx.artifacts.load_artifact("narration")
        vo = ctx.artifacts.load_artifact("voiceover")
        edits = EventLog(ctx.events_path).recent_user_edits_since_ai()
        return {
            "project": ctx.project.model_dump(by_alias=True, exclude_none=True, mode="json"),
            "narration": nar,
            "voiceover": vo,
            "timeline": tl,
            "staleness": {k: v.model_dump(mode="json") for k, v in compute_staleness(ctx).items()},
            "user_edits_since_last_call": edits,
        }

    def _job_status(args: BaseModel, _actor: str) -> dict[str, Any]:
        assert isinstance(args, JobStatusInput)
        if job_manager is None:
            return {"jobs": []}
        if args.job_id:
            if args.cancel:
                cancelled = job_manager.cancel(args.job_id)
                job = job_manager.get(args.job_id)
                return {"cancelled": cancelled, "job": job.model_dump(mode="json") if job else None}
            job = job_manager.get(args.job_id)
            if job is None:
                raise TargetNotFoundError(f"找不到工作：{args.job_id}")
            return {"job": job.model_dump(mode="json")}
        return {"jobs": [j.model_dump(mode="json") for j in job_manager.list_jobs()]}

    def _focus_studio(args: BaseModel, _actor: str) -> dict[str, Any]:
        assert isinstance(args, FocusStudioInput)
        payload = args.model_dump(mode="json", exclude_none=True)
        if focus_handler is not None:
            focus_handler(payload)
        return {"focused": payload}

    def _create_asset_request(args: BaseModel, _actor: str) -> dict[str, Any]:
        assert isinstance(args, CreateAssetRequestInput)
        ctx = _ctx()
        req = AssetRequest(
            request_id=f"req_{uuid.uuid4().hex[:8]}",
            beat_id=args.beat_id,
            need=args.need,
            duration_ms=args.duration_ms,
            aspect=args.aspect,
            style=args.style,
            reference_frames=list(args.reference_frames),
            suggested_prompt=(
                SuggestedPrompt.model_validate(args.suggested_prompt)
                if args.suggested_prompt
                else None
            ),
            status="open",
        )
        reqs = list(ctx.project.asset_requests or [])
        reqs.append(req)
        ctx.project.asset_requests = reqs
        ctx.save_project()
        return {"asset_request": req.model_dump(mode="json", exclude_none=True)}

    def _list_asset_requests(_args: BaseModel, _actor: str) -> dict[str, Any]:
        ctx = _ctx()
        reqs = ctx.project.asset_requests or []
        return {"asset_requests": [r.model_dump(mode="json", exclude_none=True) for r in reqs]}

    # --- Narrate / Voice / Arrange / CommandBus core tools ---
    def _get_script(_args: BaseModel, _actor: str) -> dict[str, Any]:
        ctx = _ctx()
        script = ctx.artifacts.load_artifact("script")
        if script is None:
            raise PreconditionError("尚未解析劇本，請先匯入或索引長片劇本")
        return {"script": script}

    def _propose_narration(args: BaseModel, actor: str) -> dict[str, Any]:
        assert isinstance(args, ProposeNarrationInput)
        res = bus.execute(
            _ctx(),
            "propose_narration",
            args.model_dump(mode="json", exclude_none=True),
            actor=actor,  # type: ignore[arg-type]
            base_version=args.base_version,
        )
        return res.model_dump(mode="json")

    def _save_narration(args: BaseModel, actor: str) -> dict[str, Any]:
        assert isinstance(args, SaveNarrationInput)
        res = bus.execute(
            _ctx(),
            "save_narration",
            args.model_dump(mode="json", exclude_none=True),
            actor=actor,  # type: ignore[arg-type]
            base_version=args.base_version,
        )
        return res.model_dump(mode="json")

    def _resolve_narration_proposal(args: BaseModel, actor: str) -> dict[str, Any]:
        assert isinstance(args, ResolveNarrationProposalInput)
        res = bus.execute(
            _ctx(),
            "resolve_narration_proposal",
            args.model_dump(mode="json"),
            actor=actor,  # type: ignore[arg-type]
        )
        return res.model_dump(mode="json")

    def _estimate_narration_duration(_args: BaseModel, _actor: str) -> dict[str, Any]:
        ctx = _ctx()
        nar = ctx.artifacts.load_artifact("narration")
        if nar is None:
            raise PreconditionError("尚未建立口白草稿")
        est = estimate_ms_from_beats(nar.get("beats", []))
        return {
            "estimated_ms": est,
            "target_ms": nar.get("target_ms", 55000),
            "max_ms": nar.get("max_ms", 180000),
            "exceeds_max": est > int(nar.get("max_ms", 180000)),
        }

    def _export_narration_text(args: BaseModel, _actor: str) -> dict[str, Any]:
        assert isinstance(args, ExportNarrationTextInput)
        ctx = _ctx()
        nar = ctx.artifacts.load_artifact("narration")
        if nar is None:
            raise PreconditionError("尚未建立口白草稿")
        lines_out: list[str] = []
        if args.mode == "subtitle_lines":
            for beat in nar.get("beats", []):
                for line in beat.get("lines", []):
                    lines_out.append(str(line.get("caption_text") or line["text"]))
            text = "\n".join(lines_out)
        else:
            paras: list[str] = []
            for beat in nar.get("beats", []):
                joined = "，".join(
                    str(line["text"]).rstrip("，。！？,.!?") for line in beat.get("lines", [])
                )
                if joined:
                    if not joined.endswith(("。", "！", "？")):
                        joined += "。"
                    paras.append(joined)
            text = "\n".join(paras)
        return {"mode": args.mode, "text": text}

    def _get_alignment(_args: BaseModel, _actor: str) -> dict[str, Any]:
        ctx = _ctx()
        vo = ctx.artifacts.load_artifact("voiceover")
        if vo is None:
            raise PreconditionError("尚未進行配音對齊")
        return {"voiceover": vo}

    def _update_caption_text(args: BaseModel, actor: str) -> dict[str, Any]:
        assert isinstance(args, UpdateCaptionTextInput)
        res = bus.execute(
            _ctx(),
            "update_caption_text",
            args.model_dump(mode="json"),
            actor=actor,  # type: ignore[arg-type]
        )
        return res.model_dump(mode="json")

    def _get_timeline(_args: BaseModel, _actor: str) -> dict[str, Any]:
        ctx = _ctx()
        tl = ctx.artifacts.load_working_timeline()
        if tl is None:
            raise PreconditionError("尚未建立時間軸，請先執行 build_timeline")
        return {"timeline": tl}

    def _cmd_tool(op_name: str):
        def _handler(args: BaseModel, actor: str) -> dict[str, Any]:
            payload = args.model_dump(mode="json", exclude_none=True)
            base_ver = payload.pop("base_version", None)
            if op_name == "undo" and "txn" in payload:
                payload["txn_id"] = payload.pop("txn")
            res = bus.execute(
                _ctx(),
                op_name,
                payload,
                actor=actor,  # type: ignore[arg-type]
                base_version=base_ver,
            )
            return res.model_dump(mode="json")

        return _handler

    # Register all 48 tools statically (ADR-0009)
    reg.add_tool(
        name="list_projects",
        description="列出本機專案目錄中的所有 Shorts Studio 專案。",
        input_model=EmptyInput,
        handler=_list_projects,
    )
    reg.add_tool(
        name="open_project",
        description="開啟指定路徑的既有專案並執行媒體重定位檢查。",
        input_model=OpenProjectInput,
        mutating=True,
        handler=_open_project,
    )
    reg.add_tool(
        name="create_project",
        description="以長片母帶與選配劇本 docx 建立新專案。",
        input_model=CreateProjectInput,
        mutating=True,
        handler=_create_project,
    )
    reg.add_tool(
        name="get_project",
        description="取得目前開啟專案的資訊與因果過期狀態。",
        input_model=EmptyInput,
        handler=_get_project,
    )
    reg.add_tool(
        name="sync",
        description="同步專案、口白、配音、時間軸與近期使用者手動修改紀錄。",
        input_model=SyncInput,
        handler=_sync,
    )
    reg.add_tool(
        name="job_status",
        description="查詢或取消背景工作進度。",
        input_model=JobStatusInput,
        handler=_job_status,
    )
    reg.add_tool(
        name="focus_studio",
        description="引導工作台切換至指定步驟與片段並預覽。",
        input_model=FocusStudioInput,
        handler=_focus_studio,
    )
    reg.add_tool(
        name="search_shots",
        description="搜尋長片鏡頭並依語意、偏好與品質排序。",
        input_model=SearchShotsInput,
        handler=_not_mounted("鏡頭搜尋"),
    )
    reg.add_tool(
        name="inspect_frames",
        description="從本機代理檔擷取指定鏡頭或區間的縮圖供看圖確認。",
        input_model=InspectFramesInput,
        handler=_not_mounted("縮圖檢視"),
    )
    reg.add_tool(
        name="get_preferences",
        description="讀取已學習的剪輯偏好規則與口白定稿範例。",
        input_model=GetPreferencesInput,
        handler=_not_mounted("偏好學習"),
    )
    reg.add_tool(
        name="remember_preference",
        description="記錄或確認一條明確的剪輯偏好規則。",
        input_model=RememberPreferenceInput,
        mutating=True,
        handler=_not_mounted("偏好學習"),
    )
    reg.add_tool(
        name="review_learned",
        description="檢視待確認之統計偏好與近期口白修改範例。",
        input_model=EmptyInput,
        handler=_not_mounted("偏好學習"),
    )
    reg.add_tool(
        name="import_assets",
        description="匯入外部補拍 9:16 影片或靜態圖至專案。",
        input_model=ImportAssetsInput,
        mutating=True,
        handler=_not_mounted("外部素材匯入"),
    )
    reg.add_tool(
        name="create_asset_request",
        description="建立缺鏡補拍需求單（含參考截圖與提示詞）。",
        input_model=CreateAssetRequestInput,
        mutating=True,
        handler=_create_asset_request,
    )
    reg.add_tool(
        name="list_asset_requests",
        description="列出目前專案的缺鏡補拍需求單。",
        input_model=EmptyInput,
        handler=_list_asset_requests,
    )
    reg.add_tool(
        name="ingest_status",
        description="查詢代理檔、鏡頭切分與台詞索引進度。",
        input_model=EmptyInput,
        handler=_not_mounted("背景索引"),
    )
    reg.add_tool(
        name="get_untagged_shots",
        description="取得尚未精標的候選鏡頭縮圖批次。",
        input_model=GetUntaggedShotsInput,
        handler=_not_mounted("候選鏡頭標註"),
    )
    reg.add_tool(
        name="write_shot_annotations",
        description="寫回候選鏡頭之描述、英文分類標籤與主體框。",
        input_model=WriteShotAnnotationsInput,
        mutating=True,
        handler=_not_mounted("候選鏡頭標註"),
    )
    reg.add_tool(
        name="get_script",
        description="讀取已解析的長片劇本結構。",
        input_model=GetScriptInput,
        handler=_get_script,
    )
    reg.add_tool(
        name="get_story_lines",
        description="讀取長片原台詞時間碼清單。",
        input_model=GetStoryLinesInput,
        handler=_not_mounted("長片台詞索引"),
    )
    reg.add_tool(
        name="propose_narration",
        description="對口白段落或句子寫入副導紅筆建議。",
        input_model=ProposeNarrationInput,
        mutating=True,
        handler=_propose_narration,
    )
    reg.add_tool(
        name="save_narration",
        description="整段儲存 Short 剪輯腳本與口白快照。",
        input_model=SaveNarrationInput,
        mutating=True,
        handler=_save_narration,
    )
    reg.add_tool(
        name="resolve_narration_proposal",
        description="採用或拒絕指定的副導紅筆口白提案。",
        input_model=ResolveNarrationProposalInput,
        mutating=True,
        handler=_resolve_narration_proposal,
    )
    reg.add_tool(
        name="estimate_narration_duration",
        description="依字數與語速確定性估算口白總時長。",
        input_model=EmptyInput,
        handler=_estimate_narration_duration,
    )
    reg.add_tool(
        name="export_narration_text",
        description="匯出逐行字幕稿或 MiniMax TTS 自然斷句配音稿。",
        input_model=ExportNarrationTextInput,
        handler=_export_narration_text,
    )
    reg.add_tool(
        name="import_voiceover",
        description="匯入單檔或多檔分句配音 MP3/WAV。",
        input_model=ImportVoiceoverInput,
        mutating=True,
        handler=_not_mounted("配音匯入"),
    )
    reg.add_tool(
        name="align_voiceover",
        description="執行 sherpa-onnx 強制對齊並自動初排時間軸。",
        input_model=EmptyInput,
        mutating=True,
        handler=_not_mounted("語音強制對齊"),
    )
    reg.add_tool(
        name="get_alignment",
        description="讀取目前配音逐句對齊時間軸結果。",
        input_model=EmptyInput,
        handler=_get_alignment,
    )
    reg.add_tool(
        name="update_caption_text",
        description="僅修改字幕顯示文字（不重配音、不觸發下游過期）。",
        input_model=UpdateCaptionTextInput,
        mutating=True,
        handler=_update_caption_text,
    )
    reg.add_tool(
        name="build_timeline",
        description="依口白與長片索引確定性自動初排時間軸。",
        input_model=BuildTimelineInput,
        mutating=True,
        handler=_not_mounted("自動排片"),
    )
    reg.add_tool(
        name="get_timeline",
        description="讀取目前編輯中時間軸。",
        input_model=EmptyInput,
        handler=_get_timeline,
    )
    reg.add_tool(
        name="set_pacing",
        description="切換快／標準／緩節奏並保留鎖定段落。",
        input_model=SetPacingInput,
        mutating=True,
        handler=_cmd_tool("set_pacing"),
    )
    reg.add_tool(
        name="propose_clip_replacement",
        description="對時間軸片段寫入副導紅筆換鏡建議。",
        input_model=ProposeClipReplacementInput,
        mutating=True,
        handler=_cmd_tool("propose_clip"),
    )
    reg.add_tool(
        name="replace_src",
        description="直接替換片段的母帶來源區間。",
        input_model=ReplaceSrcInput,
        mutating=True,
        handler=_cmd_tool("replace_src"),
    )
    reg.add_tool(
        name="pick_candidate",
        description="選用片段候選清單中的指定畫面並紀錄偏好訊號。",
        input_model=PickCandidateInput,
        mutating=True,
        handler=_cmd_tool("pick_candidate"),
    )
    reg.add_tool(
        name="split_clip",
        description="在指定位置將一段視訊片段分割為兩段。",
        input_model=SplitClipInput,
        mutating=True,
        handler=_cmd_tool("split_clip"),
    )
    reg.add_tool(
        name="trim_clip",
        description="修剪片段起訖時間並自動同步內部鏡頭區間。",
        input_model=TrimClipInput,
        mutating=True,
        handler=_cmd_tool("trim"),
    )
    reg.add_tool(
        name="slip_clip",
        description="滑動片段來源區間並同步內部鏡頭。",
        input_model=SlipClipInput,
        mutating=True,
        handler=_cmd_tool("slip"),
    )
    reg.add_tool(
        name="set_layout",
        description="設定片段或內部指定鏡頭的 9:16 版面（fill / fit_blur / fit_black）。",
        input_model=SetLayoutInput,
        mutating=True,
        handler=_cmd_tool("set_layout"),
    )
    reg.add_tool(
        name="set_crop",
        description="調整片段或內部鏡頭的裁切偏移與縮放。",
        input_model=SetCropInput,
        mutating=True,
        handler=_cmd_tool("set_crop"),
    )
    reg.add_tool(
        name="set_fx",
        description="設定原片燒入字幕模糊遮罩參數。",
        input_model=SetFxInput,
        mutating=True,
        handler=_cmd_tool("set_fx"),
    )
    reg.add_tool(
        name="set_music",
        description="設定或調整背景配樂與淡出參數。",
        input_model=SetMusicInput,
        mutating=True,
        handler=_cmd_tool("set_music"),
    )
    reg.add_tool(
        name="set_lock",
        description="鎖定或解除鎖定指定時間軸片段。",
        input_model=SetLockInput,
        mutating=True,
        handler=_cmd_tool("set_lock"),
    )
    reg.add_tool(
        name="undo",
        description="復原上一筆修改操作。",
        input_model=UndoInput,
        mutating=True,
        handler=_cmd_tool("undo"),
    )
    reg.add_tool(
        name="export_capcut_draft",
        description="輸出相容剪映免費版 6.0–10.0 之新草稿資料夾。",
        input_model=ExportCapcutInput,
        mutating=True,
        handler=_not_mounted("剪映草稿輸出"),
    )
    reg.add_tool(
        name="export_srt",
        description="匯出目前時間軸對應之 SRT 字幕檔。",
        input_model=EmptyInput,
        mutating=True,
        handler=_not_mounted("SRT 輸出"),
    )
    reg.add_tool(
        name="render_video",
        description="以 ffmpeg 渲染 9:16 預覽或成品 MP4。",
        input_model=RenderVideoInput,
        mutating=True,
        handler=_not_mounted("9:16 影片渲染"),
    )
    reg.add_tool(
        name="get_qc_report",
        description="讀取產出影片與草稿的品管檢驗報告。",
        input_model=EmptyInput,
        handler=_not_mounted("品管檢查"),
    )

    if extra_registrars:
        for register_fn in extra_registrars:
            register_fn(reg)

    return reg
