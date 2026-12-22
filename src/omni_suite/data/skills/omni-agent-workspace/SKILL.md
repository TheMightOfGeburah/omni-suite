---
name: omni-agent-workspace
description: Universal clean-room developer-agent workspace covering headless Web UI/server & remote attach, isolated PR worktree review, granular tool allow/deny policies & multi-dir containment, versioned Canvas artifacts, unified token/cost stats, shell completions, and verified plugin bundles.
---

# Omni Agent Workspace (`omni-workspace`)

Use `omni-workspace` to unify cross-surface coding-agent workflows (headless serve/attach, PR review, scoped tool policies, versioned Canvas artifacts, analytics, shell completions, and verified plugins) with zero third-party runtime dependencies.

## Core Capabilities
- **Headless Server & Remote Attach**: `omni-workspace serve --port 8787` launches a local HTTP API + dark Web UI (`/api/health`, `/api/stats`, `/api/canvas`, `/api/parity`); `omni-workspace attach http://127.0.0.1:8787 --json` connects from any terminal.
- **Granular Tool & Directory Scoping**: `omni-workspace policy --tool shell --arg "git status" --allow "shell(git *)" --deny "shell(rm *)" --json` enforces deny-first tool rules alongside symlink/traversal-safe multi-directory containment.
- **Versioned Canvas Artifacts**: `omni-workspace canvas save|list|diff|rollback` manages immutable local document/code revisions with unified diffs and Python/JSON syntax checks.
- **Isolated PR Worktree Review**: `omni-workspace pr <number> --json` emits a clean `omni-wt/pr-<n>` inspection + deterministic diff review + AST purity plan.
- **Unified Analytics & Shell Completions**: `omni-workspace stats --json` aggregates compression telemetry, bot usage, and canvas/CLI state; `omni-workspace completion --shell powershell|bash|zsh` outputs native completions for all 31 CLIs.
- **Rights & Purity-Verified Plugins**: `omni-workspace plugin verify|register|list` runs `omni-guard --inspect-rights` + `--audit-purity` before activating local plugin bundles.
