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

`omni-doctor` reports your Python version, detected developer CLIs (`uv`, `node`, `bun`, `git`, `gh`, `rg`, `fd`, `jq`, `fzf`, `sqlite3`), installed AI clients, active MCP profile, and telemetry database status. Pass `--json` for machine-readable output.

## 2. Configure Your AI Clients with `omni-setup`

Always start with `--dry-run` to inspect which config files `omni-setup` detects and what changes it plans to make:

```bash
omni-setup --dry-run --profile core-coding --json
```

When ready, apply the configuration:

```bash
omni-setup --profile core-coding --install-gateway --install-mcp --yes
```

What `omni-setup` guarantees:

- Automatically creates a golden backup before modifying any client config.
- Preserves all existing user MCP servers and environment variables.
- Supports `--clients auto`, `--clients all`, or a comma-separated list (e.g., `--clients antigravity,claude-desktop,codex,gemini-cli`).
- Supports `--config-root <dir>` for testing changes against an isolated directory.

Ready-to-copy templates for all supported clients live in [examples/](examples/).

## 3. Multiplex Dozens of MCP Servers Behind 5 Tools (`omni-gateway`)

Copy [examples/registry.example.json](examples/registry.example.json) to `~/.omni-suite/registry.json` (or point `OMNI_REGISTRY` to your custom path) and list your downstream stdio MCP servers.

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

Result: your agent keeps full access to every registered MCP server while injecting only 5 compact tool schemas into the prompt prefix.

## 4. Switch Composable MCP Profiles

Switch between focused server sets without deleting anything from your config:

```bash
# List base profiles and domain packs
omni-mcp-profile list

# Estimate token overhead before applying
omni-mcp-profile estimate core-coding

# Apply a compact profile
omni-mcp-profile apply core-coding

# Search cached tool schemas without spawning any server
omni-mcp-profile search "browser"

# Restore your exact pre-Omni config at any time
omni-mcp-profile restore
```

## 5. Compress Verbose Command Output Losslessly (`omni-run` & `omni-tokens`)

Wrap noisy test runs, builds, or logs with `omni-run`:

```bash
omni-run -- python -m pytest -vv
```

- Short, clean output passes through byte-for-byte unchanged.
- Verbose or ANSI-heavy output is deduplicated and summarized automatically, while the complete raw output is saved to `$OMNI_HOME/state/cmd_logs/` and referenced on `stderr`.
- The child command's exit code is always preserved.
- Pass `--raw` to bypass compression on demand.

Inspect cumulative token savings:

```bash
omni-tokens status
omni-tokens history --limit 10
omni-tokens bench --json
```

## 6. Run the Local Harness (`omni-harness`)

Start `omni-harness` over stdio MCP (for direct client registration) or HTTP OpenAPI:

```bash
# Stdio MCP transport (14 focused tools)
omni-harness --transport stdio

# Local HTTP + OpenAPI server
omni-harness --transport http --host 127.0.0.1 --port 8765 --workspace .
```

In HTTP mode, check `GET /health`, inspect `GET /openapi.json`, or call `POST /api/v1/tools/<tool_name>`.

## 7. Coordinate Peer Agents Safely (`omni-collab`)

`omni-collab` provides a SQLite WAL job queue (`RESERVED -> RUNNING -> DONE | FAILED | UNKNOWN`) and bounded peer CLI delegation with an automatic recursion guard (`OMNI_REVIEW_CHILD=1`):

```bash
# Check detected peer CLIs and configured OpenAI-compatible router env vars
omni-collab status --json

# Check router connectivity (uses OMNI_ROUTER_BASE_URL + OMNI_ROUTER_API_KEY)
omni-collab router-check --json

# Inspect queued/completed collaboration jobs
omni-collab queue --json
```
