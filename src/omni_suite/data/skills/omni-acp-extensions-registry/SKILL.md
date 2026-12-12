---
name: omni-acp-extensions-registry
description: Agent Client Protocol (ACP) JSON-RPC multi-agent transport, trigger-based progressive skill disclosure, and cross-harness extension manifest validation.
category: orchestration
license: MIT
triggers: [acp, agent canvas, openhands, extension, plugin, manifest, skill trigger]
---

# Omni ACP & Extensions Registry Playbook

Coordinate multi-agent runtimes, progressive skill loading, and portable extension manifests using clean-room MIT standards aligned with OpenHands Agent Canvas (`https://github.com/OpenHands/OpenHands`) and OpenHands Extensions (`https://github.com/OpenHands/extensions`).

Use `omni-auto` (`omni_suite.automation`), `omni-skills` (`omni_suite.starter_skills`), and `omni-catalog` (`omni_suite.catalog`) to discover ACP agents, match skills on demand, and validate cross-harness extensions.

## 1. ACP JSON-RPC Multi-Agent Transport

The Agent Client Protocol (ACP) standardizes local stdio JSON-RPC 2.0 sessions between an editor/orchestrator canvas and external coding agent runtimes:

- **Handshake (`initialize`)**: Negotiate protocol version, client metadata, and agent capabilities (filesystem, terminal, MCP server passthrough, prompt streaming).
- **Session lifecycle (`session/new`, `session/prompt`, `session/cancel`)**: Open scoped working-directory sessions, dispatch structured prompt turns, stream updates, and cancel runaway turns cleanly.
- **Stdio discipline**: Reserve `stdout` strictly for newline-delimited JSON-RPC frames and route diagnostics to `stderr`. Enforce explicit per-request timeouts and clean process termination on exit.
- **Agent discovery**: Probe available local ACP-capable binaries and configurations without leaking secrets or spawning untrusted third-party commands automatically.

## 2. Trigger-Based Progressive Skill Disclosure

Loading dozens of `SKILL.md` playbooks upfront wastes context tokens and degrades instruction adherence. Use **trigger-based progressive disclosure** via `omni-skills match`:

```bash
omni-skills match "agent stuck in a cron loop" --limit 5 --json
omni-skills match "validate extension manifest" --files .openhands/skills/demo/SKILL.md --json
```

How progressive disclosure works:

1. **Frontmatter metadata**: Each `SKILL.md` declares `name`, `description`, `category`, `license`, and optional `triggers` (YAML inline list `[a, b, c]` or comma-separated keywords).
2. **Low-cost matching**: Score incoming prompts and active file paths against trigger lists, skill slugs, and description keywords before reading full Markdown bodies.
3. **Just-in-time injection**: Load only the top `1-3` matching skill playbooks (`omni-skills read <name>`) into the active turn context.

## 3. Cross-Harness Extension Manifest Validation

Before installing or enabling any community plugin, skill pack, or MCP bundle across harnesses (`gemini-cli`, `claude-code`, `codex`, `antigravity`, `cursor`, `opencode`, `openhands`), validate its manifest structure:

- **Identity & schema**: Require lowercase kebab-case identifiers, semantic version strings, explicit open-source `license` metadata, and non-empty descriptions.
- **Skill hygiene**: Run `omni-skills verify --target <dir> --json` to confirm valid YAML `---` frontmatter, unique skill names, and non-empty playbook bodies.
- **Cross-client skill paths**: Install portable playbooks consistently across all supported clients, including `.openhands/skills`, `.claude/skills`, `.codex/skills`, `.gemini/skills`, `.cursor/skills`, and `.config/opencode/skills`:
  ```bash
  omni-skills install --clients openhands --dry-run --json
  ```
- **Security & provenance**: Verify upstream repository URLs in `omni-catalog`, reject manifests containing hardcoded secrets or user-specific absolute paths, and enforce `omni-guard` hooks on any bundled shell actions.
