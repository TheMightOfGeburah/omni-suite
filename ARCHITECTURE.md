# Architecture

Omni Suite v1.9.1 is a pure-Python (`>=3.10`, zero third-party runtime dependencies in core) package structured around **27 focused modules** under `src/omni_suite/`, bundled package data under `src/omni_suite/data/` (`41` MIT `SKILL.md` skills and `45` catalog entries), **5 native MCP servers (`84` native tools)**, **20 console CLIs**, and strictly optional extras (`[gui]`, `[cua]`, `[audio]`, `[browser]`, `[all]`). Every module resolves state dynamically from `OMNI_HOME` (default: `~/.omni-suite`) and runs cleanly on Windows, macOS, and Linux.

## System Topology

```mermaid
flowchart TD
    subgraph ClientLayer["Client Layer"]
        C1["Antigravity / Cursor / Claude Desktop"]
        C2["Claude Code / Codex / Gemini CLI / OpenCode / OpenHands / Hermes"]
        C3["ChatGPT Actions, Terminal Shell, CI & Optional 7-Tab GUI"]
    end

    subgraph ControlPlane["Setup, Wiring, Profiles, Diagnostics & GUI"]
        Setup["setup_wizard.py (omni-setup)"]
        Wire["wire.py (omni-wire: 9 surfaces, dual discipline & precision rules, watchdog)"]
        Doctor["doctor.py (omni-doctor)"]
        Profiles["mcp_profiles.py (omni-mcp-profile: 5 profiles + 9 packs)"]
        Gui["gui.py (omni-gui: optional PySide6 7-tab UI)"]
    end

    subgraph EcosystemPlane["Skills (48), Anti-FP Guard (6 Rules / 4 Risk Tiers / 5 Clients / 6 Events) & Catalog (45)"]
        Skills["starter_skills.py (omni-skills + 49 bundled SKILL.md + triggers)"]
        Guard["guard.py (omni-guard: anti-FP segment parser + 6 rules + 4 risk tiers + 5 clients)"]
        Catalog["catalog.py (omni-catalog + 45-entry catalog.json)"]
    end

    subgraph NativeMcpPlane["5 Native MCP Servers (84 Native Tools)"]
        Gateway["meta_gateway.py (omni-gateway: 5 meta-tools)"]
        Harness["mcp_server.py (omni-harness: 32 tools stdio + HTTP)"]
        Commander["commander.py (omni-commander: 24 tools stdio + OpenAPI 3.1)"]
        Senses["senses_mcp.py (omni-senses: 19 tools stdio)"]
        Bridge["peer_bridge.py (omni-bridge: 4 tools stdio + CLI)"]
    end

    subgraph CoreEngines["Core Stdlib Engines, Interchange, Optimization, Handoff, Harness2, Parity & Automation"]
        Engine["harness_engine.py (CAS files, exec, memory, skills)"]
        Decoupled["decoupled.py (V4A patch, LCU, DOM, LongHorizon, Streaming ASAR/REA, PEAP)"]
        Interchange["interchange.py (TOON, YAML, Markdown, AST Symbol Maps - 5 Formats)"]
        Handoff["handoff.py (omni-handoff: Adaptive Engine, Presets, <=500w Handoffs, --format)"]
        Prompts["prompts_and_recursion.py (omni-prompt: 12 Patterns, Harness2, IFEval, --format)"]
        Parity["parity.py (omni-parity: Checkpoints, Worktrees, Diff Review, Sessions, 18-Cap Matrix)"]
        Auto["automation.py (omni-auto: Stuck Detector, Condenser, Cron/KV, Critic, ACP, Ext Validator)"]
        Sensory["sensory.py (SensoryEngine + UniversalAdapter)"]
        Reducer["token_reducer.py (CLI, Delta, AST, 16 optimizer modes)"]
        GuardCtx["context_guard.py (EMA estimator, tool-pair trim)"]
        Telemetry["token_telemetry.py (SQLite WAL ledger + raw logs)"]
        Runner["run_compressed.py (omni-run, omni-tokens)"]
        Collab["collaboration.py (omni-collab: 10 providers, .env keys, WAL queue, --format)"]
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
    C3 --> Wire
    C3 --> Doctor
    C3 --> Gui

    Setup --> Profiles
    Setup --> Wire
    Setup --> Skills
    Setup --> Guard
    Setup --> Bridge
    Wire --> Profiles
    Wire --> Guard
    Wire --> Handoff
    Wire --> Skills
    Doctor --> Profiles
    Doctor --> Wire
    Doctor --> Telemetry
    Doctor --> Skills
    Doctor --> Guard
    Doctor --> Catalog
    Doctor --> Prompts
    Doctor --> Auto
    Doctor --> Collab
    Doctor --> Interchange
    Gui --> Profiles
    Gui --> Wire
    Gui --> Telemetry
    Gui --> Handoff
    Gui --> Prompts
    Gui --> Parity
    Gui --> Auto
    Gui --> Collab
    Gui --> Senses
    Gui --> Bridge
    Gui --> Skills
    Gui --> Guard
    Gui --> Catalog

    Harness --> Engine
    Harness --> Decoupled
    Harness --> Handoff
    Harness --> Prompts
    Harness --> Parity
    Harness --> Auto
    Harness --> Wire
    Harness --> Sensory
    Harness --> Bridge
    Harness --> Reducer
    Harness --> GuardCtx
    Prompts --> Handoff
    Prompts --> Interchange
    Handoff --> Interchange
    Collab --> Interchange
    Parity --> Handoff
    Guard --> Handoff
    Commander --> Engine
    Commander --> Decoupled
    Senses --> Sensory
    Senses --> Decoupled
    Bridge --> Collab
    Sensory --> Collab
    Decoupled --> Sensory
    Decoupled --> Handoff
    Decoupled --> Reducer
    Decoupled --> GuardCtx
    Handoff --> Collab
    Engine --> Reducer
    Reducer --> Telemetry
    Runner --> Reducer
    Runner --> Telemetry
```

## Module Breakdown (39 Modules)

| Module | Entrypoint | Core Responsibilities |
| --- | --- | --- |
| `omni_suite/__init__.py` | — | Package `__version__` (`2.11.1`), `configure_utf8_stdio()`, `get_omni_home()` (`OMNI_HOME` or `~/.omni-suite`), and directory initialization. |
| `omni_suite/interchange.py` | — | **Omni-Linguistics Structured Interchange** (`INTERCHANGE_FORMATS` = 5 formats: `json`, `yaml`, `markdown`, `toon`, `symbols`): lossless `encode_toon`/`decode_toon` (tabular uniform dict lists `items[N]{c1,c2}:`, comma/quote escaping, nested dicts/lists/scalars), `format_symbol_map`/`parse_symbol_map`, stdlib AST `extract_python_symbol_map` (`path :: symbol :: Lstart-Lend`), `render_yaml_compact`, `render_markdown_table`, and `render_interchange`. |
| `omni_suite/token_telemetry.py` | — | Thread-safe SQLite WAL ledger (`OMNI_TOKEN_TELEMETRY_DB`), atomic JSON summary mirror, rotating raw command log archive (`OMNI_CMD_LOG_DIR`, default `max_keep=200`), `record_savings`, `get_summary`, `reset_telemetry`. |
| `omni_suite/token_reducer.py` | — | `estimate_tokens`, `compress_cli_output`, `compress_cli_delta`, `compress_code_ast` (Python AST + TS/JS/Rust/Go), `caveman_terse`, `ponytail_audit`, and 16-mode `run_token_optimizer`. |
| `omni_suite/context_guard.py` | — | `OmniContextGuard` (EMA-calibrated pessimistic token estimator, tool-pair-safe context trimming, LRU branch memory), `OmniDialectTranslator` (OpenAI <-> Anthropic message translation), and `msg_tokens`. |
| `omni_suite/mcp_profiles.py` | `omni-mcp-profile` | Cross-OS client config discovery (including Windows OpenCode `.config/opencode/opencode.json` preference with `AppData/Roaming` fallback), 5 composable base profiles (`meta-gateway`, `core-coding`, `desktop-cua`, `full-parity`, `full-omni`) + 9 domain packs + custom `$OMNI_HOME/packs.json` + `custom-other` catch-all, golden backup/restore, BM25-ranked zero-spawn cached tool search, live stdio `probe_mcp_fleet`, and secret-free cross-client audit. |
| `omni_suite/meta_gateway.py` | `omni-gateway` | Standalone stdio JSON-RPC 2.0 MCP multiplexer reading `$OMNI_HOME/registry.json` (`OMNI_REGISTRY`). Supports `gateway`, `delta`, and `full` modes. Lazily spawns downstream servers and exposes 5 meta-tools (`omni_status`, `omni_refresh`, `omni_search_tools`, `omni_describe_tool`, `omni_call_tool`). |
| `omni_suite/harness_engine.py` | — | `OmniHarnessEngine`: synchronous command execution with automatic lossless compression, SHA-256 compare-and-swap (`CAS`) file reads/writes/patches, symbol search, persistent Markdown + JSONL memory, persistent todo store, on-demand skill reader, and local harness detector. |
| `omni_suite/decoupled.py` | — | Pure-stdlib decoupled agent harnesses: `codex_apply_patch` (Codex V4A parser with workspace containment & SHA-256 receipts), `scale_coordinates` & `lcu_computer_use` (Set-of-Marks + LCU dispatcher), `distill_dom_html` & `browser_harness_action` (scheme-validated DOM distillation + CDP/Playwright status), `long_horizon_loop` (Plan-Act-Verify-Compact ledger with integrated `governor`, `adaptive`, and `handoff` actions), `inspect_asar` & `rea_deconstruct` (pure-stdlib streaming Electron `.asar` TOC/metadata/capability scanner with no 2 MB truncation, magic-byte triage, validated REA bundles, playbooks, wall classifier), and `pixelworld_peap` (PEAP convergence ledger). |
| `omni_suite/handoff.py` | `omni-handoff` | **Omni-Adaptive Policy Engine** (`compute_adaptive_policy`: zero-overflow clamping across `8K`–`2M+` windows, provider-aware `1h`/`5m` TTLs, `200K` pricing-cliff protection & `PROACTIVE_PRE_CLIFF_HANDOFF`, Gemini 4 `4,096`/`2,050` cache rules, Claude `<=83%` lower-only bounds, quota-pressure auto-tightening), 4 multi-harness presets (`COMPACT_PRESETS`: `omni-optimal`, `quota-saver`, `balanced-300k`, `deep-research`), `$OMNI_HOME/.env` threshold manager (`parse_compact_threshold`, `configure_auto_compact`), cache-TTL quota governor (`evaluate_quota_governor`), secret/path redactor (`redact_sensitive_text`), git/non-git repo state snapshotter (`capture_repo_state`), immutable `<=500`-word 6-section Phase Handoff generator + Curator Digest (`generate_phase_handoff`), validator (`validate_handoff_file`), and `--format json\|yaml\|markdown\|toon\|symbols` CLI output. |
| `omni_suite/prompts_and_recursion.py` | `omni-prompt` | **Omni Recursive Harness² & Expert Prompt Synthesizer** (clean-room MIT implementation inspired by [Google Research](https://github.com/google-research), [google-research/google-research](https://github.com/google-research/google-research), and [google-research/harness2](https://github.com/google-research/harness2) arXiv:2610.14224 Apache-2.0): **12** `OMNI_PROMPT_PATTERNS`, top-professional gap audit & request rewriter (`rewrite_as_top_expert`) with anti-Goodhart proxy warnings, deterministic IFEval constraint verifier (`verify_instruction_constraints`, reusing `handoff.redact_sensitive_text`), 6-channel model ID validator (`validate_channel_model`), 8-component SHA-256 harness snapshot manager (`init_harness_snapshot`), parallel/sequential Propose-Probe-Compose refinement (`propose_probe_compose`), BM25-ranked deduplicated Improvement Library (`reflect_and_update_library`, `query_improvement_library`) under `$OMNI_HOME/state/harness2/`, and structured interchange helpers (`format_structured_interchange`, `extract_symbol_map`, `--format`). |
| `omni_suite/parity.py` | `omni-parity` | **Clean-Room Cross-Harness Parity Core**: atomic workspace checkpoints & 3-mode rewind (`checkpoint_create`, `checkpoint_list`, `checkpoint_diff`, `checkpoint_rewind` with `MAX_CHECKPOINTS=100` & strict workspace containment), isolated Git worktrees (`worktree_create`, `worktree_list`, `worktree_diff`, `worktree_remove` on `omni-wt/<slug>`), deterministic non-interactive diff review (`review_diff` across `uncommitted`/`base`/`commit` with `P0` secret/syntax, `P1` risky patterns, `P2` scope/tests & redacted `peer_review_prompt`), durable cross-harness sessions (`session_create`, `session_list`, `session_fork`, secret-redacted `session_export`, sanitized `session_import`, `session_archive`), and live honest 18-capability parity matrix (`compute_parity_matrix`: `17` `native_omni` adding `anti_false_positive_guard_and_omni_linguistics`, `1` `cloud_only`, probing `openhands`/`agent-canvas` alongside 6 peer CLIs). |
| `omni_suite/automation.py` | `omni-auto` | **Clean-Room Automation, SDK Resilience & ACP Protocol Core**: 5-pattern stuck-loop detector (`detect_stuck_loop`: `repeating_action_observation`, `repeating_action_error`, `agent_monologue`, `alternating_cycle`, `context_window_loop`), Union-Find atomic event-view condenser (`condense_event_view` preserving `tool_call_matching`, `batch_atomicity`, `observation_uniqueness`), pure-stdlib 5-field cron validator/scheduler (`validate_cron_expression`, `next_cron_run`), event filter evaluator (`evaluate_event_filter`), SQLite WAL automation store (`$OMNI_HOME/automation/automation.sqlite3` with explicit `try/finally` `conn.close()`), best-effort run phase reporting returning `status_code=409` (`terminal_run`) on terminal runs, scoped `(automation_id, key)` KV store with TTL expiry, atomic `kv_increment`, and FIFO `kv_queue_push`/`kv_queue_pop`, deterministic critic refinement gate (`evaluate_critic`), 8-agent ACP registry + JSON-RPC 2.0 envelopes (`ACP_AGENT_REGISTRY`, `discover_acp_agents`, `build_acp_initialize_request`, `build_acp_prompt_request`), and universal extension manifest validator (`validate_extension_manifest` for `skill`, `plugin`, `canvas_app`, `automation`). |
| `omni_suite/wire.py` | `omni-wire` | **Cross-Surface Auto-Wiring, Dual Discipline & Precision Rules & Watchdog**: 9-surface discovery (`discover_surfaces`, reporting both `rules_synced` & `precision_rules_synced`), dual marker-delimited rule sync (`render_discipline_rules` `<4 KB`, `render_precision_and_linguistics_rules` `<3 KB`, `sync_discipline_rules(..., include_precision=True)` writing both Antigravity rule files and upserting both blocks into `CLAUDE.md`/`AGENTS.md`/`GEMINI.md` preserving user prose), bounded `<=64 KB` tail-scan context & swarm health watchdog (`inspect_context_and_swarm_health` detecting `>150K` warn, `>180K` critical, runaway `swarm_monitor`/polling loops, and cold-cache stale threads, with optional `<=500`-word staged handoffs under `$OMNI_HOME/watchdog/`), and one-command idempotent adapter (`wire_all_surfaces`). |
| `omni_suite/sensory.py` | — | `SensoryEngine` (vision capture/OCR/UI tree/diff/webcam, audio devices/listen, mouse/keyboard/window/clipboard motor with `dry_run`, headless stdlib/psutil proprioception telemetry, magnetoreception TCP probes, stateful FS watch snapshots) and `UniversalAdapter` (env discovery, masked auth status, multi-provider completion, 5-server portable registry generator). |
| `omni_suite/senses_mcp.py` | `omni-senses` | 19-tool stdio JSON-RPC 2.0 MCP server (`PROTOCOL_VERSION = "2024-11-05"`) exposing `SensoryEngine`, `UniversalAdapter`, and `lcu_computer_use` with `--stdio`, `--list-tools`, and `--doctor`. |
| `omni_suite/commander.py` | `omni-commander` | 24-tool cross-platform developer commander (`PtyManager` stateful shells, `JobManager` async jobs with atomic JSON receipts, `CodeIntel` AST/regex symbol/def/ref/search, `ArtifactTools` ZIP/TAR/ASAR/CSV inspection, CAS filesystem & sync exec) over stdio MCP and OpenAPI 3.1.0 HTTP (`ThreadingHTTPServer` with optional Bearer token auth for ChatGPT Custom GPT Actions). |
| `omni_suite/peer_bridge.py` | `omni-bridge` | Cross-agent peer bridge: `detect_peer_agents` (7 peer CLIs + 10 masked API providers), `consult_peer` (API or CLI with `OMNI_REVIEW_CHILD=1`, `dry_run`, and redacted JSON receipts under `$OMNI_HOME/state/peer_consults`), `sync_agent_instructions` (`AGENTS.md`, `CLAUDE.md`, `GEMINI.md` with workspace containment), `audit_harnesses`, and 4-tool stdio JSON-RPC 2.0 MCP server. |
| `omni_suite/mcp_server.py` | `omni-harness` | Dual-transport server (`--transport stdio` JSON-RPC 2.0 MCP or `--transport http` stdlib `http.server` OpenAPI 3.1.0) exposing **32 tools** (14 core + 13 lazy-imported v1.3.0 tools + v1.4.0 `omni_session_handoff` + v1.5.0 `omni_recursive_harness` extended with v1.9.0 `encode_interchange` & `symbol_map` actions + v1.6.0 `omni_parity_workflow` + v1.7.0 `omni_automation_workflow` + v1.8.0 `omni_surface_wire` with `include_precision` passthrough). |
| `omni_suite/run_compressed.py` | `omni-run`, `omni-tokens` | CLI wrapper preserving exact exit codes with lossless compression footer on stderr, plus telemetry dashboard/history/audit/profile/benchmark/reset subcommands (`bench` isolated to temp DB/log dirs). |
| `omni_suite/collaboration.py` | `omni-collab` | 10-provider API key auto-router (`router`, `openai`, `gemini`, `anthropic`, `openrouter`, `opencode`, `deepseek`, `groq`, `xai`, `ollama`), safe `$OMNI_HOME/.env` key manager (strict masking, POSIX `0600`), OpenAI & Anthropic chat dialects, SQLite WAL job queue with fail-closed `reconcile_unknown`, recursion-guarded peer CLI runner, and `--format json\|yaml\|markdown\|toon\|symbols` output. |
| `omni_suite/starter_skills.py` | `omni-skills` | Lists, category-filters, reads, BM25-searches, **trigger-matches for progressive disclosure** (`match_skill_triggers` / `omni-skills match`), verifies YAML frontmatter, creates custom skills (`create_custom_skill` with strict slug & path containment), and installs **49 original MIT skills** (`--pack full\|core\|<category>`) non-destructively into `$OMNI_HOME/skills` or **7 client skill directories** (`CLIENT_SKILL_RELPATHS`, including `openhands` -> `.openhands/skills`). |
| `omni_suite/guard.py` | `omni-guard` | Structural quote/segment-aware anti-false-positive lifecycle safety guard with 6 default rules (`DEFAULT_RULES`), active secret-expansion precision (zero bypasses on chained commands, subshells, `$VAR`/`$env:VAR`/`%VAR%`, or credential files), **4-tier shell risk analyzer & 3 confirmation policies** (`SECURITY_RISK_LEVELS`, `CONFIRMATION_POLICIES`, 7-rail `analyze_command_risk`, `--analyze-risk`/`--policy`/`--threshold`), optional `$OMNI_HOME/guard_rules.json` merging, **strict Antigravity camelCase protojson formatter** (`format_antigravity_protojson`, exit code `0`, debounced `PreInvocation` 50K-bucket watchdog), **6 lifecycle hook events** (`LIFECYCLE_EVENTS` / `evaluate_lifecycle_event`) across **5 hook clients** (`SUPPORTED_HOOK_CLIENTS`: `antigravity`, `gemini-cli`, `claude-code`, `codex`, `cursor`), and idempotent backup-first `install-hooks`. |
| `omni_suite/catalog.py` | `omni-catalog` | Curated directory (`data/catalog.json`, **46 entries**: 40 official upstream, Google Research & MIT OpenHands entries + 6 native/reference wireable MCPs) with Okapi BM25 search and atomic `wire` support into `$OMNI_HOME/registry.json` or `mcp_config.json`. |
| `omni_suite/gui.py` | `omni-gui` | Optional cross-platform dark-themed PySide6 desktop Control Center (`OmniSuiteControlCenter`) with **7 tabs** (`MCP Profiles & Gateway`, `BM25 Tool Finder & Live Prober`, `Token Telemetry & Compressor`, `Providers, Keys & Peer Bridge`, `Computer Use, LCU & Senses`, `Skills (49), Catalog, Parity, Auto, Wire & Guard`, and `Omni Options & Auto-Handoff`), graceful exit when PySide6 is absent, and headless `--smoke-test` reporting `starter_skills_count=49` & `interchange_formats_count=5`. |
| `omni_suite/setup_wizard.py` | `omni-setup` | Cross-platform idempotent configurator across 8 AI clients with golden backups, pre-wired 5-server `registry.json`, `--dry-run`, `--config-root`, `--install-skills` (`--skills-pack`), `--install-hooks`, `--sync-instructions`, and `--wire-all` (delegating to `omni_suite.wire.wire_all_surfaces`). |
| `omni_suite/doctor.py` | `omni-doctor` | Environment, runtime, **31 Omni CLIs**, client, MCP profile, live `--probe-mcps`, 84 native MCP tool counts, optional extras matrix, 49 skills / 5 interchange formats / 6 guard rules / 5 hook clients / 4 risk tiers / 6 lifecycle hook events / 9 discovered surfaces & watchdog readiness / 46 catalog / 8 ACP agents / 12 prompt pattern / Improvement Library lesson counts, 20 config categories (179 options / 6 presets), masked 10-provider summary, and telemetry health diagnostics. |
| `omni_suite/config.py` | `omni-config` | Unified configuration schema (`20` categories, `179` options, `6` presets), env overrides, dot-key get/set/validate/export/reset. |
| `omni_suite/auto_handoff.py` | `omni-handoff` | Automatic cross-surface Phase Handoff engine (`auto_spawn`, idempotency locks, chain-depth guards, cooldowns). |
| `omni_suite/rescue.py` | `omni-handoff` | Streaming `>1M–10M+` token chat rescue, Forensic Dossier generator, and 7-scenario simulator. |
| `omni_suite/models.py` | `omni-models` | Dynamic model/auth/subscription discovery & adaptive course-correction across local and remote backends. |
| `omni_suite/permissions.py` | `omni-permissions`, `omni-elevate` | Cross-surface permission profile sync (`paranoid`, `cautious`, `autonomous`, `full`) and sanctioned elevation with fail-closed `403` gates. |
| `omni_suite/lineage.py` | `omni-lineage` | Cross-surface ancestor/sibling/family/cousin recall graph with bounded token-budgeted digests. |
| `omni_suite/forge.py` | `omni-forge` | Subscription-first capability router and on-demand clean-room skill/MCP synthesis. |
| `omni_suite/bots.py` | `omni-bots` | Persistent AI employee roster (5 seeded bots), 12 playbooks, Docker sandbox runner (`403`-gated), and token/cost usage ledger. |
| `omni_suite/cua.py` | `omni-cua` | Computer-Use 2.0 (Cua Driver, NVIDIA NOCA & Five Controls, dynamic MCP CUA backends, Gemini CUA, DeepSeek DSH, Omni Senses, Browser-Use) and Kinetic Studio video planner. |
| `omni_suite/schema_and_audit.py` | `omni-schema` | Polyglot schema codegen (`python`, `go`, `typescript`), deterministic invariant ftest suite, and SPDX/REUSE rights helper. |
| `omni_suite/workspace.py` | `omni-workspace` | Universal Agent Workspace: headless HTTP/Web UI + Bearer auth, scoped tool policy, versioned Canvas, PR worktree planner, shell completions (31 CLIs), and verified plugin bundles. |
| `omni_suite/radar.py` | `omni-radar` | Proactive Ecosystem Radar (`scan`, symlink-cycle & plugin-skill drift detectors, CUA/NOCA summary), Multi-Gate Adversarial Verifier (`verify --deep` 6 gates), and `premortem` generator. |

## Open-Source Provenance & Licensing Boundaries

Omni Suite is a clean-room MIT-licensed implementation with zero third-party source code vendored in `src/omni_suite/`. When integrating with or cataloging upstream ecosystems:

- **OpenHands MIT Repositories (4 Cataloged Entries):** `OpenHands/OpenHands` (`openhands-agent-canvas`), `OpenHands/software-agent-sdk` (`openhands-software-agent-sdk`), `OpenHands/automation` (`openhands-automation`), and `OpenHands/extensions` (`openhands-extensions`) are MIT-licensed and indexed in `data/catalog.json` as official upstream references only.
- **`OpenHands-Cloud` Explicitly Excluded:** `OpenHands-Cloud` uses the **PolyForm Free Trial License 1.0.0** (non-redistributable) and is intentionally NOT vendored, copied, or cataloged as MIT in Omni Suite. All automation, KV, stuck-detection, condenser, critic, risk-rail, and ACP capabilities in `omni_suite.automation` and `omni_suite.guard` are original clean-room MIT Python implementations.

## Core Engineering Invariants

1. **Zero-Dependency Core + Lazy Optional Extras**: `pyproject.toml` declares `dependencies = []`. Optional extras (`[dev]`, `[gui]`, `[cua]`, `[audio]`, `[browser]`, `[all]`) are imported lazily inside methods with structured `{"ok": False, "available": False, "hint": ...}` fallbacks so core installs pass 100% on headless Linux, macOS, and Windows.
2. **Non-Destructive Config Mutation & Strict Containment**: Config mutators (`mcp_profiles`, `setup_wizard`, `guard`, `starter_skills`, `catalog`) preserve existing user servers/secrets and create backups first. File patchers (`codex_apply_patch`), custom skill creation (`create_custom_skill`), and instruction sync (`sync_agent_instructions`) strictly reject `..` traversal and out-of-root paths.
3. **Lossless Output Compression**: Short/clean output passes through unchanged. Whenever `compress_cli_output` shortens verbose output, the complete raw log is archived to disk and referenced alongside the summary.
4. **Clean Cross-Platform Process & Handle Teardown**: `PtyManager`, `JobManager`, live MCP probes, and HTTP OpenAPI servers cleanly terminate subprocesses, close pipes/handles, and join reader threads so Windows never hits file-lock errors during cleanup.
5. **Recursion, Scheme & Shell Safety**: Peer agent invocations propagate `OMNI_REVIEW_CHILD=1` and refuse nested delegation. `browser_harness_action("fetch_distilled")` permits only `http://` and `https://`. `omni-guard` blocks destructive commands with exit code `2`, and motor actions honor `dry_run=True`.
6. **Zero-PII / Zero-Secret Hygiene**: `scripts/audit_public_release.py` gates CI and every publish run, rejecting personal usernames, hardcoded OS home paths, real email domains, secret token formats, database/log/env files, and oversized binaries. Runtime provider keys live only in process environment variables or user-local `$OMNI_HOME/.env` and are strictly masked/redacted across CLI, MCP, GUI, and receipt outputs.
