---
name: omni-backend-api
description: Build resilient backend services with FastAPI, Node.js, OpenAPI 3.1 contracts, GraphQL schemas, SQL/SQLite persistence, authentication, and rate limiting.
category: engineering
license: MIT
---

# Omni Backend & API Design

Design predictable, observable backend APIs with clear schema contracts, safe persistence, defense-in-depth authentication, and automated integration tests.

## API Contract & Schema Discipline

1. **Contract-First OpenAPI 3.1 / GraphQL**: Define explicit request/response models, error envelopes, pagination cursors, and strict input validation before implementing handlers.
2. **Idempotency & Versioning**: Make mutating endpoints idempotent where possible (`Idempotency-Key` or Compare-And-Swap ETags) and avoid breaking existing JSON keys across minor versions.
3. **Structured Error Handling**: Return consistent machine-readable error codes and sanitized messages without leaking stack traces, SQL queries, or internal host paths.

## Persistence & Concurrency

- Use parameterized SQL queries exclusively (`sqlite3`, PostgreSQL, etc.); never interpolate untrusted strings into SQL.
- Enable SQLite WAL mode (`PRAGMA journal_mode=WAL`) and busy timeouts for concurrent local services, and wrap multi-step state transitions in transactions.
- Design reversible schema migrations and test them against representative fixture data.

## Security, Auth & Rate Limiting

- Enforce authentication and authorization checks at the service boundary on every protected route; never rely on client-side enforcement.
- Apply per-client rate limiting, payload size caps, and upstream HTTP timeouts to prevent resource exhaustion.
- Load secrets strictly from environment variables or a secret manager; bind development servers to `127.0.0.1` by default.
