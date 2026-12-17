"""Comprehensive tests for Omni Suite v2.0.0:
1. Unified 'Options for Absolutely Everything' configuration engine (`omni_suite.config` / `omni-config` / `omni-wire config`).
2. Universal Auto-Handoff Engine (`omni_suite.auto_handoff` / `omni-handoff auto-continue`):
   - Mocked local Antigravity `ConversationService/CreateConversation` + `GetConversation` + `UpdateConversation` (archive_old).
   - Per-conversation idempotency lock (zero duplicate spawns!).
   - Global cooldown guard.
   - Chain-depth cap (`max_chain_depth`) clean degradation to `file_only`.
   - HTTP error graceful fallback to `clipboard_and_file` / `file_only`.
   - Non-loopback host rejection defense-in-depth.
   - Multi-surface continuation modes (`antigravity`, `claude-code`, `codex`, `gemini-cli`, `cursor`, `opencode`).
   - Secret redaction in transcript extraction.
   - Strict Antigravity `PreInvocation` protojson integration with automatic continuation.
3. 32-tool `omni-harness` MCP dispatch (`omni_session_handoff` + `omni_surface_wire` config actions).
4. `omni-doctor` v2.0.0 fields & optional PySide6 Tab 7 (`7. Omni Options & Auto-Handoff`).
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, Dict, List

import pytest

from omni_suite import auto_handoff, config, doctor, guard, gui, handoff, mcp_server, wire


class _MockConversationServer:
    """In-process mock of Antigravity local Connect HTTP+JSON ConversationService."""

    def __init__(self, *, fail_create: bool = False, parent_tags: List[str] | None = None) -> None:
        self.calls: List[Dict[str, Any]] = []
        self.fail_create = fail_create
        self.parent_tags = list(parent_tags or [])
        self._counter = 0
        self._httpd: HTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.address: str = ""

    def __enter__(self) -> "_MockConversationServer":
        parent = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args: Any) -> None:
                pass

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length).decode("utf-8", errors="replace") if length > 0 else "{}"
                body = json.loads(raw) if raw.strip() else {}
                csrf = self.headers.get("x-antigravity-csrf-token", "")
                proto = self.headers.get("Connect-Protocol-Version", "")
                parent.calls.append(
                    {
                        "path": self.path,
                        "csrf": csrf,
                        "proto": proto,
                        "body": body,
                    }
                )
                if self.path.endswith("/GetConversation"):
                    resp = {
                        "id": body.get("conversationId", "parent-1"),
                        "metadata": {"tags": parent.parent_tags, "projectId": "proj-demo"},
                        "annotations": {"tags": []},
                    }
                    self._send(200, resp)
                    return
                if self.path.endswith("/UpdateConversation"):
                    self._send(200, {"id": body.get("conversationId"), "annotations": body.get("annotations", {})})
                    return
                if self.path.endswith("/CreateConversation"):
                    if parent.fail_create:
                        self._send(503, {"error": "simulated_ls_unavailable"})
                        return
                    parent._counter += 1
                    new_id = f"conv-spawned-{parent._counter:04d}"
                    self._send(
                        200,
                        {
                            "conversation": {
                                "id": new_id,
                                "metadata": {
                                    "projectId": body.get("projectId", ""),
                                    "tags": body.get("tags", []),
                                },
                                "state": {
                                    "summary": body.get("title", "Auto-Handoff"),
                                    "runState": "RUN_STATE_RUNNING",
                                },
                            }
                        },
                    )
                    return
                self._send(404, {"error": "unknown method"})

            def _send(self, code: int, data: Dict[str, Any]) -> None:
                blob = json.dumps(data).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(blob)))
                self.end_headers()
                self.wfile.write(blob)

        self._httpd = HTTPServer(("127.0.0.1", 0), Handler)
        host, port = self._httpd.server_address[:2]
        self.address = f"{host}:{port}"
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
        if self._thread is not None:
            self._thread.join(timeout=3)


def test_config_schema_presets_env_validation_and_roundtrip(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    schema = config.get_config_schema()
    assert schema["ok"] is True
    assert schema["categories_count"] == 18
    assert schema["options_count"] >= 55
    assert schema["presets_count"] == 6

    cfg_path = tmp_path / "custom_config.json"

    # Defaults load cleanly even when file doesn't exist yet
    loaded = config.load_config(config_path=cfg_path, include_sources=True)
    assert loaded["file_exists"] is False
    assert loaded["config"]["auto_handoff"]["enabled"] is True
    assert loaded["config"]["auto_handoff"]["mode"] == "auto_spawn"
    assert loaded["config"]["auto_handoff"]["handoff_tokens"] == 180_000
    assert loaded["sources"]["auto_handoff.mode"] == "default"

    # Set individual options with coercion + provenance tracking
    res_set = config.set_option("auto_handoff.cooldown_sec", "450", config_path=cfg_path)
    assert res_set["ok"] is True
    assert res_set["value"] == 450
    assert cfg_path.is_file()

    got = config.get_option("auto_handoff.cooldown_sec", config_path=cfg_path)
    assert got["value"] == 450
    assert got["source"] == "file"

    # Env override takes precedence over file
    monkeypatch.setenv("OMNI_HANDOFF_COOLDOWN_SEC", "600")
    got_env = config.get_option("auto_handoff.cooldown_sec", config_path=cfg_path)
    assert got_env["value"] == 600
    assert got_env["source"] == "env:OMNI_HANDOFF_COOLDOWN_SEC"
    monkeypatch.delenv("OMNI_HANDOFF_COOLDOWN_SEC")

    # Surface override validation
    ov_res = config.set_option(
        "auto_handoff.per_surface_overrides",
        json.dumps({"claude-code": {"mode": "clipboard_and_file", "handoff_tokens": 160000}}),
        config_path=cfg_path,
    )
    assert ov_res["ok"] is True
    eff_cc = config.resolve_surface_handoff_options("claude-code", config_path=cfg_path)
    assert eff_cc["mode"] == "clipboard_and_file"
    assert eff_cc["handoff_tokens"] == 160_000
    eff_agy = config.resolve_surface_handoff_options("antigravity", config_path=cfg_path)
    assert eff_agy["mode"] == "auto_spawn"

    # Cross-field validation rejects warn_tokens > handoff_tokens
    with pytest.raises(ValueError, match="cannot exceed"):
        config.set_option("auto_handoff.warn_tokens", 190_000, config_path=cfg_path)

    # Unknown key rejected
    with pytest.raises(ValueError, match="Unknown"):
        config.set_option("auto_handoff.nonexistent_flag", True, config_path=cfg_path)

    # All 6 presets apply and validate cleanly
    for pname in config.CONFIG_PRESETS:
        pr = config.apply_preset(pname, config_path=cfg_path)
        assert pr["ok"] is True
        assert pr["preset"] == pname
        val_check = config.validate_config(pr["config"])
        assert val_check["valid"] is True

    # Export -> Reset -> Import roundtrip
    config.apply_preset("quota-saver", config_path=cfg_path)
    export_file = tmp_path / "exported_omni_cfg.json"
    exp = config.export_config(export_file, config_path=cfg_path)
    assert exp["ok"] is True
    assert export_file.is_file()

    config.reset_config(config_path=cfg_path)
    assert config.get_option("auto_handoff.handoff_tokens", config_path=cfg_path)["value"] == 180_000

    imp = config.import_config(export_file, config_path=cfg_path)
    assert imp["ok"] is True
    assert config.get_option("auto_handoff.handoff_tokens", config_path=cfg_path)["value"] == 120_000

    # CLI delegation via `omni-wire config ...`
    assert wire.main(["config", "get", "auto_handoff.handoff_tokens", "--config-path", str(cfg_path), "--json"]) == 0
    cli_got = json.loads(capsys.readouterr().out)
    assert cli_got["ok"] is True
    assert cli_got["value"] == 120_000


def test_auto_handoff_antigravity_spawn_locks_cooldown_depth_and_fallback(
    tmp_path: Path,
    isolated_omni_env: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    transcript = tmp_path / "transcript.jsonl"
    fake_secret = "AI" + "zaSyDemoSecretTokenValue1234567890ABCD"
    transcript.write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "step_index": 10,
                        "source": "USER_EXPLICIT",
                        "type": "USER_INPUT",
                        "content": f"Refactor src/omni_suite/wire.py without leaking {fake_secret}",
                    }
                ),
                json.dumps(
                    {
                        "step_index": 11,
                        "model": "gemini-4-neon-high",
                        "input_tokens": 5_000,
                        "cache_read_tokens": 182_000,
                    }
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    # 1. Verify transcript extraction redacts secrets cleanly
    tx = auto_handoff.extract_transcript_context(transcript)
    assert tx["active_tokens"] == 187_000
    assert tx["model"] == "gemini-4-neon-high"
    assert fake_secret not in tx["last_user_request"]
    assert "src/omni_suite/wire.py" in tx["recent_files"]

    # Configure archive_old=True & short cooldown for testing
    config.set_option("auto_handoff.archive_old", True, omni_home=isolated_omni_env)
    config.set_option("auto_handoff.cooldown_sec", 300, omni_home=isolated_omni_env)
    config.set_option("auto_handoff.max_chain_depth", 3, omni_home=isolated_omni_env)

    with _MockConversationServer(parent_tags=["release-prep", "omni-handoff-depth:1"]) as srv:
        monkeypatch.setenv("ANTIGRAVITY_LS_ADDRESS", srv.address)
        monkeypatch.setenv("ANTIGRAVITY_CSRF_TOKEN", "csrf-demo-token-123")
        monkeypatch.setenv("ANTIGRAVITY_PROJECT_ID", "proj-demo")

        # 2. First auto-handoff spawns via CreateConversation & archives parent
        res1 = auto_handoff.execute_auto_handoff(
            surface="antigravity",
            conversation_id="conv-parent-001",
            transcript_path=transcript,
            omni_home=isolated_omni_env,
        )
        assert res1["ok"] is True
        assert res1["status"] == "spawned"
        assert res1["spawned"] is True
        assert res1["new_conversation_id"] == "conv-spawned-0001"
        assert res1["conversation_link"] == "conversation://conv-spawned-0001"
        assert res1["chain_depth"] == 2
        assert res1["archived_old"] is True
        assert Path(res1["handoff_path"]).is_file()
        assert fake_secret not in Path(res1["handoff_path"]).read_text(encoding="utf-8")

        # Verify CreateConversation payload carried headers, projectId, inherited tags, depth tag
        create_call = next(c for c in srv.calls if c["path"].endswith("/CreateConversation"))
        assert create_call["csrf"] == "csrf-demo-token-123"
        assert create_call["proto"] == "1"
        assert create_call["body"]["projectId"] == "proj-demo"
        assert "release-prep" in create_call["body"]["tags"]
        assert "omni-handoff-depth:2" in create_call["body"]["tags"]
        assert create_call["body"]["model"] == "gemini-4-neon-high"

        # 3. Second call for SAME conversation hits per-conversation idempotency lock (zero duplicate spawn!)
        res2 = auto_handoff.execute_auto_handoff(
            surface="antigravity",
            conversation_id="conv-parent-001",
            transcript_path=transcript,
            omni_home=isolated_omni_env,
        )
        assert res2["ok"] is True
        assert res2["status"] == "skipped_already_handed_off"
        assert res2["spawned"] is False
        assert res2["conversation_link"] == "conversation://conv-spawned-0001"

        # 4. Different conversation immediately hits global cooldown guard
        res_cool = auto_handoff.execute_auto_handoff(
            surface="antigravity",
            conversation_id="conv-parent-002",
            transcript_path=transcript,
            omni_home=isolated_omni_env,
        )
        assert res_cool["ok"] is True
        assert res_cool["status"] == "skipped_cooldown"
        assert res_cool["spawned"] is False
        assert res_cool["retry_after_sec"] >= 1

        # 5. Chain-depth cap (depth 3 -> next_depth 4 > max_chain_depth 3) degrades safely to file_only
        auto_handoff.clear_handoff_lock(reset_cooldown=True, omni_home=isolated_omni_env)
        res_depth = auto_handoff.execute_auto_handoff(
            surface="antigravity",
            conversation_id="conv-deep-003",
            transcript_path=transcript,
            chain_depth=3,
            omni_home=isolated_omni_env,
        )
        assert res_depth["ok"] is True
        assert res_depth["status"] == "degraded_max_chain_depth"
        assert res_depth["spawned"] is False
        assert Path(res_depth["handoff_path"]).is_file()

    # 6. HTTP failure gracefully falls back to file_only/clipboard_and_file without crashing
    auto_handoff.clear_handoff_lock(clear_all=True, reset_cooldown=True, omni_home=isolated_omni_env)
    with _MockConversationServer(fail_create=True) as failing_srv:
        monkeypatch.setenv("ANTIGRAVITY_LS_ADDRESS", failing_srv.address)
        monkeypatch.setenv("ANTIGRAVITY_CSRF_TOKEN", "csrf-demo-token-123")
        res_fb = auto_handoff.execute_auto_handoff(
            surface="antigravity",
            conversation_id="conv-fail-004",
            transcript_path=transcript,
            omni_home=isolated_omni_env,
        )
        assert res_fb["ok"] is True
        assert res_fb["spawned"] is False
        assert res_fb["status"] in ("fallback_file_only", "fallback_clipboard_and_file")
        assert "HTTP 503" in str(res_fb["fallback_reason"])
        assert Path(res_fb["handoff_path"]).is_file()

    # 7. Non-loopback LS host rejected
    with pytest.raises(ValueError, match="non-loopback"):
        auto_handoff.call_antigravity_service(
            "CreateConversation",
            {},
            ls_address="https://evil.example.com:443",
            csrf_token="tok",
        )


def test_pre_invocation_hook_auto_spawns_and_returns_strict_protojson(
    tmp_path: Path,
    isolated_omni_env: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    art_dir = tmp_path / "artifacts" / "conv-hook-auto"
    art_dir.mkdir(parents=True)
    transcript = tmp_path / "hook_tx.jsonl"
    transcript.write_text(
        json.dumps({"turn": 1, "model": "flash", "usage": {"input_tokens": 5_000, "cache_read_tokens": 185_000}}) + "\n",
        encoding="utf-8",
    )

    with _MockConversationServer() as srv:
        monkeypatch.setenv("ANTIGRAVITY_LS_ADDRESS", srv.address)
        monkeypatch.setenv("ANTIGRAVITY_CSRF_TOKEN", "csrf-hook-999")
        monkeypatch.setenv("ANTIGRAVITY_PROJECT_ID", "proj-hook")

        payload = {
            "invocationNum": 0,
            "conversationId": "conv-hook-auto",
            "transcriptPath": str(transcript),
            "artifactDirectoryPath": str(art_dir),
        }
        proto = guard.format_antigravity_protojson("PreInvocation", payload)
        assert set(proto.keys()) == {"injectSteps"}
        msg = proto["injectSteps"][0]["systemMessage"]["systemMessage"]
        assert "190,000" in msg
        assert "conversation://conv-spawned-0001" in msg

        # Next bucket (260K) still emits reminder with existing link, but NEVER spawns a 2nd conversation!
        transcript.write_text(
            json.dumps({"turn": 2, "model": "flash", "usage": {"input_tokens": 260_000}}) + "\n",
            encoding="utf-8",
        )
        proto2 = guard.format_antigravity_protojson("PreInvocation", payload)
        assert set(proto2.keys()) == {"injectSteps"}
        msg2 = proto2["injectSteps"][0]["systemMessage"]["systemMessage"]
        assert "260,000" in msg2
        assert "conversation://conv-spawned-0001" in msg2
        create_calls = [c for c in srv.calls if c["path"].endswith("/CreateConversation")]
        assert len(create_calls) == 1


@pytest.mark.parametrize("surface", ["claude-code", "codex", "gemini-cli", "cursor", "opencode"])
def test_multi_surface_auto_handoff_dry_run_and_modes(
    isolated_omni_env: Path,
    surface: str,
) -> None:
    res = auto_handoff.execute_auto_handoff(
        surface=surface,
        conversation_id=f"sess-{surface}",
        goal=f"Continue {surface} work",
        next_step="Run verification",
        active_tokens=185_000,
        mode_override="spawn_terminal",
        dry_run=True,
        omni_home=isolated_omni_env,
    )
    assert res["ok"] is True
    assert res["status"] == "dry_run"
    assert res["surface"] == surface
    assert res["spawn_details"]["new_terminal"] is True


def test_mcp_32_tools_config_and_auto_handoff_actions_plus_doctor_and_gui(
    tmp_path: Path,
    isolated_omni_env: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # 32-tool budget strictly preserved!
    assert len(mcp_server.TOOL_DEFINITIONS) == 32
    server = mcp_server.OmniHarnessServer(workspace=str(tmp_path), omni_home=str(isolated_omni_env))

    schema_res = server.call_tool("omni_surface_wire", {"action": "config_schema"})
    assert schema_res["ok"] is True
    assert schema_res["categories_count"] == 18

    set_res = server.call_tool("omni_surface_wire", {"action": "config_set", "key": "auto_handoff.mode", "value": "file_only"})
    assert set_res["ok"] is True
    assert set_res["value"] == "file_only"

    ah_res = server.call_tool(
        "omni_session_handoff",
        {"action": "auto_continue", "surface": "codex", "goal": "MCP handoff test", "dry_run": True},
    )
    assert ah_res["ok"] is True
    assert ah_res["status"] == "dry_run"

    hist_res = server.call_tool("omni_session_handoff", {"action": "history"})
    assert hist_res["ok"] is True

    # Doctor v2.0.0 checks
    doc = doctor.run_doctor(home_dir=tmp_path)
    assert doc["version"] == "2.7.0"
    assert len(doc["omni_clis"]) == 29
    assert "omni-config" in doc["omni_clis"]
    assert doc["config_options_count"] >= 55
    assert doc["config_presets_count"] == 6
    assert doc["auto_handoff_status"]["mode"] == "file_only"

    # Optional PySide6 Tab 7 smoke test when available
    try:
        import PySide6  # noqa: F401
    except ImportError:
        return
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    rc = gui.main(["--smoke-test"])
    assert rc == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["ok"] is True
    assert summary["version"] == "2.7.0"
    assert summary["tabs"] == 7
    assert summary["tab_titles"][6] == "7. Omni Options & Auto-Handoff"
    assert summary["config_options_count"] >= 55
    assert summary["config_presets_count"] == 6


def test_codex_review_settling_checks(
    tmp_path: Path,
    isolated_omni_env: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression checks for all 5 Codex peer-review findings (P0, 3xP1, P2)."""
    # 1. P0: 150K warning in bucket 3 must NOT suppress 180K auto-handoff in the same 50K bucket 3!
    config.set_option("watchdog.critical_tokens", 150_000, omni_home=isolated_omni_env)
    config.set_option("auto_handoff.warn_tokens", 150_000, omni_home=isolated_omni_env)
    config.set_option("auto_handoff.handoff_tokens", 180_000, omni_home=isolated_omni_env)
    art_dir = tmp_path / "artifacts" / "conv-150-to-180"
    art_dir.mkdir(parents=True)
    tx = tmp_path / "tx_150_180.jsonl"

    with _MockConversationServer() as srv:
        monkeypatch.setenv("ANTIGRAVITY_LS_ADDRESS", srv.address)
        monkeypatch.setenv("ANTIGRAVITY_CSRF_TOKEN", "csrf-150-180")
        payload = {
            "invocationNum": 0,
            "conversationId": "conv-150-to-180",
            "transcriptPath": str(tx),
            "artifactDirectoryPath": str(art_dir),
        }
        # First at 155K (bucket 3): warns only, does NOT spawn
        tx.write_text(json.dumps({"usage": {"input_tokens": 155_000}}) + "\n", encoding="utf-8")
        p155 = guard.format_antigravity_protojson("PreInvocation", payload, warn_tokens=150_000)
        assert "155,000" in p155["injectSteps"][0]["systemMessage"]["systemMessage"]
        assert len([c for c in srv.calls if c["path"].endswith("/CreateConversation")]) == 0

        # Next at 182K (STILL bucket 3!): MUST NOT be debounced — MUST trigger auto-handoff spawn!
        tx.write_text(json.dumps({"usage": {"input_tokens": 182_000}}) + "\n", encoding="utf-8")
        p182 = guard.format_antigravity_protojson("PreInvocation", payload, warn_tokens=150_000)
        assert set(p182.keys()) == {"injectSteps"}
        msg182 = p182["injectSteps"][0]["systemMessage"]["systemMessage"]
        assert "182,000" in msg182
        assert "conversation://conv-spawned-0001" in msg182
        assert len([c for c in srv.calls if c["path"].endswith("/CreateConversation")]) == 1

    # 2. P1: Stale 'spawning' lock recovery (crashed process does not permanently deadlock retries)
    auto_handoff.clear_handoff_lock(clear_all=True, reset_cooldown=True, omni_home=isolated_omni_env)
    stale_lock = isolated_omni_env / "state" / "handoffs" / "locks" / "conv-crashed.json"
    stale_lock.parent.mkdir(parents=True, exist_ok=True)
    stale_lock.write_text(
        json.dumps({"conversation_id": "conv-crashed", "status": "spawning", "started_epoch": 1.0}),
        encoding="utf-8",
    )
    with _MockConversationServer() as srv2:
        monkeypatch.setenv("ANTIGRAVITY_LS_ADDRESS", srv2.address)
        monkeypatch.setenv("ANTIGRAVITY_CSRF_TOKEN", "csrf-recover")
        rec = auto_handoff.execute_auto_handoff(
            surface="antigravity",
            conversation_id="conv-crashed",
            goal="Recover from crashed spawn lock",
            active_tokens=185_000,
            omni_home=isolated_omni_env,
        )
        assert rec["ok"] is True
        assert rec["spawned"] is True
        assert rec["conversation_link"] == "conversation://conv-spawned-0001"

    # 3. P1: Concurrent distinct parent conversations serialize global cooldown (only 1 spawns!)
    auto_handoff.clear_handoff_lock(clear_all=True, reset_cooldown=True, omni_home=isolated_omni_env)
    config.set_option("auto_handoff.cooldown_sec", 300, omni_home=isolated_omni_env)
    results_concurrent: List[Dict[str, Any]] = []
    barrier = threading.Barrier(2)
    with _MockConversationServer() as srv3:
        monkeypatch.setenv("ANTIGRAVITY_LS_ADDRESS", srv3.address)
        monkeypatch.setenv("ANTIGRAVITY_CSRF_TOKEN", "csrf-conc")

        def _worker(cid: str) -> None:
            barrier.wait()
            results_concurrent.append(
                auto_handoff.execute_auto_handoff(
                    surface="antigravity",
                    conversation_id=cid,
                    goal=f"Concurrent {cid}",
                    active_tokens=185_000,
                    omni_home=isolated_omni_env,
                )
            )

        t1 = threading.Thread(target=_worker, args=("conv-race-A",))
        t2 = threading.Thread(target=_worker, args=("conv-race-B",))
        t1.start()
        t2.start()
        t1.join(timeout=10)
        t2.join(timeout=10)

    spawned_count = sum(1 for r in results_concurrent if r.get("spawned"))
    cooldown_count = sum(1 for r in results_concurrent if r.get("status") == "skipped_cooldown")
    assert spawned_count == 1
    assert cooldown_count == 1

    # 4. P1: Antigravity PreInvocation with LS env vars absent still stages fallback file!
    monkeypatch.delenv("ANTIGRAVITY_LS_ADDRESS", raising=False)
    monkeypatch.delenv("ANTIGRAVITY_CSRF_TOKEN", raising=False)
    auto_handoff.clear_handoff_lock(clear_all=True, reset_cooldown=True, omni_home=isolated_omni_env)
    art_nols = tmp_path / "artifacts" / "conv-nols"
    art_nols.mkdir(parents=True)
    tx_nols = tmp_path / "tx_nols.jsonl"
    tx_nols.write_text(json.dumps({"usage": {"input_tokens": 185_000}}) + "\n", encoding="utf-8")
    p_nols = guard.format_antigravity_protojson(
        "PreInvocation",
        {
            "invocationNum": 0,
            "conversationId": "conv-nols",
            "transcriptPath": str(tx_nols),
            "artifactDirectoryPath": str(art_nols),
        },
    )
    msg_nols = p_nols["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert "Staged Phase Handoff" in msg_nols
    assert "omni-handoff auto-continue" in msg_nols

    # 5. P2: Invalid per-surface threshold ordering rejected by validate_config / set_option
    with pytest.raises(ValueError, match="effective warn_tokens"):
        config.set_option(
            "auto_handoff.per_surface_overrides",
            json.dumps({"codex": {"warn_tokens": 190_000, "handoff_tokens": 170_000}}),
            omni_home=isolated_omni_env,
        )

