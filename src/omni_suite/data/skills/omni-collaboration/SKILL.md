---
name: omni-collaboration
description: Coordinate multi-agent consultations, 10-provider routing, ChatGPT Actions OpenAPI integration, and independent diff reviews using omni-bridge and omni-collab.
category: orchestration
license: MIT
---

# Omni Collaboration

Leverage `omni-bridge` and `omni-collab` to run bounded peer consultations, independent code reviews, and cross-provider model routing with zero secret leakage and strict recursion safety.

## Peer Consultation Channels

1. **`omni-bridge consult`**: Request a focused second opinion or architectural critique from a configured peer CLI or provider model with explicit context bounds and timeouts.
2. **`omni-collab` 10-Provider Router**: Inspect configured providers (`omni-collab providers --json`), manage masked keys in `$OMNI_HOME/.env` (`omni-collab keys list`), and preview payloads with `--dry-run` before sending requests.
3. **ChatGPT Actions / OpenAPI Server**: Expose scoped local harness tools over loopback HTTP (`127.0.0.1`) with bearer token authentication when bridging web-based assistants to local workspaces.

## Independent Diff Review Workflow

- Generate a concise unified diff (`git diff`) plus the exact test command and observed result.
- Send only the relevant diff hunks and acceptance criteria to the reviewer—avoid dumping unrelated repository files.
- Ask the reviewer for concrete defect findings (correctness, edge cases, security, backward compatibility) ranked by severity.
- Verify every suggested fix locally against actual source files and test execution before applying.

## Mandatory Safety Rules

- **Recursion Guard**: Never delegate again if `OMNI_REVIEW_CHILD=1` is set in the environment or prompt; perform the requested review directly.
- **Secret Hygiene**: Never pass raw API keys, tokens, `.env` files, or personal user data into peer prompts or OpenAPI payloads.
- **Local Binding**: Bind local OpenAPI and collaboration servers to `127.0.0.1` only unless an authenticated tunnel is explicitly configured by the user.
