"""Portable stdio JSON-RPC 2.0 MCP server and stdlib ``http.server`` OpenAPI/REST server
(``omni-harness``) exposing 14 focused agent-engineering tools.
"""

from __future__ import annotations

import argparse
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, BinaryIO, Dict, List, Optional, Sequence
from urllib.parse import urlparse

from . import __version__
from .context_guard import OmniContextGuard, OmniDialectTranslator
from .harness_engine import OmniHarnessEngine, detect_local_harnesses
from .token_reducer import OPTIMIZER_MODES, run_token_optimizer
from .token_telemetry import get_summary as get_telemetry_summary

PROTOCOL_VERSION = "2024-11-05"

TOOL_DEFINITIONS: List[Dict[str, Any]] = [
    {
        "name": "omni_execute_command",
        "description": "Execute a shell command synchronously with lossless auto-compression for verbose/ANSI output.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "command": {"type": "string"},
                "cwd": {"type": "string"},
                "timeout": {"type": "integer", "default": 60},
                "compress_output": {"type": "boolean", "default": True},
                "max_lines": {"type": "integer", "default": 120},
                "label": {"type": "string", "default": ""},
            },
            "required": ["command"],
        },
    },
    {
        "name": "omni_read_file",
        "description": "Read a text file with line slicing and SHA-256 digest for compare-and-swap (CAS) edits.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "start_line": {"type": "integer"},
                "end_line": {"type": "integer"},
            },
            "required": ["path"],
        },
    },
    {
        "name": "omni_write_file",
        "description": "Atomically write a file with optional SHA-256 compare-and-swap (CAS) verification.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "content": {"type": "string"},
                "expected_sha256": {"type": "string"},
            },
            "required": ["path", "content"],
        },
    },
    {
        "name": "omni_patch_file",
        "description": "Atomically replace exact text inside a file with optional SHA-256 CAS check.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "target": {"type": "string"},
                "replacement": {"type": "string"},
                "expected_sha256": {"type": "string"},
                "replace_all": {"type": "boolean", "default": False},
            },
            "required": ["path", "target", "replacement"],
        },
    },
    {
        "name": "omni_search_symbols",
        "description": "Search Python AST and structural code symbols across the active workspace.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "default": ""},
                "root": {"type": "string"},
                "limit": {"type": "integer", "default": 50},
            },
        },
    },
    {
        "name": "omni_token_optimizer",
        "description": f"Unified 16-mode token optimizer & MCP profile controller ({', '.join(OPTIMIZER_MODES)}).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "mode": {"type": "string", "enum": list(OPTIMIZER_MODES)},
                "arguments": {"type": "object", "default": {}},
            },
            "required": ["mode"],
        },
    },
    {
        "name": "omni_memory_recall",
        "description": "Search persistent Markdown/JSONL memory entries by query and/or tags.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "default": ""},
                "tags": {"type": "array", "items": {"type": "string"}},
                "limit": {"type": "integer", "default": 20},
            },
        },
    },
    {
        "name": "omni_memory_remember",
        "description": "Save a durable memory entry to $OMNI_HOME/memory/.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "key": {"type": "string"},
                "content": {"type": "string"},
                "tags": {"type": "array", "items": {"type": "string"}},
                "source": {"type": "string", "default": "agent"},
            },
            "required": ["key", "content"],
        },
    },
    {
        "name": "omni_todo_write",
        "description": "List, replace, append, or clear persistent TODO items.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["list", "replace", "append", "clear"], "default": "list"},
                "todos": {"type": "array", "items": {"type": "object"}},
            },
        },
    },
    {
        "name": "omni_skill_search",
        "description": "Search local Markdown skills under $OMNI_HOME/skills/.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "default": ""},
                "limit": {"type": "integer", "default": 20},
            },
        },
    },
    {
        "name": "omni_skill_read",
        "description": "Read a specific local skill document by name.",
        "inputSchema": {
            "type": "object",
            "properties": {"name": {"type": "string"}},
            "required": ["name"],
        },
    },
    {
        "name": "omni_context_guard",
        "description": "Estimate context tokens, perform tool-pair-safe trimming, or translate OpenAI <-> Anthropic messages.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["estimate", "trim", "openai_to_anthropic", "anthropic_to_openai"],
                    "default": "estimate",
                },
                "messages": {"type": "array", "items": {"type": "object"}},
                "system": {"type": "string"},
                "max_tokens": {"type": "integer", "default": 128000},
                "keep_recent": {"type": "integer", "default": 4},
            },
            "required": ["messages"],
        },
    },
    {
        "name": "omni_local_harnesses",
        "description": "Detect installed local AI CLI harnesses and developer runtimes cross-platform.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "omni_system_status",
        "description": "Return harness version, workspace, OMNI_HOME, tool count, and telemetry summary.",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


class OmniHarnessServer:
    """In-process dispatcher powering both stdio MCP and HTTP OpenAPI transports."""

    def __init__(self, workspace: Optional[str] = None, omni_home: Optional[str] = None) -> None:
        self.engine = OmniHarnessEngine(workspace=workspace, omni_home=omni_home)
        self.guard = OmniContextGuard()

    def call_tool(self, name: str, arguments: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        args = dict(arguments or {})

        if name == "omni_execute_command":
            return self.engine.execute_command_sync(
                str(args.get("command", "")),
                cwd=args.get("cwd"),
                timeout=int(args.get("timeout", 60)),
                compress_output=bool(args.get("compress_output", True)),
                max_lines=int(args.get("max_lines", 120)),
                label=str(args.get("label", "")),
            )
        if name == "omni_read_file":
            return self.engine.read_file(
                str(args.get("path", "")),
                start_line=args.get("start_line"),
                end_line=args.get("end_line"),
            )
        if name == "omni_write_file":
            return self.engine.write_file(
                str(args.get("path", "")),
                str(args.get("content", "")),
                expected_sha256=args.get("expected_sha256"),
            )
        if name == "omni_patch_file":
            return self.engine.patch_file(
                str(args.get("path", "")),
                str(args.get("target", "")),
                str(args.get("replacement", "")),
                expected_sha256=args.get("expected_sha256"),
                replace_all=bool(args.get("replace_all", False)),
            )
        if name == "omni_search_symbols":
            return self.engine.search_symbols(
                str(args.get("query", "")),
                root=args.get("root"),
                limit=int(args.get("limit", 50)),
            )
        if name == "omni_token_optimizer":
            mode = str(args.get("mode", ""))
            sub_args = args.get("arguments")
            if not isinstance(sub_args, dict):
                sub_args = {k: v for k, v in args.items() if k != "mode"}
            return run_token_optimizer(self.engine, mode, sub_args)
        if name == "omni_memory_recall":
            return self.engine.memory_recall(
                str(args.get("query", "")),
                tags=args.get("tags"),
                limit=int(args.get("limit", 20)),
            )
        if name == "omni_memory_remember":
            return self.engine.memory_remember(
                str(args.get("key", "")),
                str(args.get("content", "")),
                tags=args.get("tags"),
                source=str(args.get("source", "agent")),
            )
        if name == "omni_todo_write":
            return self.engine.todo_write(
                todos=args.get("todos"),
                action=str(args.get("action", "list")),
            )
        if name == "omni_skill_search":
            return self.engine.skill_search(str(args.get("query", "")), limit=int(args.get("limit", 20)))
        if name == "omni_skill_read":
            return self.engine.skill_read(str(args.get("name", "")))
        if name == "omni_context_guard":
            action = str(args.get("action", "estimate")).lower()
            messages = args.get("messages") or []
            max_tok = int(args.get("max_tokens", 128_000))
            if action == "estimate":
                return {"ok": True, **self.guard.estimate_messages(messages, max_tokens=max_tok)}
            if action == "trim":
                trimmed, stats = self.guard.trim_messages(
                    messages, max_tokens=max_tok, keep_recent=int(args.get("keep_recent", 4))
                )
                return {"ok": True, "messages": trimmed, "stats": stats}
            if action == "openai_to_anthropic":
                return {"ok": True, **OmniDialectTranslator.openai_to_anthropic(messages)}
            if action == "anthropic_to_openai":
                return {
                    "ok": True,
                    "messages": OmniDialectTranslator.anthropic_to_openai(messages, system=args.get("system")),
                }
            return {"ok": False, "error": f"Unknown context_guard action '{action}'"}
        if name == "omni_local_harnesses":
            return detect_local_harnesses()
        if name == "omni_system_status":
            return {
                "ok": True,
                "version": __version__,
                "workspace": str(self.engine.workspace),
                "omni_home": str(self.engine.omni_home),
                "tool_count": len(TOOL_DEFINITIONS),
                "telemetry": get_telemetry_summary(recent_limit=5, include_mcp_profile=False),
            }

        return {"ok": False, "error": f"Unknown tool '{name}'"}

    def handle_jsonrpc(self, message: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        req_id = message.get("id")
        method = str(message.get("method", ""))
        params = message.get("params") if isinstance(message.get("params"), dict) else {}

        if method.startswith("notifications/") or (req_id is None and method == "initialized"):
            return None

        try:
            if method == "initialize":
                result: Dict[str, Any] = {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "omni-harness", "version": __version__},
                }
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": TOOL_DEFINITIONS}
            elif method == "resources/list":
                result = {"resources": []}
            elif method == "prompts/list":
                result = {"prompts": []}
            elif method == "tools/call":
                tname = str(params.get("name", ""))
                targs = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
                payload = self.call_tool(tname, targs)
                result = {
                    "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}],
                    "isError": not bool(payload.get("ok", True)),
                }
            else:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"Method not found: {method}"},
                }
            return {"jsonrpc": "2.0", "id": req_id, "result": result}
        except Exception as exc:
            return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32000, "message": str(exc)}}

    def build_openapi_spec(self) -> Dict[str, Any]:
        paths: Dict[str, Any] = {
            "/health": {
                "get": {
                    "summary": "Health check",
                    "responses": {"200": {"description": "Server healthy"}},
                }
            },
            "/api/v1/tools": {
                "get": {
                    "summary": "List available harness tools",
                    "responses": {"200": {"description": "Tool catalog"}},
                }
            },
        }
        for tool in TOOL_DEFINITIONS:
            paths[f"/api/v1/tools/{tool['name']}"] = {
                "post": {
                    "summary": tool["description"],
                    "operationId": tool["name"],
                    "requestBody": {
                        "required": False,
                        "content": {"application/json": {"schema": tool["inputSchema"]}},
                    },
                    "responses": {"200": {"description": "Tool execution result"}},
                }
            }
        return {
            "openapi": "3.1.0",
            "info": {"title": "Omni Suite Harness API", "version": __version__},
            "paths": paths,
        }

    def serve_stdio(
        self,
        in_stream: Optional[BinaryIO] = None,
        out_stream: Optional[BinaryIO] = None,
    ) -> int:
        reader = in_stream or sys.stdin.buffer
        writer = out_stream or sys.stdout.buffer
        while True:
            line = reader.readline()
            if not line:
                break
            stripped = line.strip()
            if not stripped:
                continue
            use_cl = False
            if stripped.lower().startswith(b"content-length:"):
                use_cl = True
                length = int(stripped.split(b":", 1)[1].strip())
                while True:
                    hdr = reader.readline()
                    if not hdr or hdr in (b"\r\n", b"\n"):
                        break
                raw_body = reader.read(length)
            else:
                raw_body = stripped
            try:
                msg = json.loads(raw_body.decode("utf-8", errors="replace"))
            except json.JSONDecodeError:
                err = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
                self._emit(writer, err, use_cl)
                continue
            if not isinstance(msg, dict):
                continue
            resp = self.handle_jsonrpc(msg)
            if resp is not None:
                self._emit(writer, resp, use_cl)
        return 0

    @staticmethod
    def _emit(writer: BinaryIO, payload: Dict[str, Any], use_cl: bool) -> None:
        encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        if use_cl:
            writer.write(f"Content-Length: {len(encoded)}\r\n\r\n".encode("ascii") + encoded)
        else:
            writer.write(encoded + b"\n")
        writer.flush()

    def create_http_server(self, host: str = "127.0.0.1", port: int = 8765) -> ThreadingHTTPServer:
        parent = self

        class _Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                return

            def _send_json(self, code: int, payload: Dict[str, Any]) -> None:
                body = json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                parsed = urlparse(self.path)
                if parsed.path == "/health":
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "status": "healthy",
                            "version": __version__,
                            "tool_count": len(TOOL_DEFINITIONS),
                            "workspace": str(parent.engine.workspace),
                        },
                    )
                elif parsed.path == "/openapi.json":
                    self._send_json(200, parent.build_openapi_spec())
                elif parsed.path == "/api/v1/tools":
                    self._send_json(200, {"ok": True, "tools": TOOL_DEFINITIONS})
                else:
                    self._send_json(404, {"ok": False, "error": "Not found"})

            def do_POST(self) -> None:
                parsed = urlparse(self.path)
                prefix = "/api/v1/tools/"
                if not parsed.path.startswith(prefix):
                    self._send_json(404, {"ok": False, "error": "Not found"})
                    return
                tool_name = parsed.path[len(prefix) :].strip("/")
                length = int(self.headers.get("Content-Length", "0") or "0")
                raw = self.rfile.read(length) if length > 0 else b"{}"
                try:
                    body = json.loads(raw.decode("utf-8", errors="replace")) if raw.strip() else {}
                except json.JSONDecodeError:
                    self._send_json(400, {"ok": False, "error": "Invalid JSON request body"})
                    return
                if not isinstance(body, dict):
                    self._send_json(400, {"ok": False, "error": "Request body must be a JSON object"})
                    return
                known = {t["name"] for t in TOOL_DEFINITIONS}
                if tool_name not in known:
                    self._send_json(404, {"ok": False, "error": f"Unknown tool '{tool_name}'"})
                    return
                result = parent.call_tool(tool_name, body)
                self._send_json(200, result)

        return ThreadingHTTPServer((host, int(port)), _Handler)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="omni-harness", description="Omni Suite MCP & HTTP OpenAPI Harness Server")
    parser.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--workspace", default=None)
    args = parser.parse_args(argv)

    server = OmniHarnessServer(workspace=args.workspace)
    if args.transport == "stdio":
        return server.serve_stdio()

    httpd = server.create_http_server(host=args.host, port=args.port)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


__all__ = ["PROTOCOL_VERSION", "TOOL_DEFINITIONS", "OmniHarnessServer", "main"]

if __name__ == "__main__":
    raise SystemExit(main())
