"""CLI entrypoint for shorts-studio-engine."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Literal

from shorts_studio import __version__
from shorts_studio.core.bootstrap import BootstrapManager
from shorts_studio.core.commands import CommandBus
from shorts_studio.core.project import ProjectContext, ProjectStore
from shorts_studio.core.schemas import (
    NarrationBeat,
    NarrationLine,
    NarrationV1,
    ScriptV1,
    StageState,
    TimelineV1,
    VoiceoverV1,
)
from shorts_studio.core.tool_registry import build_core_registry
from shorts_studio.doctor import collect_doctor_report
from shorts_studio.httpserver.server import serve_http
from shorts_studio.mcp.server import run_mcp_stdio
from shorts_studio.media.qc import run_qc_report
from shorts_studio.media.render import export_srt, render_video
from shorts_studio.media.script_docx import parse_script_docx
from shorts_studio.stages.arrange import build_timeline
from shorts_studio.stages.deliver.capcut import export_capcut_draft
from shorts_studio.stages.ingest import run_ingest
from shorts_studio.stages.narrate import extract_condense_narration
from shorts_studio.stages.tools import register_tools as register_stage_tools
from shorts_studio.stages.voice import import_and_align_voiceover, prepare_original_voice_timeline


def _configure_stdio_utf8() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")  # type: ignore[union-attr]


def _ensure_script_artifact(ctx: ProjectContext) -> ScriptV1 | None:
    existing = ctx.artifacts.load_artifact("script")
    if existing is not None:
        return ScriptV1.model_validate(existing)
    if ctx.project.sources and "script_docx" in ctx.project.sources:
        doc_ref = ctx.project.sources["script_docx"]
        doc_path = ctx.resolve_root_path(doc_ref.root, doc_ref.path)
        if doc_path.is_file():
            parsed = parse_script_docx(doc_path)
            ctx.artifacts.save_artifact(
                "script", parsed.model_dump(by_alias=True, exclude_none=True, mode="json")
            )
            return parsed
    return None


def _resolve_media_map(ctx: ProjectContext) -> dict[str, Path]:
    out: dict[str, Path] = {}
    for asset in ctx.project.media:
        try:
            out[asset.asset_id] = ctx.resolve_media_path(asset.asset_id)
        except Exception:
            if asset.root == "project":
                out[asset.asset_id] = ctx.project_dir / asset.path
    return out


def _print_json(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="shorts-studio-engine",
        description="Shorts Studio core engine CLI.",
    )
    parser.add_argument(
        "--version",
        action="store_true",
        help="Print engine version and exit.",
    )
    subparsers = parser.add_subparsers(dest="command")

    # doctor
    doctor_parser = subparsers.add_parser(
        "doctor",
        help="Inspect local engine environment and bundled dependencies.",
    )
    doctor_parser.add_argument("--json", action="store_true", dest="as_json")
    doctor_parser.add_argument("--data-dir", type=Path, default=None)

    # setup
    setup_parser = subparsers.add_parser(
        "setup",
        help="Inspect or install required runtime packages (FFmpeg, ONNX models, CJK fonts).",
    )
    setup_parser.add_argument(
        "--check", action="store_true", help="Only check status without installing."
    )
    setup_parser.add_argument("--packages", nargs="*", default=None)
    setup_parser.add_argument("--data-dir", type=Path, default=None)
    setup_parser.add_argument("--json", action="store_true", dest="as_json")

    # serve
    serve_parser = subparsers.add_parser(
        "serve",
        help="Run local loopback HTTP/SSE/Range server for desktop UI.",
    )
    serve_parser.add_argument("--host", default="127.0.0.1")
    serve_parser.add_argument("--port", type=int, default=0)
    serve_parser.add_argument("--token", default=None)
    serve_parser.add_argument("--ui-dir", type=Path, default=None)
    serve_parser.add_argument("--data-dir", type=Path, default=None)
    serve_parser.add_argument("--project-dir", type=Path, default=None)
    serve_parser.add_argument("--port-file", type=Path, default=None)

    # mcp
    subparsers.add_parser("mcp", help="Run MCP JSON-RPC 2.0 stdio server.")

    # create
    create_parser = subparsers.add_parser("create", help="Create a new portable Shorts project.")
    create_parser.add_argument("--master", required=True, type=Path)
    create_parser.add_argument("--script", type=Path, default=None)
    create_parser.add_argument("--title", default=None)
    create_parser.add_argument("--project-dir", type=Path, default=None)
    create_parser.add_argument("--data-dir", type=Path, default=None)
    create_parser.add_argument("--json", action="store_true", dest="as_json")

    # ingest
    ingest_parser = subparsers.add_parser("ingest", help="Run media ingest pipeline.")
    ingest_parser.add_argument("--project", required=True, type=Path)
    ingest_parser.add_argument("--srt", type=Path, default=None)
    ingest_parser.add_argument("--style", choices=("anime", "photoreal", "other"), default="anime")
    ingest_parser.add_argument("--data-dir", type=Path, default=None)
    ingest_parser.add_argument("--json", action="store_true", dest="as_json")

    # narrate
    narrate_parser = subparsers.add_parser("narrate", help="Generate or save Short narration.")
    narrate_parser.add_argument("--project", required=True, type=Path)
    narrate_parser.add_argument(
        "--mode",
        choices=("condense_original", "rewrite_narration"),
        default="condense_original",
    )
    narrate_parser.add_argument("--target-ms", type=int, default=55000)
    narrate_parser.add_argument("--max-ms", type=int, default=180000)
    narrate_parser.add_argument("--narration-json", type=Path, default=None)
    narrate_parser.add_argument("--data-dir", type=Path, default=None)
    narrate_parser.add_argument("--json", action="store_true", dest="as_json")

    # voice
    voice_parser = subparsers.add_parser("voice", help="Prepare Mode A audio or align Mode B TTS.")
    voice_parser.add_argument("--project", required=True, type=Path)
    voice_parser.add_argument("--audio", nargs="*", type=Path, default=[])
    voice_parser.add_argument("--gap-ms", type=int, default=180)
    voice_parser.add_argument("--data-dir", type=Path, default=None)
    voice_parser.add_argument("--json", action="store_true", dest="as_json")

    # arrange
    arrange_parser = subparsers.add_parser("arrange", help="Build deterministic timeline.")
    arrange_parser.add_argument("--project", required=True, type=Path)
    arrange_parser.add_argument(
        "--pacing", choices=("fast", "standard", "relaxed"), default="standard"
    )
    arrange_parser.add_argument("--bgm", default=None)
    arrange_parser.add_argument("--data-dir", type=Path, default=None)
    arrange_parser.add_argument("--json", action="store_true", dest="as_json")

    # render
    render_parser = subparsers.add_parser(
        "render", help="Export CapCut draft, SRT, 9:16 MP4, and QC report."
    )
    render_parser.add_argument("--project", required=True, type=Path)
    render_parser.add_argument("--kind", choices=("preview", "final"), default="final")
    render_parser.add_argument("--out", type=Path, default=None)
    render_parser.add_argument("--capcut-root", type=Path, default=None)
    render_parser.add_argument("--srt-out", type=Path, default=None)
    render_parser.add_argument("--logo", type=Path, default=None)
    render_parser.add_argument("--no-logo", action="store_true")
    render_parser.add_argument("--data-dir", type=Path, default=None)
    render_parser.add_argument("--json", action="store_true", dest="as_json")

    # call-tool
    tool_parser = subparsers.add_parser(
        "call-tool", help="Invoke a ToolRegistry tool headlessly via CLI."
    )
    tool_parser.add_argument("--project", type=Path, default=None)
    tool_parser.add_argument("--tool", required=True)
    tool_parser.add_argument("--args-json", default="{}")
    tool_parser.add_argument("--actor", choices=("user", "ai", "system"), default="user")
    tool_parser.add_argument("--data-dir", type=Path, default=None)

    return parser


def _handle_doctor(args: argparse.Namespace) -> int:
    report = collect_doctor_report(data_dir=args.data_dir)
    if args.as_json:
        _print_json(report)
    else:
        print(f"shorts-studio-engine {report['engine_version']}")
        print(f"Python: {report['python']['version']} ({report['python']['executable']})")
        print(
            f"FFmpeg: {'OK' if report['ffmpeg']['ffmpeg_exists'] else 'MISSING'} "
            f"({report['ffmpeg']['dir']})"
        )
        print(
            f"FFprobe: {'OK' if report['ffmpeg']['ffprobe_exists'] else 'MISSING'} "
            f"({report['ffmpeg']['dir']})"
        )
        vad_status = "OK" if report["models"]["silero_vad_exists"] else "MISSING"
        asr_status = "OK" if report["models"]["paraformer_exists"] else "MISSING"
        print(f"Models: silero_vad={vad_status}, paraformer={asr_status}")
        print(
            f"Hardware: {report['hardware']['cpu_count']} CPUs, "
            f"RAM {report['hardware']['memory']['total_mb']} MB"
        )
        print(f"CapCut draft dirs: {report['capcut'].get('draft_dirs', [])}")
    return 0


def _handle_setup(args: argparse.Namespace) -> int:
    def _on_progress(status: dict[str, Any]) -> None:
        if not args.as_json:
            pkgs = status.get("packages") or []
            active = next((p for p in pkgs if p["status"] in ("downloading", "extracting")), None)
            if active is not None:
                print(
                    f"[setup] {active['id']}: {active['message']} ({active['progress']}%)",
                    flush=True,
                )

    mgr = BootstrapManager(on_update=_on_progress if not args.check else None)
    if args.check:
        report = mgr.inspect_status()
    else:
        report = mgr.install_packages(package_ids=args.packages)

    if args.as_json:
        _print_json(report)
    else:
        print(
            f"Runtime setup ready={report['ready']} "
            f"(overall={report['overall_progress']}%, missing={report['missing_required']})"
        )
        for pkg in report["packages"]:
            err = f" - {pkg['error']}" if pkg.get("error") else ""
            print(f"  - {pkg['id']}: {pkg['status']} ({pkg['message']}){err}")

    if args.check:
        return 0
    return 0 if report["ready"] else 1


def _handle_create(args: argparse.Namespace) -> int:
    store = ProjectStore(data_dir=args.data_dir)
    with store.create_project(
        master_path=args.master,
        script_docx_path=args.script,
        title=args.title,
        project_dir=args.project_dir,
    ) as ctx:
        _ensure_script_artifact(ctx)
        out = {
            "project_dir": str(ctx.project_dir),
            "project": ctx.project.model_dump(by_alias=True, exclude_none=True, mode="json"),
        }
    if args.as_json:
        _print_json(out)
    else:
        print(f"Created project: {out['project_dir']}")
    return 0


def _handle_ingest(args: argparse.Namespace) -> int:
    store = ProjectStore(data_dir=args.data_dir)
    with store.open_project(args.project) as ctx:
        script = _ensure_script_artifact(ctx)
        master_asset = next((m for m in ctx.project.media if m.kind == "master"), None)
        if master_asset is None:
            raise FileNotFoundError("專案缺少母帶影片資產 (master)")
        master_path = ctx.resolve_media_path(master_asset.asset_id)
        manifest = run_ingest(
            master_path=master_path,
            project_dir=ctx.project_dir,
            asset_id=master_asset.asset_id,
            fingerprint=master_asset.fingerprint or "size:0+head64k:0+tail64k:0",
            srt_path=args.srt,
            script=script,
            style=args.style,
        )
        out = manifest.model_dump(by_alias=True, exclude_none=True, mode="json")
    if args.as_json:
        _print_json(out)
    else:
        print(
            f"Ingested {out['shot_count']} shots (lines_source={out['lines_source']}) "
            f"into {args.project}"
        )
    return 0


def _handle_narrate(args: argparse.Namespace) -> int:
    store = ProjectStore(data_dir=args.data_dir)
    bus = CommandBus()
    with store.open_project(args.project) as ctx:
        script = _ensure_script_artifact(ctx)
        if args.narration_json is not None:
            raw_nar = json.loads(Path(args.narration_json).read_text(encoding="utf-8"))
            beats = raw_nar.get("beats", [])
            payload: dict[str, Any] = {
                "beats": beats,
                "mode": raw_nar.get("mode", args.mode),
                "target_ms": int(raw_nar.get("target_ms", args.target_ms)),
                "max_ms": int(raw_nar.get("max_ms", args.max_ms)),
                "voice": raw_nar.get("voice", "first_person"),
            }
        elif args.mode == "condense_original":
            lpath = ctx.project_dir / "index" / "lines.json"
            if not lpath.is_file():
                raise FileNotFoundError("尚未產生 index/lines.json，請先執行 ingest")
            lines_data = json.loads(lpath.read_text(encoding="utf-8"))
            nar_model = extract_condense_narration(
                script or ScriptV1(schema="script.v1", acts=[]),
                lines_data,
                target_ms=args.target_ms,
                max_ms=args.max_ms,
            )
            payload = nar_model.model_dump(by_alias=True, exclude_none=True, mode="json")
        else:
            spoken: list[tuple[str, str, str | None]] = []
            if script is not None:
                for act in script.acts:
                    for sc in act.scenes:
                        for it in sc.items:
                            if it.type in ("dialogue", "os") and it.text.strip():
                                spoken.append((it.item_id, it.text.strip(), sc.place))
            if spoken:
                roles: tuple[Literal["hook", "setup", "rising", "twist", "cliffhanger"], ...] = (
                    "hook",
                    "setup",
                    "rising",
                    "twist",
                    "cliffhanger",
                )
                n_beats = min(5, max(1, (len(spoken) + 1) // 2))
                beats_list: list[dict[str, Any]] = []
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
                            role=roles[min(b_i, len(roles) - 1)],
                            lines=[
                                NarrationLine(line_id=f"n{line_idx + k:02d}", text=t)
                                for k, (_, t, _) in enumerate(chunk)
                            ],
                            picture_hint=chunk[0][2],
                            script_items=[cid for cid, _, _ in chunk],
                        ).model_dump(mode="json", exclude_none=True)
                    )
                    line_idx += len(chunk)
            else:
                beats_list = [
                    NarrationBeat(
                        beat_id="b1",
                        role="hook",
                        lines=[NarrationLine(line_id="n01", text="那一夜，沒有人知道真相。")],
                    ).model_dump(mode="json", exclude_none=True)
                ]
            payload = {
                "beats": beats_list,
                "mode": "rewrite_narration",
                "target_ms": args.target_ms,
                "max_ms": args.max_ms,
                "voice": "first_person",
            }

        res = bus.execute(ctx, "save_narration", payload, actor="user", base_version=None)
        nar_out = res.data.get("narration") or ctx.artifacts.load_artifact("narration") or {}

    if args.as_json:
        _print_json(nar_out)
    else:
        print(f"Saved narration ({nar_out.get('mode')}) with {len(nar_out.get('beats', []))} beats")
    return 0


def _handle_voice(args: argparse.Namespace) -> int:
    store = ProjectStore(data_dir=args.data_dir)
    with store.open_project(args.project) as ctx:
        raw_nar = ctx.artifacts.load_artifact("narration")
        if raw_nar is None:
            raise ValueError("尚未建立 narration，請先執行 narrate")
        nar_model = NarrationV1.model_validate(raw_nar)
        nar_ref = ctx.artifacts.latest_ref("narration") or "narration/v1"
        if args.audio:
            vo = import_and_align_voiceover(
                narration=nar_model,
                audio_paths=args.audio,
                project_dir=ctx.project_dir,
                gap_ms=args.gap_ms,
                based_on_narration=nar_ref,
            )
        elif nar_model.mode == "condense_original":
            vo, _ = prepare_original_voice_timeline(nar_model, based_on_narration=nar_ref)
        else:
            raise ValueError("Mode B 需要提供 --audio 配音檔路徑")

        vo_dump = vo.model_dump(by_alias=True, exclude_none=True, mode="json")
        vo_ref, _ = ctx.artifacts.save_artifact("voiceover", vo_dump)
        ctx.project.stages["voice"] = StageState(state="done", artifact=vo_ref)
        ctx.save_project()
        out = dict(vo_dump)
        out["ref"] = vo_ref

    if args.as_json:
        _print_json(out)
    else:
        print(f"Saved voiceover {out['ref']} ({out['alignment']['engine']})")
    return 0


def _handle_arrange(args: argparse.Namespace) -> int:
    store = ProjectStore(data_dir=args.data_dir)
    with store.open_project(args.project) as ctx:
        raw_nar = ctx.artifacts.load_artifact("narration")
        if raw_nar is None:
            raise ValueError("尚未建立 narration，請先執行 narrate")
        nar_model = NarrationV1.model_validate(raw_nar)
        raw_vo = ctx.artifacts.load_artifact("voiceover")
        vo_model = VoiceoverV1.model_validate(raw_vo) if raw_vo is not None else None
        if nar_model.mode == "condense_original" and vo_model is None:
            nar_ref = ctx.artifacts.latest_ref("narration") or "narration/v1"
            vo_model, _ = prepare_original_voice_timeline(nar_model, based_on_narration=nar_ref)
            vo_ref, _ = ctx.artifacts.save_artifact(
                "voiceover",
                vo_model.model_dump(by_alias=True, exclude_none=True, mode="json"),
            )
        else:
            vo_ref = ctx.artifacts.latest_ref("voiceover") or ctx.artifacts.latest_ref("narration")

        raw_tl = ctx.artifacts.load_working_timeline()
        existing_tl = TimelineV1.model_validate(raw_tl) if raw_tl is not None else None
        tl, reqs = build_timeline(
            project_dir=ctx.project_dir,
            narration=nar_model,
            voiceover=vo_model,
            bgm_rel_path=args.bgm,
            pacing=args.pacing,
            existing_timeline=existing_tl,
            series=ctx.series,
            based_on_ref=vo_ref,
        )
        ctx.artifacts.save_working_timeline(
            tl.model_dump(by_alias=True, exclude_none=True, mode="json")
        )
        if reqs:
            ctx.project.asset_requests = (ctx.project.asset_requests or []) + reqs
        ctx.project.stages["arrange"] = StageState(state="active", artifact="timeline/working")
        ctx.save_project()
        out = {
            "version": tl.version,
            "v1_clips": len(tl.tracks.V1),
            "a1_clips": len(tl.tracks.A1),
            "asset_requests": [r.model_dump(mode="json", exclude_none=True) for r in reqs],
        }

    if args.as_json:
        _print_json(out)
    else:
        print(f"Arranged timeline v{out['version']} ({out['v1_clips']} V1 clips)")
    return 0


def _resolve_logo_path(ctx: ProjectContext, explicit_logo: Path | None) -> Path | None:
    if explicit_logo is not None:
        if not explicit_logo.is_file():
            raise FileNotFoundError(f"Logo 檔案不存在：{explicit_logo}")
        return explicit_logo
    if ctx.series is not None and ctx.series.overlays.logo.file:
        cand = ctx.project_dir / ctx.series.overlays.logo.file
        if cand.is_file():
            return cand
    assets_dir = ctx.project_dir / "assets"
    if assets_dir.is_dir():
        for pat in ("*logo*.png", "*LOGO*.png", "*.png"):
            matches = sorted(assets_dir.glob(pat))
            if matches:
                return matches[0]
    return None


def _handle_render(args: argparse.Namespace) -> int:
    store = ProjectStore(data_dir=args.data_dir)
    with store.open_project(args.project) as ctx:
        raw_tl = ctx.artifacts.load_working_timeline()
        raw_nar = ctx.artifacts.load_artifact("narration")
        raw_vo = ctx.artifacts.load_artifact("voiceover")
        if raw_tl is None or raw_nar is None:
            raise ValueError("尚未完成口白與時間軸，請先執行 narrate 與 arrange")
        tl = TimelineV1.model_validate(raw_tl)
        nar = NarrationV1.model_validate(raw_nar)
        vo = VoiceoverV1.model_validate(raw_vo) if raw_vo is not None else None

        media_map = _resolve_media_map(ctx)
        include_logo = not bool(args.no_logo)
        logo_path = _resolve_logo_path(ctx, args.logo) if include_logo else None
        exports_dir = ctx.project_dir / "exports"
        exports_dir.mkdir(parents=True, exist_ok=True)

        srt_out = args.srt_out or (exports_dir / "subtitles.srt")
        srt_path = export_srt(nar, vo, srt_out)

        capcut_root = args.capcut_root or exports_dir
        draft_dir = export_capcut_draft(
            timeline=tl,
            narration=nar,
            voiceover=vo,
            project_dir=ctx.project_dir,
            media_paths=media_map,
            out_root=capcut_root,
            title=ctx.project.title,
            logo_path=logo_path,
            include_logo=include_logo,
            series=ctx.series,
        )

        mp4_out = args.out or (exports_dir / f"short_{args.kind}.mp4")
        mp4_path = render_video(
            timeline=tl,
            narration=nar,
            voiceover=vo,
            project_dir=ctx.project_dir,
            media_paths=media_map,
            out_mp4_path=mp4_out,
            kind=args.kind,
            logo_path=logo_path,
            include_logo=include_logo,
        )

        qc = run_qc_report(
            mp4_path=mp4_path,
            draft_dir=draft_dir,
            timeline=tl,
            srt_path=srt_path,
            out_qc_path=exports_dir / "qc_report.json",
        )
        ctx.project.stages["deliver"] = StageState(
            state="done" if qc.get("passed") else "active",
            artifact=str(mp4_path.relative_to(ctx.project_dir).as_posix())
            if mp4_path.is_relative_to(ctx.project_dir)
            else str(mp4_path),
        )
        ctx.save_project()
        out = {
            "mp4_path": str(mp4_path),
            "srt_path": str(srt_path),
            "draft_dir": str(draft_dir),
            "qc": qc,
        }

    if args.as_json:
        _print_json(out)
    else:
        print(f"Rendered {out['mp4_path']} (QC passed={out['qc']['passed']})")
    return 0 if out["qc"].get("passed", True) else 1


def _handle_call_tool(args: argparse.Namespace) -> int:
    store = ProjectStore(data_dir=args.data_dir)
    ctx: ProjectContext | None = store.open_project(args.project) if args.project else None

    def _open(p: Path) -> ProjectContext:
        nonlocal ctx
        new_ctx = store.open_project(p)
        if ctx is not None and ctx.project_dir != new_ctx.project_dir:
            ctx.close()
        ctx = new_ctx
        return new_ctx

    class _CliRuntimeProxy:
        def current_project(self) -> ProjectContext:
            if ctx is None:
                from shorts_studio.core.commands import PreconditionError

                raise PreconditionError("尚未開啟專案，請提供 --project")
            return ctx

    proxy = _CliRuntimeProxy()
    try:
        reg = build_core_registry(
            store=store,
            current_project_getter=lambda: ctx,
            project_opener=_open,
            extra_registrars=[lambda r: register_stage_tools(r, proxy)],
        )
        raw_args = json.loads(args.args_json)
        _, result = reg.call(args.tool, raw_args, actor=args.actor)
        _print_json(result)
        return 1 if result.get("isError") else 0
    finally:
        if ctx is not None:
            ctx.close()


def main(argv: list[str] | None = None) -> int:
    _configure_stdio_utf8()
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.version:
        print(f"shorts-studio-engine {__version__}")
        return 0

    if args.command == "doctor":
        return _handle_doctor(args)

    if args.command == "setup":
        return _handle_setup(args)

    if args.command == "serve":
        return serve_http(
            host=args.host,
            port=args.port,
            token=args.token,
            ui_dir=args.ui_dir,
            data_dir=args.data_dir,
            project_dir=args.project_dir,
            port_file=args.port_file,
        )

    if args.command == "mcp":
        return run_mcp_stdio()

    if args.command == "create":
        return _handle_create(args)

    if args.command == "ingest":
        return _handle_ingest(args)

    if args.command == "narrate":
        return _handle_narrate(args)

    if args.command == "voice":
        return _handle_voice(args)

    if args.command == "arrange":
        return _handle_arrange(args)

    if args.command == "render":
        return _handle_render(args)

    if args.command == "call-tool":
        return _handle_call_tool(args)

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
