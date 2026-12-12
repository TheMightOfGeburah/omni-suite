# Architecture

Omni Suite is a pure-Python (`>=3.10`, zero third-party runtime dependencies in core) package structured around 16 focused modules under `src/omni_suite/`, plus bundled package data under `src/omni_suite/data/` and an optional PySide6 desktop GUI (`omni-suite[gui]`). Every module resolves state dynamically from `OMNI_HOME` (default: `~/.omni-suite`) and runs cleanly on Windows, macOS, and Linux.

## System Topology

```mermaid
flowchart TD
    subgraph ClientLayer["Client Layer"]
        C1["Antigravity / Cursor / Claude Desktop"]
        C2["Claude Code / Codex / Gemini CLI / OpenCode / Hermes"]
        C3["Terminal Shell, CI & Optional Desktop GUI"]
    end

    subgraph ControlPlane["Setup, Profiles, Diagnostics & GUI"]
        Setup["setup_wizard.py (omni-setup)"]
        Doctor["doctor.py (omni-doctor)"]
        Profiles["mcp_profiles.py (omni-mcp-profile)"]
        Gui["gui.py (omni-gui: optional PySide6 4-tab UI)"]
    end

    subgraph EcosystemPlane["Starter Skills, Safety Guard & Upstream Catalog"]
        Skills["starter_skills.py (omni-skills + 8 bundled SKILL.md)"]
        Guard["guard.py (omni-guard: 6 rules + 4 client hooks)"]
        Catalog["catalog.py (omni-catalog + data/catalog.json)"]
    end

    subgraph RuntimePlane["MCP Servers & Optimization"]
        Gateway["meta_gateway.py (omni-gateway: 5 meta-tools)"]
        Harness["mcp_server.py (omni-harness: stdio + HTTP)"]
        Engine["harness_engine.py (CAS files, exec, memory, skills)"]
        Reducer["token_reducer.py (CLI, Delta, AST, 16 optimizer modes)"]
        GuardCtx["context_guard.py (EMA estimator, tool-pair trim)"]
        Telemetry["token_telemetry.py (SQLite WAL ledger + raw logs)"]
        Runner["run_compressed.py (omni-run, omni-tokens)"]
    end

    subgraph CollabPlane["Cross-Agent Routing & Coordination"]
        Collab["collaboration.py (omni-collab: 10 providers, .env keys, WAL queue)"]
    end

    C1 --> Gateway
    C1 --> Harness
    C2 --> Gateway
    C2 --> Collab
    C2 --> Guard
    C2 --> Skills
    C3 --> Runner
    C3 --> Setup
    C3 --> Doctor
    C3 --> Gui

    Setup --> Profiles
    Setup --> Skills
    Setup --> Guard
    Doctor --> Profiles
    Doctor --> Telemetry
    Doctor --> Skills
    Doctor --> Guard
    Doctor --> Catalog
    Doctor --> Collab
    Gui --> Profiles
    Gui --> Telemetry
    Gui --> Collab
    Gui --> Skills
    Gui --> Guard
    Gui --> Catalog
    Harness --> Engine
    Harness --> Reducer
    Harness --> GuardCtx
    Engine --> Reducer
    Reducer --> Telemetry
    Runner --> Reducer
    Runner --> Telemetry
```

## Module Breakdown

| Module | Entrypoint | Core Responsibilities |
| --- | --- | --- |
| `omni_suite/__init__.py` | — | Package `__version__` (`1.2.0`) and `get_omni_home()` (`OMNI_HOME` or `~/.omni-suite`). |
| `omni_suite/token_telemetry.py` | — | Thread-safe SQLite WAL ledger (`OMNI_TOKEN_TELEMETRY_DB`), atomic JSON summary mirror, rotating raw command log archive (`OMNI_CMD_LOG_DIR`, default `max_keep=200`), `record_savings`, `get_summary`, `reset_telemetry`. |
| `omni_suite/token_reducer.py` | — | `estimate_tokens`, `compress_cli_output` (ANSI stripping, line deduplication, head/tail preservation), `compress_cli_delta` (diff-aware repeated-run CLI compression with error/traceback preservation), `compress_code_ast` (Python `ast` + structural extractors for TypeScript/JavaScript, Rust, Go), `caveman_terse`, `ponytail_audit`, and `run_token_optimizer` dispatcher across all 16 modes. |
| `omni_suite/context_guard.py` | — | `OmniContextGuard` (EMA-calibrated pessimistic token estimator, tool-pair-safe context trimming, LRU branch memory), `OmniDialectTranslator` (OpenAI <-> Anthropic message translation), and `msg_tokens`. |
| `omni_suite/mcp_profiles.py` | `omni-mcp-profile` | Cross-OS client config discovery, composable base profiles (`meta-gateway`, `core-coding`, `full-omni`) + extensible domain packs (`$OMNI_HOME/packs.json`) + `custom-other` catch-all, golden backup/restore, stripped-equality verification before atomic `os.replace`, BM25-ranked zero-spawn cached tool search, live stdio MCP fleet prober (`probe_mcp_fleet`), and secret-free cross-client audit. |
| `omni_suite/meta_gateway.py` | `omni-gateway` | Standalone stdio JSON-RPC 2.0 MCP multiplexer reading `$OMNI_HOME/registry.json` (`OMNI_REGISTRY`). Supports `gateway`, `delta`, and `full` modes. Lazily spawns stdio downstream servers on first `describe` or `call` and exposes `omni_status`, `omni_refresh`, `omni_search_tools`, `omni_describe_tool`, and `omni_call_tool`. |
| `omni_suite/harness_engine.py` | — | `OmniHarnessEngine`: synchronous command execution with automatic lossless compression, SHA-256 compare-and-swap (`CAS`) file reads/writes/patches, symbol search, persistent Markdown + JSONL memory, persistent todo store, on-demand skill reader, and local harness detector. |
| `omni_suite/mcp_server.py` | `omni-harness` | Dual-transport server (`--transport stdio` JSON-RPC 2.0 MCP or `--transport http` stdlib `http.server` OpenAPI/REST) exposing 14 tools (16 `omni_token_optimizer` modes) plus `/health`, `/openapi.json`, and `POST /api/v1/tools/<name>`. |
| `omni_suite/run_compressed.py` | `omni-run`, `omni-tokens` | CLI wrapper preserving exact exit codes with lossless compression footer on stderr, plus telemetry dashboard/history/audit/profile/benchmark/reset subcommands (`bench` isolated to temp DB/log dirs). |
| `omni_suite/collaboration.py` | `omni-collab` | 10-provider API key auto-router (`PROVIDER_PRESETS`: `router`, `openai`, `gemini`, `anthropic`, `openrouter`, `opencode`, `deepseek`, `groq`, `xai`, `ollama`), safe `$OMNI_HOME/.env` key manager (`set`/`unset`/`list` with strict masking and POSIX `0600`), OpenAI & Anthropic dialect chat dispatcher (`chat --dry-run`), SQLite WAL coordination job queue (`RESERVED -> RUNNING -> DONE \| FAILED \| UNKNOWN`) with fail-closed `reconcile_unknown`, and bounded peer CLI runner honoring `OMNI_REVIEW_CHILD=1`. |
| `omni_suite/starter_skills.py` | `omni-skills` | Lists, reads, searches, verifies YAML frontmatter, and non-destructively installs the 8 bundled original MIT-licensed skills (`data/skills/*/SKILL.md`) into `$OMNI_HOME/skills` or client skill directories (`gemini-cli`, `claude-code`, `codex`) with `--config-root` isolation. |
| `omni_suite/guard.py` | `omni-guard` | Portable pre-tool shell safety evaluator with 6 default regex rules (`DEFAULT_RULES`), optional `$OMNI_HOME/guard_rules.json` merging, multi-client hook payload evaluation (`gemini-cli`, `codex`, `claude-code`, `cursor`), and idempotent backup-first `install-hooks`. |
| `omni_suite/catalog.py` | `omni-catalog` | Curated official upstream directory (`data/catalog.json`) of verified MCP servers and AI harnesses/gateways/standards with Okapi BM25 search and atomic `wire` support into `$OMNI_HOME/registry.json` or `mcp_config.json` (with backup and safe placeholder env vars). |
| `omni_suite/gui.py` | `omni-gui` | Optional cross-platform dark-themed PySide6 desktop GUI (`OmniSuiteControlCenter`) with 4 tabs (`MCP Profiles & Gateway`, `BM25 Tool Finder & Live Prober`, `Token Telemetry & Compressor`, `Providers, Skills, Catalog & Guard`), graceful exit when PySide6 is not installed, and headless `--smoke-test` verification. |
| `omni_suite/setup_wizard.py` | `omni-setup` | Cross-platform idempotent configurator across 8 AI clients with golden backups, `--dry-run`, `--config-root` isolation, and optional `--install-skills` / `--install-hooks`. |
| `omni_suite/doctor.py` | `omni-doctor` | Environment, runtime, client, profile, optional live stdio MCP probe (`--probe-mcps`), starter skills / guard rules / catalog counts, masked 10-provider summary, and telemetry health diagnostics. |

## Core Engineering Invariants

1. **Zero-Dependency Core + Optional GUI Extra**: `pyproject.toml` declares `dependencies = []`. Only `pytest>=8.0` is under `[project.optional-dependencies].dev`, and `PySide6>=6.6` is strictly optional under `[project.optional-dependencies].gui`.
2. **Non-Destructive Config Mutation**: `mcp_profiles.py`, `setup_wizard.py`, `guard.py`, `starter_skills.py`, and `catalog.py` never delete user MCP entries, existing skills, or user secrets. They create backups before editing, deduplicate idempotently, and commit JSON/env files atomically.
3. **Lossless Output Compression**: Short/clean output is never altered. Whenever `compress_cli_output` shortens verbose output, the complete raw log is archived to disk and its path is emitted alongside the summary.
4. **Fail-Closed Concurrency & State**: SQLite telemetry and collaboration queues use WAL mode and atomic commits. Stale `RUNNING` collaboration jobs reconcile cleanly to `UNKNOWN` rather than silently succeeding or re-running unguarded side effects.
5. **Recursion & Shell Safety**: Peer agent invocations automatically propagate `OMNI_REVIEW_CHILD=1` and refuse nested delegation when the guard is active. `omni-guard` blocks destructive commands with exit code `2` and never leaks secrets in diagnostics.
6. **Zero-PII / Zero-Secret Hygiene**: `scripts/audit_public_release.py` gates CI and every publish run, rejecting hardcoded OS home paths, personal usernames, real email domains, secret token formats, database/log/env files, and oversized binaries. Runtime provider keys live only in process environment variables or user-local `$OMNI_HOME/.env` and are always masked in CLI/GUI output.
