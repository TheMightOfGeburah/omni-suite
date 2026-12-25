"""Comprehensive tests for Omni Suite v1.8.0 Cross-Surface Auto-Wiring, Strict Antigravity
Protojson Hooks, Discipline Rules Sync, and Desktop/Swarm Watchdog.

Covers:
1. 9-surface `discover_surfaces(config_root=...)` across isolated temp home.
2. Strict Antigravity protojson (`format_antigravity_protojson` + CLI subprocesses):
   ZERO unrecognized keys & exit code 0 across PreToolUse (allow/deny/ask),
   PostToolUse, SessionStart, PreInvocation (210K transcript debounce + invocationNum=1),
   and Stop (`{"decision": "allow"}`).
3. 6-event idempotent `install_guard_hooks` across all 5 hook clients (`antigravity`
   top-level `"omni-guard"` grouped+flat, `claude-code`, `codex` preserving hooks,
   `gemini-cli` exact 6 events preserving `mcpServers`, `cursor` `preToolUse`) + 2nd-run `unchanged`.
4. `sync_discipline_rules` (<4000 bytes) + marker-delimited upsert preserving user prose
   + 2nd-run `unchanged`.
5. `inspect_context_and_swarm_health` (>150K warn, >180K critical, runaway swarm_monitor/polling,
   cold-cache stale high-context thread, bounded <=64 KB tail scan, <=500-word staged handoffs
   under `$OMNI_HOME/watchdog/`).
6. `wire_all_surfaces` & `omni-setup --wire-all` preserving pre-existing user MCP servers
   while adding native servers + hooks + rules.
7. Windows `mcp_profiles.detect_client_config_paths(platform="win32")` OpenCode `.config`
   preference and `AppData/Roaming` fallback.
8. 17-capability parity matrix (16 `native_omni`, 1 `cloud_only`).
9. 32-tool `omni-harness` stdio MCP (`omni_surface_wire` live actions + error envelope).
10. Raw `PYTHONUTF8=0` CLI subprocesses (`omni-wire discover`, `omni-wire watchdog`,
    `omni-guard --harness antigravity --event Stop`).
11. `omni-doctor` v1.8.0 surface/watchdog/CLI/tool counts & `omni-surface-auto-wiring` skill match.
12. Offscreen PySide6 Tab 6 `wire_watchdog_btn` click (`errors == []`, `version == "1.8.0"`).
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import pytest

from omni_suite import (
    doctor,
    guard,
    gui,
    handoff,
    mcp_profiles,
    mcp_server,
    parity,
    setup_wizard,
    starter_skills,
    wire,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"


def _cp1252_env(omni_home: Path) -> Dict[str, str]:
    """Simulate a fresh Windows runner with PYTHONUTF8=0 and PYTHONIOENCODING unset."""
    env = dict(os.environ)
    env["PYTHONUTF8"] = "0"
    env.pop("PYTHONIOENCODING", None)
    env["OMNI_HOME"] = str(omni_home)
    env["OMNI_TOKEN_TELEMETRY_DB"] = str(omni_home / "state" / "telemetry.sqlite3")
    env["OMNI_CMD_LOG_DIR"] = str(omni_home / "state" / "cmd_logs")
    env["OMNI_REGISTRY"] = str(omni_home / "registry.json")
    existing_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(SRC_DIR) if not existing_pp else f"{SRC_DIR}{os.pathsep}{existing_pp}"
    return env


def _run_cli_strict_utf8(
    omni_home: Path,
    module: str,
    *args: str,
    stdin_text: Optional[str] = None,
    expect_rc: int = 0,
) -> Dict[str, Any]:
    proc = subprocess.run(
        [sys.executable, "-m", module, *args],
        input=stdin_text.encode("utf-8") if stdin_text is not None else None,
        capture_output=True,
        text=False,
        env=_cp1252_env(omni_home),
        check=False,
    )
    stderr_txt = proc.stderr.decode("utf-8", errors="replace")
    assert proc.returncode == expect_rc, (
        f"{module} {args} exited {proc.returncode} (expected {expect_rc}): {stderr_txt}"
    )
    return json.loads(proc.stdout.decode("utf-8"))


# =============================================================================
# 1. 9-Surface Discovery Across Isolated Temp Home
# =============================================================================


def test_discover_surfaces_all_nine_isolated_home(tmp_path: Path) -> None:
    fake_home = tmp_path / "iso_home"
    fake_home.mkdir()

    # Empty isolated home: all 9 surfaces reported, 0 installed, 0 hooks, 0 rules
    empty = wire.discover_surfaces(config_root=fake_home)
    assert empty["ok"] is True
    assert empty["total_surfaces"] == 9
    assert empty["installed_count"] == 0
    assert empty["hooks_wired_count"] == 0
    assert empty["rules_synced_count"] == 0

    surface_ids = [s["id"] for s in empty["surfaces"]]
    assert surface_ids == [
        "antigravity",
        "claude-code",
        "claude-desktop",
        "codex",
        "gemini-cli",
        "opencode",
        "cursor",
        "openhands",
        "hermes",
    ]
    assert tuple(surface_ids) == wire.ALL_SURFACES

    # Populate a subset of surface directories/configs (antigravity -> creates .gemini so gemini-cli is also detected, plus claude-code, openhands, hermes)
    (fake_home / ".gemini" / "antigravity").mkdir(parents=True)
    (fake_home / ".gemini" / "antigravity" / "mcp_config.json").write_text(
        json.dumps({"mcpServers": {"omni-harness": {"command": "omni-harness", "args": []}}}),
        encoding="utf-8",
    )
    (fake_home / ".claude").mkdir(parents=True)
    (fake_home / ".openhands").mkdir(parents=True)
    (fake_home / ".hermes").mkdir(parents=True)
    (fake_home / ".hermes" / "config.yaml").write_text("mcp: [omni-gateway]\n", encoding="utf-8")

    found = wire.discover_surfaces(config_root=fake_home, workspace_root=tmp_path)
    assert found["ok"] is True
    assert found["total_surfaces"] == 9
    assert found["installed_count"] == 5
    by_id = {s["id"]: s for s in found["surfaces"]}
    assert by_id["antigravity"]["installed"] is True
    assert by_id["antigravity"]["config_exists"] is True
    assert by_id["antigravity"]["mcp_servers_configured"] == ["omni-harness"]
    assert by_id["antigravity"]["hooks_supported"] is True
    assert by_id["antigravity"]["rules_supported"] is True
    assert by_id["gemini-cli"]["installed"] is True
    assert by_id["claude-code"]["installed"] is True
    assert by_id["openhands"]["installed"] is True
    assert by_id["openhands"]["mcp_format"] == "toml"
    assert by_id["hermes"]["installed"] is True
    assert by_id["hermes"]["mcp_format"] == "yaml"
    assert by_id["hermes"]["mcp_servers_configured"] == ["omni-gateway"]
    assert by_id["cursor"]["installed"] is False

    # Negative checks: inert mentions or partial rule files must NOT falsely report wired/synced.
    rules_dir = fake_home / ".gemini" / "config" / "rules"
    rules_dir.mkdir(parents=True, exist_ok=True)
    (rules_dir / "omni_token_and_context_discipline.md").write_text(
        "# Notes\nToken, Context & Swarm Discipline 150K.\n",
        encoding="utf-8",
    )
    (rules_dir / "omni_precision_and_linguistics.md").write_text(
        "# Notes\nPrecision and Omni-Linguistics.\n",
        encoding="utf-8",
    )
    (fake_home / ".gemini" / "config" / "hooks.json").write_text(
        json.dumps(
            {
                "omni-guard": {
                    "PreToolUse": [
                        {"matcher": "run_command", "hooks": [{"type": "command", "command": "echo omni_guard_hook_notes"}]}
                    ]
                }
            }
        ),
        encoding="utf-8",
    )
    found_inert = wire.discover_surfaces(config_root=fake_home, workspace_root=tmp_path)
    by_inert = {s["id"]: s for s in found_inert["surfaces"]}
    assert by_inert["antigravity"]["hooks_wired"] is False
    assert by_inert["antigravity"]["rules_synced"] is False
    assert by_inert["antigravity"]["precision_rules_synced"] is False

    # Standalone Antigravity rule files without HTML markers and omni_guard_hook.py commands
    # are still detected accurately by discover_surfaces().
    (rules_dir / "omni_token_and_context_discipline.md").write_text(
        "# Omni Token, Context & Swarm Discipline\n\nUse `omni-run`, keep sessions <= 150K (hard 180K ceiling).\n",
        encoding="utf-8",
    )
    (rules_dir / "omni_precision_and_linguistics.md").write_text(
        "# Omni Precision-Boundary, Anti-False-Positive & Omni-Linguistics\n\nUse compact TOON/JSON.\n",
        encoding="utf-8",
    )
    (fake_home / ".gemini" / "config" / "hooks.json").write_text(
        json.dumps(
            {
                "omni-guard": {
                    "PreToolUse": [
                        {"matcher": "run_command", "hooks": [{"type": "command", "command": "python omni_guard_hook.py --harness antigravity --event PreToolUse"}]}
                    ]
                }
            }
        ),
        encoding="utf-8",
    )
    found_hook = wire.discover_surfaces(config_root=fake_home, workspace_root=tmp_path)
    by_id2 = {s["id"]: s for s in found_hook["surfaces"]}
    assert by_id2["antigravity"]["hooks_wired"] is True
    assert by_id2["antigravity"]["rules_synced"] is True
    assert by_id2["antigravity"]["precision_rules_synced"] is True


# =============================================================================
# 2. Strict Antigravity Protojson (Library + CLI Subprocess)
# =============================================================================


def test_antigravity_strict_protojson_events_debounce_and_cli(
    tmp_path: Path, isolated_omni_env: Path
) -> None:
    # --- PreToolUse: allow / deny / ask ---
    p_allow = guard.format_antigravity_protojson(
        "PreToolUse",
        {"tool_name": "run_command", "tool_input": {"CommandLine": "git status"}},
    )
    assert p_allow == {"decision": "allow"}
    assert set(p_allow.keys()) == {"decision"}

    p_deny = guard.format_antigravity_protojson(
        "PreToolUse",
        {"tool_name": "run_command", "tool_input": {"CommandLine": "rm -rf /"}},
    )
    assert p_deny["decision"] == "deny"
    assert isinstance(p_deny["reason"], str) and p_deny["reason"].strip()
    assert set(p_deny.keys()) == {"decision", "reason"}

    # High-risk unblocked command (privilege escalation -> not in DEFAULT_RULES block list -> "ask")
    p_ask = guard.format_antigravity_protojson(
        "PreToolUse",
        {"tool_name": "run_command", "tool_input": {"CommandLine": "sudo chmod 777 /var/app"}},
    )
    assert p_ask["decision"] == "ask"
    assert isinstance(p_ask["reason"], str) and p_ask["reason"].strip()
    assert set(p_ask.keys()) == {"decision", "reason"}

    # --- PostToolUse & SessionStart -> strict {} ---
    assert guard.format_antigravity_protojson("PostToolUse", {"tool_input": {"file_path": "a.py"}}) == {}
    assert guard.format_antigravity_protojson("SessionStart", {"sessionId": "s-1"}) == {}

    # --- PreInvocation: 210K transcript emits ONCE, 2nd call debounced, invocationNum==1 -> {} ---
    artifact_dir = tmp_path / "artifacts" / "conv-210k"
    artifact_dir.mkdir(parents=True)
    transcript = tmp_path / "transcript_210k.jsonl"
    transcript.write_text(
        "\n".join(
            [
                json.dumps({"turn": 1, "usage": {"input_tokens": 20_000, "cache_read_tokens": 10_000}}),
                json.dumps({"turn": 2, "usage": {"input_tokens": 110_000, "cache_read_tokens": 100_000}}),
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    pre_inv_payload = {
        "invocationNum": 0,
        "conversationId": "conv-210k",
        "transcriptPath": str(transcript),
        "artifactDirectoryPath": str(artifact_dir),
    }

    # 1st call: crosses 180K (210K -> bucket 4) -> emits injectSteps with strict nested schema
    first_inv = guard.format_antigravity_protojson("PreInvocation", pre_inv_payload)
    assert set(first_inv.keys()) == {"injectSteps"}
    assert isinstance(first_inv["injectSteps"], list) and len(first_inv["injectSteps"]) == 1
    step0 = first_inv["injectSteps"][0]
    assert set(step0.keys()) == {"systemMessage"}
    assert set(step0["systemMessage"].keys()) == {"systemMessage"}
    assert "210,000" in step0["systemMessage"]["systemMessage"]
    assert (artifact_dir / "scratch" / ".omni_hook_state.json").is_file()

    # 2nd call at same bucket (210K) -> debounced to {}
    second_inv = guard.format_antigravity_protojson("PreInvocation", pre_inv_payload)
    assert second_inv == {}

    # invocationNum == 1 -> always {} (even if transcript jumps to 300K)
    transcript.write_text(
        json.dumps({"turn": 3, "usage": {"input_tokens": 300_000}}) + "\n",
        encoding="utf-8",
    )
    inv_one = guard.format_antigravity_protojson(
        "PreInvocation",
        {**pre_inv_payload, "invocationNum": 1},
    )
    assert inv_one == {}

    # Next 50K bucket (300K -> bucket 6 > bucket 4) with invocationNum == 0 emits once again
    next_bucket = guard.format_antigravity_protojson("PreInvocation", pre_inv_payload)
    assert set(next_bucket.keys()) == {"injectSteps"}
    assert "300,000" in next_bucket["injectSteps"][0]["systemMessage"]["systemMessage"]

    # --- Stop -> strict {"decision": "allow"} (never loops even when continuationActive=True) ---
    stop_res = guard.format_antigravity_protojson("Stop", {"continuationActive": True})
    assert stop_res == {"decision": "allow"}
    assert set(stop_res.keys()) == {"decision"}

    # --- CLI subprocess verification (exit code 0 across ALL Antigravity events, even deny!) ---
    cli_allow = _run_cli_strict_utf8(
        isolated_omni_env,
        "omni_suite.guard",
        "--harness",
        "antigravity",
        "--event",
        "PreToolUse",
        stdin_text=json.dumps({"tool_input": {"CommandLine": "git status"}}),
        expect_rc=0,
    )
    assert cli_allow == {"decision": "allow"}

    cli_deny = _run_cli_strict_utf8(
        isolated_omni_env,
        "omni_suite.guard",
        "--harness",
        "antigravity",
        "--event",
        "PreToolUse",
        stdin_text=json.dumps({"tool_input": {"CommandLine": "rm -rf /"}}),
        expect_rc=0,
    )
    assert cli_deny["decision"] == "deny"
    assert set(cli_deny.keys()) == {"decision", "reason"}

    cli_ask = _run_cli_strict_utf8(
        isolated_omni_env,
        "omni_suite.guard",
        "--harness",
        "antigravity",
        "--event",
        "PreToolUse",
        stdin_text=json.dumps({"tool_input": {"CommandLine": "sudo chmod 777 /var/app"}}),
        expect_rc=0,
    )
    assert cli_ask["decision"] == "ask"
    assert set(cli_ask.keys()) == {"decision", "reason"}

    cli_post = _run_cli_strict_utf8(
        isolated_omni_env,
        "omni_suite.guard",
        "--harness",
        "antigravity",
        "--event",
        "PostToolUse",
        stdin_text="{}",
        expect_rc=0,
    )
    assert cli_post == {}

    cli_start = _run_cli_strict_utf8(
        isolated_omni_env,
        "omni_suite.guard",
        "--harness",
        "antigravity",
        "--event",
        "SessionStart",
        stdin_text="{}",
        expect_rc=0,
    )
    assert cli_start == {}

    cli_stop = _run_cli_strict_utf8(
        isolated_omni_env,
        "omni_suite.guard",
        "--harness",
        "antigravity",
        "--event",
        "Stop",
        stdin_text=json.dumps({"continuationActive": True}),
        expect_rc=0,
    )
    assert cli_stop == {"decision": "allow"}


# =============================================================================
# 3. 6-Event Idempotent `install_guard_hooks` Across All 5 Hook Clients
# =============================================================================


def test_install_guard_hooks_all_five_clients_idempotent_and_preserves_existing(
    tmp_path: Path,
) -> None:
    assert guard.SUPPORTED_HOOK_CLIENTS == (
        "antigravity",
        "gemini-cli",
        "claude-code",
        "codex",
        "cursor",
    )

    fake_home = tmp_path / "hooks_home"
    # Pre-seed existing codex hook & gemini-cli mcpServers to verify preservation + backup
    codex_cfg = fake_home / ".codex" / "hooks.json"
    codex_cfg.parent.mkdir(parents=True, exist_ok=True)
    codex_cfg.write_text(
        json.dumps(
            {
                "hooks": {
                    "PreToolUse": [
                        {"matcher": "CustomTool", "hooks": [{"type": "command", "command": "echo keep-codex"}]}
                    ]
                }
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    gemini_cfg = fake_home / ".gemini" / "settings.json"
    gemini_cfg.parent.mkdir(parents=True, exist_ok=True)
    gemini_cfg.write_text(
        json.dumps(
            {
                "theme": "Default",
                "mcpServers": {
                    "user-custom-mcp": {"command": "node", "args": ["custom.js"]},
                },
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    # First live install across all 5 clients
    first = guard.install_guard_hooks(clients=("all",), config_root=fake_home, dry_run=False, all_events=True)
    assert first["ok"] is True
    assert set(first["clients"]) == set(guard.SUPPORTED_HOOK_CLIENTS)
    assert len(first["actions"]) == 5

    by_client = {a["client"]: a for a in first["actions"]}
    assert by_client["codex"]["backup_path"] is not None and Path(by_client["codex"]["backup_path"]).is_file()
    assert by_client["gemini-cli"]["backup_path"] is not None and Path(by_client["gemini-cli"]["backup_path"]).is_file()

    # 1) Antigravity: top-level "omni-guard" (NOT wrapped under "hooks"), grouped + flat events
    ag_path = fake_home / ".gemini" / "config" / "hooks.json"
    assert ag_path.is_file()
    ag_data = json.loads(ag_path.read_text(encoding="utf-8"))
    assert "omni-guard" in ag_data
    assert "hooks" not in ag_data
    ag_root = ag_data["omni-guard"]
    assert set(ag_root.keys()) == {"PreToolUse", "PostToolUse", "SessionStart", "PreInvocation", "Stop"}
    # Grouped events have matcher + hooks list
    assert ag_root["PreToolUse"][0]["matcher"] == "run_command"
    assert isinstance(ag_root["PreToolUse"][0]["hooks"], list)
    assert ag_root["PostToolUse"][0]["matcher"] == "write_file|edit_file"
    assert isinstance(ag_root["PostToolUse"][0]["hooks"], list)
    # Flat events have direct typed handler objects without matcher
    for flat_ev in ("SessionStart", "PreInvocation", "Stop"):
        entry = ag_root[flat_ev][0]
        assert "matcher" not in entry
        assert entry["type"] == "command"
        assert f"--harness antigravity --event {flat_ev}" in entry["command"]

    # 2) Claude Code: exact 6 events
    claude_data = json.loads((fake_home / ".claude" / "settings.json").read_text(encoding="utf-8"))
    assert set(claude_data["hooks"].keys()) == {
        "PreToolUse",
        "PostToolUse",
        "PreCompact",
        "UserPromptSubmit",
        "SessionStart",
        "Stop",
    }

    # 3) Codex: exact 6 events AND preserved existing hook
    codex_data = json.loads(codex_cfg.read_text(encoding="utf-8"))
    assert set(codex_data["hooks"].keys()) == {
        "PreToolUse",
        "PostToolUse",
        "PreCompact",
        "UserPromptSubmit",
        "SessionStart",
        "Stop",
    }
    assert len(codex_data["hooks"]["PreToolUse"]) == 2
    assert codex_data["hooks"]["PreToolUse"][0]["matcher"] == "CustomTool"

    # 4) Gemini CLI: exact 6 Gemini-native event names AND preserved mcpServers/theme
    gemini_data = json.loads(gemini_cfg.read_text(encoding="utf-8"))
    assert gemini_data["theme"] == "Default"
    assert "user-custom-mcp" in gemini_data["mcpServers"]
    assert set(gemini_data["hooks"].keys()) == {
        "BeforeTool",
        "AfterTool",
        "PreCompress",
        "BeforeAgent",
        "SessionStart",
        "SessionEnd",
    }

    # 5) Cursor: preToolUse
    cursor_data = json.loads((fake_home / ".cursor" / "hooks.json").read_text(encoding="utf-8"))
    assert set(cursor_data["hooks"].keys()) == {"preToolUse"}
    assert "--harness cursor --event preToolUse" in cursor_data["hooks"]["preToolUse"][0]["command"]

    # Second run is 100% idempotent ("unchanged" across all 5 clients)
    second = guard.install_guard_hooks(clients=("all",), config_root=fake_home, dry_run=False, all_events=True)
    assert second["ok"] is True
    assert all(a["status"] == "unchanged" for a in second["actions"])


# =============================================================================
# 4. Sync Discipline Rules (<4 KB + Marker Upsert + Idempotent)
# =============================================================================


def test_sync_discipline_rules_size_markers_preservation_and_idempotency(tmp_path: Path) -> None:
    rendered = wire.render_discipline_rules()
    assert len(rendered.encode("utf-8")) < 4000
    assert rendered.startswith(wire.DISCIPLINE_MARKER_BEGIN)
    assert rendered.endswith(wire.DISCIPLINE_MARKER_END)

    fake_home = tmp_path / "rules_home"
    # Pre-seed user prose in CLAUDE.md, AGENTS.md, GEMINI.md
    claude_md = fake_home / ".claude" / "CLAUDE.md"
    codex_md = fake_home / ".codex" / "AGENTS.md"
    gemini_md = fake_home / ".gemini" / "GEMINI.md"
    for p, note in (
        (claude_md, "# Personal Claude Notes\nKeep my custom style.\n"),
        (codex_md, "# Personal Codex Notes\nPreserve this header.\n"),
        (gemini_md, "# Personal Gemini Notes\nPreserve this footer note.\n"),
    ):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(note, encoding="utf-8")

    # Dry-run writes nothing
    dry = wire.sync_discipline_rules(config_root=fake_home, dry_run=True, clients=("all",))
    assert dry["ok"] is True
    assert dry["dry_run"] is True
    assert dry["rule_bytes"] < 4000
    assert not (fake_home / ".gemini" / "config" / "rules" / "omni_token_and_context_discipline.md").exists()
    assert wire.DISCIPLINE_MARKER_BEGIN not in claude_md.read_text(encoding="utf-8")

    # First live run writes standalone Antigravity rule + marker-upserts all 3 instruction files
    first = wire.sync_discipline_rules(config_root=fake_home, dry_run=False, clients=("all",))
    assert first["ok"] is True
    assert first["rule_bytes"] < 4000
    assert len(first["actions"]) == 4

    ag_rule = fake_home / ".gemini" / "config" / "rules" / "omni_token_and_context_discipline.md"
    assert ag_rule.is_file()
    assert ag_rule.stat().st_size < 4000

    for p, expected_user_prose in (
        (claude_md, "Keep my custom style."),
        (codex_md, "Preserve this header."),
        (gemini_md, "Preserve this footer note."),
    ):
        txt = p.read_text(encoding="utf-8")
        assert expected_user_prose in txt
        assert wire.DISCIPLINE_MARKER_BEGIN in txt
        assert wire.DISCIPLINE_MARKER_END in txt

    # Second run returns unchanged across all 4 targets
    second = wire.sync_discipline_rules(config_root=fake_home, dry_run=False, clients=("all",))
    assert second["ok"] is True
    assert all(a["status"] == "unchanged" for a in second["actions"])


# =============================================================================
# 5. Watchdog Health Inspector & Staged <=500-Word Handoffs
# =============================================================================


def test_watchdog_detects_warn_critical_runaway_monitor_stale_and_stages_handoffs(
    tmp_path: Path, isolated_omni_env: Path
) -> None:
    brain = tmp_path / "brain"
    brain.mkdir()

    def _write_convo(convo_id: str, lines: List[str], *, age_minutes: float = 0.0) -> Path:
        tf = brain / convo_id / ".system_generated" / "logs" / "transcript.jsonl"
        tf.parent.mkdir(parents=True, exist_ok=True)
        tf.write_text("\n".join(lines) + "\n", encoding="utf-8")
        if age_minutes > 0:
            old_ts = time.time() - (age_minutes * 60.0)
            os.utime(tf, (old_ts, old_ts))
        return tf

    # 1. Healthy conversation (40K tokens, fresh)
    _write_convo("conv-healthy", [json.dumps({"turn": 2, "usage": {"input_tokens": 40_000}})])

    # 2. Warn (>150K) + Cold-cache stale (25 min old)
    _write_convo(
        "conv-warn-stale",
        [json.dumps({"turn": 12, "usage": {"input_tokens": 160_000}})],
        age_minutes=25.0,
    )

    # 3. Critical (>180K) + >64 KB file to confirm bounded tail read
    padding_lines = [json.dumps({"turn": i, "note": "x" * 1000}) for i in range(1, 80)]
    padding_lines.append(json.dumps({"turn": 80, "usage": {"input_tokens": 120_000, "cache_read_tokens": 75_000}}))
    _write_convo("conv-crit-large", padding_lines)

    # 4. Runaway swarm_monitor / polling transcript
    monitor_lines = [
        json.dumps({"turn": i, "agent": "swarm_monitor", "tool": "read_board", "wait": "swarm_wait"})
        for i in range(1, 56)
    ]
    _write_convo("conv-runaway-mon", monitor_lines)

    res = wire.inspect_context_and_swarm_health(
        brain_dir=brain,
        context_warn_tokens=150_000,
        context_critical_tokens=180_000,
        monitor_turn_limit=50,
        stale_minutes=15,
        stage_handoff=True,
        omni_home=isolated_omni_env,
    )
    assert res["ok"] is True
    assert res["scanned_count"] == 4
    assert res["warn_count"] == 1
    assert res["critical_count"] == 2
    assert res["runaway_monitor_count"] == 1
    assert res["cold_cache_stale_count"] == 1
    assert len(res["alerts"]) == 3

    by_id = {t["conversation_id"]: t for t in res["transcripts"]}
    assert by_id["conv-healthy"]["severity"] == "ok"
    assert by_id["conv-warn-stale"]["severity"] == "warn"
    assert by_id["conv-warn-stale"]["cold_cache_stale"] is True
    assert by_id["conv-crit-large"]["severity"] == "critical"
    assert by_id["conv-crit-large"]["latest_tokens"] == 195_000
    assert by_id["conv-crit-large"]["file_size"] > 65_536
    assert by_id["conv-crit-large"]["bytes_scanned"] <= 65_536
    assert by_id["conv-runaway-mon"]["severity"] == "critical"
    assert by_id["conv-runaway-mon"]["runaway_monitor"] is True

    # Staged handoffs live under $OMNI_HOME/watchdog/ and obey <=500-word cap
    watchdog_dir = (isolated_omni_env / "watchdog").resolve()
    assert len(res["staged_handoffs"]) == 3
    for staged in res["staged_handoffs"]:
        hp = Path(staged["path"]).resolve()
        assert hp.is_file()
        assert hp.parent == watchdog_dir
        assert staged["word_count"] <= handoff.HARD_WORD_CAP
        val = handoff.validate_handoff_file(hp)
        assert val["valid"] is True


# =============================================================================
# 6. `wire_all_surfaces` & `omni-setup --wire-all`
# =============================================================================


def test_wire_all_surfaces_and_setup_wire_all_preserve_existing_mcp_servers(
    tmp_path: Path, isolated_omni_env: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_home = tmp_path / "wire_all_home"
    ag_mcp = fake_home / ".gemini" / "antigravity" / "mcp_config.json"
    ag_mcp.parent.mkdir(parents=True, exist_ok=True)
    ag_mcp.write_text(
        json.dumps(
            {
                "mcpServers": {
                    "custom-user-srv": {
                        "command": "python",
                        "args": ["-m", "custom_srv"],
                        "env": {"USER_TOKEN": "DUMMY_PRESERVED_TOKEN"},
                    }
                }
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    # Dry-run via `omni-setup --wire-all --dry-run` touches nothing
    rc = setup_wizard.main(
        [
            "--clients",
            "antigravity,claude-code",
            "--profile",
            "full-parity",
            "--wire-all",
            "--dry-run",
            "--config-root",
            str(fake_home),
            "--json",
        ]
    )
    assert rc == 0
    dry_payload = json.loads(capsys.readouterr().out)
    assert dry_payload["ok"] is True
    assert dry_payload["dry_run"] is True
    assert dry_payload["wire_all"]["ok"] is True
    assert "omni-harness" not in json.loads(ag_mcp.read_text(encoding="utf-8"))["mcpServers"]

    # Live apply via `setup_wizard.run_setup(wire_all=True)`
    live = setup_wizard.run_setup(
        clients="antigravity,claude-code",
        profile="full-parity",
        dry_run=False,
        wire_all=True,
        config_root=fake_home,
        omni_home=isolated_omni_env,
    )
    assert live["ok"] is True
    wa = live["wire_all"]
    assert wa["ok"] is True
    assert wa["hooks"]["ok"] is True
    assert wa["rules"]["ok"] is True
    assert wa["mcp"]["ok"] is True

    # Existing user server + env preserved AND all 5 native Omni MCP servers added
    ag_after = json.loads(ag_mcp.read_text(encoding="utf-8"))["mcpServers"]
    assert "custom-user-srv" in ag_after
    assert ag_after["custom-user-srv"]["env"]["USER_TOKEN"] == "DUMMY_PRESERVED_TOKEN"
    for native_srv in wire.NATIVE_MCP_SERVERS:
        assert native_srv in ag_after

    # Hooks & rules were wired cleanly
    assert (fake_home / ".gemini" / "config" / "hooks.json").is_file()
    assert (fake_home / ".claude" / "settings.json").is_file()
    assert (fake_home / ".gemini" / "config" / "rules" / "omni_token_and_context_discipline.md").is_file()
    assert (fake_home / ".claude" / "CLAUDE.md").is_file()

    # Repeat wire_all_surfaces is idempotent (all unchanged)
    repeat = wire.wire_all_surfaces(
        clients="antigravity,claude-code",
        config_root=fake_home,
        omni_home=isolated_omni_env,
        profile="full-parity",
        dry_run=False,
    )
    assert repeat["ok"] is True
    assert all(a["status"] == "unchanged" for a in repeat["hooks"]["actions"])
    assert all(a["status"] == "unchanged" for a in repeat["rules"]["actions"])
    assert all(a["status"] == "unchanged" for a in repeat["mcp"]["actions"])


# =============================================================================
# 7. Windows OpenCode Config Path Preference & Fallback
# =============================================================================


def test_windows_opencode_config_path_prefers_dotconfig_with_appdata_fallback(
    tmp_path: Path,
) -> None:
    fake_home = tmp_path / "win_home"
    fake_home.mkdir()

    # Absent ~/.config/opencode/opencode.json -> falls back to AppData/Roaming/opencode/opencode.json
    paths_absent = mcp_profiles.detect_client_config_paths(home_dir=fake_home, platform="win32")
    assert paths_absent["opencode"] == fake_home / "AppData" / "Roaming" / "opencode" / "opencode.json"

    # Present ~/.config/opencode/opencode.json -> preferred over AppData/Roaming
    dotconfig_oc = fake_home / ".config" / "opencode" / "opencode.json"
    dotconfig_oc.parent.mkdir(parents=True, exist_ok=True)
    dotconfig_oc.write_text('{"mcp": {}}\n', encoding="utf-8")

    paths_present = mcp_profiles.detect_client_config_paths(home_dir=fake_home, platform="win32")
    assert paths_present["opencode"] == dotconfig_oc


# =============================================================================
# 8. 17-Capability Parity Matrix (16 native_omni, 1 cloud_only)
# =============================================================================


def test_parity_matrix_17_capabilities_v18(isolated_omni_env: Path) -> None:
    matrix = parity.compute_parity_matrix(omni_home=isolated_omni_env)
    assert matrix["ok"] is True
    assert matrix["capability_count"] == 18
    assert len(matrix["capabilities"]) == 18
    assert matrix["tier_counts"] == {
        "native_omni": 17,
        "peer_delegated": 0,
        "cloud_only": 1,
    }
    by_id = {c["id"]: c for c in matrix["capabilities"]}
    assert by_id["cross_surface_auto_wiring_and_rules"]["status"] == "native_omni"
    assert by_id["desktop_context_and_swarm_watchdog"]["status"] == "native_omni"
    assert by_id["cloud_hosted_voice_and_vm"]["status"] == "cloud_only"


# =============================================================================
# 9. 32-Tool `omni-harness` Stdio MCP (`omni_surface_wire`)
# =============================================================================


def test_mcp_harness_32_tools_omni_surface_wire_stdio(
    tmp_path: Path, isolated_omni_env: Path
) -> None:
    ws = tmp_path / "mcp_v18_ws"
    ws.mkdir()
    fake_home = tmp_path / "mcp_v18_home"
    fake_home.mkdir()
    brain_dir = tmp_path / "mcp_v18_brain"
    brain_dir.mkdir()

    assert len(mcp_server.TOOL_DEFINITIONS) == 32
    server = mcp_server.OmniHarnessServer(workspace=str(ws), omni_home=str(isolated_omni_env))
    try:
        req_lines = "\n".join(
            [
                json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
                json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}),
            ]
        ) + "\n"
        out_buf = io.BytesIO()
        assert server.serve_stdio(in_stream=io.BytesIO(req_lines.encode("utf-8")), out_stream=out_buf) == 0
        responses = [json.loads(ln) for ln in out_buf.getvalue().decode("utf-8").splitlines() if ln.strip()]
        tools = responses[1]["result"]["tools"]
        assert len(tools) == 32
        assert any(t["name"] == "omni_surface_wire" for t in tools)

        def _call(arguments: Dict[str, Any]) -> Dict[str, Any]:
            resp = server.handle_jsonrpc(
                {
                    "jsonrpc": "2.0",
                    "id": 32,
                    "method": "tools/call",
                    "params": {"name": "omni_surface_wire", "arguments": arguments},
                }
            )
            assert resp is not None
            return json.loads(resp["result"]["content"][0]["text"])

        # discover
        disc = _call({"action": "discover", "config_root": str(fake_home)})
        assert disc["ok"] is True
        assert disc["total_surfaces"] == 9

        # watchdog
        wd = _call({"action": "watchdog", "brain_dir": str(brain_dir)})
        assert wd["ok"] is True
        assert wd["scanned_count"] == 0

        # sync_rules (live into isolated fake_home)
        sr = _call({"action": "sync_rules", "config_root": str(fake_home), "clients": ["antigravity"]})
        assert sr["ok"] is True
        assert sr["rule_bytes"] < 4000
        assert (fake_home / ".gemini" / "config" / "rules" / "omni_token_and_context_discipline.md").is_file()

        # invalid action envelope
        bad = _call({"action": "nonexistent_wire_action"})
        assert bad["ok"] is False
        assert "unknown" in bad["error"].lower()
    finally:
        server.close()


# =============================================================================
# 10. Raw `PYTHONUTF8=0` CLI Subprocesses
# =============================================================================


def test_pythonutf8_zero_cli_wire_discover_watchdog_and_antigravity_stop(
    tmp_path: Path, isolated_omni_env: Path
) -> None:
    fake_home = tmp_path / "cli_v18_home"
    fake_home.mkdir()
    brain_dir = tmp_path / "cli_v18_brain"
    brain_dir.mkdir()

    disc = _run_cli_strict_utf8(
        isolated_omni_env,
        "omni_suite.wire",
        "discover",
        "--config-root",
        str(fake_home),
        "--json",
    )
    assert disc["ok"] is True
    assert disc["total_surfaces"] == 9

    wd = _run_cli_strict_utf8(
        isolated_omni_env,
        "omni_suite.wire",
        "watchdog",
        "--brain-dir",
        str(brain_dir),
        "--json",
    )
    assert wd["ok"] is True
    assert wd["scanned_count"] == 0

    stop = _run_cli_strict_utf8(
        isolated_omni_env,
        "omni_suite.guard",
        "--harness",
        "antigravity",
        "--event",
        "Stop",
        stdin_text="{}",
        expect_rc=0,
    )
    assert stop == {"decision": "allow"}


# =============================================================================
# 11. Doctor v1.8.0 Surface/Watchdog Fields & 40th Skill Trigger Match
# =============================================================================


def test_doctor_v18_fields_and_surface_wiring_skill_match(tmp_path: Path) -> None:
    fake_home = tmp_path / "doc_v18_home"
    fake_home.mkdir()
    report = doctor.run_doctor(home_dir=fake_home)
    assert report["ok"] is True
    assert report["version"] == "2.11.2"
    assert len(report["omni_clis"]) == 31
    assert "omni-wire" in report["omni_clis"]
    assert report["surfaces_discovered_count"] == 9
    assert report["watchdog_ready"] is True
    assert report["hook_clients_count"] == 5
    assert report["starter_skills_count"] == 49
    assert report["interchange_formats_count"] == 5
    assert report["harness_tools_count"] == 32
    assert report["total_native_mcp_tools"] == 84

    matched = starter_skills.match_skill_triggers(
        "wire antigravity protojson hooks watchdog discipline rules", limit=5
    )
    assert matched["ok"] is True
    assert matched["total_skills"] == 49
    assert matched["matched_count"] >= 1
    assert matched["matches"][0]["name"] == "omni-surface-auto-wiring"


# =============================================================================
# 12. Offscreen PySide6 GUI Tab 6 `wire_watchdog_btn` Click
# =============================================================================


def test_gui_tab6_wire_watchdog_button_offscreen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("PySide6")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")

    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        app = QApplication(["omni-gui-tab6-wire-watchdog-test"])

    env_file = tmp_path / "tab6_wire_watchdog.env"
    window = gui.create_control_center(env_path=str(env_file))
    try:
        errors = window.refresh_all()
        assert errors == []

        summary = window.build_smoke_summary(errors)
        assert summary["ok"] is True
        assert summary["version"] == "2.11.2"
        assert summary["tab_titles"][5] == "6. Skills (48), Catalog, Parity, Auto, Wire & Guard"
        assert summary["starter_skills_count"] == 49
        assert summary["interchange_formats_count"] == 5
        assert summary["hook_clients_count"] == 5
        assert summary["harness_tools_count"] == 32
        assert summary["errors"] == []

        window.wire_watchdog_btn.click()
        app.processEvents()
        payload = json.loads(window.prompts_output.toPlainText())
        assert payload["ok"] is True
        assert payload["total_surfaces"] == 9
        assert payload["watchdog_ready"] is True
        assert "Surface Wiring & Watchdog ready" in window.prompts_status_lbl.text()

        post_errors = window.refresh_all()
        assert post_errors == []
    finally:
        window.close()
        app.processEvents()
