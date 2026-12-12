---
name: omni-multi-agent-collab
description: Coordinate independent peer reviews and cross-provider model routing safely using omni-collab with bounded prompts and strict secret hygiene.
category: core
license: MIT
---

# Omni Multi-Agent Collaboration

Use `omni-collab` (`omni_suite.collaboration`) to request targeted second opinions, architecture reviews, or code audits from peer models and CLIs without leaking credentials or duplicating work.

## When to Request a Peer Review

- Architectural changes affecting multiple modules, public CLIs, or security boundaries.
- Complex debugging where an independent hypothesis check can catch blind spots.
- Pre-release verification of plans, diffs, or test coverage.

## Provider Routing

- Check available providers and configuration readiness (without printing secrets) via `omni-collab providers --json`.
- Preview payloads safely before sending network traffic using `omni-collab chat --provider <name> --dry-run --json "<prompt>"`.
- Match model strength and reasoning effort to task complexity instead of defaulting to the heaviest tier for routine checks.

## Guardrails for Peer Calls

1. **Bound the request**: Pass only the specific files, diff excerpts, or questions needed for the review.
2. **Prevent recursion**: If the incoming prompt or environment marks a review child run, answer directly and never delegate again.
3. **Zero secret leakage**: Never embed raw API keys, tokens, `.env` contents, or private user data in prompts or shared logs.
4. **Verify claims locally**: Treat peer feedback as advisory until confirmed against actual files, tests, and command output.
5. **Preserve ownership**: Keep clear file ownership boundaries when multiple agents work concurrently so edits never collide.
