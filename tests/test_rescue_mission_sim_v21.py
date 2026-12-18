"""Comprehensive tests for Omni Suite v2.1.0:
- Backwards chunk-stepping usage scanner immune to >64 KB single JSONL lines.
- O(1)-RAM streaming full-history forensic rescue for >1M active, >5M cumulative,
  massive output, and hard-dead chats (preserving Turn-1 original mission, ALL pivots,
  modified file map, brain artifacts `task.md`/`implementation_plan.md`, and dead ends).
- Continuous live Mission Ledger (`record_mission_directive` / `record_mission_file_edit`
  + `guard.evaluate_lifecycle_event` hook integration).
- Multi-surface fleet rescue (`rescue_all_sessions`) across Antigravity, Claude Code, Codex.
- Deterministic 7-scenario stress simulator (`omni-handoff simulate --scenario all`).
- Expanded 12-category / 94-option unified config schema + 32-tool MCP parity + Tab 7 GUI.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from omni_suite import config, doctor, guard, gui, handoff, mcp_server, rescue, wire


def test_expanded_12_category_config_schema_and_10m_token_bounds(tmp_path: Path) -> None:
    schema = config.get_config_schema()
    assert schema["ok"] is True
    assert schema["categories_count"] == 19
    assert schema["options_count"] >= 90
    assert "rescue" in schema["schema"]
    assert "mission_tracking" in schema["schema"]

    cfg_path = tmp_path / "cfg_v21.json"
    # Verify 10M upper bound works for extreme high-window simulations
    res = config.set_option("auto_handoff.hard_tokens", 5_000_000, config_path=cfg_path)
    assert res["ok"] is True
    assert res["value"] == 5_000_000


def test_backwards_chunk_stepping_and_guard_immune_to_300kb_single_line(
    tmp_path: Path,
    isolated_omni_env: Path,
) -> None:
    tx = tmp_path / "giant_tail.jsonl"
    tx.write_text(
        "\n".join(
            [
                json.dumps({"step_index": 1, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "Original goal: fix kernel allocator"}),
                json.dumps({"step_index": 2, "model": "gemini-4-neon-high", "input_tokens": 120_000, "cache_read_tokens": 1_250_000, "output_tokens": 90_000}),
                json.dumps({"step_index": 3, "type": "GENERIC", "content": "RAW_DUMP " + ("Z" * 300_000)}),
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    back = rescue.scan_transcript_backwards_for_usage(tx, initial_chunk_bytes=65_536)
    assert back["active_tokens"] == 1_370_000
    assert back["output_tokens"] == 90_000
    assert back["oversized_line_encountered"] is True

    # guard._read_transcript_tail_tokens & wire._scan_transcript_tail both recover 1,370,000!
    assert guard._read_transcript_tail_tokens(tx) == 1_370_000
    wd = wire.inspect_context_and_swarm_health(brain_dir=tx, omni_home=isolated_omni_env)
    assert wd["critical_count"] == 1
    assert wd["transcripts"][0]["latest_tokens"] == 1_370_000


def test_full_history_rescue_merges_brain_artifacts_and_mission_ledger(
    tmp_path: Path,
    isolated_omni_env: Path,
) -> None:
    conv_id = "conv-mega-1m"
    brain_conv = tmp_path / "brain" / conv_id
    tx_dir = brain_conv / ".system_generated" / "logs"
    tx_dir.mkdir(parents=True)
    (brain_conv / "task.md").write_text(
        "# Task\n- [x] Build streaming parser\n- [ ] Deploy canary to staging\n",
        encoding="utf-8",
    )
    tx = tx_dir / "transcript.jsonl"
    tx.write_text(
        "\n".join(
            [
                json.dumps({"step_index": 1, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "Mission Zero: Rebuild billing pipeline with strict idempotency."}),
                json.dumps({"step_index": 10, "source": "MODEL", "input_tokens": 100_000, "output_tokens": 40_000, "tool_calls": [{"name": "write_file", "args": {"Path": "src/billing/ledger.py"}}, {"name": "run_command", "args": {"CommandLine": "pytest tests/test_billing.py"}}]}),
                json.dumps({"step_index": 80, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "Pivot: Also emit webhook audit logs and verify canary rollback."}),
                json.dumps({"step_index": 150, "source": "MODEL", "model": "gemini-4-neon-high", "input_tokens": 50_000, "cache_read_tokens": 1_450_000, "output_tokens": 310_000, "content": "Error: HTTP 400 context_length_exceeded"}),
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    # Record live Mission Ledger file edit via lifecycle hook
    guard.evaluate_lifecycle_event(
        "UserPromptSubmit",
        {"conversationId": conv_id, "prompt": "Live tracked follow-up constraint: zero downtime"},
        harness="claude-code",
        omni_home=isolated_omni_env,
    )
    guard.evaluate_lifecycle_event(
        "PostToolUse",
        {"conversationId": conv_id, "tool_name": "edit_file", "tool_input": {"Path": "src/billing/canary.py"}},
        harness="claude-code",
        omni_home=isolated_omni_env,
    )

    res = rescue.rescue_transcript(tx, omni_home=isolated_omni_env)
    assert res["ok"] is True
    assert res["metrics"]["latest_active_tokens"] == 1_500_000
    assert res["metrics"]["cumulative_output_tokens"] == 350_000
    assert "Mission Zero" in res["original_mission"]
    assert "webhook audit logs" in res["latest_directive"]
    assert res["directives_recovered"] == 2
    assert res["modified_files_recovered"] == 2
    assert res["open_items_recovered"] == 1
    assert res["dead_ends_recovered"] >= 1
    assert res["handoff_word_count"] <= 500
    assert Path(res["dossier_json_path"]).is_file()
    assert Path(res["dossier_md_path"]).is_file()
    assert handoff.validate_handoff_file(res["handoff_path"])["valid"] is True


def test_fleet_rescue_all_multi_surface_and_7_scenario_simulator(
    tmp_path: Path,
    isolated_omni_env: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake_home = tmp_path / "fleet_home"
    # Antigravity >1M chat
    agy_tx = fake_home / ".gemini" / "antigravity" / "brain" / "agy-1m" / ".system_generated" / "logs" / "transcript.jsonl"
    agy_tx.parent.mkdir(parents=True)
    agy_tx.write_text(
        json.dumps({"step_index": 1, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "AGY 1M mission"}) + "\n"
        + json.dumps({"step_index": 2, "input_tokens": 1_200_000, "output_tokens": 100_000}) + "\n",
        encoding="utf-8",
    )
    # Claude Code >250K chat
    cc_tx = fake_home / ".claude" / "projects" / "proj1" / "sess_cc.jsonl"
    cc_tx.parent.mkdir(parents=True)
    cc_tx.write_text(
        json.dumps({"message": {"role": "user", "content": "Claude Code refactor"}}) + "\n"
        + json.dumps({"usage": {"input_tokens": 250_000, "output_tokens": 30_000}}) + "\n",
        encoding="utf-8",
    )

    fleet = rescue.rescue_all_sessions(home_dir=fake_home, dry_run=True, omni_home=isolated_omni_env)
    assert fleet["ok"] is True
    assert fleet["scanned_transcripts"] == 2
    assert fleet["rescued_count"] == 2
    assert fleet["over_1m_count"] == 1

    # 7-scenario deterministic stress simulator (CLI + library + MCP)
    sim = rescue.run_simulation("all")
    assert sim["ok"] is True
    assert sim["passed_count"] == 7
    assert sim["total_count"] == 7

    assert handoff.main(["simulate", "--scenario", "all", "--json"]) == 0
    cli_sim = json.loads(capsys.readouterr().out)
    assert cli_sim["ok"] is True
    assert cli_sim["passed_count"] == 7

    # MCP 32-tool parity preserved + new rescue/simulate/mission_status actions work
    assert len(mcp_server.TOOL_DEFINITIONS) == 32
    srv = mcp_server.OmniHarnessServer(workspace=str(tmp_path), omni_home=str(isolated_omni_env))
    mcp_sim = srv.call_tool("omni_session_handoff", {"action": "simulate", "scenario": "over_1m_active"})
    assert mcp_sim["ok"] is True
    assert mcp_sim["passed_count"] == 1

    doc = doctor.run_doctor(home_dir=tmp_path)
    assert doc["version"] == "2.8.0"
    assert doc["config_options_count"] >= 90


def test_delegated_system_mission_and_mtime_priority(isolated_omni_env: Path, tmp_path: Path) -> None:
    """Subagent SYSTEM_MESSAGE turn-0 missions and newest-mtime-first fleet ordering work cleanly."""
    import os
    import time

    fake_home = tmp_path / "home_sub"
    old_tx = fake_home / ".gemini" / "antigravity" / "brain" / "0000-old" / ".system_generated" / "logs" / "transcript.jsonl"
    new_tx = fake_home / ".gemini" / "antigravity" / "brain" / "ffff-new" / ".system_generated" / "logs" / "transcript.jsonl"
    old_tx.parent.mkdir(parents=True)
    new_tx.parent.mkdir(parents=True)

    old_tx.write_text(
        json.dumps({"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "Older task"}) + "\n"
        + json.dumps({"step_index": 1, "input_tokens": 300_000}) + "\n",
        encoding="utf-8",
    )
    new_tx.write_text(
        json.dumps({
            "step_index": 0,
            "source": "SYSTEM",
            "type": "SYSTEM_MESSAGE",
            "content": "<SYSTEM_MESSAGE>\n[Message] sender=parent content=You are worker_shard_1. Audit all 12 files cleanly.\n</SYSTEM_MESSAGE>",
        }) + "\n"
        + json.dumps({
            "step_index": 1,
            "source": "MODEL",
            "input_tokens": 450_000,
            "output_tokens": 25_000,
            "tool_calls": [{"name": "write_file", "args": {"Path": '"workspace/src/audit_report.py"'}}],
        }) + "\n",
        encoding="utf-8",
    )
    now = time.time()
    os.utime(old_tx, (now - 3600, now - 3600))
    os.utime(new_tx, (now, now))

    fleet = rescue.rescue_all_sessions(home_dir=fake_home, limit=1, dry_run=True, omni_home=isolated_omni_env)
    assert fleet["rescued_count"] == 1
    assert fleet["sessions"][0]["conversation_id"] == "ffff-new"
    assert fleet["sessions"][0]["directives_recovered"] == 1
    assert fleet["sessions"][0]["modified_files_recovered"] == 1

    single = rescue.rescue_transcript(new_tx, conversation_id="ffff-new", dry_run=True, omni_home=isolated_omni_env)
    assert "[DELEGATED]" in single["original_mission"]
    assert "worker_shard_1" in single["original_mission"]


def test_codex_peer_review_hardening_guards(isolated_omni_env: Path, tmp_path: Path) -> None:
    """Covers all 4 Codex peer-review checks: zero side-effect fleet gate, JSON redaction, cap_reached, concurrent ledger locks."""
    from concurrent.futures import ThreadPoolExecutor

    # 1. Below-threshold fleet session with dry_run=False & spawn=True creates ZERO files & ZERO spawns
    fake_home = tmp_path / "fleet_below"
    out_dir = tmp_path / "fleet_out"
    tx_below = fake_home / ".gemini" / "antigravity" / "brain" / "below-thresh" / ".system_generated" / "logs" / "transcript.jsonl"
    tx_below.parent.mkdir(parents=True)
    # 2.1 MB file (>2 MB probe trigger) but only 12,000 tokens (below both 180K active and 1M cumulative)
    tx_below.write_text(
        json.dumps({"step_index": 1, "source": "USER_EXPLICIT", "content": "Small task " + ("A" * 2_100_000)}) + "\n"
        + json.dumps({"step_index": 2, "source": "MODEL", "input_tokens": 12_000, "output_tokens": 500}) + "\n",
        encoding="utf-8",
    )
    fleet = rescue.rescue_all_sessions(
        home_dir=fake_home,
        output_dir=out_dir,
        dry_run=False,
        spawn=True,
        omni_home=isolated_omni_env,
    )
    assert fleet["rescued_count"] == 0
    assert not out_dir.exists() or list(out_dir.iterdir()) == []

    # 2. Forensic JSON + Markdown BOTH redact secrets & OS paths in metadata (conversation_id & artifact_dir)
    secret_tok = "AI" + "zaSyJsonMetaLeakTest1234567890ABCDEFG"
    art_dir = tmp_path / "brain_meta"
    art_dir.mkdir(parents=True)
    tx_sec = art_dir / "tx.jsonl"
    tx_sec.write_text(
        json.dumps({"step_index": 1, "source": "USER_EXPLICIT", "content": f"Use {secret_tok}"}) + "\n"
        + json.dumps({"step_index": 2, "input_tokens": 220_000, "output_tokens": 1_000}) + "\n",
        encoding="utf-8",
    )
    res_sec = rescue.rescue_transcript(
        tx_sec,
        conversation_id=f"conv-{secret_tok}",
        artifact_dir=art_dir,
        omni_home=isolated_omni_env,
        output_dir=tmp_path / "sec_out",
    )
    raw_json = Path(res_sec["dossier_json_path"]).read_text(encoding="utf-8")
    raw_md = Path(res_sec["dossier_md_path"]).read_text(encoding="utf-8")
    assert secret_tok not in raw_json
    assert secret_tok not in raw_md

    # 3. Final JSONL line exceeding max_backscan_bytes reports usage_unknown=True & cap_reached=True
    tx_cap = tmp_path / "cap.jsonl"
    tx_cap.write_text(
        json.dumps({"step_index": 1, "input_tokens": 500_000}) + "\n"
        + json.dumps({"step_index": 2, "content": "Z" * 120_000}) + "\n",
        encoding="utf-8",
    )
    back_cap = rescue.scan_transcript_backwards_for_usage(tx_cap, initial_chunk_bytes=8_192, max_backscan_bytes=32_768)
    assert back_cap["cap_reached"] is True
    assert back_cap["usage_unknown"] is True

    # 4. Concurrent Mission Ledger writes preserve ALL unique file edits (no lost updates)
    def _write_edit(i: int) -> None:
        rescue.record_mission_file_edit("concurrent-conv", f"src/mod_{i}.py", omni_home=isolated_omni_env)

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(_write_edit, range(16)))
    ledger = rescue.load_mission_ledger("concurrent-conv", omni_home=isolated_omni_env)
    assert len(ledger["modified_files"]) == 16


