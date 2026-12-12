---
name: omni-quota-cache-discipline
description: Prompt-cache-aware quota engineering covering provider-aware TTLs (Claude 1h/5m, Gemini/API 5m), verified multi-harness presets (omni-optimal 180K / Claude <=83 lower-only 70% / Codex 180000 / Gemini 0.18), Gemini 4 implicit caching rules, Omni-Adaptive Policy Engine, <5-file slices, and 2-try anti-thrash guardrails.
category: orchestration
license: MIT
---

# Omni Quota & Cache Discipline

Optimize weekly model quota and latency by working with prompt prefix caching rather than fighting it. Unnecessary compactions, crossing the 200K 2x long-context pricing cliff, oversized file scopes, redundant reads, and blind retry loops burn far more tokens than clean, cache-warm execution.

## Provider-Aware Prompt Prefix Cache TTLs & Gemini 4 Implicit Caching

- **Never run `/compact` after every prompt**: Compacting rewrites the conversation prefix, immediately invalidating the warm prompt cache. Every turn after an aggressive compaction pays full uncached input token cost and increases weekly quota burn.
- **Know your provider TTL**:
  - **Claude subscription (`pro` / `ultra` / `max`, primary session)**: `1h` (`3600s`) warm prefix TTL; **Claude subagents**: `5m` (`300s`).
  - **Gemini / Antigravity / Codex / standard API**: `5m` (`300s`) warm prefix TTL.
- **Gemini 4 implicit caching rules**:
  - Keep a stable static prefix of at least **`4,096` tokens** (system instructions + constant `omni-gateway` 5-tool schema ordered strictly before dynamic turn content).
  - Respect the **`2,050`-token multi-turn delta rule**: batch meaningful edits/observations instead of firing tiny `<2,050`-token micro-turns that miss incremental cache growth.
- **Work in warm bursts**: Once a plan is loaded, execute tightly inside the active TTL window (`STAY_IN_WARM_CACHE`) so consecutive turns pay cached prefix rates.

## Verified Multi-Harness Auto-Compact Presets

Use one consistent preset across all four native harnesses. Claude Code enforces a **lower-only** bound (`Math.min` capped near `83.5%` of usable window — values `>83` are ignored), so every Omni preset keeps `CLAUDE_AUTOCOMPACT_PCT_OVERRIDE <= 83`:

| Preset | AGY (`AGY_CLI_AUTO_COMPACT_OVERRIDE`) | Claude (`CLAUDE_AUTOCOMPACT_PCT_OVERRIDE`, `<=83`) | Codex (`model_auto_compact_token_limit`) | Gemini (`compressionThreshold`) | Handoff Target (`OMNI_HANDOFF_TARGET`) | Max Files / Retries |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **`omni-optimal` (DEFAULT)** | `180K` | `70` | `180000` | `0.18` | `150K` | `<5` / `2` |
| `quota-saver` | `120K` | `60` | `120000` | `0.12` | `100K` | `<4` / `2` |
| `balanced-300k` | `300K` | `75` | `300000` | `0.30` | `180K` | `<5` / `2` |
| `deep-research` | `500K` | `83` | `500000` | `0.50` | `300K` | `<8` / `2` |

### Verified Native Harness Config Keys

- **Antigravity CLI (`agy`)**: `AGY_CLI_AUTO_COMPACT_OVERRIDE=180K`
- **Claude Code (`claude`)**: `CLAUDE_AUTOCOMPACT_PCT_OVERRIDE=70` (strictly `<=83`)
- **OpenAI Codex CLI (`codex`)**: Top-level root key `model_auto_compact_token_limit = 180000` in `~/.codex/config.toml` placed **before** any `[section]` header
- **Google Gemini CLI (`gemini`)**: `"model": {"compressionThreshold": 0.18}` in `~/.gemini/settings.json`

Manage presets and custom ceilings cleanly via `omni-handoff`:
- `omni-handoff compact-threshold presets --json`
- `omni-handoff compact-threshold preset omni-optimal` (or `quota-saver`, `balanced-300k`, `deep-research`)
- `omni-handoff compact-threshold get --json` / `set 180K` / `unset`

## Omni-Adaptive Policy Engine

When model windows, plan tiers, remaining quota, or task modes vary dynamically, run the **Omni-Adaptive Policy Engine** instead of guessing static numbers:

```bash
omni-handoff adaptive --model gemini-2.5-pro --tier pro --quota-pct 80 --task coding --tokens 145000 --avg-turn 8000 --json
```

Also callable via `omni_session_handoff(action="adaptive", ...)` and `omni_long_horizon_loop(action="adaptive", ...)`. It provides:
- **Mathematical zero-overflow clamping** across any context window from `8K` to `2M+` tokens (guaranteeing valid `compact_threshold`, `handoff_target`, `claude_pct <= 83`, and `gemini_ratio`).
- **Proactive pre-cliff handoff (`PROACTIVE_PRE_CLIFF_HANDOFF`)**: triggers a clean handoff before `current_tokens + avg_turn_tokens` crosses the 200K 2x pricing cliff.
- **Quota-pressure contraction**: tightens thresholds and max-files automatically when `--quota-pct <= 25` or `<= 10`.

## Plan Once, `<5`-File Slices, 150K Handoffs & 2-Try Stop

1. **Plan once with a high-intelligence model** and keep each execution slice under 5 files (`SPLIT_SCOPE_UNDER_5_FILES` / `SPLIT_SCOPE_UNDER_LIMIT`).
2. **Never re-read unedited `[settled]` files**: Honor `[settled — do not re-read unless editing]` in the Active File Map.
3. **Hand off cleanly around ~150K tokens** (`HANDOFF_FRESH_SESSION` / `PROACTIVE_PRE_CLIFF_HANDOFF`) using `omni-handoff create` (`<=500` words, immutable temp file, secret-redacted; see `omni-session-handoff`).
4. **2-Try Anti-Thrash Stop Guardrail (`STOP_2_TRY_LIMIT`)**: Halt after `2` consecutive failed retries, diagnose root causes from real logs, and report or re-plan rather than looping.
5. **External Advisor Workflow (Optional)**: Paste the concise `curator_digest` plus token/quota snapshot into an external planner chat to generate a crisp next-task prompt.
