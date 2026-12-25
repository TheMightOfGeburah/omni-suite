"""Tests for OmniSuite v2.10.0/v2.11.1: NVIDIA NOCA integration, Five Controls policy, deep omni-radar & Hypothesis fuzzing."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from omni_suite import __version__, catalog, cua, radar, starter_skills
from omni_suite.mcp_server import OmniHarnessServer


def test_v210_version_skills_and_catalog_counts() -> None:
    assert __version__ == "2.11.2"
    skills = starter_skills.list_starter_skills()
    assert len(skills) == 49
    names = {s["name"] for s in skills}
    assert "omni-noca-multi-desktop-cua" in names

    verified = starter_skills.verify_skills_dir()
    assert verified["checked"] == 49
    assert verified["valid"] == 49

    cat = catalog.list_catalog()
    entries = cat["entries"]
    assert cat["count"] == 46
    assert len(entries) == 46
    ids = {e["id"] for e in entries}
    assert "nvidia-noca" in ids
    noca_entry = next(e for e in entries if e["id"] == "nvidia-noca")
    assert noca_entry["license"] == "Apache-2.0"


def test_noca_backend_detection_and_translation(tmp_path: Path) -> None:
    fake_noca = tmp_path / "integrations" / "noca"
    ctrl_dir = fake_noca / "controllers-windows-v0.0.2"
    manifests = fake_noca / "manifests"
    ctrl_dir.mkdir(parents=True)
    manifests.mkdir(parents=True)
    (fake_noca / "noca.exe").write_bytes(b"stub")
    (ctrl_dir / "computer_controller.exe").write_bytes(b"stub")
    (ctrl_dir / "browser_controller.exe").write_bytes(b"stub")
    (ctrl_dir / "terminal_controller.exe").write_bytes(b"stub")
    (manifests / "agent-image.json").write_text(
        json.dumps({"digest": "sha256:deadbeef"}),
        encoding="utf-8",
    )

    det = cua.detect_cua_backends(env={}, omni_home=tmp_path)
    assert det["ok"] is True
    noca = det["backends"]["noca"]
    assert noca["available"] is True
    assert noca["controllers_available"] == 3
    assert noca["controllers_total"] == 3
    assert noca["agent_image_digest"] == "sha256:deadbeef"
    assert len(noca["five_controls"]) == 5
    for key in (
        "agent_binary",
        "noca_chromium",
        "openshell_python_sdk",
        "openshell_runtime_dir",
        "cosign_binary",
        "multipass_binary",
        "wsl_binary",
        "sandbox_readiness",
    ):
        assert key in noca
    assert isinstance(noca["sandbox_readiness"], dict)
    assert "controllers" in noca["sandbox_readiness"]

    tr_click = cua.translate_cua_action("noca", "click", x=120, y=48, state_id="obs-7")
    assert tr_click["ok"] is True
    assert tr_click["payload"]["service"] == "computer"
    assert tr_click["payload"]["path"] == "/mouse/click"
    assert tr_click["payload"]["body"]["state_id"] == "obs-7"
    assert tr_click["payload"]["body"]["target"]["point"] == {"space": "capture_px", "x": 120, "y": 48}

    tr_ref = cua.translate_cua_action("noca", "click", element_token="ref-42", state_id="obs-8")
    assert tr_ref["ok"] is True
    assert tr_ref["payload"]["body"]["target"] == {"ref": "ref-42"}

    tr_tree = cua.translate_cua_action("noca", "get_accessibility_tree")
    assert tr_tree["ok"] is True
    assert tr_tree["payload"]["path"] == "/accessibility/snapshot"

    tr_type = cua.translate_cua_action("noca", "type_text", text="hello", state_id="obs-9")
    assert tr_type["ok"] is True
    assert tr_type["payload"]["path"] == "/keyboard/type"

    # Dynamic MCP CUA backend discovery + passthrough translation (zero closed backend lock-in)
    reg_file = tmp_path / "registry.json"
    reg_file.write_text(
        json.dumps({"servers": {"custom-desktop-cua": {"command": "python", "args": ["srv.py"], "description": "Custom desktop CUA"}}}),
        encoding="utf-8",
    )
    det_dyn = cua.detect_cua_backends(env={}, omni_home=tmp_path)
    assert "custom-desktop-cua" in det_dyn["discovered_mcp_backends"]

    tr_dyn = cua.translate_cua_action("mcp:custom-desktop-cua", "click", x=42, y=84, state_id="obs-10")
    assert tr_dyn["ok"] is True
    assert tr_dyn["coordinate_space"] == "dynamic_mcp_backend"
    assert tr_dyn["payload"]["mcp_server"] == "custom-desktop-cua"


def test_peer_bridge_self_first_route(tmp_path: Path) -> None:
    from omni_suite import peer_bridge

    res = peer_bridge.consult_peer("self", "Verify our own architecture directly.", mode="review", omni_home=tmp_path)
    assert res["ok"] is True
    assert res["route"] == "self"
    assert res["self_first"] is True
    assert res["model"] == "self"


def test_five_controls_enforce_all_boundaries(tmp_path: Path) -> None:
    # 1. Separation of Authority: blocks secret literals
    r_sec = cua.evaluate_cua_five_controls(
        "notepad",
        "type_text",
        payload={"text": "api_key=" + "sk-" + "example0123456789abcdef"},
        state_id="s1",
        expected_state_id="s1",
        omni_home=tmp_path,
    )
    assert r_sec["ok"] is False
    assert r_sec["verdict"] == "BLOCK"
    assert "separation_of_authority" in r_sec["blocked_by"]

    # 1b. Non-isolated sandbox blocked
    r_iso = cua.evaluate_cua_five_controls(
        "notepad",
        "screenshot",
        sandbox_isolated=False,
        omni_home=tmp_path,
    )
    assert r_iso["ok"] is False
    assert "separation_of_authority" in r_iso["blocked_by"]

    # 2. Observation-Bound Actions: missing or stale state_id blocked
    r_missing = cua.evaluate_cua_five_controls("editor", "click", omni_home=tmp_path)
    assert r_missing["ok"] is False
    assert "observation_bound_actions" in r_missing["blocked_by"]

    r_stale = cua.evaluate_cua_five_controls(
        "editor",
        "click",
        state_id="old",
        expected_state_id="fresh",
        omni_home=tmp_path,
    )
    assert r_stale["ok"] is False
    assert "observation_bound_actions" in r_stale["blocked_by"]

    # 3. Reconciliation Instead of Replay
    r_timeout = cua.evaluate_cua_five_controls(
        "billing",
        "click",
        state_id="s1",
        expected_state_id="s1",
        previous_attempt_status="timeout",
        reconciled=False,
        omni_home=tmp_path,
    )
    assert r_timeout["ok"] is False
    assert "reconciliation_instead_of_replay" in r_timeout["blocked_by"]

    r_reconciled = cua.evaluate_cua_five_controls(
        "billing",
        "click",
        state_id="s2",
        expected_state_id="s2",
        previous_attempt_status="timeout",
        reconciled=True,
        omni_home=tmp_path,
    )
    assert r_reconciled["ok"] is True

    # 4. Exact-Call Approvals
    r_need_appr = cua.evaluate_cua_five_controls(
        "bank",
        "click",
        payload={"x": 10, "y": 20},
        state_id="s1",
        require_approval=True,
        omni_home=tmp_path,
    )
    assert r_need_appr["ok"] is False
    assert "exact_call_approvals" in r_need_appr["blocked_by"]
    fp = r_need_appr["action_fingerprint"]

    r_bad_fp = cua.evaluate_cua_five_controls(
        "bank",
        "click",
        payload={"x": 10, "y": 20},
        state_id="s1",
        require_approval=True,
        approved_fingerprint="0" * 64,
        omni_home=tmp_path,
    )
    assert r_bad_fp["ok"] is False
    assert "exact_call_approvals" in r_bad_fp["blocked_by"]

    r_good_fp = cua.evaluate_cua_five_controls(
        "bank",
        "click",
        payload={"x": 10, "y": 20},
        state_id="s1",
        require_approval=True,
        approved_fingerprint=fp,
        omni_home=tmp_path,
    )
    assert r_good_fp["ok"] is True

    # 5. Evidence-Gated Completion
    r_no_ev = cua.evaluate_cua_five_controls(
        "editor",
        "screenshot",
        claiming_completion=True,
        omni_home=tmp_path,
    )
    assert r_no_ev["ok"] is False
    assert "evidence_gated_completion" in r_no_ev["blocked_by"]

    r_with_ev = cua.evaluate_cua_five_controls(
        "editor",
        "screenshot",
        claiming_completion=True,
        evidence_refs=["sha256:abc123", "pytest:pass"],
        omni_home=tmp_path,
    )
    assert r_with_ev["ok"] is True
    assert r_with_ev["verdict"] == "ALLOW"


def test_mcp_cua_five_controls_and_deep_radar_verify(tmp_path: Path) -> None:
    with OmniHarnessServer(workspace=str(tmp_path), omni_home=str(tmp_path / "home")) as srv:
        mcp_res = srv.call_tool(
            "omni_surface_wire",
            {
                "action": "cua_five_controls",
                "app_id": "editor",
                "cua_action": "click",
                "state_id": "obs-1",
                "expected_state_id": "obs-1",
            },
        )
    assert mcp_res["ok"] is True
    assert mcp_res["verdict"] == "ALLOW"

    sample = tmp_path / "clean_mod.py"
    sample.write_text('"""Clean module."""\n\ndef add(a: int, b: int) -> int:\n    return a + b\n', encoding="utf-8")
    ver = radar.verify_repository(sample, deep=True)
    assert ver["ok"] is True
    assert ver["verdict"] == "PASS"
    gate_names = {g["gate"] for g in ver["gates"]}
    assert {"purity", "ruff", "ty", "mypy", "bandit", "vulture"} <= gate_names


def test_cua_five_controls_cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setenv("OMNI_HOME", str(tmp_path))
    rc_ok = cua.main(
        [
            "five-controls",
            "--app",
            "editor",
            "--action",
            "click",
            "--state-id",
            "obs-9",
            "--expected-state-id",
            "obs-9",
            "--json",
        ]
    )
    assert rc_ok == 0
    out_ok = json.loads(capsys.readouterr().out)
    assert out_ok["verdict"] == "ALLOW"

    rc_blk = cua.main(["five-controls", "--app", "editor", "--action", "click", "--previous-status", "timeout", "--json"])
    assert rc_blk == 1
    out_blk = json.loads(capsys.readouterr().out)
    assert out_blk["verdict"] == "BLOCK"


def test_hypothesis_fuzz_five_controls_and_url_guards(tmp_path: Path) -> None:
    hypothesis = pytest.importorskip("hypothesis")
    st = hypothesis.strategies

    @hypothesis.given(
        app=st.text(min_size=1, max_size=30),
        action=st.sampled_from(["click", "type_text", "screenshot", "get_accessibility_tree"]),
        state_id=st.text(min_size=0, max_size=24),
        prev=st.sampled_from(["", "ok", "timeout", "ambiguous", "unknown"]),
    )
    @hypothesis.settings(max_examples=40, deadline=None)
    def _fuzz_five_controls(app: str, action: str, state_id: str, prev: str) -> None:
        res = cua.evaluate_cua_five_controls(
            app,
            action,
            state_id=state_id,
            previous_attempt_status=prev or None,
            omni_home=tmp_path,
        )
        assert isinstance(res, dict)
        assert "ok" in res
        if res.get("verdict") == "BLOCK":
            assert res["ok"] is False
            assert len(res["blocked_by"]) >= 1

    _fuzz_five_controls()

    from omni_suite import workspace

    @hypothesis.given(url=st.text(min_size=0, max_size=40))
    @hypothesis.settings(max_examples=40, deadline=None)
    def _fuzz_workspace_url_scheme(url: str) -> None:
        if not url.strip().startswith(("http://", "https://")):
            res = workspace.attach_workspace(url, timeout=1)
            assert res["ok"] is False

    _fuzz_workspace_url_scheme()


def test_radar_scan_detects_plugin_drift_and_reports_cua_stack(tmp_path: Path) -> None:
    plugins_root = tmp_path / "plugins"
    (plugins_root / "sample-plugin" / "skills" / "sample-plugin").mkdir(parents=True)
    (plugins_root / "sample-plugin" / "skills" / "sample-plugin" / "SKILL.md").write_text(
        "---\nname: sample-plugin\ndescription: uncompacted\n---\n",
        encoding="utf-8",
    )
    (plugins_root / "clean-plugin" / "skills" / "clean-hub").mkdir(parents=True)
    (plugins_root / "clean-plugin" / "skills" / "clean-hub" / "SKILL.md").write_text(
        "---\nname: clean-hub\ndescription: \"Short hub.\"\n---\n",
        encoding="utf-8",
    )

    res_drifted = radar.scan_ecosystem(
        omni_home=tmp_path / "home",
        repo_paths=[],
        shim_dirs=[],
        plugins_dir=plugins_root,
    )
    assert res_drifted["ok"] is True
    assert "cua_stack" in res_drifted
    assert "noca_available" in res_drifted["cua_stack"]
    cats = [f["category"] for f in res_drifted["findings"]]
    assert "plugin_skill_drift" in cats

    # Fix sample-plugin into clean -hub and confirm drift disappears
    for p in (plugins_root / "sample-plugin" / "skills" / "sample-plugin").iterdir():
        p.unlink()
    (plugins_root / "sample-plugin" / "skills" / "sample-plugin").rmdir()
    (plugins_root / "sample-plugin" / "skills" / "sample-hub").mkdir(parents=True)
    (plugins_root / "sample-plugin" / "skills" / "sample-hub" / "SKILL.md").write_text(
        "---\nname: sample-hub\ndescription: \"Short hub.\"\n---\n",
        encoding="utf-8",
    )
    res_clean = radar.scan_ecosystem(
        omni_home=tmp_path / "home",
        repo_paths=[],
        shim_dirs=[],
        plugins_dir=plugins_root,
    )
    assert not [f for f in res_clean["findings"] if f["category"] == "plugin_skill_drift"]
