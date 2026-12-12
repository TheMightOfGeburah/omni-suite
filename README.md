# Omni Suite

Universal, zero-dependency Python 3.10+ toolkit for AI coding agents: **5 native MCP servers (81 native tools)** covering lazy MCP multiplexing (`omni-gateway`), unified local harness (`omni-harness`), cross-platform multi-sensory computer use (`omni-senses`), stateful PTY/jobs/code-intel/OpenAPI commander (`omni-commander`), and cross-agent peer bridge (`omni-bridge`), plus **17 CLIs** (including `omni-prompt` for **12 Omni Prompt Patterns**, top-expert gap rewriting, Harness² two-level recursion, and deterministic IFEval constraint verification, alongside `omni-handoff` with the **Omni-Adaptive Policy Engine**, multi-harness auto-compact presets, and immutable `<=500`-word Phase Handoffs), **composable MCP profiles**, **lossless CLI/delta/AST token optimization**, **10-provider API key auto-routing**, **35 original MIT starter skills**, **portable safety guard hooks**, **41 curated catalog entries**, and an **optional 6-tab PySide6 desktop Control Center**.

Works out of the box on **Windows, macOS, and Linux** across Antigravity, Claude Desktop, Claude Code, Codex CLI, Gemini CLI, OpenCode, Cursor, Hermes, and ChatGPT Custom GPT Actions.

## Why Omni Suite?

Modern agent setups often register 30 to 60+ MCP servers across multiple editors and CLIs. Every enabled tool schema is serialized into every prompt prefix, raw compiler/test/diff output regularly burns tens of thousands of tokens per turn, and wiring skills, safety hooks, desktop CUA senses, stateful shells, and multi-provider API keys across multiple harnesses is fragmented.

Omni Suite solves these problems cleanly using only the Python standard library in core (`dependencies = []`), with strictly optional extras (`[gui]`, `[cua]`, `[audio]`, `[browser]`, `[all]`):

| Workload | Baseline | With Omni Suite v1.5.0 | Measured Reduction / Guarantee |
| --- | --- | --- | --- |
| Multi-server MCP tool prefix (48 servers -> `core-coding` + 5-tool `omni-gateway`) | Full eager schema injection | 5 lazy meta-tools + focused profile | **~91% fewer prefix tokens** |
| Verbose build / test / ANSI terminal logs (`omni-run`, `compress_cli_output`, `compress_cli_delta`) | Raw stdout/stderr | Deduplicated / diff-aware summary + full raw log on disk | **Up to ~97% compression** |
| Large source files (`compress_code_ast`) | Full source file dump | Structural signatures (Python AST + TS/JS/Rust/Go) | **~75–92% compression** |
| Session quota, cache TTL & phase handoff (`omni-handoff`) | Per-prompt compaction / uncached re-prefills / >200K 2x cliff | Omni-Adaptive Policy Engine (`8K`–`2M+`), 4 presets (`omni-optimal` default), immutable `<=500`-word handoff + Curator Digest | Prevents 200K pricing cliff & cache busting |
| Pre-task prompt synthesis, recursive harness tuning & constraint checks (`omni-prompt`) | Ad-hoc prompts & subjective LLM-judge checks | 12 Omni Prompt Patterns, top-expert gap rewrite, Harness² Propose-Probe-Compose + BM25 Improvement Library, deterministic IFEval verifier | Surfaces blind spots, prevents Goodhart drift, zero-judge verification |
| Context overflow guard (`OmniContextGuard`) | Unbounded history truncation | EMA-calibrated estimator + tool-pair-safe trimming | Prevents broken tool call chains |
| Agent shell safety (`omni-guard`) | Unguarded destructive commands | 6 built-in regex rules + portable hooks across 4 clients | Blocks force-push, `rm -rf /`, secret echo, TLS disable |
| Multi-provider routing (`omni-collab` & `omni-bridge`) | Per-tool hardcoded keys | 10-provider auto-router over env vars + gitignored `$OMNI_HOME/.env` | Masked keys, zero secret leakage, redacted receipts |
| Desktop CUA, DOM distillation & static analysis (`omni-senses` & `omni-harness`) | Heavy platform-locked stacks | Zero-dep stdlib core + lazy optional Pillow/psutil/numpy/Playwright | Graceful headless degradation across all 3 OSes |

## Architecture

```mermaid
flowchart LR
    Clients["AI Clients (Antigravity, Claude, Codex, Gemini, OpenCode, Cursor, Hermes, ChatGPT Actions)"]
    Gateway["omni-gateway (5-Tool Lazy MCP Multiplexer)"]
    Harness["omni-harness (29-Tool Stdio MCP & HTTP OpenAPI Hub)"]
    Commander["omni-commander (24-Tool PTY, Jobs, Code Intel & OpenAPI 3.1)"]
    Senses["omni-senses (19-Tool Vision, Audio, Motor, Telemetry & LCU)"]
    Bridge["omni-bridge (4-Tool Peer Consult, Instruction Sync & Audit)"]
    Profiles["omni-mcp-profile (5 Base Profiles, 9 Packs, BM25 Search & Live Prober)"]
    Tokens["omni-run, omni-tokens & omni-handoff (Compression, Adaptive Policy & Handoffs)"]
    Prompts["omni-prompt (12 Patterns, Expert Rewrite, Harness2 Recursion & IFEval Verifier)"]
    Collab["omni-collab (10-Provider Auto-Router, .env Keys & WAL Queue)"]
    Ecosystem["omni-skills (35), omni-guard (6) & omni-catalog (41)"]
    Gui["omni-gui (Optional 6-Tab PySide6 Desktop Control Center)"]
    Downstream["Downstream MCP Servers (Lazy-Spawned via registry.json)"]

    Clients -->|"stdio JSON-RPC 2.0"| Gateway
    Clients -->|"stdio / HTTP"| Harness
    Clients -->|"stdio / OpenAPI 3.1"| Commander
    Clients -->|"stdio JSON-RPC 2.0"| Senses
    Clients -->|"stdio JSON-RPC 2.0"| Bridge
    Clients -.->|"config toggle + golden backup"| Profiles
    Clients -.->|"hooks & SKILL.md"| Ecosystem
    Gateway -->|"on-demand spawn"| Downstream
    Harness --> Tokens
    Harness --> Prompts
    Harness --> Senses
    Harness --> Bridge
    Clients -->|"CLI wrapper"| Tokens
    Clients -->|"CLI / patterns"| Prompts
    Clients -->|"bounded jobs & chat"| Collab
    Gui --> Profiles
    Gui --> Tokens
    Gui --> Prompts
    Gui --> Collab
    Gui --> Senses
    Gui --> Ecosystem
```

## Five Native MCP Servers (81 Native Tools)

| MCP Server | CLI Command | Tools | Transport | Core Capabilities |
| --- | --- | ---: | --- | --- |
| `omni-gateway` | `omni-gateway` | 5 | stdio JSON-RPC 2.0 | Lazy-spawning MCP multiplexer (`omni_status`, `omni_refresh`, `omni_search_tools`, `omni_describe_tool`, `omni_call_tool`) with `gateway`, `delta`, and `full` modes. |
| `omni-harness` | `omni-harness` | 29 | stdio MCP + HTTP OpenAPI 3.1 | Unified agent hub: CAS files, shell compression, 16-mode token optimizer, memory, todos, PTY, Codex V4A patches, LCU/senses, browser DOM distillation, long-horizon loops, REA static analysis, PEAP convergence, peer bridge, skills manager, harness audit, mode/model control, `omni_session_handoff` (adaptive policy, quota governor, compact thresholds, immutable handoffs), and `omni_recursive_harness` (12 prompt patterns, top-expert gap rewrite, IFEval deterministic verifier, 8-component Harness² recursion & BM25 Improvement Library). |
| `omni-commander` | `omni-commander` | 24 | stdio MCP + HTTP OpenAPI 3.1 (Bearer auth) | Cross-platform developer commander: CAS filesystem (`7`), sync exec (`1`), stateful PTY sessions (`5`), async background jobs with JSON receipts (`5`), AST/regex code intelligence (`4`), and ZIP/TAR/ASAR/CSV inspection (`2`). Ready for ChatGPT Custom GPT Actions. |
| `omni-senses` | `omni-senses` | 19 | stdio JSON-RPC 2.0 | Multi-sensory & universal adapter: vision capture/OCR/UI tree/diff/webcam, audio devices/listen, mouse/keyboard/window/clipboard motor (with `dry_run`), proprioception telemetry, magnetoreception network probes, stateful FS snapshots, env/auth/complete/registry adapters, and LCU computer use. |
| `omni-bridge` | `omni-bridge` | 4 | stdio JSON-RPC 2.0 | Cross-agent peer consultation (`consult_peer` over 10 API providers or 6 local CLIs with `OMNI_REVIEW_CHILD=1` guard & redacted receipts), `peer_list`, portable `AGENTS.md`/`CLAUDE.md`/`GEMINI.md` sync, and `harness_audit`. |

## One-Command Install

Omni Suite installs into an isolated virtual environment (`%LOCALAPPDATA%\omni-suite\.venv` on Windows, `$HOME/.local/share/omni-suite/.venv` on macOS/Linux) using `uv` when available or `python -m venv` + `pip`, and wires all 17 CLI commands onto your user `PATH` without duplicates.

### Windows (PowerShell)

```powershell
# From a local checkout:
.\install.ps1

# Preview without modifying disk or PATH:
.\install.ps1 -DryRun

# Or directly from GitHub:
.\install.ps1 -RepoUrl "https://github.com/TheMightOfGeburah/omni-suite.git"
```

### macOS / Linux (Bash)

```bash
# From a local checkout:
chmod +x install.sh
./install.sh

# Preview without modifying disk or shell profile:
./install.sh --dry-run

# Or directly from GitHub:
./install.sh --repo-url "https://github.com/TheMightOfGeburah/omni-suite.git"
```

### Optional Extras (Zero-Dependency Core)

Core installation has **zero third-party runtime dependencies** (`dependencies = []`). Install optional capability extras only when needed:

```bash
# Core zero-dependency package + pytest
python -m pip install -e ".[dev]"
pytest -q

# Optional 6-tab PySide6 desktop Control Center
python -m pip install "omni-suite[gui]"

# Optional CUA vision & detailed telemetry (Pillow + psutil)
python -m pip install "omni-suite[cua]"

# Optional audio spectral analysis (numpy)
python -m pip install "omni-suite[audio]"

# Optional Playwright browser automation
python -m pip install "omni-suite[browser]"

# Install GUI + CUA + Audio extras together
python -m pip install "omni-suite[all]"
```

## CLI Commands (17 Total)

| Command | Purpose |
| --- | --- |
| `omni-setup` | Auto-detect installed AI clients and idempotently configure profiles, pre-wired 5-server `registry.json`, starter skills (`--install-skills`, `--skills-pack full\|core\|<cat>`), safety hooks (`--install-hooks`), and cross-agent instruction files (`--sync-instructions`) with golden backups and `--dry-run`. |
| `omni-doctor` | Inspect OS/Python version, runtimes, all 17 CLIs, detected AI clients, active MCP profile, live stdio MCP fleet health (`--probe-mcps`), native MCP tool totals (`81`), optional extras readiness, 35 skills / 6 guard rules / 41 catalog / 12 prompt pattern counts, masked 10-provider summary, and telemetry health. |
| `omni-mcp-profile` | List, estimate, apply, BM25-ranked zero-spawn search, live-probe (`probe`), audit, and restore composable MCP server profiles (`meta-gateway`, `core-coding`, `desktop-cua`, `full-parity`, `full-omni` + 9 domain packs). |
| `omni-gateway` | Cross-platform stdio JSON-RPC 2.0 MCP multiplexer collapsing any number of downstream MCP servers behind 5 lazy meta-tools. |
| `omni-harness` | Standalone local harness over stdio MCP or HTTP OpenAPI (`--transport stdio\|http`, `--list-tools`, `--openapi`) exposing 29 tools (including 16-mode token optimizer, PTY, Codex V4A patcher, LCU/senses, browser distiller, long-horizon loop, REA deconstruct, PEAP, peer bridge, skills manager, `omni_session_handoff`, and `omni_recursive_harness`). |
| `omni-senses` | 19-tool multi-sensory & universal adapter MCP server (`--stdio`, `--list-tools`, `--doctor`). |
| `omni-commander` | 24-tool local developer commander over stdio MCP or OpenAPI 3.1.0 HTTP server (`--transport stdio\|http`, `--token`, `--list-tools`, `--openapi`). |
| `omni-bridge` | Cross-agent peer consultation, portable `AGENTS.md`/`CLAUDE.md`/`GEMINI.md` instruction sync, harness parity auditor, and 4-tool stdio MCP server (`--stdio`, `--list-tools`, `peers`, `consult`, `sync-instructions`, `audit`). |
| `omni-handoff` | **Omni-Adaptive Policy Engine** (`adaptive`), cache-TTL quota governor (`governor`), multi-harness auto-compact threshold & preset manager (`compact-threshold presets\|preset\|get\|set\|unset`), and immutable `<=500`-word 6-section Phase Handoff generator + Curator Digest (`create`, `validate`). |
| `omni-prompt` | **Omni Recursive Harness² & Expert Prompt Synthesizer**: browse **12 Omni Prompt Patterns** (`patterns`), run top-professional gap audit & request rewriting (`expert-rewrite`), deterministically verify IFEval constraints & secret hygiene (`verify-constraints`), validate cross-channel model IDs (`validate-channel`), snapshot 8-component harnesses (`harness-init`), run parallel/sequential Propose-Probe-Compose refinement (`recurse`), and persist/search BM25 Improvement Library lessons (`reflect`, `library`). |
| `omni-run` | Run any shell command while preserving its exit code, compressing verbose/ANSI output losslessly and saving the full raw log to disk. |
| `omni-tokens` | Inspect token savings ledger (`status`, `history`, `audit`, `profiles`, `bench`, `reset`). |
| `omni-collab` | 10-provider API key auto-router (`providers`, `keys list\|set\|unset`, `chat --provider auto\|...`), SQLite WAL cross-agent job queue, and recursion-guarded peer CLI review dispatcher. |
| `omni-skills` | List, filter by category, read, search, verify, create custom `SKILL.md` playbooks (`create`), and install the 35 bundled MIT-licensed skills (`--pack full\|core\|<category>`) into `$OMNI_HOME/skills` or client skill directories. |
| `omni-guard` | Portable pre-tool shell safety guard with 6 built-in regex rules, customizable `$OMNI_HOME/guard_rules.json`, multi-harness JSON hook evaluation (`gemini-cli`, `codex`, `claude-code`, `cursor`), and `install-hooks`. |
| `omni-catalog` | Search (BM25-ranked), inspect, and safely wire 41 curated official upstream & Omni-native MCP servers, harnesses, and Google Research standards into `$OMNI_HOME/registry.json` or `mcp_config.json` with backup and placeholder env vars. |
| `omni-gui` | Optional cross-platform dark-themed PySide6 desktop Control Center (`6` tabs covering MCP profiles/gateway, BM25 finder & live prober, token telemetry + compressor + Auto-Compact Preset / `Omni-Adaptive Auto-Tune` controls, providers/keys & peer bridge, computer use/LCU/senses, and 35 skills / 41 catalog / 12 prompts & Harness² dry-run / guard; supports `--smoke-test`). |

## Omni-Adaptive Policy Engine, Multi-Harness Presets & Phase Handoffs (`omni-handoff`)

`omni-handoff` replaces static one-size-fits-all compaction guesses with research-backed, provider-aware quota and prompt-cache discipline:

- **Zero-Overflow Adaptive Math (`8K`–`2M+` windows)**: `omni-handoff adaptive` computes safe compaction and handoff limits across any model window (`8K` to `2M+`), task mode (`sprint`, `coding`, `refactor`, `research`), plan tier (`pro`, `ultra`, `max`, `api`, `free`, `local`), and remaining quota percentage (`100%` -> `25%` -> `10%`), guaranteeing `0 < handoff_target <= compact_threshold < window` and Claude's verified lower-only bound (`1 <= CLAUDE_AUTOCOMPACT_PCT_OVERRIDE <= 83`).
- **Provider-Aware Cache TTLs & Gemini 4 Mechanics**: Uses `3600s` (`1h`) TTL for Claude subscription main sessions (`pro`/`ultra`/`max`), `300s` (`5m`) for Claude subagents and Gemini/Codex/API sessions, enforces `200K` pricing-cliff protection (`PROACTIVE_PRE_CLIFF_HANDOFF` before crossing 2x long-context pricing on `pro`/`api`/`free`), and warns on Gemini 4 `<2,050`-token micro-turn deltas (alongside the `4,096`-token minimum static prefix rule) and per-prompt compaction anti-patterns.
- **4 Multi-Harness Auto-Compact Presets (`omni-optimal` default)** managed in `$OMNI_HOME/.env` with ready-to-paste snippets for Antigravity (`AGY_CLI_AUTO_COMPACT_OVERRIDE`), Claude Code (`CLAUDE_AUTOCOMPACT_PCT_OVERRIDE`), Codex (`model_auto_compact_token_limit` at the root of `~/.codex/config.toml`), and Gemini CLI (`"model": {"compressionThreshold": ...}` in `~/.gemini/settings.json`):

| Preset | Antigravity (`AGY_CLI_AUTO_COMPACT_OVERRIDE`) | Claude Code (`<=83%`) | Codex (`model_auto_compact_token_limit`) | Gemini (`compressionThreshold`) | Handoff Target |
| --- | --- | ---: | ---: | ---: | --- |
| `omni-optimal` (default) | `180K` | `70%` | `180000` | `0.18` | `150K` |
| `quota-saver` | `120K` | `60%` | `120000` | `0.12` | `100K` |
| `balanced-300k` | `300K` | `75%` | `300000` | `0.30` | `180K` |
| `deep-research` | `500K` | `83%` | `500000` | `0.50` | `300K` |

- **Immutable `<=500`-Word Phase Handoffs & Curator Digest**: `omni-handoff create` captures real git `HEAD`/branch/dirty state (or non-git 4-char ID), enforces a strict 6-section format (`Goal & Scope`, `Repo State`, `Decisions & Dead Ends`, `Active File Map`, `Checks & Open Gaps`, `Next Step`), scrubs secrets and OS home paths, guarantees immutable file writes (auto-disambiguating `-2.md` or raising `FileExistsError` on explicit path collisions), and emits both a 3-step Closing Paste-Block (with git drift check and untrusted-session-notes zero-standing-approval rule) and an external-advisor Curator Digest.

## Expert Prompt Synthesis, Harness² Two-Level Recursion & IFEval Verifier (`omni-prompt`)

`omni-prompt` (and the 29th `omni-harness` tool `omni_recursive_harness`) provides a clean-room MIT toolkit for structured prompting, two-level recursive harness engineering, and deterministic output verification:

- **12 Omni Prompt Patterns (`omni-prompt patterns`)**: Practitioner templates across `prompt-synthesis`, `recursive-harness`, `architecture`, `verification`, `debugging`, `orchestration`, `reverse-engineering`, `delivery`, `research`, and `optimization` — including `expert-gap-audit`, `propose-probe-compose`, `experience-reflector`, `paper-orchestra-research`, and `scientific-tuning-playbook`.
- **Top-Professional Gap Audit & Request Rewriter (`omni-prompt expert-rewrite`)**: Surfaces unasked edge cases, security/privacy checks, Windows `PYTHONUTF8=0` portability constraints, `<5`-file plans with `Re-plan if` triggers, concrete done criteria, and anti-Goodhart proxy-metric guardrails (`score`, `leaderboard`, `grader`, `rubric`, `benchmark`, `evaluation`).
- **Harness² Two-Level Recursion (`harness-init`, `recurse`, `reflect`, `library`)**: Manages atomic SHA-256 snapshots across all **8 harness components** (`system_prompt`, `guardrails`, `memory`, `skills`, `tool_guidance`, `scripts`, `subagents`, `plugins`), runs ground-truth-free **Propose -> Probe -> Compose** contrastive refinement in `parallel` (`2*k` candidates) and `sequential` (`k` steps) topologies with `--dry-run`, and persists deduplicated, BM25-ranked lessons under `$OMNI_HOME/state/harness2/`.
- **Deterministic IFEval Constraint Verifier (`omni-prompt verify-constraints`)**: Verifies `max_words`, `min_words`, `required_sections`, `required_keywords`, `forbidden_keywords`, `must_be_json`, `max_bullets`, `require_code_block`, and `no_secrets` (with `--allow-secrets` override) with zero LLM-judge guesswork.
- **Cross-Channel Model Validation (`omni-prompt validate-channel`)**: Validates channel-specific model identifier contracts across `antigravity`, `claude_cli`, `codex`, `opencode` (`provider/model`), `gemini_cli`, and `router`.

Clean-room MIT implementation inspired by [Google Research](https://github.com/google-research), [google-research/google-research](https://github.com/google-research/google-research) (IFEval, Tuning Playbook, TableRAG, Code-as-Policies), and [google-research/harness2](https://github.com/google-research/harness2) (arXiv:2610.14224, Apache-2.0) — zero upstream code vendored.

## Bundled Starter Skills (`omni-skills`, 35 Original MIT Skills)

Omni Suite ships **35 original, portable, MIT-licensed `SKILL.md` playbooks** with validated YAML frontmatter aligned with the [Agent Skills (`SKILL.md`)](https://github.com/anthropics/skills) format, organized into 5 categories (`--pack core` installs the original 8, `--pack full` installs all 35, or pass any category name):

- **Core (8):** `omni-gateway-workflow`, `omni-token-efficiency`, `omni-multi-agent-collab`, `omni-safety-guard`, `omni-mcp-fleet-doctor`, `omni-memory-and-todos`, `omni-web-extraction-tiers`, `omni-cua-safety`
- **Orchestration (10):** `omni-collaboration`, `omni-cua-senses`, `omni-expert-prompting`, `omni-goal-execution`, `omni-harnesses`, `omni-motherbox-harness`, `omni-parallel-boost`, `omni-quota-cache-discipline`, `omni-recursive-harness`, `omni-session-handoff`
- **Engineering (10):** `omni-ai-ml`, `omni-backend-api`, `omni-browser-automation`, `omni-code-quality`, `omni-data-cloud`, `omni-devops-git`, `omni-python-systems`, `omni-reveng-analysis`, `omni-security-audit`, `omni-web-mobile`
- **Creative (5):** `omni-3d-blender`, `omni-audio-midi`, `omni-gamedev`, `omni-office-docs`, `omni-sprites-pixelart`
- **Science (2):** `omni-google-research-patterns`, `omni-science-bio`

Create validated custom skills at any time with `omni-skills create --name my-playbook --description "..." --body "..."`.

## Ecosystem & Upstream Standards (`omni-catalog`, 41 Curated Entries)

`omni-catalog` curates **41 entries** (35 verified official upstream MCP servers, harnesses, gateways, and Google Research standards + 6 wireable native/reference MCP entries including `omni-gateway`, `omni-harness`, `omni-senses`, `omni-commander`, `omni-bridge`, and `mcp-everything-ref`) without vendoring third-party code:

- [Official MCP Registry](https://github.com/modelcontextprotocol/registry) (`v1.8.26`, API `v0.1`)
- [Agent Skills (`SKILL.md`)](https://github.com/anthropics/skills) — Official portable `SKILL.md` specification
- [AGENTS.md](https://github.com/agentsmd/agents.md) — Official MIT cross-agent repository instructions specification
- [LiteLLM](https://github.com/BerriAI/litellm) (`v1.113.3`) — Universal multi-provider OpenAI-compatible LLM proxy compatible with `omni-collab`'s `router` preset
- [Google Research](https://github.com/google-research) — [google-research/harness2](https://github.com/google-research/harness2) (arXiv:2610.14224, Apache-2.0), [google-research/google-research](https://github.com/google-research/google-research), Paper Orchestra, Deep Learning Tuning Playbook, TimesFM, and TabFM

## 10-Provider API Key Auto-Routing (`omni-collab` & `omni-bridge`)

Omni Suite automatically resolves the first configured provider in priority order across process environment variables (highest priority) and a local `$OMNI_HOME/.env` file (created atomically with `0600` permissions on POSIX, never committed to git):

`router` -> `openai` -> `gemini` -> `anthropic` -> `openrouter` -> `opencode` -> `deepseek` -> `groq` -> `xai` -> `ollama`

Raw keys are never printed or returned in JSON output; all status, audit, key management, and peer consultation receipts emit masked or redacted indicators only.

## Quick Examples

```bash
# 1. Inspect your environment, all 17 CLIs, 81 native MCP tools, extras, and masked providers
omni-doctor --json

# 2. Preview full-parity client configuration with skills, hooks, and synced AGENTS/CLAUDE/GEMINI.md
omni-setup --dry-run --profile full-parity --install-skills --install-hooks --sync-instructions --json

# 3. Inspect native MCP server tool catalogs & OpenAPI 3.1 schema
omni-harness --list-tools --json
omni-senses --list-tools --json
omni-senses --doctor --json
omni-commander --list-tools --json
omni-commander --openapi --json
omni-bridge --list-tools --json

# 4. Run cross-harness audit, dry-run peer consult, or sync workspace agent instructions
omni-bridge audit --json
omni-bridge consult --peer auto --dry-run --json "Review this pull request"
omni-bridge sync-instructions --workspace . --dry-run --json

# 5. Inspect, filter, verify, or create skills (35 bundled)
omni-skills list --json
omni-skills list --category orchestration --json
omni-skills verify --json
omni-skills install --pack core --dry-run --json

# 6. Run Omni-Adaptive Policy Engine, Quota Governor, Presets & Immutable Phase Handoffs
omni-handoff adaptive --model gemini --tier pro --tokens 140000 --json
omni-handoff governor --current-tokens 120000 --seconds-since-last-turn 180 --json
omni-handoff compact-threshold presets --json
omni-handoff compact-threshold preset omni-optimal --json
omni-handoff create --goal "Finish release verification" --dry-run --json

# 7. Run Omni Prompt Patterns, Top-Expert Gap Rewrite, IFEval Verifier & Harness^2 Recursion
omni-prompt patterns --json
omni-prompt expert-rewrite --request "Design resilient MCP gateway" --json
omni-prompt verify-constraints --text '{"ok": true}' --must-be-json --json
omni-prompt recurse --task "Improve MCP latency" --mode parallel --k 2 --dry-run --json

# 8. Inspect safety guard rules and browse/wire the 41-entry catalog
omni-guard --list-rules --json
omni-catalog list --json
omni-catalog search "harness2" --json

# 9. Benchmark lossless CLI/AST compression and wrap noisy commands
omni-tokens bench --json
omni-run -- pytest -vv

# 10. Launch the optional 6-tab PySide6 Control Center (or headless smoke test)
omni-gui
QT_QPA_PLATFORM=offscreen omni-gui --smoke-test
```

## Configuration & State Isolation

All runtime state lives under `OMNI_HOME` (default: `~/.omni-suite`):

- `$OMNI_HOME/.env` — Optional local provider API keys managed safely via `omni-collab keys` (process env vars always take precedence; never committed to git)
- `$OMNI_HOME/registry.json` — Downstream MCP servers for `omni-gateway` (pre-wired with all 5 native Omni Suite MCP servers on setup; see [examples/registry.example.json](examples/registry.example.json))
- `$OMNI_HOME/packs.json` — Optional custom domain packs (see [examples/packs.custom.example.json](examples/packs.custom.example.json))
- `$OMNI_HOME/guard_rules.json` — Optional custom `omni-guard` regex rules created via `omni-guard --init-rules`
- `$OMNI_HOME/state/token_telemetry.sqlite3` — WAL-mode token savings ledger (overridable via `OMNI_TOKEN_TELEMETRY_DB`)
- `$OMNI_HOME/state/cmd_logs/` — Raw command logs kept by `omni-run` (overridable via `OMNI_CMD_LOG_DIR`)
- `$OMNI_HOME/state/jobs/` — Persistent async `omni-commander` background job logs and JSON receipts
- `$OMNI_HOME/state/peer_consults/` — Redacted `omni-bridge` peer consultation JSON receipts
- `$OMNI_HOME/state/long_horizon/` & `$OMNI_HOME/state/peap/` — Long-horizon Plan-Act-Verify-Compact and PEAP convergence ledgers
- `$OMNI_HOME/state/fs_snapshots/` & `$OMNI_HOME/state/sensory/` — Stateful filesystem watch snapshots and sensory capture artifacts
- `$OMNI_HOME/state/harness2/` — Persisted 8-component Harness² snapshots (`harnesses/`), refinement run receipts (`runs/`), and BM25 Improvement Library (`library/improvement_library.json`)
- `$OMNI_HOME/memory/` — Portable Markdown + JSONL persistent memory
- `$OMNI_HOME/skills/` — Installed local and custom `SKILL.md` skills

No API keys, tokens, cookies, or personal paths are ever bundled in the repository.

## Documentation

- [QUICKSTART.md](QUICKSTART.md) — 5-minute walkthrough across all 17 CLIs and 5 native MCP servers
- [ARCHITECTURE.md](ARCHITECTURE.md) — 23-module layout, protocol contracts, and invariants
- [PUBLISH_GUIDE.md](PUBLISH_GUIDE.md) — Secret-gated 2-command GitHub release workflow
- [SECURITY.md](SECURITY.md) — Privacy guarantees, audit script, and vulnerability reporting
- [CONTRIBUTING.md](CONTRIBUTING.md) — Development setup and PR checks
- [CHANGELOG.md](CHANGELOG.md) — Release history

## License

Released under the [MIT License](LICENSE).
