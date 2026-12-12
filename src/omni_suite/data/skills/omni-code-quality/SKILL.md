---
name: omni-code-quality
description: Apply disciplined TDD, root-cause debugging, surgical refactoring, and evidence-backed independent code review across repositories.
category: engineering
license: MIT
---

# Omni Code Quality

Deliver maintainable, regression-free software by pairing evidence-based debugging with tight test-driven feedback loops and disciplined review habits.

## Root-Cause Debugging

1. **Reproduce Deterministically**: Capture the minimal failing command, input payload, and exact stack trace or exit code before changing any code.
2. **Inspect Actual Callers & Callees**: Trace real data flow, types, and invariants across module boundaries instead of guessing from function names.
3. **Fix the Systemic Cause**: Prefer resolving the underlying invariant violation over adding brittle band-aid special cases.

## Test-Driven Development & Verification

- Write a focused failing regression test that captures the bug or new contract first.
- Implement the smallest clean change that satisfies the contract while maintaining backward compatibility for public APIs, CLI flags, and JSON schemas.
- Run both targeted tests (`omni-run -- pytest <test_file>`) and the broader regression suite to confirm zero unintended side effects.

## Surgical Refactoring & Code Review

- Keep diffs focused on the active task; avoid unrelated reformatting or speculative abstractions.
- Review diffs for edge cases: empty inputs, encoding/Unicode issues, cross-platform path separators, concurrency/file locks, and error handling paths.
- Request an independent peer review via `omni-collab` or `omni-bridge` for high-impact architectural changes, then verify every suggestion locally.
