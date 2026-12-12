---
name: omni-motherbox-harness
description: Orchestrate end-to-end engineering, desktop, and multi-agent workflows across omni-gateway, omni-harness, omni-commander, omni-senses, and omni-bridge.
category: orchestration
license: MIT
---

# Omni Mother-Box Harness

Coordinate Omni Suite's five native MCP servers as one cohesive runtime so each subsystem handles the layer it does best without duplicating context or leaking state.

## Five-Server Architecture

1. **`omni-gateway`**: Compact 5-tool lazy multiplexer (`omni_status`, `omni_search_tools`, `omni_describe_tool`, `omni_call_tool`, `omni_refresh`) that keeps downstream MCP servers unloaded until needed.
2. **`omni-harness`**: Stateful repository primitives—atomic CAS file edits, AST/symbol indexing, persistent memory under `$OMNI_HOME/memory/`, structured TODOs, browser/REA helpers, and long-horizon loops.
3. **`omni-commander`**: Cross-platform command execution, stateful PTY sessions, process management, and lossless command output compression.
4. **`omni-senses`**: Desktop vision, Set-of-Marks overlays, OCR, UI Automation, motor control, audio spectral inspection, telemetry, and filesystem watchers.
5. **`omni-bridge`**: Cross-agent peer consultation, 10-provider routing, and local OpenAPI integration for external assistants.

## Unified Execution Playbook

- **Start lean**: Enable the `core-coding` profile for routine repository tasks, or switch to `desktop-cua` / `full-parity` via `omni-mcp-profile apply full-parity --dry-run` when all five native servers are needed.
- **Recall before acting**: Query persistent memory and active TODOs via `omni-harness` before re-running expensive discovery commands.
- **Route to the lightest layer**: Use `omni-harness` for file/AST work, `omni-commander` for shell/PTY builds, `omni-senses` only when GUI interaction is required, and `omni-bridge` for independent peer review.
- **Verify and persist**: Run real tests through `omni-run`, update TODO status, and record durable architectural decisions in `$OMNI_HOME/memory/`.
