---
name: omni-devops-git
description: Manage clean Git worktrees, multi-OS GitHub Actions matrix CI, deterministic container builds, and safe automated releases with pre-release audits.
category: engineering
license: MIT
---

# Omni DevOps & Git Workflows

Maintain reliable repositories, reproducible CI pipelines, and zero-drama releases across Windows, macOS, and Linux targets.

## Git & Worktree Hygiene

1. **Isolated Feature Branches & Worktrees**: Use `git worktree` when building or reviewing multiple branches concurrently so working trees and untracked caches never collide.
2. **Safe History Practices**: Never force-push to `main`/`master` or discard untracked files blindly—keep `omni-guard` hooks active to catch destructive git operations early.
3. **Focused Commits**: Group logical changes with concise commit messages explaining *why* a change was made, backed by exact test verification.

## Multi-OS CI & Containers

- Run GitHub Actions test matrices across `ubuntu-latest`, `macos-latest`, and `windows-latest` covering supported Python/Node runtimes.
- Pin base container images and build stages cleanly; run container processes as non-root users and never bake secrets into image layers.
- Wrap verbose CI logs locally with `omni-run -- <command>` to isolate failing steps quickly.

## Release Automation Checklist

- Run the full unit/integration test suite plus any privacy/secret release audit (`scripts/audit_public_release.py --json`) before tagging.
- Verify wheel/sdist packaging (`python -m build`) and clean-environment installation (`pip install` / `uv tool install`) to confirm package data (such as `data/skills/*/*.md` and `data/catalog.json`) is included.
- Generate clear release notes summarizing new capabilities, breaking changes, and upgrade steps.
