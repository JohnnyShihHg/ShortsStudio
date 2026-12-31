"""Headless mock CLI script exercising MCP stdio -> HTTP proxy parity."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]

    parser = argparse.ArgumentParser(description="Mock CLI calling MCP stdio")
    parser.add_argument("--server-script", required=True)
    parser.add_argument("--line-id", default="L2")
    parser.add_argument("--text", default="Mock CLI 更新測試")
    args = parser.parse_args()

    proc = subprocess.Popen(
        [sys.executable, args.server_script, "--mcp"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        env=os.environ.copy(),
    )
    assert proc.stdin is not None and proc.stdout is not None

    def send(msg: dict[str, object], expect_reply: bool = True) -> dict[str, object] | None:
        assert proc.stdin is not None and proc.stdout is not None
        proc.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
        proc.stdin.flush()
        if not expect_reply:
            return None
        reply = proc.stdout.readline().strip()
        return json.loads(reply)

    send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"capabilities": {}}})
    send({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}}, False)
    tools_resp = send({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
    call_resp = send(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "set_narration_line",
                "arguments": {"line_id": args.line_id, "text": args.text},
            },
        }
    )
    proc.stdin.close()
    rc = proc.wait(timeout=5)
    if rc != 0:
        sys.stderr.write(proc.stderr.read() if proc.stderr else "")
        return rc

    assert call_resp is not None and tools_resp is not None
    result_obj = call_resp["result"]  # type: ignore[index]
    mcp_payload = json.loads(result_obj["content"][0]["text"])  # type: ignore[index]
    out = {
        "tool_count": len(tools_resp["result"]["tools"]),  # type: ignore[index]
        "mcp_result": mcp_payload,
    }
    sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
