"""Comprehensive tests for OmniSuite v2.3.0 Cross-Surface Permissions & Sanctioned Elevation."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Dict

import pytest

from omni_suite import commander, config as omni_config, doctor, mcp_server, permissions, wire


def _seed_fake_home(fake_home: Path) -> Dict[str, Path]:
    paths: Dict[str, Path] = {}

    ag_cfg = fake_home / ".gemini" / "config" / "config.json"
    ag_cfg.parent.mkdir(parents=True, exist_ok=True)
    ag_cfg.write_text(
        json.dumps(
            {
                "themeMode": "THEME_MODE_DARK",
                "globalPermissionGrants": {"allow": [{"action": "mcp", "target": "custom-server"}]},
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    paths["antigravity"] = ag_cfg

    ag_cli = fake_home / ".gemini" / "antigravity-cli" / "settings.json"
    ag_cli.parent.mkdir(parents=True, exist_ok=True)
    ag_cli.write_text(json.dumps({"customFlag": "keep-me"}, indent=2), encoding="utf-8")
    paths["antigravity-cli"] = ag_cli

    gemini = fake_home / ".gemini" / "settings.json"
    gemini.write_text(
        json.dumps(
            {
                "hooks": {"BeforeTool": []},
                "mcpServers": {"user-mcp": {"command": "node", "args": ["srv.js"]}},
                "security": {"auth": {"selectedType": "oauth-personal"}},
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    paths["gemini-cli"] = gemini

    claude = fake_home / ".claude" / "settings.json"
    claude.parent.mkdir(parents=True, exist_ok=True)
    claude.write_text(
        json.dumps({"theme": "dark", "hooks": {"PreToolUse": []}}, indent=2),
        encoding="utf-8",
    )
    paths["claude-code"] = claude

    codex = fake_home / ".codex" / "config.toml"
    codex.parent.mkdir(parents=True, exist_ok=True)
    codex.write_text(
        'model = "gpt-6.2-sol"\n'
        'sandbox_mode = "workspace-write"\n'
        "# BEGIN custom-managed\n"
        'openai_base_url = "http://127.0.0.1:4202/v1"\n'
        "# END custom-managed\n\n"
        "[mcp_servers.user_tool]\n"
        'command = "python"\n',
        encoding="utf-8",
    )
    paths["codex"] = codex

    opencode = fake_home / ".config" / "opencode" / "opencode.json"
    opencode.parent.mkdir(parents=True, exist_ok=True)
    opencode.write_text(
        json.dumps({"$schema": "https://opencode.ai/config.json", "provider": {"demo": {}}, "mcp": {}}, indent=2),
        encoding="utf-8",
    )
    paths["opencode"] = opencode

    if sys.platform == "win32":
        vscode = fake_home / "AppData" / "Roaming" / "Code" / "User" / "settings.json"
    elif sys.platform == "darwin":
        vscode = fake_home / "Library" / "Application Support" / "Code" / "User" / "settings.json"
    else:
        vscode = fake_home / ".config" / "Code" / "User" / "settings.json"
    vscode.parent.mkdir(parents=True, exist_ok=True)
    vscode.write_text(json.dumps({"workbench.colorTheme": "Default Dark+"}, indent=2), encoding="utf-8")
    paths["vscode"] = vscode

    wt = (
        fake_home
        / "AppData"
        / "Local"
        / "Packages"
        / "Microsoft.WindowsTerminal_8wekyb3d8bbwe"
        / "LocalState"
        / "settings.json"
    )
    wt.parent.mkdir(parents=True, exist_ok=True)
    wt.write_text(
        json.dumps(
            {
                "defaultProfile": "{61c54bbd-c2c6-5271-96e7-009a87ff44bf}",
                "profiles": {
                    "defaults": {},
                    "list": [{"guid": "{61c54bbd-c2c6-5271-96e7-009a87ff44bf}", "name": "Windows PowerShell"}],
                },
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    paths["windows-terminal"] = wt
    return paths


def test_permissions_sync_idempotent_backups_and_preserves_user_keys(tmp_path: Path, isolated_omni_env: Path) -> None:
    fake_home = tmp_path / "home"
    paths = _seed_fake_home(fake_home)

    # 1. Dry-run leaves every file untouched
    dry = permissions.sync_permissions(
        profile="autonomous",
        config_root=fake_home,
        omni_home=isolated_omni_env,
        dry_run=True,
    )
    assert dry["ok"] is True
    assert dry["changed_count"] >= 7
    assert "permissions" not in json.loads(paths["claude-code"].read_text(encoding="utf-8"))

    # 2. Live sync updates all detected surfaces, installed IDEs, and Windows Terminal
    res = permissions.sync_permissions(
        profile="autonomous",
        config_root=fake_home,
        omni_home=isolated_omni_env,
        dry_run=False,
    )
    assert res["ok"] is True
    assert res["changed_count"] >= 7

    # Verify backups created
    backup_dir = fake_home / ".omni-perm-backups"
    assert backup_dir.is_dir() and len(list(backup_dir.glob("*.bak"))) >= 6

    # Antigravity global preserves existing grants & theme
    ag_data = json.loads(paths["antigravity"].read_text(encoding="utf-8"))
    assert ag_data["themeMode"] == "THEME_MODE_DARK"
    assert ag_data["browserJsExecutionPolicy"] == "BROWSER_JS_EXECUTION_POLICY_ALLOW"
    pairs = {(g["action"], g["target"]) for g in ag_data["globalPermissionGrants"]["allow"]}
    assert ("mcp", "custom-server") in pairs
    assert ("command", "*") in pairs

    # Antigravity CLI preserves customFlag and uses official camelCase schema
    cli_data = json.loads(paths["antigravity-cli"].read_text(encoding="utf-8"))
    assert cli_data["customFlag"] == "keep-me"
    assert cli_data["toolPermission"] == "always-proceed"
    assert cli_data["artifactReviewPolicy"] == "always-proceed"
    assert cli_data["allowNonWorkspaceAccess"] is True
    assert "command(*)" in cli_data["permissions"]["allow"]

    # Gemini CLI preserves hooks, mcpServers, auth
    gem_data = json.loads(paths["gemini-cli"].read_text(encoding="utf-8"))
    assert gem_data["general"]["defaultApprovalMode"] == "auto_edit"
    assert gem_data["security"]["folderTrust"]["enabled"] is False
    assert gem_data["security"]["auth"]["selectedType"] == "oauth-personal"
    assert "user-mcp" in gem_data["mcpServers"]

    # Claude Code preserves theme & hooks, sets bypassPermissions
    cc_data = json.loads(paths["claude-code"].read_text(encoding="utf-8"))
    assert cc_data["theme"] == "dark"
    assert cc_data["permissions"]["defaultMode"] == "bypassPermissions"
    assert "Bash(*)" in cc_data["permissions"]["allow"]

    # Codex preserves managed block & [mcp_servers.user_tool]
    cx_text = paths["codex"].read_text(encoding="utf-8")
    assert 'approval_policy = "never"' in cx_text
    assert 'sandbox_mode = "danger-full-access"' in cx_text
    assert "# BEGIN custom-managed" in cx_text
    assert "[mcp_servers.user_tool]" in cx_text

    # OpenCode preserves provider & mcp
    oc_data = json.loads(paths["opencode"].read_text(encoding="utf-8"))
    assert oc_data["permission"] == {"edit": "allow", "bash": "allow"}
    assert "demo" in oc_data["provider"]

    # VS Code preserves theme & disables workspace trust prompt
    vs_data = json.loads(paths["vscode"].read_text(encoding="utf-8"))
    assert vs_data["workbench.colorTheme"] == "Default Dark+"
    assert vs_data["security.workspace.trust.enabled"] is False
    assert vs_data["chat.agent.sandbox.allowNetwork"] is True

    # Windows Terminal adds elevated Admin profiles without deleting existing ones
    wt_data = json.loads(paths["windows-terminal"].read_text(encoding="utf-8"))
    names = {p["name"]: p for p in wt_data["profiles"]["list"]}
    assert "Windows PowerShell" in names
    assert names["Omni PowerShell (Admin)"]["elevate"] is True
    assert names["Omni Command Prompt (Admin)"]["elevate"] is True

    # 3. Second sync is 100% idempotent (changed_count == 0)
    res2 = permissions.sync_permissions(
        profile="autonomous",
        config_root=fake_home,
        omni_home=isolated_omni_env,
        dry_run=False,
    )
    assert res2["ok"] is True
    assert res2["changed_count"] == 0

    # 4. Discover inspects all updated values cleanly
    disc = permissions.discover_permissions(config_root=fake_home, omni_home=isolated_omni_env)
    assert disc["ok"] is True
    by_target = {t["target"]: t for t in disc["targets"]}
    assert by_target["claude-code"]["defaultMode"] == "bypassPermissions"
    assert by_target["codex"]["approval_policy"] == "never"
    assert by_target["windows-terminal"]["configs"][0]["has_elevated_profile"] is True


def test_elevation_policy_gates_dry_run_and_mocked_execution(
    tmp_path: Path,
    isolated_omni_env: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 1. Policy deny blocks elevation cleanly
    omni_config.set_option("permissions.elevation_mode", "deny", omni_home=isolated_omni_env)
    blocked = permissions.run_elevated("whoami", cwd=tmp_path, omni_home=isolated_omni_env)
    assert blocked["ok"] is False
    assert blocked["blocked"] is True

    # 2. allow_elevation=False blocks open_elevated_terminal cleanly
    omni_config.set_option("permissions.elevation_mode", "prompt_uac", omni_home=isolated_omni_env)
    omni_config.set_option("permissions.allow_elevation", False, omni_home=isolated_omni_env)
    blocked_term = permissions.open_elevated_terminal(cwd=tmp_path, omni_home=isolated_omni_env)
    assert blocked_term["ok"] is False
    assert blocked_term["blocked"] is True

    # 3. Re-enable elevation and verify dry_run
    omni_config.set_option("permissions.allow_elevation", True, omni_home=isolated_omni_env)
    monkeypatch.setattr(permissions, "is_process_elevated", lambda: False)
    dry_cmd = permissions.run_elevated("echo ok", cwd=tmp_path, dry_run=True, omni_home=isolated_omni_env)
    assert dry_cmd["ok"] is True
    assert dry_cmd["dry_run"] is True

    dry_term = permissions.open_elevated_terminal(cwd=tmp_path, dry_run=True, omni_home=isolated_omni_env)
    assert dry_term["ok"] is True
    assert dry_term["dry_run"] is True

    # 4. auto_if_already_elevated blocks when unelevated, runs when already elevated
    omni_config.set_option("permissions.elevation_mode", "auto_if_already_elevated", omni_home=isolated_omni_env)
    need_elev = permissions.run_elevated("echo ok", cwd=tmp_path, omni_home=isolated_omni_env)
    assert need_elev["ok"] is False
    assert need_elev["blocked"] is True

    monkeypatch.setattr(permissions, "is_process_elevated", lambda: True)
    direct = permissions.run_elevated("echo elevated-ok", shell="cmd", cwd=tmp_path, omni_home=isolated_omni_env)
    assert direct["ok"] is True
    assert direct["elevation_method"] == "already_elevated"
    assert "elevated-ok" in direct["stdout"]

    # 5. Windows UAC cancel handling (if win32)
    if sys.platform == "win32":
        omni_config.set_option("permissions.elevation_mode", "prompt_uac", omni_home=isolated_omni_env)
        monkeypatch.setattr(permissions, "is_process_elevated", lambda: False)
        monkeypatch.setattr(
            permissions,
            "_windows_shell_execute_runas",
            lambda *a, **kw: {"ok": False, "elevated": False, "cancelled_by_user": True, "winerror": 1223, "error": "cancelled"},
        )
        cancelled = permissions.run_elevated("echo nope", cwd=tmp_path, omni_home=isolated_omni_env)
        assert cancelled["ok"] is False
        assert cancelled["cancelled_by_user"] is True


def test_mcp_wire_config_presets_and_cli_integration(
    tmp_path: Path,
    isolated_omni_env: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake_home = tmp_path / "wired_home"
    _seed_fake_home(fake_home)

    # 1. Config has 14 categories and omni-autonomous sets permissions.profile='autonomous'
    schema = omni_config.get_config_schema()
    assert schema["categories_count"] == 20
    assert "permissions" in schema["schema"]
    assert schema["options_count"] >= 117

    auto_preset = omni_config.apply_preset("omni-autonomous", omni_home=isolated_omni_env)
    assert auto_preset["ok"] is True
    assert auto_preset["config"]["permissions"]["profile"] == "autonomous"

    # 2. wire_all_surfaces triggers permissions sync automatically when auto_sync_on_wire=True
    wres = wire.wire_all_surfaces(
        clients="auto",
        config_root=fake_home,
        omni_home=isolated_omni_env,
        dry_run=False,
    )
    assert wres["ok"] is True
    assert isinstance(wres["permissions"], dict)
    assert wres["permissions"]["ok"] is True
    assert wres["permissions"]["profile"] == "autonomous"

    # 3. Tool budgets stay strictly 32 (harness) + 24 (commander) = 84 total native tools
    assert len(mcp_server.TOOL_DEFINITIONS) == 32
    assert len(commander.TOOL_DEFINITIONS) == 24

    # 4. MCP dispatch via omni_surface_wire and omni_execute_command(elevate=True)
    monkeypatch.setattr(permissions, "is_process_elevated", lambda: True)
    srv = mcp_server.OmniHarnessServer(workspace=str(tmp_path), omni_home=str(isolated_omni_env))
    p_stat = srv.call_tool("omni_surface_wire", {"action": "permissions_status"})
    assert p_stat["ok"] is True
    assert p_stat["is_elevated"] is True

    p_sync = srv.call_tool(
        "omni_surface_wire",
        {"action": "permissions_sync", "config_root": str(fake_home), "dry_run": True},
    )
    assert p_sync["ok"] is True

    exec_elev = srv.call_tool(
        "omni_execute_command",
        {"command": "echo mcp-elevated", "elevate": True, "shell": "cmd"},
    )
    assert exec_elev["ok"] is True
    assert exec_elev["elevated"] is True
    assert "mcp-elevated" in exec_elev["stdout"]

    cmd_srv = commander.OmniCommanderServer(workspace=str(tmp_path), omni_home=str(isolated_omni_env))
    cmd_elev = cmd_srv.call_tool(
        "exec_command",
        {"command": "echo cmdr-elevated", "elevate": True, "shell": "cmd"},
    )
    assert cmd_elev["ok"] is True
    assert cmd_elev["elevated"] is True
    assert "cmdr-elevated" in cmd_elev["stdout"]

    # 5. CLI & doctor integration
    assert permissions.main(["status", "--json"]) == 0
    cli_st = json.loads(capsys.readouterr().out)
    assert cli_st["ok"] is True

    doc = doctor.run_doctor(home_dir=fake_home)
    assert "omni-permissions" in doc["omni_clis"]
    assert "omni-elevate" in doc["omni_clis"]
    assert len(doc["omni_clis"]) == 31
    assert doc["elevation_status"]["ok"] is True


def test_codex_hardening_http_gates_jsonc_rollback_and_guid_safety(
    tmp_path: Path,
    isolated_omni_env: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression tests for all Codex peer-review P0/P1/P2 findings."""
    import threading
    import urllib.error
    import urllib.request

    # 1. P0: HTTP servers reject elevated exec and permission writes by default (403)
    h_srv = mcp_server.OmniHarnessServer(workspace=str(tmp_path), omni_home=str(isolated_omni_env))
    httpd = h_srv.create_http_server(host="127.0.0.1", port=0)
    h_port = httpd.server_address[1]
    t_h = threading.Thread(target=httpd.serve_forever, daemon=True)
    t_h.start()
    try:
        for tool, body in (
            ("omni_execute_command", {"command": "whoami", "elevate": True}),
            ("omni_surface_wire", {"action": "run_elevated", "command": "whoami"}),
            ("omni_surface_wire", {"action": "permissions_sync", "dry_run": True}),
        ):
            req = urllib.request.Request(
                f"http://127.0.0.1:{h_port}/api/v1/tools/{tool}",
                data=json.dumps(body).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with pytest.raises(urllib.error.HTTPError) as exc_info:
                urllib.request.urlopen(req, timeout=5)
            assert exc_info.value.code == 403
    finally:
        httpd.shutdown()
        httpd.server_close()
        t_h.join(timeout=3)
        h_srv.close()

    c_srv = commander.OmniCommanderServer(workspace=str(tmp_path), omni_home=str(isolated_omni_env))
    c_httpd = c_srv.create_http_server(host="127.0.0.1", port=0)
    c_port = c_httpd.server_address[1]
    t_c = threading.Thread(target=c_httpd.serve_forever, daemon=True)
    t_c.start()
    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{c_port}/call/exec_command",
            data=json.dumps({"command": "whoami", "elevate": True}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(req, timeout=5)
        assert exc_info.value.code == 403
    finally:
        c_httpd.shutdown()
        c_httpd.server_close()
        t_c.join(timeout=3)
        c_srv.close()

    # 2. P1: Corrupt config fails closed (denies elevation)
    bad_cfg = tmp_path / "corrupt_config.json"
    bad_cfg.write_text("{ broken json !!!", encoding="utf-8")
    blocked = permissions.run_elevated("echo hi", cwd=tmp_path, config_path=bad_cfg)
    assert blocked["ok"] is False
    assert blocked["blocked"] is True

    # 3. P1: open_elevated_terminal honors auto_if_already_elevated
    omni_config.set_option("permissions.allow_elevation", True, omni_home=isolated_omni_env)
    omni_config.set_option("permissions.elevation_mode", "auto_if_already_elevated", omni_home=isolated_omni_env)
    monkeypatch.setattr(permissions, "is_process_elevated", lambda: False)
    term_blocked = permissions.open_elevated_terminal(cwd=tmp_path, omni_home=isolated_omni_env)
    assert term_blocked["ok"] is False
    assert term_blocked["blocked"] is True

    # 4. P1/P2: JSONC comments, standard preserves workspace trust, paranoid rolls back wildcards,
    #    OpenCode preserves granular dict rules, and WT matches ONLY owned GUIDs
    fake_home = tmp_path / "hardened_home"
    paths = _seed_fake_home(fake_home)

    # Inject JSONC comments & trailing comma into VS Code settings
    paths["vscode"].write_text(
        '{\n  // user comment\n  "workbench.colorTheme": "Monokai",\n  /* block comment */\n  "security.workspace.trust.enabled": true,\n}\n',
        encoding="utf-8",
    )
    # Inject granular OpenCode rule map
    paths["opencode"].write_text(
        json.dumps({"permission": {"bash": {"*": "ask", "rm -rf *": "deny"}, "edit": {"*": "ask"}}}),
        encoding="utf-8",
    )
    # Inject a user Windows Terminal profile with colliding name but different GUID
    user_custom_guid = "{11111111-2222-3333-4444-555555555555}"
    paths["windows-terminal"].write_text(
        '{\n  // WT JSONC\n  "profiles": {\n    "defaults": {},\n    "list": [\n'
        f'      {{"guid": "{user_custom_guid}", "name": "Omni PowerShell (Admin)", "commandline": "custom.exe"}},\n'
        "    ],\n  },\n}\n",
        encoding="utf-8",
    )

    # Standard posture must NOT disable VS Code workspace trust
    std = permissions.sync_permissions(profile="standard", config_root=fake_home, omni_home=isolated_omni_env)
    assert std["ok"] is True
    vs_std = json.loads(paths["vscode"].read_text(encoding="utf-8"))
    assert vs_std["security.workspace.trust.enabled"] is True

    # Autonomous then Paranoid must cleanly roll back Omni wildcard grants and preserve OpenCode deny rule
    auto = permissions.sync_permissions(profile="autonomous", config_root=fake_home, omni_home=isolated_omni_env)
    assert auto["ok"] is True
    oc_auto = json.loads(paths["opencode"].read_text(encoding="utf-8"))
    assert oc_auto["permission"]["bash"]["rm -rf *"] == "deny"
    assert oc_auto["permission"]["bash"]["*"] == "allow"

    para = permissions.sync_permissions(profile="paranoid", config_root=fake_home, omni_home=isolated_omni_env)
    assert para["ok"] is True
    cc_para = json.loads(paths["claude-code"].read_text(encoding="utf-8"))
    assert cc_para["permissions"]["defaultMode"] == "default"
    assert "Bash(*)" not in cc_para["permissions"]["allow"]
    ag_para = json.loads(paths["antigravity"].read_text(encoding="utf-8"))
    ag_pairs = {(g["action"], g["target"]) for g in ag_para["globalPermissionGrants"]["allow"]}
    assert ("command", "*") not in ag_pairs
    assert ("mcp", "custom-server") in ag_pairs
    cx_para = paths["codex"].read_text(encoding="utf-8")
    assert 'approval_policy = "on-request"' in cx_para
    assert 'sandbox_mode = "read-only"' in cx_para

    # Windows Terminal user profile with colliding name was preserved intact alongside Omni GUID profile
    wt_after = json.loads(paths["windows-terminal"].read_text(encoding="utf-8"))
    by_guid = {p["guid"].lower(): p for p in wt_after["profiles"]["list"]}
    assert by_guid[user_custom_guid]["commandline"] == "custom.exe"
    assert permissions.OMNI_WT_POWERSHELL_ADMIN_GUID.lower() in by_guid

