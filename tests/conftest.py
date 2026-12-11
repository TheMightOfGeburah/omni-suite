"""Shared pytest fixtures ensuring 100% host isolation for all tests."""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def isolated_omni_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Redirect every Omni Suite state path to a per-test temporary directory."""
    omni_home = tmp_path / "omni_home"
    omni_home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("OMNI_HOME", str(omni_home))
    monkeypatch.setenv("OMNI_TOKEN_TELEMETRY_DB", str(omni_home / "state" / "telemetry.sqlite3"))
    monkeypatch.setenv("OMNI_CMD_LOG_DIR", str(omni_home / "state" / "cmd_logs"))
    monkeypatch.setenv("OMNI_REGISTRY", str(omni_home / "registry.json"))
    monkeypatch.delenv("OMNI_MCP_CONFIG", raising=False)
    monkeypatch.delenv("OMNI_REVIEW_CHILD", raising=False)
    return omni_home
