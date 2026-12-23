"""Adversarial regression, encoding, schema, fuzz, and interactive GUI invariant tests for Omni Suite v1.9.0."""

from __future__ import annotations

import json
import math
import os
import subprocess
import sys
import warnings
from pathlib import Path
from typing import Any, Dict, List

import pytest

from omni_suite import (
    __version__,
    commander,
    configure_utf8_stdio,
    decoupled,
    gui,
    handoff,
    harness_engine,
    mcp_server,
    meta_gateway,
    peer_bridge,
    senses_mcp,
    starter_skills,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"


def _cp1252_env(omni_home: Path) -> Dict[str, str]:
    """Build a subprocess environment simulating a fresh Windows runner with PYTHONUTF8=0."""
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


def _run_module_strict_utf8(omni_home: Path, module: str, *args: str) -> Dict[str, Any]:
    """Run ``python -m <module> ...`` under ``PYTHONUTF8=0`` and strictly decode stdout as UTF-8 JSON."""
    proc = subprocess.run(
        [sys.executable, "-m", module, *args],
        capture_output=True,
        text=False,
        env=_cp1252_env(omni_home),
        check=False,
    )
    stderr_text = proc.stderr.decode("utf-8", errors="replace")
    assert proc.returncode == 0, f"{module} {args} failed ({proc.returncode}): {stderr_text}"
    # Strict UTF-8 decode: would raise UnicodeDecodeError on Windows cp1252 byte 0x97 em-dash!
    stdout_text = proc.stdout.decode("utf-8")
    return json.loads(stdout_text)


# ---------------------------------------------------------------------------
# 1. Raw PYTHONUTF8=0 Windows cp1252 Subprocess Regression Suite
# ---------------------------------------------------------------------------


def test_configure_utf8_stdio_handles_mocked_and_failing_streams(monkeypatch: pytest.MonkeyPatch) -> None:
    class _BrokenStream:
        def reconfigure(self, **kwargs: Any) -> None:
            raise OSError("cannot reconfigure redirected stream")

    class _NoReconfigureStream:
        pass

    monkeypatch.setattr(sys, "stdout", _BrokenStream())
    monkeypatch.setattr(sys, "stderr", _NoReconfigureStream())
    # Must not raise
    configure_utf8_stdio()


def test_pythonutf8_zero_cp1252_emdash_and_cli_json_regression(isolated_omni_env: Path) -> None:
    # Em-dash (\u2014) encodes to byte 0x97 in cp1252; configure_utf8_stdio() ensures valid UTF-8 JSON.
    handoff_res = _run_module_strict_utf8(
        isolated_omni_env,
        "omni_suite.handoff",
        "create",
        "--goal",
        "Em-dash \u2014 test",
        "--dead-end",
        "Dead end [REJECTED \u2014 do not retry]",
        "--dry-run",
        "--json",
    )
    assert handoff_res["ok"] is True
    assert handoff_res["dry_run"] is True
    assert "\u2014" in handoff_res["markdown"]

    skills_res = _run_module_strict_utf8(isolated_omni_env, "omni_suite.starter_skills", "list", "--json")
    assert skills_res["ok"] is True
    assert skills_res["count"] == 49

    doctor_res = _run_module_strict_utf8(isolated_omni_env, "omni_suite.doctor", "--json")
    assert doctor_res["version"] == __version__
    assert doctor_res["starter_skills_count"] == 49
    assert doctor_res["hook_clients_count"] == 5
    assert doctor_res["lifecycle_hook_events_count"] == 6
    assert doctor_res["risk_tiers_count"] == 4
    assert doctor_res["catalog_entries_count"] == 46
    assert doctor_res["surfaces_discovered_count"] == 9
    assert doctor_res["watchdog_ready"] is True
    assert doctor_res["prompt_patterns_count"] == 12
    assert doctor_res["total_native_mcp_tools"] == 84

    catalog_res = _run_module_strict_utf8(isolated_omni_env, "omni_suite.catalog", "list", "--json")
    assert catalog_res["ok"] is True
    assert catalog_res["count"] == 46

    guard_res = _run_module_strict_utf8(isolated_omni_env, "omni_suite.guard", "--list-rules", "--json")
    assert guard_res["ok"] is True
    assert guard_res["count"] >= 6


# ---------------------------------------------------------------------------
# 2. 84-Tool MCP Schema & OpenAPI 3.1 Invariants
# ---------------------------------------------------------------------------


def test_all_84_mcp_tools_schema_uniqueness_and_openapi_31(tmp_path: Path, isolated_omni_env: Path) -> None:
    registries = [
        ("meta_gateway", meta_gateway.CORE_TOOLS, 5),
        ("mcp_server", mcp_server.TOOL_DEFINITIONS, 32),
        ("senses_mcp", senses_mcp.TOOL_DEFINITIONS, 19),
        ("commander", commander.TOOL_DEFINITIONS, 24),
        ("peer_bridge", peer_bridge.TOOL_DEFINITIONS, 4),
    ]

    all_names: List[str] = []
    for mod_name, tools, expected_count in registries:
        assert len(tools) == expected_count, f"{mod_name} expected {expected_count} tools, got {len(tools)}"
        for tool in tools:
            name = tool.get("name")
            desc = tool.get("description", "")
            schema = tool.get("inputSchema")
            assert isinstance(name, str) and name.strip(), f"{mod_name}: invalid tool name {tool!r}"
            assert isinstance(desc, str) and len(desc.strip()) >= 10, f"{mod_name}.{name}: missing description"
            assert isinstance(schema, dict) and schema.get("type") == "object", (
                f"{mod_name}.{name}: inputSchema must be object schema"
            )
            props = schema.get("properties", {})
            assert isinstance(props, dict), f"{mod_name}.{name}: properties must be dict"
            for req_field in schema.get("required", []):
                assert req_field in props, f"{mod_name}.{name}: required field {req_field!r} missing from properties"
            all_names.append(name)

    assert len(all_names) == 84
    assert len(set(all_names)) == 84, "Duplicate MCP tool names found across built-in servers"

    # Verify omni_surface_wire explicitly advertises all 5 actions in enum
    sw_tool = next(t for t in mcp_server.TOOL_DEFINITIONS if t["name"] == "omni_surface_wire")
    sw_enum = sw_tool["inputSchema"]["properties"]["action"]["enum"]
    for expected_act in ("discover", "wire_all", "sync_rules", "watchdog", "install_hooks"):
        assert expected_act in sw_enum

    # Verify omni_automation_workflow explicitly advertises all 17 actions in enum
    aw_tool = next(t for t in mcp_server.TOOL_DEFINITIONS if t["name"] == "omni_automation_workflow")
    aw_enum = aw_tool["inputSchema"]["properties"]["action"]["enum"]
    for expected_act in (
        "stuck_check",
        "condense",
        "automation_create",
        "automation_list",
        "automation_trigger",
        "run_phase",
        "run_finish",
        "run_list",
        "kv_get",
        "kv_set",
        "kv_list",
        "kv_increment",
        "critic_eval",
        "acp_discover",
        "risk_analyze",
        "match_skills",
        "validate_extension",
    ):
        assert expected_act in aw_enum

    # Verify omni_parity_workflow explicitly advertises all 16 actions in enum
    pw_tool = next(t for t in mcp_server.TOOL_DEFINITIONS if t["name"] == "omni_parity_workflow")
    pw_enum = pw_tool["inputSchema"]["properties"]["action"]["enum"]
    for expected_act in (
        "checkpoint_create",
        "checkpoint_list",
        "checkpoint_diff",
        "checkpoint_rewind",
        "worktree_create",
        "worktree_list",
        "worktree_diff",
        "worktree_remove",
        "review_diff",
        "session_create",
        "session_list",
        "session_fork",
        "session_export",
        "session_import",
        "session_archive",
        "parity_matrix",
    ):
        assert expected_act in pw_enum

    # Verify omni_recursive_harness explicitly advertises all 8 actions in enum
    rh_tool = next(t for t in mcp_server.TOOL_DEFINITIONS if t["name"] == "omni_recursive_harness")
    rh_enum = rh_tool["inputSchema"]["properties"]["action"]["enum"]
    for expected_act in (
        "patterns",
        "expert_rewrite",
        "verify_constraints",
        "harness_init",
        "recurse",
        "reflect",
        "library",
        "validate_channel",
    ):
        assert expected_act in rh_enum

    # Verify omni_long_horizon_loop explicitly advertises adaptive in both description and enum
    lh_tool = next(t for t in mcp_server.TOOL_DEFINITIONS if t["name"] == "omni_long_horizon_loop")
    assert "adaptive" in lh_tool["description"].lower()
    lh_enum = lh_tool["inputSchema"]["properties"]["action"]["enum"]
    for expected_act in ("status", "list", "plan", "act", "verify", "compact", "handoff", "governor", "adaptive"):
        assert expected_act in lh_enum

    # Verify valid OpenAPI 3.1.0 specifications on both OmniHarnessServer and OmniCommanderServer
    ws = tmp_path / "ws"
    ws.mkdir()
    harness = mcp_server.OmniHarnessServer(workspace=ws, omni_home=isolated_omni_env)
    cmd_srv = commander.OmniCommanderServer(workspace=ws, omni_home=isolated_omni_env)
    try:
        h_spec = harness.build_openapi_spec()
        c_spec = cmd_srv.build_openapi_spec()
        for label, spec in (("mcp_server", h_spec), ("commander", c_spec)):
            assert spec["openapi"] == "3.1.0", f"{label}: unexpected openapi version"
            assert isinstance(spec.get("info"), dict) and spec["info"].get("version") == __version__
            assert "/health" in spec["paths"]
            assert len(spec["paths"]) >= 10

        # Verify empty/directory write_file and missing-target rea_deconstruct return clean error dicts
        assert harness.call_tool("omni_write_file", {"path": "", "content": "x"})["ok"] is False
        assert harness.call_tool("omni_write_file", {"path": ".", "content": "x"})["ok"] is False
        assert cmd_srv.call_tool("fs_write_cas", {"path": "", "content": "x"})["ok"] is False
        assert harness.call_tool("omni_rea_deconstruct", {"target_path": ""})["ok"] is False
        assert harness.call_tool("omni_long_horizon_loop", {"action": "unknown_action_xyz"})["ok"] is False
    finally:
        harness.close()
        cmd_srv.close()


# ---------------------------------------------------------------------------
# 3. Symmetrical CLI Flag Alias Tests (governor & adaptive)
# ---------------------------------------------------------------------------


def test_handoff_cli_symmetrical_flag_aliases(isolated_omni_env: Path) -> None:
    gov_long = _run_module_strict_utf8(
        isolated_omni_env,
        "omni_suite.handoff",
        "governor",
        "--current-tokens",
        "125000",
        "--seconds-since-last-turn",
        "120",
        "--files-in-task",
        "3",
        "--consecutive-retries",
        "1",
        "--context-window",
        "1000000",
        "--compact-threshold",
        "180K",
        "--target-convo-cap",
        "150K",
        "--json",
    )
    gov_short = _run_module_strict_utf8(
        isolated_omni_env,
        "omni_suite.handoff",
        "governor",
        "--tokens",
        "125000",
        "--elapsed-sec",
        "120",
        "--files",
        "3",
        "--retries",
        "1",
        "--window",
        "1000000",
        "--threshold",
        "180K",
        "--cap",
        "150K",
        "--json",
    )
    assert gov_long == gov_short
    assert gov_short["ok"] is True
    assert gov_short["current_tokens"] == 125_000
    assert gov_short["seconds_since_last_turn"] == 120
    assert gov_short["files_in_task"] == 3
    assert gov_short["consecutive_retries"] == 1

    adp_long = _run_module_strict_utf8(
        isolated_omni_env,
        "omni_suite.handoff",
        "adaptive",
        "--model",
        "gemini-2.5-pro",
        "--tier",
        "pro",
        "--context-window",
        "1000000",
        "--current-tokens",
        "140000",
        "--seconds-since-last-turn",
        "90",
        "--files-in-task",
        "2",
        "--consecutive-retries",
        "1",
        "--json",
    )
    adp_short = _run_module_strict_utf8(
        isolated_omni_env,
        "omni_suite.handoff",
        "adaptive",
        "--model",
        "gemini-2.5-pro",
        "--tier",
        "pro",
        "--window",
        "1000000",
        "--tokens",
        "140000",
        "--elapsed-sec",
        "90",
        "--files",
        "2",
        "--retries",
        "1",
        "--json",
    )
    assert adp_long == adp_short
    assert adp_short["ok"] is True
    assert adp_short["computed_limits"]["compact_threshold_tokens"] <= 180_000


# ---------------------------------------------------------------------------
# 4. Adversarial Fuzzing, Unicode, Path Traversal, Corrupt Files & SyntaxWarnings
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "kwargs",
    [
        {"current_tokens": -999, "avg_turn_tokens": -500, "seconds_since_last_turn": -30, "files_in_task": -4, "consecutive_retries": -2, "remaining_quota_pct": -50.0},
        {"current_tokens": 0, "avg_turn_tokens": 0, "seconds_since_last_turn": 0, "files_in_task": 0, "consecutive_retries": 0, "remaining_quota_pct": 0.0},
        {"current_tokens": 10**12, "avg_turn_tokens": 10**9, "seconds_since_last_turn": 10**8, "files_in_task": 10_000, "consecutive_retries": 99, "remaining_quota_pct": 999.0},
        {"remaining_quota_pct": float("nan"), "context_window": 8_000},
        {"remaining_quota_pct": float("inf"), "context_window": 2_000_000},
        {"remaining_quota_pct": float("-inf"), "context_window": 128_000},
    ],
)
def test_adaptive_policy_adversarial_numeric_fuzz(kwargs: Dict[str, Any]) -> None:
    res = handoff.compute_adaptive_policy(**kwargs)
    assert res["ok"] is True
    limits = res["computed_limits"]
    window = res["model_profile"]["context_window"]
    assert 0 < limits["handoff_target_tokens"] <= limits["compact_threshold_tokens"] < window
    assert 1 <= limits["claude_pct"] <= 83
    assert math.isfinite(limits["gemini_ratio"])
    assert limits["max_files_per_task"] >= 2


def test_quota_governor_negative_and_huge_numeric_fuzz() -> None:
    neg = handoff.evaluate_quota_governor(
        current_tokens=-1000,
        seconds_since_last_turn=-50,
        files_in_task=-10,
        consecutive_retries=-3,
    )
    assert neg["ok"] is True
    assert neg["current_tokens"] == 0
    assert neg["seconds_since_last_turn"] == 0
    assert neg["files_in_task"] == 0
    assert neg["consecutive_retries"] == 0
    assert neg["action"] == "STAY_IN_WARM_CACHE"

    huge = handoff.evaluate_quota_governor(
        current_tokens=10**12,
        seconds_since_last_turn=10**9,
        files_in_task=50_000,
        consecutive_retries=100,
    )
    assert huge["ok"] is True
    assert huge["action"] == "STOP_2_TRY_LIMIT"

    with pytest.raises(ValueError, match="goal"):
        handoff.generate_phase_handoff(goal="   \t\n  ", dry_run=True)


def test_unicode_handling_patch_dom_and_handoff(tmp_path: Path) -> None:
    ws = tmp_path / "unicode_ws"
    ws.mkdir()
    sample = ws / "notes.txt"
    sample.write_text("Header \u2014 alpha\n", encoding="utf-8")

    patch = (
        "*** Begin Patch\n"
        "*** Update File: notes.txt\n"
        "@@\n"
        "-Header \u2014 alpha\n"
        "+Header \u2014 \u65e5\u672c\u8a9e \u03a9 caf\u00e9\n"
        "*** End Patch\n"
    )
    patch_res = decoupled.codex_apply_patch(ws, patch)
    assert patch_res["ok"] is True
    assert "\u65e5\u672c\u8a9e \u03a9 caf\u00e9" in sample.read_text(encoding="utf-8")

    html = "<html><head><title>Omni \u2014 \u65e5\u672c\u8a9e</title></head><body><main><p>Caf\u00e9 \u03a9</p></main></body></html>"
    dom_res = decoupled.distill_dom_html(html)
    assert dom_res["ok"] is True
    assert "\u65e5\u672c\u8a9e" in dom_res["title"]
    assert "Caf\u00e9 \u03a9" in dom_res["distilled_text"]

    ho = handoff.generate_phase_handoff(
        goal="Verify Unicode \u2014 \u65e5\u672c\u8a9e caf\u00e9",
        workspace=ws,
        dead_ends=["Rejected \u2014 cp1252 fallback"],
        dry_run=True,
    )
    assert ho["ok"] is True
    assert ho["word_count"] <= handoff.HARD_WORD_CAP
    assert "\u65e5\u672c\u8a9e" in ho["markdown"]


def test_path_traversal_rejections_and_corrupt_missing_files(tmp_path: Path) -> None:
    ws = tmp_path / "sandbox_ws"
    ws.mkdir()

    # Path traversal rejected in codex_apply_patch
    bad_patch = "*** Begin Patch\n*** Add File: ../escape.txt\n+owned\n*** End Patch\n"
    with pytest.raises(ValueError):
        decoupled.codex_apply_patch(ws, bad_patch)

    # Path traversal rejected in create_custom_skill
    bad_skill = starter_skills.create_custom_skill(
        "../../escape-skill",
        description="Should fail",
        body="No write allowed",
        target_dir=tmp_path / "skills_out",
    )
    assert bad_skill["ok"] is False

    # Path traversal rejected in sync_agent_instructions
    sync_bad = peer_bridge.sync_agent_instructions(ws, targets=["../AGENTS.md"])
    assert sync_bad["ok"] is False
    assert "escapes" in sync_bad["error"].lower()
    assert not (tmp_path / "AGENTS.md").exists()

    # Missing file in validate_handoff_file
    missing_val = handoff.validate_handoff_file(tmp_path / "missing_handoff.md")
    assert missing_val["ok"] is False
    assert missing_val["valid"] is False

    # Corrupt binary / non-UTF-8 file in validate_handoff_file
    corrupt_md = tmp_path / "corrupt.md"
    corrupt_md.write_bytes(b"\xff\xfe\x00\x97invalid binary handoff")
    corrupt_val = handoff.validate_handoff_file(corrupt_md)
    assert corrupt_val["ok"] is False
    assert corrupt_val["valid"] is False
    assert len(corrupt_val["missing_sections"]) == 6

    # Missing file in rea_deconstruct
    with pytest.raises(FileNotFoundError):
        decoupled.rea_deconstruct(target_path=str(tmp_path / "does_not_exist.asar"))

    # Corrupt .asar file in rea_deconstruct handled cleanly without unhandled crash
    corrupt_asar = tmp_path / "corrupt.asar"
    corrupt_asar.write_bytes(b"\x04\x00\x00\x00\xff\xff")
    asar_res = decoupled.rea_deconstruct(target_path=str(corrupt_asar))
    assert asar_res["ok"] is True
    assert asar_res["validated"] is True
    assert asar_res["asar_inspection"]["ok"] is False
    assert "truncated" in asar_res["asar_inspection"]["error"].lower()

    # Harness engine rejects empty path and directory write without leaking temp files
    eng = harness_engine.OmniHarnessEngine(workspace=ws, omni_home=tmp_path / "oh")
    assert eng.write_file("", "bad")["ok"] is False
    assert eng.write_file(".", "bad")["ok"] is False
    assert not list(tmp_path.glob(".sandbox_ws.*.tmp"))


def test_zero_syntax_warnings_across_package_source() -> None:
    py_files = sorted((SRC_DIR / "omni_suite").rglob("*.py"))
    assert len(py_files) >= 27
    for py_file in py_files:
        source = py_file.read_text(encoding="utf-8")
        with warnings.catch_warnings():
            warnings.simplefilter("error", SyntaxWarning)
            compile(source, str(py_file), "exec")


# ---------------------------------------------------------------------------
# 5. Offscreen Interactive PySide6 Tab 3 Button Test
# ---------------------------------------------------------------------------


def test_gui_tab3_all_interactive_buttons_offscreen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("PySide6")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")

    from PySide6.QtWidgets import QApplication, QPushButton

    app = QApplication.instance()
    if app is None:
        app = QApplication(["omni-gui-tab3-test"])

    env_file = tmp_path / "tab3_test.env"
    window = gui.create_control_center(env_path=str(env_file))
    try:
        errors = window.refresh_all()
        assert errors == []

        expected_buttons = [
            "Omni Optimal 180K",
            "Quota Saver 120K",
            "Balanced 300K",
            "Deep 500K",
            "Omni-Adaptive Auto-Tune",
            "Cache-TTL Governor Check",
            "Dry-Run Phase Handoff Preview",
        ]
        buttons_by_text = {btn.text(): btn for btn in window.findChildren(QPushButton)}
        for label in expected_buttons:
            assert label in buttons_by_text, f"Missing Tab 3 button: {label!r}"
            buttons_by_text[label].click()
            app.processEvents()
            out_text = window.handoff_output.toPlainText().strip()
            assert out_text, f"Clicking {label!r} produced empty handoff_output"

        post_errors = window.refresh_all()
        assert post_errors == []
    finally:
        window.close()
        app.processEvents()
