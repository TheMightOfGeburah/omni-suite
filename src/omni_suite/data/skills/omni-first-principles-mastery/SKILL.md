---
name: omni-first-principles-mastery
description: Adversarial self-verification, pre-mortem inversion, static analysis, property-based fuzzing, and proactive ecosystem radar discipline to eliminate agent verification-generation asymmetry.
license: MIT
---

# Omni First-Principles Mastery & Adversarial Verification

Never rely on intuition, single-pass plausibility, or happy-path unit tests to declare work done. Close the verification-generation gap systematically before replying to the user.

## Core Principles (2025-2026 Evidence-Backed)

1. **Inversion & Pre-Mortem First**: Before touching consequential code, run `omni-radar premortem --task "<goal>" --domain <domain> --json`. Assume the change failed in production 24 hours later and eliminate the top failure modes inside the implementation itself.
2. **Proactive Ecosystem Radar (Zero Blind Spots)**: Run `omni-radar scan --json` at the start of major tasks or whenever diagnosing drift. Catch missing CLIs, stale `.git/*.lock` files, broken PATH shims, corrupt configs, or missing static analyzers *before* the user notices them.
3. **Multi-Gate Adversarial Verification Before Done**:
   - **Purity & Anti-Stub Gate**: `omni-guard --audit-purity <target> --strict --json` (zero placeholders, zero fake fallbacks, zero synthetic workarounds).
   - **Static Analysis & Bugbear Gate**: `ruff check <target> --select F,E9,B` (zero undefined names, unused imports, loop-closure bugs, unchained exceptions, or mismatched `zip()` calls).
   - **Type & SAST Gates**: `ty check` / `mypy` / `pyright` for type soundness, `bandit -r <target> -ll` for security issues, and `vulture` for dead code.
   - **Combined One-Shot Gate**: `omni-radar verify <target> --strict --bandit --ty --json`.
4. **Co-Evolving Adversarial & Property-Based Tests (ReVeal + Hypothesis)**:
   - Write Hypothesis (`@given(...)`) property-based fuzz tests against security guards, parsers, state transitions, and policy engines using empty inputs, non-ASCII text, Windows paths with spaces, boundary ints, and duplicate re-runs.
   - Guard optional fuzz tests with `pytest.importorskip("hypothesis")` in zero-dependency packages so minimal CI stays green while local runs fuzz deeply.
5. **Cross-Commit Regression Discipline (SWE-CI)**:
   - After every edit affecting shared schemas, MCP tools, CLI counts, or version numbers, verify downstream callers, host schema mirrors (`verify_hosts.py`), full test suites across repos, and exact GitHub Actions CI commit SHAs.

## Quick Commands

```bash
omni-radar scan --json
omni-radar verify src/omni_suite --strict --json
omni-radar premortem --task "Ship new release" --domain release_publish --json
ruff check src/omni_suite --select F,E9,B
bandit -r src/omni_suite -ll
pytest -q
```
