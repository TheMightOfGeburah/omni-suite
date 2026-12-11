# Architecture

Omni Suite is a pure-Python (`>=3.10`, zero third-party runtime dependencies) package structured around 12 focused modules under `src/omni_suite/`. Every module resolves state dynamically from `OMNI_HOME` (default: `~/.omni-suite`) and runs cleanly on Windows, macOS, and Linux.

## System Topology

```mermaid
flowchart TD
    subgraph ClientLayer["Client Layer"]
        C1["Antigravity / Cursor / Claude Desktop"]
        C2["Claude Code / Codex / Gemini CLI / OpenCode / Hermes"]
        C3["Terminal Shell & CI"]
    end

    subgraph ControlPlane["Setup, Profiles & Diagnostics"]
        Setup["setup_wizard.py (omni-setup)"]
        Doctor["doctor.py (omni-doctor)"]
        Profiles["mcp_profiles.py (omni-mcp-profile)"]
    end

    subgraph RuntimePlane["MCP Servers & Optimization"]
        Gateway["meta_gateway.py (omni-gateway: 5 meta-tools)"]
        Harness["mcp_server.py (omni-harness: stdio + HTTP)"]
        Engine["harness_engine.py (CAS files, exec, memory, skills)"]
        Reducer["token_reducer.py (CLI, Delta, AST, 16 optimizer modes)"]
        Guard["context_guard.py (EMA estimator, tool-pair trim)"]
        Telemetry["token_telemetry.py (SQLite WAL ledger + raw logs)"]
        Runner["run_compressed.py (omni-run, omni-tokens)"]
    end

    subgraph CollabPlane["Cross-Agent Coordination"]
        Collab["collaboration.py (SQLite WAL queue, router, peer CLI)"]
    end

    C1 --> Gateway
    C1 --> Harness
    C2 --> Gateway
    C2 --> Collab
    C3 --> Runner
    C3 --> Setup
    C3 --> Doctor

    Setup --> Profiles
    Doctor --> Profiles
    Doctor --> Telemetry
    Harness --> Engine
    Harness --> Reducer
    Harness --> Guard
    Engine --> Reducer
    Reducer --> Telemetry
    Runner --> Reducer
    Runner --> Telemetry
```

## Module Breakdown

| Module | Entrypoint | Core Responsibilities |
| --- | --- | --- |
| `omni_suite/__init__.py` | — | Package `__version__` (`1.1.0`) and `get_omni_home()` (`OMNI_HOME` or `~/.omni-suite`). |
| `omni_suite/token_telemetry.py` | — | Thread-safe SQLite WAL ledger (`OMNI_TOKEN_TELEMETRY_DB`), atomic JSON summary mirror, rotating raw command log archive (`OMNI_CMD_LOG_DIR`, default `max_keep=200`), `record_savings`, `get_summary`, `reset_telemetry`. |
| `omni_suite/token_reducer.py` | — | `estimate_tokens`, `compress_cli_output` (ANSI stripping, line deduplication, head/tail preservation), `compress_cli_delta` (diff-aware repeated-run CLI compression with error/traceback preservation), `compress_code_ast` (Python `ast` + structural extractors for TypeScript/JavaScript, Rust, Go), `caveman_terse`, `ponytail_audit`, and `run_token_optimizer` dispatcher across all 16 modes. |
| `omni_suite/context_guard.py` | — | `OmniContextGuard` (EMA-calibrated pessimistic token estimator, tool-pair-safe context trimming, LRU branch memory), `OmniDialectTranslator` (OpenAI <-> Anthropic message translation), and `msg_tokens`. |
| `omni_suite/mcp_profiles.py` | `omni-mcp-profile` | Cross-OS client config discovery, composable base profiles (`meta-gateway`, `core-coding`, `full-omni`) + extensible domain packs (`$OMNI_HOME/packs.json`) + `custom-other` catch-all, golden backup/restore, stripped-equality verification before atomic `os.replace`, BM25-ranked zero-spawn cached tool search, live stdio MCP fleet prober (`probe_mcp_fleet`), and secret-free cross-client audit. |
| `omni_suite/meta_gateway.py` | `omni-gateway` | Standalone stdio JSON-RPC 2.0 MCP multiplexer reading `$OMNI_HOME/registry.json` (`OMNI_REGISTRY`). Supports `gateway`, `delta`, and `full` modes. Lazily spawns stdio downstream servers on first `describe` or `call` and exposes `omni_status`, `omni_refresh`, `omni_search_tools`, `omni_describe_tool`, and `omni_call_tool`. |
| `omni_suite/harness_engine.py` | — | `OmniHarnessEngine`: synchronous command execution with automatic lossless compression, SHA-256 compare-and-swap (`CAS`) file reads/writes/patches, symbol search, Markdown + JSONL persistent memory, persistent todo store, on-demand skill reader, and local harness detector. |
| `omni_suite/mcp_server.py` | `omni-harness` | Dual-transport server (`--transport stdio` JSON-RPC 2.0 MCP or `--transport http` stdlib `http.server` OpenAPI/REST) exposing 14 tools plus `/health`, `/openapi.json`, and `POST /api/v1/tools/<name>`. |
| `omni_suite/run_compressed.py` | `omni-run`, `omni-tokens` | CLI wrapper preserving exact exit codes with lossless compression footer on stderr, plus telemetry dashboard/history/audit/profile/benchmark/reset subcommands (`bench` isolated to temp DB/log dirs). |
| `omni_suite/collaboration.py` | `omni-collab` | SQLite WAL coordination job queue (`RESERVED -> RUNNING -> DONE | FAILED | UNKNOWN`) with fail-closed `reconcile_unknown`, OpenAI-compatible router adapter using env-only credentials, and bounded peer CLI runner honoring `OMNI_REVIEW_CHILD=1`. |
| `omni_suite/setup_wizard.py` | `omni-setup` | Cross-platform idempotent configurator across 8 AI clients with golden backups, `--dry-run`, and `--config-root` isolation. |
| `omni_suite/doctor.py` | `omni-doctor` | Environment, runtime, client, profile, optional live stdio MCP probe (`--probe-mcps`), and telemetry health diagnostics. |

## Core Engineering Invariants

1. **Zero-Dependency Core**: `pyproject.toml` declares `dependencies = []`. Only `pytest>=8.0` is listed under `[project.optional-dependencies].dev`.
2. **Non-Destructive Config Mutation**: `mcp_profiles.py` and `setup_wizard.py` never delete user MCP entries or secrets. They take a golden backup before the first edit, toggle `disabled` / gateway env keys only, validate stripped-equality of non-managed fields, and commit via atomic `os.replace`.
3. **Lossless Output Compression**: Short/clean output is never altered. Whenever `compress_cli_output` shortens verbose output, the complete raw log is archived to disk and its path is emitted alongside the summary.
4. **Fail-Closed Concurrency & State**: SQLite telemetry and collaboration queues use WAL mode and atomic commits. Stale `RUNNING` collaboration jobs reconcile cleanly to `UNKNOWN` rather than silently succeeding or re-running unguarded side effects.
5. **Recursion Safety**: Peer agent invocations automatically propagate `OMNI_REVIEW_CHILD=1` and refuse nested delegation when the guard is active.
6. **Zero-PII / Zero-Secret Hygiene**: `scripts/audit_public_release.py` gates CI and every publish run, rejecting hardcoded OS home paths, personal usernames, real email domains, secret token formats, database/log files, and oversized binaries.
