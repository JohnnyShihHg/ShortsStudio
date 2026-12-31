"""Minimal ToolRegistry + ThreadingHTTPServer (Range 206 + token auth) + MCP stdio parity spike."""

from __future__ import annotations

import argparse
import hmac
import json
import os
import re
import secrets
import sys
import threading
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from pydantic import BaseModel, ConfigDict, Field, ValidationError

SPIKE_DIR = Path(__file__).resolve().parent
DEFAULT_MEDIA = (
    SPIKE_DIR.parents[1] / "engine" / "tests" / "fixtures" / "generated" / "master_16x9.mp4"
)


class _BaseToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class GetStateInput(_BaseToolInput):
    pass


class SetNarrationLineInput(_BaseToolInput):
    line_id: str = Field(min_length=1)
    text: str = Field(min_length=1)


class SetClipLockInput(_BaseToolInput):
    target_id: str = Field(min_length=1)
    locked: bool


class ProposeEditInput(_BaseToolInput):
    target_id: str = Field(min_length=1)
    proposal_text: str = Field(min_length=1)
    reason: str = ""


@dataclass(frozen=True)
class ToolDef:
    name: str
    description: str
    input_model: type[BaseModel]
    mutating: bool
    handler: Callable[[BaseModel, str], dict[str, Any]]


class SpikeState:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.version = 1
        self.lines: dict[str, dict[str, Any]] = {
            "L1": {"line_id": "L1", "text": "初始口白第一句", "locked": False},
            "L2": {"line_id": "L2", "text": "初始口白第二句", "locked": False},
        }
        self.proposals: dict[str, dict[str, str]] = {}

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "version": self.version,
                "lines": {k: dict(v) for k, v in self.lines.items()},
                "proposals": {k: dict(v) for k, v in self.proposals.items()},
            }

    def set_line(self, line_id: str, text: str, actor: str) -> dict[str, Any]:
        with self._lock:
            current = self.lines.get(line_id)
            if current and current.get("locked") and actor == "ai":
                raise PermissionError(f"段落 {line_id} 已鎖定，AI 不可直接修改。")
            locked_flag = bool(current.get("locked")) if current else False
            self.lines[line_id] = {"line_id": line_id, "text": text, "locked": locked_flag}
            self.version += 1
            return {"version": self.version, "line": dict(self.lines[line_id])}

    def set_lock(self, target_id: str, locked: bool) -> dict[str, Any]:
        with self._lock:
            if target_id not in self.lines:
                raise KeyError(f"找不到目標段落：{target_id}")
            self.lines[target_id]["locked"] = locked
            self.version += 1
            return {"version": self.version, "target_id": target_id, "locked": locked}

    def propose(self, target_id: str, proposal_text: str, reason: str) -> dict[str, Any]:
        with self._lock:
            self.proposals[target_id] = {
                "target_id": target_id,
                "proposal_text": proposal_text,
                "reason": reason,
            }
            self.version += 1
            return {"version": self.version, "proposal": dict(self.proposals[target_id])}


class MinimalToolRegistry:
    def __init__(self, state: SpikeState) -> None:
        self.state = state
        self._tools: dict[str, ToolDef] = {}
        self._register_defaults()

    def _register_defaults(self) -> None:
        def _handle_get_state(_args: BaseModel, _actor: str) -> dict[str, Any]:
            return self.state.snapshot()

        def _handle_set_line(args: BaseModel, actor: str) -> dict[str, Any]:
            assert isinstance(args, SetNarrationLineInput)
            return self.state.set_line(args.line_id, args.text, actor)

        def _handle_set_lock(args: BaseModel, _actor: str) -> dict[str, Any]:
            assert isinstance(args, SetClipLockInput)
            return self.state.set_lock(args.target_id, args.locked)

        def _handle_propose(args: BaseModel, _actor: str) -> dict[str, Any]:
            assert isinstance(args, ProposeEditInput)
            return self.state.propose(args.target_id, args.proposal_text, args.reason)

        self.register(
            ToolDef(
                name="get_state",
                description="取得目前口白與鎖定狀態快照。",
                input_model=GetStateInput,
                mutating=False,
                handler=_handle_get_state,
            )
        )
        self.register(
            ToolDef(
                name="set_narration_line",
                description="更新指定口白句文字（AI 不可修改已鎖定段落）。",
                input_model=SetNarrationLineInput,
                mutating=True,
                handler=_handle_set_line,
            )
        )
        self.register(
            ToolDef(
                name="set_clip_lock",
                description="設定或解除指定段落鎖定保護。",
                input_model=SetClipLockInput,
                mutating=True,
                handler=_handle_set_lock,
            )
        )
        self.register(
            ToolDef(
                name="propose_edit",
                description="寫入副導紅筆提案。",
                input_model=ProposeEditInput,
                mutating=True,
                handler=_handle_propose,
            )
        )

    def register(self, tool: ToolDef) -> None:
        self._tools[tool.name] = tool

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
        self, name: str, raw_args: dict[str, Any] | None, *, actor: str = "user"
    ) -> tuple[int, dict[str, Any]]:
        tool = self._tools.get(name)
        if tool is None:
            return (
                404,
                {
                    "isError": True,
                    "error_code": "TOOL_NOT_FOUND",
                    "message": f"找不到工具：{name}",
                    "data": None,
                },
            )
        try:
            validated = tool.input_model.model_validate(raw_args or {})
        except ValidationError as exc:
            return (
                400,
                {
                    "isError": True,
                    "error_code": "VALIDATION_ERROR",
                    "message": f"參數格式不正確：{exc.errors()[0].get('msg', 'invalid input')}",
                    "data": None,
                },
            )

        try:
            data = tool.handler(validated, actor)
            return (
                200,
                {
                    "isError": False,
                    "error_code": None,
                    "message": "ok",
                    "data": data,
                },
            )
        except PermissionError as exc:
            return (
                423,
                {
                    "isError": True,
                    "error_code": "LOCKED",
                    "message": str(exc),
                    "data": None,
                },
            )
        except KeyError as exc:
            return (
                404,
                {
                    "isError": True,
                    "error_code": "NOT_FOUND",
                    "message": str(exc),
                    "data": None,
                },
            )


RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")


def parse_byte_range(header_value: str, file_size: int) -> tuple[int, int] | None:
    match = RANGE_RE.match(header_value.strip())
    if not match or file_size <= 0:
        return None
    start_s, end_s = match.groups()
    if not start_s and not end_s:
        return None
    if start_s == "":
        suffix_len = int(end_s)
        if suffix_len <= 0:
            return None
        start = max(0, file_size - suffix_len)
        end = file_size - 1
    else:
        start = int(start_s)
        end = int(end_s) if end_s else file_size - 1
        if start >= file_size or start < 0 or end < start:
            return None
        end = min(end, file_size - 1)
    return start, end


class SpikeHTTPServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(
        self,
        server_address: tuple[str, int],
        token: str,
        registry: MinimalToolRegistry,
        media_path: Path,
        preview_html_path: Path,
    ) -> None:
        self.token = token
        self.registry = registry
        self.media_path = media_path
        self.preview_html_path = preview_html_path
        super().__init__(server_address, SpikeRequestHandler)


class SpikeRequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: object) -> None:
        # Keep stdout strictly clean for ready JSON handshake.
        return

    @property
    def srv(self) -> SpikeHTTPServer:
        return self.server  # type: ignore[return-value]

    def _check_auth(self, parsed_query: dict[str, list[str]]) -> bool:
        header_tok = self.headers.get("X-Studio-Token", "")
        query_tok = (parsed_query.get("token") or [""])[0]
        candidate = header_tok or query_tok
        return bool(candidate) and hmac.compare_digest(candidate, self.srv.token)

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)

        if not self._check_auth(query):
            self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Unauthorized"})
            return

        if parsed.path == "/":
            if not self.srv.preview_html_path.exists():
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "preview.html not found"})
                return
            html_bytes = self.srv.preview_html_path.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html_bytes)))
            self.end_headers()
            self.wfile.write(html_bytes)
            return

        if parsed.path == "/api/health":
            self._send_json(
                HTTPStatus.OK,
                {
                    "status": "ok",
                    "pid": os.getpid(),
                    "port": self.srv.server_address[1],
                },
            )
            return

        if parsed.path == "/api/tools":
            self._send_json(HTTPStatus.OK, {"tools": self.srv.registry.list_tools()})
            return

        if parsed.path.startswith("/media/"):
            self._serve_media()
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)

        if not self._check_auth(query):
            self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Unauthorized"})
            return

        length = int(self.headers.get("Content-Length", "0"))
        raw_body = self.rfile.read(length) if length > 0 else b"{}"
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
            threading.Thread(target=self.srv.shutdown, daemon=True).start()
            return

        if parsed.path.startswith("/api/tools/"):
            tool_name = parsed.path[len("/api/tools/") :]
            actor = self.headers.get("X-Studio-Actor", "user")
            if actor not in ("user", "ai", "system"):
                actor = "user"
            code, result = self.srv.registry.call(tool_name, body, actor=actor)
            self._send_json(code, result)
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

    def _serve_media(self) -> None:
        media_path = self.srv.media_path
        if not media_path.exists():
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Media file missing"})
            return

        file_size = media_path.stat().st_size
        range_header = self.headers.get("Range")
        if range_header:
            parsed_range = parse_byte_range(range_header, file_size)
            if parsed_range is None:
                self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                self.send_header("Content-Range", f"bytes */{file_size}")
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            start, end = parsed_range
            chunk_len = end - start + 1
            self.send_response(HTTPStatus.PARTIAL_CONTENT)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Range", f"bytes {start}-{end}/{file_size}")
            self.send_header("Content-Length", str(chunk_len))
            self.end_headers()
            self._stream_slice(media_path, start, chunk_len)
            return

        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "video/mp4")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(file_size))
        self.end_headers()
        self._stream_slice(media_path, 0, file_size)

    def _stream_slice(self, path: Path, start: int, remaining: int) -> None:
        with path.open("rb") as fh:
            fh.seek(start)
            while remaining > 0:
                buf = fh.read(min(65536, remaining))
                if not buf:
                    break
                self.wfile.write(buf)
                remaining -= len(buf)


def _proxy_http(
    base_url: str,
    token: str,
    path: str,
    *,
    method: str = "GET",
    body: dict[str, Any] | None = None,
) -> dict[str, Any]:
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    headers = {
        "X-Studio-Token": token,
        "X-Studio-Actor": "ai",
    }
    if data is not None:
        headers["Content-Type"] = "application/json; charset=utf-8"
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}{path}",
        data=data,
        headers=headers,
        method=method,
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=10) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return json.loads(exc.read().decode("utf-8"))


def run_mcp_stdio(registry: MinimalToolRegistry) -> int:
    engine_url = os.environ.get("SHORTS_STUDIO_ENGINE_URL", "").strip()
    engine_token = os.environ.get("SHORTS_STUDIO_TOKEN", "").strip()
    use_proxy = bool(engine_url and engine_token)

    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        req = json.loads(line)
        req_id = req.get("id")
        method = req.get("method", "")
        params = req.get("params") or {}

        if req_id is None:
            # JSON-RPC notification (e.g. notifications/initialized) -> no response
            continue

        if method == "initialize":
            result: dict[str, Any] = {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "shorts-studio-p002-spike", "version": "0.1.0"},
            }
            resp = {"jsonrpc": "2.0", "id": req_id, "result": result}
        elif method == "ping":
            resp = {"jsonrpc": "2.0", "id": req_id, "result": {}}
        elif method == "tools/list":
            if use_proxy:
                tools = _proxy_http(engine_url, engine_token, "/api/tools")["tools"]
            else:
                tools = registry.list_tools()
            resp = {"jsonrpc": "2.0", "id": req_id, "result": {"tools": tools}}
        elif method == "tools/call":
            tool_name = str(params.get("name", ""))
            tool_args = params.get("arguments") or {}
            if use_proxy:
                tool_res = _proxy_http(
                    engine_url,
                    engine_token,
                    f"/api/tools/{tool_name}",
                    method="POST",
                    body=tool_args,
                )
            else:
                _, tool_res = registry.call(tool_name, tool_args, actor="ai")
            resp = {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps(tool_res, ensure_ascii=False),
                        }
                    ],
                    "isError": bool(tool_res.get("isError", False)),
                },
            }
        else:
            resp = {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"Method not found: {method}"},
            }

        sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
        sys.stdout.flush()
    return 0


def run_http_serve(args: argparse.Namespace) -> int:
    token = args.token or secrets.token_hex(24)
    media_path = Path(args.media).resolve()
    preview_path = SPIKE_DIR / "preview.html"
    registry = MinimalToolRegistry(SpikeState())

    server = SpikeHTTPServer(
        ("127.0.0.1", args.port),
        token=token,
        registry=registry,
        media_path=media_path,
        preview_html_path=preview_path,
    )
    bound_port = int(server.server_address[1])
    ready_payload = {"status": "ready", "port": bound_port, "pid": os.getpid()}
    sys.stdout.write(json.dumps(ready_payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()

    try:
        server.serve_forever(poll_interval=0.1)
    finally:
        server.server_close()
    return 0


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")  # type: ignore[union-attr]

    parser = argparse.ArgumentParser(description="P0-02 Spike HTTP/Range/MCP Server")
    parser.add_argument("--mcp", action="store_true", help="Run as MCP JSON-RPC stdio server")
    sub = parser.add_subparsers(dest="command")

    serve_p = sub.add_parser("serve", help="Run local HTTP + Range server")
    serve_p.add_argument("--port", type=int, default=0)
    serve_p.add_argument("--token", type=str, default="")
    serve_p.add_argument("--media", type=str, default=str(DEFAULT_MEDIA))

    args = parser.parse_args(argv)
    if args.mcp:
        return run_mcp_stdio(MinimalToolRegistry(SpikeState()))
    if args.command == "serve":
        return run_http_serve(args)
    parser.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
