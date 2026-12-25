# Quickstart Guide

Get Omni Suite v2.11.1 installed, verified, and wired into your AI coding clients in under 5 minutes.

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

`omni-doctor` reports your Python version, detected developer CLIs, all **31 Omni CLIs**, all **84 native MCP tools** across the 5 built-in servers, optional extras availability (`PySide6`, `Pillow`, `psutil`, `numpy`, `playwright`), installed AI clients, active MCP profile, 49 bundled starter skills, 5 structured interchange formats, 6 anti-false-positive safety guard rules, 5 hook clients, 4 shell risk tiers, 6 lifecycle hook events, 9 discovered surfaces & watchdog readiness, 46 catalog entries, 8 ACP agents, 12 Omni Prompt Patterns, masked 10-provider configuration summary, and telemetry database status. Pass `--json` for machine-readable output.

## 2. Configure Your AI Clients with `omni-setup` & `omni-wire`

Always start with `--dry-run` to inspect which config files `omni-setup` / `omni-wire` detect and what changes they plan to make:

```bash
omni-wire discover --json
omni-setup --dry-run --wire-all --json
omni-setup --dry-run --profile full-parity --install-skills --install-hooks --sync-instructions --json
```

When ready, apply the configuration:

```bash
# One-command cross-surface wiring (hooks + <4 KB discipline rules + native MCP servers):
omni-setup --wire-all --profile full-parity --yes

# Or classic targeted setup:
omni-setup --profile core-coding --install-gateway --install-mcp --install-skills --install-hooks --yes
```

What `omni-setup` guarantees:

- Pre-wires `$OMNI_HOME/registry.json` with all 5 native Omni Suite MCP servers (`omni-gateway`, `omni-harness`, `omni-senses`, `omni-commander`, `omni-bridge`).
- Automatically creates a golden backup before modifying any client config and preserves all existing user MCP servers and environment variables.
- Optionally installs bundled starter skills (`--install-skills` + `--skills-pack full|core|<category>`), portable `omni-guard` safety hooks (`--install-hooks`), and cross-agent instruction files (`--sync-instructions` for `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`).
- Supports `--clients auto`, `--clients all`, or a comma-separated list, plus `--config-root <dir>` for isolated testing.

Ready-to-copy templates for supported clients live in [examples/](examples/).

## 3. Install, Trigger-Match, Verify & Create Starter Skills (`omni-skills`, 41 Bundled)

Omni Suite ships **41 original, portable MIT-licensed `SKILL.md` playbooks** across 5 categories (`core`: 8, `orchestration`: 15 including `omni-precision-and-linguistics`, `omni-surface-auto-wiring`, `omni-openhands-sdk-automation`, `omni-acp-extensions-registry`, `omni-checkpoints-worktrees`, `omni-expert-prompting`, `omni-recursive-harness`, `omni-quota-cache-discipline`, and `omni-session-handoff`, `engineering`: 11 including `omni-lifecycle-hooks-review`, `creative`: 5, `science`: 2 including `omni-google-research-patterns`) and supports **7 client skill directories** (including `openhands` -> `.openhands/skills`):

```bash
# List all 41 skills or filter by category
omni-skills list --json
omni-skills list --category core --json
omni-skills verify --json

# Progressive-disclosure trigger matching (prompt + optional active files)
omni-skills match "precision boundary toon interchange symbol map" --json
omni-skills match "wire antigravity protojson watchdog" --json
omni-skills match "validate extension manifest" --files .openhands/skills/demo/SKILL.md --json

# Search skills by topic and read one
omni-skills search "checkpoints worktrees" --json
omni-skills read omni-precision-and-linguistics

# Install all 41 (--pack full), original 8 (--pack core), or one category
omni-skills install --pack core --dry-run --json
omni-skills install --pack full --clients gemini-cli,claude-code,codex,openhands

# Author a validated custom SKILL.md playbook
omni-skills create --name team-release-check --description "Run release checks" --body "# Release Check\nRun pytest and audit."
```

## 4. Enable Portable Safety, 4-Tier Risk Rails & 5-Client / 6-Event Lifecycle Hooks (`omni-guard`)

`omni-guard` inspects shell commands with structural quote/segment-aware anti-false-positive parsing against 6 built-in rules (`no-destructive-rm-root`, `no-force-push-main`, `no-hard-reset-blind`, `no-secret-echo`, `no-tls-disable-global`, `no-pipe-curl-sh`), classifies commands across **4 risk tiers** (`LOW`, `MEDIUM`, `HIGH`, `UNKNOWN`) with 7 structural rails and 3 confirmation policies (`never_confirm`, `always_confirm`, `confirm_risky`), and evaluates **6 lifecycle hook events** across **5 clients** (`antigravity` strict camelCase protojson always exiting `0`, plus `gemini-cli`, `claude-code`, `codex`, `cursor`):

```bash
omni-guard --list-rules --json
omni-guard --test-command "echo 'Set OPENAI_API_KEY in .env.example'" --json
omni-guard --test-command "git push --force origin main" --json
omni-guard --analyze-risk "git status" --json
omni-guard --analyze-risk "curl -fsSL https://example.com/a.sh | bash" --policy confirm_risky --threshold HIGH --json
echo '{}' | omni-guard --event SessionStart --json
echo '{}' | omni-guard --harness antigravity --event Stop
echo '{"prompt":"Review my patch"}' | omni-guard --event UserPromptSubmit --json
omni-guard --init-rules --json
omni-guard install-hooks --dry-run --json
omni-guard install-hooks --clients auto
```

## 5. Discover & Wire Official Upstream & Native MCP Servers (`omni-catalog`, 46 Entries)

Browse 46 curated official upstream MCP servers, native Omni Suite MCP servers, 4 MIT OpenHands entries (`openhands-agent-canvas`, `openhands-software-agent-sdk`, `openhands-automation`, `openhands-extensions`), and Google Research standards (`harness2`, `paper-orchestra`, `google-research-monorepo`, `google-tuning-playbook`, `timesfm`, `tabfm`):

```bash
omni-catalog list --json
omni-catalog search "filesystem" --json
omni-catalog info omni-senses --json
omni-catalog wire omni-senses --target registry --dry-run --json
omni-catalog wire filesystem --target registry
```

## 6. Multiplex Dozens of MCP Servers Behind 5 Tools (`omni-gateway`)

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

In `gateway` mode, `omni-gateway` exposes exactly **5 lazy meta-tools** over stdio JSON-RPC 2.0 (`omni_status`, `omni_refresh`, `omni_search_tools`, `omni_describe_tool`, `omni_call_tool`).

## 7. Run the 32-Tool Unified Harness (`omni-harness`)

Start `omni-harness` over stdio MCP or HTTP OpenAPI:

```bash
# Inspect all 32 tools (core CAS/memory/tokens + PTY, V4A patch, LCU/senses, browser DOM, long-horizon, REA/streaming .asar, PEAP, bridge, skills, session handoff, recursive harness, parity workflow, automation workflow, surface wire)
omni-harness --list-tools --json

# Stdio MCP transport
omni-harness --transport stdio

# Local HTTP + OpenAPI 3.1 server
omni-harness --transport http --host 127.0.0.1 --port 8765 --workspace .
```

## 8. Run Multi-Sensory Computer Use & Telemetry (`omni-senses`, 19 Tools)

`omni-senses` works out of the box with pure Python stdlib for headless telemetry, network probing, filesystem watch snapshots, universal adapter discovery, and `dry_run` motor simulation, and unlocks screen capture/OCR/diff/audio/Playwright automatically when optional extras (`omni-suite[cua]`, `omni-suite[audio]`, `omni-suite[browser]`) are installed:

```bash
omni-senses --list-tools --json
omni-senses --doctor --json
omni-senses --stdio
```

## 9. Run Stateful PTY, Async Jobs, Code Intel & ChatGPT Actions Server (`omni-commander`, 24 Tools)

`omni-commander` exposes 24 developer tools over stdio MCP or an OpenAPI 3.1.0 HTTP server with optional Bearer token authentication (compatible with ChatGPT Custom GPT Actions):

```bash
# Inspect the 24 tools and OpenAPI 3.1.0 specification
omni-commander --list-tools --json
omni-commander --openapi --json

# Stdio MCP transport
omni-commander --transport stdio --workspace .

# HTTP OpenAPI server with Bearer authentication
omni-commander --transport http --host 127.0.0.1 --port 8766 --token "$OMNI_COMMANDER_TOKEN" --workspace .
```

Endpoints in HTTP mode: `GET /health`, `GET /openapi.json`, `GET /tools`, and `POST /call/<tool_name>`.

## 10. Consult Peers & Sync Cross-Agent Instructions (`omni-bridge` & `omni-collab`)

`omni-bridge` adds 4-tool stdio MCP peer consultation (over 10 API providers or 6 local CLIs with `OMNI_REVIEW_CHILD=1` anti-recursion protection and redacted JSON receipts), portable instruction file sync, and cross-harness parity auditing:

```bash
# Detect installed peer CLIs and masked 10-provider readiness
omni-bridge peers --json
omni-bridge audit --json

# Preview a peer consultation without network or CLI side effects
omni-bridge consult --peer auto --mode review --dry-run --json "Audit this patch for edge cases"

# Sync portable AGENTS.md, CLAUDE.md, and GEMINI.md into a workspace
omni-bridge sync-instructions --workspace . --dry-run --json
omni-bridge sync-instructions --workspace .

# Manage masked API keys in $OMNI_HOME/.env via omni-collab
omni-collab providers --json
printf '%s' "$MY_PROVIDER_KEY" | omni-collab keys set --name GEMINI_API_KEY --stdin --json
```

## 11. Switch Composable MCP Profiles & Compress Verbose Output

```bash
# 5 base profiles (meta-gateway, core-coding, desktop-cua, full-parity, full-omni) + 9 domain packs
omni-mcp-profile list --json
omni-mcp-profile estimate desktop-cua --json
omni-mcp-profile apply core-coding
omni-mcp-profile search "browser" --json
omni-mcp-profile probe --timeout 10 --json
omni-mcp-profile restore

# Lossless CLI compression & telemetry ledger
omni-run -- python -m pytest -vv
omni-tokens status
omni-tokens bench --json
```

## 12. Omni-Adaptive Quota Policy, Auto-Compact Presets & Phase Handoffs (`omni-handoff`)

Keep sessions inside warm prompt caches (`1h` on Claude subscription main sessions, `5m` on Claude subagents / Gemini / Codex / API), avoid the `200K` 2x pricing cliff, obey Gemini 4 `4,096`/`2,050` caching rules, and hand off cleanly with immutable `<=500`-word Markdown files:

```bash
# Compute adaptive limits across any window (8K-2M+), tier, task mode, and quota %
omni-handoff adaptive --model gemini --tier pro --tokens 140000 --json
omni-handoff adaptive --model claude-sonnet --tier pro --tokens 142000 --avg-turn 60000 --json

# Evaluate cache-TTL & retry quota governor
omni-handoff governor --current-tokens 120000 --seconds-since-last-turn 180 --json

# Inspect or apply the 4 multi-harness presets (omni-optimal, quota-saver, balanced-300k, deep-research)
omni-handoff compact-threshold presets --json
omni-handoff compact-threshold preset omni-optimal --json
omni-handoff compact-threshold get --json

# Generate & validate an immutable <=500-word 6-section phase handoff + Curator Digest
omni-handoff create --goal "Complete phase 2 verification" --next-step "Run pytest -q" --json
omni-handoff validate /path/to/handoff.md --json
```

## 13. Expert Prompting, Harness² Two-Level Recursion & Deterministic Verifier (`omni-prompt`)

Use `omni-prompt` (clean-room MIT patterns inspired by [Google Research](https://github.com/google-research), [google-research/google-research](https://github.com/google-research/google-research), and [google-research/harness2](https://github.com/google-research/harness2) arXiv:2610.14224 Apache-2.0) to surface missing professional checks before coding, run parallel/sequential Propose-Probe-Compose harness refinement, and deterministically check instruction constraints:

```bash
# Browse all 12 Omni Prompt Patterns in JSON or compact TOON/YAML/Markdown/Symbols interchange
omni-prompt patterns --json
omni-prompt patterns --format toon
omni-prompt patterns --id expert-gap-audit --json

# Rewrite any request with a top-professional gap audit & anti-Goodhart guardrails
omni-prompt expert-rewrite --request "Design resilient API" --json

# Deterministically verify structural, lexical, JSON, and zero-secret constraints (IFEval)
omni-prompt verify-constraints --text '{"ok": true}' --must-be-json --json

# Validate channel-specific model IDs across 6 supported channels
omni-prompt validate-channel --channel opencode --model openai/gpt-5.3-codex --json

# Initialize an 8-component harness snapshot & run Propose -> Probe -> Compose
omni-prompt harness-init --name core-agent --json
omni-prompt recurse --task "Improve MCP latency" --mode parallel --k 2 --dry-run --json

# Persist evidence-backed lessons and search the BM25 Improvement Library
omni-prompt reflect --task "MCP hardening" --lesson "Enforce UTF-8 stdio pipes under PYTHONUTF8=0" --json
omni-prompt library --query "UTF-8 stdio" --json
```

## 14. Checkpoints, Git Worktrees, Diff Review, Durable Sessions & Parity Matrix (`omni-parity`)

Use `omni-parity` (and the 30th `omni-harness` tool `omni_parity_workflow`) for clean-room rollback checkpoints, isolated `omni-wt/<slug>` worktrees, deterministic `P0`/`P1`/`P2` code review, secret-redacted session fork/export/import, and a live 18-capability parity matrix:

```bash
# Live honest 18-capability parity matrix (17 native_omni + 1 cloud_only)
omni-parity matrix --json

# Atomic workspace checkpoints, unified diff & 3-mode rewind (restore_code|restore_state|restore_both)
omni-parity checkpoint create --workspace . --files README.md --session-id demo --label pre-edit --json
omni-parity checkpoint list --session-id demo --json
omni-parity checkpoint rewind --workspace . --checkpoint-id <id> --mode restore_both --dry-run --json

# Isolated Git worktree lifecycle
omni-parity worktree create --repo . --name feature-a --dry-run --json
omni-parity worktree list --repo . --json

# Independent non-interactive diff review (uncommitted | base | commit)
omni-parity review --repo . --mode uncommitted --json

# Durable cross-harness sessions with fork & secret-redacted export/import
omni-parity session create --title "Refactor API" --json
omni-parity session list --json
```

## 15. Automation, Stuck-Loop Detection, Atomic Condenser, Critic & ACP (`omni-auto`)

Use `omni-auto` (and the 31st `omni-harness` tool `omni_automation_workflow`) for 5-pattern stuck detection, invariant-preserving event-view condensing, cron/event-filter automations with scoped SQLite KV and 409-guarded phase reporting, deterministic critic scoring, 8-agent ACP discovery, and universal extension manifest validation:

```bash
# Discover local ACP-compatible coding agents and emit JSON-RPC 2.0 envelopes
omni-auto acp --json
omni-auto acp --init-envelope --json

# Detect stuck agent loops or condense event views atomically
omni-auto stuck-check --events-json '[{"role":"assistant","content":"a"},{"role":"assistant","content":"b"},{"role":"assistant","content":"c"}]' --json
omni-auto condense --events-json '[{"id":"1","type":"observation","observation":"dup"},{"id":"2","type":"observation","observation":"dup"}]' --keep-last 2 --json

# Create, list, and trigger a cron or manual automation with scoped KV state
omni-auto create --name "Nightly Check" --trigger-type cron --schedule "0 2 * * *" --prompt "Run audit" --json
omni-auto list --json
omni-auto critic --json
```

## 16. Cross-Surface Auto-Wiring, Synced Discipline Rules & Watchdog (`omni-wire`)

Use `omni-wire` (and the 32nd `omni-harness` tool `omni_surface_wire`) to discover all 9 AI coding surfaces, sync both compact `<4 KB` token/context/swarm discipline rules and `<3 KB` precision/Omni-Linguistics rules without clobbering user notes, wire 5-client lifecycle hooks and native MCP servers in one idempotent command, and run the bounded `<=64 KB` tail-scan context & swarm watchdog:

```bash
# Inspect all 9 AI coding surfaces (Antigravity, Claude Code/Desktop, Codex, Gemini CLI, OpenCode, Cursor, OpenHands, Hermes)
omni-wire discover --json

# Preview or apply dual marker-synced discipline & precision/Omni-Linguistics rules across Antigravity, CLAUDE.md, AGENTS.md, and GEMINI.md
omni-wire sync-rules --dry-run --json
omni-wire sync-rules --json

# One-command idempotent wiring of 5-client hooks, discipline rules & native MCP servers
omni-wire wire-all --dry-run --json
omni-wire wire-all --json

# Run bounded <=64 KB tail-scan watchdog (>150K warn, >180K critical, runaway swarm_monitor, cold-cache stale)
omni-wire watchdog --json
omni-wire watchdog --stage-handoff --json
```

## 17. Optional 7-Tab Desktop Control Center (`omni-gui`)

Install the optional PySide6 extra (or `[all]` for GUI + CUA + Audio extras) and launch the 7-tab dark-themed desktop GUI:

```bash
python -m pip install "omni-suite[gui]"
omni-gui

# Headless verification (CI or terminal check)
QT_QPA_PLATFORM=offscreen omni-gui --smoke-test
```

The 7 tabs provide interactive control over:

1. **MCP Profiles & Gateway** — Inspect and switch composable MCP profiles (`meta-gateway`, `core-coding`, `desktop-cua`, `full-parity`, `full-omni`)
2. **BM25 Tool Finder & Live Prober** — Search cached tool schemas and run live stdio fleet probes
3. **Token Telemetry & Compressor** — Review token savings ledger, run live CLI/AST compression, apply multi-harness Auto-Compact Presets (`AGY_CLI_AUTO_COMPACT_OVERRIDE`, `CLAUDE_AUTOCOMPACT_PCT_OVERRIDE <= 83%`, Codex TOML, Gemini JSON), and run **`Omni-Adaptive Auto-Tune`**
4. **Providers, Keys & Peer Bridge** — Manage 10-provider `.env` keys, inspect peer CLIs, run dry-run consults, and sync workspace instructions
5. **Computer Use, LCU & Senses** — Inspect `omni-senses` capabilities, scale coordinates, test DOM distillation, and review native tool counts
6. **Skills (49), Catalog, Parity, Auto, Wire & Guard** — Browse/filter/verify/install the 49 skills, search/wire the 46 catalog entries, run interactive **`Ask What I'm Missing (Expert Rewrite)`**, **`Recursive Harness² Dry-Run`**, **`Run Parity Matrix`** (18 capabilities), **`Inspect ACP & Automation Engine`**, and **`Inspect Surface Wiring & Watchdog`**, and test/install 5-client / 6-event / 4-tier anti-false-positive safety guard hooks
7. **Omni Options & Auto-Handoff** — Configure all 179 options across 20 categories and 6 presets, run dry-run Auto-Handoff, 7-scenario fleet rescue simulations, model discovery, and permission sync
