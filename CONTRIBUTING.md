# Contributing to Omni Suite

Thank you for contributing to Omni Suite!

## Development Setup

Omni Suite requires Python `3.10+` and has zero third-party runtime dependencies (`pytest>=8.0` is the only optional dev dependency).

```bash
git clone <repo-url>
cd omni-suite
python -m venv .venv
# Activate .venv, then:
python -m pip install -e ".[dev]"
```

## Coding & Portability Standards

- **Pure Python stdlib in `src/omni_suite/`**: Keep `dependencies = []` in `pyproject.toml`. Do not introduce mandatory external packages.
- **Cross-platform paths**: Always derive paths from `OMNI_HOME`, `Path.home()`, `os.environ`, and `shutil.which`. Never hardcode OS-specific user paths.
- **Zero PII / Zero Secrets**: Never commit personal usernames, real email addresses (use `@example.com` or `users.noreply.github.com`), API keys, tokens, `.env` files, or `.sqlite3`/`.db`/`.log` artifacts.
- **Isolated tests**: Every test in `tests/` must use `tmp_path` and `monkeypatch` (`OMNI_HOME`, `OMNI_TOKEN_TELEMETRY_DB`, `OMNI_CMD_LOG_DIR`) so running `pytest` never touches host configs or user state.

## Required Checks Before Opening a Pull Request

```bash
# 1. Privacy, secret, and portability audit (must report 0 findings)
python scripts/audit_public_release.py --json

# 2. Full standalone test suite
pytest -q

# 3. Bytecode syntax check across all source modules
python -m compileall -q src/omni_suite

# 4. Dry-run release gate
./publish.sh --dry-run        # macOS / Linux
# or:
.\publish.ps1 -DryRun         # Windows PowerShell
```

## Pull Request Guidelines

- Keep pull requests focused on a single feature, bug fix, or documentation improvement.
- Add or update unit tests covering new behavior and edge cases.
- Update `CHANGELOG.md` under `[Unreleased]` for user-visible changes.
