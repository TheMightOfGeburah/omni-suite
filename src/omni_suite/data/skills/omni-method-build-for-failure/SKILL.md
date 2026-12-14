---
name: omni-method-build-for-failure
description: Build-for-failure engineering standards, epistemic verification discipline, clean architecture invariants, and machine-checkable Omni-Method receipts across coding, game tooling, and binary inspection.
category: engineering
license: MIT
triggers: build for failure, verify before done, engineering standards, omni method, idempotent code, input validation, game tooling architecture, gguf inspection
---

# Omni Method — Build-for-Failure & Verification Discipline

Apply these concrete engineering standards whenever building software, game tooling, pipelines, or cross-agent deliverables. Prioritize verified execution, fault-tolerant edge handling, and explicit epistemic honesty.

## 1. Build for Failure Before Delivery

Before marking any deliverable complete, systematically eliminate failure modes in the code itself rather than deferring them to caveats:

- **Guard Bad Inputs**: Validate empty values, wrong types, out-of-range numbers (`NaN`, `Inf`, negatives, overflow), non-ASCII/Unicode strings, spaces in file paths, missing permissions, and nonexistent targets. Handle cleanly or fail with an explicit, actionable error — never crash unhandled or return silent nonsense.
- **Fail Fast on Missing Dependencies**: Check required binaries, files, env vars, schemas, or network endpoints up front with an exact remediation message. Never allow silent failures three call frames deep.
- **Anchor Paths & Environments**: Anchor all relative paths to `__file__` / repo root rather than caller CWD; handle OS path separators and line endings cleanly; state the exact runtime/interpreter version tested.
- **Guarantee Idempotency & Safe Partial States**: Use atomic temp-file + rename writes, guard duplicate invocations, and ensure re-running a setup/migration/sync twice produces the exact same state as running it once (`f(f(x)) == f(x)`).
- **Fix Contradictions in the Spec**: When a unit mismatch, contradicting constraint, or broken formula surfaces in requirements, fix the mathematical/engineering defect in the implementation and state the correction plainly in one line.

## 2. Epistemic Honesty & Fresh-Process Verification

- Never fabricate APIs, library flags, memory offsets, binary signatures, file paths, or test results.
- Explicitly distinguish four states: **confirmed** (observed via command/file/primary doc), **assumed** (inferred with stated rationale), **unknown**, and **untested**.
- Verify fixes from a **fresh process** (`python -B`, clean subprocess, or isolated temp dir) using an independent expected result plus at least one boundary case and one invariant check.
- Report exact commands run, exit codes, changed paths, and the single concrete command that proves the deliverable works. If execution is impossible (missing device/network/toolchain), state that plainly in the same line.

## 3. Code Architecture & Performance Invariants

- **Composition over Inheritance**: Favor small composable components and interfaces over deep class hierarchies.
- **Pure Edges, Contained Side Effects**: Keep pure transformations separate from I/O, network, and OS mutations.
- **Explicit Error Values & Acyclic Dependencies**: Surface errors explicitly; keep module import graphs strictly acyclic (`A -> B` implies `B` never imports `A`).
- **Complexity & Allocation Discipline**: Check algorithmic complexity first (avoid `O(n^2)` on hot paths; target `O(n)` or `O(n log n)`), profile before optimizing, pool reused allocations on frame loops, and never ship partial stubs or `TODO` holes when a complete implementation was requested.

## 4. Game Tooling & Open-Model Format Engineering

- **Game Tools & Scripting**: Use documented engine/platform APIs; distinguish strictly between client-local effects, replicated state visible to other players, and server-authoritative state (never assume client scripts control server state).
- **Open-Weight Model File Inspection (`.gguf` / `.safetensors`)**: Treat file bytes as ground truth — parse magic bytes, header version, metadata KV pairs, and tensor tables directly before writing architecture/quantization/tokenizer code, and verify forward-pass outputs against reference tensors within tolerance.

## 5. Typed Omni-Method Verification Receipt

Every verified engineering delivery maps to this machine-checkable receipt:

```json
{
  "outcome": "",
  "invariant": "",
  "access_proof": {"op": "", "result": ""},
  "baseline": {"cmd": "", "exit": 1, "fails_for": ""},
  "change": {"paths": [], "pre_hash": "", "post_hash": ""},
  "verify": {"cmd": "", "exit": 0, "fresh_process": true, "boundary_case": ""},
  "limits": [],
  "untested": [],
  "next_check": "",
  "lesson": ""
}
```
