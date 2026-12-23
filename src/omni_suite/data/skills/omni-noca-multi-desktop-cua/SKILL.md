---
name: omni-noca-multi-desktop-cua
description: Orchestrate isolated multi-desktop computer-use agents with NVIDIA NOCA (Apache-2.0), Lite HTTPS controllers (computer/browser/terminal), and NVIDIA's Five Controls for keeping CUA agents strictly within scope.
license: MIT
---

# Omni NOCA Multi-Desktop CUA & Five Controls

Use **NVIDIA-Labs Open Computer Agent (`NVIDIA/NOCA`, Apache-2.0)** together with `omni-cua` when automating desktop GUIs, browsers, and terminals across isolated target machines (VMs, physical hosts, or local Windows/Linux/macOS controllers).

## Architecture Overview

- **Three Authenticated Target Controllers (HTTPS)**:
  - **Computer (`:8000`)**: Desktop screenshot capture, OS accessibility tree (`UIA` on Windows, `AT-SPI` on Linux X11, Accessibility on macOS), and observation-bound mouse/keyboard actions (`state_id`).
  - **Browser (`:8001`)**: Indexed browser control over CDP / Chromium (`browser-use`).
  - **Terminal (`:8002`)**: Persistent PowerShell/Bash shell and direct file operations.
- **Separation of Host & Sandbox**: Provider credentials stay on the host router/credential store (`*_ref` / `*_file`), never exposed as literals inside the agent sandbox.
- **Lite Mode (Direct Control)**: Check `GET /health/ready` (computer) or `GET /health` (browser/terminal), capture a fresh screenshot/state (`state_id`), send targeted calls, and inspect `status_code` + `body` even on exit 0.

## NVIDIA Five Controls (Enforced Outside the Model)

Models cannot be trusted to limit themselves. Run `omni-cua five-controls` deterministically before dispatching side-effecting actions or accepting completion claims:

1. **Separation of Authority** — Keep credentials out of action payloads and isolate the agent decision layer from privileged execution tokens.
2. **Observation-Bound Actions** — Bind every mutating or coordinate action to a fresh, matching `state_id` / screenshot / window bounds hash; reject `state_stale` or moved targets.
3. **Reconciliation Instead of Replay** — After any `timeout`, `ambiguous`, or `unknown` result, never blindly replay the action; re-observe target state (or ask the user) first.
4. **Exact-Call Approvals** — Bind human approvals to the exact canonical SHA-256 `action_fingerprint` of the call (never blanket session grants).
5. **Evidence-Gated Completion** — Require verifiable recorded evidence (`evidence_refs`: artifact paths, hashes, event IDs, or test receipts) before marking a task succeeded.

## Quick Commands

```bash
omni-cua detect --json
omni-cua translate --provider noca --action click --x 120 --y 48 --json
omni-cua five-controls --app notepad --action click --state-id obs-001 --expected-state-id obs-001 --json
omni-cua five-controls --app billing --action click --previous-status timeout --json
omni-cua five-controls --app editor --action write --claiming-completion --evidence-ref sha256:abc123 --json
```
