---
name: omni-cua-driver
description: Computer-Use 2.0 orchestration across Cua Driver (background accessibility tree + element tokens), Gemini Computer Use (0..999 grid), DeepSeek Harness CUA (dsh --profile cua-mcp, WINDOW_CHANGED guard, CJK clipboard routing), and OmniSenses.
---

# Omni CUA Driver — Computer-Use 2.0 Orchestration

Use this skill whenever an agent needs to inspect or automate native desktop applications across Windows, macOS, or Linux without stealing the user's cursor or window focus.

## Core Architecture (Background-First Action Ladder)
1. **Tier 0 — Observe First**: Call `get_window_state` / `get_accessibility_tree` to capture both the OS accessibility tree (`element_token` handles) and a visual confirmation screenshot in one step.
2. **Tier 1 — Background Accessibility Actions (Preferred)**: Target UI controls via `element_token` using OS accessibility APIs (Windows UIA, macOS `AXPerformAction`, Linux AT-SPI) through `cua-driver mcp` or `dsh --profile cua-mcp` (`steals_focus=false`).
3. **Tier 2 — Semantic Control & Keyboard**: Use `set_value`, `select_text`, `perform_secondary_action`, or `type_text`. Automatically route non-ASCII / CJK text through clipboard paste (`clipboard_paste_cjk`).
4. **Tier 3 — Coordinate Fallback (Guarded)**: Only fall back to `(x, y)` clicks when no accessibility token exists. Always verify `window_bounds` and `screenshot_id` — if bounds changed (`WINDOW_CHANGED`) or no recent capture exists (`SCREENSHOT_REQUIRED`), re-observe before clicking.

## Per-App Consent & Safety Policy
- Default `DSH_CUA_CONSENT` is `elicit` (explicit per-app approval before mutating actions).
- Inspect or update grants with `omni-cua consent --json` or `omni-cua consent --app <app> --decision allow|deny|elicit|revoke --json`.
- Over HTTP MCP bridges, `cua_consent_set` is fail-closed (`HTTP 403`) unless explicitly authorized with `OMNI_HARNESS_ALLOW_HTTP_ELEVATION=1` and a valid Bearer token.

## Quick Commands
- Detect local backends (`cua-driver`, `dsh`, Gemini CUA, OmniSenses, Kinetic): `omni-cua detect --json`
- Plan a guarded action: `omni-cua plan --app notepad --action click --element-token btn_save --consent-mode allow --json`
- Translate to Gemini (`0..999`) or DeepSeek (`holdMs` / CJK): `omni-cua translate --provider gemini_cua --action click --x 960 --y 540 --json`
- Render stdio MCP configs for `cua-driver mcp` and `dsh --profile cua-mcp`: `omni-cua mcp-config --json`
