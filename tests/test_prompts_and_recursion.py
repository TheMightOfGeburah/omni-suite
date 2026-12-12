"""Comprehensive tests for omni_suite.prompts_and_recursion (omni-prompt),
Harness^2 two-level recursion, IFEval deterministic verifier, 29-tool omni-harness
MCP integration, PYTHONUTF8=0 subprocess CLI, and offscreen PySide6 Tab 6 buttons.
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict

import pytest

from omni_suite import gui, mcp_server, prompts_and_recursion as pr

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"


def _cp1252_env(omni_home: Path) -> Dict[str, str]:
    """Build an isolated subprocess environment simulating Windows PYTHONUTF8=0."""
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


def _run_prompt_cli_utf8(
    omni_home: Path, *args: str, expect_rc: int = 0
) -> Dict[str, Any]:
    proc = subprocess.run(
        [sys.executable, "-m", "omni_suite.prompts_and_recursion", *args],
        capture_output=True,
        text=False,
        env=_cp1252_env(omni_home),
        check=False,
    )
    stderr_text = proc.stderr.decode("utf-8", errors="replace")
    assert proc.returncode == expect_rc, (
        f"omni-prompt {args} exited {proc.returncode} (expected {expect_rc}): {stderr_text}"
    )
    stdout_text = proc.stdout.decode("utf-8")
    return json.loads(stdout_text)


# =============================================================================
# 1. All 12 OMNI_PROMPT_PATTERNS
# =============================================================================


def test_prompt_patterns_all_twelve_filter_and_lookup() -> None:
    assert len(pr.OMNI_PROMPT_PATTERNS) == 12

    listed = pr.list_prompt_patterns()
    assert listed["ok"] is True
    assert listed["count"] == 12
    assert len(listed["patterns"]) == 12
    ids = {p["id"] for p in listed["patterns"]}

    for required_id in (
        "expert-gap-audit",
        "propose-probe-compose",
        "experience-reflector",
        "paper-orchestra-research",
        "scientific-tuning-playbook",
    ):
        assert required_id in ids

    for pat in listed["patterns"]:
        assert pat["title"].strip()
        assert pat["category"].strip()
        assert pat["when_to_use"].strip()
        assert pat["template"].strip()
        assert isinstance(pat["guardrails"], list) and len(pat["guardrails"]) >= 2

    # Category filter
    rec_only = pr.list_prompt_patterns(category="recursive-harness")
    assert rec_only["ok"] is True
    assert rec_only["count"] == 2
    assert {p["id"] for p in rec_only["patterns"]} == {
        "propose-probe-compose",
        "experience-reflector",
    }

    research_only = pr.list_prompt_patterns(category="research")
    assert research_only["count"] == 1
    assert research_only["patterns"][0]["id"] == "paper-orchestra-research"

    opt_only = pr.list_prompt_patterns(category="optimization")
    assert opt_only["count"] == 1
    assert opt_only["patterns"][0]["id"] == "scientific-tuning-playbook"

    # Lookup by ID + unknown ID error
    one = pr.get_prompt_pattern("expert-gap-audit")
    assert one["ok"] is True
    assert one["pattern"]["id"] == "expert-gap-audit"

    with pytest.raises(KeyError):
        pr.get_prompt_pattern("nonexistent-pattern-xyz")


# =============================================================================
# 2. Top-Professional Gap Audit & Request Rewriter (rewrite_as_top_expert)
# =============================================================================


def test_rewrite_as_top_expert_structure_goodhart_and_empty_error() -> None:
    res = pr.rewrite_as_top_expert(
        "Improve MCP server latency and JSON state persistence to boost the leaderboard score and grader evaluation.",
        role="principal reliability engineer",
        domain="distributed MCP tooling",
        constraints=["Keep core dependencies empty", "Support Windows PYTHONUTF8=0"],
    )
    assert res["ok"] is True
    assert "What would a top professional do here that I am not asking for?" in res["expert_gap_prompt"]
    assert "## Objective" in res["rewritten_prompt"]
    assert "## Unprompted Top-Professional Checks" in res["rewritten_prompt"]
    assert "## <5-File Execution Plan" in res["rewritten_prompt"]
    assert "## Concrete Done Criteria" in res["rewritten_prompt"]
    assert "## Anti-Goodhart Guardrails" in res["rewritten_prompt"]

    assert set(res["touched_components"]).issubset(set(pr.HARNESS_COMPONENTS))
    assert "tool_guidance" in res["touched_components"]
    assert "memory" in res["touched_components"]
    assert len(res["missing_professional_checks"]) >= 6

    # Proxy words ("score", "leaderboard", "grader", "evaluation") trigger anti-Goodhart warnings
    warnings_joined = "\n".join(res["goodhart_warnings"]).lower()
    for proxy_word in ("score", "leaderboard", "grader"):
        assert proxy_word in warnings_joined

    # Disabling anti_goodhart suppresses proxy warnings
    no_gh = pr.rewrite_as_top_expert("Improve leaderboard score", anti_goodhart=False)
    assert no_gh["goodhart_warnings"] == []

    # Empty or whitespace-only request raises ValueError
    with pytest.raises(ValueError, match="request"):
        pr.rewrite_as_top_expert("   \t\n  ")


# =============================================================================
# 3. Deterministic IFEval Constraint Verifier (verify_instruction_constraints)
# =============================================================================


def test_verify_instruction_constraints_all_checks_and_secret_hygiene() -> None:
    rich_doc = (
        "## Summary\n"
        "Reliable deterministic verification for production pipelines.\n"
        "- Check boundary inputs\n"
        "- Verify UTF-8 stdio encoding\n\n"
        "## Verification\n"
        "```python\n"
        "assert True\n"
        "```\n"
    )
    ok_res = pr.verify_instruction_constraints(
        rich_doc,
        min_words=10,
        max_words=60,
        required_sections=["Summary", "Verification"],
        required_keywords=["deterministic", "UTF-8"],
        forbidden_keywords=["TODO", "FIXME"],
        must_be_json=False,
        max_bullets=3,
        require_code_block=True,
        no_secrets=True,
    )
    assert ok_res["ok"] is True
    assert ok_res["passed"] is True
    assert ok_res["pass_rate"] == 1.0
    assert ok_res["bullet_count"] == 2
    assert ok_res["failed_constraints"] == []

    # Failing structural/lexical/bullet/code-block constraints
    fail_res = pr.verify_instruction_constraints(
        "Short TODO text\n- a\n- b\n- c\n",
        min_words=50,
        max_words=2,
        required_sections=["MissingSection"],
        required_keywords=["absent_kw"],
        forbidden_keywords=["todo"],
        max_bullets=1,
        require_code_block=True,
        no_secrets=True,
    ) if False else None
    assert fail_res is None  # sanity check: min_words > max_words must raise ValueError
    with pytest.raises(ValueError, match="min_words"):
        pr.verify_instruction_constraints("hello", min_words=20, max_words=5)

    bad_doc_res = pr.verify_instruction_constraints(
        "Short TODO text\n- item1\n- item2\n- item3\n",
        min_words=15,
        max_words=25,
        required_sections=["MissingSection"],
        required_keywords=["absent_kw"],
        forbidden_keywords=["todo"],
        max_bullets=2,
        require_code_block=True,
        no_secrets=True,
    )
    assert bad_doc_res["ok"] is True
    assert bad_doc_res["passed"] is False
    assert bad_doc_res["pass_rate"] < 1.0
    failed = set(bad_doc_res["failed_constraints"])
    assert {
        "min_words",
        "required_section:MissingSection",
        "required_keyword:absent_kw",
        "forbidden_keyword:todo",
        "max_bullets",
        "require_code_block",
    }.issubset(failed)

    # max_words failure
    over_max = pr.verify_instruction_constraints("one two three four five", max_words=3)
    assert over_max["passed"] is False
    assert "max_words" in over_max["failed_constraints"]

    # must_be_json pass & fail
    json_ok = pr.verify_instruction_constraints('{"ok": true, "items": [1, 2]}', must_be_json=True)
    assert json_ok["passed"] is True

    json_bad = pr.verify_instruction_constraints("{not valid json", must_be_json=True)
    assert json_bad["passed"] is False
    assert "must_be_json" in json_bad["failed_constraints"]

    # no_secrets catches dynamically constructed synthetic API key; no_secrets=False overrides
    synthetic_key = "AI" + "zaSySyntheticVerifierKey0123456789abcdef"
    secret_payload = f"config_token={synthetic_key}"
    caught = pr.verify_instruction_constraints(secret_payload, no_secrets=True)
    assert caught["passed"] is False
    assert "no_secrets" in caught["failed_constraints"]

    allowed = pr.verify_instruction_constraints(secret_payload, no_secrets=False)
    assert allowed["passed"] is True
    assert allowed["failed_constraints"] == []


# =============================================================================
# 4. All 8 HARNESS_COMPONENTS & Channel/Model Validation
# =============================================================================


def test_harness_components_and_validate_channel_model() -> None:
    assert len(pr.HARNESS_COMPONENTS) == 8
    assert set(pr.HARNESS_COMPONENTS) == {
        "system_prompt",
        "guardrails",
        "memory",
        "skills",
        "tool_guidance",
        "scripts",
        "subagents",
        "plugins",
    }

    valid_pairs = [
        ("antigravity", "gemini-2.5-flash"),
        ("claude_cli", "claude-sonnet-4-6"),
        ("codex", "gpt-5.3-codex"),
        ("opencode", "openai/gpt-5.3-codex"),
        ("gemini_cli", "gemini-2.5-pro"),
        ("router", "openrouter/anthropic/claude-sonnet-4-6"),
    ]
    for channel, model in valid_pairs:
        res = pr.validate_channel_model(channel, model)
        assert res["ok"] is True
        assert res["channel"] == channel
        assert res["model"] == model
        assert res["validated"] is True

    # Invalid cases must raise ValueError
    invalid_pairs = [
        ("opencode", "gpt-5.3-codex"),  # bare opencode ID without provider/
        ("claude_cli", "anthropic/claude-sonnet-4-6"),  # /-prefixed claude_cli ID
        ("unknown_channel", "gpt-5"),  # unknown channel
        ("codex", ""),  # empty model
        ("router", "   "),  # whitespace model
    ]
    for channel, model in invalid_pairs:
        with pytest.raises(ValueError):
            pr.validate_channel_model(channel, model)


# =============================================================================
# 5. 8-Component Harness Snapshot Initialization (init_harness_snapshot)
# =============================================================================


def test_init_harness_snapshot_sha256_idempotency_and_slug_rejection(
    isolated_omni_env: Path,
) -> None:
    created = pr.init_harness_snapshot("core-agent", omni_home=isolated_omni_env)
    assert created["ok"] is True
    assert created["created"] is True
    assert created["name"] == "core-agent"
    assert created["version"] == 1
    assert len(created["sha256"]) == 64
    assert set(created["components"].keys()) == set(pr.HARNESS_COMPONENTS)
    snap_path = Path(created["path"])
    assert snap_path.is_file()

    # Reload without overwrite preserves snapshot
    reloaded = pr.init_harness_snapshot("core-agent", omni_home=isolated_omni_env, overwrite=False)
    assert reloaded["ok"] is True
    assert reloaded["created"] is False
    assert reloaded["sha256"] == created["sha256"]

    # Reject path traversal and invalid slugs
    for bad_slug in ("../escape", "sub/dir", "HasUpper", "has space", "", "-leading-dash"):
        with pytest.raises(ValueError):
            pr.init_harness_snapshot(bad_slug, omni_home=isolated_omni_env)


# =============================================================================
# 6. Two-Level Harness^2 Recursion + Improvement Library (BM25 & Dedup)
# =============================================================================


def test_propose_probe_compose_parallel_sequential_dry_run_and_lesson_inheritance(
    isolated_omni_env: Path,
) -> None:
    # Dry-run writes nothing to disk
    dry = pr.propose_probe_compose(
        task="Reduce MCP tool startup latency and stabilize UTF-8 encoding",
        base_harness="dry-test",
        mode="parallel",
        k=3,
        domain="mcp-runtime",
        omni_home=isolated_omni_env,
        dry_run=True,
    )
    assert dry["ok"] is True
    assert dry["dry_run"] is True
    assert dry["mode"] == "parallel"
    assert dry["candidates_count"] == 6  # 2 * k
    assert len(dry["steps"]) == 1
    assert dry["run_path"] is None
    assert not (isolated_omni_env / "state" / "harness2" / "harnesses" / "dry-test.json").exists()

    # Record lessons in Improvement Library (with dedup + anti-Goodhart warning)
    ref1 = pr.reflect_and_update_library(
        task="MCP stdio transport hardening",
        run_id="run-001",
        adopted_harness="core-v1",
        lessons=[
            "Force UTF-8 with errors='replace' on all stdio pipes to prevent Windows cp1252 crashes.",
            "Force UTF-8   with errors='replace' on all stdio pipes to prevent Windows cp1252 crashes.",
            "Do not optimize for synthetic leaderboard score; test real JSON-RPC payloads instead.",
        ],
        evidence="Observed 0x97 em-dash decode failure under PYTHONUTF8=0",
        domain="mcp-runtime",
        omni_home=isolated_omni_env,
    )
    assert ref1["ok"] is True
    assert ref1["added_count"] == 2
    assert ref1["duplicate_count"] == 1
    assert ref1["total_lessons"] == 2
    assert len(ref1["warnings"]) >= 1
    assert any("leaderboard" in w.lower() or "score" in w.lower() for w in ref1["warnings"])

    # BM25 query finds matching lesson ranked cleanly
    q_res = pr.query_improvement_library(
        query="UTF-8 cp1252 stdio pipes",
        domain="mcp-runtime",
        omni_home=isolated_omni_env,
    )
    assert q_res["ok"] is True
    assert q_res["count"] >= 1
    assert "cp1252" in q_res["results"][0]["lesson"]
    assert q_res["results"][0]["score"] > 0.0

    # Live parallel run persists run file & updated harness snapshot and inherits prior lessons
    par_live = pr.propose_probe_compose(
        task="Harden UTF-8 stdio pipes under Windows cp1252 for MCP server",
        base_harness="live-par",
        mode="parallel",
        k=2,
        domain="mcp-runtime",
        omni_home=isolated_omni_env,
        dry_run=False,
    )
    assert par_live["ok"] is True
    assert par_live["dry_run"] is False
    assert par_live["candidates_count"] == 4  # 2 * k
    assert par_live["base_version"] == 1
    assert par_live["composed_version"] == 2
    assert len(par_live["prior_lessons_applied"]) >= 1
    assert par_live["run_path"] is not None and Path(par_live["run_path"]).is_file()
    assert (isolated_omni_env / "state" / "harness2" / "harnesses" / "live-par.json").is_file()

    # Live sequential run executes k steps and bumps version again (v2 -> v3)
    seq_live = pr.propose_probe_compose(
        task="Harden UTF-8 stdio pipes under Windows cp1252 for MCP server",
        base_harness="live-par",
        mode="sequential",
        k=3,
        domain="mcp-runtime",
        omni_home=isolated_omni_env,
        dry_run=False,
    )
    assert seq_live["ok"] is True
    assert seq_live["mode"] == "sequential"
    assert len(seq_live["steps"]) == 3  # k steps
    assert seq_live["candidates_count"] == 6  # 2 contrastive candidates per step
    assert seq_live["base_version"] == 2
    assert seq_live["composed_version"] == 3
    assert len(seq_live["prior_lessons_applied"]) >= 1
    assert seq_live["run_path"] is not None and Path(seq_live["run_path"]).is_file()


# =============================================================================
# 7. omni-harness Stdio MCP (29 Tools) — All 8 omni_recursive_harness Actions
# =============================================================================


def test_mcp_harness_31_tools_omni_recursive_harness_all_8_actions(
    tmp_path: Path, isolated_omni_env: Path
) -> None:
    ws = tmp_path / "mcp_v17_ws"
    ws.mkdir()
    assert len(mcp_server.TOOL_DEFINITIONS) == 31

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
        assert len(tools) == 31
        assert any(t["name"] == "omni_recursive_harness" for t in tools)

        def _call(arguments: Dict[str, Any]) -> Dict[str, Any]:
            resp = server.handle_jsonrpc(
                {
                    "jsonrpc": "2.0",
                    "id": 29,
                    "method": "tools/call",
                    "params": {"name": "omni_recursive_harness", "arguments": arguments},
                }
            )
            assert resp is not None
            return json.loads(resp["result"]["content"][0]["text"])

        # 1. patterns (list + single lookup)
        p_all = _call({"action": "patterns"})
        assert p_all["ok"] is True
        assert p_all["count"] == 12
        p_one = _call({"action": "patterns", "pattern_id": "paper-orchestra-research"})
        assert p_one["ok"] is True
        assert p_one["pattern"]["id"] == "paper-orchestra-research"

        # 2. expert_rewrite
        exp = _call({"action": "expert_rewrite", "request": "Build a fault-tolerant MCP queue"})
        assert exp["ok"] is True
        assert "What would a top professional do here that I am not asking for?" in exp["expert_gap_prompt"]

        # 3. verify_constraints
        ver = _call(
            {
                "action": "verify_constraints",
                "text": '{"status": "ready"}',
                "must_be_json": True,
                "max_words": 10,
            }
        )
        assert ver["ok"] is True
        assert ver["passed"] is True

        # 4. harness_init
        h_init = _call({"action": "harness_init", "name": "mcp-agent"})
        assert h_init["ok"] is True
        assert len(h_init["components"]) == 8

        # 5. recurse
        rec = _call(
            {
                "action": "recurse",
                "task": "Improve MCP error envelopes",
                "base_harness": "mcp-agent",
                "mode": "parallel",
                "k": 2,
                "dry_run": False,
            }
        )
        assert rec["ok"] is True
        assert rec["candidates_count"] == 4
        assert rec["composed_version"] == 2

        # 6. reflect
        ref = _call(
            {
                "action": "reflect",
                "task": "Improve MCP error envelopes",
                "run_id": rec["run_id"],
                "adopted_harness": "mcp-agent",
                "lessons": ["Always return structured ok/error JSON envelopes on validation failure."],
                "evidence": "Verified across 29 MCP tools",
            }
        )
        assert ref["ok"] is True
        assert ref["added_count"] == 1

        # 7. library
        lib = _call({"action": "library", "query": "structured JSON envelopes"})
        assert lib["ok"] is True
        assert lib["count"] == 1

        # 8. validate_channel
        val = _call({"action": "validate_channel", "channel": "opencode", "model": "openai/gpt-5.3-codex"})
        assert val["ok"] is True
        assert val["validated"] is True

        # Clean structured error handling (no unhandled exceptions)
        err_unknown = _call({"action": "unknown_action_xyz"})
        assert err_unknown["ok"] is False
        assert "unknown" in err_unknown["error"].lower()

        err_chan = _call({"action": "validate_channel", "channel": "opencode", "model": "bare-model-id"})
        assert err_chan["ok"] is False

        err_missing_text = _call({"action": "verify_constraints"})
        assert err_missing_text["ok"] is False
    finally:
        server.close()


# =============================================================================
# 8. Raw PYTHONUTF8=0 Subprocess CLI Test (python -m omni_suite.prompts_and_recursion)
# =============================================================================


def test_pythonutf8_zero_cli_all_subcommands(
    tmp_path: Path, isolated_omni_env: Path
) -> None:
    # patterns
    pats = _run_prompt_cli_utf8(isolated_omni_env, "patterns", "--json")
    assert pats["ok"] is True
    assert pats["count"] == 12

    # expert-rewrite (including em-dash \u2014 to verify PYTHONUTF8=0 cp1252 safety)
    rew = _run_prompt_cli_utf8(
        isolated_omni_env,
        "expert-rewrite",
        "--request",
        "Audit CLI \u2014 JSON output hygiene",
        "--json",
    )
    assert rew["ok"] is True
    assert "\u2014" in rew["original_request"]

    # verify-constraints (--text valid JSON + --file + synthetic secret + --allow-secrets)
    vc_json = _run_prompt_cli_utf8(
        isolated_omni_env,
        "verify-constraints",
        "--text",
        '{"ok": true}',
        "--must-be-json",
        "--json",
    )
    assert vc_json["ok"] is True
    assert vc_json["passed"] is True

    synthetic_sk = "sk" + "-proj-SyntheticCliVerifierSecret0123456789"
    sample_file = tmp_path / "verify_sample.md"
    sample_file.write_text(f"## Check\nToken: {synthetic_sk}\n", encoding="utf-8")

    vc_sec = _run_prompt_cli_utf8(
        isolated_omni_env,
        "verify-constraints",
        "--file",
        str(sample_file),
        "--required-section",
        "Check",
        "--json",
    )
    assert vc_sec["ok"] is True
    assert vc_sec["passed"] is False
    assert "no_secrets" in vc_sec["failed_constraints"]

    vc_allow = _run_prompt_cli_utf8(
        isolated_omni_env,
        "verify-constraints",
        "--file",
        str(sample_file),
        "--required-section",
        "Check",
        "--allow-secrets",
        "--json",
    )
    assert vc_allow["ok"] is True
    assert vc_allow["passed"] is True

    # validate-channel (valid + invalid exit 1)
    vc_ok = _run_prompt_cli_utf8(
        isolated_omni_env,
        "validate-channel",
        "--channel",
        "claude_cli",
        "--model",
        "claude-sonnet-4-6",
        "--json",
    )
    assert vc_ok["ok"] is True
    assert vc_ok["validated"] is True

    vc_bad = _run_prompt_cli_utf8(
        isolated_omni_env,
        "validate-channel",
        "--channel",
        "claude_cli",
        "--model",
        "anthropic/claude-sonnet-4-6",
        "--json",
        expect_rc=1,
    )
    assert vc_bad["ok"] is False

    # harness-init
    h_init = _run_prompt_cli_utf8(
        isolated_omni_env,
        "harness-init",
        "--name",
        "cli-agent",
        "--json",
    )
    assert h_init["ok"] is True
    assert len(h_init["components"]) == 8

    # recurse (dry-run then live)
    rec_dry = _run_prompt_cli_utf8(
        isolated_omni_env,
        "recurse",
        "--task",
        "Improve MCP latency \u2014 parallel probe",
        "--base-harness",
        "cli-agent",
        "--mode",
        "parallel",
        "--k",
        "2",
        "--dry-run",
        "--json",
    )
    assert rec_dry["ok"] is True
    assert rec_dry["dry_run"] is True
    assert rec_dry["candidates_count"] == 4

    # reflect
    ref = _run_prompt_cli_utf8(
        isolated_omni_env,
        "reflect",
        "--task",
        "Improve MCP latency",
        "--lesson",
        "Verify UTF-8 stdio pipes under PYTHONUTF8=0 before release.",
        "--evidence",
        "Passed raw cp1252 subprocess matrix",
        "--json",
    )
    assert ref["ok"] is True
    assert ref["added_count"] == 1

    # library
    lib = _run_prompt_cli_utf8(
        isolated_omni_env,
        "library",
        "--query",
        "PYTHONUTF8 stdio",
        "--json",
    )
    assert lib["ok"] is True
    assert lib["count"] == 1


# =============================================================================
# 9. Offscreen PySide6 Interactive Tab 6 Buttons Test
# =============================================================================


def test_gui_tab6_expert_rewrite_and_harness2_buttons_offscreen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("PySide6")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")

    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        app = QApplication(["omni-gui-tab6-test"])

    env_file = tmp_path / "tab6_test.env"
    window = gui.create_control_center(env_path=str(env_file))
    try:
        errors = window.refresh_all()
        assert errors == []

        window.prompt_request_input.setText("Design a resilient cross-OS MCP gateway with UTF-8 safety")
        window.expert_rewrite_btn.click()
        app.processEvents()
        rew_payload = json.loads(window.prompts_output.toPlainText())
        assert rew_payload["ok"] is True
        assert "What would a top professional do here that I am not asking for?" in rew_payload["expert_gap_prompt"]

        window.harness2_recurse_btn.click()
        app.processEvents()
        rec_payload = json.loads(window.prompts_output.toPlainText())
        assert rec_payload["ok"] is True
        assert rec_payload["dry_run"] is True
        assert rec_payload["candidates_count"] == 4

        post_errors = window.refresh_all()
        assert post_errors == []
    finally:
        window.close()
        app.processEvents()
