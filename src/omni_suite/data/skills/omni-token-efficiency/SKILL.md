---
name: omni-token-efficiency
description: Reduce prompt and tool-output token burn using lossless command compression, context budgets, and telemetry benchmarks.
category: core
license: MIT
---

# Omni Token Efficiency

Large test logs, build traces, and bloated MCP tool schemas quickly exhaust model context windows. Use Omni Suite's lossless reduction pipeline to keep high-signal evidence in context while preserving full raw logs on disk.

## Lossless Command Compression

- Wrap noisy commands with `omni-run -- <command>` instead of dumping unfiltered build, install, or test output into the conversation.
- Short, clean output passes through verbatim; verbose output or ANSI-heavy streams are compressed while the exact raw transcript is saved under `$OMNI_HOME/state/cmd_logs/`.
- When a failure occurs, inspect the preserved error tail and read the raw log file only for the exact lines needed.

## Token Telemetry and Budgeting

- Measure compression effectiveness on representative workloads with `omni-tokens bench --json`.
- Review cumulative token savings with `omni-tokens stats --json`.
- Avoid repeating full file reads when targeted line ranges or AST symbol lookups (`omni-harness`) answer the question directly.

## Context Hygiene Rules

1. Prefer `omni-mcp-profile search <query>` (zero-spawn BM25 cache search) before spawning MCP servers.
2. Keep active tool definitions lean with `omni-gateway` in compact mode (`OMNI_ORCHESTRATOR_MODE=gateway`, `OMNI_META_COMPACT=1`).
3. Summarize multi-file investigations into concise notes or persistent memory entries rather than re-reading unchanged files across turns.
4. Never strip error messages, stack traces, or exit codes when summarizing failures; always keep the exact failing assertion or command exit status.
