"""Thin MCP JSON-RPC 2.0 stdio adapter over ToolRegistry (HTTP proxy or standalone)."""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

from shorts_studio import __version__
from shorts_studio.core.commands import PreconditionError
from shorts_studio.core.project import ProjectContext, ProjectStore
from shorts_studio.core.tool_registry import CreateProjectInput, ToolRegistry, build_core_registry
from shorts_studio.stages.tools import register_tools as register_stage_tools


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
    # Bypass HTTP_PROXY/HTTPS_PROXY env vars for 127.0.0.1 loopback proxy calls
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return {
                "isError": True,
                "error_code": f"HTTP_{exc.code}",
                "message": raw or str(exc),
                "data": None,
            }


def run_mcp_stdio(
    *,
    registry: ToolRegistry | None = None,
    extra_registrars: list[Callable[[ToolRegistry], None]] | None = None,
) -> int:
    """Run MCP stdio server (proxies to running HTTP server if env vars are configured)."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")  # type: ignore[union-attr]

    engine_url = os.environ.get("SHORTS_STUDIO_ENGINE_URL", "").strip()
    engine_token = os.environ.get("SHORTS_STUDIO_TOKEN", "").strip()
    use_proxy = bool(engine_url and engine_token)

    standalone_ctx: ProjectContext | None = None
    active_registry = registry
    if not use_proxy and active_registry is None:
        store = ProjectStore()
        proj_dir_env = os.environ.get("SHORTS_STUDIO_PROJECT_DIR", "").strip()
        if proj_dir_env and Path(proj_dir_env).is_dir():
            standalone_ctx = store.open_project(Path(proj_dir_env))

        def _open_standalone(p: Path) -> ProjectContext:
            nonlocal standalone_ctx
            new_ctx = store.open_project(p)
            if standalone_ctx is not None and standalone_ctx.project_dir != new_ctx.project_dir:
                standalone_ctx.close()
            standalone_ctx = new_ctx
            return new_ctx

        def _create_standalone(args: CreateProjectInput) -> ProjectContext:
            nonlocal standalone_ctx
            new_ctx = store.create_project(
                master_path=args.master_path,
                script_docx_path=args.script_docx_path,
                title=args.title,
                project_dir=args.project_dir,
            )
            if standalone_ctx is not None:
                standalone_ctx.close()
            standalone_ctx = new_ctx
            return new_ctx

        class _StandaloneRuntimeProxy:
            def current_project(self) -> ProjectContext:
                if standalone_ctx is None:
                    raise PreconditionError("尚未開啟專案，請先建立或開啟專案")
                return standalone_ctx

        runtime_proxy = _StandaloneRuntimeProxy()
        registrars: list[Callable[[ToolRegistry], None]] = [
            lambda reg: register_stage_tools(reg, runtime_proxy)
        ]
        if extra_registrars:
            registrars.extend(extra_registrars)

        active_registry = build_core_registry(
            store=store,
            current_project_getter=lambda: standalone_ctx,
            project_opener=_open_standalone,
            project_creator=_create_standalone,
            extra_registrars=registrars,
        )

    try:
        for raw_line in sys.stdin:
            line = raw_line.strip()
            if not line:
                continue
            try:
                req = json.loads(line)
            except json.JSONDecodeError:
                continue

            req_id = req.get("id")
            method = req.get("method", "")
            params = req.get("params") or {}

            if req_id is None:
                continue

            if method == "initialize":
                resp: dict[str, Any] = {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "protocolVersion": "2024-11-05",
                        "capabilities": {"tools": {"listChanged": False}},
                        "serverInfo": {"name": "shorts-studio-mcp", "version": __version__},
                    },
                }
            elif method == "ping":
                resp = {"jsonrpc": "2.0", "id": req_id, "result": {}}
            elif method == "tools/list":
                if use_proxy:
                    tools = _proxy_http(engine_url, engine_token, "/api/tools")["tools"]
                else:
                    assert active_registry is not None
                    tools = active_registry.list_tools()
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
                    assert active_registry is not None
                    _, tool_res = active_registry.call(tool_name, tool_args, actor="ai")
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
    finally:
        if standalone_ctx is not None:
            standalone_ctx.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(run_mcp_stdio())
