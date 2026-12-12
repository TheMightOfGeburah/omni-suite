# Changelog

All notable changes to Omni Suite are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.2.0] - 2026-12-12

### Added
- **8 Original MIT-Licensed Starter Skills (`omni-skills`)**: Bundled `omni-gateway-workflow`, `omni-token-efficiency`, `omni-multi-agent-collab`, `omni-safety-guard`, `omni-mcp-fleet-doctor`, `omni-memory-and-todos`, `omni-web-extraction-tiers`, and `omni-cua-safety` under `src/omni_suite/data/skills/*/SKILL.md`, with CLI commands `list`, `read`, `search`, `verify` (YAML frontmatter validation), and non-destructive `install` (supporting `$OMNI_HOME/skills` and client directories with `--config-root` isolation).
- **Portable Shell Safety Guard & Client Hooks (`omni-guard`)**: Added 6 built-in regex safety rules (`no-destructive-rm-root`, `no-force-push-main`, `no-hard-reset-blind`, `no-secret-echo`, `no-tls-disable-global`, `no-pipe-curl-sh`), optional `$OMNI_HOME/guard_rules.json` merging (`--init-rules`), multi-harness stdin JSON hook evaluation (`gemini-cli`, `codex`, `claude-code`, `cursor`), `--test-command`, and backup-first idempotent `install-hooks`.
- **Curated Official Upstream MCP & Harness Catalog (`omni-catalog`)**: Added `src/omni_suite/data/catalog.json` indexing official upstream MCP servers (including patched versions and `GHSA-hv7x-73r7-c6pf` guidance) and AI harnesses/gateways/standards with BM25-ranked search (`list`, `search`, `info`) and atomic `wire` into `$OMNI_HOME/registry.json` or `mcp_config.json` using backups and placeholder env vars.
- **10-Provider API Key Auto-Routing & Local `.env` Manager (`omni-collab`)**: Added `PROVIDER_PRESETS` (`router`, `openai`, `gemini`, `anthropic`, `openrouter`, `opencode`, `deepseek`, `groq`, `xai`, `ollama`), priority-ordered auto-resolution overlaying process environment variables on `$OMNI_HOME/.env` (atomic writes, POSIX `0600`, strict secret masking), OpenAI & Anthropic chat dialect support, and new CLI subcommands (`providers`, `keys list|set|unset`, `chat --provider ... --dry-run`).
- **Optional PySide6 Desktop Control Center (`omni-gui` / `omni-suite[gui]`)**: Added optional `[project.optional-dependencies].gui = ["PySide6>=6.6"]` (keeping core `dependencies = []`) and a 4-tab dark-themed `OmniSuiteControlCenter` (`MCP Profiles & Gateway`, `BM25 Tool Finder & Live Prober`, `Token Telemetry & Compressor`, `Providers, Skills, Catalog & Guard`) with graceful missing-PySide6 handling and offscreen `--smoke-test`.
- **Expanded Setup, Doctor & CI Matrix**: Added `--install-skills` and `--install-hooks` to `omni-setup`, added `starter_skills_count`, `guard_rules_count`, `catalog_entries_count`, and masked `providers_summary` to `omni-doctor`, and expanded `.github/workflows/ci.yml` to smoke-test `omni-skills`, `omni-guard`, `omni-catalog`, and `omni-collab providers` across Ubuntu, macOS, and Windows.

## [1.1.0] - 2026-12-11

### Added
- **BM25-Ranked Zero-Spawn Tool Search (`search_cached_tools`)**: Upgraded cached MCP tool search in `omni_suite.mcp_profiles` with pure-stdlib Okapi BM25 (`k1=1.5`, `b=0.75`) over field-weighted tokenized tool names (`3x`), server names (`2x`), domain pack IDs (`1.5x`), and descriptions (`1x`), returning rounded float `score` values while remaining 100% backwards-compatible.
- **Built-in Live Stdio MCP Fleet Prober (`probe_mcp_fleet`)**: Added strict-timeout JSON-RPC 2.0 (`initialize` -> `notifications/initialized` -> `tools/list`) fleet health probing with guaranteed Windows/POSIX process-tree teardown and zero secret exposure. Exposed via `omni-mcp-profile probe [--all] [--server NAME] [--timeout N] [--json]` and `omni-doctor --probe-mcps [--timeout N] [--json]`.
- **Delta/Diff-Aware CLI Compression (`compress_cli_delta`)**: Added diff-aware repeated-run CLI output compression in `omni_suite.token_reducer` that collapses identical runs to compact summaries and emits changed/added lines while guaranteeing error and traceback preservation with SQLite WAL telemetry tracking.
- **16-Mode `omni_token_optimizer`**: Wired `compress_cli_delta` and `profile_probe` into `OPTIMIZER_MODES` (16 modes total) and `omni-harness` while preserving the 14-tool MCP surface unchanged.
- **Dynamic Version Tag Detection**: `publish.ps1` and `publish.sh` now automatically read the default release tag from `pyproject.toml` (falling back to `v1.1.0`).

## [1.0.0] - 2026-12-11

### Added
- **Universal 5-Tool MCP Gateway (`omni-gateway`)**: Cross-platform stdio JSON-RPC 2.0 multiplexer (`omni_status`, `omni_refresh`, `omni_search_tools`, `omni_describe_tool`, `omni_call_tool`) with lazy downstream server spawning and `gateway`/`delta`/`full` modes.
- **Composable MCP Profile Manager (`omni-mcp-profile`)**: Cross-OS client discovery, base profiles (`meta-gateway`, `core-coding`, `full-omni`), extensible domain packs (`$OMNI_HOME/packs.json`), `custom-other` catch-all preservation, golden backup/restore, zero-spawn cached tool search, and secret-free cross-client audit.
- **Lossless Token Optimizer & Telemetry (`omni-run`, `omni-tokens`)**: CLI ANSI/dedup compression with raw log archival, Python/TS/JS/Rust/Go AST structural compression, `caveman_terse`, `ponytail_audit`, 14-mode `omni_token_optimizer`, and thread-safe SQLite WAL telemetry ledger.
- **Context Guard & Dialect Translator (`OmniContextGuard`, `OmniDialectTranslator`)**: EMA-calibrated token estimation, tool-pair-safe context trimming, LRU branch memory, and OpenAI <-> Anthropic message translation.
- **Portable Local Harness (`omni-harness`)**: Dual-transport stdio MCP and HTTP OpenAPI server exposing 14 tools (CAS file editing, symbol search, command execution, memory, todos, skills, local harness detection, token optimization).
- **Cross-Agent Collaborator (`omni-collab`)**: SQLite WAL job queue with fail-closed `reconcile_unknown`, env-only OpenAI-compatible router adapter, and `OMNI_REVIEW_CHILD=1` recursion-guarded peer CLI delegation.
- **Setup Wizard & Diagnostics (`omni-setup`, `omni-doctor`)**: Auto-detection and idempotent configuration across 8 AI clients with golden backups and `--dry-run` preview.
- **Release Operations**: Cross-platform installers (`install.ps1`, `install.sh`), secret-gated GitHub publishers (`publish.ps1`, `publish.sh`), zero-tolerance privacy/secret auditor (`scripts/audit_public_release.py`), GitHub Actions matrix CI, 8 client example templates, and standalone `pytest` suite.
