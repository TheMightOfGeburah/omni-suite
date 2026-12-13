# Publish Guide

Omni Suite ships with secret-gated publish scripts (`publish.ps1` for Windows and `publish.sh` for macOS/Linux) so you never accidentally push personal paths, database files, `.env` key stores, or credentials to a public GitHub repository.

## 2-Command GitHub Launch

Once you have reviewed the repository and committed your release branch (`main`), publishing to GitHub takes two commands:

### Windows (PowerShell)

```powershell
# 1. Authenticate GitHub CLI interactively
gh auth login --web --git-protocol https

# 2. Run audit -> pytest -> create/push repo -> push main & v1.9.1 -> create GitHub Release
.\publish.ps1 -RepoName omni-suite -Visibility public
```

### macOS / Linux (Bash)

```bash
# 1. Authenticate GitHub CLI interactively
gh auth login --web --git-protocol https

# 2. Run audit -> pytest -> create/push repo -> push main & v1.9.1 -> create GitHub Release
chmod +x publish.sh
./publish.sh --repo-name omni-suite --visibility public
```

The publish scripts automatically read the version tag from `pyproject.toml` (for example `v1.9.1`), or you can override it with `-Version` / `--version`.

## Dry-Run Verification (No GitHub Auth Required)

Before authenticating or touching GitHub, run the publish pipeline in dry-run mode:

```powershell
.\publish.ps1 -DryRun
```

```bash
./publish.sh --dry-run
```

Dry-run mode executes every local gate and prints the exact `gh` and `git` commands it would run:

1. Runs `python scripts/audit_public_release.py` and aborts immediately if **any** finding is reported.
2. Runs `pytest -q` in a freshly created temporary `OMNI_HOME` / `OMNI_TOKEN_TELEMETRY_DB` / `OMNI_CMD_LOG_DIR` and aborts if any test fails.
3. Prints the exact `gh repo create`, `git push`, `git tag`, and `gh release create` commands and exits `0`.

## Pre-Release Checklist

- `python scripts/audit_public_release.py --json` reports `"finding_count": 0`.
- `pytest -q` passes 100% across all test suites (including `omni_suite.interchange` 5-format TOON/YAML/Markdown/AST symbol maps & `--format` CLIs, structural anti-false-positive `omni-guard` hardening with zero bypasses on real threats, dual discipline & precision/Omni-Linguistics rule sync in `omni-wire`, 9-surface discovery / bounded `<=64 KB` context & swarm watchdog / `omni-setup --wire-all`, strict Antigravity camelCase protojson & 5-client 6-event `omni-guard` hooks, Windows OpenCode `.config` discovery, `omni-auto` stuck-loop detection / atomic event-view condensing / 5-field cron & event-filter automations / scoped SQLite KV & 409 phase reporting / critic refinement / 8-agent ACP registry & extension manifest validation, 4-tier `omni-guard` shell risk rails, `omni-skills` progressive trigger disclosure & `openhands` client path, `omni-parity` checkpoints/rewind / Git worktrees / independent diff review / durable sessions / 18-capability parity matrix, full streaming `.asar` inspector, `omni-prompt` 12 prompt patterns / top-expert gap rewrite / IFEval deterministic verifier / Harness² recursion, decoupled harnesses, `omni-handoff` Omni-Adaptive Policy Engine / quota governor / immutable phase handoffs, `omni-senses`, `omni-commander`, `omni-bridge`, 32-tool `omni-harness`, 41 starter skills, 45-entry catalog, 10-provider `.env` routing, and optional 6-tab GUI / CUA / audio tests when extras are installed) with zero leaked host paths or raw keys.
- All 20 CLIs (`omni-setup`, `omni-doctor`, `omni-mcp-profile`, `omni-gateway`, `omni-run`, `omni-tokens`, `omni-harness`, `omni-senses`, `omni-commander`, `omni-bridge`, `omni-collab`, `omni-skills`, `omni-guard`, `omni-catalog`, `omni-handoff`, `omni-prompt`, `omni-parity`, `omni-auto`, `omni-wire`, `omni-gui`) are registered in `pyproject.toml` and pass CI smoke checks on Ubuntu, macOS, and Windows.
- `git status --short` is clean on branch `main`.
- Git commit author uses a public or noreply identity (for example `Omni Suite Maintainers <maintainers@example.com>` or your GitHub `users.noreply.github.com` address).
- Optional flags for private dry launch first:
  - Windows: `.\publish.ps1 -RepoName omni-suite -Visibility private`
  - macOS/Linux: `./publish.sh --repo-name omni-suite --visibility private`

## What the Audit Gate Blocks

`scripts/audit_public_release.py` scans every tracked/unignored file in the repository and exits `1` on:

- Auto-detected local OS usernames or `--forbidden-term` matches
- Hardcoded Windows, macOS, or Linux user home directory paths
- Non-example email addresses (only `@example.com` / `@example.org` / `@example.net` / `users.noreply.github.com` are permitted)
- Cloud, AI provider, GitHub, Slack, and PEM private key credential patterns
- Forbidden local state artifacts (`.env`, `.env.*` except `.env.example`, `*.sqlite3`, `*.db`, `*.log`, `*.key`, `*.pem`, `*.pfx`, `*.p12`)
- Oversized files or binaries exceeding 2 MB
