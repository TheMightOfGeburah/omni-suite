# Security Policy

## Supported Versions

| Version | Supported |
| --- | --- |
| `1.0.x` | Yes |

## Security & Privacy Guarantees

Omni Suite is designed for local developer workstations and multi-agent environments:

1. **Zero Bundled Secrets or Telemetry Upload**: Omni Suite ships with zero API keys, tokens, cookies, or cloud telemetry beacons. All token-savings telemetry stays local inside `$OMNI_HOME/state/token_telemetry.sqlite3`.
2. **Environment-Only Credentials**: Provider keys (`OMNI_ROUTER_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, `ANTHROPIC_API_KEY`, etc.) are read exclusively from process environment variables and are never written to logs, audit reports, or client snapshots.
3. **Zero-Tolerance Release Audit**: Every CI run and every `publish.ps1` / `publish.sh` invocation runs `scripts/audit_public_release.py`, blocking personal usernames, hardcoded OS home paths, real email addresses, credential formats, private keys, database/log artifacts, and oversized binaries.
4. **TLS Verification Preserved**: Installer and publisher scripts explicitly clear `NODE_TLS_REJECT_UNAUTHORIZED` so TLS certificate validation is never silently disabled.
5. **Atomic & Non-Destructive Config Edits**: MCP profile and setup utilities take golden backups before modifying client configs and write via atomic file replacement (`os.replace`) after stripped-equality verification.
6. **Recursion Guard on Peer Delegation**: `omni-collab` sets `OMNI_REVIEW_CHILD=1` when delegating to peer CLIs and refuses nested re-entry to prevent runaway agent loops.

## Reporting a Vulnerability

If you discover a security vulnerability, please **do not** open a public issue with exploit details or exposed secrets.

1. Use GitHub Private Vulnerability Reporting (Security Advisories) on the repository, or contact the maintainers privately at `security@example.com` (replace with your published security contact when hosting a fork).
2. Include the affected module, reproduction steps, and impact assessment.
3. Maintainers aim to acknowledge reports within 48 hours and provide a fix or mitigation plan promptly.
