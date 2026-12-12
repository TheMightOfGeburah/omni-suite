# Omni Suite

Universal, zero-dependency Python 3.10+ toolkit for AI coding agents: **5-tool MCP multiplexing gateway**, **composable MCP profile manager**, **lossless CLI & AST token optimizer**, **portable local harness**, **10-provider cross-agent router & collaboration queue**, **8 original starter skills**, **portable safety guard hooks**, **official upstream MCP/harness catalog**, and an **optional PySide6 desktop GUI**.

Works out of the box on **Windows, macOS, and Linux** across Antigravity, Claude Desktop, Claude Code, Codex CLI, Gemini CLI, OpenCode, Cursor, and Hermes.

## Why Omni Suite?

Modern agent setups often register 30 to 60+ MCP servers across multiple editors and CLIs. Every enabled tool schema is serialized into every prompt prefix, raw compiler/test/diff output regularly burns tens of thousands of tokens per turn, and wiring skills, safety hooks, and multi-provider API keys across multiple harnesses is fragmented.

Omni Suite solves these problems cleanly using only the Python standard library (`dependencies = []`), with an optional `omni-suite[gui]` extra for the PySide6 desktop control center:

| Workload | Baseline | With Omni Suite | Measured Reduction / Guarantee |
| --- | --- | --- | --- |
| Multi-server MCP tool prefix (48 servers + expanded tools -> `core-coding` + 5-tool `omni-gateway`) | Full eager schema injection | 5 lazy meta-tools + focused profile | **~91% fewer prefix tokens** |
| Verbose build / test / ANSI terminal logs (`omni-run`, `compress_cli_output`, `compress_cli_delta`) | Raw stdout/stderr | Deduplicated / diff-aware summary + full raw log on disk | **Up to ~97% compression** |
| Large source files (`compress_code_ast`) | Full source file dump | Structural signatures (Python AST + TS/JS/Rust/Go) | **~75–92% compression** |
| Context overflow guard (`OmniContextGuard`) | Unbounded history truncation | EMA-calibrated estimator + tool-pair-safe trimming | Prevents broken tool call chains |
| Agent shell safety (`omni-guard`) | Unguarded destructive commands | 6 built-in regex rules + portable hook payloads across 4 clients | Blocks force-push, `rm -rf /`, secret echo, TLS disable |
| Multi-provider routing (`omni-collab`) | Per-tool hardcoded keys | 10-provider auto-router over env vars + gitignored `$OMNI_HOME/.env` | Masked keys, zero secret leakage |

## Architecture

```mermaid
flowchart LR
    Clients["AI Clients (Antigravity, Claude, Codex, Gemini, OpenCode, Cursor, Hermes)"]
    Gateway["omni-gateway (5-Tool Lazy MCP Multiplexer)"]
    Profiles["omni-mcp-profile (Composable Profiles, BM25 Search & Live Prober)"]
    Harness["omni-harness (14-Tool Stdio MCP & HTTP OpenAPI Server)"]
    Tokens["omni-run & omni-tokens (Lossless Compression + SQLite WAL Ledger)"]
    Collab["omni-collab (10-Provider Auto-Router, .env Keys & WAL Queue)"]
    Ecosystem["omni-skills, omni-guard & omni-catalog (Skills, Hooks & Upstream Catalog)"]
    Gui["omni-gui (Optional 4-Tab PySide6 Desktop Control Center)"]
    Downstream["Downstream MCP Servers (Lazy-Spawned via registry.json)"]

    Clients -->|"stdio JSON-RPC 2.0"| Gateway
    Clients -->|"stdio / HTTP"| Harness
    Clients -.->|"config toggle + golden backup"| Profiles
    Clients -.->|"hooks & SKILL.md"| Ecosystem
    Gateway -->|"on-demand spawn"| Downstream
    Harness --> Tokens
    Clients -->|"CLI wrapper"| Tokens
    Clients -->|"bounded jobs & chat"| Collab
    Gui --> Profiles
    Gui --> Tokens
    Gui --> Collab
    Gui --> Ecosystem
```

## One-Command Install

Omni Suite installs into an isolated virtual environment (`%LOCALAPPDATA%\omni-suite\.venv` on Windows, `$HOME/.local/share/omni-suite/.venv` on macOS/Linux) using `uv` when available or `python -m venv` + `pip`, and wires all 12 CLI commands onto your user `PATH` without duplicates.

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

### Editable Developer Install & Optional Desktop GUI

```bash
# Core zero-dependency package + pytest
python -m pip install -e ".[dev]"
pytest -q

# Optional cross-platform PySide6 desktop GUI (PySide6>=6.6)
python -m pip install "omni-suite[gui]"
# or from a local checkout:
python -m pip install -e ".[gui]"
omni-gui
```

## CLI Commands (12 Total)

| Command | Purpose |
| --- | --- |
| `omni-setup` | Auto-detect installed AI clients and idempotently configure profiles, `omni-gateway`, `omni-harness`, starter skills (`--install-skills`), and safety hooks (`--install-hooks`) with automatic backups and `--dry-run`. |
| `omni-doctor` | Inspect OS/Python version, runtimes (`uv`, `node`, `bun`, `git`, `gh`, `rg`, `fd`, `jq`, `fzf`, `sqlite3`), detected AI clients, active MCP profile, live stdio MCP fleet health (`--probe-mcps`), starter skills/guard rules/catalog counts, masked provider summary, and telemetry health. |
| `omni-mcp-profile` | List, estimate, apply, BM25-ranked zero-spawn search, live-probe (`probe`), audit, and restore composable MCP server profiles (`meta-gateway`, `core-coding`, `full-omni` + domain packs). |
| `omni-gateway` | Cross-platform stdio JSON-RPC 2.0 MCP multiplexer collapsing any number of downstream MCP servers behind 5 lazy meta-tools. |
| `omni-harness` | Standalone local harness over stdio MCP or HTTP OpenAPI (`--transport stdio|http`) exposing 14 focused tools (CAS file editing, symbol search, 16-mode token optimizer, memory, todos, skills). |
| `omni-run` | Run any shell command while preserving its exit code, compressing verbose/ANSI output losslessly and saving the full raw log to disk. |
| `omni-tokens` | Inspect token savings ledger (`status`, `history`, `audit`, `profiles`, `bench`, `reset`). |
| `omni-collab` | 10-provider API key auto-router (`providers`, `keys list|set|unset`, `chat --provider auto|...`), SQLite WAL cross-agent job queue, and recursion-guarded peer CLI review dispatcher. |
| `omni-skills` | List, read, search, verify, and install the 8 bundled MIT-licensed starter `SKILL.md` skills into `$OMNI_HOME/skills` or client skill directories (`gemini-cli`, `claude-code`, `codex`). |
| `omni-guard` | Portable pre-tool shell safety guard with 6 built-in regex rules, customizable `$OMNI_HOME/guard_rules.json`, multi-harness JSON hook evaluation (`gemini-cli`, `codex`, `claude-code`, `cursor`), and `install-hooks`. |
| `omni-catalog` | Search (BM25-ranked), inspect, and safely wire curated official upstream MCP servers and AI harnesses into `$OMNI_HOME/registry.json` or `mcp_config.json` with backup and placeholder env vars. |
| `omni-gui` | Optional cross-platform dark-themed PySide6 desktop Control Center (`4` tabs covering MCP profiles/gateway, BM25 finder & live prober, token telemetry & compressor, and providers/skills/catalog/guard; supports `--smoke-test`). |

## Bundled Starter Skills (`omni-skills`)

Omni Suite ships 8 original, portable, MIT-licensed starter skills with validated YAML frontmatter aligned with the official [Agent Skills (`SKILL.md`)](https://github.com/anthropics/skills) format:

- `omni-gateway-workflow` — Lazy 5-tool MCP gateway discovery and call discipline
- `omni-token-efficiency` — Lossless CLI, delta, and AST compression workflows
- `omni-multi-agent-collab` — Bounded cross-agent review, routing, and recursion safety
- `omni-safety-guard` — Pre-tool command guardrails and hook management
- `omni-mcp-fleet-doctor` — Composable profile auditing and live stdio fleet probing
- `omni-memory-and-todos` — Persistent Markdown/JSONL memory and structured task tracking
- `omni-web-extraction-tiers` — Escalating web/document extraction strategy
- `omni-cua-safety` — Safe desktop/UI automation verification guardrails

## Ecosystem & Upstream Standards (`omni-catalog`)

`omni-catalog` curates verified official upstream MCP servers and cross-agent standards without vendoring third-party code, including:

- [Official MCP Registry](https://github.com/modelcontextprotocol/registry) (`v1.8.26`, API `v0.1` with GitHub OAuth/OIDC and DNS/HTTP verification)
- [Agent Skills (`SKILL.md`)](https://github.com/anthropics/skills) — Official portable `SKILL.md` specification and templates
- [AGENTS.md](https://github.com/agentsmd/agents.md) — Official MIT cross-agent repository instructions specification
- [LiteLLM](https://github.com/BerriAI/litellm) (`v1.113.3`) — Universal multi-provider OpenAI-compatible LLM proxy compatible with `omni-collab`'s `router` preset

## 10-Provider API Key Auto-Routing (`omni-collab`)

`omni-collab` automatically resolves the first configured provider in priority order across process environment variables (highest priority) and a local `$OMNI_HOME/.env` file (created atomically with `0600` permissions on POSIX, never committed to git):

`router` -> `openai` -> `gemini` -> `anthropic` -> `openrouter` -> `opencode` -> `deepseek` -> `groq` -> `xai` -> `ollama`

Raw keys are never printed or returned in JSON output; all status and key management commands emit masked indicators only.

## Quick Examples

```bash
# 1. Inspect your environment, detected AI clients, skills, guard, catalog, and providers
omni-doctor --json

# 2. Preview client configuration including starter skills and safety hooks
omni-setup --dry-run --profile core-coding --install-skills --install-hooks --json

# 3. Inspect and verify the 8 bundled starter skills
omni-skills list --json
omni-skills verify --json
omni-skills search "token" --json

# 4. Inspect safety guard rules and test a command
omni-guard --list-rules --json
omni-guard --test-command "git push --force origin main" --json

# 5. Browse and BM25-search the curated official upstream MCP & harness catalog
omni-catalog list --json
omni-catalog search "filesystem" --json

# 6. Inspect 10-provider status and preview a routed chat payload without network calls
omni-collab providers --json
omni-collab chat --provider gemini --dry-run --json "Summarize this diff"

# 7. Benchmark lossless CLI/AST compression and wrap noisy commands
omni-tokens bench --json
omni-run -- pytest -vv

# 8. List composable MCP profiles, run BM25 tool search, or live-probe stdio MCPs
omni-mcp-profile list --json
omni-mcp-profile search "browser navigate" --json
omni-mcp-profile probe --timeout 10 --json
```

## Configuration & State Isolation

All runtime state lives under `OMNI_HOME` (default: `~/.omni-suite`):

- `$OMNI_HOME/.env` — Optional local provider API keys managed safely via `omni-collab keys` (process env vars always take precedence; never committed to git)
- `$OMNI_HOME/registry.json` — Downstream MCP servers for `omni-gateway` (see [examples/registry.example.json](examples/registry.example.json))
- `$OMNI_HOME/packs.json` — Optional custom domain packs (see [examples/packs.custom.example.json](examples/packs.custom.example.json))
- `$OMNI_HOME/guard_rules.json` — Optional custom `omni-guard` regex rules created via `omni-guard --init-rules`
- `$OMNI_HOME/state/token_telemetry.sqlite3` — WAL-mode token savings ledger (overridable via `OMNI_TOKEN_TELEMETRY_DB`)
- `$OMNI_HOME/state/cmd_logs/` — Raw command logs kept by `omni-run` (overridable via `OMNI_CMD_LOG_DIR`)
- `$OMNI_HOME/memory/` — Portable Markdown + JSONL persistent memory
- `$OMNI_HOME/skills/` — Installed local `SKILL.md` skills

No API keys, tokens, cookies, or personal paths are ever bundled in the repository.

## Documentation

- [QUICKSTART.md](QUICKSTART.md) — 5-minute walkthrough across all 12 CLIs
- [ARCHITECTURE.md](ARCHITECTURE.md) — Module layout, protocol contracts, and invariants
- [PUBLISH_GUIDE.md](PUBLISH_GUIDE.md) — Secret-gated 2-command GitHub release workflow
- [SECURITY.md](SECURITY.md) — Privacy guarantees, audit script, and vulnerability reporting
- [CONTRIBUTING.md](CONTRIBUTING.md) — Development setup and PR checks
- [CHANGELOG.md](CHANGELOG.md) — Release history

## License

Released under the [MIT License](LICENSE).
