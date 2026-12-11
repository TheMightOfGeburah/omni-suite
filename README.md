# Omni Suite

Universal, zero-dependency Python 3.10+ toolkit for AI coding agents: **5-tool MCP multiplexing gateway**, **composable MCP profile manager**, **lossless CLI & AST token optimizer**, **portable local harness**, and **cross-agent collaboration queue**.

Works out of the box on **Windows, macOS, and Linux** across Antigravity, Claude Desktop, Claude Code, Codex CLI, Gemini CLI, OpenCode, Cursor, and Hermes.

## Why Omni Suite?

Modern agent setups often register 30 to 60+ MCP servers across multiple editors and CLIs. Every enabled tool schema is serialized into every prompt prefix, and raw compiler/test/diff output regularly burns tens of thousands of tokens per turn.

Omni Suite solves both problems cleanly using only the Python standard library:

| Workload | Baseline | With Omni Suite | Measured Reduction |
| --- | --- | --- | --- |
| Multi-server MCP tool prefix (48 servers + expanded tools -> `core-coding` + 5-tool `omni-gateway`) | Full eager schema injection | 5 lazy meta-tools + focused profile | **~91% fewer prefix tokens** |
| Verbose build / test / ANSI terminal logs (`omni-run`, `compress_cli_output`, `compress_cli_delta`) | Raw stdout/stderr | Deduplicated / diff-aware summary + full raw log on disk | **Up to ~97% compression** |
| Large source files (`compress_code_ast`) | Full source file dump | Structural signatures (Python AST + TS/JS/Rust/Go) | **~75–92% compression** |
| Context overflow guard (`OmniContextGuard`) | Unbounded history truncation | EMA-calibrated estimator + tool-pair-safe trimming | Prevents broken tool call chains |

## Architecture

```mermaid
flowchart LR
    Clients["AI Clients (Antigravity, Claude, Codex, Gemini, OpenCode, Cursor, Hermes)"]
    Gateway["omni-gateway (5-Tool Lazy MCP Multiplexer)"]
    Profiles["omni-mcp-profile (Composable Profiles & Zero-Spawn Search)"]
    Harness["omni-harness (14-Tool Stdio MCP & HTTP OpenAPI Server)"]
    Tokens["omni-run & omni-tokens (Lossless Compression + SQLite WAL Ledger)"]
    Collab["omni-collab (SQLite Job Queue & Peer CLI Dispatcher)"]
    Downstream["Downstream MCP Servers (Lazy-Spawned via registry.json)"]

    Clients -->|"stdio JSON-RPC 2.0"| Gateway
    Clients -->|"stdio / HTTP"| Harness
    Clients -.->|"config toggle + golden backup"| Profiles
    Gateway -->|"on-demand spawn"| Downstream
    Harness --> Tokens
    Clients -->|"CLI wrapper"| Tokens
    Clients -->|"bounded review jobs"| Collab
```

## One-Command Install

Omni Suite installs into an isolated virtual environment (`%LOCALAPPDATA%\omni-suite\.venv` on Windows, `$HOME/.local/share/omni-suite/.venv` on macOS/Linux) using `uv` when available or `python -m venv` + `pip`, and wires the 8 CLI commands onto your user `PATH` without duplicates.

### Windows (PowerShell)

```powershell
# From a local checkout:
.\install.ps1

# Preview without modifying disk or PATH:
.\install.ps1 -DryRun

# Or directly from a Git URL:
.\install.ps1 -RepoUrl "https://github.com/your-org/omni-suite.git"
```

### macOS / Linux (Bash)

```bash
# From a local checkout:
chmod +x install.sh
./install.sh

# Preview without modifying disk or shell profile:
./install.sh --dry-run

# Or directly from a Git URL:
./install.sh --repo-url "https://github.com/your-org/omni-suite.git"
```

### Editable Developer Install

```bash
python -m pip install -e ".[dev]"
pytest -q
```

## CLI Commands

| Command | Purpose |
| --- | --- |
| `omni-setup` | Auto-detect installed AI clients and idempotently configure profiles, `omni-gateway`, and `omni-harness` (with automatic backups and `--dry-run`). |
| `omni-doctor` | Inspect OS/Python version, runtimes (`uv`, `node`, `bun`, `git`, `gh`, `rg`, `fd`, `jq`, `fzf`, `sqlite3`), detected AI clients, active MCP profile, live stdio MCP fleet health (`--probe-mcps`), and telemetry health. |
| `omni-mcp-profile` | List, estimate, apply, BM25-ranked zero-spawn search, live-probe (`probe`), audit, and restore composable MCP server profiles (`meta-gateway`, `core-coding`, `full-omni` + domain packs). |
| `omni-gateway` | Cross-platform stdio JSON-RPC 2.0 MCP multiplexer collapsing any number of downstream MCP servers behind 5 lazy meta-tools. |
| `omni-harness` | Standalone local harness over stdio MCP or HTTP OpenAPI (`--transport stdio|http`) exposing 14 focused tools (CAS file editing, symbol search, 16-mode token optimizer, memory, todos, skills). |
| `omni-run` | Run any shell command while preserving its exit code, compressing verbose/ANSI output losslessly and saving the full raw log to disk. |
| `omni-tokens` | Inspect token savings ledger (`status`, `history`, `audit`, `profiles`, `bench`, `reset`). |
| `omni-collab` | SQLite WAL cross-agent job queue, OpenAI-compatible router health check, and recursion-guarded peer CLI review dispatcher. |

## Quick Examples

```bash
# 1. Inspect your environment and detected AI clients
omni-doctor --json

# 2. Preview client configuration without touching files
omni-setup --dry-run --profile core-coding --json

# 3. Benchmark lossless CLI and AST compression in an isolated temp DB
omni-tokens bench --json

# 4. Run a noisy command with automatic compression and preserved exit code
omni-run -- pytest -vv

# 5. List composable MCP profiles, run BM25 tool search, or live-probe stdio MCPs
omni-mcp-profile list --json
omni-mcp-profile search "browser navigate" --json
omni-mcp-profile probe --timeout 10 --json
omni-doctor --probe-mcps --timeout 10 --json
```

## Configuration & State Isolation

All runtime state lives under `OMNI_HOME` (default: `~/.omni-suite`):

- `$OMNI_HOME/registry.json` — Downstream MCP servers for `omni-gateway` (see [examples/registry.example.json](examples/registry.example.json))
- `$OMNI_HOME/packs.json` — Optional custom domain packs (see [examples/packs.custom.example.json](examples/packs.custom.example.json))
- `$OMNI_HOME/state/token_telemetry.sqlite3` — WAL-mode token savings ledger (overridable via `OMNI_TOKEN_TELEMETRY_DB`)
- `$OMNI_HOME/state/cmd_logs/` — Raw command logs kept by `omni-run` (overridable via `OMNI_CMD_LOG_DIR`)
- `$OMNI_HOME/memory/` — Portable Markdown + JSONL persistent memory
- `$OMNI_HOME/skills/` — On-demand local skill files

No API keys, tokens, cookies, or personal paths are ever bundled. Provider credentials are read strictly from environment variables (`OMNI_ROUTER_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, `ANTHROPIC_API_KEY`, etc.).

## Documentation

- [QUICKSTART.md](QUICKSTART.md) — 5-minute walkthrough (`omni-setup`, `omni-gateway`, `omni-run`, `omni-collab`)
- [ARCHITECTURE.md](ARCHITECTURE.md) — Module layout, protocol contracts, and invariants
- [PUBLISH_GUIDE.md](PUBLISH_GUIDE.md) — Secret-gated 2-command GitHub release workflow
- [SECURITY.md](SECURITY.md) — Privacy guarantees, audit script, and vulnerability reporting
- [CONTRIBUTING.md](CONTRIBUTING.md) — Development setup and PR checks
- [CHANGELOG.md](CHANGELOG.md) — Release history

## License

Released under the [MIT License](LICENSE).
