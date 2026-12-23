"""Omni Suite: Universal MCP Gateway, Token Optimizer, Agent Harness & Collaborator.

Pure Python >=3.10 standard library core with zero required runtime dependencies.
All paths are resolved dynamically via ``OMNI_HOME`` or ``Path.home() / ".omni-suite"``.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Dict, Optional

__version__ = "2.11.0"


def configure_utf8_stdio() -> None:
    """Reconfigure ``sys.stdout`` and ``sys.stderr`` to UTF-8 with replacement error handling.

    Safe to call at the entry of every CLI / MCP command on fresh Windows hosts
    where ``PYTHONUTF8`` is unset and the default console/pipe encoding is ``cp1252``.
    Swallows ``OSError``, ``ValueError``, and ``AttributeError`` on redirected or mocked streams.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError, AttributeError):
                pass


def get_omni_home() -> Path:
    """Return the active Omni Suite home directory.

    Reads the ``OMNI_HOME`` environment variable if set and non-empty,
    falling back to ``Path.home() / ".omni-suite"``.
    """
    env_home = os.environ.get("OMNI_HOME", "").strip()
    if env_home:
        return Path(env_home).expanduser()
    return Path.home() / ".omni-suite"


def ensure_omni_dirs(omni_home: Optional[Path] = None) -> Dict[str, Path]:
    """Create and return standard Omni Suite subdirectories under ``omni_home``."""
    base = Path(omni_home).expanduser() if omni_home is not None else get_omni_home()
    dirs = {
        "home": base,
        "state": base / "state",
        "cmd_logs": base / "state" / "cmd_logs",
        "memory": base / "memory",
        "skills": base / "skills",
        "backups": base / "backups",
    }
    for path in dirs.values():
        path.mkdir(parents=True, exist_ok=True)
    return dirs


__all__ = ["__version__", "configure_utf8_stdio", "get_omni_home", "ensure_omni_dirs"]
