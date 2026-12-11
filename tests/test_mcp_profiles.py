"""Tests for omni_suite.mcp_profiles (profiles, packs, golden backup, zero-spawn search, audit)."""

from __future__ import annotations

import json
import sys
import time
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


def test_search_cached_tools_bm25_ranking_and_scores(tmp_path: Path) -> None:
    cache_dir = tmp_path / "bm25_cache"
    schemas = {
        ("playwright", "browser_navigate"): {
            "name": "browser_navigate",
            "description": "Open a web page and navigate the active browser tab.",
        },
        ("fetch", "http_get"): {
            "name": "http_get",
            "description": "Perform an HTTP GET request and navigate redirects.",
        },
        ("filesystem", "read_file"): {
            "name": "read_file",
            "description": "Read UTF-8 text content from a local file path.",
        },
        ("postgres", "run_sql_query"): {
            "name": "run_sql_query",
            "description": "Execute a read-only SQL query against a relational database.",
        },
    }
    for (srv, tool), payload in schemas.items():
        sdir = cache_dir / srv
        sdir.mkdir(parents=True, exist_ok=True)
        (sdir / f"{tool}.json").write_text(json.dumps(payload), encoding="utf-8")

    # Tool-name match (3x) must outrank description-only match (1x)
    nav_res = mcp_profiles.search_cached_tools("navigate", limit=10, cache_dir=cache_dir)
    assert nav_res["ranking"] == "bm25"
    assert nav_res["total_matches"] == 2
    assert nav_res["results"][0]["tool"] == "browser_navigate"
    assert nav_res["results"][1]["tool"] == "http_get"
    assert isinstance(nav_res["results"][0]["score"], float)
    assert nav_res["results"][0]["score"] > nav_res["results"][1]["score"] > 0.0

    # Server-name match (2x) finds exact server tools cleanly
    srv_res = mcp_profiles.search_cached_tools("postgres", limit=10, cache_dir=cache_dir)
    assert srv_res["total_matches"] == 1
    assert srv_res["results"][0]["server"] == "postgres"
    assert srv_res["results"][0]["score"] > 0.0

    # Pack-id match (1.5x) matches servers belonging to the data-science pack
    pack_res = mcp_profiles.search_cached_tools("data-science", limit=10, cache_dir=cache_dir)
    assert pack_res["total_matches"] >= 1
    assert pack_res["results"][0]["server"] == "postgres"
    assert "data-science" in pack_res["results"][0]["packs"]

    # Empty query returns all cached tools with float score 1.0
    all_res = mcp_profiles.search_cached_tools("", limit=10, cache_dir=cache_dir)
    assert all_res["total_matches"] == 4
    assert all(isinstance(r["score"], float) and r["score"] == 1.0 for r in all_res["results"])


_MOCK_HEALTHY_PROBER_SERVER = r"""
import json, sys

for raw in sys.stdin:
    line = raw.strip()
    if not line:
        continue
    msg = json.loads(line)
    mid = msg.get("id")
    method = msg.get("method", "")
    if method == "initialize":
        resp = {
            "jsonrpc": "2.0",
            "id": mid,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "mock-prober-srv", "version": "1.1.0"},
            },
        }
    elif method == "notifications/initialized":
        continue
    elif method == "tools/list":
        resp = {
            "jsonrpc": "2.0",
            "id": mid,
            "result": {
                "tools": [
                    {
                        "name": "alpha_ping",
                        "description": "Respond with pong",
                        "inputSchema": {"type": "object", "properties": {}},
                    },
                    {
                        "name": "beta_echo",
                        "description": "Echo payload",
                        "inputSchema": {"type": "object", "properties": {"msg": {"type": "string"}}},
                    },
                ]
            },
        }
    else:
        resp = {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "not found"}}
    sys.stdout.write(json.dumps(resp) + "\n")
    sys.stdout.flush()
"""

_MOCK_HUNG_PROBER_SERVER = r"""
import time
time.sleep(30)
"""


def test_probe_mcp_fleet_live_mock_timeout_and_zero_secrets(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    healthy_script = tmp_path / "mock_healthy_mcp.py"
    healthy_script.write_text(_MOCK_HEALTHY_PROBER_SERVER, encoding="utf-8")
    hung_script = tmp_path / "mock_hung_mcp.py"
    hung_script.write_text(_MOCK_HUNG_PROBER_SERVER, encoding="utf-8")

    cfg_path = tmp_path / "probe_mcp_config.json"
    cfg = {
        "mcpServers": {
            "healthy-mock": {
                "command": sys.executable,
                "args": ["-u", str(healthy_script)],
                "env": {"SECRET_API_KEY": "DUMMY_PLACEHOLDER_KEY"},
                "disabled": False,
            },
            "disabled-mock": {
                "command": sys.executable,
                "args": ["-u", str(healthy_script)],
                "env": {"OTHER_TOKEN": "DUMMY_PLACEHOLDER_TOKEN"},
                "disabled": True,
            },
            "hung-mock": {
                "command": sys.executable,
                "args": ["-u", str(hung_script)],
                "env": {},
                "disabled": True,
            },
            "remote-sse": {
                "url": "https://example.com/mcp?token=DUMMY_PLACEHOLDER_TOKEN",
                "disabled": False,
            },
        }
    }
    cfg_path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")

    # Default enabled-only probe skips disabled-mock and hung-mock, probes healthy-mock, skips remote-sse
    report = mcp_profiles.probe_mcp_fleet(enabled_only=True, timeout_s=5.0, config_path=cfg_path)
    assert report["ok"] is True
    assert report["probed_count"] == 2
    assert report["healthy_count"] == 1
    assert report["failed_count"] == 0
    assert report["skipped_count"] == 1
    assert report["total_tools"] == 2
    assert report["servers"]["healthy-mock"]["ok"] is True
    assert report["servers"]["healthy-mock"]["tool_names"] == ["alpha_ping", "beta_echo"]
    assert report["servers"]["healthy-mock"]["server_info"]["name"] == "mock-prober-srv"
    assert report["servers"]["healthy-mock"]["estimated_tokens"] > 0
    assert report["servers"]["remote-sse"]["status"] == "skipped_non_stdio"

    # Zero secrets exposed in serialized output
    serialized = json.dumps(report)
    assert "DUMMY_PLACEHOLDER_KEY" not in serialized
    assert "DUMMY_PLACEHOLDER_TOKEN" not in serialized

    # Strict timeout + process-tree teardown on hung server
    t0 = time.monotonic()
    hung_res = mcp_profiles.probe_mcp_fleet(
        servers=["hung-mock"], timeout_s=0.6, config_path=cfg_path
    )
    elapsed = time.monotonic() - t0
    assert elapsed < 4.5
    assert hung_res["ok"] is False
    assert hung_res["failed_count"] == 1
    assert hung_res["servers"]["hung-mock"]["status"] == "timeout"

    # CLI omni-mcp-profile probe --server healthy-mock --json
    rc = mcp_profiles.main(
        ["--config", str(cfg_path), "probe", "--server", "healthy-mock", "--timeout", "5", "--json"]
    )
    assert rc == 0
    cli_payload = json.loads(capsys.readouterr().out)
    assert cli_payload["healthy_count"] == 1
    assert cli_payload["servers"]["healthy-mock"]["tool_count"] == 2
