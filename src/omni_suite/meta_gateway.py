"""Standalone, cross-platform stdio JSON-RPC 2.0 MCP multiplexing gateway (``omni-gateway``).

Aggregates any number of configured stdio MCP servers behind 5 lazy core meta-tools:
  - ``omni_status``
  - ``omni_refresh``
  - ``omni_search_tools``
  - ``omni_describe_tool``
  - ``omni_call_tool``

Reads ``OMNI_REGISTRY`` (default ``$OMNI_HOME/registry.json``) and honors
``OMNI_ORCHESTRATOR_MODE=gateway|delta|full`` (default ``gateway``).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, BinaryIO, Dict, List, Optional, Sequence, Union

from . import __version__, configure_utf8_stdio, get_omni_home

PROTOCOL_VERSION = "2024-11-05"

CORE_TOOLS: List[Dict[str, Any]] = [
    {
        "name": "omni_status",
        "description": "Report gateway mode, configured downstream MCP servers, running child processes, and cached tool counts.",
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
    {
        "name": "omni_refresh",
        "description": "Reload the MCP registry and optionally refresh live tool schemas from a specific server or all enabled servers.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "server": {
                    "type": "string",
                    "description": "Optional specific downstream server name to probe.",
                },
                "probe_live": {
                    "type": "boolean",
                    "description": "If true, lazy-spawn matching server(s) to refresh live tools/list.",
                    "default": False,
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "omni_search_tools",
        "description": "Search available downstream MCP tools by keyword across cached and loaded server catalogs.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search keywords (empty lists top tools).", "default": ""},
                "server": {"type": "string", "description": "Optional server filter."},
                "limit": {"type": "integer", "description": "Max results to return.", "default": 15},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "omni_describe_tool",
        "description": "Return the full inputSchema and description for a downstream MCP server tool.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "server": {"type": "string", "description": "Downstream server name."},
                "tool": {"type": "string", "description": "Tool name on that server."},
            },
            "required": ["server", "tool"],
            "additionalProperties": False,
        },
    },
    {
        "name": "omni_call_tool",
        "description": "Lazy-spawn a configured downstream stdio MCP server on demand and execute a tool call.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "server": {"type": "string", "description": "Downstream server name."},
                "tool": {"type": "string", "description": "Tool name on that server."},
                "arguments": {
                    "type": "object",
                    "description": "JSON arguments object forwarded to the downstream tool.",
                    "default": {},
                },
            },
            "required": ["server", "tool"],
            "additionalProperties": False,
        },
    },
]


class _StdioMCPChild:
    """Lazy-spawned stdio JSON-RPC 2.0 MCP child process client."""

    def __init__(self, name: str, spec: Dict[str, Any]) -> None:
        self.name = name
        self.spec = spec
        self._proc: Optional[subprocess.Popen[bytes]] = None
        self._lock = threading.RLock()
        self._next_id = 1
        self._initialized = False

    @property
    def is_running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def _start(self) -> None:
        if self.is_running:
            return
        cmd = self.spec.get("command")
        if not cmd:
            raise RuntimeError(f"Server '{self.name}' has no 'command' configured")
        args = [str(a) for a in (self.spec.get("args") or [])]
        argv = [str(cmd), *args]
        env = os.environ.copy()
        extra_env = self.spec.get("env")
        if isinstance(extra_env, dict):
            for k, v in extra_env.items():
                env[str(k)] = str(v)
        cwd = self.spec.get("cwd") or None

        self._proc = subprocess.Popen(
            argv,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=cwd,
            env=env,
        )
        self._initialized = False

    def _write_message(self, payload: Dict[str, Any]) -> None:
        assert self._proc is not None and self._proc.stdin is not None
        raw = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
        self._proc.stdin.write(raw)
        self._proc.stdin.flush()

    def _read_message(self) -> Dict[str, Any]:
        assert self._proc is not None and self._proc.stdout is not None
        stdout = self._proc.stdout
        while True:
            line = stdout.readline()
            if not line:
                err_tail = ""
                if self._proc.stderr is not None and self._proc.poll() is not None:
                    try:
                        err_tail = self._proc.stderr.read().decode("utf-8", errors="replace")[-300:]
                    except Exception:
                        pass
                raise RuntimeError(f"Child server '{self.name}' closed stdout unexpectedly. {err_tail}".strip())
            stripped = line.strip()
            if not stripped:
                continue
            if stripped.lower().startswith(b"content-length:"):
                length = int(stripped.split(b":", 1)[1].strip())
                # Consume headers until blank line
                while True:
                    hdr = stdout.readline()
                    if not hdr or hdr in (b"\r\n", b"\n"):
                        break
                body = stdout.read(length)
                return json.loads(body.decode("utf-8", errors="replace"))
            try:
                return json.loads(stripped.decode("utf-8", errors="replace"))
            except json.JSONDecodeError:
                continue

    def request(self, method: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        with self._lock:
            self._start()
            if not self._initialized and method != "initialize":
                self._do_initialize()
            req_id = self._next_id
            self._next_id += 1
            payload: Dict[str, Any] = {"jsonrpc": "2.0", "id": req_id, "method": method}
            if params is not None:
                payload["params"] = params
            self._write_message(payload)
            while True:
                msg = self._read_message()
                if msg.get("id") == req_id:
                    if "error" in msg and msg["error"] is not None:
                        err = msg["error"]
                        raise RuntimeError(f"Downstream error from '{self.name}': {err}")
                    return msg.get("result") or {}

    def _do_initialize(self) -> None:
        req_id = self._next_id
        self._next_id += 1
        self._write_message(
            {
                "jsonrpc": "2.0",
                "id": req_id,
                "method": "initialize",
                "params": {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {"name": "omni-gateway", "version": __version__},
                },
            }
        )
        while True:
            msg = self._read_message()
            if msg.get("id") == req_id:
                break
        self._write_message({"jsonrpc": "2.0", "method": "notifications/initialized"})
        self._initialized = True

    def list_tools(self) -> List[Dict[str, Any]]:
        res = self.request("tools/list", {})
        tools = res.get("tools", [])
        return tools if isinstance(tools, list) else []

    def call_tool(self, tool: str, arguments: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return self.request("tools/call", {"name": tool, "arguments": arguments or {}})

    def close(self) -> None:
        with self._lock:
            proc = self._proc
            self._proc = None
            self._initialized = False
            if proc is not None and proc.poll() is None:
                try:
                    proc.terminate()
                    proc.wait(timeout=3)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass


class OmniMetaGateway:
    """In-process and stdio JSON-RPC 2.0 MCP gateway multiplexing downstream servers."""

    def __init__(
        self,
        registry_path: Optional[Union[str, Path]] = None,
        mode: Optional[str] = None,
    ) -> None:
        env_reg = os.environ.get("OMNI_REGISTRY", "").strip()
        if registry_path is not None:
            self.registry_path = Path(registry_path).expanduser()
        elif env_reg:
            self.registry_path = Path(env_reg).expanduser()
        else:
            self.registry_path = get_omni_home() / "registry.json"

        raw_mode = (mode or os.environ.get("OMNI_ORCHESTRATOR_MODE", "")).strip().lower()
        if not raw_mode:
            raw_mode = "gateway" if os.environ.get("OMNI_META_COMPACT", "1").strip() != "0" else "delta"
        if raw_mode not in ("gateway", "delta", "full"):
            raw_mode = "gateway"
        self.mode = raw_mode

        self._servers: Dict[str, Dict[str, Any]] = {}
        self._children: Dict[str, _StdioMCPChild] = {}
        self._tool_catalog: Dict[str, List[Dict[str, Any]]] = {}
        self.load_registry()

    def load_registry(self) -> Dict[str, Dict[str, Any]]:
        """Load configured downstream servers from ``registry.json``."""
        self._servers = {}
        if not self.registry_path.is_file():
            return self._servers
        try:
            data = json.loads(self.registry_path.read_text(encoding="utf-8", errors="replace"))
        except Exception:
            return self._servers
        if not isinstance(data, dict):
            return self._servers

        raw_servers = data.get("servers") or data.get("mcpServers") or {}
        if isinstance(raw_servers, dict):
            for name, spec in raw_servers.items():
                if not isinstance(spec, dict):
                    continue
                if bool(spec.get("disabled", False)):
                    continue
                self._servers[str(name)] = spec
                # Pre-populate static tool hints if provided in registry
                if isinstance(spec.get("tools"), list):
                    self._tool_catalog[str(name)] = list(spec["tools"])
        return self._servers

    def _get_child(self, server: str) -> _StdioMCPChild:
        if server not in self._servers:
            raise KeyError(f"Unknown or disabled server '{server}'")
        child = self._children.get(server)
        if child is None:
            child = _StdioMCPChild(server, self._servers[server])
            self._children[server] = child
        return child

    def _ensure_server_tools(self, server: str, *, force_refresh: bool = False) -> List[Dict[str, Any]]:
        if not force_refresh and server in self._tool_catalog:
            return self._tool_catalog[server]
        child = self._get_child(server)
        tools = child.list_tools()
        self._tool_catalog[server] = tools
        return tools

    def _list_exposed_tools(self) -> List[Dict[str, Any]]:
        tools = list(CORE_TOOLS)
        if self.mode in ("delta", "full"):
            for srv_name, srv_tools in sorted(self._tool_catalog.items()):
                for tool in srv_tools:
                    tname = str(tool.get("name", ""))
                    if not tname:
                        continue
                    alias = f"{srv_name}__{tname}"
                    tools.append(
                        {
                            "name": alias,
                            "description": f"[{srv_name}] {tool.get('description', '')}".strip(),
                            "inputSchema": tool.get("inputSchema") or {"type": "object", "properties": {}},
                        }
                    )
        return tools

    def _execute_meta_tool(self, name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        if name == "omni_status":
            running = sorted(k for k, ch in self._children.items() if ch.is_running)
            cached_counts = {k: len(v) for k, v in sorted(self._tool_catalog.items())}
            return {
                "ok": True,
                "version": __version__,
                "mode": self.mode,
                "registry_path": str(self.registry_path),
                "registry_exists": self.registry_path.is_file(),
                "configured_servers": sorted(self._servers.keys()),
                "running_children": running,
                "cached_tool_counts": cached_counts,
                "exposed_tool_count": len(self._list_exposed_tools()),
            }

        if name == "omni_refresh":
            self.load_registry()
            target = str(arguments.get("server", "")).strip()
            probe = bool(arguments.get("probe_live", False))
            refreshed: Dict[str, int] = {}
            errors: Dict[str, str] = {}
            if probe:
                targets = [target] if target else sorted(self._servers.keys())
                for srv in targets:
                    try:
                        tools = self._ensure_server_tools(srv, force_refresh=True)
                        refreshed[srv] = len(tools)
                    except Exception as exc:
                        errors[srv] = str(exc)
            return {
                "ok": True,
                "configured_servers": sorted(self._servers.keys()),
                "refreshed": refreshed,
                "errors": errors,
            }

        if name == "omni_search_tools":
            query = str(arguments.get("query", "")).strip().lower()
            server_filter = str(arguments.get("server", "")).strip()
            limit = max(1, int(arguments.get("limit", 15)))
            tokens = [t for t in re.split(r"\s+", query) if t]

            # If filtering to a specific configured server not yet cached, probe it lazily
            if server_filter and server_filter in self._servers and server_filter not in self._tool_catalog:
                try:
                    self._ensure_server_tools(server_filter)
                except Exception:
                    pass

            hits: List[Dict[str, Any]] = []
            for srv, tool_list in sorted(self._tool_catalog.items()):
                if server_filter and srv != server_filter:
                    continue
                for tool in tool_list:
                    tname = str(tool.get("name", ""))
                    desc = str(tool.get("description", ""))
                    haystack = f"{srv} {tname} {desc}".lower()
                    if tokens and not all(tok in haystack for tok in tokens):
                        continue
                    score = sum(3 if tok in tname.lower() else 1 for tok in tokens) if tokens else 1
                    hits.append({"server": srv, "tool": tname, "description": desc[:240], "score": score})

            hits.sort(key=lambda x: (-x["score"], x["server"], x["tool"]))
            return {"ok": True, "query": query, "total_matches": len(hits), "results": hits[:limit]}

        if name == "omni_describe_tool":
            server = str(arguments.get("server", "")).strip()
            tool_name = str(arguments.get("tool", "")).strip()
            if not server or not tool_name:
                return {"ok": False, "error": "Both 'server' and 'tool' are required"}
            tools = self._ensure_server_tools(server)
            for item in tools:
                if str(item.get("name", "")) == tool_name:
                    return {"ok": True, "server": server, "tool": item}
            return {"ok": False, "error": f"Tool '{tool_name}' not found on server '{server}'"}

        if name == "omni_call_tool":
            server = str(arguments.get("server", "")).strip()
            tool_name = str(arguments.get("tool", "")).strip()
            tool_args = arguments.get("arguments")
            if not isinstance(tool_args, dict):
                tool_args = {}
            if not server or not tool_name:
                return {"ok": False, "error": "Both 'server' and 'tool' are required"}
            child = self._get_child(server)
            downstream_res = child.call_tool(tool_name, tool_args)
            return {"ok": True, "server": server, "tool": tool_name, "result": downstream_res}

        # Handle aliased tools in delta/full mode
        if "__" in name:
            srv, tname = name.split("__", 1)
            if srv in self._servers:
                child = self._get_child(srv)
                return {"ok": True, "server": srv, "tool": tname, "result": child.call_tool(tname, arguments)}

        raise KeyError(f"Unknown tool '{name}'")

    def handle_request(self, message: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Process one JSON-RPC 2.0 message and return a response dict (or None for notifications)."""
        req_id = message.get("id")
        method = str(message.get("method", ""))
        params = message.get("params") if isinstance(message.get("params"), dict) else {}

        # Notifications have no id -> no response emitted
        if method.startswith("notifications/") or (req_id is None and method == "initialized"):
            return None

        try:
            if method == "initialize":
                result: Dict[str, Any] = {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "omni-gateway", "version": __version__},
                }
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": self._list_exposed_tools()}
            elif method == "resources/list":
                result = {"resources": []}
            elif method == "prompts/list":
                result = {"prompts": []}
            elif method == "tools/call":
                p_dict: Dict[str, Any] = params if isinstance(params, dict) else {}
                tool_name = str(p_dict.get("name", ""))
                _raw_targs = p_dict.get("arguments")
                tool_args: Dict[str, Any] = _raw_targs if isinstance(_raw_targs, dict) else {}
                payload = self._execute_meta_tool(tool_name, tool_args)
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
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32000, "message": str(exc)},
            }

    def close(self) -> None:
        for child in list(self._children.values()):
            child.close()
        self._children.clear()

    def serve_stdio(
        self,
        in_stream: Optional[BinaryIO] = None,
        out_stream: Optional[BinaryIO] = None,
    ) -> int:
        """Run the JSON-RPC 2.0 stdio transport loop supporting both newline JSON and Content-Length framing."""
        reader = in_stream or sys.stdin.buffer
        writer = out_stream or sys.stdout.buffer
        try:
            while True:
                line = reader.readline()
                if not line:
                    break
                stripped = line.strip()
                if not stripped:
                    continue

                use_content_length = False
                if stripped.lower().startswith(b"content-length:"):
                    use_content_length = True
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
                    err = {
                        "jsonrpc": "2.0",
                        "id": None,
                        "error": {"code": -32700, "message": "Parse error"},
                    }
                    self._emit_stdio(writer, err, use_content_length)
                    continue

                if not isinstance(msg, dict):
                    continue
                response = self.handle_request(msg)
                if response is not None:
                    self._emit_stdio(writer, response, use_content_length)
        finally:
            self.close()
        return 0

    @staticmethod
    def _emit_stdio(writer: BinaryIO, payload: Dict[str, Any], use_content_length: bool) -> None:
        encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        if use_content_length:
            header = f"Content-Length: {len(encoded)}\r\n\r\n".encode("ascii")
            writer.write(header + encoded)
        else:
            writer.write(encoded + b"\n")
        writer.flush()


def main(argv: Optional[Sequence[str]] = None) -> int:
    configure_utf8_stdio()
    parser = argparse.ArgumentParser(prog="omni-gateway", description="Omni Suite stdio JSON-RPC 2.0 MCP gateway")
    parser.add_argument("--registry", default=None, help="Path to registry.json (default: $OMNI_HOME/registry.json)")
    parser.add_argument("--mode", choices=["gateway", "delta", "full"], default=None, help="Exposure mode")
    args = parser.parse_args(argv)

    gw = OmniMetaGateway(registry_path=args.registry, mode=args.mode)
    return gw.serve_stdio()


__all__ = ["PROTOCOL_VERSION", "CORE_TOOLS", "OmniMetaGateway", "main"]

if __name__ == "__main__":
    raise SystemExit(main())
