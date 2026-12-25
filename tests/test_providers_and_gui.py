"""Tests for 10-provider API key routing, $OMNI_HOME/.env key management,
omni-setup skills/hooks flags, omni-doctor v1.9.0 fields, and optional PySide6 omni-gui.
"""

from __future__ import annotations

import builtins
import io
import json
import sys
from pathlib import Path

import pytest

from omni_suite import collaboration, doctor, gui, setup_wizard

EXPECTED_PROVIDERS = (
    "router",
    "openai",
    "gemini",
    "anthropic",
    "openrouter",
    "opencode",
    "deepseek",
    "groq",
    "xai",
    "ollama",
)

ALL_PROVIDER_ENV_VARS = (
    "OMNI_ROUTER_BASE_URL",
    "OMNI_ROUTER_API_KEY",
    "OPENAI_API_KEY",
    "OPENAI_BASE_URL",
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "GEMINI_BASE_URL",
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_BASE_URL",
    "OPENROUTER_API_KEY",
    "OPENROUTER_BASE_URL",
    "OPENCODE_API_KEY",
    "ZEN_API_KEY",
    "OPENCODE_BASE_URL",
    "DEEPSEEK_API_KEY",
    "DEEPSEEK_BASE_URL",
    "GROQ_API_KEY",
    "GROQ_BASE_URL",
    "XAI_API_KEY",
    "XAI_BASE_URL",
    "OLLAMA_API_KEY",
    "OLLAMA_BASE_URL",
    "OMNI_ENV_FILE",
)


def _clear_provider_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in ALL_PROVIDER_ENV_VARS:
        monkeypatch.delenv(key, raising=False)


def test_ten_provider_presets_and_dotenv_key_masking_zero_leakage(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _clear_provider_env(monkeypatch)
    assert collaboration.PROVIDER_PRIORITY == EXPECTED_PROVIDERS
    assert len(collaboration.PROVIDER_PRESETS) == 10
    for pname in EXPECTED_PROVIDERS:
        preset = collaboration.PROVIDER_PRESETS[pname]
        for field in (
            "env_key",
            "alt_env_keys",
            "base_url_env",
            "default_base_url",
            "default_model",
            "dialect",
            "requires_key",
        ):
            assert field in preset

    # Masking helper checks (never reveals raw secret)
    assert collaboration.mask_secret(None) == "(unset)"
    assert collaboration.mask_secret("") == "(unset)"
    assert collaboration.mask_secret("shortval") == "***"
    dummy_secret = "DUMMY_TEST_PROVIDER_SECRET_998877"
    masked = collaboration.mask_secret(dummy_secret)
    assert masked == "DUMM...8877"
    assert dummy_secret not in masked

    # Set / list / unset against isolated $OMNI_HOME/.env
    env_file = tmp_path / "omni_home" / ".env"
    set_res = collaboration.set_local_key("GEMINI_API_KEY", dummy_secret, env_path=env_file)
    assert set_res["ok"] is True
    assert set_res["masked"] == masked
    assert dummy_secret not in json.dumps(set_res)
    assert env_file.is_file()

    # Invalid env name rejected
    with pytest.raises(ValueError):
        collaboration.set_local_key("bad-lower-key", "DUMMY_VALUE", env_path=env_file)

    # list_local_keys & list_providers NEVER leak raw secrets
    listed_keys = collaboration.list_local_keys(env_path=env_file)
    assert listed_keys["count"] == 1
    assert listed_keys["keys"][0]["name"] == "GEMINI_API_KEY"
    assert listed_keys["keys"][0]["masked"] == masked
    assert dummy_secret not in json.dumps(listed_keys)

    providers_view = collaboration.list_providers(env_path=env_file)
    assert providers_view["ok"] is True
    assert providers_view["provider_count"] == 10
    assert providers_view["configured_count"] == 1
    assert providers_view["active_provider"] == "gemini"
    assert providers_view["providers"]["gemini"]["key_source"] == "dotenv"
    assert dummy_secret not in json.dumps(providers_view)

    # Process env always overrides .env and higher-priority openai wins auto-routing
    proc_secret = "DUMMY_OPENAI_PROCESS_OVERRIDE_1122"
    monkeypatch.setenv("OPENAI_API_KEY", proc_secret)
    overridden = collaboration.list_providers(env_path=env_file)
    assert overridden["active_provider"] == "openai"
    assert overridden["providers"]["openai"]["key_source"] == "env"
    assert proc_secret not in json.dumps(overridden)
    assert dummy_secret not in json.dumps(overridden)

    # CLI keys set (--stdin), list, providers, unset — ZERO raw secret leakage
    cli_secret = "DUMMY_ANTHROPIC_STDIN_TOKEN_5566"
    monkeypatch.setattr(sys, "stdin", io.StringIO(cli_secret + "\n"))
    assert (
        collaboration.main(
            ["keys", "set", "--name", "ANTHROPIC_API_KEY", "--stdin", "--env-file", str(env_file), "--json"]
        )
        == 0
    )
    set_cli_out = capsys.readouterr().out
    assert cli_secret not in set_cli_out
    assert json.loads(set_cli_out)["configured"] is True

    assert collaboration.main(["providers", "--env-file", str(env_file), "--json"]) == 0
    prov_cli_out = capsys.readouterr().out
    assert cli_secret not in prov_cli_out
    assert dummy_secret not in prov_cli_out
    assert proc_secret not in prov_cli_out
    assert json.loads(prov_cli_out)["provider_count"] == 10

    assert (
        collaboration.main(
            ["keys", "unset", "--name", "ANTHROPIC_API_KEY", "--env-file", str(env_file), "--json"]
        )
        == 0
    )
    unset_cli_out = json.loads(capsys.readouterr().out)
    assert unset_cli_out["removed"] is True
    assert unset_cli_out["masked"] == "(unset)"


@pytest.mark.parametrize(
    ("provider", "expected_dialect", "endpoint_fragment", "auth_header"),
    [
        ("openai", "openai", "api.openai.com/v1/chat/completions", "Authorization"),
        ("gemini", "openai", "generativelanguage.googleapis.com/v1beta/openai/chat/completions", "Authorization"),
        ("anthropic", "anthropic", "api.anthropic.com/v1/messages", "x-api-key"),
        ("ollama", "openai", "127.0.0.1:11434/v1/chat/completions", None),
        ("router", "openai", "router.example.com/v1/chat/completions", "Authorization"),
    ],
)
def test_collab_chat_dry_run_across_providers(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    provider: str,
    expected_dialect: str,
    endpoint_fragment: str,
    auth_header: str | None,
) -> None:
    _clear_provider_env(monkeypatch)
    env_file = tmp_path / "chat_test.env"

    dummy_val = f"DUMMY_SECRET_FOR_{provider.upper()}_123456"
    monkeypatch.setenv("OMNI_ROUTER_BASE_URL", "https://router.example.com/v1")
    monkeypatch.setenv("OMNI_ROUTER_API_KEY", dummy_val)
    monkeypatch.setenv("OPENAI_API_KEY", dummy_val)
    monkeypatch.setenv("GEMINI_API_KEY", dummy_val)
    monkeypatch.setenv("ANTHROPIC_API_KEY", dummy_val)

    rc = collaboration.main(
        [
            "chat",
            "--provider",
            provider,
            "--system",
            "Be concise.",
            "--dry-run",
            "--env-file",
            str(env_file),
            "--json",
            "Hello from test",
        ]
    )
    assert rc == 0
    raw = capsys.readouterr().out
    assert dummy_val not in raw

    data = json.loads(raw)
    assert data["ok"] is True
    assert data["dry_run"] is True
    assert data["provider"] == provider
    assert data["dialect"] == expected_dialect
    assert endpoint_fragment in data["endpoint"]
    if auth_header is not None:
        assert auth_header in data["headers"]
    if expected_dialect == "anthropic":
        assert data["headers"]["anthropic-version"] == "2023-06-01"
        assert data["payload"]["system"] == "Be concise."


def test_setup_install_skills_and_hooks_dry_run_and_apply_isolated(
    tmp_path: Path, isolated_omni_env: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_home = tmp_path / "setup_v12_home"
    claude_cfg = fake_home / ".claude" / "settings.json"
    claude_cfg.parent.mkdir(parents=True, exist_ok=True)
    claude_cfg.write_text(json.dumps({"theme": "dark"}, indent=2), encoding="utf-8")

    # Dry-run with --install-skills and --install-hooks writes nothing
    rc = setup_wizard.main(
        [
            "--clients",
            "claude-code",
            "--profile",
            "core-coding",
            "--install-skills",
            "--install-hooks",
            "--dry-run",
            "--config-root",
            str(fake_home),
            "--json",
        ]
    )
    assert rc == 0
    dry_out = json.loads(capsys.readouterr().out)
    assert dry_out["ok"] is True
    assert dry_out["dry_run"] is True
    assert dry_out["skills_install"]["ok"] is True
    assert dry_out["skills_install"]["dry_run"] is True
    assert dry_out["hooks_install"]["ok"] is True
    assert dry_out["hooks_install"]["dry_run"] is True
    assert not (isolated_omni_env / "skills").exists()
    assert json.loads(claude_cfg.read_text(encoding="utf-8")) == {"theme": "dark"}

    # Live isolated apply writes starter skills and hooks into fake_home/isolated_omni_env
    applied = setup_wizard.run_setup(
        clients="claude-code",
        profile="core-coding",
        dry_run=False,
        install_skills=True,
        install_hooks=True,
        config_root=fake_home,
        omni_home=isolated_omni_env,
    )
    assert applied["ok"] is True
    assert applied["skills_install"]["ok"] is True
    assert applied["hooks_install"]["ok"] is True
    assert (isolated_omni_env / "skills" / "omni-gateway-workflow" / "SKILL.md").is_file()
    updated_claude = json.loads(claude_cfg.read_text(encoding="utf-8"))
    assert "hooks" in updated_claude
    assert "PreToolUse" in updated_claude["hooks"]


def test_doctor_v12_fields_and_zero_secret_leakage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _clear_provider_env(monkeypatch)
    dummy_secret = "DUMMY_DOCTOR_GEMINI_SECRET_445566"
    monkeypatch.setenv("GEMINI_API_KEY", dummy_secret)
    fake_home = tmp_path / "doctor_v12_home"
    fake_home.mkdir()

    rc = doctor.main(["--home", str(fake_home), "--json"])
    assert rc == 0
    raw = capsys.readouterr().out
    assert dummy_secret not in raw

    report = json.loads(raw)
    assert report["ok"] is True
    assert report["version"] == "2.11.1"
    assert report["starter_skills_count"] == 49
    assert report["interchange_formats_count"] == 5
    assert report["guard_rules_count"] == 6
    assert report["hook_clients_count"] == 5
    assert report["lifecycle_hook_events_count"] == 6
    assert report["risk_tiers_count"] == 4
    assert report["catalog_entries_count"] == 46
    assert report["acp_agents_count"] == 8
    assert report["automation_engine_ready"] is True
    assert report["surfaces_discovered_count"] == 9
    assert report["watchdog_ready"] is True
    assert report["prompt_patterns_count"] == 12
    assert report["harness_tools_count"] == 32
    assert report["senses_tools_count"] == 19
    assert report["commander_tools_count"] == 24
    assert report["bridge_tools_count"] == 4
    assert report["gateway_tools_count"] == 5
    assert report["total_native_mcp_tools"] == 84
    assert len(report["omni_clis"]) == 31
    for cli_name in (
        "omni-senses",
        "omni-commander",
        "omni-bridge",
        "omni-skills",
        "omni-guard",
        "omni-catalog",
        "omni-handoff",
        "omni-prompt",
        "omni-parity",
        "omni-auto",
        "omni-wire",
        "omni-gui",
    ):
        assert cli_name in report["omni_clis"]

    ps = report["providers_summary"]
    assert ps["total_providers"] == 10
    assert ps["configured_count"] >= 1
    assert ps["active_provider"] == "gemini"
    assert ps["providers"]["gemini"]["configured"] is True
    assert ps["providers"]["gemini"]["key_configured"] is True


def test_gui_missing_pyside6_exits_cleanly_with_hint(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    real_import = builtins.__import__

    def fake_import(name: str, *args, **kwargs):
        if name == "PySide6" or name.startswith("PySide6."):
            raise ImportError("Simulated missing PySide6")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    rc = gui.main(["--smoke-test"])
    assert rc == 1
    captured = capsys.readouterr()
    combined = captured.out + captured.err
    assert "omni-suite[gui]" in combined


def test_gui_pyside6_offscreen_smoke_test(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    pytest.importorskip("PySide6")
    _clear_provider_env(monkeypatch)
    dummy_secret = "DUMMY_GUI_SMOKE_SECRET_778899"
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("GEMINI_API_KEY", dummy_secret)

    env_file = tmp_path / "gui_smoke.env"
    rc = gui.main(["--smoke-test", "--env-file", str(env_file)])
    assert rc == 0
    raw = capsys.readouterr().out
    assert dummy_secret not in raw

    summary = json.loads(raw)
    assert summary["ok"] is True
    assert summary["version"] == "2.11.1"
    assert summary["tabs"] == 7
    assert summary["tab_titles"][5] == "6. Skills (48), Catalog, Parity, Auto, Wire & Guard"
    assert summary["providers_total"] == 10
    assert summary["starter_skills_count"] == 49
    assert summary["interchange_formats_count"] == 5
    assert summary["guard_rules_count"] == 6
    assert summary["hook_clients_count"] == 5
    assert summary["lifecycle_hook_events_count"] == 6
    assert summary["risk_tiers_count"] == 4
    assert summary["catalog_entries_count"] == 46
    assert summary["prompt_patterns_count"] == 12
    assert summary["harness_tools_count"] == 32
    assert summary["senses_tools_count"] == 19
    assert summary["commander_tools_count"] == 24
    assert summary["bridge_tools_count"] == 4
    assert summary["errors"] == []


def test_gui_compress_preview_all_modes_and_sensory_none_region(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("PySide6")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from omni_suite import sensory

    # Verify sensory.SensoryEngine.vision_capture handles None width/height cleanly
    eng = sensory.SensoryEngine(omni_home=tmp_path / "omni_home")
    cap = eng.vision_capture(region={"x": None, "y": None, "width": None, "height": None})
    assert isinstance(cap, dict)

    # Verify OmniSuiteControlCenter._on_compress_preview runs cleanly across all 4 modes
    app = QApplication.instance() or QApplication(["omni-gui"])
    _ = app
    win = gui.create_control_center(env_path=str(tmp_path / "gui_compress.env"))
    try:
        win.comp_input.setPlainText(
            "def add(a: int, b: int) -> int:\n"
            "    # trivial addition helper\n"
            "    return a + b\n"
        )
        for idx in range(win.comp_mode_combo.count()):
            win.comp_mode_combo.setCurrentIndex(idx)
            win._on_compress_preview()
            assert win.comp_output.toPlainText().strip()
            assert "Mode=" in win.comp_stats_lbl.text()
    finally:
        win.close()
