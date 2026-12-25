"""Comprehensive tests for Omni Suite v1.6.0 clean-room cross-harness parity core.

Covers:
1. Checkpoints & Rewind (create, traversal rejection, list, diff, 3-mode rewind + dry_run).
2. Real temporary Git Worktrees (init, create, list, diff, remove in finally:).
3. Independent Non-Interactive Code Review (PASS / WARN / FAIL + commit mode + redacted prompt).
4. Durable Cross-Harness Sessions (create, list, fork, redacted export, import, archive).
5. Live Honest Capability Parity Matrix (12 capabilities: 11 native_omni, 1 cloud_only).
6. All 6 omni-guard Lifecycle Hook Events (PreToolUse, PostToolUse, PreCompact,
   UserPromptSubmit, SessionStart, Stop).
7. Full Streaming Electron .asar Inspector (package.json metadata + capability signals).
8. 30-tool omni-harness stdio MCP (`omni_parity_workflow`), PYTHONUTF8=0 subprocess CLIs,
   and offscreen PySide6 Tab 6 Parity Matrix button verification.
"""

from __future__ import annotations

import io
import json
import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

import pytest

from omni_suite import decoupled, guard, gui, mcp_server, parity

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"


def _synthetic_google_secret() -> str:
    """Construct a synthetic credential string dynamically without embedding literal prefixes."""
    return "AI" + "za" + "SyDummyTestToken0123456789ABCDEFG"


def _synthetic_sk_secret() -> str:
    """Construct a synthetic sk- credential string dynamically without embedding literal prefixes."""
    return "sk" + "-" + "DummyTestSecretKey0123456789ABCDEFG"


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


def _run_git_cmd(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    git_bin = shutil.which("git")
    assert git_bin, "git executable is required for git worktree and review_diff tests"
    return subprocess.run(
        [git_bin, "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )


def _init_temp_git_repo(repo: Path) -> Path:
    """Create a self-contained git repository with an initial commit in tmp_path."""
    repo.mkdir(parents=True, exist_ok=True)
    _run_git_cmd(repo, "init")
    _run_git_cmd(repo, "config", "user.name", "Omni Suite Maintainers")
    _run_git_cmd(repo, "config", "user.email", "maintainers@example.com")
    _run_git_cmd(repo, "config", "commit.gpgsign", "false")
    (repo / "app.py").write_text("def greet() -> str:\n    return 'hello'\n", encoding="utf-8")
    (repo / "README.md").write_text("# Temp Repo\n", encoding="utf-8")
    _run_git_cmd(repo, "add", ".")
    _run_git_cmd(repo, "commit", "-m", "initial commit")
    return repo


def _build_synthetic_asar(path: Path, files: Dict[str, bytes]) -> Path:
    """Build a valid multi-file Electron .asar binary archive."""
    root_files: Dict[str, object] = {}
    payload_parts: List[bytes] = []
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


# =============================================================================
# 1. Checkpoints & Rewind
# =============================================================================


def test_checkpoints_create_traversal_guard_list_diff_and_3_mode_rewind(
    tmp_path: Path, isolated_omni_env: Path
) -> None:
    ws = tmp_path / "cp_workspace"
    ws.mkdir()
    src_file = ws / "src" / "service.py"
    src_file.parent.mkdir(parents=True)
    src_file.write_text("VALUE = 1\nLABEL = 'v1'\n", encoding="utf-8")
    note_file = ws / "notes.txt"
    note_file.write_text("alpha\nbeta\n", encoding="utf-8")

    # Workspace traversal ('..') and outside-workspace absolute paths must be rejected
    outside = tmp_path / "outside_secret.txt"
    outside.write_text("do not snapshot", encoding="utf-8")
    with pytest.raises(ValueError, match="traversal|escapes"):
        parity.checkpoint_create(ws, ["../outside_secret.txt"], session_id="sess-cp", omni_home=isolated_omni_env)
    with pytest.raises(ValueError, match="escapes"):
        parity.checkpoint_create(ws, [str(outside)], session_id="sess-cp", omni_home=isolated_omni_env)

    # Create checkpoint 1 with code + state snapshot (including a file that does not yet exist)
    state_v1 = {"step": 1, "active_plan": ["build", "verify"]}
    cp1 = parity.checkpoint_create(
        ws,
        ["src/service.py", "notes.txt", "ephemeral.txt"],
        session_id="sess-cp",
        label="before-refactor",
        state_snapshot=state_v1,
        omni_home=isolated_omni_env,
    )
    assert cp1["ok"] is True
    assert cp1["session_id"] == "sess-cp"
    assert cp1["file_count"] == 3
    assert cp1["has_state_snapshot"] is True
    cp1_id = cp1["checkpoint_id"]

    # Mutate workspace and create checkpoint 2
    src_file.write_text("VALUE = 2\nLABEL = 'v2'\n", encoding="utf-8")
    (ws / "ephemeral.txt").write_text("created after cp1\n", encoding="utf-8")
    cp2 = parity.checkpoint_create(
        ws,
        ["src/service.py", "notes.txt"],
        session_id="sess-cp",
        label="after-refactor",
        state_snapshot={"step": 2},
        omni_home=isolated_omni_env,
    )
    assert cp2["ok"] is True
    cp2_id = cp2["checkpoint_id"]

    # checkpoint_list returns newest-first
    listed = parity.checkpoint_list(session_id="sess-cp", omni_home=isolated_omni_env)
    assert listed["ok"] is True
    assert listed["count"] == 2
    assert listed["checkpoints"][0]["checkpoint_id"] == cp2_id
    assert listed["checkpoints"][1]["checkpoint_id"] == cp1_id

    # checkpoint_diff computes unified diff lines accurately
    diff_res = parity.checkpoint_diff(ws, cp1_id, session_id="sess-cp", omni_home=isolated_omni_env)
    assert diff_res["ok"] is True
    assert diff_res["changed_count"] == 2
    assert "-VALUE = 1" in diff_res["unified_diff"]
    assert "+VALUE = 2" in diff_res["unified_diff"]
    assert "checkpoint/src/service.py" in diff_res["diffs"]["src/service.py"]
    by_path = {entry["relative_path"]: entry for entry in diff_res["files"]}
    assert by_path["src/service.py"]["status"] == "modified"
    assert by_path["notes.txt"]["status"] == "unchanged"
    assert by_path["ephemeral.txt"]["status"] == "created"

    # Rewind preview with dry_run=True leaves workspace modified
    preview = parity.checkpoint_rewind(
        ws,
        cp1_id,
        mode="restore_both",
        session_id="sess-cp",
        dry_run=True,
        omni_home=isolated_omni_env,
    )
    assert preview["ok"] is True
    assert preview["dry_run"] is True
    assert "src/service.py" in preview["restored_files"]
    assert "ephemeral.txt" in preview["removed_files"]
    assert preview["state_snapshot"] == state_v1
    assert "VALUE = 2" in src_file.read_text(encoding="utf-8")
    assert (ws / "ephemeral.txt").is_file()

    # Mode 1: restore_state only returns state_snapshot without touching code on disk
    st_only = parity.checkpoint_rewind(
        ws,
        cp1_id,
        mode="restore_state",
        session_id="sess-cp",
        omni_home=isolated_omni_env,
    )
    assert st_only["ok"] is True
    assert st_only["mode"] == "restore_state"
    assert st_only["restored_files"] == []
    assert st_only["removed_files"] == []
    assert st_only["state_snapshot"] == state_v1
    assert "VALUE = 2" in src_file.read_text(encoding="utf-8")

    # Mode 2: restore_code restores code & deletes post-checkpoint files, state_snapshot is None
    code_only = parity.checkpoint_rewind(
        ws,
        cp1_id,
        mode="restore_code",
        session_id="sess-cp",
        omni_home=isolated_omni_env,
    )
    assert code_only["ok"] is True
    assert code_only["mode"] == "restore_code"
    assert code_only["state_snapshot"] is None
    assert "src/service.py" in code_only["restored_files"]
    assert "ephemeral.txt" in code_only["removed_files"]
    assert src_file.read_text(encoding="utf-8") == "VALUE = 1\nLABEL = 'v1'\n"
    assert not (ws / "ephemeral.txt").exists()

    # Mode 3: restore_both restores both code and state_snapshot
    src_file.write_text("VALUE = 99\n", encoding="utf-8")
    both = parity.checkpoint_rewind(
        ws,
        cp1_id,
        mode="restore_both",
        session_id="sess-cp",
        omni_home=isolated_omni_env,
    )
    assert both["ok"] is True
    assert both["mode"] == "restore_both"
    assert both["state_snapshot"] == state_v1
    assert src_file.read_text(encoding="utf-8") == "VALUE = 1\nLABEL = 'v1'\n"


# =============================================================================
# 2. Real Temporary Git Worktrees
# =============================================================================


def test_real_git_worktree_create_list_diff_and_cleanup(
    tmp_path: Path, isolated_omni_env: Path
) -> None:
    repo = _init_temp_git_repo(tmp_path / "wt_repo")
    wt_root = tmp_path / "wt_root"
    created_wt_path: Optional[Path] = None

    # Dry-run preview creates nothing on disk
    dry = parity.worktree_create(
        repo,
        "feature-dry",
        worktrees_root=wt_root,
        dry_run=True,
        omni_home=isolated_omni_env,
    )
    assert dry["ok"] is True
    assert dry["dry_run"] is True
    assert dry["created"] is False
    assert dry["branch"] == "omni-wt/feature-dry"
    assert not Path(dry["worktree_path"]).exists()

    try:
        created = parity.worktree_create(
            repo,
            "feature-iso",
            worktrees_root=wt_root,
            omni_home=isolated_omni_env,
        )
        assert created["ok"] is True
        assert created["created"] is True
        assert created["branch"] == "omni-wt/feature-iso"
        created_wt_path = Path(created["worktree_path"])
        assert created_wt_path.is_dir()

        listed = parity.worktree_list(repo)
        assert listed["ok"] is True
        assert listed["count"] >= 2
        omni_wts = [w for w in listed["worktrees"] if w["is_omni_worktree"]]
        assert any(w["branch"] == "omni-wt/feature-iso" for w in omni_wts)

        # Edit tracked file & add untracked file inside the worktree
        (created_wt_path / "app.py").write_text(
            "def greet() -> str:\n    return 'hello worktree'\n",
            encoding="utf-8",
        )
        (created_wt_path / "extra.txt").write_text("isolated file\n", encoding="utf-8")

        diff_res = parity.worktree_diff(created_wt_path)
        assert diff_res["ok"] is True
        assert diff_res["changed_count"] == 2
        assert "app.py" in diff_res["changed_files"]
        assert "extra.txt" in diff_res["untracked_files"]
        assert "+    return 'hello worktree'" in diff_res["diff"]
        # Main repo must remain untouched
        assert "hello worktree" not in (repo / "app.py").read_text(encoding="utf-8")
    finally:
        if created_wt_path is not None and created_wt_path.exists():
            removed = parity.worktree_remove(
                repo,
                created_wt_path,
                force=True,
                delete_branch=True,
            )
            assert removed["ok"] is True
            assert removed["removed"] is True
            assert removed["branch_deleted"] is True

    after_list = parity.worktree_list(repo)
    assert after_list["ok"] is True
    assert not any(w["branch"] == "omni-wt/feature-iso" for w in after_list["worktrees"])


# =============================================================================
# 3. Independent Non-Interactive Code Review (review_diff)
# =============================================================================


def test_review_diff_pass_warn_fail_and_commit_mode(tmp_path: Path) -> None:
    repo = _init_temp_git_repo(tmp_path / "review_repo")

    # 1. Clean repo -> PASS
    clean = parity.review_diff(repo, mode="uncommitted")
    assert clean["ok"] is True
    assert clean["verdict"] == "PASS"
    assert clean["severity_counts"] == {"P0": 0, "P1": 0, "P2": 0}
    assert clean["peer_review_prompt"].strip()

    # 2. Dirty repo with risky pattern + >5 files -> WARN (P1 > 0, P2 > 0, P0 == 0)
    (repo / "risky.py").write_text(
        "import subprocess\n\ndef run(cmd: str) -> None:\n    subprocess.run(cmd, shell=True)\n",
        encoding="utf-8",
    )
    for idx in range(5):
        (repo / f"note_{idx}.txt").write_text(f"doc update {idx}\n", encoding="utf-8")

    warn_res = parity.review_diff(repo, mode="uncommitted", max_files_warn=5, custom_focus="security audit")
    assert warn_res["ok"] is True
    assert warn_res["verdict"] == "WARN"
    assert warn_res["severity_counts"]["P0"] == 0
    assert warn_res["severity_counts"]["P1"] >= 1
    assert warn_res["severity_counts"]["P2"] >= 1
    rules_hit = {f["rule"] for f in warn_res["findings"]}
    assert "risky_shell_true" in rules_hit
    assert "scope_exceeds_max_files" in rules_hit
    assert "security audit" in warn_res["peer_review_prompt"]

    # 3. Dirty repo with Python syntax error + dynamically constructed synthetic secret -> FAIL (P0 > 0)
    # Modify tracked app.py so the synthetic secret appears in `git diff HEAD` and is redacted in peer_review_prompt.
    fake_secret = _synthetic_google_secret()
    (repo / "app.py").write_text(
        f"TOKEN = '{fake_secret}'\ndef greet() -> str:\n    return 'hello'\n",
        encoding="utf-8",
    )
    (repo / "broken.py").write_text(
        "def bad_func(:\n    pass\n",
        encoding="utf-8",
    )
    fail_res = parity.review_diff(repo, mode="uncommitted")
    assert fail_res["ok"] is True
    assert fail_res["verdict"] == "FAIL"
    assert fail_res["severity_counts"]["P0"] >= 2
    fail_rules = {f["rule"] for f in fail_res["findings"]}
    assert "secret_or_pii_detected" in fail_rules
    assert "python_syntax_error" in fail_rules
    # Redaction invariant: raw secret must NEVER appear in peer_review_prompt
    assert fake_secret not in fail_res["peer_review_prompt"]
    assert "[REDACTED" in fail_res["peer_review_prompt"]

    # 4. Commit mode reviews committed HEAD cleanly with non-empty redacted peer_review_prompt
    commit_res = parity.review_diff(repo, mode="commit", commit_ref="HEAD")
    assert commit_res["ok"] is True
    assert commit_res["mode"] == "commit"
    assert commit_res["commit_ref"] == "HEAD"
    assert commit_res["file_count"] >= 2
    assert commit_res["peer_review_prompt"].strip()
    assert fake_secret not in commit_res["peer_review_prompt"]


# =============================================================================
# 4. Durable Cross-Harness Sessions
# =============================================================================


def test_durable_sessions_create_list_fork_redacted_export_import_and_archive(
    tmp_path: Path, isolated_omni_env: Path
) -> None:
    fake_secret = _synthetic_sk_secret()
    created = parity.session_create(
        "Parity Verification Session",
        harness="codex",
        workspace="demo-workspace",
        metadata={"branch": "main", "leak_note": f"key={fake_secret}"},
        omni_home=isolated_omni_env,
    )
    assert created["ok"] is True
    parent_id = created["session_id"]
    assert created["parent_id"] is None

    # Link a checkpoint under parent_id so session_fork picks it up
    ws = tmp_path / "sess_ws"
    ws.mkdir()
    (ws / "main.py").write_text("x = 1\n", encoding="utf-8")
    cp = parity.checkpoint_create(ws, ["main.py"], session_id=parent_id, omni_home=isolated_omni_env)
    assert cp["ok"] is True

    # Fork session -> preserves parent_id, metadata, and checkpoint_link
    forked = parity.session_fork(
        parent_id,
        new_title="Parity Fork Experiment",
        omni_home=isolated_omni_env,
    )
    assert forked["ok"] is True
    child_id = forked["session_id"]
    assert child_id != parent_id
    assert forked["parent_id"] == parent_id
    assert forked["checkpoint_link"]["source_session_id"] == parent_id
    assert forked["checkpoint_link"]["checkpoint_id"] == cp["checkpoint_id"]

    # List active sessions includes both parent and child
    listed = parity.session_list(omni_home=isolated_omni_env)
    assert listed["ok"] is True
    ids = {s["session_id"] for s in listed["sessions"]}
    assert {parent_id, child_id}.issubset(ids)

    # Export parent session -> dynamically constructed synthetic secret MUST be redacted
    export_path = tmp_path / "exported_session.json"
    exported = parity.session_export(parent_id, output_path=export_path, omni_home=isolated_omni_env)
    assert exported["ok"] is True
    assert exported["redacted"] is True
    assert export_path.is_file()
    raw_export_text = export_path.read_text(encoding="utf-8")
    assert fake_secret not in raw_export_text
    assert fake_secret not in json.dumps(exported["bundle"])
    assert "[REDACTED" in raw_export_text

    # Import into a fresh isolated OMNI_HOME -> sanitized & persisted
    import_home = tmp_path / "import_omni_home"
    import_home.mkdir()
    imported = parity.session_import(export_path, omni_home=import_home)
    assert imported["ok"] is True
    assert imported["imported"] is True
    assert imported["title"] == "Parity Verification Session"
    assert fake_secret not in json.dumps(imported)
    imported_list = parity.session_list(omni_home=import_home)
    assert imported_list["count"] == 1

    # Archive parent -> hidden by default, visible with include_archived=True
    archived = parity.session_archive(parent_id, archived=True, omni_home=isolated_omni_env)
    assert archived["ok"] is True
    assert archived["archived"] is True

    active_after = parity.session_list(include_archived=False, omni_home=isolated_omni_env)
    assert parent_id not in {s["session_id"] for s in active_after["sessions"]}
    assert child_id in {s["session_id"] for s in active_after["sessions"]}

    all_after = parity.session_list(include_archived=True, omni_home=isolated_omni_env)
    assert parent_id in {s["session_id"] for s in all_after["sessions"]}


# =============================================================================
# 5. Live Honest Capability Parity Matrix
# =============================================================================


def test_compute_parity_matrix_17_capabilities_honest_classification(
    isolated_omni_env: Path,
) -> None:
    matrix = parity.compute_parity_matrix(omni_home=isolated_omni_env)
    assert matrix["ok"] is True
    assert matrix["capability_count"] == 18
    assert len(matrix["capabilities"]) == 18
    assert matrix["tier_counts"]["native_omni"] == 17
    assert matrix["tier_counts"]["cloud_only"] == 1
    assert matrix["tier_counts"]["peer_delegated"] == 0
    assert "openhands" in matrix["installed_clis"]

    by_id = {cap["id"]: cap for cap in matrix["capabilities"]}
    assert "cloud_hosted_voice_and_vm" in by_id
    assert by_id["cloud_hosted_voice_and_vm"]["status"] == "cloud_only"
    assert by_id["cloud_hosted_voice_and_vm"]["available"] is False
    for native_id in (
        "checkpoints_rewind",
        "git_worktrees",
        "lifecycle_hooks_6_events",
        "independent_code_review",
        "session_fork_export",
        "stuck_detection_and_atomic_condenser",
        "automation_cron_kv_phase_and_critic",
        "acp_protocol_and_risk_rails",
        "cross_surface_auto_wiring_and_rules",
        "desktop_context_and_swarm_watchdog",
        "anti_false_positive_guard_and_omni_linguistics",
    ):
        assert by_id[native_id]["status"] == "native_omni"


# =============================================================================
# 6. All 6 omni-guard Lifecycle Hook Events
# =============================================================================


def test_omni_guard_all_6_lifecycle_events(tmp_path: Path, isolated_omni_env: Path) -> None:
    assert len(guard.LIFECYCLE_EVENTS) == 6
    assert set(guard.LIFECYCLE_EVENTS) == {
        "PreToolUse",
        "PostToolUse",
        "PreCompact",
        "UserPromptSubmit",
        "SessionStart",
        "Stop",
    }

    # 1. PreToolUse: blocks dangerous command, allows safe command
    pre_block = guard.evaluate_lifecycle_event(
        "PreToolUse",
        {"tool_input": {"command": "git push --force origin main"}},
        harness="claude-code",
    )
    assert pre_block["ok"] is True
    assert pre_block["event"] == "PreToolUse"
    assert pre_block["allowed"] is False
    assert pre_block["action"] == "block"
    assert pre_block["exit_code"] == 2

    pre_allow = guard.evaluate_lifecycle_event(
        "BeforeTool",
        {"tool_input": {"command": "pytest -q"}},
        harness="gemini-cli",
    )
    assert pre_allow["event"] == "PreToolUse"
    assert pre_allow["allowed"] is True
    assert pre_allow["exit_code"] == 0

    # 2. PostToolUse: valid .py -> syntax_ok=True vs broken .py -> syntax_ok=False
    valid_py = tmp_path / "valid_mod.py"
    valid_py.write_text("def add(a: int, b: int) -> int:\n    return a + b\n", encoding="utf-8")
    post_ok = guard.evaluate_lifecycle_event(
        "PostToolUse",
        {"tool_input": {"file_path": str(valid_py)}},
    )
    assert post_ok["ok"] is True
    assert post_ok["event"] == "PostToolUse"
    assert post_ok["checked"] is True
    assert post_ok["syntax_ok"] is True
    assert post_ok["exit_code"] == 0
    assert post_ok["diagnostics"] == []

    broken_py = tmp_path / "broken_mod.py"
    broken_py.write_text("def oops(:\n    return 1\n", encoding="utf-8")
    post_bad = guard.evaluate_lifecycle_event(
        "AfterTool",
        {"tool_input": {"file_path": str(broken_py)}},
    )
    assert post_bad["ok"] is True
    assert post_bad["event"] == "PostToolUse"
    assert post_bad["checked"] is True
    assert post_bad["syntax_ok"] is False
    assert post_bad["action"] == "warn"
    assert post_bad["exit_code"] == 0
    assert len(post_bad["diagnostics"]) == 1

    # 3. PreCompact: generates <=500-word dry-run handoff safeguard
    pre_compact = guard.evaluate_lifecycle_event(
        "PreCompact",
        {"goal": "Preserve phase 2 context before compaction", "workspace": str(tmp_path)},
    )
    assert pre_compact["ok"] is True
    assert pre_compact["event"] == "PreCompact"
    assert pre_compact["allowed"] is True
    assert pre_compact["exit_code"] == 0
    assert pre_compact["word_count"] <= 500
    assert pre_compact["handoff"]["dry_run"] is True
    assert pre_compact["handoff_summary"].strip()
    assert len(pre_compact["guidance"]) >= 1

    # 4. UserPromptSubmit: warns on synthetic secret, allows clean prompt
    fake_secret = _synthetic_google_secret()
    ups_warn = guard.evaluate_lifecycle_event(
        "UserPromptSubmit",
        {"prompt": f"Please test with token {fake_secret}"},
    )
    assert ups_warn["ok"] is True
    assert ups_warn["event"] == "UserPromptSubmit"
    assert ups_warn["secrets_detected"] is True
    assert ups_warn["action"] == "warn"
    assert ups_warn["exit_code"] == 0
    assert fake_secret not in ups_warn["redacted_prompt"]

    ups_clean = guard.evaluate_lifecycle_event(
        "UserPromptSubmit",
        {"prompt": "Summarize the test coverage for omni_suite.parity"},
    )
    assert ups_clean["ok"] is True
    assert ups_clean["secrets_detected"] is False
    assert ups_clean["action"] == "allow"
    assert ups_clean["exit_code"] == 0

    # 5. SessionStart
    sess_start = guard.evaluate_lifecycle_event(
        "SessionStart",
        {"session_id": "sess-lifecycle-1"},
        omni_home=isolated_omni_env,
    )
    assert sess_start["ok"] is True
    assert sess_start["event"] == "SessionStart"
    assert sess_start["allowed"] is True
    assert sess_start["exit_code"] == 0
    assert sess_start["session_id"] == "sess-lifecycle-1"
    assert sess_start["timestamp"]

    # 6. Stop
    stop_ev = guard.evaluate_lifecycle_event(
        "Stop",
        {"session_id": "sess-lifecycle-1"},
        omni_home=isolated_omni_env,
    )
    assert stop_ev["ok"] is True
    assert stop_ev["event"] == "Stop"
    assert stop_ev["allowed"] is True
    assert stop_ev["exit_code"] == 0
    assert stop_ev["timestamp"]


# =============================================================================
# 7. Full Streaming Electron .asar Inspector
# =============================================================================


def test_full_streaming_inspect_asar_metadata_and_capability_signals(tmp_path: Path) -> None:
    pkg_json = json.dumps(
        {
            "name": "omni-demo-electron",
            "version": "2.11.1",
            "main": "dist/main.js",
            "dependencies": {"zod": "^3.23.0", "ws": "^8.18.0"},
            "devDependencies": {"typescript": "^5.6.0"},
            "scripts": {"build": "tsc", "start": "electron .", "test": "vitest"},
        }
    ).encode("utf-8")

    main_js = (
        b"const { ipcMain } = require('electron');\n"
        b"ipcMain.handle('omni:run', async () => ({ jsonrpc: '2.0', method: 'tools/list' }));\n"
        b"function registerTool(def) { return def.inputSchema; }\n"
    )
    preload_js = (
        b"const { contextBridge, ipcRenderer } = require('electron');\n"
        b"contextBridge.exposeInMainWorld('omniApi', {\n"
        b"  invoke: (ch, p) => ipcRenderer.invoke(ch, p),\n"
        b"  hooks: ['PreToolUse', 'PostToolUse', 'PreCompact'],\n"
        b"});\n"
    )
    mcp_chunk = (
        b"// modelcontextprotocol adapter\n"
        b"export const mcpServers = { core: { method: 'tools/call', tool_input: {} } };\n"
        + (b"// padding line for largest_files ranking\n" * 40)
    )

    asar_path = _build_synthetic_asar(
        tmp_path / "full_app.asar",
        {
            "package.json": pkg_json,
            "dist/main.js": main_js,
            "dist/preload.js": preload_js,
            "dist/mcp_bridge.mjs": mcp_chunk,
            "assets/readme.md": b"# Demo App\n",
        },
    )

    res = decoupled.inspect_asar(asar_path, list_only=True, full_scan=True)
    assert res["ok"] is True
    assert res["kind"] == "electron_asar"
    assert res["file_count"] == 5
    assert res["total_payload_bytes"] > 0
    assert res["payload_executed"] is False

    # extension_counts
    assert res["extension_counts"][".js"] == 2
    assert res["extension_counts"][".json"] == 1
    assert res["extension_counts"][".mjs"] == 1
    assert res["extension_counts"][".md"] == 1

    # largest_files ordered descending
    largest = res["largest_files"]
    assert len(largest) == 5
    assert largest[0]["path"] == "dist/mcp_bridge.mjs"
    assert largest[0]["size"] >= largest[1]["size"]

    # package_metadata
    meta = res["package_metadata"]
    assert meta is not None
    assert meta["name"] == "omni-demo-electron"
    assert meta["version"] == "2.11.1"
    assert meta["main"] == "dist/main.js"
    assert meta["dependencies_count"] == 2
    assert meta["scripts"] == ["build", "start", "test"]

    # capability_signals
    sig = res["capability_signals"]
    assert sig["full_scan_complete"] is True
    assert sig["bytes_scanned"] > 0
    assert sig["ipc_channels"] >= 3
    assert sig["mcp_refs"] >= 3
    assert sig["hook_refs"] >= 3
    assert sig["tool_refs"] >= 3


# =============================================================================
# 8. MCP (32 tools), PYTHONUTF8=0 CLI Subprocesses, & Offscreen Tab 6 GUI
# =============================================================================


def test_mcp_harness_32_tools_omni_parity_workflow_stdio(
    tmp_path: Path, isolated_omni_env: Path
) -> None:
    ws = tmp_path / "mcp_v18_ws"
    ws.mkdir()
    (ws / "sample.py").write_text("X = 1\n", encoding="utf-8")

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
        assert any(t["name"] == "omni_parity_workflow" for t in tools)

        def _call(arguments: Dict[str, Any]) -> Dict[str, Any]:
            resp = server.handle_jsonrpc(
                {
                    "jsonrpc": "2.0",
                    "id": 30,
                    "method": "tools/call",
                    "params": {"name": "omni_parity_workflow", "arguments": arguments},
                }
            )
            assert resp is not None
            return json.loads(resp["result"]["content"][0]["text"])

        mat = _call({"action": "parity_matrix"})
        assert mat["ok"] is True
        assert mat["capability_count"] == 18
        assert mat["tier_counts"]["native_omni"] == 17
        assert mat["tier_counts"]["cloud_only"] == 1

        cp_create = _call(
            {
                "action": "checkpoint_create",
                "params": {"files": ["sample.py"], "session_id": "mcp-cp", "label": "init"},
            }
        )
        assert cp_create["ok"] is True
        cp_list = _call({"action": "checkpoint_list", "params": {"session_id": "mcp-cp"}})
        assert cp_list["ok"] is True
        assert cp_list["count"] == 1

        s_create = _call({"action": "session_create", "params": {"title": "MCP Session"}})
        assert s_create["ok"] is True
        s_fork = _call(
            {
                "action": "session_fork",
                "params": {"session_id": s_create["session_id"], "new_title": "MCP Fork"},
            }
        )
        assert s_fork["ok"] is True
        assert s_fork["parent_id"] == s_create["session_id"]

        bad = _call({"action": "nonexistent_parity_action"})
        assert bad["ok"] is False
        assert "unknown" in bad["error"].lower()
    finally:
        server.close()


def test_pythonutf8_zero_cli_parity_and_guard_session_start(
    tmp_path: Path, isolated_omni_env: Path
) -> None:
    env = _cp1252_env(isolated_omni_env)
    ws = tmp_path / "cli_parity_ws"
    ws.mkdir()
    (ws / "demo.py").write_text("MSG = 'em-dash \u2014 ok'\n", encoding="utf-8")

    def _run_cli(module: str, args: List[str], *, stdin_text: Optional[str] = None) -> Dict[str, Any]:
        proc = subprocess.run(
            [sys.executable, "-m", module, *args],
            input=stdin_text.encode("utf-8") if stdin_text is not None else None,
            capture_output=True,
            text=False,
            env=env,
            check=False,
        )
        stderr_txt = proc.stderr.decode("utf-8", errors="replace")
        assert proc.returncode == 0, f"{module} {args} failed ({proc.returncode}): {stderr_txt}"
        return json.loads(proc.stdout.decode("utf-8"))

    # 1. omni-parity matrix
    mat = _run_cli("omni_suite.parity", ["matrix", "--json"])
    assert mat["ok"] is True
    assert mat["capability_count"] == 18

    # 2. omni-parity checkpoint create & list
    cp_c = _run_cli(
        "omni_suite.parity",
        [
            "checkpoint",
            "create",
            "--workspace",
            str(ws),
            "--files",
            "demo.py",
            "--session-id",
            "cli-sess",
            "--label",
            "cli \u2014 snapshot",
            "--json",
        ],
    )
    assert cp_c["ok"] is True
    cp_l = _run_cli("omni_suite.parity", ["checkpoint", "list", "--session-id", "cli-sess", "--json"])
    assert cp_l["ok"] is True
    assert cp_l["count"] == 1

    # 3. omni-parity session create & list
    s_c = _run_cli("omni_suite.parity", ["session", "create", "--title", "CLI \u2014 Session", "--json"])
    assert s_c["ok"] is True
    s_l = _run_cli("omni_suite.parity", ["session", "list", "--json"])
    assert s_l["ok"] is True
    assert s_l["count"] >= 1

    # 4. omni-guard --event SessionStart --json
    g_start = _run_cli(
        "omni_suite.guard",
        ["--event", "SessionStart", "--json"],
        stdin_text=json.dumps({"session_id": "cli-guard-start"}),
    )
    assert g_start["ok"] is True
    assert g_start["event"] == "SessionStart"
    assert g_start["allowed"] is True


def test_gui_tab6_parity_matrix_button_offscreen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("PySide6")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")

    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        app = QApplication(["omni-gui-tab6-parity-test"])

    env_file = tmp_path / "tab6_parity.env"
    window = gui.create_control_center(env_path=str(env_file))
    try:
        errors = window.refresh_all()
        assert errors == []

        window.parity_matrix_btn.click()
        app.processEvents()
        payload = json.loads(window.prompts_output.toPlainText())
        assert payload["ok"] is True
        assert payload["capability_count"] == 18
        assert payload["tier_counts"]["native_omni"] == 17
        assert payload["tier_counts"]["cloud_only"] == 1
        assert "Parity Matrix ready" in window.prompts_status_lbl.text()

        post_errors = window.refresh_all()
        assert post_errors == []
    finally:
        window.close()
        app.processEvents()
