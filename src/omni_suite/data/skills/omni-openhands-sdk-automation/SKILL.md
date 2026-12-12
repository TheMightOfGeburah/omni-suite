---
name: omni-openhands-sdk-automation
description: OpenHands-inspired agent loop resilience, atomic event-view condensing, 4-tier shell risk rails, cron/webhook automation with scoped KV state, best-effort phase reporting, and deterministic critic refinement.
category: orchestration
license: MIT
triggers: [stuck, loop, condense, automation, cron, webhook, kv, critic, risk]
---

# Omni OpenHands SDK & Automation Playbook

Build resilient, bounded, auditable autonomous workflows using clean-room MIT primitives inspired by the OpenHands Software Agent SDK (`https://github.com/OpenHands/software-agent-sdk`) and OpenHands Automation (`https://github.com/OpenHands/automation`).

Use `omni-auto` (`omni_suite.automation`), `omni-guard` (`omni_suite.guard`), and `omni-harness` MCP tools to combine stuck-loop detection, non-destructive event condensing, 4-tier command risk rails, scheduled/webhook runs, and deterministic critic checks.

## 1. Stuck & Loop Detection

Long-running agents fail silently when they repeat identical actions, oscillate between two edits, or accumulate errors without converging. Detect stuck trajectories early across five deterministic signatures:

1. **Repeating action + observation loop** — Same command/tool signature and normalized output repeated across consecutive turns.
2. **Repeating action + error loop** — Same failing tool call retried without changing parameters or inputs.
3. **Alternating oscillation (`A -> B -> A -> B`)** — Two operations flipping state back and forth without net diff progress.
4. **Monologue / no-op spin** — Consecutive turns emitting reasoning or status text with zero tool calls or workspace mutations.
5. **Context exhaustion / error cascade** — Escalating failure rate or token saturation without resolved milestones.

When stuck is detected: halt automatic retries, condense recent state, record the root cause, and either pivot strategy or hand off to a fresh context with a compact recovery brief.

## 2. Atomic Event-View Condensing

Never mutate or delete raw audit logs when shrinking an active agent context window. Instead, project an **atomic condensed view** over the append-only event stream:

- **Head retention**: Keep initial system invariants, task constraints, and original goal intact.
- **Condensed middle**: Replace superseded middle turns with a single structured summary event (decisions made, files modified, verified outputs, open blockers) written atomically.
- **Fresh tail window**: Keep the most recent turns verbatim so active diffs, line numbers, and compiler errors stay exact.

Pair event condensing with `omni-handoff` and `omni-tokens` to preserve cache warmth while preventing stale context drift.

## 3. Four-Tier Shell Risk Rails

Classify every shell command before execution into four explicit risk tiers via `omni-guard`:

- **`LOW`** — Read-only inspection, formatting, targeted local unit tests, git status/diff. Auto-allow in standard sessions.
- **`MEDIUM`** — Scoped workspace edits, package installs in isolated environments, local branch commits. Log and verify workspace bounds.
- **`HIGH`** — Destructive filesystem deletes, force-pushes to protected branches, secret/env printing, TLS verification disables, remote pipe-to-shell. Block by default via `omni-guard` pre-execution hooks.
- **`UNKNOWN`** — Unclassified, obfuscated, or dynamically constructed shell commands. Require explicit review or dry-run inspection before execution.

## 4. Cron & Webhook Automation with Scoped KV State

Run repeatable maintenance, triage, and monitoring tasks through `omni-auto` with strict isolation:

- **Cron schedules**: Validate standard 5-field cron expressions (`min hour dom month dow`) and compute next fire times deterministically without external daemon dependencies.
- **Webhook triggers**: Verify payload structure and signature/token headers before enqueuing runs; never interpolate raw untrusted webhook bodies into shell strings.
- **Scoped KV state**: Store checkpoints, cursors, and deduplication keys inside per-automation namespaces under `$OMNI_HOME/state/automation/` using atomic writes so parallel automations never collide.

## 5. Best-Effort Phase Reporting

Emit structured phase milestones (`queued -> starting -> executing -> verifying -> completed|failed`) on a **best-effort** basis:

- Reporting hooks must have short timeouts and catch transport/IO errors cleanly.
- A telemetry or webhook reporting glitch must never abort or corrupt the underlying automation work.
- Include only non-secret metadata (phase name, elapsed time, counts, exit status); never emit raw tokens, API keys, or local user paths.

## 6. Deterministic Critic Refinement

Before marking an automated task or patch complete, run a bounded deterministic critic pass:

1. Check objective verification signals first (syntax compilation, test suite exit codes, schema validation, public release hygiene audit).
2. Score concrete deficits against task acceptance criteria rather than subjective prose polish.
3. Apply at most a bounded number of targeted refinement iterations (default `<= 3`); if deficits persist, stop cleanly and surface exact failing checks for human or peer-agent review.
