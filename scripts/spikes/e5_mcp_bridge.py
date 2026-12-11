"""Spike E5: expose read-only project capabilities over MCP (stdio JSON-RPC), then call them.

Question: can the same validated functions the internal runtime uses be offered to an external
agent (Claude Code, Codex) without a second implementation and without any write or paid path?

`serve` implements the minimal MCP server surface (initialize, tools/list, tools/call; protocol
2025-06-18) over newline-delimited JSON-RPC on stdio. `main` starts it as a child process and acts as
the client. Tools are read-only previews: they never write the project and never call a provider.

Run: .venv/Scripts/python.exe -B scripts/spikes/e5_mcp_bridge.py [--output path]
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from gamingcreator.application.brief_sentence import parse_brief_sentence  # noqa: E402
from gamingcreator.application.timeline_commands import (  # noqa: E402
    EXAMPLES,
    CommandError,
    apply_timeline_command,
)

PROTOCOL = "2025-06-18"
CLIP = {
    "type": "object",
    "required": ["clipId", "startUs", "endUs", "speed", "transitionIn"],
    "properties": {
        "clipId": {"type": "string"}, "startUs": {"type": "integer"},
        "endUs": {"type": "integer"}, "speed": {"type": "object"},
        "transitionIn": {"type": "object"},
    },
}
TOOLS = [
    {
        "name": "timeline_command_preview",
        "description": "Preview a Chinese timeline command on given clip rows with the local rule "
        f"parser. Refuses instead of guessing. Examples: {EXAMPLES[:60]}…",
        "inputSchema": {"type": "object", "required": ["text", "clips", "fps"],
                        "properties": {"text": {"type": "string", "maxLength": 500},
                                       "clips": {"type": "array", "items": CLIP},
                                       "fps": {"type": "integer"}}},
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
    },
    {
        "name": "brief_parse",
        "description": "Parse one Chinese sentence into creation brief fields (local rules).",
        "inputSchema": {"type": "object", "required": ["text"],
                        "properties": {"text": {"type": "string", "maxLength": 500}}},
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
    },
]


def _call(name: str, args: dict[str, Any]) -> dict[str, Any]:
    try:
        if name == "timeline_command_preview":
            result = apply_timeline_command(args["text"], args["clips"], args["fps"])
        elif name == "brief_parse":
            result = parse_brief_sentence(args["text"])
        else:
            return {"isError": True, "content": [{"type": "text", "text": f"unknown tool {name}"}]}
    except (CommandError, ValueError, KeyError) as error:
        return {"isError": True, "content": [{"type": "text", "text": str(error)}]}
    return {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}],
            "structuredContent": result}


def serve() -> int:
    for line in sys.stdin:
        message = json.loads(line)
        method, ident = message.get("method"), message.get("id")
        if ident is None:  # notifications such as notifications/initialized
            continue
        if method == "initialize":
            result: dict[str, Any] = {
                "protocolVersion": PROTOCOL,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "gamingcreator-readonly", "version": "spike-e5"},
            }
        elif method == "tools/list":
            result = {"tools": TOOLS}
        elif method == "tools/call":
            result = _call(message["params"]["name"], message["params"].get("arguments", {}))
        else:
            reply = {"jsonrpc": "2.0", "id": ident,
                     "error": {"code": -32601, "message": f"method not found: {method}"}}
            sys.stdout.write(json.dumps(reply, ensure_ascii=False) + "\n")
            sys.stdout.flush()
            continue
        sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": ident, "result": result},
                                    ensure_ascii=False) + "\n")
        sys.stdout.flush()
    return 0


def _client() -> dict[str, Any]:
    child = subprocess.Popen(
        [sys.executable, "-B", __file__, "--serve"], stdin=subprocess.PIPE,
        stdout=subprocess.PIPE, text=True, encoding="utf-8",
    )
    assert child.stdin and child.stdout

    def rpc(ident: int | None, method: str, params: dict[str, Any] | None = None) -> Any:
        message: dict[str, Any] = {"jsonrpc": "2.0", "method": method, "params": params or {}}
        if ident is not None:
            message["id"] = ident
        child.stdin.write(json.dumps(message, ensure_ascii=False) + "\n")
        child.stdin.flush()
        return json.loads(child.stdout.readline()) if ident is not None else None

    clips = [{"clipId": f"c{i}", "startUs": i * 10_000_000, "endUs": i * 10_000_000 + 2_000_000,
              "speed": {"numerator": 1, "denominator": 1},
              "transitionIn": {"type": "cut", "frames": 0}} for i in range(5)]
    init = rpc(1, "initialize", {"protocolVersion": PROTOCOL, "capabilities": {},
                                 "clientInfo": {"name": "spike-client", "version": "0"}})
    rpc(None, "notifications/initialized")
    listed = rpc(2, "tools/list")
    edit = rpc(3, "tools/call", {"name": "timeline_command_preview",
                                 "arguments": {"text": "删掉第5个镜头", "clips": clips, "fps": 30}})
    refused = rpc(4, "tools/call", {"name": "timeline_command_preview",
                                    "arguments": {"text": "直接发布到B站", "clips": clips, "fps": 30}})
    brief = rpc(5, "tools/call", {"name": "brief_parse",
                                  "arguments": {"text": "给新手做个60秒B站攻略"}})
    unknown = rpc(6, "resources/list")
    child.stdin.close()
    child.wait(timeout=10)
    order = [row["clipId"] for row in edit["result"]["structuredContent"]["clips"]]
    checks = {
        "handshake": init["result"]["protocolVersion"] == PROTOCOL,
        "two_readonly_tools": [t["name"] for t in listed["result"]["tools"]]
        == ["timeline_command_preview", "brief_parse"]
        and all(t["annotations"]["readOnlyHint"] for t in listed["result"]["tools"]),
        "same_parser_result": order == ["c0", "c1", "c2", "c3"],
        "refusal_is_tool_error": refused["result"].get("isError") is True,
        "brief_fields": brief["result"]["structuredContent"]["fields"].get("platform") == "bilibili",
        "unknown_method_error": unknown.get("error", {}).get("code") == -32601,
        "clean_exit": child.returncode == 0,
    }
    return {"spike": "e5-mcp-bridge", "protocol": PROTOCOL, "checks": checks,
            "allPassed": all(checks.values()),
            "briefSample": brief["result"]["structuredContent"]}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--serve", action="store_true")
    parser.add_argument("--output")
    args = parser.parse_args()
    if args.serve:
        return serve()
    result = _client()
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        Path(args.output).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if result["allPassed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
