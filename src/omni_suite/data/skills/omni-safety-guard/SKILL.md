---
name: omni-safety-guard
description: Enforce portable pre-execution command safety rules across agent harnesses with omni-guard to block destructive commands, TLS bypasses, and secret leaks.
category: core
license: MIT
---

# Omni Safety Guard

`omni-guard` (`omni_suite.guard`) evaluates shell commands and harness hook JSON payloads before execution, blocking high-risk operations and warning on destructive git workflows.

## Built-In Safety Rules

- `no-destructive-rm-root` (block): Stops recursive forced deletion of root, home, or drive directories.
- `no-force-push-main` (block): Blocks force-pushing directly to `main` or `master`.
- `no-hard-reset-blind` (warn): Flags `git reset --hard`, `git clean -fd`, and blind working-tree discards so you inspect status first.
- `no-secret-echo` (block): Prevents printing secret environment variables or reading private key files to stdout.
- `no-tls-disable-global` (block): Blocks disabling TLS verification globally (`NODE_TLS_REJECT_UNAUTHORIZED=0`, `curl -k`, etc.).
- `no-pipe-curl-sh` (block): Blocks piping remote downloads directly into a shell (`curl ... | sh`, `irm ... | iex`).

## Daily Operations

- Inspect active rules: `omni-guard --list-rules --json`
- Test a command without executing it: `omni-guard --test-command "git push --force origin main" --json`
- Initialize a customizable rules file at `$OMNI_HOME/guard_rules.json`: `omni-guard --init-rules`
- Wire pre-tool hooks across supported clients (`gemini-cli`, `claude-code`, `codex`, `cursor`) with automatic timestamped backups:
  `omni-guard install-hooks --clients auto --dry-run --json`

## Custom Rules Discipline

- Add project-specific regex rules in `$OMNI_HOME/guard_rules.json` rather than editing source code.
- Prefer `"block"` for irreversible or security-critical actions and `"warn"` for operations that require confirmation.
- Never disable TLS or secret-leak protections to work around a local certificate or auth issue; fix the root cause instead.
