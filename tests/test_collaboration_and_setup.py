"""Tests for omni_suite.collaboration, omni_suite.setup_wizard, and omni_suite.doctor."""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

from omni_suite import collaboration, doctor, setup_wizard


def test_collaboration_queue_lifecycle_and_reconcile_unknown(tmp_path: Path) -> None:
    db_path = tmp_path / "collab.sqlite3"
    q = collaboration.CollaborationQueue(db_path=db_path)

    job1 = q.reserve("codex", "Review patch A")
    assert job1["status"] == "RESERVED"
    q.mark_running(job1["job_id"])
    done = q.mark_done(job1["job_id"], "LGTM")
    assert done is not None and done["status"] == "DONE"

    job2 = q.reserve("claude", "Review patch B")
    q.mark_running(job2["job_id"])
    failed = q.mark_failed(job2["job_id"], "timeout")
    assert failed is not None and failed["status"] == "FAILED"

    # Simulate stale RUNNING job and verify fail-closed reconcile_unknown
    job3 = q.reserve("gemini", "Stale review")
    q.mark_running(job3["job_id"])
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "UPDATE collab_jobs SET updated_at = '2000-01-01T00:00:00Z' WHERE job_id = ?",
            (job3["job_id"],),
        )
        conn.commit()

    rec = q.reconcile_unknown(stale_after_seconds=60)
    assert rec["reconciled_count"] >= 1
    stale_after = q.get_job(job3["job_id"])
    assert stale_after is not None and stale_after["status"] == "UNKNOWN"


def test_collaboration_recursion_guard_router_and_cli(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Recursion guard blocks nested peer dispatch
    monkeypatch.setenv("OMNI_REVIEW_CHILD", "1")
    assert collaboration.is_review_child() is True
    blocked = collaboration.dispatch_peer_review("codex", "Nested call", dry_run=True)
    assert blocked["ok"] is False
    assert "recursion" in blocked["error"].lower() or "child" in blocked["error"].lower()

    # Clear guard and test dry-run dispatch
    monkeypatch.delenv("OMNI_REVIEW_CHILD", raising=False)
    dry = collaboration.dispatch_peer_review("codex", "Check tests", dry_run=True)
    assert dry["ok"] is True
    assert dry["dry_run"] is True

    # RouterClient reads env-only credentials and reports status without crashing
    monkeypatch.delenv("OMNI_ROUTER_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "DUMMY_PLACEHOLDER_TOKEN")
    rc_client = collaboration.RouterClient()
    providers = rc_client.configured_providers()
    assert providers["OPENAI_API_KEY"] is True
    chk = rc_client.check(probe_http=False)
    assert "providers_configured" in chk
    assert chk["providers_configured"]["OPENAI_API_KEY"] is True
    assert "DUMMY_PLACEHOLDER_TOKEN" not in json.dumps(chk)

    # CLI status & queue
    assert collaboration.main(["status", "--json"]) == 0
    status_data = json.loads(capsys.readouterr().out)
    assert "peers" in status_data

    assert collaboration.main(["queue", "--json"]) == 0
    queue_data = json.loads(capsys.readouterr().out)
    assert "jobs" in queue_data


def test_setup_wizard_dry_run_and_isolated_apply(
    tmp_path: Path, isolated_omni_env: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_home = tmp_path / "fake_home"
    antigravity_cfg = fake_home / ".gemini" / "antigravity" / "mcp_config.json"
    antigravity_cfg.parent.mkdir(parents=True, exist_ok=True)
    initial = {
        "mcpServers": {
            "existing-tool": {
                "command": "node",
                "args": ["server.js"],
                "env": {"API_SECRET": "DUMMY_PLACEHOLDER_KEY"},
            }
        }
    }
    antigravity_cfg.write_text(json.dumps(initial, indent=2), encoding="utf-8")

    # Dry-run via CLI
    rc = setup_wizard.main(
        [
            "--clients",
            "antigravity",
            "--profile",
            "core-coding",
            "--install-gateway",
            "--install-mcp",
            "--dry-run",
            "--config-root",
            str(fake_home),
            "--json",
        ]
    )
    assert rc == 0
    dry_out = json.loads(capsys.readouterr().out)
    assert dry_out["dry_run"] is True
    # Config untouched by dry-run
    assert json.loads(antigravity_cfg.read_text(encoding="utf-8")) == initial

    # Live apply inside isolated fake_home
    applied = setup_wizard.run_setup(
        clients="antigravity",
        profile="core-coding",
        dry_run=False,
        install_gateway=True,
        install_mcp=True,
        config_root=fake_home,
        omni_home=isolated_omni_env,
    )
    assert applied["dry_run"] is False

    updated = json.loads(antigravity_cfg.read_text(encoding="utf-8"))
    assert "existing-tool" in updated["mcpServers"]
    assert updated["mcpServers"]["existing-tool"]["env"]["API_SECRET"] == "DUMMY_PLACEHOLDER_KEY"
    assert (
        "omni-gateway" in updated["mcpServers"]
        or "omni-orchestrator" in updated["mcpServers"]
    )
    assert "omni-harness" in updated["mcpServers"]


def test_doctor_diagnostics_and_cli(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_home = tmp_path / "doctor_home"
    fake_home.mkdir()
    report = doctor.run_doctor(home_dir=fake_home)
    assert report["ok"] is True
    assert report["version"] == "2.11.1"
    assert "system" in report
    assert "runtimes" in report
    assert "detected_ai_clients" in report

    rc = doctor.main(["--home", str(fake_home), "--json"])
    assert rc == 0
    cli_out = json.loads(capsys.readouterr().out)
    assert cli_out["version"] == "2.11.1"


def test_doctor_probe_mcps_flag_isolated(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_home = tmp_path / "doctor_probe_home"
    fake_home.mkdir()
    mock_srv = tmp_path / "doctor_mock_mcp.py"
    mock_srv.write_text(
        "\n".join(
            [
                "import json, sys",
                "for raw in sys.stdin:",
                "    line = raw.strip()",
                "    if not line: continue",
                "    msg = json.loads(line)",
                "    m = msg.get('method', '')",
                "    if m == 'initialize':",
                "        r = {'jsonrpc':'2.0','id':msg.get('id'),'result':{'protocolVersion':'2024-11-05','capabilities':{},'serverInfo':{'name':'doc-mock','version':'1.1.0'}}}",
                "    elif m == 'notifications/initialized':",
                "        continue",
                "    elif m == 'tools/list':",
                "        r = {'jsonrpc':'2.0','id':msg.get('id'),'result':{'tools':[{'name':'health_ping','description':'Ping'}]}} ",
                "    else:",
                "        r = {'jsonrpc':'2.0','id':msg.get('id'),'error':{'code':-32601,'message':'unknown'}}",
                "    sys.stdout.write(json.dumps(r) + '\\n')",
                "    sys.stdout.flush()",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    cfg_path = tmp_path / "doctor_mcp.json"
    cfg_path.write_text(
        json.dumps(
            {
                "mcpServers": {
                    "doc-mock": {
                        "command": sys.executable,
                        "args": ["-u", str(mock_srv)],
                        "env": {"API_SECRET": "DUMMY_PLACEHOLDER_KEY"},
                        "disabled": False,
                    }
                }
            }
        ),
        encoding="utf-8",
    )

    rc = doctor.main(
        [
            "--home",
            str(fake_home),
            "--config",
            str(cfg_path),
            "--probe-mcps",
            "--timeout",
            "5",
            "--json",
        ]
    )
    assert rc == 0
    raw_out = capsys.readouterr().out
    assert "DUMMY_PLACEHOLDER_KEY" not in raw_out
    payload = json.loads(raw_out)
    assert payload["version"] == "2.11.1"
    assert payload["mcp_probe"]["ok"] is True
    assert payload["mcp_probe"]["healthy_count"] == 1
    assert payload["mcp_probe"]["total_tools"] == 1
