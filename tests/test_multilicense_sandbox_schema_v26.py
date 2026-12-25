"""Regression tests for OmniSuite v2.6.0:
- REUSE 3.3 Multi-License (Apache-2.0 OR MIT OR BSD-3-Clause OR ISC OR 0BSD)
- Upgraded SPDX/REUSE inspect_source_rights (4 integration lanes + AGPL precedence fix)
- omni-bots Local Docker Sandbox planner & Per-Provider Usage/Cost Ledger
- omni-schema Versioned YAML/JSON Schema Validator, Python/Go/TypeScript Codegen, ftest & Dossiers
"""

from __future__ import annotations

import ast
import json
import zipfile
from pathlib import Path

from omni_suite import __version__, bots, doctor, guard, schema_and_audit

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_v26_multilicense_reuse_and_cli_surface() -> None:
    assert __version__ == "2.11.1"
    assert len(doctor.OMNI_CLIS) == 31
    assert "omni-schema" in doctor.OMNI_CLIS

    assert (REPO_ROOT / "REUSE.toml").is_file()
    assert (REPO_ROOT / "NOTICE").is_file()
    assert (REPO_ROOT / "LICENSE").is_file()
    for spdx in ("Apache-2.0", "MIT", "BSD-3-Clause", "ISC", "0BSD"):
        lic_file = REPO_ROOT / "LICENSES" / f"{spdx}.txt"
        assert lic_file.is_file() and lic_file.stat().st_size > 400

    rights = guard.inspect_source_rights(REPO_ROOT)
    assert rights["ok"] is True
    assert rights["boundary_verdict"] == "permissive_mit_compatible"
    assert rights["integration_lane"] == "direct_core_compatible"
    assert rights["can_copy_into_mit"] is True
    assert any("Apache-2.0 OR MIT" in expr for expr in rights["spdx_expressions"])
    for spdx in ("Apache-2.0", "MIT", "BSD-3-Clause", "ISC", "0BSD"):
        assert spdx in rights["authoritative_licenses"]


def test_inspect_source_rights_four_lanes_and_agpl_precedence(tmp_path: Path) -> None:
    # 1. AGPL LICENSE + incidental MIT mention in README -> MUST classify as process_boundary_mcp_adapter!
    agpl_zip = tmp_path / "agpl-agent.zip"
    with zipfile.ZipFile(agpl_zip, "w") as zf:
        zf.writestr("agpl-agent/LICENSE", "GNU AFFERO GENERAL PUBLIC LICENSE\nVersion 3, 19 November 2007\n")
        zf.writestr("agpl-agent/README.en.md", "# Agent\nLicense: AGPL-3.0\nInspired by MIT tools.\n")
    res_agpl = guard.inspect_source_rights(agpl_zip)
    assert res_agpl["ok"] is True
    assert res_agpl["boundary_verdict"] == "copyleft_incompatible_with_mit"
    assert res_agpl["integration_lane"] == "process_boundary_mcp_adapter"
    assert res_agpl["can_copy_into_mit"] is False
    assert res_agpl["can_read_docs_for_clean_room_architecture"] is True

    # 2. MPL-2.0 file-level weak copyleft -> file_isolated_mpl
    mpl_dir = tmp_path / "mpl-mod"
    mpl_dir.mkdir()
    (mpl_dir / "LICENSE").write_text("Mozilla Public License Version 2.0\n", encoding="utf-8")
    res_mpl = guard.inspect_source_rights(mpl_dir)
    assert res_mpl["ok"] is True
    assert res_mpl["integration_lane"] == "file_isolated_mpl"
    assert res_mpl["boundary_verdict"] == "weak_copyleft_file_isolated"


def test_bots_docker_sandbox_and_usage_ledger(tmp_path: Path) -> None:
    omni_home = tmp_path / "omni_home_v26"
    seeded = bots.seed_starter_roster(omni_home=omni_home)
    assert seeded["ok"] is True

    ws = tmp_path / "workspace"
    ws.mkdir()
    plan = bots.plan_docker_sandbox(
        "engineer",
        workspace=str(ws),
        command=["pytest", "-q"],
        network="none",
        dry_run=True,
        omni_home=omni_home,
    )
    assert plan["ok"] is True
    assert plan["dry_run"] is True
    assert plan["network"] == "none"
    assert plan["workspace_mode"] == "ro"
    assert "--cap-drop=ALL" in plan["argv"]
    assert "--read-only" in plan["argv"]
    assert "--network=none" in plan["argv"]

    bad_net = bots.plan_docker_sandbox("engineer", workspace=str(ws), network="host", omni_home=omni_home)
    assert bad_net["ok"] is False
    bad_img = bots.plan_docker_sandbox("engineer", workspace=str(ws), image="python; rm -rf /", omni_home=omni_home)
    assert bad_img["ok"] is False

    # Usage ledger: subscription & local force $0.00; paid_api records estimated_usd
    r1 = bots.record_usage(
        "engineer",
        provider="claude",
        model="claude-code-sub",
        input_tokens=1000,
        output_tokens=250,
        cached_tokens=600,
        billing_class="subscription",
        estimated_usd=99.0,  # must clamp to 0.0 for subscription
        omni_home=omni_home,
    )
    assert r1["ok"] is True
    assert r1["entry"]["estimated_usd"] == 0.0

    r2 = bots.record_usage(
        "reviewer",
        provider="openrouter",
        model="custom-model",
        input_tokens=500,
        output_tokens=100,
        cached_tokens=0,
        billing_class="paid_api",
        estimated_usd=0.0125,
        omni_home=omni_home,
    )
    assert r2["ok"] is True
    assert r2["entry"]["estimated_usd"] == 0.0125

    agg = bots.usage_summary(omni_home=omni_home)
    assert agg["ok"] is True
    assert agg["events"] == 2
    assert agg["totals"]["input_tokens"] == 1500
    assert agg["totals"]["output_tokens"] == 350
    assert agg["totals"]["cache_hit_pct"] == 40.0
    assert agg["totals"]["estimated_usd"] == 0.0125
    assert set(agg["by_provider"].keys()) == {"claude", "openrouter"}


def test_schema_codegen_validation_ftest_and_dossier(tmp_path: Path) -> None:
    yaml_schema = """
schema_version: 2.0.0
entities:
  AuditRecord:
    description: Structured verification entity
    fields:
      id:
        type: string
        required: true
      severity:
        type: string
        required: true
        enum: [critical, high, medium, low]
      score:
        type: integer
        required: true
      note:
        type: string
        required: false
"""
    parsed = schema_and_audit.parse_entity_schema(yaml_schema)
    assert parsed["ok"] is True
    assert parsed["schema_version"] == "2.0.0"
    assert "AuditRecord" in parsed["entities"]

    ok_val = schema_and_audit.validate_entity_payload(
        parsed, "AuditRecord", {"id": "A-1", "severity": "high", "score": 95}
    )
    assert ok_val["ok"] is True

    bad_val = schema_and_audit.validate_entity_payload(
        parsed, "AuditRecord", {"id": "A-2", "severity": "bogus", "score": "not-int"}
    )
    assert bad_val["ok"] is False
    assert len(bad_val["errors"]) == 2

    py_out = schema_and_audit.generate_schema_code(parsed, target="python")
    assert py_out["ok"] is True
    ast.parse(py_out["code"])  # must be valid Python syntax!

    go_out = schema_and_audit.generate_schema_code(parsed, target="go")
    assert go_out["ok"] is True and "type AuditRecord struct" in go_out["code"]

    ts_out = schema_and_audit.generate_schema_code(parsed, target="typescript")
    assert ts_out["ok"] is True and "export interface AuditRecord" in ts_out["code"] and "export function isAuditRecord" in ts_out["code"]

    ft = schema_and_audit.run_ftest_suite(
        [
            {
                "name": "valid_payload",
                "tool": "validate",
                "kwargs": {"schema": parsed, "entity_name": "AuditRecord", "payload": {"id": "A-1", "severity": "low", "score": 1}},
                "expect_ok": True,
                "expect_equals": {"entity": "AuditRecord"},
            }
        ],
        {"validate": schema_and_audit.validate_entity_payload},
    )
    assert ft["ok"] is True and ft["passed"] == 1 and ft["results"][0]["evidence_sha256"]

    dos = schema_and_audit.build_investigation_dossier(
        "OmniSuite License & Guard Audit",
        [
            {"id": "F-001", "title": "Verified REUSE 3.3 multi-license", "severity": "info", "evidence": "REUSE.toml"},
            {"id": "F-002", "title": "AGPL precedence fixed", "severity": "high", "evidence": "guard.py"},
        ],
        scope="OmniSuite-Public",
        render_markdown=True,
    )
    assert dos["ok"] is True
    assert dos["finding_count"] == 2
    assert dos["severity_counts"]["high"] == 1
    assert "| F-002 | high |" in dos["markdown"]


def test_v26_mcp_actions_and_sandbox_http_gate(tmp_path: Path) -> None:
    import threading
    import urllib.error
    import urllib.request

    from omni_suite import mcp_server as omni_mcp

    omni_home = tmp_path / "omni_home_mcp_v26"
    ws = tmp_path / "ws"
    ws.mkdir()
    bots.seed_starter_roster(omni_home=omni_home)
    bots.record_usage(
        "engineer",
        provider="claude",
        model="claude-code-sub",
        input_tokens=200,
        output_tokens=50,
        billing_class="subscription",
        omni_home=omni_home,
    )

    srv = omni_mcp.OmniHarnessServer(workspace=str(tmp_path), omni_home=str(omni_home))

    # 1. Direct MCP actions: bots_sandbox, bots_usage, schema_codegen, schema_validate, guard_inspect_rights
    sb = srv.call_tool(
        "omni_surface_wire",
        {"action": "bots_sandbox", "params": {"bot": "engineer", "workspace": str(ws), "dry_run": True}},
    )
    assert sb["ok"] is True and "--network=none" in sb["argv"]

    usg = srv.call_tool("omni_surface_wire", {"action": "bots_usage", "params": {"bot": "engineer"}})
    assert usg["ok"] is True and usg["events"] == 1

    schema_obj = {
        "schema_version": "1.0.0",
        "entities": {"Item": {"fields": {"id": {"type": "string", "required": True}}}},
    }
    cg = srv.call_tool(
        "omni_surface_wire",
        {"action": "schema_codegen", "params": {"schema": schema_obj, "target": "typescript"}},
    )
    assert cg["ok"] is True and "export interface Item" in cg["code"]

    val = srv.call_tool(
        "omni_surface_wire",
        {"action": "schema_validate", "params": {"schema": schema_obj, "entity_name": "Item", "payload": {"id": "x1"}}},
    )
    assert val["ok"] is True

    rights = srv.call_tool(
        "omni_surface_wire",
        {"action": "guard_inspect_rights", "params": {"target_path": str(REPO_ROOT)}},
    )
    assert rights["ok"] is True and rights["integration_lane"] == "direct_core_compatible"

    # 2. Fail-closed HTTP 403 gate on unauthenticated bots_sandbox
    httpd = srv.create_http_server(host="127.0.0.1", port=0, allow_http_elevation=False)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/v1/tools/omni_surface_wire",
            data=json.dumps({"action": "bots_sandbox", "bot": "engineer"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            urllib.request.urlopen(req, timeout=5)
            raise AssertionError("Expected HTTP 403 for unauthenticated bots_sandbox")
        except urllib.error.HTTPError as err:
            assert err.code == 403
    finally:
        httpd.shutdown()
        httpd.server_close()
