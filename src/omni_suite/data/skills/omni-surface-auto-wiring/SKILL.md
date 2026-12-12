---
name: omni-surface-auto-wiring
description: Universal cross-surface auto-wiring (omni-wire, omni-setup --wire-all), strict Antigravity protojson lifecycle hooks, 6-event hook wiring across 5 harnesses, marker-synced context/cache discipline rules, and read-only context/swarm watchdog.
category: orchestration
license: MIT
triggers: [wire, hooks, protojson, antigravity, claude desktop, watchdog, context cliff, discipline, rules, mcp]
---

# Omni Cross-Surface Auto-Wiring, Protojson Hooks & Watchdog

Wire all local AI coding surfaces (Desktop, IDE, and CLI) consistently with one idempotent command using `omni-wire` (`omni_suite.wire`), `omni-setup --wire-all`, or the `omni_surface_wire` MCP tool. Every write creates a timestamped backup first, preserves existing user MCP servers, credentials, and custom hooks, and produces `unchanged` on repeat runs.

## 1. Universal 9-Surface Discovery & Auto-Wiring

Inspect and wire all **9** supported surfaces (`antigravity`, `claude-code`, `claude-desktop`, `codex`, `gemini-cli`, `opencode`, `cursor`, `openhands`, `hermes`):

```bash
omni-wire discover --json
omni-wire wire-all --dry-run --json
omni-wire wire-all --json
omni-setup --wire-all --dry-run --json
```

`omni-wire wire-all` idempotently aligns:
- **6-event safety & lifecycle hooks** across all 5 hook-capable clients.
- **Marker-synced context & cache discipline rules** across agent instruction files.
- **Unified native MCP servers** (`omni-harness`, `omni-commander`, `omni-gateway`, `omni-senses`, `omni-bridge`) across JSON-configured Desktop, IDE, and CLI clients without clobbering pre-existing user servers.
- **Optional bundled starter skills** (`--include-skills`) without overwriting user customizations.

## 2. Strict Antigravity Protojson Lifecycle Hooks

Antigravity reads hooks from `~/.gemini/config/hooks.json` under top-level key `"omni-guard"` (never wrapped inside `"hooks"`):
- **Grouped events** (with `matcher` + `hooks` array): `PreToolUse` (`matcher: "run_command"`), `PostToolUse` (`matcher: "write_file|edit_file"`).
- **Flat events** (direct list of handler objects, no `matcher` wrapper): `SessionStart`, `PreInvocation`, `Stop`.

When invoked with `--harness antigravity`, `omni-guard` **always exits `0`** and emits **strict camelCase protojson only** (zero unrecognized top-level keys):
- `PreToolUse`: evaluates both regex safety rules (`evaluate_command`) and 4-tier shell risk rails (`analyze_command_risk`), emitting `{"decision": "deny", "reason": "..."}` on block, `{"decision": "ask", "reason": "..."}` on high-risk confirmation, or `{"decision": "allow"}`.
- `PostToolUse` & `SessionStart`: emit `{}`.
- `PreInvocation`: gates on `invocationNum == 0`, reads only the tail (`<= 64 KB`) of `transcriptPath` for the latest `input_tokens + cache_read_tokens` (or `prompt_tokens`), and when `>= 180000` (overridable via `OMNI_CONTEXT_WARN_TOKENS`) emits `{"injectSteps": [{"systemMessage": {"systemMessage": "[Omni Context Watchdog] ..."}}]}` **once per 50K token bucket** using a debounced state file at `<artifactDirectoryPath>/scratch/.omni_hook_state.json`; otherwise emits `{}`.
- `Stop`: checks `continuationActive` (never creates retry loops) and emits `{"decision": "allow"}`.

## 3. Six-Event Hook Wiring Across 5 Clients

`omni-guard install-hooks --clients auto --json` wires deterministic lifecycle hooks across all **5** supported hook clients (`antigravity`, `claude-code`, `codex`, `gemini-cli`, `cursor`):

| Client | Config Path | Wired Lifecycle Events |
| :--- | :--- | :--- |
| `antigravity` | `~/.gemini/config/hooks.json` (`omni-guard`) | `PreToolUse`, `PostToolUse`, `SessionStart`, `PreInvocation`, `Stop` |
| `claude-code` | `~/.claude/settings.json` (`hooks`) | `PreToolUse`, `PostToolUse`, `PreCompact`, `UserPromptSubmit`, `SessionStart`, `Stop` |
| `codex` | `~/.codex/hooks.json` (`hooks`) | `PreToolUse`, `PostToolUse`, `PreCompact`, `UserPromptSubmit`, `SessionStart`, `Stop` |
| `gemini-cli` | `~/.gemini/settings.json` (`hooks`) | `BeforeTool`, `AfterTool`, `PreCompress`, `BeforeAgent`, `SessionStart`, `SessionEnd` |
| `cursor` | `~/.cursor/hooks.json` | `preToolUse` |

Always preview first with `--dry-run --json` and verify idempotency (`status == "unchanged"` on a second run).

## 4. Synced Cross-Surface Discipline Rules

Keep every surface enforcing the same compact (`< 4 KB`) token, context, and swarm hygiene rules without touching user prose outside the managed markers (`<!-- BEGIN OMNI TOKEN & CONTEXT DISCIPLINE -->` ... `<!-- END OMNI TOKEN & CONTEXT DISCIPLINE -->`):

```bash
omni-wire sync-rules --dry-run --json
omni-wire sync-rules --json
```

Synced targets:
- `~/.gemini/config/rules/omni_token_and_context_discipline.md`
- `~/.claude/CLAUDE.md` (marker-delimited upsert)
- `~/.codex/AGENTS.md` (marker-delimited upsert)
- `~/.gemini/GEMINI.md` (marker-delimited upsert)

Core discipline rules encoded across every surface:
1. **Command compression & telemetry routing**: Prefer `omni-run` / `omni_execute_command` for noisy build, test, and git outputs so logs are filtered before entering context.
2. **150K–180K context ceiling**: Stage a clean `<=500`-word Phase Handoff (`omni-handoff create`) before crossing the 200K 2x long-context pricing cliff.
3. **Warm-cache sprint discipline**: Batch related edits within the active `~5`-minute prompt-cache TTL window rather than running frequent `/compact` resets or tiny idle micro-turns.
4. **Prompt swarm & monitor teardown**: Tear down finished swarm workers and `swarm_monitor` loops immediately after integrating results so background polling cannot burn quota or context.

## 5. Live Read-Only Context & Swarm Watchdog

Audit active session transcripts safely with bounded `<= 64 KB` tail reads (zero full-file memory spikes, zero edits to active transcripts):

```bash
omni-wire watchdog --json
omni-wire watchdog --warn-tokens 150000 --critical-tokens 180000 --stage-handoff --json
```

What the watchdog detects:
- **Context cliff risk**: flags active transcripts crossing `150K` (`warn`) or `180K` (`critical`) tokens.
- **Runaway swarm monitors / polling loops**: flags transcripts exhibiting `read_board`/`swarm_wait` spikes or exceeding the monitor turn limit (`50` turns default).
- **Cold-cache stale high-context threads**: identifies idle high-context conversations (`>= 15` minutes stale) that should hand off cleanly rather than paying uncached prefix reload costs.
- **Optional staged handoffs**: with `--stage-handoff`, writes secret-redacted `<=500`-word handoff templates under `$OMNI_HOME/watchdog/` for immediate fresh-session continuation.

MCP equivalent: `omni_surface_wire(action="discover" | "wire_all" | "sync_rules" | "watchdog" | "install_hooks")`.
