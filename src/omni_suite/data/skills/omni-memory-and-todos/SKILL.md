---
name: omni-memory-and-todos
description: Persist verified architecture facts, session notes, and structured task lists across agent restarts using Omni Harness memory and TODO tools.
category: core
license: MIT
---

# Omni Memory and TODOs

Use the portable memory and TODO primitives in `omni-harness` (`omni_suite.harness_engine`) to carry durable facts and multi-step execution state cleanly across sessions without polluting the project repository.

## Storage Layout

All state lives under `$OMNI_HOME` (default `~/.omni-suite`), keeping working repositories clean:

- `$OMNI_HOME/memory/` — Append-only JSONL and Markdown notes for durable facts, verified commands, and architectural decisions.
- `$OMNI_HOME/state/todos.json` — Atomically written task checklist tracking `id`, `title`, and `status` (`pending`, `in_progress`, `done`, `blocked`).
- `$OMNI_HOME/skills/` — Installed on-demand `SKILL.md` playbooks managed with `omni-skills`.

## Best Practices for Persistent Memory

1. **Recall first**: Search existing memory entries before rediscovering build steps, port layouts, or recurring pitfalls.
2. **Store verified facts only**: Record decisions and environment details after confirming them with real file reads or command runs.
3. **Tag consistently**: Add concise tags (`architecture`, `mcp`, `testing`, `release`) so keyword recall remains sharp.
4. **Never store secrets**: Do not write API keys, tokens, passwords, or personal user data into memory logs or TODO files.

## Structured TODO Hygiene

- Break multi-file work into 3 to 8 clear, verifiable steps with explicit completion criteria.
- Update task statuses incrementally as each step finishes rather than waiting until the end of a long run.
- Use atomic replacement or append operations so concurrent reads never observe partially written JSON.
