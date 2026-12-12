---
name: omni-checkpoints-worktrees
description: Portable Claude Code /rewind checkpoints, isolated Git worktree execution, and durable cross-harness session forking, export, and import via omni-parity and omni_parity_workflow.
category: orchestration
license: MIT
---

# Omni Checkpoints, Worktrees & Session Portability

Use `omni-parity` (`omni_suite.parity`) from the CLI or `omni_parity_workflow` via the `omni-harness` MCP server to bring deterministic code/state rewind, isolated parallel Git worktrees, and portable cross-harness sessions to any agent client.

## 1. File & State Checkpoints (`/rewind` Parity)

Before risky refactors, multi-file migrations, or speculative edits, snapshot target files and optional agent state atomically under `$OMNI_HOME/state/checkpoints/<session_id>/<checkpoint_id>/`:

- **Create a checkpoint** (enforces strict workspace containment; rejects `..` or out-of-workspace paths; prunes oldest beyond `MAX_CHECKPOINTS = 100`):
  - CLI: `omni-parity checkpoint create --workspace . --files src/app.py tests/test_app.py --session main --label "before-refactor" --json`
  - MCP: `omni_parity_workflow(action="checkpoint_create", workspace=".", files=["src/app.py", "tests/test_app.py"], session_id="main", label="before-refactor")`
- **List checkpoints (newest-first)**:
  - CLI: `omni-parity checkpoint list --session main --json`
  - MCP: `omni_parity_workflow(action="checkpoint_list", session_id="main")`
- **Diff current workspace against a checkpoint** (unified diff per snapshotted file):
  - CLI: `omni-parity checkpoint diff --workspace . --checkpoint-id <cp_id> --session main --json`
  - MCP: `omni_parity_workflow(action="checkpoint_diff", workspace=".", checkpoint_id="<cp_id>", session_id="main")`
- **Rewind code, state, or both** (always preview with `--dry-run` first):
  - Modes:
    - `restore_code` — atomically restores snapshotted workspace files only.
    - `restore_state` — returns the stored state snapshot without touching workspace files.
    - `restore_both` — restores workspace files and returns the stored state snapshot.
  - CLI: `omni-parity checkpoint rewind --workspace . --checkpoint-id <cp_id> --mode restore_code --dry-run --json`
  - CLI (apply): `omni-parity checkpoint rewind --workspace . --checkpoint-id <cp_id> --mode restore_both --json`
  - MCP: `omni_parity_workflow(action="checkpoint_rewind", workspace=".", checkpoint_id="<cp_id>", mode="restore_code", dry_run=True)`

## 2. Isolated Git Worktrees for Parallel Agents

Run concurrent feature slices, experiments, or subagent edits in isolated Git worktrees without clobbering the main checkout:

- **Create an isolated worktree** on branch `omni-wt/<name>` under `$OMNI_HOME/worktrees/<repo>/<name>` (validates slug `^[a-z0-9][a-z0-9_-]{0,48}$`):
  - CLI (preview): `omni-parity worktree create --repo . --name feat-auth --base HEAD --dry-run --json`
  - CLI (apply): `omni-parity worktree create --repo . --name feat-auth --base HEAD --json`
  - MCP: `omni_parity_workflow(action="worktree_create", repo_path=".", name="feat-auth", base_ref="HEAD", dry_run=False)`
- **List active worktrees**:
  - CLI: `omni-parity worktree list --repo . --json`
  - MCP: `omni_parity_workflow(action="worktree_list", repo_path=".")`
- **Inspect worktree diff before merging**:
  - CLI: `omni-parity worktree diff --worktree <worktree_path> --base HEAD --json`
  - MCP: `omni_parity_workflow(action="worktree_diff", worktree_path="<worktree_path>", base_ref="HEAD")`
- **Remove a finished worktree** (land or merge commits first; pass `--delete-branch` only when ready to drop `omni-wt/<name>`):
  - CLI: `omni-parity worktree remove --repo . --worktree <worktree_path> --delete-branch --json`
  - MCP: `omni_parity_workflow(action="worktree_remove", repo_path=".", worktree_path="<worktree_path>", delete_branch=True)`

## 3. Durable Cross-Harness Session Forking & Portability

Track, branch, export, and import agent sessions across harnesses (`omni`, `claude-code`, `codex`, `gemini-cli`, `antigravity`, `opencode`, `cursor`) with automatic secret redaction on export:

- **Create & list sessions**:
  - CLI: `omni-parity session create --title "API migration" --harness omni --workspace . --json`
  - CLI: `omni-parity session list --json` (pass `--include-archived` to show archived sessions)
  - MCP: `omni_parity_workflow(action="session_create", title="API migration", harness="omni")` / `action="session_list"`
- **Fork a session** to explore an alternative design while preserving parent history and checkpoint links:
  - CLI: `omni-parity session fork --session-id <sid> --title "API migration (alt)" --json`
  - MCP: `omni_parity_workflow(action="session_fork", session_id="<sid>", new_title="API migration (alt)")`
- **Export & import redacted bundles** (secrets are redacted automatically via `omni_suite.handoff.redact_sensitive_text`):
  - CLI: `omni-parity session export --session-id <sid> --output ./session_bundle.json --json`
  - CLI: `omni-parity session import --bundle ./session_bundle.json --json`
  - MCP: `omni_parity_workflow(action="session_export", session_id="<sid>")` / `action="session_import"`
- **Archive completed sessions**:
  - CLI: `omni-parity session archive --session-id <sid> --json`
  - MCP: `omni_parity_workflow(action="session_archive", session_id="<sid>", archived=True)`

## Operational Best Practices

1. **Checkpoint before multi-file edits**: Snapshot touched files before automated refactors so rollback is one deterministic `checkpoint rewind` away.
2. **One worktree per concurrent writer**: Never let two parallel agents mutate the same working tree; assign each writer its own `omni-wt/<name>` worktree and inspect `worktree diff` before merging.
3. **Always dry-run destructive restores**: Run `checkpoint rewind --dry-run` before overwriting modified files, and verify exported session bundles contain zero credentials before sharing.
