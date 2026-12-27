"""Tests for Wave 3 clean-room upgrades wired into OmniSuite-Public."""
from __future__ import annotations

import json
from pathlib import Path

from omni_suite import (
    __version__,
    auto_handoff,
    automation,
    bots,
    decoupled,
    doctor,
    guard,
    lineage,
    radar,
    schema_and_audit,
    starter_skills,
    token_telemetry,
)


def test_v212_version_and_hardened_patch_hashlines(tmp_path: Path) -> None:
    assert __version__ == "2.12.0"

    target = tmp_path / "sample.py"
    target.write_text("alpha = 1\nbeta = 2\ngamma = 3\n", encoding="utf-8")

    # Symlink / path traversal jail guard
    try:
        decoupled.resolve_jailed_path(tmp_path, "../outside.py")
        raise AssertionError("Expected PatchSecurityError for path escape")
    except decoupled.PatchSecurityError:
        pass

    # Hashlines format + verified edit
    tagged = decoupled.format_hashlines(target.read_text(encoding="utf-8"))
    assert len(tagged) == 3
    line2_tag = tagged[1].split("|", 1)[0]
    res = decoupled.apply_hashline_edits(
        target,
        tmp_path,
        [{"op": "replace", "anchor": line2_tag, "new_lines": ["beta = 20"]}],
    )
    assert res["ok"] is True
    assert "beta = 20" in target.read_text(encoding="utf-8")

    # Structured patch compiler + hardened V4A apply
    patch_text = decoupled.compile_structured_patch(
        [{"op": "add", "path": "added.txt", "lines": ["hello v2.12"]}]
    )
    applied = decoupled.codex_apply_patch(tmp_path, patch_text)
    assert applied["ok"] is True
    assert (tmp_path / "added.txt").read_text(encoding="utf-8") == "hello v2.12\n"


def test_v212_swarm_worker_handoff_suppression(tmp_path: Path) -> None:
    tx = tmp_path / "worker_transcript.jsonl"
    tx.write_text('{"role":"user","content":"<swarm_worker> assigned #1"}\n', encoding="utf-8")
    res = auto_handoff.execute_auto_handoff(
        surface="antigravity",
        transcript_path=tx,
        active_tokens=190_000,
        omni_home=tmp_path,
        dry_run=True,
    )
    assert res["ok"] is True
    assert res["status"] == "skipped_swarm_worker"
    assert res["spawned"] is False


def test_v212_radar_unlicensed_and_repo_parity(tmp_path: Path) -> None:
    orch = tmp_path / "orch"
    pub = tmp_path / "pub"
    orch.mkdir()
    pub.mkdir()
    assert radar.audit_unlicensed_archive_references(orch) == []
    (orch / "docs" / "claude_code_reference").mkdir(parents=True)
    flagged = radar.audit_unlicensed_archive_references(orch)
    assert len(flagged) == 1 and flagged[0]["category"] == "unlicensed_ref"
    parity = radar.check_omni_repo_parity(orch, pub)
    assert parity["checks"]["orchestrator_exists"] is True
    assert parity["checks"]["public_suite_exists"] is True


def test_lineage_instruction_cache_and_consolidation(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    sub = repo / "pkg"
    sub.mkdir(parents=True)
    (repo / "AGENTS.md").write_text("root instructions\n", encoding="utf-8")
    (sub / "GEMINI.md").write_text("leaf instructions\n", encoding="utf-8")
    found = lineage.discover_hierarchical_instructions(sub / "mod.py", repo)
    assert len(found) == 2

    cache = lineage.InstructionInjectionCache()
    first = cache.select_unseen("s1", found)
    assert len(first) == 2
    assert cache.select_unseen("s1", found) == []

    cons = lineage.consolidate_memory_entries(
        ["Always keep tests deterministic."],
        ["Always keep tests deterministic.", "Prefer stdlib over heavy deps."],
        max_bytes=12_288,
    )
    assert cons["ok"] is True
    assert cons["kept_count"] == 2
    assert cons["skipped_duplicates"] == 1


def test_guard_guardian_reviewer_and_scrubbed_env() -> None:
    rev = guard.GuardianReviewer()
    v1 = rev.assess({"command": "git status"}, max_input_tokens=500, budget_calls=1)
    assert v1.verdict == "allow"
    v2 = rev.assess({"command": "git status"}, max_input_tokens=500, budget_calls=1)
    assert v2.verdict == "prompt" and v2.fail_closed is True

    env = guard.build_scrubbed_child_env({"PATH": "/bin", "MY_API_KEY": "hidden"}, "http://127.0.0.1:9999")
    assert "MY_API_KEY" not in env
    assert env["HTTP_PROXY"] == "http://127.0.0.1:9999"


def test_otel_summary_and_doctor_telemetry_flag(tmp_path: Path) -> None:
    trace_file = tmp_path / "otel.jsonl"
    spans = [
        {"trace_id": "a" * 32, "span_id": "1" * 16, "name": "hook.PreToolUse", "duration_ms": 2300.0, "status": "OK", "attributes": {"hook": "PreToolUse"}},
        {"trace_id": "a" * 32, "span_id": "2" * 16, "name": "tool.read", "duration_ms": 15.0, "status": "OK", "attributes": {"tool": "read"}},
    ]
    trace_file.write_text("\n".join(json.dumps(s) for s in spans) + "\n", encoding="utf-8")

    summary = token_telemetry.summarize_trace_jsonl(trace_file)
    assert summary["total_spans"] == 2
    assert summary["slow_hooks_count"] == 1

    doc = doctor.run_doctor(include_telemetry=True, trace_path=trace_file)
    assert doc["ok"] is True
    assert doc["otel_telemetry"]["slow_hooks_count"] == 1


def test_starter_skills_mcp_manifest_and_agent_sync(tmp_path: Path) -> None:
    sdir = tmp_path / "demo"
    sdir.mkdir()
    smd = sdir / "SKILL.md"
    smd.write_text(
        "---\nname: demo\ndescription: demo skill\nmcp:\n  - name: demo-mcp\n    command: python\n    args: [\"-V\"]\n---\n# Demo\n",
        encoding="utf-8",
    )
    entries = starter_skills.parse_skill_mcp_manifest(smd)
    assert len(entries) == 1 and entries[0]["name"] == "demo-mcp"

    vault = tmp_path / "vault"
    target = tmp_path / "agents"
    vault.mkdir()
    (vault / "architect-reviewer.md").write_text("# arch\n", encoding="utf-8")
    (vault / "debugger.md").write_text("# dbg\n", encoding="utf-8")
    res = starter_skills.sync_curated_agents(vault, target, profile="core", dry_run=True, max_agents=1)
    assert res["ok"] is True and res["synced_count"] == 1 and res["final_count"] == 1


def test_automation_schema_radar_and_bots_wave3(tmp_path: Path) -> None:
    dry = automation.dry_run_trigger_contract("cron", schedule="0 9 * * *", task_template="Daily check")
    assert dry["ok"] is True and dry["dry_run"] is True

    parity = schema_and_audit.verify_polyglot_roundtrip_parity(
        schema_and_audit.DEFAULT_DEMO_SCHEMA,
        {"Finding": {"id": "F1", "severity": "low", "verified": True}},
    )
    assert parity["ok"] is True

    ws = tmp_path / "audit_ws"
    ws.mkdir()
    (ws / "clean.py").write_text("x = 1\n", encoding="utf-8")
    eg = radar.build_authorized_security_evidence_graph(ws, allowed_paths=[ws])
    assert eg["ok"] is True and eg["finding_count"] == 0

    bot_res = bots.create_bot(name="QA Bot", role="Verification", slug="qa-bot", omni_home=tmp_path)
    assert bot_res["ok"] is True
    sched = bots.schedule_bot_routine("qa-bot", "daily-qa", "0 8 * * *", "Run QA", omni_home=tmp_path)
    assert sched["ok"] is True
    contract = bots.build_context_drop_launcher_contract("qa-bot", omni_home=tmp_path)
    assert contract["ok"] is True and contract["schema_version"] == "omni-context-drop/1.0"
