---
name: omni-parallel-boost
description: Accelerate large multi-module tasks safely through parallel task sharding, strict non-overlapping file ownership, and synchronized batch verification.
category: orchestration
license: MIT
---

# Omni Parallel Boost

Split independent workstreams across concurrent agents or tool calls while eliminating merge conflicts, duplicate effort, and stale state through explicit ownership boundaries.

## Sharding Criteria

Parallelize only when subtasks are genuinely independent:
- Separate modules, packages, or test suites with clear interface contracts.
- Parallel read-only investigations (code search, documentation lookup, log inspection, static analysis).
- Independent asset or skill authoring where each worker owns distinct target files.

Keep tasks sequential when steps mutate the same file, share a single mutable database lock, or depend on the output of the previous edit.

## Non-Overlapping Ownership Contract

1. **Assign Explicit File Lists**: Every worker receives an exact list of owned files and an explicit prohibition on editing files outside that list.
2. **Freeze Shared Interfaces First**: Agree on function signatures, JSON schemas, CLI flags, and exported constants before launching parallel workers.
3. **Use Isolated Workspaces When Building**: Give concurrent authors separate git worktrees or isolated temp directories so build caches and artifacts never collide.

## Synchronized Batch Verification

- Once all parallel shards report completion, integrate results centrally and run a unified verification pass (compilation, full test suite, linter, and privacy/release audit).
- Re-check cross-module integration points (imports, CLI dispatch, JSON serialization) that individual shard tests may not exercise alone.
- Keep worker reports concise: include exact modified paths, verification commands run, and measured pass/fail counts.
