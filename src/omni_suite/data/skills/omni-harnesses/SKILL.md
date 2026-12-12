---
name: omni-harnesses
description: Maintain cross-harness parity across Claude Code, Codex, Gemini CLI, Antigravity, OpenCode, and Hermes using portable V4A patches, skills, hooks, and instruction files.
category: orchestration
license: MIT
---

# Omni Harnesses Parity

Keep workflows, rules, skills, and tool patches portable across Claude Code, OpenAI Codex CLI, Gemini CLI, Antigravity, OpenCode, and Hermes so switching harnesses never breaks repository conventions.

## Cross-Client Configuration Matrix

- **MCP Configs**: Audit all detected clients read-only via `omni-mcp-profile audit --json` and wire servers safely with `omni-setup --dry-run` before writing.
- **Safety Hooks**: Install portable `omni-guard` hooks across `gemini-cli`, `claude-code`, `codex`, and `cursor` with `omni-guard install-hooks --clients auto --dry-run`.
- **Skills Distribution**: Install verified MIT playbooks into every client directory using `omni-skills install --clients all --pack core` or `--pack full`.

## Portable Editing & Instruction Sync

1. **V4A Patch Parity**: Use `omni_codex_apply_patch` (or atomic CAS edits in `omni-harness`) for deterministic multi-hunk diffs that work identically across harnesses regardless of native edit tool quirks.
2. **Instruction Files (`AGENTS.md`, `CLAUDE.md`, `GEMINI.md`)**: Keep canonical repository build, test, and style guidance in `AGENTS.md` (following the open `agents-md` standard) and keep client-specific instruction files synchronized without diverging rules.
3. **Zero Hardcoded Paths**: Reference `$OMNI_HOME`, workspace-relative paths, and environment variables instead of OS-specific user home directories.

## Verification Checklist

- Run `omni-doctor --json` to confirm detected clients, runtimes, and CLI entrypoints.
- Run `omni-skills verify --json` after adding or syncing any custom `SKILL.md`.
- Keep provider credentials exclusively in environment variables or gitignored `$OMNI_HOME/.env`.
