---
name: omni-recursive-harness
description: Harness2-inspired two-level recursive agent harnessing across 8 editable components with contrastive Propose-Probe-Compose recursion, persistent Improvement Library reflection, and strict channel+model validation.
category: orchestration
license: MIT
---

# Omni Recursive Harness

Systematically evolve agent harnesses over time using a clean-room MIT implementation of two-level recursive agent harnessing inspired by Google Research Harness² (`https://github.com/google-research/harness2`, arXiv:2610.14224, Apache-2.0).

Use `omni-prompt` (`omni_suite.prompts_and_recursion`) from the CLI or `omni_recursive_harness` through `omni-harness` MCP.

## The 8 Editable Harness Components

Every versioned harness snapshot tracks eight explicit, diffable components stored atomically under `$OMNI_HOME/state/harness2/harnesses/<name>.json`:

1. `system_prompt` — Core role instructions, invariants, and practitioner work framing.
2. `guardrails` — Safety boundaries, secret hygiene, anti-Goodhart checks, and destructive-action blocks.
3. `memory` — Durable cross-session state conventions and recall triggers.
4. `skills` — On-demand domain playbooks and `SKILL.md` routing rules.
5. `tool_guidance` — When and how to invoke MCP tools, compression wrappers, and fallback paths.
6. `scripts` — Deterministic verification, build, and audit scripts.
7. `subagents` — Scoped worker roles, file ownership boundaries, and review handoffs.
8. `plugins` — External MCP servers, hooks, and channel adapters.

Initialize or inspect a snapshot:

- **CLI**: `omni-prompt harness-init --name default --json`
- **MCP**: `omni_recursive_harness(action="harness_init", name="default")`

## Level 1: Task-Level Contrastive `Propose -> Probe -> Compose`

Improve a harness on real tasks without requiring ground-truth test labels by contrasting candidate harness edits and composing only the strongest verified changes:

- **Parallel Exploration (`--mode parallel`)**: Proposes `k` general/invariant candidates plus `k` domain-specific candidates (`2*k` total), probes contrastive behavioral signals, and composes a single `version + 1` harness with explicit `component_diffs`. Use parallel mode for wider exploration across uncertain solution spaces.
- **Sequential Refinement (`--mode sequential`)**: Chains `k` successive `Propose -> Probe -> Compose` iterations, carrying accumulated probe observations forward into each step. Use sequential mode for deeper, iterative refinement of a focused failure mode.

Run dry-run previews before persisting changes:

- **CLI**: `omni-prompt recurse --task "<objective>" --mode parallel --k 2 --dry-run --json`
- **CLI (deep refinement)**: `omni-prompt recurse --task "<objective>" --mode sequential --k 3 --json`
- **MCP**: `omni_recursive_harness(action="recurse", task="<objective>", mode="parallel", k=2, dry_run=True)`

Persisted runs write an auditable ledger under `$OMNI_HOME/state/harness2/runs/<run_id>.json` and automatically retrieve relevant prior lessons from the Improvement Library.

## Level 2: Harnessing-Level Experience Reflector & Improvement Library

After a real execution or recursion run, distill **evidence-backed lessons** into the persistent Improvement Library (`$OMNI_HOME/state/harness2/library/improvement_library.json`) so future runs start smarter:

- **Record lessons**: `omni-prompt reflect --task "<task>" --lesson "<concrete verified lesson>" --evidence "<command or test proof>" --domain "<domain>" --json`
- **Query library**: `omni-prompt library --query "<keywords>" --limit 10 --json`
- **MCP**: `omni_recursive_harness(action="reflect", ...)` and `omni_recursive_harness(action="library", query="...")`

Keep lessons grounded in observed root causes and real verification output; avoid Goodhart proxy terms (`benchmark`, `evaluation`, `grader`, `rubric`, `score`, `leaderboard`).

## Strict Channel + Model ID Validation

Prevent runtime failures caused by mixing bare model names and provider-prefixed IDs across harnesses (`antigravity`, `claude_cli`, `codex`, `opencode`, `gemini_cli`, `router`):

- **CLI**: `omni-prompt validate-channel --channel opencode --model openai/gpt-5.4 --json`
- **CLI**: `omni-prompt validate-channel --channel claude_cli --model claude-sonnet-4-6 --json`
- **MCP**: `omni_recursive_harness(action="validate_channel", channel="opencode", model="openai/gpt-5.4")`

Validation enforces:
- `opencode` requires a provider-prefixed `provider/model` identifier (non-empty provider and model separated by `/`).
- `claude_cli` requires a bare model ID (rejects provider-prefixed `/` strings).
- Unknown channels and empty model strings fail fast before launching subagents or recursive loops.
