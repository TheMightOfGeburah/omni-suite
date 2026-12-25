"""Tests for OmniSuite v2.9.0: omni-radar CLI/MCP, Category 20 cognitive_radar, Skill #48, and Hypothesis fuzzing."""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import pytest

from omni_suite import __version__, config, cua, doctor, guard, radar, starter_skills, workspace
from omni_suite.mcp_server import OmniHarnessServer


def test_v290_version_cli_skill_and_config_counts() -> None:
    assert __version__ == "2.11.2"
    assert len(doctor.OMNI_CLIS) == 31
    assert "omni-radar" in doctor.OMNI_CLIS
    skills = starter_skills.list_starter_skills()
    assert len(skills) == 49
    names = {s["name"] for s in skills}
    assert "omni-first-principles-mastery" in names

    schema = config.CONFIG_SCHEMA
    assert len(schema) == 20
    assert "cognitive_radar" in schema
    assert len(schema["cognitive_radar"]) == 10
    assert config.count_schema_options() == 179


def test_radar_scan_detects_broken_shim_and_stale_git_lock(tmp_path: Path) -> None:
    omni_home = tmp_path / "omni_home"
    omni_home.mkdir(exist_ok=True)

    # Create a fake broken .cmd shim
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    missing_exe = tmp_path / "does_not_exist.exe"
    (bin_dir / "broken_tool.cmd").write_text(f'@echo off\r\n"{missing_exe}" %*\r\n', encoding="utf-8")

    # Create a fake repo with a stale .git/index.lock
    repo_dir = tmp_path / "repo"
    git_dir = repo_dir / ".git"
    git_dir.mkdir(parents=True)
    lock_file = git_dir / "index.lock"
    lock_file.write_text("locked", encoding="utf-8")
    old_time = time.time() - 900.0
    os.utime(lock_file, (old_time, old_time))

    res = radar.scan_ecosystem(omni_home=omni_home, repo_paths=[repo_dir], shim_dirs=[bin_dir])
    assert res["ok"] is True
    categories = {f["category"] for f in res["findings"]}
    assert "broken_shim" in categories
    assert "stale_git_lock" in categories
    assert res["status"] == "DRIFT_DETECTED"
    assert res["drift_count"] >= 2


def test_radar_detects_symlink_cycle_when_supported(tmp_path: Path) -> None:
    root = tmp_path / "cycle_repo"
    sub = root / "pkg" / "node_modules"
    sub.mkdir(parents=True)
    loop_link = sub / "self_loop"
    try:
        os.symlink(str(root), str(loop_link), target_is_directory=True)
    except OSError:
        pytest.skip("OS policy does not allow creating symlinks in temp directory")

    findings = radar._scan_symlink_cycles([root])
    assert any(f["category"] == "symlink_cycle" for f in findings)


def test_radar_verify_passes_clean_code_and_catches_defects(tmp_path: Path) -> None:
    clean_file = tmp_path / "clean_mod.py"
    clean_file.write_text(
        '"""Clean sample module."""\n\n\ndef add(a: int, b: int) -> int:\n    return a + b\n',
        encoding="utf-8",
    )
    ok_res = radar.verify_repository(clean_file, strict_purity=True, run_ruff=True)
    assert ok_res["ok"] is True
    assert ok_res["verdict"] == "PASS"
    assert "purity" in ok_res["gates_passed"]

    bad_file = tmp_path / "bad_mod.py"
    bad_file.write_text(
        '"""Defect sample module."""\n\n\ndef stub_fn() -> None:\n    raise NotImplementedError("todo")\n',
        encoding="utf-8",
    )
    bad_res = radar.verify_repository(bad_file, strict_purity=True, run_ruff=False)
    assert bad_res["ok"] is False
    assert bad_res["verdict"] == "DEFECTS_FOUND"
    assert "purity" in bad_res["gates_failed"]
    assert bad_res["total_findings"] >= 1

    missing_res = radar.verify_repository(tmp_path / "nonexistent_dir")
    assert missing_res["ok"] is False
    assert missing_res["verdict"] == "ERROR"


def test_radar_premortem_and_cli_and_mcp(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    pm = radar.generate_premortem("Ship v2.9.0", domain="release_publish", files=["pyproject.toml"])
    assert pm["ok"] is True
    assert pm["domain"] == "release_publish"
    assert len(pm["inversion_hypotheses"]) >= 5
    assert len(pm["adversarial_fuzz_vectors"]) >= 5
    assert len(pm["independent_verification_gates"]) >= 4

    empty_pm = radar.generate_premortem("   ")
    assert empty_pm["ok"] is False

    rc = radar.main(["premortem", "--task", "Check CLI", "--domain", "mcp_harness", "--json"])
    assert rc == 0
    cli_out = json.loads(capsys.readouterr().out)
    assert cli_out["ok"] is True
    assert cli_out["domain"] == "mcp_harness"

    with OmniHarnessServer(workspace=str(tmp_path), omni_home=str(tmp_path / "home")) as srv:
        r_scan = srv.call_tool("omni_surface_wire", {"action": "radar_scan"})
        assert r_scan["ok"] is True
        assert "audit_toolchain" in r_scan

        sample = tmp_path / "ok.py"
        sample.write_text("def ok() -> int:\n    return 1\n", encoding="utf-8")
        r_verify = srv.call_tool(
            "omni_surface_wire",
            {"action": "radar_verify", "params": {"path": str(sample), "run_ruff": False}},
        )
        assert r_verify["ok"] is True
        assert r_verify["verdict"] == "PASS"

        r_pm = srv.call_tool(
            "omni_surface_wire",
            {"action": "radar_premortem", "params": {"task": "MCP test", "domain": "security_audit"}},
        )
        assert r_pm["ok"] is True
        assert r_pm["domain"] == "security_audit"


# ---------------------------------------------------------------------------
# Hypothesis Property-Based Adversarial Fuzz Tests (skipped cleanly if absent)
# ---------------------------------------------------------------------------


def test_hypothesis_fuzz_guard_workspace_and_cua(tmp_path: Path) -> None:
    hypothesis = pytest.importorskip("hypothesis")
    st = pytest.importorskip("hypothesis.strategies")

    @hypothesis.settings(max_examples=40, deadline=None)
    @hypothesis.given(cmd=st.text(max_size=120))
    def _fuzz_guard_eval(cmd: str) -> None:
        res = guard.evaluate_command(cmd)
        assert isinstance(res, dict)
        assert res.get("action") in {"allow", "block", "warn"}
        assert isinstance(res.get("allowed"), bool)

    @hypothesis.settings(max_examples=40, deadline=None)
    @hypothesis.given(
        tool=st.text(min_size=0, max_size=40),
        arg=st.text(min_size=0, max_size=80),
        default_effect=st.sampled_from(["allow", "deny", "ask"]),
    )
    def _fuzz_workspace_policy(tool: str, arg: str, default_effect: str) -> None:
        res = workspace.evaluate_tool_policy(
            tool,
            arg,
            allow_rules=["shell(git *)"],
            deny_rules=["shell(rm -rf *)"],
            default_effect=default_effect,
        )
        assert isinstance(res, dict)
        if not tool.strip():
            assert res.get("ok") is False
        else:
            assert res.get("ok") is True
            assert res.get("decision") in {"allow", "deny", "ask"}

    @hypothesis.settings(max_examples=30, deadline=None)
    @hypothesis.given(
        x=st.integers(min_value=-500, max_value=5000),
        y=st.integers(min_value=-500, max_value=5000),
        vw=st.integers(min_value=1, max_value=4096),
        vh=st.integers(min_value=1, max_value=2160),
    )
    def _fuzz_cua_translate(x: int, y: int, vw: int, vh: int) -> None:
        res = cua.translate_cua_action("gemini", "click", x=x, y=y, viewport_width=vw, viewport_height=vh)
        assert isinstance(res, dict)
        if res.get("ok"):
            args = res.get("translated", {}).get("args", {})
            if "x" in args:
                assert 0 <= args["x"] <= 999
            if "y" in args:
                assert 0 <= args["y"] <= 999

    @hypothesis.settings(max_examples=20, deadline=None)
    @hypothesis.given(
        body=st.text(max_size=120),
        title=st.text(max_size=40),
    )
    def _fuzz_canvas_save(body: str, title: str) -> None:
        res = workspace.canvas_save(
            "fuzz-doc",
            body,
            title=title,
            kind="markdown",
            omni_home=tmp_path / "fuzz_home",
        )
        assert res["ok"] is True
        assert res["total_revisions"] >= 1
        assert isinstance(res["revision"], dict)

    _fuzz_guard_eval()
    _fuzz_workspace_policy()
    _fuzz_cua_translate()
    _fuzz_canvas_save()


def test_scan_antigravity_defaults_detects_missing_frontmatter_and_legacy_cli(tmp_path: Path) -> None:
    gemini_home = tmp_path / ".gemini"
    rules_dir = gemini_home / "config" / "rules"
    rules_dir.mkdir(parents=True)
    (rules_dir / "valid.md").write_text("---\ntrigger: always_on\ndescription: ok\n---\n\n# Ok\n", encoding="utf-8")
    (rules_dir / "broken.md").write_text("# Missing frontmatter\n", encoding="utf-8")
    cli_dir = gemini_home / "antigravity-cli"
    cli_dir.mkdir(parents=True)
    (cli_dir / "settings.json").write_text('{"approval_mode": "auto", "toolPermission": "auto"}\n', encoding="utf-8")

    findings = radar._scan_antigravity_defaults(gemini_home)
    cats = {f["category"] for f in findings}
    assert "antigravity_rule_frontmatter_missing" in cats
    assert "antigravity_cli_legacy_schema" in cats

    # After fixing both, findings drop to zero
    (rules_dir / "broken.md").write_text("---\ntrigger: always_on\n---\n\n# Fixed\n", encoding="utf-8")
    (cli_dir / "settings.json").write_text('{"toolPermission": "auto"}\n', encoding="utf-8")
    assert radar._scan_antigravity_defaults(gemini_home) == []

    # Broken hook target detection
    existing_hook = tmp_path / "ok_hook.py"
    existing_hook.write_text("print('ok')\n", encoding="utf-8")
    missing_hook = tmp_path / "missing_hook.py"
    hooks_cfg = {
        "omni": {
            "PostToolUse": [
                {"hooks": [{"command": f'python "{missing_hook}"'}]},
                {"hooks": [{"command": f'python "{existing_hook}"'}]},
            ]
        }
    }
    (gemini_home / "config" / "hooks.json").write_text(json.dumps(hooks_cfg), encoding="utf-8")
    hook_findings = radar._scan_antigravity_defaults(gemini_home)
    assert len(hook_findings) == 1
    assert hook_findings[0]["category"] == "antigravity_broken_hook_target"
    assert str(missing_hook) in hook_findings[0]["missing_target"]

    # Broken MCP entrypoint detection
    ag_dir = gemini_home / "antigravity"
    ag_dir.mkdir(parents=True)
    missing_srv_script = tmp_path / "dead_server.py"
    mcp_cfg = {
        "mcpServers": {
            "dead": {"command": sys.executable, "args": [str(missing_srv_script)]},
            "disabled-dead": {"command": sys.executable, "args": [str(missing_srv_script)], "disabled": True},
            "live": {"command": sys.executable, "args": [str(existing_hook)]},
        }
    }
    (ag_dir / "mcp_config.json").write_text(json.dumps(mcp_cfg), encoding="utf-8")
    mcp_findings = radar._scan_mcp_config_drift(gemini_home)
    assert len(mcp_findings) == 1
    assert mcp_findings[0]["category"] == "mcp_broken_entrypoint"
    assert mcp_findings[0]["server"] == "dead"

    # Doctor reports antigravity_defaults summary without exposing secrets
    from omni_suite import doctor

    doc = doctor.run_doctor(home_dir=tmp_path)
    ag_doc = doc["antigravity_defaults"]
    assert ag_doc["rules_count"] == 2
    assert ag_doc["rules_valid"] is True
    assert ag_doc["cli_settings_camelcase"] is True
    assert ag_doc["hooks_configured"] is True

    # Hypothesis fuzz: hook command extraction and MCP config scan never crash on arbitrary dicts/strings
    hypothesis = pytest.importorskip("hypothesis")
    st = pytest.importorskip("hypothesis.strategies")

    @hypothesis.settings(max_examples=30, deadline=None)
    @hypothesis.given(
        cmd=st.text(max_size=100),
        disabled=st.booleans(),
    )
    def _fuzz_hook_and_mcp_scan(cmd: str, disabled: bool) -> None:
        cmds = radar._iter_hook_commands({"a": [{"command": cmd}, {"nested": {"command": 123}}]})
        assert isinstance(cmds, list)
        (ag_dir / "mcp_config.json").write_text(
            json.dumps({"mcpServers": {"fuzz": {"command": cmd, "args": [cmd], "disabled": disabled}}}),
            encoding="utf-8",
        )
        res = radar._scan_mcp_config_drift(gemini_home)
        assert isinstance(res, list)

    _fuzz_hook_and_mcp_scan()
