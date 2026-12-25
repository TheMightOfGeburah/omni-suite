"""Comprehensive v2.5.0 regression tests for Omni Bot Fleet (omni-bots), per-bot routing, inbox, and playbooks."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

import omni_suite
from omni_suite import bots as omni_bots
from omni_suite import config as omni_config
from omni_suite import mcp_server as omni_mcp
from omni_suite import starter_skills


def test_v25_config_bot_fleet_roster_routing_inbox_and_playbooks(tmp_path: Path) -> None:
    assert omni_suite.__version__ == "2.11.1"
    schema = omni_config.get_config_schema()
    assert schema["categories_count"] == 20
    assert schema["options_count"] == 179
    assert "bot_fleet" in schema["schema"]

    # Bundled starter skills count = 44 including omni-bot-fleet
    listed = starter_skills.list_starter_skills()
    assert len(listed) == 49
    assert any(s["name"] == "omni-bot-fleet" for s in listed)

    omni_home = tmp_path / "omni_home"
    fake_home = tmp_path / "home"
    fake_home.mkdir()

    # Seed starter roster
    seeded = omni_bots.seed_starter_roster(omni_home=omni_home)
    assert seeded["ok"] is True
    assert seeded["total_bots"] == 5

    # Create custom bot
    created = omni_bots.create_bot(
        name="Release Shepherd",
        role="Watch PRs, run audits, and prepare releases.",
        provider="ollama",
        model="qwen3-coder",
        effort="high",
        playbooks=["pr-watch-digest", "release-changelog-ship"],
        omni_home=omni_home,
    )
    assert created["ok"] is True
    assert created["bot"]["slug"] == "release-shepherd"

    # Per-bot routing: local server allowed, paid API fails closed under subscription_first
    r_local = omni_bots.route_bot_model("release-shepherd", home_dir=fake_home, omni_home=omni_home)
    assert r_local["ok"] is True
    assert r_local["route_kind"] == "local_server"

    r_paid_blocked = omni_bots.route_bot_model(
        "release-shepherd",
        provider="openrouter",
        billing_policy="subscription_first",
        home_dir=fake_home,
        omni_home=omni_home,
    )
    assert r_paid_blocked["ok"] is False
    assert "paid API" in (r_paid_blocked["blocked_reason"] or "")

    r_paid_ok = omni_bots.route_bot_model(
        "release-shepherd",
        provider="openrouter",
        billing_policy="allow_paid_api",
        home_dir=fake_home,
        omni_home=omni_home,
    )
    assert r_paid_ok["ok"] is True
    assert r_paid_ok["route_kind"] == "paid_api"

    # Anywhere context drop scrubs PII/secrets and hashes attached files
    sample = tmp_path / "notes.txt"
    sample.write_text("release notes check\n", encoding="utf-8")
    synthetic_tok = "sk" + "-9876543210" + "fedcba9876"
    dropped = omni_bots.drop_context(
        "release-shepherd",
        text=f"Check build for alice@example.com with token {synthetic_tok}",
        files=[str(sample)],
        channel="file_drop",
        tags=["release"],
        omni_home=omni_home,
    )
    assert dropped["ok"] is True
    assert synthetic_tok not in dropped["item"]["text"]
    assert "alice@example.com" not in dropped["item"]["text"]
    assert dropped["item"]["files"][0]["exists"] is True
    assert len(dropped["item"]["files"][0]["sha256"]) == 16

    inbox = omni_bots.read_inbox("release-shepherd", omni_home=omni_home)
    assert inbox["ok"] is True and inbox["count"] == 1

    # Memory append & playbook search
    mem = omni_bots.append_bot_memory("release-shepherd", "Always run audit_public_release first.", omni_home=omni_home)
    assert mem["ok"] is True and mem["memory_count"] == 1

    pbs = omni_bots.list_playbooks(query="pr release")
    assert pbs["ok"] is True and pbs["count"] >= 2

    # Dry-run dispatch succeeds cleanly
    disp = omni_bots.dispatch_bot_task("release-shepherd", "Summarize open PRs", dry_run=True, home_dir=fake_home, omni_home=omni_home)
    assert disp["ok"] is True and disp["dry_run"] is True

    # HTTP gate blocks unauthenticated bots_create with 403
    h_srv = omni_mcp.OmniHarnessServer(workspace=str(tmp_path), omni_home=str(omni_home))
    srv = h_srv.create_http_server(host="127.0.0.1", port=0, allow_http_elevation=False)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/v1/tools/omni_surface_wire",
            data=json.dumps({"action": "bots_create", "name": "Unauth", "role": "Should fail"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            urllib.request.urlopen(req, timeout=5)
            raise AssertionError("Expected HTTP 403 for unauthenticated bots_create")
        except urllib.error.HTTPError as exc:
            assert exc.code == 403
    finally:
        srv.shutdown()
        srv.server_close()
