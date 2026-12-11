"""Tests for omni_suite.mcp_profiles (profiles, packs, golden backup, zero-spawn search, audit)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from omni_suite import mcp_profiles


def _write_sample_mcp_config(path: Path) -> Path:
    cfg = {
        "mcpServers": {
            "omni-orchestrator": {
                "command": "omni-gateway",
                "args": [],
                "env": {
                    "OMNI_ORCHESTRATOR_MODE": "delta",
                    "OMNI_META_COMPACT": "0",
                    "CUSTOM_TOKEN": "DUMMY_PLACEHOLDER_TOKEN",
                },
                "disabled": False,
            },
            "omni-harness": {
                "command": "omni-harness",
                "args": ["--transport", "stdio"],
                "env": {},
                "disabled": False,
            },
            "playwright": {
                "command": "npx",
                "args": ["-y", "@playwright/mcp@latest"],
                "env": {},
                "disabled": False,
            },
            "custom-user-server": {
                "command": "python",
                "args": ["-m", "my_custom_mcp"],
                "env": {"SERVICE_KEY": "DUMMY_PLACEHOLDER_KEY"},
                "disabled": False,
            },
        }
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    return path


def test_detect_client_config_paths_cross_platform(tmp_path: Path) -> None:
    for plat in ("win32", "darwin", "linux"):
        paths = mcp_profiles.detect_client_config_paths(home_dir=tmp_path, platform=plat)
        assert isinstance(paths, dict)
        assert len(paths) >= 5
        for client_path in paths.values():
            assert isinstance(client_path, Path)


def test_load_domain_packs_includes_custom_other_and_user_override(
    isolated_omni_env: Path,
) -> None:
    custom_packs = {
        "packs": {
            "analytics": {
                "description": "Custom analytics pack",
                "servers": ["bigquery", "dbt"],
            }
        }
    }
    (isolated_omni_env / "packs.json").write_text(
        json.dumps(custom_packs, indent=2), encoding="utf-8"
    )
    packs = mcp_profiles.load_domain_packs(
        configured_servers=["omni-orchestrator", "mystery-mcp-server", "bigquery"]
    )
    assert "analytics" in packs
    assert "custom-other" in packs
    assert "mystery-mcp-server" in packs["custom-other"]["servers"]


def test_apply_profile_golden_backup_and_restore(tmp_path: Path) -> None:
    cfg_path = _write_sample_mcp_config(tmp_path / "client" / "mcp_config.json")
    backup_path = tmp_path / "backups" / "mcp_config.golden.backup.json"
    cache_dir = tmp_path / "cache"

    original_raw = json.loads(cfg_path.read_text(encoding="utf-8"))

    # Dry run must not mutate config
    dry = mcp_profiles.apply_profile(
        "meta-gateway",
        dry_run=True,
        config_path=cfg_path,
        backup_path=backup_path,
        cache_dir=cache_dir,
    )
    assert dry["dry_run"] is True
    assert json.loads(cfg_path.read_text(encoding="utf-8")) == original_raw

    # Live apply switches omni-orchestrator to gateway compact mode without dropping user servers
    applied = mcp_profiles.apply_profile(
        "meta-gateway",
        dry_run=False,
        config_path=cfg_path,
        backup_path=backup_path,
        cache_dir=cache_dir,
    )
    assert applied["dry_run"] is False
    assert backup_path.exists()

    updated = json.loads(cfg_path.read_text(encoding="utf-8"))
    srvs = updated["mcpServers"]
    assert set(srvs.keys()) == set(original_raw["mcpServers"].keys())
    assert srvs["omni-orchestrator"]["env"]["OMNI_ORCHESTRATOR_MODE"] == "gateway"
    assert srvs["omni-orchestrator"]["env"]["OMNI_META_COMPACT"] == "1"
    # Existing user secrets/env entries are preserved verbatim
    assert srvs["omni-orchestrator"]["env"]["CUSTOM_TOKEN"] == "DUMMY_PLACEHOLDER_TOKEN"
    assert srvs["custom-user-server"]["env"]["SERVICE_KEY"] == "DUMMY_PLACEHOLDER_KEY"
    assert srvs["playwright"]["disabled"] is True

    # Restore golden backup brings back exact original config
    restored = mcp_profiles.restore_golden_backup(
        config_path=cfg_path, backup_path=backup_path
    )
    assert restored["ok"] is True
    assert json.loads(cfg_path.read_text(encoding="utf-8")) == original_raw


def test_estimate_profile_and_zero_spawn_search(tmp_path: Path) -> None:
    cfg_path = _write_sample_mcp_config(tmp_path / "mcp_config.json")
    cache_dir = tmp_path / "mcp_cache"
    pw_dir = cache_dir / "playwright"
    pw_dir.mkdir(parents=True)
    (pw_dir / "browser_navigate.json").write_text(
        json.dumps(
            {
                "name": "browser_navigate",
                "description": "Navigate browser tab to a URL",
                "inputSchema": {
                    "type": "object",
                    "properties": {"url": {"type": "string"}},
                    "required": ["url"],
                },
            }
        ),
        encoding="utf-8",
    )

    est_gateway = mcp_profiles.estimate_profile(
        "meta-gateway", config_path=cfg_path, cache_dir=cache_dir
    )
    est_full = mcp_profiles.estimate_profile(
        "full-omni", config_path=cfg_path, cache_dir=cache_dir
    )
    assert est_gateway["estimated_tokens"] <= est_full["estimated_tokens"]

    found = mcp_profiles.search_cached_tools("navigate", limit=10, cache_dir=cache_dir)
    assert found["total_matches"] >= 1
    assert any(m["tool"] == "browser_navigate" for m in found["results"])


def test_cross_client_mcp_audit_never_exposes_secret_values(tmp_path: Path) -> None:
    fake_home = tmp_path / "fake_home"
    antigravity_cfg = fake_home / ".gemini" / "antigravity" / "mcp_config.json"
    _write_sample_mcp_config(antigravity_cfg)

    report = mcp_profiles.cross_client_mcp_audit(home_dir=fake_home, platform="linux")
    serialized = json.dumps(report)
    assert "DUMMY_PLACEHOLDER_TOKEN" not in serialized
    assert "DUMMY_PLACEHOLDER_KEY" not in serialized


def test_mcp_profiles_cli_list_and_status(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg_path = _write_sample_mcp_config(tmp_path / "mcp_config.json")
    rc = mcp_profiles.main(["--config", str(cfg_path), "--json", "list"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert "profiles" in payload
    assert "meta-gateway" in payload["profiles"]

    rc2 = mcp_profiles.main(["--config", str(cfg_path), "--json", "status"])
    assert rc2 == 0
    status_payload = json.loads(capsys.readouterr().out)
    assert status_payload["total_count"] == 4
