"""Local loopback HTTP/SSE/Range server backed by ToolRegistry and CommandBus."""

from __future__ import annotations

import base64
import hmac
import json
import os
import queue
import secrets
import sys
import threading
from collections.abc import Callable
from email.parser import BytesParser
from email.policy import default as email_default_policy
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from shorts_studio import __version__
from shorts_studio.core.bootstrap import BootstrapManager
from shorts_studio.core.commands import CommandBus, PreconditionError
from shorts_studio.core.jobs import JobInfo, JobManager
from shorts_studio.core.project import ProjectContext, ProjectStore
from shorts_studio.core.settings import (
    PathTraversalError,
    get_app_root,
    resolve_fonts_dirs,
    safe_join,
    validate_relative_path,
)
from shorts_studio.core.staleness import compute_staleness
from shorts_studio.core.tool_registry import CreateProjectInput, ToolRegistry, build_core_registry
from shorts_studio.httpserver.range_stream import guess_content_type, stream_file_response
from shorts_studio.hw.probe import get_memory_info
from shorts_studio.runtime.cli_runner import CliRunner, probe_all_clis
from shorts_studio.stages.tools import register_tools as register_stage_tools


class StudioRuntimeState:
    """Shared runtime state for HTTP API, SSE streams, and ToolRegistry handlers."""

    def __init__(
        self,
        *,
        store: ProjectStore | None = None,
        project_ctx: ProjectContext | None = None,
        data_dir: Path | None = None,
        ui_dir: Path | None = None,
        fonts_dirs: list[Path] | None = None,
        extra_registrars: list[Callable[[ToolRegistry], None]] | None = None,
    ) -> None:
        self.app_root = get_app_root()
        self.store = store or ProjectStore(data_dir=data_dir, app_root=self.app_root)
        self.project_ctx: ProjectContext | None = project_ctx
        self.bus = CommandBus()
        self.cli_runner = CliRunner(app_root=self.app_root)
        self.ui_dir = (ui_dir or (self.app_root / "ui" / "dist")).resolve()
        self.fonts_dirs = fonts_dirs or resolve_fonts_dirs(self.app_root)

        self._lock = lock_cls = threading.Lock()
        del lock_cls
        self._sse_clients: set[queue.Queue[str | None]] = set()
        clis = probe_all_clis()
        first_avail = next((info for info in clis.values() if info.get("available")), None)
        if first_avail is None:
            self.ai_status: dict[str, Any] = {
                "state": "unavailable",
                "cli": None,
                "provider": "none",
                "reason": "CLI_NOT_FOUND",
                "summary": "未偵測到官方 AI CLI，已維持純手動確定性模式",
            }
        else:
            self.ai_status = {
                "state": "idle",
                "cli": first_avail.get("name"),
                "provider": first_avail.get("name"),
            }
        self.ui_focus: dict[str, Any] = {}
        self.current_pacing: str | None = None
        self.engine_url: str = ""
        self.token: str = ""

        self.jobs = JobManager(on_update=self._on_job_update)
        self.bootstrap = BootstrapManager(
            app_root=self.app_root,
            on_update=self._on_setup_update,
        )
        registrars: list[Callable[[ToolRegistry], None]] = [
            lambda reg: register_stage_tools(reg, self)
        ]
        if extra_registrars:
            registrars.extend(extra_registrars)
        self.registry = build_core_registry(
            store=self.store,
            current_project_getter=lambda: self.project_ctx,
            project_opener=self.open_project,
            project_creator=self.create_project,
            job_manager=self.jobs,
            focus_handler=self._on_focus,
            extra_registrars=registrars,
        )

    def current_project(self) -> ProjectContext:
        if self.project_ctx is None:
            raise PreconditionError("尚未開啟專案，請先建立或開啟專案")
        return self.project_ctx

    def open_project(self, path: Path) -> ProjectContext:
        new_ctx = self.store.open_project(path)
        old_ctx = self.project_ctx
        if old_ctx is not None and old_ctx.project_dir != new_ctx.project_dir:
            old_ctx.close()
        self.project_ctx = new_ctx
        self.current_pacing = None
        return new_ctx

    def create_project(self, args: CreateProjectInput) -> ProjectContext:
        new_ctx = self.store.create_project(
            master_path=args.master_path,
            script_docx_path=args.script_docx_path,
            title=args.title,
            project_dir=args.project_dir,
        )
        old_ctx = self.project_ctx
        if old_ctx is not None:
            old_ctx.close()
        self.project_ctx = new_ctx
        self.current_pacing = None
        return new_ctx

    def _effective_pacing(self) -> str:
        if self.current_pacing in ("fast", "standard", "relaxed"):
            return self.current_pacing
        ctx = self.project_ctx
        if ctx is not None and ctx.series is not None:
            default_p = getattr(ctx.series.pacing, "default", None)
            if default_p in ("fast", "standard", "relaxed"):
                return str(default_p)
        return "standard"

    @property
    def active_sse_clients(self) -> int:
        with self._lock:
            return len(self._sse_clients)

    def register_sse_client(self) -> queue.Queue[str | None]:
        q: queue.Queue[str | None] = queue.Queue(maxsize=64)
        with self._lock:
            self._sse_clients.add(q)
        return q

    def unregister_sse_client(self, q: queue.Queue[str | None]) -> None:
        with self._lock:
            self._sse_clients.discard(q)

    def close_all_sse_clients(self) -> None:
        with self._lock:
            clients = list(self._sse_clients)
        for q in clients:
            try:
                q.put_nowait(None)
            except queue.Full:
                pass

    def emit_event(self, event_name: str, payload: dict[str, Any]) -> None:
        encoded = json.dumps(payload, ensure_ascii=False)
        frame = f"event: {event_name}\ndata: {encoded}\n\n"
        with self._lock:
            clients = list(self._sse_clients)
        for q in clients:
            try:
                q.put_nowait(frame)
            except queue.Full:
                pass

    def _on_job_update(self, job: JobInfo) -> None:
        self.emit_event("job_progress", job.model_dump(mode="json"))

    def _on_setup_update(self, payload: dict[str, Any]) -> None:
        self.emit_event("setup_progress", payload)
        if not payload.get("installing"):
            self.emit_event("state_changed", self.snapshot())

    def _on_focus(self, focus_payload: dict[str, Any]) -> None:
        self.ui_focus = dict(focus_payload)
        self.emit_event("focus", self.ui_focus)

    def snapshot(self) -> dict[str, Any]:
        ctx = self.project_ctx
        projects = self.store.list_projects()
        cli_runtimes = probe_all_clis()
        pacing = self._effective_pacing()
        active_step = self.ui_focus.get("step")
        if ctx is None:
            return {
                "project": None,
                "project_dir": None,
                "projects": projects,
                "script": None,
                "narration": None,
                "narration_version": None,
                "voiceover": None,
                "timeline": None,
                "media_index": None,
                "qc_report": None,
                "staleness": {},
                "jobs": [j.model_dump(mode="json") for j in self.jobs.list_jobs()],
                "ai_status": dict(self.ai_status),
                "cli_runtimes": cli_runtimes,
                "setup_status": self.bootstrap.inspect_status(),
                "pacing": pacing,
                "active_step": active_step,
                "asset_requests": [],
                "ui_focus": dict(self.ui_focus),
            }

        script_doc = ctx.artifacts.load_artifact("script")
        if script_doc is None and ctx.project.sources and "script_docx" in ctx.project.sources:
            try:
                from shorts_studio.media.script_docx import parse_script_docx

                doc_ref = ctx.project.sources["script_docx"]
                doc_path = ctx.resolve_root_path(doc_ref.root, doc_ref.path)
                if doc_path.is_file():
                    parsed_script = parse_script_docx(doc_path)
                    script_doc = parsed_script.model_dump(
                        by_alias=True, exclude_none=True, mode="json"
                    )
            except Exception:
                script_doc = None

        media_index = None
        manifest_path = ctx.project_dir / "index" / "manifest.json"
        if manifest_path.is_file():
            try:
                media_index = json.loads(manifest_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                media_index = None

        qc_report = None
        qc_path = ctx.project_dir / "exports" / "qc_report.json"
        if qc_path.is_file():
            try:
                qc_report = json.loads(qc_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                qc_report = None

        nar_ver = ctx.artifacts.latest_version("narration")
        return {
            "project": ctx.project.model_dump(by_alias=True, exclude_none=True, mode="json"),
            "project_dir": str(ctx.project_dir),
            "projects": projects,
            "script": script_doc,
            "narration": ctx.artifacts.load_artifact("narration"),
            "narration_version": nar_ver if nar_ver > 0 else None,
            "voiceover": ctx.artifacts.load_artifact("voiceover"),
            "timeline": ctx.artifacts.load_working_timeline(),
            "media_index": media_index,
            "qc_report": qc_report,
            "staleness": {k: v.model_dump(mode="json") for k, v in compute_staleness(ctx).items()},
            "jobs": [j.model_dump(mode="json") for j in self.jobs.list_jobs()],
            "ai_status": dict(self.ai_status),
            "cli_runtimes": cli_runtimes,
            "setup_status": self.bootstrap.inspect_status(),
            "pacing": pacing,
            "active_step": active_step,
            "asset_requests": [
                r.model_dump(mode="json", exclude_none=True)
                for r in (ctx.project.asset_requests or [])
            ],
            "ui_focus": dict(self.ui_focus),
        }

    def close(self) -> None:
        self.close_all_sse_clients()
        self.jobs.shutdown(wait=True)
        if self.project_ctx is not None:
            self.project_ctx.close()
            self.project_ctx = None


class StudioHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        server_address: tuple[str, int],
        *,
        token: str,
        state: StudioRuntimeState,
    ) -> None:
        self.token = token
        self.state = state
        super().__init__(server_address, StudioRequestHandler)
        bound_port = int(self.server_address[1])
        self.state.engine_url = f"http://{server_address[0]}:{bound_port}"
        self.state.token = token


def _sanitize_upload_filename(raw_name: str) -> str:
    validate_relative_path(raw_name)
    if "/" in raw_name or "\\" in raw_name:
        raise PathTraversalError("上傳檔名不可包含目錄路徑")
    clean = Path(raw_name).name.strip()
    if not clean or clean in (".", ".."):
        raise PathTraversalError("無效的上傳檔名")
    return clean


def _extract_upload_payloads(
    headers: Any,
    query: dict[str, list[str]],
    raw_body: bytes,
) -> list[tuple[str, bytes]]:
    ctype = (headers.get("Content-Type") or "").lower()
    if "multipart/form-data" in ctype:
        raw_msg = (
            f"Content-Type: {headers.get('Content-Type')}\r\nMIME-Version: 1.0\r\n\r\n".encode()
            + raw_body
        )
        msg = BytesParser(policy=email_default_policy).parsebytes(raw_msg)
        items: list[tuple[str, bytes]] = []
        if msg.is_multipart():
            for part in msg.iter_parts():
                fname = part.get_filename()
                if fname:
                    payload = part.get_payload(decode=True)
                    if isinstance(payload, bytes):
                        items.append((_sanitize_upload_filename(fname), payload))
        if items:
            return items
        raise ValueError("multipart 上傳內容缺少檔案欄位")

    if "application/json" in ctype:
        obj = json.loads(raw_body.decode("utf-8"))
        fname = _sanitize_upload_filename(str(obj.get("filename", "")))
        if "content_base64" in obj:
            return [(fname, base64.b64decode(str(obj["content_base64"])))]
        raise ValueError("JSON 上傳需要 content_base64 欄位")

    raw_name = headers.get("X-Filename") or (query.get("filename") or [""])[0]
    fname = _sanitize_upload_filename(unquote(str(raw_name)))
    return [(fname, raw_body)]


class StudioRequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: object) -> None:
        return

    @property
    def srv(self) -> StudioHTTPServer:
        return self.server  # type: ignore[return-value]

    def _is_authorized(self, query: dict[str, list[str]]) -> bool:
        hdr_tok = self.headers.get("X-Studio-Token", "")
        qry_tok = (query.get("token") or [""])[0]
        candidate = hdr_tok or qry_tok
        return bool(candidate) and hmac.compare_digest(candidate, self.srv.token)

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _read_body(self) -> bytes:
        length = int(self.headers.get("Content-Length", "0"))
        return self.rfile.read(length) if length > 0 else b""

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)
        if not self._is_authorized(query):
            self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Unauthorized"})
            return

        if parsed.path == "/api/health":
            mem = get_memory_info()
            setup_status = self.srv.state.bootstrap.inspect_status()
            self._send_json(
                HTTPStatus.OK,
                {
                    "status": "ok",
                    "engine_version": __version__,
                    "pid": os.getpid(),
                    "port": self.srv.server_address[1],
                    "rss_mb": mem["rss_mb"],
                    "active_sse_clients": self.srv.state.active_sse_clients,
                    "cli_runtimes": probe_all_clis(),
                    "setup_ready": bool(setup_status.get("ready")),
                },
            )
            return

        if parsed.path == "/api/setup/status":
            self._send_json(HTTPStatus.OK, self.srv.state.bootstrap.inspect_status())
            return

        if parsed.path == "/api/state":
            self._send_json(HTTPStatus.OK, self.srv.state.snapshot())
            return

        if parsed.path == "/api/tools":
            self._send_json(HTTPStatus.OK, {"tools": self.srv.state.registry.list_tools()})
            return

        if parsed.path == "/api/events":
            self._serve_sse()
            return

        if parsed.path.startswith("/media/"):
            self._serve_media(parsed.path, query)
            return

        if parsed.path.startswith("/fonts/"):
            self._serve_font(parsed.path[len("/fonts/") :])
            return

        self._serve_ui(parsed.path)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)
        if not self._is_authorized(query):
            self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Unauthorized"})
            return

        if parsed.path == "/api/upload":
            self._handle_upload(query)
            return

        raw_body = self._read_body()
        try:
            body = json.loads(raw_body.decode("utf-8")) if raw_body else {}
        except json.JSONDecodeError:
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"isError": True, "error_code": "BAD_JSON", "message": "無效的 JSON 內容"},
            )
            return

        if parsed.path == "/api/shutdown":
            self._send_json(HTTPStatus.OK, {"status": "shutting_down"})
            self.srv.state.close_all_sse_clients()
            threading.Thread(target=self.srv.shutdown, daemon=True).start()
            return

        if parsed.path == "/api/ai/prompt":
            self._handle_ai_prompt(body)
            return

        if parsed.path == "/api/setup/install":
            raw_pkgs = body.get("packages")
            pkg_list: list[str] | None = None
            if isinstance(raw_pkgs, list):
                pkg_list = [str(p) for p in raw_pkgs if isinstance(p, str)]
            result = self.srv.state.bootstrap.start_install(pkg_list)
            status_code = (
                HTTPStatus.ACCEPTED if result["started"] or result["installing"] else HTTPStatus.OK
            )
            self._send_json(status_code, result)
            return

        if parsed.path.startswith("/api/tools/"):
            tool_name = parsed.path[len("/api/tools/") :]
            actor = self.headers.get("X-Studio-Actor", "user")
            if actor not in ("user", "ai", "system"):
                actor = "user"
            code, res = self.srv.state.registry.call(tool_name, body, actor=actor)  # type: ignore[arg-type]
            if (
                tool_name in ("set_pacing", "build_timeline")
                and not res.get("isError", False)
                and body.get("pacing") in ("fast", "standard", "relaxed")
            ):
                self.srv.state.current_pacing = str(body["pacing"])
            try:
                tool_def = self.srv.state.registry.get_tool(tool_name)
                if tool_def.mutating and not res.get("isError", False):
                    self.srv.state.emit_event("state_changed", self.srv.state.snapshot())
            except KeyError:
                pass
            self._send_json(code, res)
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

    def _handle_upload(self, query: dict[str, list[str]]) -> None:
        try:
            ctx = self.srv.state.current_project()
            raw_body = self._read_body()
            items = _extract_upload_payloads(self.headers, query, raw_body)
            saved_paths: list[str] = []
            saved_names: list[str] = []
            total_size = 0
            for fname, data in items:
                dest = safe_join(ctx.project_dir / "inbox", fname)
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(data)
                saved_paths.append(f"inbox/{fname}")
                saved_names.append(fname)
                total_size += len(data)
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "path": saved_paths[0],
                    "paths": saved_paths,
                    "filename": saved_names[0],
                    "size": total_size,
                },
            )
        except PreconditionError as exc:
            self._send_json(HTTPStatus.CONFLICT, {"error": str(exc)})
        except (PathTraversalError, ValueError) as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})

    def _handle_ai_prompt(self, body: dict[str, Any]) -> None:
        prompt = str(body.get("prompt") or body.get("text") or "").strip()
        if not prompt:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "請輸入副導指令內容"})
            return
        provider = str(body.get("provider", self.srv.state.store.settings.preferred_cli))
        context = body.get("context") or []
        binary_override = body.get("binary_override")

        self.srv.state.ai_status = {
            "state": "running",
            "provider": provider,
            "summary": "副導正在分析劇本與時間軸…",
        }
        self.srv.state.emit_event("ai_status", dict(self.srv.state.ai_status))

        def _worker() -> None:
            ctx = self.srv.state.project_ctx
            res = self.srv.state.cli_runner.run_prompt(
                prompt=prompt,
                provider=provider,
                engine_url=self.srv.state.engine_url,
                token=self.srv.state.token,
                context=context if isinstance(context, list) else None,
                project_dir=ctx.project_dir if ctx else None,
                binary_override=binary_override,
            )
            if not res.get("available"):
                reason = res.get("reason")
                is_not_found = reason == "CLI_NOT_FOUND"
                self.srv.state.ai_status = {
                    "state": "unavailable",
                    "cli": None if is_not_found else res.get("name"),
                    "provider": "none" if is_not_found else res.get("name"),
                    "summary": "未偵測到官方 AI CLI，已切換為離線確定性手動模式",
                    "fallback_mode": res.get("fallback_mode", "manual_deterministic"),
                    "reason": reason,
                }
            elif res.get("returncode", 0) != 0:
                self.srv.state.ai_status = {
                    "state": "error",
                    "provider": res.get("name"),
                    "summary": res.get("stderr") or "副導執行失敗",
                }
            else:
                self.srv.state.ai_status = {
                    "state": "idle",
                    "provider": res.get("name"),
                    "summary": "副導已完成建議",
                }
            self.srv.state.emit_event("ai_status", dict(self.srv.state.ai_status))
            self.srv.state.emit_event("state_changed", self.srv.state.snapshot())

        threading.Thread(target=_worker, daemon=True).start()
        self._send_json(
            HTTPStatus.ACCEPTED,
            {"accepted": True, "ai_status": dict(self.srv.state.ai_status)},
        )

    def _serve_sse(self) -> None:
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.end_headers()

        q = self.srv.state.register_sse_client()
        try:
            self.wfile.write(b": connected\n\n")
            self.wfile.flush()
            while True:
                try:
                    msg = q.get(timeout=15.0)
                except queue.Empty:
                    self.wfile.write(b": keepalive\n\n")
                    self.wfile.flush()
                    continue
                if msg is None:
                    break
                self.wfile.write(msg.encode("utf-8"))
                self.wfile.flush()
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError, OSError):
            pass
        finally:
            self.srv.state.unregister_sse_client(q)

    def _serve_media(self, path: str, query: dict[str, list[str]]) -> None:
        parts = [p for p in path.split("/") if p]
        if len(parts) < 3:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Invalid media path"})
            return
        _, asset_id, kind = parts[0], parts[1], parts[2]
        ctx = self.srv.state.project_ctx
        if ctx is None:
            self._send_json(HTTPStatus.CONFLICT, {"error": "尚未開啟專案"})
            return

        rel_override = (query.get("path") or [""])[0]
        try:
            if kind == "master":
                target = ctx.resolve_media_path(asset_id)
            elif kind == "proxy":
                if rel_override:
                    target = safe_join(ctx.project_dir, rel_override)
                else:
                    primary_master_id = next(
                        (m.asset_id for m in ctx.project.media if m.kind == "master"),
                        "m1",
                    )
                    if asset_id == "m1" or asset_id == primary_master_id:
                        target = safe_join(ctx.project_dir, "proxy/master_540p.mp4")
                    else:
                        target = ctx.resolve_media_path(asset_id)
            elif kind == "audio":
                if rel_override:
                    target = safe_join(ctx.project_dir, rel_override)
                else:
                    vo = ctx.artifacts.load_artifact("voiceover")
                    if vo and vo.get("audio") and vo["audio"].get("path"):
                        target = safe_join(ctx.project_dir, vo["audio"]["path"])
                    else:
                        target = ctx.resolve_media_path(asset_id)
            elif kind == "thumb":
                if rel_override:
                    target = safe_join(ctx.project_dir, rel_override)
                else:
                    sheets_dir = ctx.project_dir / "index" / "sheets"
                    cands = sorted(
                        list(sheets_dir.rglob("*.jpg")) + list(sheets_dir.rglob("*.png"))
                    )
                    if not cands:
                        self._send_json(HTTPStatus.NOT_FOUND, {"error": "尚未產生縮圖"})
                        return
                    target = cands[0]
            elif kind == "ref":
                if not rel_override:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "缺少 path 參數"})
                    return
                target = safe_join(ctx.project_dir, rel_override)
            else:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": f"不支援的媒體類型：{kind}"})
                return
        except (PathTraversalError, FileNotFoundError) as exc:
            status = (
                HTTPStatus.BAD_REQUEST
                if isinstance(exc, PathTraversalError)
                else HTTPStatus.NOT_FOUND
            )
            self._send_json(status, {"error": str(exc)})
            return

        if not target.is_file():
            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"找不到檔案：{target.name}"})
            return

        stream_file_response(self, target)

    def _serve_font(self, rel_font: str) -> None:
        try:
            clean_rel = validate_relative_path(unquote(rel_font))
        except PathTraversalError as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return
        for fdir in self.srv.state.fonts_dirs:
            if not fdir.is_dir():
                continue
            try:
                candidate = safe_join(fdir, clean_rel)
                if candidate.is_file():
                    stream_file_response(self, candidate)
                    return
            except PathTraversalError:
                continue
        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Font not found"})

    def _serve_ui(self, raw_path: str) -> None:
        ui_dir = self.srv.state.ui_dir
        rel = raw_path.lstrip("/")
        if not rel:
            rel = "index.html"
        try:
            candidate = safe_join(ui_dir, unquote(rel))
        except PathTraversalError as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        if not candidate.is_file():
            fallback = ui_dir / "index.html"
            if fallback.is_file() and not rel.startswith("api/"):
                candidate = fallback
            else:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "UI asset not found"})
                return

        data = candidate.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", guess_content_type(candidate))
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def start_http_server(
    *,
    state: StudioRuntimeState | None = None,
    host: str = "127.0.0.1",
    port: int = 0,
    token: str | None = None,
) -> tuple[StudioHTTPServer, int]:
    active_token = token or secrets.token_hex(24)
    active_state = state or StudioRuntimeState()
    server = StudioHTTPServer((host, port), token=active_token, state=active_state)
    bound_port = int(server.server_address[1])
    return server, bound_port


def serve_http(
    *,
    host: str = "127.0.0.1",
    port: int = 0,
    token: str | None = None,
    ui_dir: Path | None = None,
    data_dir: Path | None = None,
    project_dir: Path | None = None,
    port_file: Path | None = None,
    extra_registrars: list[Callable[[ToolRegistry], None]] | None = None,
) -> int:
    """Bind loopback HTTP server, emit ready JSON handshake, and serve until shutdown."""
    state = StudioRuntimeState(
        data_dir=data_dir,
        ui_dir=ui_dir,
        extra_registrars=extra_registrars,
    )
    if project_dir is not None:
        state.open_project(project_dir)

    server, bound_port = start_http_server(state=state, host=host, port=port, token=token)
    ready_payload = {"status": "ready", "port": bound_port, "pid": os.getpid()}
    if port_file is not None:
        port_file.parent.mkdir(parents=True, exist_ok=True)
        port_file.write_text(json.dumps(ready_payload, ensure_ascii=False), encoding="utf-8")

    sys.stdout.write(json.dumps(ready_payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()

    try:
        server.serve_forever(poll_interval=0.1)
    finally:
        server.server_close()
        state.close()
    return 0
