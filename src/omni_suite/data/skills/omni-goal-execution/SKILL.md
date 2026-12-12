---
name: omni-goal-execution
description: Drive long-running, multi-step engineering goals to verified completion using omni_long_horizon_loop plan-act-verify-compact cycles and omni_pixelworld_peap convergence loops.
category: orchestration
license: MIT
---

# Omni Goal Execution

Execute complex, multi-phase objectives reliably without drifting, losing state, or exhausting context windows by structuring work into explicit plan-act-verify-compact loops.

## Plan-Act-Verify-Compact (`omni_long_horizon_loop`)

1. **Plan**: Decompose the goal into 3–8 testable milestones with clear acceptance criteria and persist them in `$OMNI_HOME/state/todos.json`.
2. **Act**: Implement one cohesive milestone at a time using atomic file edits and bounded commands wrapped with `omni-run`.
3. **Verify**: Run concrete checks (unit tests, linters, type checks, CLI smoke runs) and capture exact exit codes and failing assertions.
4. **Compact**: Distill verified outcomes and remaining blockers into persistent memory (`$OMNI_HOME/memory/`) before advancing so context stays crisp across long sessions.

## Visual & Iterative Convergence (`omni_pixelworld_peap`)

- Use Perceive-Evaluate-Act-Persist (PEAP) loops for iterative visual, layout, or simulation tasks where each edit is judged against measurable target criteria.
- Record a quantitative convergence metric or diff check on every iteration (layout bounds, test pass count, render checksum, or error delta).
- Enforce explicit stop conditions: halt immediately when acceptance criteria pass, when an iteration budget is reached, or when two consecutive retries produce no measurable progress.

## Anti-Thrash Discipline

- Diagnose root causes from real logs before retrying a failed step.
- Checkpoint clean progress in git commits or saved artifacts only when explicitly appropriate; never discard user work blindly.
- Escalate blockers to the user with exact evidence rather than looping indefinitely.
