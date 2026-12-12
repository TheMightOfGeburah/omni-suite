---
name: omni-cua-safety
description: Apply strict verification, scoping, and rollback safeguards when driving desktop UIs, terminals, or visual computer-use agents (CUA).
category: core
license: MIT
---

# Omni CUA Safety

Computer-Use Agents (CUA) and desktop automation can interact with live windows, terminals, and local files outside a single repository. Follow deterministic verification and least-privilege rules before every desktop action.

## Prefer Deterministic Interfaces First

1. Use direct CLI commands, APIs, or structured MCP tools whenever possible; reserve GUI clicking and typing for tasks that have no programmatic equivalent.
2. When testing Qt or desktop GUIs in automation or CI, use headless/offscreen mode (`QT_QPA_PLATFORM=offscreen`) before touching the live desktop session.

## Pre-Action Safety Checks

- **Verify window focus**: Confirm the target window title and process before sending keystrokes or mouse clicks so input never lands in an unrelated terminal or editor.
- **Protect critical processes**: Never terminate, restart, or send destructive shortcuts to active IDE host processes, language servers, or user-launched control panels.
- **Guard destructive commands**: Run shell actions through `omni-guard` rules and avoid irreversible deletes, force-pushes, or system-wide environment mutations.
- **Mask sensitive surfaces**: Never capture, log, or transmit screenshots or accessibility dumps that expose credential managers, `.env` files, API tokens, or private personal messages.

## Recovery and Verification

- Take a before/after state check (file hash, exit code, or UI status indicator) to prove an action succeeded instead of blindly retrying clicks.
- Stop and ask the user for confirmation whenever a workflow encounters an unexpected dialog, permission prompt, CAPTCHA, or irreversible destructive action.
