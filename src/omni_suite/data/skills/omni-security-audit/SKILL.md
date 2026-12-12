---
name: omni-security-audit
description: Conduct systematic security reviews with SAST checks, OWASP Top 10 auditing, omni-guard hook enforcement, secret-leak scanning, and atomic CAS edit safety.
category: engineering
license: MIT
---

# Omni Security Audit

Embed proactive security verification into every coding and release workflow using static checks, least-privilege hooks, zero-secret hygiene, and safe atomic file operations.

## Core Audit Dimensions

1. **OWASP & Input Validation**: Audit untrusted inputs for injection (SQL, command, template, path traversal), SSRF, broken access control, insecure deserialization, and unsafe subprocess calls (`shell=True`).
2. **Path & File Safety**: Enforce strict slug/path allowlists, resolve canonical paths inside expected root directories, and use atomic sibling-temp-file + `os.replace` writes or Compare-And-Swap (CAS) edits to prevent partial writes and race conditions.
3. **Secret & PII Hygiene**: Scan repositories before commit or release for API keys, private keys, `.env` files, real email addresses, and hardcoded OS home directory paths.
4. **Dependency & Supply Chain Hygiene**: Pin or check minimum patched versions for upstream MCP servers and libraries (such as `mcp-server-fetch >= 2026.12.11` for `GHSA-hv7x-73r7-c6pf`).

## Guardrail Automation with `omni-guard`

- Run `omni-guard --list-rules --json` to verify active protective rules.
- Wire pre-tool hooks across coding clients (`omni-guard install-hooks --clients auto --dry-run`) to block `rm -rf /`, force-pushes to `main`, secret echoes, `curl | sh`, and global TLS disables.
- Add project-specific rules in `$OMNI_HOME/guard_rules.json` for sensitive commands like production database migrations.

## Reporting Findings

- Classify every finding by severity (Critical, High, Medium, Low), exact file and line range, exploit scenario, and concrete minimal remediation.
- Verify each fix with a targeted negative security test so regressions cannot reappear.
