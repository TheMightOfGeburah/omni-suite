"""Regression tests for OmniSuite v2.8.0 Universal Agent Workspace (omni-workspace):
- Granular tool allow/deny policy + multi-dir containment
- Versioned Canvas artifacts (save, syntax check, diff, rollback, list)
- Unified stats, PR review plan, PowerShell/Bash/Zsh completions, verified plugins
- Headless HTTP + Web UI server + remote attach + Bearer token auth
- Category 19 agent_workspace (19 categories / 169 options), 30 CLIs, 47 starter skills, MCP actions & HTTP 403 plugin gate
"""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

from omni_suite import __version__, config, doctor, mcp_server, starter_skills, workspace


def test_v28_surface_counts() -> None:
    assert __version__ == "2.11.1"
    assert len(doctor.OMNI_CLIS) == 31
    assert "omni-workspace" in doctor.OMNI_CLIS
    listed = starter_skills.list_starter_skills()
    names = {s["name"] for s in listed}
    assert len(listed) == 49
    assert "omni-agent-workspace" in names
    assert len(config.CONFIG_SCHEMA) == 20
    assert sum(len(v) for v in config.CONFIG_SCHEMA.values()) == 179


def test_workspace_policy_and_dir_containment(tmp_path: Path) -> None:
    allow = ["shell(git *)", "file_write(src/*)"]
    deny = ["shell(git push --force*)"]

    r1 = workspace.evaluate_tool_policy("shell", "git status", allow_rules=allow, deny_rules=deny)
    assert r1["decision"] == "allow"

    r2 = workspace.evaluate_tool_policy("shell", "git push --force origin main", allow_rules=allow, deny_rules=deny)
    assert r2["decision"] == "deny"

    r3 = workspace.evaluate_tool_policy("shell", "curl https://example.com", allow_rules=allow, deny_rules=deny)
    assert r3["decision"] == "ask"

    ws_a = tmp_path / "ws_a"
    ws_b = tmp_path / "ws_b"
    ws_a.mkdir()
    ws_b.mkdir()
    inside = ws_a / "app.py"
    outside = ws_b / "secret.txt"
    assert workspace.check_dir_access(inside, [ws_a])["allowed"] is True
    assert workspace.check_dir_access(outside, [ws_a])["allowed"] is False


def test_workspace_canvas_stats_pr_completions_and_plugins(tmp_path: Path) -> None:
    oh = tmp_path / "omni_home_v28"
    s1 = workspace.canvas_save("api-spec", "def ok():\n    return 1\n", kind="python", note="init", omni_home=oh)
    assert s1["ok"] is True and s1["revision"]["syntax"]["valid"] is True

    s2 = workspace.canvas_save("api-spec", "def ok():\n    return 2\n", kind="python", note="bump", omni_home=oh)
    assert s2["total_revisions"] == 2

    df = workspace.canvas_diff("api-spec", from_rev=1, to_rev=2, omni_home=oh)
    assert df["ok"] is True and "-    return 1" in df["diff"] and "+    return 2" in df["diff"]

    rb = workspace.canvas_rollback("api-spec", 1, omni_home=oh)
    assert rb["ok"] is True and rb["total_revisions"] == 3

    lst = workspace.canvas_list(omni_home=oh)
    assert lst["count"] == 1

    st = workspace.collect_workspace_stats(omni_home=oh)
    assert st["ok"] is True and st["canvas_count"] == 1 and st["cli_count"] == 31

    pr = workspace.plan_pr_review(42, repo="org/repo", workspace=str(tmp_path))
    assert pr["ok"] is True and pr["worktree_branch"] == "omni-wt/pr-42"

    for sh in ("powershell", "bash", "zsh"):
        comp = workspace.generate_shell_completion(sh)
        assert comp["ok"] is True and "omni-workspace" in comp["script"]

    # Plugin verification + registration
    plug_dir = tmp_path / "good_plugin"
    plug_dir.mkdir()
    (plug_dir / "LICENSE").write_text("MIT License\nPermission is hereby granted, free of charge...", encoding="utf-8")
    (plug_dir / "mod.py").write_text("def hello() -> str:\n    return 'ok'\n", encoding="utf-8")
    reg = workspace.plugin_register("good-plugin", plug_dir, omni_home=oh)
    assert reg["ok"] is True and reg["plugin"]["name"] == "good-plugin"
    assert workspace.plugin_list(omni_home=oh)["count"] == 1


def test_workspace_headless_server_attach_and_mcp_gate(tmp_path: Path) -> None:
    oh = tmp_path / "omni_home_srv_v28"
    srv = workspace.create_workspace_server("127.0.0.1", 0, omni_home=oh, auth_token="test-tok-v28")
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        unauth = workspace.attach_workspace(f"http://127.0.0.1:{port}")
        assert unauth["ok"] is False

        authed = workspace.attach_workspace(f"http://127.0.0.1:{port}", auth_token="test-tok-v28")
        assert authed["ok"] is True and authed["stats"]["version"] == "2.11.1"

        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/",
            headers={"Authorization": "Bearer test-tok-v28"},
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            body = resp.read().decode("utf-8")
            assert "OmniSuite Universal Workspace" in body
    finally:
        srv.shutdown()
        srv.server_close()

    # MCP actions + HTTP 403 gate on workspace_plugin_register
    msrv = mcp_server.OmniHarnessServer(workspace=str(tmp_path), omni_home=str(oh))
    r_stats = msrv.call_tool("omni_surface_wire", {"action": "workspace_stats"})
    assert r_stats["ok"] is True and r_stats["cli_count"] == 31

    r_pol = msrv.call_tool(
        "omni_surface_wire",
        {"action": "workspace_policy_eval", "params": {"tool": "shell", "arg": "git log", "allow_rules": ["shell(git *)"]}},
    )
    assert r_pol["ok"] is True and r_pol["decision"] == "allow"

    httpd = msrv.create_http_server(host="127.0.0.1", port=0, allow_http_elevation=False)
    hport = httpd.server_address[1]
    ht = threading.Thread(target=httpd.serve_forever, daemon=True)
    ht.start()
    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{hport}/api/v1/tools/omni_surface_wire",
            data=json.dumps({"action": "workspace_plugin_register", "name": "x", "path": str(tmp_path)}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            urllib.request.urlopen(req, timeout=5)
            raise AssertionError("Expected HTTP 403 on unauthenticated workspace_plugin_register")
        except urllib.error.HTTPError as err:
            assert err.code == 403
    finally:
        httpd.shutdown()
        httpd.server_close()
