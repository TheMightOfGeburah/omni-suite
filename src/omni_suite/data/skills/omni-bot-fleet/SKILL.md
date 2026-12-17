---
name: omni-bot-fleet
description: Manage persistent named AI teammates, per-bot subscription-first model routing, anywhere context drops, isolated bot memory, and decoupled MIT playbooks via omni-bots.
category: orchestration
license: MIT
triggers: bot fleet, ai employees, per-bot router, anywhere context drop, bot playbooks, persistent bots, omni-bots
---

# Omni Bot Fleet (Persistent AI Teammates, Per-Bot Router & Anywhere Inbox)

Run a decoupled, vendor-independent roster of persistent named AI teammates locally using `omni-bots` (pure stdlib, zero cloud lock-in, subscription-first routing).

## Core Workflow

1. **Seed or Create Named Teammates**:
   - Run `omni-bots roster --seed --json` to initialize the 5 starter specialists (`engineer`, `reviewer`, `researcher`, `ops-automator`, `personal-chief`), or create custom bots with `omni-bots create "<Name>" --role "<Role>" --provider auto --playbooks pr-watch-digest`.
2. **Per-Bot Subscription-First Model Routing**:
   - Bind each bot independently with `omni-bots route <bot> --provider claude|codex|agy|gemini|opencode|ollama --model <id> --effort <level>`.
   - Routing defaults to `subscription_first` and fails closed on paid API spend unless `billing_policy=allow_paid_api` is explicitly set.
3. **Anywhere Context Drop**:
   - Forward files, logs, or clipboard notes from any drive (`C:\`, `D:\`, `G:\`) into any bot's persistent inbox: `omni-bots drop <bot> --text "..." --file path/to/file --channel file_drop --json`.
   - Dropped payloads are hashed, `~`-normalized, scrubbed of PII/secrets, and marked `untrusted_data: true`.
4. **Decoupled Playbook Library**:
   - Browse or search 12 built-in MIT playbooks (`pr-watch-digest`, `release-changelog-ship`, `multi-model-consensus`, `anywhere-context-triage`, `daily-ops-briefing`, `research-dossier-builder`, `bug-repro-regression`, `gamedev-asset-build-gate`, `cloud-infra-watchdog`, `dependency-hygiene-audit`, `test-suite-pruner`, `knowledge-memory-curator`) with `omni-bots playbooks --query "<topic>" --json`.
5. **Safe Dispatch**:
   - Preview dispatch plans with `omni-bots run <bot> "<prompt>" --json` (dry-run by default) or execute with `--execute` using strict `argv` (never `shell=True`).
