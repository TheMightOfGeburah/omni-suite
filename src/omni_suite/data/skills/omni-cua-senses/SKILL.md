---
name: omni-cua-senses
description: Operate desktop Computer-Use Agents safely using omni-senses for Set-of-Marks vision, OCR, UI Automation, motor actions, audio capture, system telemetry, and filesystem watching.
category: orchestration
license: MIT
---

# Omni CUA Senses

Use `omni-senses` to ground desktop automation in verifiable sensory observations before executing any mouse or keyboard action. Combine deterministic UI Automation (UIA) trees, Set-of-Marks (SoM) overlays, OCR, telemetry, and file watchers in a closed-loop workflow.

## Sensory Perception Layers

1. **Structural UIA First**: Query accessibility trees and focused window metadata before falling back to pixel coordinates.
2. **Set-of-Marks & Vision**: Render numbered interactive bounding boxes over screenshots so click targets are chosen by explicit mark ID rather than fragile coordinate guesses.
3. **OCR Verification**: Run text extraction over target regions to confirm dialog labels, status bars, and error banners.
4. **Audio & Telemetry**: Inspect system CPU/memory/process telemetry and use `audio_listen` when verifying media playback or sound alerts.
5. **Filesystem Watchers**: Monitor output directories for build artifacts, exports, or log transitions instead of polling blindly with sleeps.

## Closed-Loop Execution (LCU Pattern)

- **Observe**: Capture current window focus, UIA elements, and relevant telemetry.
- **Act**: Dispatch a single scoped motor action (click, keystroke, or hotkey) against a verified window handle or Set-of-Marks target.
- **Verify**: Re-read UIA state, OCR text, or filesystem changes to prove the action took effect before advancing.

## Guardrails

- Pair `omni-senses` with `omni-cua-safety` and `omni-guard`; never click blindly on unverified foreground windows.
- Mask or avoid capturing windows containing password managers, `.env` files, or API keys.
- Prefer CLI commands (`omni-commander`) or structured APIs whenever a programmatic interface exists.
