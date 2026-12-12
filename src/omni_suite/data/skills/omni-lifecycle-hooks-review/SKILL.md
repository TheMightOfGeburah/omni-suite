---
name: omni-lifecycle-hooks-review
description: Six-event deterministic lifecycle hooks (PreToolUse, PostToolUse, PreCompact, UserPromptSubmit, SessionStart, Stop), independent P0/P1/P2 code review (codex review parity), and live capability parity matrix via omni-guard and omni-parity.
category: engineering
license: MIT
---

# Omni Lifecycle Hooks, Independent Code Review & Parity Matrix

Combine `omni-guard` (`omni_suite.guard`) and `omni-parity` (`omni_suite.parity`) to enforce deterministic 6-event lifecycle safeguards, run non-interactive `P0`/`P1`/`P2` code reviews (`codex review` parity), and audit live cross-harness capabilities honestly.

## 1. Six-Event Deterministic Lifecycle Hooks (`omni-guard`)

`omni-guard` supports six standardized lifecycle events (`LIFECYCLE_EVENTS`) across harnesses (`claude-code`, `gemini-cli`, `codex`, `cursor`, `generic`):

1. **`PreToolUse`** (also accepts `BeforeTool`): Evaluates shell commands against built-in and custom `$OMNI_HOME/guard_rules.json` safety rules; exits `2` on `block` and `0` on `allow`/`warn`.
2. **`PostToolUse`** (also accepts `AfterTool`): Inspects modified `file_path`/`path` targets from the hook payload and runs instant pure-stdlib syntax verification (`.py` via `ast.parse`, `.json` via `json.loads`, `.toml` via `tomllib.loads`), returning `syntax_ok` and structured `diagnostics` (`exit_code=0`).
3. **`PreCompact`**: Lazily invokes `omni_suite.handoff.generate_phase_handoff(..., dry_run=True)` to emit structured pre-compaction preservation guidance and a `<=500`-word dry-run handoff summary before context compaction drops details.
4. **`UserPromptSubmit`**: Scans outgoing user prompt payloads through `handoff.redact_sensitive_text` and raises `action="warn"` whenever unredacted API keys, tokens, or secrets are detected.
5. **`SessionStart`**: Emits a clean session initialization receipt (`allowed=True`, `exit_code=0`).
6. **`Stop`**: Emits a clean session teardown receipt (`allowed=True`, `exit_code=0`).

### Lifecycle Hook Commands

- Evaluate a hook JSON payload on stdin for any event:
  - `echo '{"tool_input":{"command":"git push --force origin main"}}' | omni-guard --harness claude-code --event PreToolUse --json`
  - `echo '{"tool_input":{"file_path":"src/app.py"}}' | omni-guard --harness claude-code --event PostToolUse --json`
  - `echo '{"goal":"Ship auth refactor"}' | omni-guard --harness claude-code --event PreCompact --json`
  - `echo '{"prompt":"Check my config"}' | omni-guard --harness generic --event UserPromptSubmit --json`
- Preview or install hooks across detected clients (with automatic timestamped backups):
  - `omni-guard install-hooks --clients auto --dry-run --json`
  - `omni-guard install-hooks --clients auto --json`

Omitting `--event` preserves full backward-compatible `PreToolUse` evaluation.

## 2. Independent Non-Interactive Code Review (`codex review` Parity)

Run deterministic, offline-capable code review before committing or merging without requiring a separate interactive session:

- **Review modes**:
  - `--mode uncommitted`: inspects unstaged, staged, and untracked changes in the working tree.
  - `--mode base --base main`: inspects changes relative to a base branch or ref.
  - `--mode commit --commit HEAD`: inspects a specific commit diff.
- **Deterministic severity checks**:
  - **`P0` (Blocker -> verdict `FAIL`)**: Secret/PII leak detection (reusing `handoff.redact_sensitive_text`) and syntax validation failures in changed `.py` (`ast.parse`), `.json` (`json.loads`), or `.toml` (`tomllib.loads`) files.
  - **`P1` (High risk -> verdict `WARN`)**: Risky code patterns including `eval(`, `exec(`, `shell=True`, bare `except:`, and global TLS bypass (`NODE_TLS_REJECT_UNAUTHORIZED=0`).
  - **`P2` (Maintainability -> verdict `WARN`)**: Oversized slice warnings (`> max_files_warn`, default `5` files) and modified source files lacking corresponding test changes.
- **Structured output**: Returns `ok`, `mode`, `files_changed`, `severity_counts` (`P0`, `P1`, `P2`), `findings`, `verdict` (`PASS`, `WARN`, or `FAIL`), and a ready-to-use `peer_review_prompt` for optional peer LLM escalation via `omni-bridge`.

### Code Review Commands

- CLI (uncommitted changes): `omni-parity review --repo . --mode uncommitted --json`
- CLI (against base branch): `omni-parity review --repo . --mode base --base main --json`
- CLI (single commit): `omni-parity review --repo . --mode commit --commit HEAD --json`
- MCP: `omni_parity_workflow(action="review_diff", repo_path=".", mode="uncommitted")`

## 3. Honest Live Capability Parity Matrix

Audit what Omni Suite implements natively versus what delegates to installed peer CLIs (`claude`, `codex`, `gemini`, `agy`, `opencode`, `hermes`) or remains vendor cloud-only:

- **CLI**: `omni-parity matrix --json`
- **MCP**: `omni_parity_workflow(action="parity_matrix")`

The matrix inspects live CLI availability via `shutil.which` and classifies all 12 core agent-harness capabilities (`cas_edits_v4a_patch`, `mcp_gateway_token_opt`, `checkpoints_rewind`, `git_worktrees`, `lifecycle_hooks_6_events`, `independent_code_review`, `session_fork_export`, `adaptive_compaction_handoff`, `recursive_harness2_ifeval`, `desktop_cua_senses`, `browser_dom_cdp`, `cloud_hosted_voice_and_vm`) honestly as `native_omni`, `peer_delegated`, or `cloud_only` — never claiming cloud-hosted vendor features as local capabilities.
