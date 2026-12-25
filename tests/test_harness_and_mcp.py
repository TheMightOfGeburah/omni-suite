"""Tests for omni_suite.harness_engine and omni_suite.mcp_server (stdio MCP + HTTP OpenAPI)."""

from __future__ import annotations

import json
import sys
import threading
import urllib.request
from pathlib import Path

from omni_suite.harness_engine import OmniHarnessEngine, detect_local_harnesses
from omni_suite.mcp_server import TOOL_DEFINITIONS, OmniHarnessServer


def test_harness_engine_cas_files_symbols_memory_todos_and_skills(
    tmp_path: Path, isolated_omni_env: Path
) -> None:
    engine = OmniHarnessEngine(workspace=tmp_path, omni_home=isolated_omni_env)

    # Write + read + CAS conflict + patch
    w = engine.write_file("sample.py", "def greet(name: str) -> str:\n    return f'hi {name}'\n")
    assert w["ok"] is True
    sha1 = w["sha256"]

    r = engine.read_file("sample.py")
    assert r["sha256"] == sha1
    assert "def greet" in r["content"]

    bad_cas = engine.write_file("sample.py", "x = 1\n", expected_sha256="0" * 64)
    assert bad_cas["ok"] is False

    patched = engine.patch_file(
        "sample.py",
        target="return f'hi {name}'",
        replacement="return f'hello {name}'",
        expected_sha256=sha1,
    )
    assert patched["ok"] is True
    assert "hello" in engine.read_file("sample.py")["content"]

    # Symbol search
    syms = engine.search_symbols("greet", root=tmp_path)
    assert syms["ok"] is True
    assert len(syms["results"]) >= 1
    assert any(s["name"] == "greet" for s in syms["results"])

    # Persistent memory remember/recall
    mem_w = engine.memory_remember("deploy-rule", "Always run audit before push", tags=["release"])
    assert mem_w["ok"] is True
    mem_r = engine.memory_recall("audit", tags=["release"])
    assert mem_r["count"] >= 1

    # Persistent todos
    todos_out = engine.todo_write(
        [{"id": "t1", "title": "Run pytest", "status": "done"}], action="replace"
    )
    assert todos_out["ok"] is True
    assert len(todos_out["todos"]) == 1

    # On-demand skills under $OMNI_HOME/skills
    skill_dir = isolated_omni_env / "skills" / "demo-skill"
    skill_dir.mkdir(parents=True, exist_ok=True)
    (skill_dir / "SKILL.md").write_text("# Demo Skill\nRun checks safely.\n", encoding="utf-8")

    s_search = engine.skill_search("demo")
    assert s_search["count"] >= 1
    s_read = engine.skill_read("demo-skill")
    assert s_read["ok"] is True
    assert "Demo Skill" in s_read["content"]

    # Command execution (short passthrough + verbose compression)
    short_cmd = engine.execute_command_sync([sys.executable, "-c", "print('SHORT_OK')"])
    assert short_cmd["exit_code"] == 0
    assert "SHORT_OK" in short_cmd["stdout"]

    noisy_cmd = engine.execute_command_sync(
        [sys.executable, "-c", "for i in range(250): print(f'repeated warning line {i % 2}')"],
        max_lines=30,
        label="noisy_test",
    )
    assert noisy_cmd["exit_code"] == 0
    assert noisy_cmd["compressed"] is True
    assert Path(noisy_cmd["raw_log_path"]).exists()

    # Local harnesses detector
    inv = detect_local_harnesses()
    assert "harnesses" in inv
    assert isinstance(inv["harnesses"], dict)


def test_mcp_server_stdio_jsonrpc_and_http_openapi(
    tmp_path: Path, isolated_omni_env: Path
) -> None:
    server = OmniHarnessServer(workspace=str(tmp_path), omni_home=str(isolated_omni_env))

    assert len(TOOL_DEFINITIONS) == 32

    init_resp = server.handle_jsonrpc(
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}
    )
    assert init_resp is not None
    assert "result" in init_resp

    list_resp = server.handle_jsonrpc(
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}
    )
    assert list_resp is not None
    assert len(list_resp["result"]["tools"]) == 32

    call_resp = server.handle_jsonrpc(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "omni_system_status", "arguments": {}},
        }
    )
    assert call_resp is not None
    status_payload = json.loads(call_resp["result"]["content"][0]["text"])
    assert status_payload["version"] == "2.11.2"
    assert status_payload["tool_count"] == 32

    # Verify omni_token_optimizer exposes all 16 modes within the 32-tool harness
    opt_def = next(t for t in TOOL_DEFINITIONS if t["name"] == "omni_token_optimizer")
    opt_modes = opt_def["inputSchema"]["properties"]["mode"]["enum"]
    assert len(opt_modes) == 16
    assert "compress_cli_delta" in opt_modes
    assert "profile_probe" in opt_modes

    # Dispatch compress_cli_delta through MCP JSON-RPC
    delta_resp = server.handle_jsonrpc(
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {
                "name": "omni_token_optimizer",
                "arguments": {
                    "mode": "compress_cli_delta",
                    "arguments": {
                        "current_text": "line a\nline b\nline c\n" * 10,
                        "previous_text": "line a\nline b\nline c\n" * 10,
                    },
                },
            },
        }
    )
    assert delta_resp is not None
    delta_payload = json.loads(delta_resp["result"]["content"][0]["text"])
    assert delta_payload["ok"] is True
    assert delta_payload["identical"] is True

    # Dispatch profile_probe through MCP JSON-RPC against an isolated empty config
    empty_cfg = tmp_path / "empty_mcp.json"
    empty_cfg.write_text(json.dumps({"mcpServers": {}}), encoding="utf-8")
    probe_resp = server.handle_jsonrpc(
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {
                "name": "omni_token_optimizer",
                "arguments": {
                    "mode": "profile_probe",
                    "arguments": {"config_path": str(empty_cfg), "timeout_s": 3.0},
                },
            },
        }
    )
    assert probe_resp is not None
    probe_payload = json.loads(probe_resp["result"]["content"][0]["text"])
    assert probe_payload["ok"] is True
    assert probe_payload["probed_count"] == 0

    # Spin up HTTP server on ephemeral port 0 and test /health, /openapi.json, and POST tool call
    httpd = server.create_http_server(host="127.0.0.1", port=0)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=5) as resp:
            assert resp.status == 200
            health = json.loads(resp.read().decode("utf-8"))
            assert health["status"] in ("ok", "healthy")

        with urllib.request.urlopen(f"http://127.0.0.1:{port}/openapi.json", timeout=5) as resp:
            assert resp.status == 200
            spec = json.loads(resp.read().decode("utf-8"))
            assert "paths" in spec
            assert "/api/v1/tools/omni_system_status" in spec["paths"]

        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/v1/tools/omni_system_status",
            data=b"{}",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            assert resp.status == 200
            body = json.loads(resp.read().decode("utf-8"))
            assert body["ok"] is True
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=3)
        server.close()
