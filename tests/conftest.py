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
    monkeypatch.delenv("OMNI_CONFIG_PATH", raising=False)
    monkeypatch.delenv("ANTIGRAVITY_LS_ADDRESS", raising=False)
    monkeypatch.delenv("ANTIGRAVITY_CSRF_TOKEN", raising=False)
    monkeypatch.delenv("ANTIGRAVITY_PROJECT_ID", raising=False)
    monkeypatch.delenv("ANTIGRAVITY_CONVERSATION_ID", raising=False)
    monkeypatch.delenv("OMNI_AUTO_HANDOFF_ENABLED", raising=False)
    monkeypatch.delenv("OMNI_AUTO_HANDOFF_MODE", raising=False)
    monkeypatch.delenv("OMNI_HANDOFF_WARN_TOKENS", raising=False)
    monkeypatch.delenv("OMNI_HANDOFF_TOKENS", raising=False)
    monkeypatch.delenv("OMNI_HANDOFF_HARD_TOKENS", raising=False)
    monkeypatch.delenv("OMNI_CONTEXT_WARN_TOKENS", raising=False)
    monkeypatch.delenv("OMNI_CONTEXT_CRITICAL_TOKENS", raising=False)
    monkeypatch.delenv("OMNI_GUARD_ENABLED", raising=False)
    monkeypatch.delenv("OMNI_GUARD_STRICTNESS", raising=False)
    monkeypatch.delenv("OMNI_PERMISSIONS_PROFILE", raising=False)
    monkeypatch.delenv("OMNI_PERMISSIONS_AUTO_SYNC", raising=False)
    monkeypatch.delenv("OMNI_ALLOW_ELEVATION", raising=False)
    monkeypatch.delenv("OMNI_ELEVATION_MODE", raising=False)
    return omni_home
