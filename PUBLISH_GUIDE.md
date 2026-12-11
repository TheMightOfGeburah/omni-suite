# Publish Guide

Omni Suite ships with secret-gated publish scripts (`publish.ps1` for Windows and `publish.sh` for macOS/Linux) so you never accidentally push personal paths, database files, or credentials to a public GitHub repository.

## 2-Command GitHub Launch

Once you have reviewed the repository and committed your release branch (`main`), publishing to GitHub takes two commands:

### Windows (PowerShell)

```powershell
# 1. Authenticate GitHub CLI interactively
gh auth login --web --git-protocol https

# 2. Run audit -> pytest -> create repo -> push main & v1.1.0 -> create GitHub Release
.\publish.ps1 -RepoName omni-suite -Visibility public
```

### macOS / Linux (Bash)

```bash
# 1. Authenticate GitHub CLI interactively
gh auth login --web --git-protocol https

# 2. Run audit -> pytest -> create repo -> push main & v1.1.0 -> create GitHub Release
chmod +x publish.sh
./publish.sh --repo-name omni-suite --visibility public
```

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
- `pytest -q` passes 100% with zero warnings about leaked host paths.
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
- Forbidden local state artifacts (`.env`, `*.sqlite3`, `*.db`, `*.log`, `*.key`, `*.pem`, `*.pfx`)
- Oversized files or binaries exceeding 2 MB
