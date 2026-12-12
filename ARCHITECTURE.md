# Architecture

Omni Suite v1.3.0 is a pure-Python (`>=3.10`, zero third-party runtime dependencies in core) package structured around **21 focused modules** under `src/omni_suite/`, bundled package data under `src/omni_suite/data/` (`30` MIT `SKILL.md` skills and `35` catalog entries), **5 native MCP servers (`79` native tools)**, **15 console CLIs**, and strictly optional extras (`[gui]`, `[cua]`, `[audio]`, `[browser]`, `[all]`). Every module resolves state dynamically from `OMNI_HOME` (default: `~/.omni-suite`) and runs cleanly on Windows, macOS, and Linux.

## System Topology

```mermaid
flowchart TD
    subgraph ClientLayer["Client Layer"]
        C1["Antigravity / Cursor / Claude Desktop"]
        C2["Claude Code / Codex / Gemini CLI / OpenCode / Hermes"]
        C3["ChatGPT Actions, Terminal Shell, CI & Optional 6-Tab GUI"]
    end

    subgraph ControlPlane["Setup, Profiles, Diagnostics & GUI"]
        Setup["setup_wizard.py (omni-setup)"]
        Doctor["doctor.py (omni-doctor)"]
        Profiles["mcp_profiles.py (omni-mcp-profile: 5 profiles + 9 packs)"]
        Gui["gui.py (omni-gui: optional PySide6 6-tab UI)"]
    end

    subgraph EcosystemPlane["Skills (30), Safety Guard (6) & Catalog (35)"]
        Skills["starter_skills.py (omni-skills + 30 bundled SKILL.md)"]
        Guard["guard.py (omni-guard: 6 rules + 4 client hooks)"]
        Catalog["catalog.py (omni-catalog + 35-entry catalog.json)"]
    end

    subgraph NativeMcpPlane["5 Native MCP Servers (79 Native Tools)"]
        Gateway["meta_gateway.py (omni-gateway: 5 meta-tools)"]
        Harness["mcp_server.py (omni-harness: 27 tools stdio + HTTP)"]
        Commander["commander.py (omni-commander: 24 tools stdio + OpenAPI 3.1)"]
        Senses["senses_mcp.py (omni-senses: 19 tools stdio)"]
        Bridge["peer_bridge.py (omni-bridge: 4 tools stdio + CLI)"]
    end

    subgraph CoreEngines["Core Stdlib Engines & Optimization"]
        Engine["harness_engine.py (CAS files, exec, memory, skills)"]
        Decoupled["decoupled.py (V4A patch, LCU, DOM, LongHorizon, ASAR/REA, PEAP)"]
        Sensory["sensory.py (SensoryEngine + UniversalAdapter)"]
        Reducer["token_reducer.py (CLI, Delta, AST, 16 optimizer modes)"]
        GuardCtx["context_guard.py (EMA estimator, tool-pair trim)"]
        Telemetry["token_telemetry.py (SQLite WAL ledger + raw logs)"]
        Runner["run_compressed.py (omni-run, omni-tokens)"]
        Collab["collaboration.py (omni-collab: 10 providers, .env keys, WAL queue)"]
    end

    C1 --> Gateway
    C1 --> Harness
    C2 --> Gateway
    C2 --> Senses
    C2 --> Bridge
    C2 --> Guard
    C2 --> Skills
    C3 --> Commander
    C3 --> Runner
    C3 --> Setup
    C3 --> Doctor
    C3 --> Gui

    Setup --> Profiles
    Setup --> Skills
    Setup --> Guard
    Setup --> Bridge
    Doctor --> Profiles
    Doctor --> Telemetry
    Doctor --> Skills
    Doctor --> Guard
    Doctor --> Catalog
    Doctor --> Collab
    Gui --> Profiles
    Gui --> Telemetry
    Gui --> Collab
    Gui --> Senses
    Gui --> Bridge
    Gui --> Skills
    Gui --> Guard
    Gui --> Catalog

    Harness --> Engine
    Harness --> Decoupled
    Harness --> Sensory
    Harness --> Bridge
    Harness --> Reducer
    Harness --> GuardCtx
    Commander --> Engine
    Commander --> Decoupled
    Senses --> Sensory
    Senses --> Decoupled
    Bridge --> Collab
    Sensory --> Collab
    Decoupled --> Sensory
    Decoupled --> Reducer
    Decoupled --> GuardCtx
    Engine --> Reducer
    Reducer --> Telemetry
    Runner --> Reducer
    Runner --> Telemetry
```

## Module Breakdown (21 Modules)

| Module | Entrypoint | Core Responsibilities |
| --- | --- | --- |
| `omni_suite/__init__.py` | — | Package `__version__` (`1.3.0`), `get_omni_home()` (`OMNI_HOME` or `~/.omni-suite`), and directory initialization. |
| `omni_suite/token_telemetry.py` | — | Thread-safe SQLite WAL ledger (`OMNI_TOKEN_TELEMETRY_DB`), atomic JSON summary mirror, rotating raw command log archive (`OMNI_CMD_LOG_DIR`, default `max_keep=200`), `record_savings`, `get_summary`, `reset_telemetry`. |
| `omni_suite/token_reducer.py` | — | `estimate_tokens`, `compress_cli_output`, `compress_cli_delta`, `compress_code_ast` (Python AST + TS/JS/Rust/Go), `caveman_terse`, `ponytail_audit`, and 16-mode `run_token_optimizer`. |
| `omni_suite/context_guard.py` | — | `OmniContextGuard` (EMA-calibrated pessimistic token estimator, tool-pair-safe context trimming, LRU branch memory), `OmniDialectTranslator` (OpenAI <-> Anthropic message translation), and `msg_tokens`. |
| `omni_suite/mcp_profiles.py` | `omni-mcp-profile` | Cross-OS client config discovery, 5 composable base profiles (`meta-gateway`, `core-coding`, `desktop-cua`, `full-parity`, `full-omni`) + 9 domain packs + custom `$OMNI_HOME/packs.json` + `custom-other` catch-all, golden backup/restore, BM25-ranked zero-spawn cached tool search, live stdio `probe_mcp_fleet`, and secret-free cross-client audit. |
| `omni_suite/meta_gateway.py` | `omni-gateway` | Standalone stdio JSON-RPC 2.0 MCP multiplexer reading `$OMNI_HOME/registry.json` (`OMNI_REGISTRY`). Supports `gateway`, `delta`, and `full` modes. Lazily spawns downstream servers and exposes 5 meta-tools (`omni_status`, `omni_refresh`, `omni_search_tools`, `omni_describe_tool`, `omni_call_tool`). |
| `omni_suite/harness_engine.py` | — | `OmniHarnessEngine`: synchronous command execution with automatic lossless compression, SHA-256 compare-and-swap (`CAS`) file reads/writes/patches, symbol search, persistent Markdown + JSONL memory, persistent todo store, on-demand skill reader, and local harness detector. |
| `omni_suite/decoupled.py` | — | Pure-stdlib decoupled agent harnesses: `codex_apply_patch` (Codex V4A parser with workspace containment & SHA-256 receipts), `scale_coordinates` & `lcu_computer_use` (Set-of-Marks + LCU dispatcher), `distill_dom_html` & `browser_harness_action` (scheme-validated DOM distillation + CDP/Playwright status), `long_horizon_loop` (Plan-Act-Verify-Compact ledger), `inspect_asar` & `rea_deconstruct` (pure-stdlib Electron `.asar` parser, magic-byte triage, validated REA bundles, playbooks, wall classifier), and `pixelworld_peap` (PEAP convergence ledger). |
| `omni_suite/sensory.py` | — | `SensoryEngine` (vision capture/OCR/UI tree/diff/webcam, audio devices/listen, mouse/keyboard/window/clipboard motor with `dry_run`, headless stdlib/psutil proprioception telemetry, magnetoreception TCP probes, stateful FS watch snapshots) and `UniversalAdapter` (env discovery, masked auth status, multi-provider completion, 5-server portable registry generator). |
| `omni_suite/senses_mcp.py` | `omni-senses` | 19-tool stdio JSON-RPC 2.0 MCP server (`PROTOCOL_VERSION = "2024-11-05"`) exposing `SensoryEngine`, `UniversalAdapter`, and `lcu_computer_use` with `--stdio`, `--list-tools`, and `--doctor`. |
| `omni_suite/commander.py` | `omni-commander` | 24-tool cross-platform developer commander (`PtyManager` stateful shells, `JobManager` async jobs with atomic JSON receipts, `CodeIntel` AST/regex symbol/def/ref/search, `ArtifactTools` ZIP/TAR/ASAR/CSV inspection, CAS filesystem & sync exec) over stdio MCP and OpenAPI 3.1.0 HTTP (`ThreadingHTTPServer` with optional Bearer token auth for ChatGPT Custom GPT Actions). |
| `omni_suite/peer_bridge.py` | `omni-bridge` | Cross-agent peer bridge: `detect_peer_agents` (7 peer CLIs + 10 masked API providers), `consult_peer` (API or CLI with `OMNI_REVIEW_CHILD=1`, `dry_run`, and redacted JSON receipts under `$OMNI_HOME/state/peer_consults`), `sync_agent_instructions` (`AGENTS.md`, `CLAUDE.md`, `GEMINI.md` with workspace containment), `audit_harnesses`, and 4-tool stdio JSON-RPC 2.0 MCP server. |
| `omni_suite/mcp_server.py` | `omni-harness` | Dual-transport server (`--transport stdio` JSON-RPC 2.0 MCP or `--transport http` stdlib `http.server` OpenAPI 3.1.0) exposing **27 tools** (14 core + 13 lazy-imported v1.3.0 PTY, V4A patch, LCU, senses, browser, long-horizon, REA, PEAP, universal bridge, skill manager, harness audit, and mode/model control tools). |
| `omni_suite/run_compressed.py` | `omni-run`, `omni-tokens` | CLI wrapper preserving exact exit codes with lossless compression footer on stderr, plus telemetry dashboard/history/audit/profile/benchmark/reset subcommands (`bench` isolated to temp DB/log dirs). |
| `omni_suite/collaboration.py` | `omni-collab` | 10-provider API key auto-router (`router`, `openai`, `gemini`, `anthropic`, `openrouter`, `opencode`, `deepseek`, `groq`, `xai`, `ollama`), safe `$OMNI_HOME/.env` key manager (strict masking, POSIX `0600`), OpenAI & Anthropic chat dialects, SQLite WAL job queue with fail-closed `reconcile_unknown`, and recursion-guarded peer CLI runner. |
| `omni_suite/starter_skills.py` | `omni-skills` | Lists, category-filters, reads, BM25-searches, verifies YAML frontmatter, creates custom skills (`create_custom_skill` with strict slug & path containment), and installs **30 original MIT skills** (`--pack full\|core\|<category>`) non-destructively into `$OMNI_HOME/skills` or client skill directories. |
| `omni_suite/guard.py` | `omni-guard` | Portable pre-tool shell safety evaluator with 6 default regex rules (`DEFAULT_RULES`), optional `$OMNI_HOME/guard_rules.json` merging, multi-client hook payload evaluation (`gemini-cli`, `codex`, `claude-code`, `cursor`), and idempotent backup-first `install-hooks`. |
| `omni_suite/catalog.py` | `omni-catalog` | Curated directory (`data/catalog.json`, **35 entries**: 29 official upstream + 6 native/reference wireable MCPs) with Okapi BM25 search and atomic `wire` support into `$OMNI_HOME/registry.json` or `mcp_config.json`. |
| `omni_suite/gui.py` | `omni-gui` | Optional cross-platform dark-themed PySide6 desktop Control Center (`OmniSuiteControlCenter`) with **6 tabs** (`MCP Profiles & Gateway`, `BM25 Tool Finder & Live Prober`, `Token Telemetry & Compressor`, `Providers, Keys & Peer Bridge`, `Computer Use, LCU & Senses`, `Skills (30), Catalog & Guard`), graceful exit when PySide6 is absent, and headless `--smoke-test`. |
| `omni_suite/setup_wizard.py` | `omni-setup` | Cross-platform idempotent configurator across 8 AI clients with golden backups, pre-wired 5-server `registry.json`, `--dry-run`, `--config-root`, `--install-skills` (`--skills-pack`), `--install-hooks`, and `--sync-instructions`. |
| `omni_suite/doctor.py` | `omni-doctor` | Environment, runtime, 15 CLIs, client, MCP profile, live `--probe-mcps`, 79 native MCP tool counts, optional extras matrix, skills/guard/catalog counts, masked 10-provider summary, and telemetry health diagnostics. |

## Core Engineering Invariants

1. **Zero-Dependency Core + Lazy Optional Extras**: `pyproject.toml` declares `dependencies = []`. Optional extras (`[dev]`, `[gui]`, `[cua]`, `[audio]`, `[browser]`, `[all]`) are imported lazily inside methods with structured `{"ok": False, "available": False, "hint": ...}` fallbacks so core installs pass 100% on headless Linux, macOS, and Windows.
2. **Non-Destructive Config Mutation & Strict Containment**: Config mutators (`mcp_profiles`, `setup_wizard`, `guard`, `starter_skills`, `catalog`) preserve existing user servers/secrets and create backups first. File patchers (`codex_apply_patch`), custom skill creation (`create_custom_skill`), and instruction sync (`sync_agent_instructions`) strictly reject `..` traversal and out-of-root paths.
3. **Lossless Output Compression**: Short/clean output passes through unchanged. Whenever `compress_cli_output` shortens verbose output, the complete raw log is archived to disk and referenced alongside the summary.
4. **Clean Cross-Platform Process & Handle Teardown**: `PtyManager`, `JobManager`, live MCP probes, and HTTP OpenAPI servers cleanly terminate subprocesses, close pipes/handles, and join reader threads so Windows never hits file-lock errors during cleanup.
5. **Recursion, Scheme & Shell Safety**: Peer agent invocations propagate `OMNI_REVIEW_CHILD=1` and refuse nested delegation. `browser_harness_action("fetch_distilled")` permits only `http://` and `https://`. `omni-guard` blocks destructive commands with exit code `2`, and motor actions honor `dry_run=True`.
6. **Zero-PII / Zero-Secret Hygiene**: `scripts/audit_public_release.py` gates CI and every publish run, rejecting personal usernames, hardcoded OS home paths, real email domains, secret token formats, database/log/env files, and oversized binaries. Runtime provider keys live only in process environment variables or user-local `$OMNI_HOME/.env` and are strictly masked/redacted across CLI, MCP, GUI, and receipt outputs.
