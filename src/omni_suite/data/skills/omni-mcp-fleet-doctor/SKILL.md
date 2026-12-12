---
name: omni-mcp-fleet-doctor
description: Diagnose, audit, and maintain cross-client MCP server fleets, tool schema caches, and runtime prerequisites using omni-doctor and omni-mcp-profile.
category: core
license: MIT
---

# Omni MCP Fleet Doctor

Keep your MCP configuration healthy across Antigravity, Claude Code, Claude Desktop, Codex, Gemini CLI, OpenCode, Cursor, and Hermes using read-only diagnostics before modifying any config files.

## Diagnostic Checklist

1. **System & Environment Health**:
   Run `omni-doctor --json` to verify Python version, `$OMNI_HOME` layout, detected AI CLIs, developer runtimes (`uv`, `node`, `git`, `rg`), and active client configs.
2. **Cross-Client Audit & Token Budget**:
   Run `omni-mcp-profile audit --json` to inspect enabled vs. disabled servers and estimated startup token overhead across detected clients.
3. **Zero-Spawn Tool Discovery**:
   Run `omni-mcp-profile search <keyword> --json` to query cached tool schemas with BM25 ranking without spawning any server process.
4. **Live Server Verification**:
   Run `omni-mcp-profile probe --json` to verify configured stdio MCP servers respond cleanly to JSON-RPC `initialize` and `tools/list`.

## Safe Remediation Practices

- Always preview changes with `--dry-run` before applying a profile (`omni-mcp-profile apply core-coding --dry-run`) or wiring new servers (`omni-catalog wire <id> --dry-run`).
- Rely on automatic timestamped backups in `$OMNI_HOME/backups/` before mutating any client config file.
- Never delete unrelated user servers, custom args, or secret environment variables when pruning or switching profiles.
- Keep upstream MCP servers updated past known advisories (for example, `mcp-server-fetch >= 2026.12.11` for `GHSA-hv7x-73r7-c6pf`, `@modelcontextprotocol/server-filesystem >= 2.4.3`, and `@modelcontextprotocol/server-memory >= 2.2.3`).
