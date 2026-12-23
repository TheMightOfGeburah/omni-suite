"""Tests for omni_suite.commander, omni_suite.peer_bridge, and omni_suite.mcp_server v1.9.0."""

from __future__ import annotations

import io
import json
import struct
import sys
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Dict

import pytest

from omni_suite import commander, mcp_server, peer_bridge


def _build_synthetic_asar(path: Path, files: Dict[str, bytes]) -> Path:
    root_files: Dict[str, object] = {}
    payload_parts: list[bytes] = []
    offset = 0
    for rel_path, data in sorted(files.items()):
        parts = [p for p in rel_path.replace("\\", "/").split("/") if p]
        cursor = root_files
        for folder in parts[:-1]:
            node = cursor.setdefault(folder, {"files": {}})
            assert isinstance(node, dict)
            cursor = node["files"]  # type: ignore[assignment]
        cursor[parts[-1]] = {"size": len(data), "offset": str(offset)}
        payload_parts.append(data)
        offset += len(data)

    json_bytes = json.dumps({"files": root_files}, separators=(",", ":")).encode("utf-8")
    pad = (4 - (len(json_bytes) % 4)) % 4
    padded_json = json_bytes + (b"\x00" * pad)
    payload_size = 4 + len(padded_json)
    header_size = 4 + payload_size
    prefix = struct.pack("<IIII", 4, header_size, payload_size, len(json_bytes))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(prefix + padded_json + b"".join(payload_parts))
    return path


def test_commander_fs_exec_pty_jobs_code_intel_and_artifacts(
    tmp_path: Path, isolated_omni_env: Path
) -> None:
    ws = tmp_path / "cmd_ws"
    ws.mkdir()

    server = commander.OmniCommanderServer(workspace=ws, omni_home=isolated_omni_env)
    try:
        # 1. Filesystem CAS, read, range, list, stat, search, patch
        py_src = (
            "class Calculator:\n"
            "    def compute_sum(self, a: int, b: int) -> int:\n"
            "        return a + b\n\n"
            "def run_demo() -> int:\n"
            "    calc = Calculator()\n"
            "    return calc.compute_sum(2, 3)\n"
        )
        w1 = server.call_tool("fs_write_cas", {"path": "calc.py", "content": py_src})
        assert w1["ok"] is True
        sha1 = w1["sha256"]

        # CAS conflict fails cleanly
        w_bad = server.call_tool(
            "fs_write_cas",
            {"path": "calc.py", "content": "broken = True\n", "expected_sha256": "0" * 64},
        )
        assert w_bad["ok"] is False

        r_full = server.call_tool("fs_read", {"path": "calc.py"})
        assert r_full["ok"] is True
        assert r_full["sha256"] == sha1

        r_slice = server.call_tool("fs_read_range", {"path": "calc.py", "start_line": 1, "end_line": 3})
        assert r_slice["ok"] is True
        assert "class Calculator:" in r_slice["content"]
        assert "run_demo" not in r_slice["content"]

        listed = server.call_tool("fs_list", {"path": "."})
        assert listed["ok"] is True
        assert any(e["name"] == "calc.py" for e in listed["entries"])

        st = server.call_tool("fs_stat", {"path": "calc.py"})
        assert st["ok"] is True
        assert st["exists"] is True
        assert st["is_file"] is True
        assert st["sha256"] == sha1

        fs_q = server.call_tool("fs_search", {"path": ".", "query": "compute_sum"})
        assert fs_q["ok"] is True
        assert fs_q["count"] >= 2

        patched = server.call_tool(
            "fs_patch",
            {
                "path": "calc.py",
                "target": "return calc.compute_sum(2, 3)",
                "replacement": "return calc.compute_sum(10, 20)",
                "expected_sha256": sha1,
            },
        )
        assert patched["ok"] is True
        assert "compute_sum(10, 20)" in server.call_tool("fs_read", {"path": "calc.py"})["content"]

        # 2. exec_command
        ex = server.call_tool(
            "exec_command", {"command": f'"{sys.executable}" -c "print(\'EXEC_CMD_OK\')"'}
        )
        assert ex["exit_code"] == 0
        assert "EXEC_CMD_OK" in ex["stdout"]

        # 3. Stateful PtyManager lifecycle using deterministic Python echo loop
        echo_script = ws / "pty_echo.py"
        echo_script.write_text(
            "import sys\n"
            "print('PTY_READY', flush=True)\n"
            "for line in sys.stdin:\n"
            "    txt = line.strip()\n"
            "    if txt == 'QUIT':\n"
            "        print('PTY_BYE', flush=True)\n"
            "        break\n"
            "    print(f'ECHO:{txt}', flush=True)\n",
            encoding="utf-8",
        )
        started = server.pty.shell_start([sys.executable, "-u", str(echo_script)], session_id="pty-test-1")
        assert started["ok"] is True
        sid = started["session_id"]
        try:
            init_out = server.call_tool("shell_read", {"session_id": sid, "wait_ms": 1500})
            assert init_out["ok"] is True
            assert "PTY_READY" in init_out["output"]

            sent = server.call_tool("shell_send", {"session_id": sid, "data": "ping42", "wait_ms": 500})
            assert sent["ok"] is True

            out2 = server.call_tool("shell_read", {"session_id": sid, "wait_ms": 1500})
            assert out2["ok"] is True
            assert "ECHO:ping42" in out2["output"]

            pty_st = server.call_tool("shell_status", {"session_id": sid})
            assert pty_st["ok"] is True
            assert pty_st["running"] is True
        finally:
            stopped = server.call_tool("shell_stop", {"session_id": sid, "force": False})
            assert stopped["ok"] is True
            assert stopped["stopped"] is True

        # 4. Async JobManager lifecycle
        j_start = server.jobs.job_start(
            [sys.executable, "-c", "print('ASYNC_JOB_LINE_1'); print('ASYNC_JOB_DONE')"],
            label="unit-job",
        )
        assert j_start["ok"] is True
        jid = j_start["job_id"]

        deadline = time.monotonic() + 10.0
        j_stat = server.call_tool("job_status", {"job_id": jid})
        while j_stat.get("status") == "running" and time.monotonic() < deadline:
            time.sleep(0.05)
            j_stat = server.call_tool("job_status", {"job_id": jid})

        assert j_stat["ok"] is True
        assert j_stat["status"] == "completed"
        assert j_stat["exit_code"] == 0

        j_logs = server.call_tool("job_logs", {"job_id": jid})
        assert j_logs["ok"] is True
        assert "ASYNC_JOB_DONE" in j_logs["output"]

        j_rcpt = server.call_tool("job_receipt", {"job_id": jid})
        assert j_rcpt["ok"] is True
        assert j_rcpt["receipt"]["job_id"] == jid
        assert j_rcpt["receipt"]["status"] == "completed"

        # 5. CodeIntel (symbols, definition, references, search)
        syms = server.call_tool("code_symbols", {"path": "calc.py"})
        assert syms["ok"] is True
        sym_names = {s["name"] for s in syms["symbols"]}
        assert {"Calculator", "compute_sum", "run_demo"}.issubset(sym_names)

        defn = server.call_tool("code_definition", {"symbol": "compute_sum", "path": "."})
        assert defn["ok"] is True
        assert defn["count"] == 1
        assert defn["definitions"][0]["kind"] == "method"

        refs = server.call_tool("code_references", {"symbol": "compute_sum", "path": "."})
        assert refs["ok"] is True
        assert refs["count"] >= 2

        srch = server.call_tool("code_search", {"query": r"compute_\w+", "path": ".", "regex": True})
        assert srch["ok"] is True
        assert srch["count"] >= 2

        # 6. ArtifactTools (ZIP, .asar, CSV)
        zip_path = ws / "bundle.zip"
        with zipfile.ZipFile(zip_path, "w") as zf:
            zf.writestr("docs/readme.txt", "hello zip")
            zf.writestr("meta.json", '{"ok": true}')
        z_info = server.call_tool("artifact_inspect_archive", {"path": str(zip_path)})
        assert z_info["ok"] is True
        assert z_info["format"] == "zip"
        assert z_info["total_entries"] == 2

        asar_path = _build_synthetic_asar(ws / "pkg.asar", {"index.js": b"export default 1;\n"})
        a_info = server.call_tool("artifact_inspect_archive", {"path": str(asar_path)})
        assert a_info["ok"] is True
        assert a_info["format"] == "asar"
        assert a_info["total_entries"] == 1

        csv_path = ws / "metrics.csv"
        csv_path.write_text("name,score\nalpha,95\nbeta,88\n", encoding="utf-8")
        c_info = server.call_tool("artifact_read_csv", {"path": str(csv_path)})
        assert c_info["ok"] is True
        assert c_info["headers"] == ["name", "score"]
        assert c_info["total_rows"] == 2
        assert c_info["rows"][0] == {"name": "alpha", "score": "95"}
    finally:
        server.close()


def test_commander_stdio_24_tools_and_http_openapi_bearer_auth(
    tmp_path: Path, isolated_omni_env: Path
) -> None:
    ws = tmp_path / "cmd_http_ws"
    ws.mkdir()
    (ws / "mod.py").write_text("def alpha_fn():\n    return 1\n", encoding="utf-8")

    assert len(commander.TOOL_DEFINITIONS) == 24

    # 1. Stdio MCP handshake
    stdio_srv = commander.OmniCommanderServer(workspace=ws, omni_home=isolated_omni_env)
    requests = "\n".join(
        [
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}),
        ]
    ) + "\n"
    out_buf = io.BytesIO()
    rc = stdio_srv.serve_stdio(in_stream=io.BytesIO(requests.encode("utf-8")), out_stream=out_buf)
    assert rc == 0
    lines = [ln for ln in out_buf.getvalue().decode("utf-8").splitlines() if ln.strip()]
    assert len(lines) == 2
    r_init, r_list = json.loads(lines[0]), json.loads(lines[1])
    assert r_init["result"]["serverInfo"]["name"] == "omni-commander"
    assert len(r_list["result"]["tools"]) == 24

    # 2. Live ephemeral HTTP OpenAPI server with Bearer auth
    token = "DUMMY_BEARER_TEST_TOKEN_123"
    http_srv_obj = commander.OmniCommanderServer(workspace=ws, omni_home=isolated_omni_env)
    httpd = http_srv_obj.create_http_server(host="127.0.0.1", port=0, auth_token=token)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=5) as resp:
            assert resp.status == 200
            health = json.loads(resp.read().decode("utf-8"))
            assert health["ok"] is True
            assert health["tool_count"] == 24
            assert health["auth_enabled"] is True

        with urllib.request.urlopen(f"http://127.0.0.1:{port}/openapi.json", timeout=5) as resp:
            assert resp.status == 200
            spec = json.loads(resp.read().decode("utf-8"))
            assert spec["openapi"] == "3.1.0"
            call_paths = [p for p in spec["paths"] if p.startswith("/call/")]
            assert len(call_paths) == 24
            assert "/call/code_symbols" in spec["paths"]

        # Unauthenticated POST /call/code_symbols -> 401
        unauth_req = urllib.request.Request(
            f"http://127.0.0.1:{port}/call/code_symbols",
            data=json.dumps({"path": "mod.py"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(unauth_req, timeout=5)
        assert exc_info.value.code == 401

        # Authenticated POST /call/code_symbols -> 200
        auth_req = urllib.request.Request(
            f"http://127.0.0.1:{port}/call/code_symbols",
            data=json.dumps({"path": "mod.py"}).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {token}",
            },
            method="POST",
        )
        with urllib.request.urlopen(auth_req, timeout=5) as resp:
            assert resp.status == 200
            body = json.loads(resp.read().decode("utf-8"))
            assert body["ok"] is True
            assert any(s["name"] == "alpha_fn" for s in body["symbols"])
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=3)
        http_srv_obj.close()


def test_peer_bridge_detect_consult_sync_audit_and_stdio_4_tools(
    tmp_path: Path,
    isolated_omni_env: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    dummy_key = "DUMMY_BRIDGE_SECRET_VALUE_8899"
    monkeypatch.setenv("OPENAI_API_KEY", dummy_key)

    peers = peer_bridge.detect_peer_agents(env_path=isolated_omni_env / ".env")
    assert peers["ok"] is True
    assert peers["provider_count"] == 10
    assert dummy_key not in json.dumps(peers)

    # Dry-run API consultation creates redacted persisted receipt
    consult_api = peer_bridge.consult_peer(
        "api:openai",
        "Review diff for token safety",
        mode="review",
        dry_run=True,
        env_path=isolated_omni_env / ".env",
        omni_home=isolated_omni_env,
    )
    assert consult_api["ok"] is True
    assert consult_api["dry_run"] is True
    assert consult_api["route"] == "api"
    assert dummy_key not in json.dumps(consult_api)
    receipt_file = Path(consult_api["receipt_path"])
    assert receipt_file.is_file()
    assert dummy_key not in receipt_file.read_text(encoding="utf-8")

    # Dry-run CLI consultation injects OMNI_REVIEW_CHILD=1
    consult_cli = peer_bridge.consult_peer(
        "cli:codex",
        "Audit build steps",
        mode="debug",
        dry_run=True,
        omni_home=isolated_omni_env,
    )
    assert consult_cli["ok"] is True
    assert consult_cli["route"] == "cli"
    assert consult_cli["dispatch_plan"]["env_injected"] == {"OMNI_REVIEW_CHILD": "1"}

    # sync_agent_instructions: dry-run, live write, skip existing, and traversal rejection
    ws = tmp_path / "sync_ws"
    ws.mkdir()
    dry_sync = peer_bridge.sync_agent_instructions(ws, dry_run=True)
    assert dry_sync["ok"] is True
    assert dry_sync["written_count"] == 3
    assert not (ws / "AGENTS.md").exists()

    live_sync = peer_bridge.sync_agent_instructions(ws, dry_run=False)
    assert live_sync["ok"] is True
    assert live_sync["written_count"] == 3
    for fname in ("AGENTS.md", "CLAUDE.md", "GEMINI.md"):
        assert (ws / fname).is_file()

    skip_sync = peer_bridge.sync_agent_instructions(ws, overwrite=False, dry_run=False)
    assert skip_sync["ok"] is True
    assert skip_sync["skipped_count"] == 3

    escape_sync = peer_bridge.sync_agent_instructions(ws, targets=("../escape.md",))
    assert escape_sync["ok"] is False

    # audit_harnesses
    audit = peer_bridge.audit_harnesses(omni_home=isolated_omni_env, env_path=isolated_omni_env / ".env")
    assert audit["ok"] is True
    assert audit["version"] == "2.10.0"
    assert audit["bundled_skills_count"] == 49
    assert audit["catalog_entries_count"] == 46
    assert len(audit["native_mcp_servers"]) == 5
    assert dummy_key not in json.dumps(audit)

    # Stdio MCP handshake (4 tools)
    assert len(peer_bridge.TOOL_DEFINITIONS) == 4
    bridge_srv = peer_bridge.OmniBridgeServer(workspace=ws, omni_home=isolated_omni_env)
    requests = "\n".join(
        [
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}),
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {"name": "harness_audit", "arguments": {}},
                }
            ),
        ]
    ) + "\n"
    out_buf = io.BytesIO()
    assert bridge_srv.serve_stdio(in_stream=io.BytesIO(requests.encode("utf-8")), out_stream=out_buf) == 0
    lines = [ln for ln in out_buf.getvalue().decode("utf-8").splitlines() if ln.strip()]
    assert len(lines) == 3
    r_init, r_list, r_audit = [json.loads(ln) for ln in lines]
    assert r_init["result"]["serverInfo"]["name"] == "omni-bridge"
    assert len(r_list["result"]["tools"]) == 4
    assert json.loads(r_audit["result"]["content"][0]["text"])["ok"] is True

    # CLI smoke
    assert peer_bridge.main(["--list-tools", "--json"]) == 0
    cli_tools = json.loads(capsys.readouterr().out)
    assert cli_tools["count"] == 4


def test_omni_harness_v18_stdio_32_tools_and_expanded_calls(
    tmp_path: Path, isolated_omni_env: Path
) -> None:
    ws = tmp_path / "harness_v18_ws"
    ws.mkdir()
    server = mcp_server.OmniHarnessServer(workspace=str(ws), omni_home=str(isolated_omni_env))
    try:
        assert len(mcp_server.TOOL_DEFINITIONS) == 32

        # Stdio handshake check
        init_req = "\n".join(
            [
                json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
                json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}),
            ]
        ) + "\n"
        out_buf = io.BytesIO()
        assert server.serve_stdio(in_stream=io.BytesIO(init_req.encode("utf-8")), out_stream=out_buf) == 0
        out_lines = [json.loads(ln) for ln in out_buf.getvalue().decode("utf-8").splitlines() if ln.strip()]
        assert len(out_lines) == 2
        assert len(out_lines[1]["result"]["tools"]) == 32

        def _call(name: str, arguments: dict) -> dict:
            resp = server.handle_jsonrpc(
                {
                    "jsonrpc": "2.0",
                    "id": 99,
                    "method": "tools/call",
                    "params": {"name": name, "arguments": arguments},
                }
            )
            assert resp is not None
            return json.loads(resp["result"]["content"][0]["text"])

        # 1. omni_codex_apply_patch
        patch_res = _call(
            "omni_codex_apply_patch",
            {
                "patch_text": "*** Begin Patch\n*** Add File: hello.txt\n+world\n*** End Patch\n",
            },
        )
        assert patch_res["ok"] is True
        assert (ws / "hello.txt").read_text(encoding="utf-8") == "world\n"

        # 2. omni_browser_harness
        br_res = _call(
            "omni_browser_harness",
            {
                "action": "distill_dom",
                "params": {"html": "<title>T</title><script>x</script><button>Click</button>"},
            },
        )
        assert br_res["ok"] is True
        assert br_res["title"] == "T"
        assert br_res["interactive_element_count"] == 1

        # 3. omni_long_horizon_loop
        lh_res = _call(
            "omni_long_horizon_loop",
            {"action": "plan", "params": {"run_id": "mcp-lh-1", "objective": "Test MCP LH"}},
        )
        assert lh_res["ok"] is True
        assert lh_res["run_id"] == "mcp-lh-1"

        # 4. omni_rea_deconstruct
        rea_res = _call("omni_rea_deconstruct", {"action": "list_playbooks"})
        assert rea_res["ok"] is True
        assert rea_res["count"] >= 5

        # 5. omni_lcu_computer_use
        lcu_res = _call("omni_lcu_computer_use", {"action": "doctor"})
        assert lcu_res["ok"] is True
        assert lcu_res["engine"] == "omni_lcu_computer_use"

        # 6. omni_computer_sense_and_act
        sense_doc = _call("omni_computer_sense_and_act", {"action": "doctor"})
        assert sense_doc["ok"] is True
        sense_mouse = _call(
            "omni_computer_sense_and_act",
            {"action": "mouse", "params": {"action": "click", "x": 5, "y": 5}, "dry_run": True},
        )
        assert sense_mouse["ok"] is True
        assert sense_mouse["dry_run"] is True

        # 7. omni_pixelworld_peap
        peap_res = _call(
            "omni_pixelworld_peap",
            {"action": "plan", "params": {"run_id": "mcp-peap-1", "objective": "Polish UI"}},
        )
        assert peap_res["ok"] is True
        assert peap_res["run_id"] == "mcp-peap-1"

        # 8. omni_universal_bridge
        br_peers = _call("omni_universal_bridge", {"action": "peers"})
        assert br_peers["ok"] is True
        assert br_peers["provider_count"] == 10
        br_reg = _call("omni_universal_bridge", {"action": "portable_registry"})
        assert br_reg["ok"] is True
        assert br_reg["server_count"] == 5

        # 9. omni_skill_manage (list / create / verify)
        sk_list = _call("omni_skill_manage", {"action": "list"})
        assert sk_list["ok"] is True
        assert sk_list["count"] == 49

        custom_skills_dir = tmp_path / "custom_skills_dir"
        sk_create = _call(
            "omni_skill_manage",
            {
                "action": "create",
                "name": "my-custom-playbook",
                "description": "Custom test skill created via MCP",
                "body": "# Custom Playbook\nAlways test thoroughly.",
                "category": "custom",
                "target_dir": str(custom_skills_dir),
            },
        )
        assert sk_create["ok"] is True
        sk_verify = _call(
            "omni_skill_manage", {"action": "verify", "target_dir": str(custom_skills_dir)}
        )
        assert sk_verify["ok"] is True
        assert sk_verify["valid"] == 1

        # 10. omni_harness_audit
        aud_res = _call("omni_harness_audit", {})
        assert aud_res["ok"] is True
        assert aud_res["bundled_skills_count"] == 49
        assert aud_res["catalog_entries_count"] == 46

        # 11. omni_mode_model_control
        mmc_status = _call("omni_mode_model_control", {"action": "status"})
        assert mmc_status["ok"] is True
        assert mmc_status["providers"]["provider_count"] == 10
        mmc_profiles = _call("omni_mode_model_control", {"action": "profiles"})
        assert mmc_profiles["ok"] is True
        assert "full-parity" in mmc_profiles["profiles"]
        assert "desktop-cua" in mmc_profiles["profiles"]
    finally:
        server.close()
