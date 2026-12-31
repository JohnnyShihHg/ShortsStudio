"""Track B domain tool registrations for core.ToolRegistry (P1-06..P1-12)."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from shorts_studio.core.commands import CommandBus, PreconditionError
from shorts_studio.core.schemas import (
    AssetRequest,
    NarrationBeat,
    NarrationLine,
    NarrationV1,
    ScriptV1,
    StageState,
    SuggestedPrompt,
    TimelineV1,
    VoiceoverV1,
)
from shorts_studio.core.settings import safe_join
from shorts_studio.media.annotate import get_untagged_shots, write_shot_annotations
from shorts_studio.media.importers.external import import_external_assets
from shorts_studio.media.qc import run_qc_report
from shorts_studio.media.render import export_srt, render_video
from shorts_studio.media.scenes import load_shots
from shorts_studio.media.script_docx import parse_script_docx
from shorts_studio.media.sheets import extract_shot_frames
from shorts_studio.prefs.store import (
    load_preferences,
    remember_preference,
    review_learned,
)
from shorts_studio.search.shot_search import search_shots
from shorts_studio.stages.arrange import (
    build_timeline,
    generate_missing_shot_pack,
    set_pacing,
)
from shorts_studio.stages.deliver.capcut import export_capcut_draft
from shorts_studio.stages.narrate import (
    estimate_narration_duration,
    export_narration_text,
    extract_condense_narration,
)
from shorts_studio.stages.voice import import_and_align_voiceover, prepare_original_voice_timeline

# --- Input Models ---


class SearchShotsInput(BaseModel):
    query: str = ""
    filters: dict[str, str] | None = None
    role: str | None = None
    k: int = Field(default=8, ge=1, le=50)


class InspectFramesInput(BaseModel):
    shot_id: str | None = None
    asset_id: str = "m1"
    start_ms: int | None = None
    end_ms: int | None = None
    n: int = Field(default=4, ge=1, le=12)


class GetPreferencesInput(BaseModel):
    scope: Literal["global", "series", "creator", "project", "narration"] = "series"


class RememberPreferenceInput(BaseModel):
    field: str
    value: str
    role: Literal["hook", "setup", "rising", "twist", "cliffhanger"] | None = None
    description: str | None = None
    scope: Literal["global", "series", "creator", "project"] = "series"


class ReviewLearnedInput(BaseModel):
    rule_id: str | None = None
    action: Literal["confirm", "reject", "retire"] | None = None


class ImportAssetsInput(BaseModel):
    paths: list[str]
    origin: Literal["external", "ai_generated"] = "ai_generated"
    request_id: str | None = None
    tool: str | None = None
    prompt: str | None = None
    duration_ms: int = Field(default=4000, ge=500)
    at_ms: int = Field(default=0, ge=0)


class CreateAssetRequestInput(BaseModel):
    beat_id: str = Field(min_length=1)
    need: str = Field(min_length=1)
    duration_ms: int = Field(default=3000, ge=1)
    aspect: Literal["9:16", "16:9", "1:1"] = "9:16"
    style: Literal["anime", "photoreal", "other"] | None = None
    reference_frames: list[str] = Field(default_factory=list)
    suggested_prompt: dict[str, Any] | None = None
    neighbor_timestamps_ms: list[int] | None = None
    asset_id: str = "m1"


class IngestStatusInput(BaseModel):
    pass


class GetUntaggedShotsInput(BaseModel):
    shot_ids: list[str] | None = None
    batch: int = Field(default=12, ge=1, le=50)


class WriteShotAnnotationsInput(BaseModel):
    items: list[dict[str, Any]]


class GetStoryLinesInput(BaseModel):
    start_idx: int = Field(default=0, ge=0)
    limit: int = Field(default=100, ge=1, le=500)


class ExtractCondenseNarrationInput(BaseModel):
    asset_id: str = "m1"
    target_ms: int = Field(default=55000, ge=1000)
    max_ms: int = Field(default=180000, ge=45000)


class EstimateNarrationDurationInput(BaseModel):
    chars_per_sec: float = Field(default=4.6, gt=1.0, le=12.0)


class ExportNarrationTextInput(BaseModel):
    mode: Literal["subtitle_lines", "tts_paragraphs"] = "subtitle_lines"


class ImportVoiceoverInput(BaseModel):
    paths: list[str]
    gap_ms: int = Field(default=180, ge=0, le=2000)


class AlignVoiceoverInput(BaseModel):
    paths: list[str] | None = None
    gap_ms: int = Field(default=180, ge=0, le=2000)


class BuildTimelineInput(BaseModel):
    strategy: Literal["auto", "sequential", "selective"] = "auto"
    pacing: Literal["fast", "standard", "relaxed"] = "standard"
    bgm_path: str | None = None


class ProposeNarrationInput(BaseModel):
    beat_id: str | None = None
    line_id: str | None = None
    lines: list[dict[str, Any]] | None = None
    text: str | None = None
    reason: str = ""
    base_version: int | None = None
    mode: Literal["condense_original", "rewrite_narration"] | None = None
    deterministic: bool = False
    target_ms: int = Field(default=55000, ge=1000)
    max_ms: int = Field(default=180000, ge=45000)


class SetPacingInput(BaseModel):
    pacing: Literal["fast", "standard", "relaxed"]
    base_version: int | None = None


class ClipProposalActionInput(BaseModel):
    clip_id: str = Field(min_length=1)
    base_version: int | None = None


class ExportCapcutDraftInput(BaseModel):
    out_root: str | None = None
    include_logo: bool = True


class ExportSrtInput(BaseModel):
    out_path: str | None = None


class RenderVideoInput(BaseModel):
    kind: Literal["preview", "final"] = "final"
    include_logo: bool = True
    out_path: str | None = None


class GetQcReportInput(BaseModel):
    pass


# --- Context Helpers ---


def _require_project_ctx(runtime_ctx: Any) -> Any:
    if runtime_ctx is None:
        raise PreconditionError("尚未開啟任何專案，請先建立或開啟專案")
    if hasattr(runtime_ctx, "current_project"):
        return runtime_ctx.current_project()
    if getattr(runtime_ctx, "project_dir", None) is not None:
        return runtime_ctx
    raise PreconditionError("尚未開啟任何專案，請先建立或開啟專案")


def _get_bus(runtime_ctx: Any, ctx: Any) -> CommandBus:
    bus = getattr(runtime_ctx, "bus", None) or getattr(ctx, "command_bus", None)
    if bus is not None:
        return bus
    return CommandBus()


def _resolve_input_path(proj: Path, raw_path: str) -> str:
    candidate = Path(raw_path)
    if candidate.is_absolute():
        return str(candidate)
    in_proj = safe_join(proj, raw_path)
    if in_proj.is_file():
        return str(in_proj)
    return raw_path


def _load_artifact(ctx: Any, kind: str) -> Any:
    artifacts = getattr(ctx, "artifacts", None) or getattr(ctx, "artifact_store", None)
    if artifacts is not None and hasattr(artifacts, "load_latest"):
        return artifacts.load_latest(kind)
    if artifacts is not None and hasattr(artifacts, "load_artifact"):
        raw = (
            artifacts.load_working_timeline()
            if kind == "timeline" and hasattr(artifacts, "load_working_timeline")
            else artifacts.load_artifact(kind)
        )
        if raw is None:
            return None
        if kind == "script":
            return ScriptV1.model_validate(raw)
        if kind == "narration":
            return NarrationV1.model_validate(raw)
        if kind == "voiceover":
            return VoiceoverV1.model_validate(raw)
        if kind == "timeline":
            return TimelineV1.model_validate(raw)
        return raw
    # Fallback direct read for standalone duck-typed contexts
    proj_dir = Path(ctx.project_dir)
    if kind == "timeline":
        working = proj_dir / "artifacts" / "timeline" / "working.json"
        if working.is_file():
            return TimelineV1.model_validate_json(working.read_text(encoding="utf-8"))
    art_dir = proj_dir / "artifacts" / kind
    if art_dir.is_dir():
        files = sorted(art_dir.glob("v*.json"))
        if files:
            data = json.loads(files[-1].read_text(encoding="utf-8"))
            if kind == "script":
                return ScriptV1.model_validate(data)
            if kind == "narration":
                return NarrationV1.model_validate(data)
            if kind == "voiceover":
                return VoiceoverV1.model_validate(data)
            if kind == "timeline":
                return TimelineV1.model_validate(data)
    return None


def _save_artifact(ctx: Any, kind: str, model_obj: Any) -> str:
    artifacts = getattr(ctx, "artifacts", None) or getattr(ctx, "artifact_store", None)
    if artifacts is not None and hasattr(artifacts, "save_new_version"):
        return str(artifacts.save_new_version(kind, model_obj))
    if artifacts is not None and hasattr(artifacts, "save_artifact"):
        payload = model_obj.model_dump(by_alias=True, exclude_none=True, mode="json")
        if kind == "timeline" and hasattr(artifacts, "save_working_timeline"):
            artifacts.save_working_timeline(payload)
            return "timeline/working"
        ref, _ = artifacts.save_artifact(kind, payload)
        return str(ref)
    proj_dir = Path(ctx.project_dir)
    art_dir = proj_dir / "artifacts" / kind
    art_dir.mkdir(parents=True, exist_ok=True)
    if kind == "timeline":
        working = art_dir / "working.json"
        working.write_text(
            json.dumps(
                model_obj.model_dump(by_alias=True, exclude_none=True), ensure_ascii=False, indent=2
            ),
            encoding="utf-8",
        )
        return "timeline/working"
    existing = sorted(art_dir.glob("v*.json"))
    ver = len(existing) + 1
    out = art_dir / f"v{ver}.json"
    out.write_text(
        json.dumps(
            model_obj.model_dump(by_alias=True, exclude_none=True), ensure_ascii=False, indent=2
        ),
        encoding="utf-8",
    )
    return f"{kind}/v{ver}"


def _resolve_media_map(ctx: Any) -> dict[str, Path]:
    out: dict[str, Path] = {}
    project = getattr(ctx, "project", None)
    if project is None:
        return out
    for m in project.media:
        if hasattr(ctx, "resolve_media_path"):
            try:
                out[m.asset_id] = Path(ctx.resolve_media_path(m.asset_id))
                continue
            except Exception:
                pass
        if m.root == "project":
            out[m.asset_id] = Path(ctx.project_dir) / m.path
    return out


def _resolve_logo_path(ctx: Any) -> Path | None:
    proj = Path(ctx.project_dir)
    series = getattr(ctx, "series", None)
    if series is not None and getattr(series.overlays.logo, "file", None):
        cand = proj / series.overlays.logo.file
        if cand.is_file():
            return cand
    assets_dir = proj / "assets"
    if assets_dir.is_dir():
        for pat in ("*logo*.png", "*LOGO*.png", "*.png"):
            matches = sorted(assets_dir.glob(pat))
            if matches:
                return matches[0]
    return None


def _register_one(
    registry: Any,
    name: str,
    description: str,
    input_model: type[BaseModel],
    handler: Any,
    mutating: bool = False,
) -> None:
    if hasattr(registry, "add_tool"):
        registry.add_tool(
            name=name,
            description=description,
            input_model=input_model,
            handler=handler,
            mutating=mutating,
            overwrite=True,
        )
    else:
        registry.register(
            {
                "name": name,
                "description": description,
                "input_model": input_model,
                "handler": handler,
                "mutating": mutating,
            }
        )


def register_tools(registry: Any, runtime_ctx: Any = None) -> None:
    """Register all Track B domain tools into Track A's ToolRegistry."""

    def _search_shots(args: SearchShotsInput, _actor: str) -> dict[str, Any]:
        ctx = _require_project_ctx(runtime_ctx)
        proj = Path(ctx.project_dir)
        prefs = load_preferences(proj / "preferences.json")
        cands = search_shots(
            proj / "index" / "shots.sqlite",
            query=args.query,
            filters=args.filters,
            preferences=prefs,
            role=args.role,
            k=args.k,
        )
        return {"candidates": [c.model_dump() for c in cands]}

    def _inspect_frames(args: InspectFramesInput, _actor: str) -> dict[str, Any]:
        ctx = _require_project_ctx(runtime_ctx)
        proj = Path(ctx.project_dir)
        proxy_p = proj / "proxy" / "master_540p.mp4"
        video_p = proxy_p if proxy_p.is_file() else _resolve_media_map(ctx).get(args.asset_id)
        if video_p is None or not video_p.is_file():
            raise FileNotFoundError("找不到可用的本機代理檔或母帶影片以擷取影格")

        st_ms = args.start_ms or 0
        ed_ms = args.end_ms or (st_ms + 3000)
        if args.shot_id:
            from shorts_studio.media.scenes import load_shots

            hit = next(
                (
                    s
                    for s in load_shots(proj / "index" / "shots.sqlite")
                    if s["shot_id"] == args.shot_id
                ),
                None,
            )
            if hit:
                st_ms = hit["start_ms"]
                ed_ms = hit["end_ms"]

        out_dir = proj / "index" / "sheets" / "inspect" / (args.shot_id or f"{st_ms}_{ed_ms}")
        paths = extract_shot_frames(video_p, st_ms, ed_ms, out_dir, count=args.n, width=480)
        return {"frames": [p.relative_to(proj).as_posix() for p in paths]}

    def _get_preferences(args: GetPreferencesInput, _actor: str) -> dict[str, Any]:
        ctx = _require_project_ctx(runtime_ctx)
        proj = Path(ctx.project_dir)
        prefs = load_preferences(proj / "preferences.json")
        data = prefs.model_dump(by_alias=True, exclude_none=True)
        if args.scope == "narration":
            return {"narration_examples": data.get("narration_examples", [])}
        return data

    def _remember_preference(args: RememberPreferenceInput, _actor: str) -> dict[str, Any]:
        ctx = _require_project_ctx(runtime_ctx)
        proj = Path(ctx.project_dir)
        prefs = remember_preference(
            proj / "preferences.json",
            field=args.field,
            value=args.value,
            role=args.role,
            description=args.description,
            scope=args.scope,
        )
        return prefs.model_dump(by_alias=True, exclude_none=True)

    def _review_learned(args: ReviewLearnedInput, _actor: str) -> dict[str, Any]:
        ctx = _require_project_ctx(runtime_ctx)
        proj = Path(ctx.project_dir)
        prefs = review_learned(proj / "preferences.json", rule_id=args.rule_id, action=args.action)
        return prefs.model_dump(by_alias=True, exclude_none=True)

    def _import_assets(args: ImportAssetsInput, actor: str) -> dict[str, Any]:
        ctx = _require_project_ctx(runtime_ctx)
        proj = Path(ctx.project_dir)
        resolved_paths = [_resolve_input_path(proj, p) for p in args.paths]
        assets, clips = import_external_assets(
            paths=resolved_paths,
            project_dir=proj,
            origin=args.origin,
            request_id=args.request_id,
            tool=args.tool,
            prompt=args.prompt,
            duration_ms=args.duration_ms,
            at_ms=args.at_ms,
            start_index=len(ctx.project.media) + 1,
        )
        ctx.project.media.extend(assets)
        if args.request_id and ctx.project.asset_requests:
            for req in ctx.project.asset_requests:
                if req.request_id == args.request_id:
                    req.status = "fulfilled"
        if hasattr(ctx, "save_project"):
            ctx.save_project()

        tl = _load_artifact(ctx, "timeline")
        tl_version: int | None = None
        if tl is not None and clips:
            bus = _get_bus(runtime_ctx, ctx)
            clip_dicts = [
                c.model_dump(by_alias=True, exclude_none=True, mode="json") for c in clips
            ]
            if len(clip_dicts) == 1:
                res = bus.execute(
                    ctx,
                    "insert",
                    {"track": "V2", "clip": clip_dicts[0]},
                    actor=actor,  # type: ignore[arg-type]
                )
            else:
                res = bus.execute(
                    ctx,
                    "batch",
                    {
                        "ops": [
                            {"op": "insert", "payload": {"track": "V2", "clip": cd}}
                            for cd in clip_dicts
                        ]
                    },
                    actor=actor,  # type: ignore[arg-type]
                )
            tl_version = res.version
        out: dict[str, Any] = {
            "imported_assets": [a.model_dump() for a in assets],
            "v2_clips_added": [c.clip_id for c in clips],
        }
        if tl_version is not None:
            out["timeline_version"] = tl_version
        return out

    def _create_asset_request(args: CreateAssetRequestInput, _actor: str) -> dict[str, Any]:
        ctx = _require_project_ctx(runtime_ctx)
        proj = Path(ctx.project_dir)
        req_id = f"req_{uuid.uuid4().hex[:8]}"

        nar = _load_artifact(ctx, "narration")
        beat_obj: NarrationBeat | None = None
        if nar is not None:
            for b in nar.beats:
                if b.beat_id == args.beat_id:
                    beat_obj = b.model_copy(update={"picture_hint": args.need or b.picture_hint})
                    break
        if beat_obj is None:
            beat_obj = NarrationBeat(
                beat_id=args.beat_id,
                role="rising",
                lines=[NarrationLine(line_id="req_line", text=args.need)],
                picture_hint=args.need,
            )

        media_map = _resolve_media_map(ctx)
        source_video = media_map.get(args.asset_id)
        if source_video is None and media_map:
            source_video = next(iter(media_map.values()))

        neighbors: list[int] | None = args.neighbor_timestamps_ms
        if not neighbors:
            shots = load_shots(proj / "index" / "shots.sqlite")
            if shots:
                step = max(1, len(shots) // 3)
                picked = [shots[i] for i in range(0, len(shots), step)][:3]
                neighbors = [(int(s["start_ms"]) + int(s["end_ms"])) // 2 for s in picked]

        req = generate_missing_shot_pack(
            project_dir=proj,
            request_id=req_id,
            beat=beat_obj,
            duration_ms=args.duration_ms,
            source_video_path=source_video,
            neighbor_timestamps_ms=neighbors,
            style=args.style or "anime",
        )
        if args.aspect != req.aspect or args.reference_frames or args.suggested_prompt:
            merged_frames = list(req.reference_frames) or list(args.reference_frames)
            merged_prompt = (
                SuggestedPrompt.model_validate(args.suggested_prompt)
                if args.suggested_prompt
                else req.suggested_prompt
            )
            req = AssetRequest(
                request_id=req.request_id,
                beat_id=req.beat_id,
                need=req.need,
                duration_ms=req.duration_ms,
                aspect=args.aspect,
                style=req.style,
                reference_frames=merged_frames,
                suggested_prompt=merged_prompt,
                status="open",
            )
            if merged_prompt is not None:
                prompts_file = proj / "exports" / "missing_shots" / req_id / "prompts.json"
                prompts_file.parent.mkdir(parents=True, exist_ok=True)
                prompts_file.write_text(
                    json.dumps(
                        {
                            "request_id": req.request_id,
                            "beat_id": req.beat_id,
                            "need": req.need,
                            "duration_ms": req.duration_ms,
                            "aspect": req.aspect,
                            "style": req.style,
                            "reference_frames": req.reference_frames,
                            "image_prompt": merged_prompt.image_prompt,
                            "veo_lite_prompt": merged_prompt.veo_lite_prompt,
                        },
                        ensure_ascii=False,
                        indent=2,
                    ),
                    encoding="utf-8",
                )

        if hasattr(ctx, "project") and hasattr(ctx, "save_project"):
            reqs = list(ctx.project.asset_requests or [])
            reqs.append(req)
            ctx.project.asset_requests = reqs
            ctx.save_project()
        return {"asset_request": req.model_dump(mode="json", exclude_none=True)}

    def _ingest_status(_args: IngestStatusInput, _actor: str) -> dict[str, Any]:
        ctx = _require_project_ctx(runtime_ctx)
        mpath = Path(ctx.project_dir) / "index" / "manifest.json"
        if not mpath.is_file():
            return {"proxy_ready": False, "shot_count": 0, "lines_source": "none"}
        return json.loads(mpath.read_text(encoding="utf-8"))

    def _get_untagged_shots(args: GetUntaggedShotsInput, _actor: str) -> dict[str, Any]:
        ctx = _require_project_ctx(runtime_ctx)
        proj = Path(ctx.project_dir)
        shots = get_untagged_shots(
            proj / "index" / "shots.sqlite",
            shot_ids=args.shot_ids,
            batch=args.batch,
            sheets_dir=proj / "index" / "sheets",
        )
        return {"shots": shots}

    def _write_shot_annotations(args: WriteShotAnnotationsInput, _actor: str) -> dict[str, Any]:
        ctx = _require_project_ctx(runtime_ctx)
        proj = Path(ctx.project_dir)
        count = write_shot_annotations(proj / "index" / "shots.sqlite", args.items)
        return {"updated_count": count}

    def _get_story_lines(args: GetStoryLinesInput, _actor: str) -> dict[str, Any]:
        ctx = _require_project_ctx(runtime_ctx)
        lpath = Path(ctx.project_dir) / "index" / "lines.json"
        if not lpath.is_file():
            return {"source": "none", "lines": []}
        data = json.loads(lpath.read_text(encoding="utf-8"))
        lines = data.get("lines") or []
        return {
            "source": data.get("source", "none"),
            "burned_sub_box": data.get("burned_sub_box"),
            "total": len(lines),
            "lines": lines[args.start_idx : args.start_idx + args.limit],
        }

    def _estimate_narration_duration(
        args: EstimateNarrationDurationInput, _actor: str
    ) -> dict[str, Any]:
        ctx = _require_project_ctx(runtime_ctx)
        nar = _load_artifact(ctx, "narration")
        if nar is None:
            raise ValueError("尚未建立 Short 口白")
        ms = estimate_narration_duration(nar, chars_per_sec=args.chars_per_sec)
        return {"estimated_ms": ms}

    def _export_narration_text(args: ExportNarrationTextInput, _actor: str) -> dict[str, Any]:
        ctx = _require_project_ctx(runtime_ctx)
        nar = _load_artifact(ctx, "narration")
        if nar is None:
            raise ValueError("尚未建立 Short 口白")
        return {"mode": args.mode, "text": export_narration_text(nar, mode=args.mode)}

    def _propose_narration(args: ProposeNarrationInput, actor: str) -> dict[str, Any]:
        ctx = _require_project_ctx(runtime_ctx)
        bus = CommandBus()
        if args.deterministic:
            proj = Path(ctx.project_dir)
            script = _load_artifact(ctx, "script")
            if script is None and ctx.project.sources and "script_docx" in ctx.project.sources:
                doc_ref = ctx.project.sources["script_docx"]
                media_roots = getattr(ctx, "media_roots", {}) or {}
                root_dir = Path(media_roots.get(doc_ref.root, proj))
                doc_file = root_dir / doc_ref.path
                if doc_file.is_file():
                    script = parse_script_docx(doc_file)
                    _save_artifact(ctx, "script", script)

            mode = args.mode or "condense_original"
            lpath = proj / "index" / "lines.json"
            if mode == "condense_original" and lpath.is_file():
                lines_data = json.loads(lpath.read_text(encoding="utf-8"))
                nar = extract_condense_narration(
                    script or ScriptV1(schema="script.v1", acts=[]),
                    lines_data,
                    target_ms=args.target_ms,
                    max_ms=args.max_ms,
                )
                nar_payload = nar.model_dump(by_alias=True, exclude_none=True, mode="json")
            else:
                beats_list: list[dict[str, Any]] = []
                if script is not None:
                    spoken: list[tuple[str, str, str | None]] = []
                    for act in script.acts:
                        for sc in act.scenes:
                            for it in sc.items:
                                if it.type in ("dialogue", "os") and it.text.strip():
                                    spoken.append((it.item_id, it.text.strip(), sc.place))
                    if spoken:
                        roles = ("hook", "setup", "rising", "twist", "cliffhanger")
                        n_beats = min(5, max(1, (len(spoken) + 1) // 2))
                        line_idx = 1
                        for b_i in range(n_beats):
                            lo = (b_i * len(spoken)) // n_beats
                            hi = ((b_i + 1) * len(spoken)) // n_beats
                            chunk = spoken[lo:hi]
                            if not chunk:
                                continue
                            beats_list.append(
                                NarrationBeat(
                                    beat_id=f"b{b_i + 1}",
                                    role=roles[min(b_i, len(roles) - 1)],  # type: ignore[arg-type]
                                    lines=[
                                        NarrationLine(line_id=f"n{line_idx + k:02d}", text=t)
                                        for k, (_, t, _) in enumerate(chunk)
                                    ],
                                    picture_hint=chunk[0][2],
                                    script_items=[cid for cid, _, _ in chunk],
                                ).model_dump(mode="json", exclude_none=True)
                            )
                            line_idx += len(chunk)
                if not beats_list:
                    beats_list = [
                        NarrationBeat(
                            beat_id="b1",
                            role="hook",
                            lines=[NarrationLine(line_id="n01", text="那一夜，沒有人知道真相。")],
                        ).model_dump(mode="json", exclude_none=True)
                    ]
                nar_payload = {
                    "beats": beats_list,
                    "mode": mode,
                    "target_ms": args.target_ms,
                    "max_ms": args.max_ms,
                    "voice": "narrator" if mode == "condense_original" else "first_person",
                }
            res = bus.execute(
                ctx,
                "save_narration",
                nar_payload,
                actor=actor,  # type: ignore[arg-type]
                base_version=None,
            )
            return res.model_dump(mode="json")

        res = bus.execute(
            ctx,
            "propose_narration",
            args.model_dump(mode="json", exclude_none=True, exclude={"mode", "deterministic"}),
            actor=actor,  # type: ignore[arg-type]
            base_version=args.base_version,
        )
        return res.model_dump(mode="json")

    def _import_voiceover(args: ImportVoiceoverInput, _actor: str) -> dict[str, Any]:
        ctx = _require_project_ctx(runtime_ctx)
        proj = Path(ctx.project_dir)
        nar = _load_artifact(ctx, "narration")
        if nar is None:
            raise ValueError("請先完成步驟 ① 口白再匯入配音")
        resolved_paths = [_resolve_input_path(proj, p) for p in args.paths]
        vo = import_and_align_voiceover(
            narration=nar,
            audio_paths=resolved_paths,
            project_dir=ctx.project_dir,
            gap_ms=args.gap_ms,
        )
        vo_ref = _save_artifact(ctx, "voiceover", vo)
        tl, reqs = build_timeline(
            project_dir=ctx.project_dir,
            narration=nar,
            voiceover=vo,
            series=getattr(ctx, "series", None),
            based_on_ref=vo_ref,
        )
        _save_artifact(ctx, "timeline", tl)
        if hasattr(ctx, "project") and hasattr(ctx, "save_project"):
            ctx.project.stages["voice"] = StageState(state="done", artifact=vo_ref)
            ctx.project.stages["arrange"] = StageState(state="active", artifact="timeline/working")
            ctx.save_project()
        return {
            "voiceover_ref": vo_ref,
            "mismatches": [m.model_dump() for m in vo.mismatches],
            "timeline_clips": len(tl.tracks.V1),
            "asset_requests": len(reqs),
        }

    def _align_voiceover(args: AlignVoiceoverInput, _actor: str) -> dict[str, Any]:
        ctx = _require_project_ctx(runtime_ctx)
        nar = _load_artifact(ctx, "narration")
        if nar is None:
            raise ValueError("請先完成步驟 ① 口白")
        if nar.mode == "condense_original" and not args.paths:
            vo, _ = prepare_original_voice_timeline(nar)
            vo_ref = _save_artifact(ctx, "voiceover", vo)
            tl, reqs = build_timeline(
                project_dir=ctx.project_dir,
                narration=nar,
                voiceover=vo,
                series=getattr(ctx, "series", None),
                based_on_ref=vo_ref,
            )
            _save_artifact(ctx, "timeline", tl)
            return {
                "voiceover_ref": vo_ref,
                "timeline_clips": len(tl.tracks.V1),
                "asset_requests": len(reqs),
            }

        paths = args.paths
        if not paths:
            prev_vo = _load_artifact(ctx, "voiceover")
            if prev_vo is not None and prev_vo.audio is not None:
                paths = [str(Path(ctx.project_dir) / prev_vo.audio.path)]
        if not paths:
            raise ValueError("請指定至少一個配音 MP3/WAV 檔案")
        return _import_voiceover(ImportVoiceoverInput(paths=paths, gap_ms=args.gap_ms), _actor)

    def _build_timeline(args: BuildTimelineInput, _actor: str) -> dict[str, Any]:
        ctx = _require_project_ctx(runtime_ctx)
        nar = _load_artifact(ctx, "narration")
        if nar is None:
            # Try deterministic Mode A extraction if script & lines exist
            script = _load_artifact(ctx, "script")
            if script is None and ctx.project.sources and "script_docx" in ctx.project.sources:
                doc_ref = ctx.project.sources["script_docx"]
                media_roots = getattr(ctx, "media_roots", {}) or {}
                root_dir = Path(media_roots.get(doc_ref.root, ctx.project_dir))
                script = parse_script_docx(root_dir / doc_ref.path)
            lpath = Path(ctx.project_dir) / "index" / "lines.json"
            if script is not None and lpath.is_file():
                lines_data = json.loads(lpath.read_text(encoding="utf-8"))
                nar = extract_condense_narration(script, lines_data)
                _save_artifact(ctx, "narration", nar)
            else:
                raise ValueError("尚未建立 Short 口白")

        vo = _load_artifact(ctx, "voiceover")
        if nar.mode == "condense_original" and vo is None:
            vo, _ = prepare_original_voice_timeline(nar)
            _save_artifact(ctx, "voiceover", vo)

        existing_tl = _load_artifact(ctx, "timeline")
        tl, reqs = build_timeline(
            project_dir=ctx.project_dir,
            narration=nar,
            voiceover=vo,
            bgm_rel_path=args.bgm_path,
            pacing=args.pacing,
            strategy=args.strategy,
            existing_timeline=existing_tl,
            series=getattr(ctx, "series", None),
        )
        _save_artifact(ctx, "timeline", tl)
        if runtime_ctx is not None and hasattr(runtime_ctx, "current_pacing"):
            runtime_ctx.current_pacing = args.pacing
        if reqs:
            ctx.project.asset_requests = (ctx.project.asset_requests or []) + reqs
        if hasattr(ctx, "project") and hasattr(ctx, "save_project"):
            ctx.project.stages["arrange"] = StageState(state="active", artifact="timeline/working")
            ctx.save_project()
        return {
            "version": tl.version,
            "v1_clips": len(tl.tracks.V1),
            "asset_requests": [r.model_dump() for r in reqs],
        }

    def _set_pacing(args: SetPacingInput, actor: str) -> dict[str, Any]:
        ctx = _require_project_ctx(runtime_ctx)
        tl = _load_artifact(ctx, "timeline")
        if tl is None:
            raise PreconditionError("尚未建立時間軸，請先執行自動排片 build_timeline")
        updated = set_pacing(
            tl,
            pacing=args.pacing,
            project_dir=ctx.project_dir,
            series=getattr(ctx, "series", None),
        )
        clips_payload = [
            c.model_dump(by_alias=True, exclude_none=True, mode="json") for c in updated.tracks.V1
        ]
        res = _get_bus(runtime_ctx, ctx).execute(
            ctx,
            "set_pacing",
            {"pacing": args.pacing, "clips": clips_payload},
            actor=actor,  # type: ignore[arg-type]
            base_version=args.base_version,
        )
        if runtime_ctx is not None and hasattr(runtime_ctx, "current_pacing"):
            runtime_ctx.current_pacing = args.pacing
        return {
            "version": res.version,
            "pacing": args.pacing,
            "txn_id": res.txn_id,
            "total_ms": res.total_ms,
            "diff": res.diff,
            "timeline": res.data.get("timeline"),
        }

    def _accept_proposal(args: ClipProposalActionInput, actor: str) -> dict[str, Any]:
        ctx = _require_project_ctx(runtime_ctx)
        res = CommandBus().execute(
            ctx,
            "accept_proposal",
            {"clip_id": args.clip_id},
            actor=actor,  # type: ignore[arg-type]
            base_version=args.base_version,
        )
        return res.model_dump(mode="json")

    def _reject_proposal(args: ClipProposalActionInput, actor: str) -> dict[str, Any]:
        ctx = _require_project_ctx(runtime_ctx)
        res = CommandBus().execute(
            ctx,
            "reject_proposal",
            {"clip_id": args.clip_id},
            actor=actor,  # type: ignore[arg-type]
            base_version=args.base_version,
        )
        return res.model_dump(mode="json")

    def _export_capcut_draft(args: ExportCapcutDraftInput, _actor: str) -> dict[str, Any]:
        ctx = _require_project_ctx(runtime_ctx)
        tl = _load_artifact(ctx, "timeline")
        nar = _load_artifact(ctx, "narration")
        vo = _load_artifact(ctx, "voiceover")
        if tl is None or nar is None:
            raise ValueError("請先完成口白與粗剪時間軸再匯出剪映草稿")
        out_root = Path(args.out_root) if args.out_root else None
        draft_dir = export_capcut_draft(
            timeline=tl,
            narration=nar,
            voiceover=vo,
            project_dir=ctx.project_dir,
            media_paths=_resolve_media_map(ctx),
            out_root=out_root,
            title=ctx.project.title,
            logo_path=_resolve_logo_path(ctx) if args.include_logo else None,
            include_logo=args.include_logo,
            series=getattr(ctx, "series", None),
        )
        return {
            "draft_dir": str(draft_dir),
            "draft_path": str(draft_dir),
            "draft_name": draft_dir.name,
        }

    def _export_srt(args: ExportSrtInput, _actor: str) -> dict[str, Any]:
        ctx = _require_project_ctx(runtime_ctx)
        nar = _load_artifact(ctx, "narration")
        vo = _load_artifact(ctx, "voiceover")
        if nar is None:
            raise ValueError("尚未建立 Short 口白")
        out_p = (
            Path(args.out_path)
            if args.out_path
            else (Path(ctx.project_dir) / "exports" / "subtitles.srt")
        )
        srt = export_srt(nar, vo, out_p)
        return {"srt_path": str(srt)}

    def _render_video(args: RenderVideoInput, _actor: str) -> dict[str, Any]:
        ctx = _require_project_ctx(runtime_ctx)
        tl = _load_artifact(ctx, "timeline")
        nar = _load_artifact(ctx, "narration")
        vo = _load_artifact(ctx, "voiceover")
        if tl is None or nar is None:
            raise ValueError("請先完成口白與時間軸再輸出影片")
        out_p = (
            Path(args.out_path)
            if args.out_path
            else (Path(ctx.project_dir) / "exports" / f"short_{args.kind}.mp4")
        )
        mp4 = render_video(
            timeline=tl,
            narration=nar,
            voiceover=vo,
            project_dir=ctx.project_dir,
            media_paths=_resolve_media_map(ctx),
            out_mp4_path=out_p,
            kind=args.kind,
            logo_path=_resolve_logo_path(ctx) if args.include_logo else None,
            include_logo=args.include_logo,
        )
        return {"mp4_path": str(mp4), "video_path": str(mp4)}

    def _get_qc_report(_args: GetQcReportInput, _actor: str) -> dict[str, Any]:
        ctx = _require_project_ctx(runtime_ctx)
        proj = Path(ctx.project_dir)
        tl = _load_artifact(ctx, "timeline")
        mp4_cands = sorted((proj / "exports").glob("short_*.mp4"))
        srt_cands = sorted((proj / "exports").glob("*.srt"))
        draft_cands = [p for p in (proj / "exports").glob("*-ShortsStudio-v*") if p.is_dir()]
        report = run_qc_report(
            mp4_path=mp4_cands[-1] if mp4_cands else None,
            draft_dir=draft_cands[-1] if draft_cands else None,
            timeline=tl,
            srt_path=srt_cands[-1] if srt_cands else None,
            out_qc_path=proj / "exports" / "qc_report.json",
        )
        checks: list[dict[str, Any]] = []
        if "video" in report:
            v = report["video"]
            checks.append(
                {
                    "id": "video",
                    "label": "9:16 1080×1920 成品規格與無黑畫面檢查",
                    "passed": bool(v.get("ok")),
                    "detail": f"{v.get('width')}x{v.get('height')} @ {v.get('fps')}fps",
                }
            )
        if "audio" in report:
            a = report["audio"]
            checks.append(
                {
                    "id": "audio",
                    "label": "非靜音音軌與音量檢查",
                    "passed": bool(a.get("non_silent")),
                    "detail": f"{a.get('mean_volume_db')} dB",
                }
            )
        if "capcut" in report:
            errs = report["capcut"].get("errors") or []
            checks.append(
                {
                    "id": "capcut_free",
                    "label": "剪映免費版 6.0+ 相容（零 VIP 特效遮罩）",
                    "passed": len(errs) == 0,
                    "detail": "通過" if not errs else "; ".join(errs[:2]),
                }
            )
        if "srt" in report:
            checks.append(
                {
                    "id": "srt",
                    "label": "SRT 字幕檔檢查",
                    "passed": bool(report["srt"].get("ok")),
                    "detail": Path(report["srt"]["path"]).name
                    if report["srt"].get("ok")
                    else "缺失",
                }
            )
        open_missing = [r for r in (ctx.project.asset_requests or []) if r.status == "open"]
        checks.append(
            {
                "id": "missing_shots",
                "label": "缺鏡補拍狀態",
                "passed": len(open_missing) == 0,
                "detail": "已全部補齊"
                if not open_missing
                else f"尚餘 {len(open_missing)} 顆待補鏡",
            }
        )
        report["checks"] = checks
        if draft_cands:
            report["capcut_draft_path"] = str(draft_cands[-1])
        if mp4_cands:
            report["video_path"] = str(mp4_cands[-1])
        if srt_cands:
            report["srt_path"] = str(srt_cands[-1])
        return report

    _register_one(
        registry, "search_shots", "依語意、標籤與偏好搜尋長片鏡頭", SearchShotsInput, _search_shots
    )
    _register_one(
        registry,
        "inspect_frames",
        "擷取指定鏡頭或區間縮圖供看圖確認",
        InspectFramesInput,
        _inspect_frames,
    )
    _register_one(
        registry,
        "get_preferences",
        "讀取已學習偏好規則與口白範例",
        GetPreferencesInput,
        _get_preferences,
    )
    _register_one(
        registry,
        "remember_preference",
        "寫入明確偏好規則",
        RememberPreferenceInput,
        _remember_preference,
        mutating=True,
    )
    _register_one(
        registry,
        "review_learned",
        "查詢或確認／駁回統計偏好規則",
        ReviewLearnedInput,
        _review_learned,
        mutating=True,
    )
    _register_one(
        registry,
        "import_assets",
        "匯入外部補拍影片或靜態圖片至 V2 軌",
        ImportAssetsInput,
        _import_assets,
        mutating=True,
    )
    _register_one(
        registry,
        "create_asset_request",
        "建立缺鏡補拍需求單並自動擷取參考截圖與 GPT/Gemini + Flow Veo 3.1-Lite 提示詞",
        CreateAssetRequestInput,
        _create_asset_request,
        mutating=True,
    )
    _register_one(
        registry, "ingest_status", "查詢背景索引與台詞萃取進度", IngestStatusInput, _ingest_status
    )
    _register_one(
        registry,
        "get_untagged_shots",
        "取得尚未看圖標註的候選鏡頭",
        GetUntaggedShotsInput,
        _get_untagged_shots,
    )
    _register_one(
        registry,
        "write_shot_annotations",
        "寫入候選鏡頭描述與英文分類標籤",
        WriteShotAnnotationsInput,
        _write_shot_annotations,
        mutating=True,
    )
    _register_one(
        registry, "get_story_lines", "讀取長片原台詞時間碼", GetStoryLinesInput, _get_story_lines
    )
    _register_one(
        registry,
        "estimate_narration_duration",
        "確定性估算口白總時長",
        EstimateNarrationDurationInput,
        _estimate_narration_duration,
    )
    _register_one(
        registry,
        "export_narration_text",
        "匯出一行一句字幕稿或 MiniMax TTS 段落稿",
        ExportNarrationTextInput,
        _export_narration_text,
    )
    _register_one(
        registry,
        "propose_narration",
        "對口白段落／句子寫入副導紅筆建議，或確定性提取初稿",
        ProposeNarrationInput,
        _propose_narration,
        mutating=True,
    )
    _register_one(
        registry,
        "import_voiceover",
        "匯入單檔或多檔 TTS 配音並對齊",
        ImportVoiceoverInput,
        _import_voiceover,
        mutating=True,
    )
    _register_one(
        registry,
        "align_voiceover",
        "執行強制對齊並自動產生初版時間軸",
        AlignVoiceoverInput,
        _align_voiceover,
        mutating=True,
    )
    _register_one(
        registry,
        "build_timeline",
        "確定性自動初排時間軸",
        BuildTimelineInput,
        _build_timeline,
        mutating=True,
    )
    _register_one(
        registry,
        "set_pacing",
        "切換快/標準/緩剪輯節奏並保留鎖定段",
        SetPacingInput,
        _set_pacing,
        mutating=True,
    )
    _register_one(
        registry,
        "accept_proposal",
        "採用指定時間軸片段的副導紅筆換鏡建議",
        ClipProposalActionInput,
        _accept_proposal,
        mutating=True,
    )
    _register_one(
        registry,
        "reject_proposal",
        "拒絕指定時間軸片段的副導紅筆換鏡建議",
        ClipProposalActionInput,
        _reject_proposal,
        mutating=True,
    )
    _register_one(
        registry,
        "export_capcut_draft",
        "輸出免費版剪映 6.0-10.0 相容草稿",
        ExportCapcutDraftInput,
        _export_capcut_draft,
        mutating=True,
    )
    _register_one(
        registry, "export_srt", "輸出字幕 SRT 檔", ExportSrtInput, _export_srt, mutating=True
    )
    _register_one(
        registry,
        "render_video",
        "輸出 9:16 1080x1920 成品或預覽 MP4",
        RenderVideoInput,
        _render_video,
        mutating=True,
    )
    _register_one(
        registry, "get_qc_report", "取得交付品管檢查報告", GetQcReportInput, _get_qc_report
    )
