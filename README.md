# Omni Suite

Universal, zero-dependency Python 3.10+ toolkit for AI coding agents: **5 native MCP servers (84 native tools)** covering lazy MCP multiplexing (`omni-gateway`), unified local harness (`omni-harness`), cross-platform multi-sensory computer use (`omni-senses`), stateful PTY/jobs/code-intel/OpenAPI commander (`omni-commander`), and cross-agent peer bridge (`omni-bridge`), plus **31 CLIs** (including `omni-radar` for **Proactive Ecosystem Radar, Multi-Gate Adversarial Verification chaining AST purity + `ruff`/`ty`/`bandit`, and First-Principles Pre-Mortem generation**; `omni-workspace` for **headless HTTP/Web UI & remote attach, isolated GitHub PR worktree reviews, granular tool allow/deny policies & multi-dir containment, versioned Canvas artifacts, unified token/cost stats, PowerShell/Bash/Zsh completions & verified plugin bundles**; `omni-cua` for **Computer-Use 2.0 orchestration across Cua Driver background accessibility trees, Gemini Computer Use 0..999 grids, DeepSeek Harness `dsh --profile cua-mcp` with per-app consent & `WINDOW_CHANGED` guards, plus Kinetic narrated motion-graphics video planning**; `omni-schema` for **versioned YAML/JSON entity schema validation, Python/Go/TypeScript codegen, deterministic `ftest` tool-contract testing & SHA-256 investigation dossiers**; `omni-bots` for **persistent named AI employee rosters, per-bot subscription-first model routing, local Docker sandbox planning, per-provider usage/cost ledgers, anywhere context drops, isolated bot memory & 12 decoupled playbooks**; `omni-lineage` for **evidence-derived kinship graphs & automatic ancestor/sibling/family/cousin recall across CLIs, IDEs, chats, and clouds**; `omni-forge` for **universal capability resolution, subscription-first routing, and quarantine-verified on-demand Skill + stdio MCP server scaffolding**; `omni-permissions` & `omni-elevate` for **cross-surface/IDE/terminal permission auto-sync & sanctioned Windows UAC / POSIX sudo elevation**; `omni-models` for **zero-hardcode dynamic model discovery across CLI subscriptions, local/gateway servers, Codexless, and local weight files + universal API key/subscription detection & automatic course-correction**; `omni-config` & `omni-wire config` for the unified **'Options for Absolutely Everything'** schema across **20 categories / 179 options / 6 presets**; `omni-handoff` for **zero-loss >1M–10M+ streaming forensic rescue, live Mission Ledgers, multi-surface fleet rescue, 7-scenario stress simulation & automatic zero-copy-paste continuation**; `omni-wire`; `omni-auto`; `omni-parity`; and `omni-prompt`), **composable MCP profiles**, **lossless CLI/delta/AST token optimization**, **universal API key & subscription auto-routing**, **49 original MIT starter skills**, **structural anti-false-positive 6-event portable lifecycle safety guard hooks across 5 clients**, **46 curated catalog entries**, **full streaming `.asar` inspection**, and an **optional 7-tab PySide6 desktop Control Center** (featuring Tab 7: *Omni Options & Auto-Handoff*).

Works out of the box on **Windows, macOS, and Linux** across Antigravity, Claude Desktop, Claude Code, Codex CLI, Gemini CLI, OpenCode, OpenHands / Agent Canvas, Cursor, Hermes, and ChatGPT Custom GPT Actions.

## Why Omni Suite?

Modern agent setups often register 30 to 60+ MCP servers across multiple editors and CLIs. Every enabled tool schema is serialized into every prompt prefix, raw compiler/test/diff output regularly burns tens of thousands of tokens per turn, and wiring skills, safety hooks, desktop CUA senses, stateful shells, and multi-provider API keys across multiple harnesses is fragmented.

Omni Suite solves these problems cleanly using only the Python standard library in core (`dependencies = []`), with strictly optional extras (`[gui]`, `[cua]`, `[audio]`, `[browser]`, `[all]`):

| Workload | Baseline | With Omni Suite v2.12.0 | Measured Reduction / Guarantee |
| --- | --- | --- | --- |
| Multi-server MCP tool prefix (48 servers -> `core-coding` + 5-tool `omni-gateway`) | Full eager schema injection | 5 lazy meta-tools + focused profile | **~91% fewer prefix tokens** |
| Verbose build / test / ANSI terminal logs (`omni-run`, `compress_cli_output`, `compress_cli_delta`) | Raw stdout/stderr | Deduplicated / diff-aware summary + full raw log on disk | **Up to ~97% compression** |
| Large source files (`compress_code_ast`) | Full source file dump | Structural signatures (Python AST + TS/JS/Rust/Go) | **~75–92% compression** |
| Agent-to-agent structured payloads & code coordinates (`omni_suite.interchange`, `--format toon\|yaml\|markdown\|symbols`) | Verbose pretty JSON & full file pastes | Token-Oriented Object Notation (`TOON`), compact YAML, GFM tables, and AST `path :: symbol :: Lstart-Lend` maps | **Lossless TOON round-trip with smaller byte footprint than JSON** |
| Cross-surface auto-wiring, dual rules & desktop/swarm watchdog (`omni-wire`, `omni-setup --wire-all`) | Manual per-client hooks, drifting rules & runaway >200K / `swarm_monitor` threads | 9-surface discovery, idempotent 5-client hooks + dual marker-synced discipline & precision/Omni-Linguistics rules + native MCP wiring, `<=64 KB` tail-scan watchdog (`>150K` warn / `>180K` critical) + debounced Antigravity `PreInvocation` | Preserves user servers/prose, prevents >200K cliff & idle monitor loops |
| Session quota, cache TTL & phase handoff (`omni-handoff`) | Per-prompt compaction / uncached re-prefills / >200K 2x cliff | Omni-Adaptive Policy Engine (`8K`–`2M+`), 4 presets (`omni-optimal` default), immutable `<=500`-word handoff + Curator Digest | Prevents 200K pricing cliff & cache busting |
| Pre-task prompt synthesis, recursive harness tuning & constraint checks (`omni-prompt`) | Ad-hoc prompts & subjective LLM-judge checks | 12 Omni Prompt Patterns, top-expert gap rewrite, Harness² Propose-Probe-Compose + BM25 Improvement Library, deterministic IFEval verifier, `--format` interchange | Surfaces blind spots, prevents Goodhart drift, zero-judge verification |
| Safe rollback, isolation, diff review & durable sessions (`omni-parity`) | Manual git resets, messy branches, ad-hoc reviews & locked sessions | Atomic checkpoints + 3-mode rewind, `omni-wt/<slug>` Git worktrees, deterministic `P0`/`P1`/`P2` diff review, redacted session fork/export/import, live 18-capability parity matrix | Strict workspace containment, zero-secret exports, honest capability audit |
| Loop resilience, atomic condensing, cron/KV automation & ACP (`omni-auto`) | Silent stuck loops, broken tool-call pairs, ad-hoc cron scripts | 5-pattern stuck detector, invariant-preserving event condenser, SQLite WAL cron/event-filter automations with scoped KV & 409-guarded phase reporting, deterministic critic, 8-agent ACP registry & extension validator | Halts runaway loops, preserves `call_id`/`batch_id` atomicity, isolates KV namespaces |
| Context overflow guard (`OmniContextGuard`) | Unbounded history truncation | EMA-calibrated estimator + tool-pair-safe trimming | Prevents broken tool call chains |
| Agent lifecycle & shell safety (`omni-guard`) | Unguarded destructive commands or false-positive blocks on docs/search/commits | Structural quote/segment-aware 6 built-in rules + **4-tier shell risk rails** (`LOW`/`MEDIUM`/`HIGH`/`UNKNOWN`, 3 confirmation policies) + 6 lifecycle hook events across **5 clients** (incl. strict Antigravity protojson) | Zero false positives on benign quotes/searches/commits; zero bypasses on `rm -rf /`, force-push, subshells, active secret expansion, TLS disable & pipe-to-shell |
| Multi-provider routing (`omni-collab` & `omni-bridge`) | Per-tool hardcoded keys | 10-provider auto-router over env vars + gitignored `$OMNI_HOME/.env` | Masked keys, zero secret leakage, redacted receipts |
| Desktop CUA, DOM distillation & full streaming `.asar` analysis (`omni-senses` & `omni-harness`) | Heavy platform-locked stacks or 2 MB header truncation | Zero-dep stdlib core + streaming `.asar` TOC/metadata/capability scanner + lazy optional Pillow/psutil/numpy/Playwright | Graceful headless degradation & zero-execution static triage across all 3 OSes |
| Cross-surface permissions & sanctioned OS elevation (`omni-permissions`, `omni-elevate`) | Fragmented per-CLI/IDE trust prompts & ad-hoc UAC scripts | Idempotent backup-protected permission sync across 6 agent surfaces, 4 IDEs, Windows Terminal Admin profiles & PowerShell policy + native Windows `ShellExecuteExW` (`runas` UAC) / POSIX `sudo` helpers with fail-closed HTTP gates | Zero secret/key clobber, JSONC-safe, reversible `paranoid` rollback |
| Kinship recall & on-demand capability forge (`omni-lineage`, `omni-forge`) | Isolated sessions forgetting ancestors/siblings/clouds & hard stops on novel tools | Evidence-derived ancestor/descendant/sibling/family/cousin graph across CLIs, IDEs, chats & clouds with automatic loop-free triggers + subscription-first capability resolver & quarantined Skill + stdio MCP server scaffolder | Zero-PII bounded digests (<=1.5K tokens), fresh-process verified MCPs, fail-closed paid API guard |
| Persistent AI employee fleet & per-bot routing (`omni-bots`) | Vendor-locked chat bots & scattered ad-hoc scripts | Decoupled local roster of named bots with isolated memory/inbox, per-bot subscription-first routing (`claude`/`codex`/`agy`/`gemini`/`opencode`/`ollama`), anywhere context/file drop & 12 MIT playbooks | Fail-closed paid API guard, zero-PII inbox scrubbing, HTTP 403 write gate |

## Architecture

```mermaid
flowchart LR
    Clients["AI Clients (Antigravity, Claude, Codex, Gemini, OpenCode, OpenHands, Cursor, Hermes, ChatGPT Actions)"]
    Gateway["omni-gateway (5-Tool Lazy MCP Multiplexer)"]
    Harness["omni-harness (32-Tool Stdio MCP & HTTP OpenAPI Hub)"]
    Commander["omni-commander (24-Tool PTY, Jobs, Code Intel & OpenAPI 3.1)"]
    Senses["omni-senses (19-Tool Vision, Audio, Motor, Telemetry & LCU)"]
    Bridge["omni-bridge (4-Tool Peer Consult, Instruction Sync & Audit)"]
    Profiles["omni-mcp-profile (5 Base Profiles, 9 Packs, BM25 Search & Live Prober)"]
    Tokens["omni-run, omni-tokens & omni-handoff (Compression, Adaptive Policy & Handoffs)"]
    Prompts["omni-prompt (12 Patterns, Expert Rewrite, Harness2, IFEval & 5-Format Interchange)"]
    Parity["omni-parity (Checkpoints/Rewind, Worktrees, Diff Review, Sessions & 18-Cap Matrix)"]
    Auto["omni-auto (Stuck Detector, Atomic Condenser, Cron/KV Automation, Critic & ACP)"]
    Wire["omni-wire (9-Surface Auto-Wiring, Dual Discipline & Precision Rules, Watchdog)"]
    Collab["omni-collab (10-Provider Auto-Router, .env Keys, WAL Queue & --format)"]
    Ecosystem["omni-skills (49 + Triggers), omni-guard (Anti-FP 6 Rules / 4 Tiers / 5 Clients / 6 Events) & omni-catalog (46)"]
    Gui["omni-gui (Optional 7-Tab PySide6 Desktop Control Center + Options Editor)"]
    Downstream["Downstream MCP Servers (Lazy-Spawned via registry.json)"]

    Clients -->|"stdio JSON-RPC 2.0"| Gateway
    Clients -->|"stdio / HTTP"| Harness
    Clients -->|"stdio / OpenAPI 3.1"| Commander
    Clients -->|"stdio JSON-RPC 2.0"| Senses
    Clients -->|"stdio JSON-RPC 2.0"| Bridge
    Clients -.->|"config toggle + golden backup"| Profiles
    Clients -.->|"hooks, rules & native MCPs"| Wire
    Clients -.->|"hooks & SKILL.md"| Ecosystem
    Gateway -->|"on-demand spawn"| Downstream
    Harness --> Tokens
    Harness --> Prompts
    Harness --> Parity
    Harness --> Auto
    Harness --> Wire
    Harness --> Senses
    Harness --> Bridge
    Clients -->|"CLI wrapper"| Tokens
    Clients -->|"CLI / patterns"| Prompts
    Clients -->|"CLI / rewind & worktrees"| Parity
    Clients -->|"CLI / stuck, cron, KV & ACP"| Auto
    Clients -->|"CLI / discover, wire-all & watchdog"| Wire
    Clients -->|"bounded jobs & chat"| Collab
    Gui --> Profiles
    Gui --> Tokens
    Gui --> Prompts
    Gui --> Parity
    Gui --> Auto
    Gui --> Wire
    Gui --> Collab
    Gui --> Senses
    Gui --> Ecosystem
```

## Five Native MCP Servers (84 Native Tools)

| MCP Server | CLI Command | Tools | Transport | Core Capabilities |
| --- | --- | ---: | --- | --- |
| `omni-gateway` | `omni-gateway` | 5 | stdio JSON-RPC 2.0 | Lazy-spawning MCP multiplexer (`omni_status`, `omni_refresh`, `omni_search_tools`, `omni_describe_tool`, `omni_call_tool`) with `gateway`, `delta`, and `full` modes. |
| `omni-harness` | `omni-harness` | 32 | stdio MCP + HTTP OpenAPI 3.1 | Unified agent hub: CAS files, shell compression, 16-mode token optimizer, memory, todos, PTY, Codex V4A patches, LCU/senses, browser DOM distillation, long-horizon loops, REA static analysis & streaming `.asar` inspector, PEAP convergence, peer bridge, skills manager, harness audit, mode/model control, `omni_session_handoff`, `omni_recursive_harness` (incl. `encode_interchange` & `symbol_map`), `omni_parity_workflow`, `omni_automation_workflow`, and `omni_surface_wire` (5-action 9-surface discovery, one-command wiring, dual discipline & precision/Omni-Linguistics rule sync, context/swarm watchdog, and 5-client hook installation). |
| `omni-commander` | `omni-commander` | 24 | stdio MCP + HTTP OpenAPI 3.1 (Bearer auth) | Cross-platform developer commander: CAS filesystem (`7`), sync exec (`1`), stateful PTY sessions (`5`), async background jobs with JSON receipts (`5`), AST/regex code intelligence (`4`), and ZIP/TAR/ASAR/CSV inspection (`2`). Ready for ChatGPT Custom GPT Actions. |
| `omni-senses` | `omni-senses` | 19 | stdio JSON-RPC 2.0 | Multi-sensory & universal adapter: vision capture/OCR/UI tree/diff/webcam, audio devices/listen, mouse/keyboard/window/clipboard motor (with `dry_run`), proprioception telemetry, magnetoreception network probes, stateful FS snapshots, env/auth/complete/registry adapters, and LCU computer use. |
| `omni-bridge` | `omni-bridge` | 4 | stdio JSON-RPC 2.0 | Cross-agent peer consultation (`consult_peer` over 10 API providers or 6 local CLIs with `OMNI_REVIEW_CHILD=1` guard & redacted receipts), `peer_list`, portable `AGENTS.md`/`CLAUDE.md`/`GEMINI.md` sync, and `harness_audit`. |

## One-Command Install

Omni Suite installs into an isolated virtual environment (`%LOCALAPPDATA%\omni-suite\.venv` on Windows, `$HOME/.local/share/omni-suite/.venv` on macOS/Linux) using `uv` when available or `python -m venv` + `pip`, and wires all 31 CLI commands onto your user `PATH` without duplicates.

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

# Optional 7-tab PySide6 desktop Control Center
python -m pip install "omni-suite[gui]"

# Optional CUA vision & detailed telemetry (Pillow + psutil)
python -m pip install "omni-suite[cua]"

# Optional full multi-sensory stack (vision + OCR + audio + motor + clipboard)
python -m pip install "omni-suite[senses]"

# Optional NVIDIA NOCA agentic integration
python -m pip install "omni-suite[noca]"

# Optional audio spectral analysis (numpy)
python -m pip install "omni-suite[audio]"

# Optional Playwright browser automation
python -m pip install "omni-suite[browser]"

# Install GUI + CUA + Senses + Audio + Browser extras together
python -m pip install "omni-suite[all]"
```

## CLI Commands (31 Total)

| Command | Purpose |
| --- | --- |
| `omni-setup` | Auto-detect installed AI clients and idempotently configure profiles, pre-wired 5-server `registry.json`, starter skills (`--install-skills`, `--skills-pack full\|core\|<cat>`), safety hooks (`--install-hooks`), cross-agent instruction files (`--sync-instructions`), and one-command cross-surface auto-wiring (`--wire-all`) with golden backups and `--dry-run`. |
| `omni-doctor` | Inspect OS/Python version, runtimes, all 31 CLIs, detected AI clients, active MCP profile, live stdio MCP fleet health (`--probe-mcps`), native MCP tool totals (`84`), optional extras readiness, 49 skills / 20 config categories (179 options) / 5 interchange formats / 6 guard rules / 5 hook clients / 4 risk tiers / 6 lifecycle hook events / 46 catalog / 9 surfaces & watchdog readiness / 8 ACP agents / 12 prompt pattern counts, masked 10-provider summary, and telemetry health. |
| `omni-mcp-profile` | List, estimate, apply, BM25-ranked zero-spawn search, live-probe (`probe`), audit, and restore composable MCP server profiles (`meta-gateway`, `core-coding`, `desktop-cua`, `full-parity`, `full-omni` + 9 domain packs). |
| `omni-gateway` | Cross-platform stdio JSON-RPC 2.0 MCP multiplexer collapsing any number of downstream MCP servers behind 5 lazy meta-tools. |
| `omni-harness` | Standalone local harness over stdio MCP or HTTP OpenAPI (`--transport stdio\|http`, `--list-tools`, `--openapi`) exposing 32 tools (including 16-mode token optimizer, PTY, Codex V4A patcher, LCU/senses, browser distiller, long-horizon loop, REA deconstruct & streaming `.asar` inspector, PEAP, peer bridge, skills manager, `omni_session_handoff`, `omni_recursive_harness`, `omni_parity_workflow`, `omni_automation_workflow`, and `omni_surface_wire`). |
| `omni-senses` | 19-tool multi-sensory & universal adapter MCP server (`--stdio`, `--list-tools`, `--doctor`). |
| `omni-commander` | 24-tool local developer commander over stdio MCP or OpenAPI 3.1.0 HTTP server (`--transport stdio\|http`, `--token`, `--list-tools`, `--openapi`). |
| `omni-bridge` | Cross-agent peer consultation (`self`-first model-agnostic route + API/CLI peers), portable `AGENTS.md`/`CLAUDE.md`/`GEMINI.md` instruction sync, harness parity auditor, and 4-tool stdio MCP server (`--stdio`, `--list-tools`, `peers`, `consult`, `sync-instructions`, `audit`). |
| `omni-handoff` | **Omni-Adaptive Policy Engine** (`adaptive`), cache-TTL quota governor (`governor`), multi-harness auto-compact threshold & preset manager (`compact-threshold presets\|preset\|get\|set\|unset`), immutable `<=500`-word 6-section Phase Handoff generator + Curator Digest (`create`, `validate`), and `--format json\|yaml\|markdown\|toon\|symbols` structured output. |
| `omni-prompt` | **Omni Recursive Harness² & Expert Prompt Synthesizer**: browse **12 Omni Prompt Patterns** (`patterns`), run top-professional gap audit & request rewriting (`expert-rewrite`), deterministically verify IFEval constraints & secret hygiene (`verify-constraints`), validate cross-channel model IDs (`validate-channel`), snapshot 8-component harnesses (`harness-init`), run parallel/sequential Propose-Probe-Compose refinement (`recurse`), persist/search BM25 Improvement Library lessons (`reflect`, `library`), and emit `--format json\|yaml\|markdown\|toon\|symbols` structured interchange. |
| `omni-parity` | **Clean-Room Cross-Harness Parity Core**: atomic workspace checkpoints & 3-mode rewind (`checkpoint create\|list\|diff\|rewind`), isolated `omni-wt/<slug>` Git worktrees (`worktree create\|list\|diff\|remove`), deterministic non-interactive diff review (`review` with `P0`/`P1`/`P2` + redacted `peer_review_prompt`), durable cross-harness sessions (`session create\|list\|fork\|export\|import\|archive`), and live honest 18-capability parity matrix (`matrix`). |
| `omni-auto` | **Automation, Resilience & ACP Protocol CLI**: 5-pattern stuck-loop detector (`stuck-check`), invariant-preserving atomic event-view condenser (`condense`), 5-field cron & event-filter automations (`create`, `list`, `trigger`, `phase`, `finish`, `runs`) with 409-guarded terminal phase reporting, scoped SQLite KV store (`kv set\|get\|delete\|list\|increment\|push\|pop`), deterministic critic gate (`critic`), 8-agent ACP discovery & JSON-RPC 2.0 envelopes (`acp`), and universal extension manifest validator (`validate-ext`). |
| `omni-wire` | **Cross-Surface Auto-Wiring, Dual Rules & Watchdog CLI**: inspect all 9 AI coding surfaces (`discover`, reporting both `rules_synced` & `precision_rules_synced`), one-command idempotent wiring of 5-client hooks, dual marker-synced discipline & precision/Omni-Linguistics rules, native MCP servers & optional skills (`wire-all`), standalone rule sync (`sync-rules`), and bounded `<=64 KB` tail-scan context & swarm health watchdog (`watchdog`, with optional `--stage-handoff` into `$OMNI_HOME/watchdog/`). |
| `omni-run` | Run any shell command while preserving its exit code, compressing verbose/ANSI output losslessly and saving the full raw log to disk. |
| `omni-tokens` | Inspect token savings ledger (`status`, `history`, `audit`, `profiles`, `bench`, `reset`). |
| `omni-collab` | 10-provider API key auto-router (`providers`, `keys list\|set\|unset`, `chat --provider auto\|...`), SQLite WAL cross-agent job queue, recursion-guarded peer CLI review dispatcher, and `--format json\|yaml\|markdown\|toon\|symbols` output. |
| `omni-skills` | List, filter by category, read, search, **progressive-disclosure trigger match** (`match`), verify, create custom `SKILL.md` playbooks (`create`), and install the 49 bundled MIT-licensed skills (`--pack full\|core\|<category>`) into `$OMNI_HOME/skills` or 7 client skill directories (including `openhands`). |
| `omni-guard` | Structural quote/segment-aware anti-false-positive safety guard with 6 built-in rules, **4-tier shell risk analyzer & 3 confirmation policies** (`--analyze-risk`, `--policy`, `--threshold`), REUSE 3.3 multi-license rights inspector (`--inspect-rights`), AST code-purity auditor (`--audit-purity --strict`), customizable `$OMNI_HOME/guard_rules.json`, **6 lifecycle hook events across 5 clients** (`antigravity` strict camelCase protojson + `gemini-cli`, `claude-code`, `codex`, `cursor`), and idempotent `install-hooks`. |
| `omni-catalog` | Search (BM25-ranked), inspect, and safely wire 46 curated official upstream & Omni-native MCP servers, harnesses (including 4 MIT OpenHands repos), and Google Research standards into `$OMNI_HOME/registry.json` or `mcp_config.json` with backup and placeholder env vars. |
| `omni-config` | Manage the unified **"Options for Absolutely Everything"** configuration schema (`show`, `get`, `set`, `reset`, `preset`, `presets`, `schema`, `export`, `import`, `validate`) spanning **20 categories, 179 options, and 6 presets**. |
| `omni-models` | Dynamic zero-hardcode model discovery across CLI subscriptions, local/gateway routers, Codexless, and local model weight files, plus universal API key/subscription detection and automatic course-correction. |
| `omni-permissions` | Discover and idempotently synchronize permission profiles (`standard`, `autonomous`, `full_local`, `paranoid`) across 6 agent surfaces, 4 IDEs, Windows Terminal Admin profiles, and PowerShell execution policy with golden backups. |
| `omni-elevate` | Run sanctioned OS-native elevated commands (`ShellExecuteExW` UAC on Windows, `sudo` on POSIX) with `--dry-run` preview and fail-closed HTTP `403` protection. |
| `omni-lineage` | Evidence-derived cross-surface kinship graph (`graph`, `recall`, `should-consult`) classifying Ancestors, Descendants, Siblings, Family, and Cousins across CLIs, IDEs, chats, and clouds. |
| `omni-forge` | Subscription-first capability resolver (`resolve`, `routes`) and quarantine-verified on-demand Skill + stdio MCP server scaffolder (`scaffold`, `verify`). |
| `omni-bots` | Persistent named AI employee roster (`roster`, `create`, `route`, `drop`, `playbooks`, `sandbox`, `usage`) with per-bot model routing, isolated memory/inbox, local Docker sandbox planning, usage/cost ledger, and 12 MIT playbooks. |
| `omni-cua` | Unified Computer-Use 2.0 & Kinetic video studio planner (`detect`, `plan`, `consent`, `translate`, `five-controls`, `mcp-config`, `kinetic-plan`) spanning Cua Driver background accessibility trees, NVIDIA NOCA & Five Controls, dynamic `mcp:<server>` CUA discovery, Gemini `0..999` grids, and DeepSeek `dsh --profile cua-mcp`. |
| `omni-schema` | Versioned YAML/JSON entity schema validator & Python/Go/TypeScript code generator (`validate`, `codegen`), deterministic `ftest` tool-contract runner, and SHA-256 investigation dossier builder (`dossier`). |
| `omni-workspace` | Universal Agent Workspace (`serve`, `attach`, `policy`, `canvas`, `pr`, `stats`, `completion`, `plugin`) with headless HTTP + dark Web UI, scoped tool allow/deny policies, versioned Canvas artifacts, isolated PR worktree plans, shell completions for all 31 CLIs, and purity-verified plugin bundles. |
| `omni-radar` | Proactive Ecosystem Radar (`scan`, incl. plugin skill drift & CUA/NOCA readiness), Multi-Gate Adversarial Verifier (`verify --deep` chaining AST purity + `ruff` + `ty` + `mypy` + `bandit` + `vulture`), and First-Principles Pre-Mortem Engine (`premortem`) catching drift, broken shims, stale git locks, and circular directory symlinks. |
| `omni-gui` | Optional cross-platform dark-themed PySide6 desktop Control Center (`7` tabs covering MCP profiles/gateway, BM25 finder & live prober, token telemetry + compressor + Auto-Compact Preset / `Omni-Adaptive Auto-Tune` controls, providers/keys & peer bridge, computer use/LCU/senses, 49 skills / 46 catalog / 12 prompts & Harness² / live 18-cap Parity Matrix / ACP & Automation / Surface Wiring & Watchdog / guard, and Tab 7: Omni Options & Auto-Handoff; supports `--smoke-test`). |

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

## Clean-Room Cross-Harness Parity Core (`omni-parity`, 6-Event `omni-guard` & Streaming `.asar`)

`omni-parity` (and the 30th `omni-harness` tool `omni_parity_workflow`) brings first-class rollback, branch isolation, independent review, durable session management, lifecycle hooks, and honest capability auditing in pure Python stdlib:

- **Checkpoints & 3-Mode Rewind (`omni-parity checkpoint`)**: Atomically snapshots workspace files + optional state under `$OMNI_HOME/state/checkpoints/<session_id>/` (enforcing strict workspace containment rejecting `..` / outside paths and automatic pruning above 100 checkpoints), computes per-file `difflib.unified_diff`, and rewinds across `restore_code`, `restore_state`, or `restore_both` with `--dry-run`.
- **Git Worktree Isolation (`omni-parity worktree`)**: Creates isolated `omni-wt/<slug>` worktrees (`--dry-run` supported), parses `git worktree list --porcelain`, emits bounded worktree diffs, and cleans up safely with `--force` and `--delete-branch`.
- **Independent Non-Interactive Code Review (`omni-parity review`)**: Audits `uncommitted`, `base`, or `commit` diffs deterministically for `P0` secret/PII leaks (`handoff.redact_sensitive_text`) and Python/JSON/TOML syntax errors, `P1` risky patterns (`eval(`, `exec(`, `shell=True`, bare `except:`, `NODE_TLS_REJECT_UNAUTHORIZED=0`), and `P2` scope / missing-test warnings, outputting a `PASS`/`WARN`/`FAIL` verdict and a redacted `peer_review_prompt`.
- **Durable Cross-Harness Sessions (`omni-parity session`)**: Persists sessions under `$OMNI_HOME/state/sessions/`, forks child sessions with `parent_id` and `checkpoint_link`, exports recursively secret-redacted portable JSON bundles, imports sanitized bundles, and archives/unarchives sessions.
- **6 Lifecycle Hook Events (`omni-guard --event`)**: Extends `omni-guard` with 100% backward compatibility across `PreToolUse` (`BeforeTool`), `PostToolUse` (`AfterTool`, `.py`/`.json`/`.toml` syntax validation), `PreCompact` (dry-run `<=500`-word preservation handoff), `UserPromptSubmit` (unredacted secret warning), `SessionStart`, and `Stop`.
- **Full Streaming `.asar` Inspector (`decoupled.inspect_asar`)**: Streams complete Chromium pickle TOCs with no 2 MB truncation, reporting `total_payload_bytes`, `extension_counts`, top-15 `largest_files`, `package_metadata`, and bounded chunked `capability_signals` (`ipc_channels`, `mcp_refs`, `hook_refs`, `tool_refs`) without executing payloads.
- **Live Honest Capability Parity Matrix (`omni-parity matrix`)**: Detects local CLIs (`claude`, `codex`, `gemini`, `agy`, `opencode`, `openhands`, `hermes`) and honestly classifies all 18 capabilities (`17` `native_omni`, `1` `cloud_only` for `cloud_hosted_voice_and_vm`).

## Automation, Stuck-Loop Resilience, 4-Tier Risk Rails & ACP (`omni-auto`)

`omni-auto` (and the 31st `omni-harness` tool `omni_automation_workflow`) delivers clean-room MIT resilience, scheduling, and protocol primitives inspired by the MIT-licensed [OpenHands](https://github.com/OpenHands/OpenHands), [software-agent-sdk](https://github.com/OpenHands/software-agent-sdk), [automation](https://github.com/OpenHands/automation), and [extensions](https://github.com/OpenHands/extensions) repositories (zero upstream code vendored; `OpenHands-Cloud` uses the non-redistributable PolyForm Free Trial License 1.0.0 and is intentionally excluded):

- **5-Pattern Stuck Detector (`omni-auto stuck-check`)**: Detects `repeating_action_observation`, `repeating_action_error`, `agent_monologue`, `alternating_cycle`, and `context_window_loop` over event histories with evidence indices and actionable recovery advice.
- **Atomic Event-View Condenser (`omni-auto condense`)**: Trims old history via Union-Find grouping while preserving `tool_call_matching` (`call_id`/`tool_call_id`), `batch_atomicity` (`batch_id`), and `observation_uniqueness` (compact `[deduped observation #<id>]` back-references).
- **Cron/Event-Filter Automation, Scoped SQLite KV & 409 Phase Guard**: Pure-stdlib 5-field cron validator & `next_cron_run`, dot-path/glob/list event filter evaluator, SQLite WAL storage under `$OMNI_HOME/automation/automation.sqlite3`, isolated per-automation `(automation_id, key)` KV store with TTL expiry, atomic `kv_increment`, and FIFO `kv_queue_push`/`kv_queue_pop`, plus best-effort phase reporting returning `status_code=409` (`terminal_run`) on completed/terminal runs.
- **Deterministic Critic Refinement Gate (`omni-auto critic`)**: Scores diffs/test status/syntax errors/secret hits deterministically and emits targeted `refinement_prompt` guidance up to `max_iterations`.
- **4-Tier Shell Risk Analyzer (`omni-guard --analyze-risk`)**: Evaluates commands into `LOW`, `MEDIUM`, `HIGH`, and `UNKNOWN` across 7 structural rails (`pipe_to_shell`, `destructive_fs`, `credential_exfil`, `privilege_escalation`, `obfuscated_exec`, `network_egress`, `safe_readonly`) and 3 confirmation policies (`never_confirm`, `always_confirm`, `confirm_risky`).
- **ACP Registry Discovery & Universal Extension Validator (`omni-auto acp`, `validate-ext`)**: Probes 8 ACP-compatible coding agents (`claude-code`, `codex`, `gemini-cli`, `antigravity`, `opencode`, `openhands`, `pi`, `hermes`), constructs ACP JSON-RPC 2.0 `initialize` and `session/prompt` envelopes, and validates `skill`, `plugin`, `canvas_app`, and `automation` manifests.

## Cross-Surface Auto-Wiring, Strict Antigravity Protojson & Watchdog (`omni-wire`)

`omni-wire` (and the 32nd `omni-harness` tool `omni_surface_wire`, plus `omni-setup --wire-all`) aligns hooks, discipline rules, native MCP servers, and live context/swarm monitoring across Desktop, IDE, and CLI harnesses in pure Python stdlib:

- **9-Surface Discovery & Idempotent One-Command Wiring (`omni-wire discover`, `wire-all`)**: Inspects and configures all 9 AI coding surfaces (`antigravity`, `claude-code`, `claude-desktop`, `codex`, `gemini-cli`, `opencode`, `cursor`, `openhands`, `hermes`) with timestamped backups, preserving existing user MCP servers, credentials, and hooks while returning `unchanged` on repeat runs. On Windows, `mcp_profiles.detect_client_config_paths(platform="win32")` prefers `~/.config/opencode/opencode.json` when present and falls back to `AppData/Roaming/opencode/opencode.json`.
- **Strict Antigravity Protojson & 5-Client Lifecycle Hooks (`omni-guard`)**: Wires `antigravity` (`~/.gemini/config/hooks.json` under top-level `"omni-guard"`, grouped `PreToolUse`/`PostToolUse` + flat `SessionStart`/`PreInvocation`/`Stop`), `claude-code` (6 events), `codex` (6 events preserving existing hooks), `gemini-cli` (`BeforeTool`/`AfterTool`/`PreCompress`/`BeforeAgent`/`SessionStart`/`SessionEnd` preserving `mcpServers`), and `cursor` (`preToolUse`). Under `--harness antigravity`, `omni-guard` always exits `0` and emits strict camelCase protojson with zero unrecognized keys (`PreToolUse` `allow`/`deny`/`ask`, `PostToolUse`/`SessionStart` `{}`, debounced `PreInvocation` `injectSteps` per 50K token bucket on `invocationNum == 0`, and `Stop` `{"decision": "allow"}`).
- **Synced Dual Discipline & Precision/Omni-Linguistics Rules (`omni-wire sync-rules`)**: Writes `<4 KB` token/context/swarm discipline rules to `~/.gemini/config/rules/omni_token_and_context_discipline.md` and `<3 KB` precision-boundary, anti-false-positive & Omni-Linguistics rules to `~/.gemini/config/rules/omni_precision_and_linguistics.md`, and marker-delimited upserts both blocks into `CLAUDE.md`, `AGENTS.md`, and `GEMINI.md` while preserving all user text outside markers (`unchanged` on 2nd run).
- **Read-Only Context & Swarm Watchdog (`omni-wire watchdog`)**: Tail-scans conversation transcripts (`<=64 KB` per file) to flag `>150K` warn, `>180K` critical, runaway `swarm_monitor`/`read_board`/`swarm_wait` polling loops, and cold-cache stale high-context threads, with optional `--stage-handoff` staging `<=500`-word handoffs under `$OMNI_HOME/watchdog/`.

## Precision Boundaries, Anti-False-Positive Guard & Omni-Linguistics (`omni_suite.interchange`)

Omni Suite v1.9.1 adds zero-dependency structured interchange utilities and structural anti-false-positive command guard hardening without ever weakening real safety or ToS boundaries:

- **Structural Anti-False-Positive Guard (`omni_suite.guard`)**: Parses shell segments and pipelines respecting single/double quotes, backslash escapes, and recursive `$(...)`/backtick subshells. Benign quoted arguments in read-only search, commit messages, test selectors, and passive echo literals (`echo 'Set OPENAI_API_KEY in .env.example'`, `rg "rm -rf /" tests/`, `git commit -m "test: block rm -rf /"`, `pytest -k "rm_rf_root"`) evaluate to `allow`, while every real threat (`rm -rf /`, `echo hi && rm -rf /`, `echo $(cat .env)`, `echo $OPENAI_API_KEY`, `Write-Output $env:SECRET_KEY`, `echo %AUTH_TOKEN%`, `curl ... | sh`, `cat .env`, `cat ~/.ssh/id_rsa`) remains strictly `block` / `HIGH` / Antigravity `deny`.
- **5-Format Omni-Linguistics Structured Interchange (`omni_suite.interchange`)**: Pure-stdlib `encode_toon`/`decode_toon` (Token-Oriented Object Notation with tabular `items[N]{c1,c2}:` encoding and lossless round-trip), `render_yaml_compact`, `render_markdown_table`, `extract_python_symbol_map` (AST `path :: symbol :: Lstart-Lend` coordinate maps), and `render_interchange(data, fmt=...)`, wired into `--format json|yaml|markdown|toon|symbols` across `omni-prompt`, `omni-handoff`, and `omni-collab` plus `encode_interchange` & `symbol_map` actions in `omni_recursive_harness`.

## Bundled Starter Skills (`omni-skills`, 49 Original MIT Skills)

Omni Suite ships **49 original, portable, MIT-licensed `SKILL.md` playbooks** with validated YAML frontmatter aligned with the [Agent Skills (`SKILL.md`)](https://github.com/anthropics/skills) format, organized into 6 categories (`--pack core` installs the original 8, `--pack full` installs all 49, or pass any category name), plus trigger-based progressive disclosure (`omni-skills match`) and installation across **7 client directories** (`gemini-cli`, `claude-code`, `codex`, `antigravity`, `cursor`, `opencode`, `openhands`):

- **Core (8):** `omni-cua-safety`, `omni-gateway-workflow`, `omni-mcp-fleet-doctor`, `omni-memory-and-todos`, `omni-multi-agent-collab`, `omni-safety-guard`, `omni-token-efficiency`, `omni-web-extraction-tiers`
- **Orchestration (16):** `omni-acp-extensions-registry`, `omni-bot-fleet`, `omni-checkpoints-worktrees`, `omni-collaboration`, `omni-cua-senses`, `omni-expert-prompting`, `omni-goal-execution`, `omni-harnesses`, `omni-motherbox-harness`, `omni-openhands-sdk-automation`, `omni-parallel-boost`, `omni-precision-and-linguistics`, `omni-quota-cache-discipline`, `omni-recursive-harness`, `omni-session-handoff`, `omni-surface-auto-wiring`
- **Engineering (12):** `omni-ai-ml`, `omni-backend-api`, `omni-browser-automation`, `omni-code-quality`, `omni-data-cloud`, `omni-devops-git`, `omni-lifecycle-hooks-review`, `omni-method-build-for-failure`, `omni-python-systems`, `omni-reveng-analysis`, `omni-security-audit`, `omni-web-mobile`
- **Creative (6):** `omni-3d-blender`, `omni-audio-midi`, `omni-gamedev`, `omni-gamedev-curriculum`, `omni-office-docs`, `omni-sprites-pixelart`
- **General (5):** `omni-agent-workspace`, `omni-cua-driver`, `omni-first-principles-mastery`, `omni-kinetic-video`, `omni-noca-multi-desktop-cua`
- **Science (2):** `omni-google-research-patterns`, `omni-science-bio`

Create validated custom skills at any time with `omni-skills create --name my-playbook --description "..." --body "..."`.

## Ecosystem & Upstream Standards (`omni-catalog`, 46 Curated Entries)

`omni-catalog` curates **46 entries** (40 verified official upstream MCP servers, harnesses, gateways, OpenHands MIT repos, and Google Research standards + 6 wireable native/reference MCP entries including `omni-gateway`, `omni-harness`, `omni-senses`, `omni-commander`, `omni-bridge`, and `mcp-everything-ref`) without vendoring third-party code:

- [Official MCP Registry](https://github.com/modelcontextprotocol/registry) (`v1.8.26`, API `v0.1`)
- [Agent Skills (`SKILL.md`)](https://github.com/anthropics/skills) — Official portable `SKILL.md` specification
- [AGENTS.md](https://github.com/agentsmd/agents.md) — Official MIT cross-agent repository instructions specification
- [LiteLLM](https://github.com/BerriAI/litellm) (`v1.113.3`) — Universal multi-provider OpenAI-compatible LLM proxy compatible with `omni-collab`'s `router` preset
- [Google Research](https://github.com/google-research) — [google-research/harness2](https://github.com/google-research/harness2) (arXiv:2610.14224, Apache-2.0), [google-research/google-research](https://github.com/google-research/google-research), Paper Orchestra, Deep Learning Tuning Playbook, TimesFM, and TabFM
- [OpenHands](https://github.com/OpenHands) (4 MIT repos cataloged: `openhands-agent-canvas`, `openhands-software-agent-sdk`, `openhands-automation`, `openhands-extensions`)

## 10-Provider API Key Auto-Routing (`omni-collab` & `omni-bridge`)

Omni Suite automatically resolves the first configured provider in priority order across process environment variables (highest priority) and a local `$OMNI_HOME/.env` file (created atomically with `0600` permissions on POSIX, never committed to git):

`router` -> `openai` -> `gemini` -> `anthropic` -> `openrouter` -> `opencode` -> `deepseek` -> `groq` -> `xai` -> `ollama`

Raw keys are never printed or returned in JSON output; all status, audit, key management, and peer consultation receipts emit masked or redacted indicators only.

## Quick Examples

```bash
# 1. Inspect your environment, all 31 CLIs, 84 native MCP tools, 9 surfaces, extras, and masked providers
omni-doctor --json
omni-doctor --telemetry --json

# 2. Preview one-command cross-surface wiring (hooks + discipline rules + native MCPs) or full-parity setup
omni-wire discover --json
omni-wire wire-all --dry-run --json
omni-setup --dry-run --wire-all --json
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

# 5. Inspect, filter, trigger-match, verify, or create skills (49 bundled)
omni-skills list --json
omni-skills list --category orchestration --json
omni-skills match "precision boundary toon interchange symbol map" --json
omni-skills verify --json
omni-skills install --pack core --dry-run --json

# 6. Run Omni-Adaptive Policy Engine, Quota Governor, Presets & Immutable Phase Handoffs
omni-handoff adaptive --model gemini --tier pro --tokens 140000 --json
omni-handoff governor --current-tokens 120000 --seconds-since-last-turn 180 --json
omni-handoff compact-threshold presets --json
omni-handoff compact-threshold preset omni-optimal --json
omni-handoff create --goal "Finish release verification" --dry-run --json

# 7. Run Omni Prompt Patterns, Compact TOON Interchange, Top-Expert Gap Rewrite, IFEval Verifier & Harness^2 Recursion
omni-prompt patterns --json
omni-prompt patterns --format toon
omni-prompt expert-rewrite --request "Design resilient MCP gateway" --json
omni-prompt verify-constraints --text '{"ok": true}' --must-be-json --json
omni-prompt recurse --task "Improve MCP latency" --mode parallel --k 2 --dry-run --json

# 8. Run clean-room checkpoints, worktrees, diff review, durable sessions, and live parity matrix
omni-parity matrix --json
omni-parity checkpoint create --workspace . --files README.md --label baseline --json
omni-parity review --repo . --mode uncommitted --json
omni-parity session create --title "Release verification" --json

# 9. Inspect 6 anti-false-positive safety guard rules, 4-tier shell risk rails, 5-client / 6-event hooks (incl. Antigravity protojson), and 45-entry catalog
omni-guard --list-rules --json
omni-guard --test-command "echo 'Set OPENAI_API_KEY in .env.example'" --json
omni-guard --analyze-risk "git status" --json
echo '{}' | omni-guard --event SessionStart --json
echo '{}' | omni-guard --harness antigravity --event Stop
omni-catalog list --json
omni-catalog search "openhands" --json

# 10. Discover 8 ACP agents, run surface/swarm watchdog, check stuck loops, evaluate critic & validate extensions
omni-auto acp --json
omni-auto critic --json
omni-wire watchdog --json
omni-wire sync-rules --dry-run --json

# 11. Benchmark lossless CLI/AST compression and wrap noisy commands
omni-tokens bench --json
omni-run -- pytest -vv

# 12. Launch the optional 7-tab PySide6 Control Center (or headless smoke test)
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
- `$OMNI_HOME/state/checkpoints/`, `$OMNI_HOME/state/sessions/`, & `$OMNI_HOME/worktrees/` — Atomic `omni-parity` workspace checkpoints, durable session JSON records/redacted exports, and isolated `omni-wt/<slug>` Git worktrees
- `$OMNI_HOME/automation/automation.sqlite3` — WAL-mode SQLite store for `omni-auto` scheduled/event automations, run phase history, and scoped per-automation KV namespaces
- `$OMNI_HOME/watchdog/` — Optional `<=500`-word Phase Handoffs staged by `omni-wire watchdog --stage-handoff`
- `$OMNI_HOME/memory/` — Portable Markdown + JSONL persistent memory
- `$OMNI_HOME/skills/` — Installed local and custom `SKILL.md` skills

No API keys, tokens, cookies, or personal paths are ever bundled in the repository.

## Documentation

- [QUICKSTART.md](QUICKSTART.md) — 5-minute walkthrough across all 31 CLIs and 5 native MCP servers
- [ARCHITECTURE.md](ARCHITECTURE.md) — 39-module layout, protocol contracts, licensing boundaries, and invariants
- [PUBLISH_GUIDE.md](PUBLISH_GUIDE.md) — Secret-gated 2-command GitHub release workflow
- [SECURITY.md](SECURITY.md) — Privacy guarantees, audit script, and vulnerability reporting
- [CONTRIBUTING.md](CONTRIBUTING.md) — Development setup and PR checks
- [CHANGELOG.md](CHANGELOG.md) — Release history

## License

Multi-licensed under `Apache-2.0 OR MIT OR BSD-3-Clause OR ISC OR 0BSD` (see [LICENSE](LICENSE), [NOTICE](NOTICE), and [REUSE.toml](REUSE.toml)).
