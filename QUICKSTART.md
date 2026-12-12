# Quickstart Guide

Get Omni Suite installed, verified, and wired into your AI coding clients in under 5 minutes.

## 1. Install and Verify

### Windows (PowerShell)

```powershell
.\install.ps1
omni-doctor
```

### macOS / Linux

```bash
./install.sh
omni-doctor
```

`omni-doctor` reports your Python version, detected developer CLIs (`uv`, `node`, `bun`, `git`, `gh`, `rg`, `fd`, `jq`, `fzf`, `sqlite3`), installed AI clients, active MCP profile, starter skills count, safety guard rule count, catalog entry count, masked provider configuration summary, and telemetry database status. Pass `--json` for machine-readable output.

## 2. Configure Your AI Clients with `omni-setup`

Always start with `--dry-run` to inspect which config files `omni-setup` detects and what changes it plans to make:

```bash
omni-setup --dry-run --profile core-coding --install-skills --install-hooks --json
```

When ready, apply the configuration:

```bash
omni-setup --profile core-coding --install-gateway --install-mcp --install-skills --install-hooks --yes
```

What `omni-setup` guarantees:

- Automatically creates a golden backup before modifying any client config.
- Preserves all existing user MCP servers and environment variables.
- Optionally installs the 8 bundled starter skills (`--install-skills`) and portable `omni-guard` safety hooks (`--install-hooks`).
- Supports `--clients auto`, `--clients all`, or a comma-separated list (e.g., `--clients antigravity,claude-desktop,codex,gemini-cli`).
- Supports `--config-root <dir>` for testing changes against an isolated directory.

Ready-to-copy templates for all supported clients live in [examples/](examples/).

## 3. Install & Verify Bundled Starter Skills (`omni-skills`)

Omni Suite includes 8 original, portable MIT-licensed `SKILL.md` skills covering gateway workflows, token efficiency, multi-agent collaboration, safety guards, MCP fleet diagnostics, memory/todos, web extraction tiers, and CUA safety:

```bash
# List and validate bundled starter skills
omni-skills list --json
omni-skills verify --json

# Search skills by topic
omni-skills search "token" --json

# Read a specific skill
omni-skills read omni-gateway-workflow

# Install into $OMNI_HOME/skills (and optionally client directories)
omni-skills install --dry-run --json
omni-skills install --clients gemini-cli,claude-code,codex
```

## 4. Enable Portable Safety Hooks (`omni-guard`)

`omni-guard` inspects shell commands against 6 built-in regex rules (`no-destructive-rm-root`, `no-force-push-main`, `no-hard-reset-blind`, `no-secret-echo`, `no-tls-disable-global`, `no-pipe-curl-sh`) plus optional user overrides in `$OMNI_HOME/guard_rules.json`:

```bash
# Inspect built-in rules
omni-guard --list-rules --json

# Test a command directly
omni-guard --test-command "git push --force origin main" --json

# Create a customizable rules file under $OMNI_HOME/guard_rules.json
omni-guard --init-rules --json

# Preview or install portable pre-tool hooks across detected clients (gemini-cli, codex, claude-code, cursor)
omni-guard install-hooks --dry-run --json
omni-guard install-hooks --clients auto
```

## 5. Discover & Wire Official Upstream MCP Servers (`omni-catalog`)

Browse curated official upstream MCP servers and harnesses (all pointing strictly to official upstream URLs and `npx`/`uvx` packages, with security version notes such as `GHSA-hv7x-73r7-c6pf` on `fetch`):

```bash
# List or BM25-search the curated catalog
omni-catalog list --json
omni-catalog search "filesystem" --json

# Inspect full metadata and install notes for one entry
omni-catalog info filesystem --json

# Safely wire an MCP entry into $OMNI_HOME/registry.json (with automatic backup & placeholder env vars)
omni-catalog wire filesystem --target registry --dry-run --json
omni-catalog wire filesystem --target registry
```

## 6. Multiplex Dozens of MCP Servers Behind 5 Tools (`omni-gateway`)

Copy [examples/registry.example.json](examples/registry.example.json) to `~/.omni-suite/registry.json` (or wire entries via `omni-catalog wire`) and point `OMNI_REGISTRY` if using a custom path.

In your AI client config, register `omni-gateway` with compact mode enabled:

```json
{
  "mcpServers": {
    "omni-orchestrator": {
      "command": "omni-gateway",
      "args": [],
      "env": {
        "OMNI_ORCHESTRATOR_MODE": "gateway",
        "OMNI_META_COMPACT": "1"
      }
    }
  }
}
```

In `gateway` mode, `omni-gateway` exposes exactly **5 lazy meta-tools** over stdio JSON-RPC 2.0:

1. `omni_status` — Shows registered downstream servers, active mode, and spawn status.
2. `omni_refresh` — Reloads `registry.json` without restarting the client.
3. `omni_search_tools` — Searches registered server names, descriptions, tags, and cached tool schemas.
4. `omni_describe_tool` — Lazily spawns the target downstream server (if needed) and returns the full input schema for one tool.
5. `omni_call_tool` — Lazily spawns the target server and executes the tool call, returning structured results.

## 7. Switch Composable MCP Profiles & Live-Probe Your Fleet

Switch between focused server sets without deleting anything from your config:

```bash
# List base profiles and domain packs
omni-mcp-profile list

# Estimate token overhead before applying
omni-mcp-profile estimate core-coding

# Apply a compact profile
omni-mcp-profile apply core-coding

# Search cached tool schemas with BM25 ranking (zero server spawns)
omni-mcp-profile search "browser" --json

# Live-probe enabled stdio MCP servers with strict timeout & guaranteed teardown
omni-mcp-profile probe --timeout 10 --json

# Restore your exact pre-Omni config at any time
omni-mcp-profile restore
```

## 8. Compress Verbose Command Output Losslessly (`omni-run` & `omni-tokens`)

Wrap noisy test runs, builds, or logs with `omni-run`:

```bash
omni-run -- python -m pytest -vv
```

- Short, clean output passes through byte-for-byte unchanged.
- Verbose or ANSI-heavy output is deduplicated and summarized automatically, while the complete raw output is saved to `$OMNI_HOME/state/cmd_logs/` and referenced on `stderr`.
- The child command's exit code is always preserved. Pass `--raw` to bypass compression on demand.

Inspect cumulative token savings:

```bash
omni-tokens status
omni-tokens history --limit 10
omni-tokens bench --json
```

## 9. Run the Local Harness (`omni-harness`)

Start `omni-harness` over stdio MCP (for direct client registration) or HTTP OpenAPI:

```bash
# Stdio MCP transport (14 focused tools, 16 token optimizer modes)
omni-harness --transport stdio

# Local HTTP + OpenAPI server
omni-harness --transport http --host 127.0.0.1 --port 8765 --workspace .
```

In HTTP mode, check `GET /health`, inspect `GET /openapi.json`, or call `POST /api/v1/tools/<tool_name>`.

## 10. Configure 10-Provider API Key Auto-Routing & Peer Collaboration (`omni-collab`)

`omni-collab` provides a 10-provider API key auto-router (`router`, `openai`, `gemini`, `anthropic`, `openrouter`, `opencode`, `deepseek`, `groq`, `xai`, `ollama`), safe `$OMNI_HOME/.env` key storage (never echoing raw values), a SQLite WAL job queue (`RESERVED -> RUNNING -> DONE | FAILED | UNKNOWN`), and recursion-guarded (`OMNI_REVIEW_CHILD=1`) peer CLI delegation:

```bash
# Inspect all 10 providers (masked status + active auto-routed provider)
omni-collab providers --json

# Store or remove a key in $OMNI_HOME/.env via stdin (never passed in shell history or echoed)
printf '%s' "$MY_PROVIDER_KEY" | omni-collab keys set --name GEMINI_API_KEY --stdin --json
omni-collab keys list --json
omni-collab keys unset --name GEMINI_API_KEY --json

# Dry-run a routed chat request across any provider preset
omni-collab chat --provider auto --dry-run --json "Review this pull request"
omni-collab chat --provider anthropic --dry-run --json "Explain this error"

# Check detected peer CLIs, router health, and collaboration queue
omni-collab status --json
omni-collab router-check --json
omni-collab queue --json
```

## 11. Optional Desktop Control Center (`omni-gui`)

Install the optional PySide6 extra and launch the 4-tab dark-themed desktop GUI:

```bash
python -m pip install "omni-suite[gui]"
omni-gui

# Headless verification (CI or terminal check)
QT_QPA_PLATFORM=offscreen omni-gui --smoke-test
```

The 4 tabs provide interactive control over:

1. **MCP Profiles & Gateway** — Inspect and switch composable MCP profiles
2. **BM25 Tool Finder & Live Prober** — Search cached tool schemas and run live stdio fleet probes
3. **Token Telemetry & Compressor** — Review token savings ledger and run live CLI/AST compression
4. **Providers, Skills, Catalog & Guard** — Manage 10-provider status, starter skills, upstream catalog entries, and guard rules
