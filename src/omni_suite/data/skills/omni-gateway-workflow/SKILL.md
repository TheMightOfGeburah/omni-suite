---
name: omni-gateway-workflow
description: Use the 5-tool lazy Omni MCP Gateway to discover, describe, and call downstream MCP servers without bloating the context window.
category: core
license: MIT
---

# Omni Gateway Workflow

Use `omni-gateway` (`omni_suite.meta_gateway`) to multiplex any number of downstream stdio MCP servers behind five lazy core meta-tools instead of loading hundreds of tool schemas upfront.

## Core Meta-Tools

1. `omni_status` — Inspect the active gateway mode (`gateway`, `delta`, or `full`), configured downstream servers, running child processes, and cached tool counts.
2. `omni_search_tools` — Search cached and loaded downstream tool catalogs by keyword or server before spawning anything.
3. `omni_describe_tool` — Fetch the exact `inputSchema` and description for a single downstream tool only when you are ready to call it.
4. `omni_call_tool` — Lazy-spawn the target downstream stdio server on demand and execute one validated tool call.
5. `omni_refresh` — Reload `$OMNI_HOME/registry.json` and optionally probe live servers (`probe_live: true`) when new tools are added.

## Recommended Sequence

1. Start with `omni_status` if you are unsure which downstream servers are registered.
2. Call `omni_search_tools(query="<capability>")` to locate the exact server and tool name.
3. Call `omni_describe_tool(server="<server>", tool="<tool>")` to confirm required arguments and types.
4. Execute `omni_call_tool(server="<server>", tool="<tool>", arguments={...})`.

## Profile Discipline

- Keep daily sessions on `meta-gateway` or `core-coding` (`omni-mcp-profile apply core-coding`) so startup tool overhead stays minimal.
- Add temporary capabilities with domain packs (`omni-mcp-profile pack add web-browser`) instead of switching globally to `full-omni`.
- Add new downstream servers to `$OMNI_HOME/registry.json` with `omni-catalog wire <id> --target registry` so they stay lazy-loaded behind the gateway.
