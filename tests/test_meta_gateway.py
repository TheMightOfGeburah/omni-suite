"""Tests for omni_suite.meta_gateway (5-tool stdio JSON-RPC 2.0 MCP multiplexer)."""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path

from omni_suite.meta_gateway import CORE_TOOLS, OmniMetaGateway

# Tiny self-contained downstream stdio JSON-RPC 2.0 MCP server used for live lazy-spawn testing.
_MOCK_DOWNSTREAM_SERVER = r"""
import json, sys

for raw in sys.stdin:
    line = raw.strip()
    if not line:
        continue
    msg = json.loads(line)
    mid = msg.get("id")
    method = msg.get("method", "")
    if method == "initialize":
        resp = {
            "jsonrpc": "2.0",
            "id": mid,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "mock-echo", "version": "1.0.0"},
            },
        }
    elif method == "notifications/initialized":
        continue
    elif method == "tools/list":
        resp = {
            "jsonrpc": "2.0",
            "id": mid,
            "result": {
                "tools": [
                    {
                        "name": "echo_ping",
                        "description": "Echo a message back from the mock downstream server",
                        "inputSchema": {
                            "type": "object",
                            "properties": {"text": {"type": "string"}},
                            "required": ["text"],
                        },
                    }
                ]
            },
        }
    elif method == "tools/call":
        params = msg.get("params") or {}
        args = params.get("arguments") or {}
        resp = {
            "jsonrpc": "2.0",
            "id": mid,
            "result": {
                "content": [
                    {"type": "text", "text": f"ECHO:{args.get('text', '')}"}
                ]
            },
        }
    else:
        resp = {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "not found"}}
    sys.stdout.write(json.dumps(resp) + "\n")
    sys.stdout.flush()
"""


def _write_registry(tmp_path: Path) -> Path:
    mock_script = tmp_path / "mock_mcp_server.py"
    mock_script.write_text(_MOCK_DOWNSTREAM_SERVER, encoding="utf-8")

    registry_path = tmp_path / "registry.json"
    registry = {
        "servers": {
            "mock-echo": {
                "command": sys.executable,
                "args": ["-u", str(mock_script)],
                "env": {},
                "tags": ["test", "echo"],
                "description": "Synthetic echo MCP server for gateway tests",
            }
        }
    }
    registry_path.write_text(json.dumps(registry, indent=2), encoding="utf-8")
    return registry_path


def test_gateway_exposes_exactly_five_core_tools(tmp_path: Path) -> None:
    registry_path = _write_registry(tmp_path)
    gw = OmniMetaGateway(registry_path=registry_path, mode="gateway")
    try:
        init_resp = gw.handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        assert init_resp is not None
        assert "result" in init_resp
        assert init_resp["result"]["serverInfo"]["name"] == "omni-gateway"

        notif_resp = gw.handle_request({"jsonrpc": "2.0", "method": "notifications/initialized"})
        assert notif_resp is None

        list_resp = gw.handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        assert list_resp is not None
        tools = list_resp["result"]["tools"]
        names = [t["name"] for t in tools]
        assert len(tools) == 5
        assert len(CORE_TOOLS) == 5
        assert names == [
            "omni_status",
            "omni_refresh",
            "omni_search_tools",
            "omni_describe_tool",
            "omni_call_tool",
        ]
    finally:
        gw.close()


def test_gateway_lazy_spawns_and_calls_downstream_server(tmp_path: Path) -> None:
    registry_path = _write_registry(tmp_path)
    gw = OmniMetaGateway(registry_path=registry_path, mode="gateway")
    try:
        # Before describe/call, omni_status reports server registered and not yet spawned
        status_resp = gw.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 10,
                "method": "tools/call",
                "params": {"name": "omni_status", "arguments": {}},
            }
        )
        assert status_resp is not None
        status_data = json.loads(status_resp["result"]["content"][0]["text"])
        assert status_data["mode"] == "gateway"
        assert "mock-echo" in status_data["configured_servers"]
        assert status_data["exposed_tool_count"] == 5

        # omni_describe_tool lazily spawns mock-echo and returns schema for echo_ping
        desc_resp = gw.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 11,
                "method": "tools/call",
                "params": {
                    "name": "omni_describe_tool",
                    "arguments": {"server": "mock-echo", "tool": "echo_ping"},
                },
            }
        )
        assert desc_resp is not None
        desc_data = json.loads(desc_resp["result"]["content"][0]["text"])
        assert desc_data["tool"]["name"] == "echo_ping"

        # omni_search_tools finds echo_ping
        search_resp = gw.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 12,
                "method": "tools/call",
                "params": {
                    "name": "omni_search_tools",
                    "arguments": {"query": "echo"},
                },
            }
        )
        assert search_resp is not None
        search_data = json.loads(search_resp["result"]["content"][0]["text"])
        assert search_data["ok"] is True
        matches = search_data.get("results") or search_data.get("matches") or []
        assert len(matches) >= 1

        # omni_call_tool executes echo_ping on the live child process
        call_resp = gw.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 13,
                "method": "tools/call",
                "params": {
                    "name": "omni_call_tool",
                    "arguments": {
                        "server": "mock-echo",
                        "tool": "echo_ping",
                        "arguments": {"text": "hello-omni"},
                    },
                },
            }
        )
        assert call_resp is not None
        call_text = call_resp["result"]["content"][0]["text"]
        assert "ECHO:hello-omni" in call_text

        # omni_refresh reloads registry cleanly
        refresh_resp = gw.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 14,
                "method": "tools/call",
                "params": {"name": "omni_refresh", "arguments": {}},
            }
        )
        assert refresh_resp is not None
    finally:
        gw.close()


def test_gateway_serve_stdio_roundtrip(tmp_path: Path) -> None:
    registry_path = _write_registry(tmp_path)
    gw = OmniMetaGateway(registry_path=registry_path, mode="gateway")
    requests = "\n".join(
        [
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}),
        ]
    ) + "\n"
    in_stream = io.BytesIO(requests.encode("utf-8"))
    out_stream = io.BytesIO()
    rc = gw.serve_stdio(in_stream=in_stream, out_stream=out_stream)
    assert rc == 0

    lines = [ln for ln in out_stream.getvalue().decode("utf-8").splitlines() if ln.strip()]
    assert len(lines) == 2
    r1, r2 = json.loads(lines[0]), json.loads(lines[1])
    assert r1["id"] == 1
    assert r2["id"] == 2
    assert len(r2["result"]["tools"]) == 5
