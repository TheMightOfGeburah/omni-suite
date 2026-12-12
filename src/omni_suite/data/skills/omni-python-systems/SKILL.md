---
name: omni-python-systems
description: Build portable Python pure-stdlib packages, cross-platform CLIs, stateful PTY/process managers, and clean Rust, Go, or C++ system interop layers.
category: engineering
license: MIT
---

# Omni Python & Systems Engineering

Craft fast, zero-bloat Python packages and systems tooling that run reliably across Windows, macOS, and Linux without fragile platform assumptions.

## Pure-Stdlib Packaging & CLI Design

1. **Zero-Dependency Core**: Favor Python 3.10+ standard library modules (`pathlib`, `argparse`, `json`, `sqlite3`, `subprocess`, `tempfile`, `urllib`, `http.server`) for core CLIs and keep heavy UI/ML packages as optional extras in `pyproject.toml`.
2. **Atomic File Operations**: Write critical configs and state files via sibling temp files + `fsync` + `os.replace` so crashes never corrupt user data.
3. **Deterministic CLI UX**: Support `--json` for machine-readable output, `--dry-run` for previewing mutations, clear non-zero exit codes, and UTF-8 encoding everywhere.

## Cross-Platform Subprocesses & Stateful PTYs

- Avoid `shell=True` unless intentionally executing a user-supplied shell command; pass argument lists directly and resolve executables via `shutil.which`.
- Terminate child process trees cleanly on timeout (process groups on POSIX, `taskkill /T /F` on Windows) and drain `stdout`/`stderr` without deadlocking pipes.
- Use `omni-commander` for persistent interactive PTY sessions and background build jobs instead of spawning detached orphan terminals.

## Native Interop (Rust / Go / C++)

- Keep FFI or subprocess boundaries narrow with explicit versioned JSON, binary framing, or C ABI contracts.
- Test cross-platform path separators, line endings (`\n` vs `\r\n`), and file-locking semantics on both Windows and POSIX.
