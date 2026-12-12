---
name: omni-expert-prompting
description: Pre-task expert-gap prompting ('What would a top professional do here that I am not asking for?'), 12 Omni Prompt Patterns, anti-Goodhart practitioner work framing, <5-file execution slices, and human-in-the-loop Curator Prompt loops.
category: orchestration
license: MIT
---

# Omni Expert Prompting

Before starting any substantial engineering, research, or architecture task, pause and close the gap between a literal user prompt and how a principal-level practitioner actually executes the job.

## Core Pre-Task Expert-Gap Workflow

Before executing a big task, explicitly run the expert-gap check:

> *"Before a big task: 'What would a top professional do here that I am not asking for?' — rewrite the request the way a principal expert executes the job."*

Generate a structured expert rewrite on demand:

- **CLI**: `omni-prompt expert-rewrite --request "<your task>" --role "principal systems engineer" --domain "software engineering" --json`
- **MCP**: `omni_recursive_harness(action="expert_rewrite", request="<your task>")`
- **Pattern Catalog**: `omni-prompt patterns --json` or `omni_recursive_harness(action="patterns")`

Every rewritten request should make explicit:

1. **Concrete Objective & Invariants**: What must become true and what existing contracts must not break.
2. **Unprompted Top-Professional Checks**: Edge cases, security/privacy/secret hygiene, cross-OS UTF-8 portability, error boundaries, idempotency, and deterministic verification plus rollback steps.
3. **Bounded `<5`-File Execution Slice**: Keep each implementation slice focused on fewer than 5 primary files with explicit `Re-plan if:` triggers and a `2`-try anti-thrash stop.
4. **Verifiable Done Criteria**: Real commands, tests, or schema checks that prove completion rather than prose claims.

## The 12 Omni Prompt Patterns

Use `omni-prompt patterns --json` to inspect and apply the 12 built-in reusable prompt patterns:

1. `expert-gap-audit` — Pre-task *"What would a top professional do here that I am not asking for?"* audit and expert request rewriter.
2. `propose-probe-compose` — Harness² task-level contrastive invariant vs domain refinement without ground truth.
3. `experience-reflector` — Harness² harnessing-level evidence-backed lesson extraction into the persistent Improvement Library.
4. `first-principles-architect` — `<5`-file verifiable slice planning with explicit `Re-plan if:` triggers.
5. `adversarial-red-team` — Evidence-first bug, security, UTF-8 encoding, and contract-drift reviewer.
6. `root-cause-debugger` — Falsifiable-hypothesis debugging with a strict `2`-try anti-thrash stop.
7. `curator-handoff-loop` — Human-in-the-loop supervisor prompt paired with `<=500`-word session handoffs and quota snapshots.
8. `multi-model-deliberation` — Structured `KEEP / EXPLORE / CHALLENGE / CORE / SHIFT` multi-model synthesis.
9. `reverse-engineer-triage` — Evidence-bundle static binary, archive, and protocol deconstruction.
10. `spec-to-tdd-ship` — Contract-first TDD with deterministic end-to-end verification checklists.
11. `paper-orchestra-research` — Multi-agent evidence-verified technical paper and report pipeline (gather -> outline -> claim-verified draft -> independent critique -> revision).
12. `scientific-tuning-playbook` — Controlled single-variable ablation discipline, baseline locking, and diagnostic logging before tuning.

## Anti-Goodhart Practitioner Work Framing

Describe the **real practitioner work**, failure modes, and operational evidence — never optimize prompts or harnesses around proxy scores, synthetic grading rubrics, or benchmark leaderboards.

- When `anti_goodhart=True` (default in `omni-prompt expert-rewrite` and `omni-prompt reflect`), proxy framing terms (`benchmark`, `evaluation`, `grader`, `rubric`, `score`, `leaderboard`) trigger explicit `goodhart_warnings` so you can reframe instructions around real-world invariants and verifiable outputs.
- Judge success by real test suites, live probes, clean diffs, and zero regressions rather than self-assigned ratings.

## `<5`-File Execution Slices & Human-in-the-Loop Curator Prompt

Pair expert prompting with disciplined context and handoff boundaries:

1. **Slice before coding**: Split multi-module work into bounded `<5`-file slices with clear ownership so edits stay reviewable and token cache stays warm.
2. **Stop after 2 failed tries**: If two targeted attempts fail to move the failure mode, halt, re-inspect ground truth, or escalate via `root-cause-debugger` / `adversarial-red-team`.
3. **Curator Prompt Loop**: When coordinating across an external advisor or fresh session, combine `curator-handoff-loop` with `omni-handoff create --goal "<objective>" --next-step "<slice>" --json` so the human curator receives a compact `<=500`-word `curator_digest` (objective, active file map, check results, and next bounded prompt) with zero raw logs or secrets.
