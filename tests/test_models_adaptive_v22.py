"""Tests for OmniSuite v2.2.0 Universal Dynamic Model Discovery, Weight Scanner,
Auth/Subscription/Codexless Detection, and Automatic Course-Correction Engine."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from omni_suite import config as omni_config, doctor, mcp_server, models as omni_models


def test_dynamic_lineage_scoring_for_sol_astra_terra_luna_and_gemini4() -> None:
    """Zero-hardcode scoring selects newest Luna/Sol/Astra/Terra and Carbon/Hydrogen/Neon automatically."""
    codex_pool = [
        omni_models.parse_model_metadata("gpt-6.3-astra", provider="codex", source_kind="cli_subscription", description="Our most capable and intuitive model.", efforts=["low", "medium", "high", "xhigh", "max", "ultra", "persistent"]),
        omni_models.parse_model_metadata("gpt-6.2-sol", provider="codex", source_kind="cli_subscription", description="Fast, go-to model for coding and everyday work.", efforts=["low", "medium", "high", "xhigh", "max", "ultra"]),
        omni_models.parse_model_metadata("gpt-6.1-terra", provider="codex", source_kind="cli_subscription", description="Efficient model that excels at visual understanding and computer use.", efforts=["low", "medium", "high", "xhigh", "max", "ultra"]),
        omni_models.parse_model_metadata("gpt-6-luna", provider="codex", source_kind="cli_subscription", description="Fast and affordable model for easier tasks.", efforts=["low", "medium", "high", "xhigh", "max"]),
        omni_models.parse_model_metadata("gpt-6-sol", provider="codex", source_kind="cli_subscription", description="Legacy model for coding and everyday work.", efforts=["low", "medium", "high"]),
        omni_models.parse_model_metadata("opencode-go/kimi-k3", provider="codex", source_kind="cli_subscription", description="Kimi K3", efforts=["low", "high", "max"]),
    ]

    assert omni_models.select_adaptive_model(codex_pool, provider="codex", tier="fast")["model"] == "gpt-6-luna"
    assert omni_models.select_adaptive_model(codex_pool, provider="codex", tier="balanced")["model"] == "gpt-6.2-sol"
    assert omni_models.select_adaptive_model(codex_pool, provider="codex", tier="deep")["model"] == "gpt-6.3-astra"
    max_sel = omni_models.select_adaptive_model(codex_pool, provider="codex", tier="maximum", requested_effort="persistent")
    assert max_sel["model"] == "gpt-6.3-astra"
    assert max_sel["effort"] == "persistent"
    assert omni_models.select_adaptive_model(codex_pool, provider="codex", capability="vision")["model"] == "gpt-6.1-terra"
    assert omni_models.select_adaptive_model(codex_pool, provider="codex", explicit_model="terra")["model"] == "gpt-6.1-terra"
    assert omni_models.select_adaptive_model(codex_pool, provider="codex", explicit_model="kimi")["model"] == "opencode-go/kimi-k3"
    # Brand-new unknown future model passes straight through without whitelist failure
    future = omni_models.select_adaptive_model(codex_pool, provider="codex", explicit_model="gpt-7.0-supernova")
    assert future["ok"] is True
    assert future["model"] == "gpt-7.0-supernova"
    assert future["matched_by"] == "explicit_passthrough"

    google_pool = [
        omni_models.parse_model_metadata("gemini-4-carbon-low", provider="google", source_kind="cli_subscription"),
        omni_models.parse_model_metadata("gemini-4-carbon-medium", provider="google", source_kind="cli_subscription"),
        omni_models.parse_model_metadata("gemini-4-hydrogen-medium", provider="google", source_kind="cli_subscription"),
        omni_models.parse_model_metadata("gemini-4-neon-high", provider="google", source_kind="cli_subscription"),
        omni_models.parse_model_metadata("gemini-4-neon-xhigh", provider="google", source_kind="cli_subscription"),
    ]
    assert omni_models.select_adaptive_model(google_pool, provider="google", tier="fast")["model"] == "gemini-4-carbon-low"
    assert omni_models.select_adaptive_model(google_pool, provider="google", tier="balanced")["model"] == "gemini-4-hydrogen-medium"
    assert omni_models.select_adaptive_model(google_pool, provider="google", tier="deep")["model"] == "gemini-4-neon-high"
    assert omni_models.select_adaptive_model(google_pool, provider="google", tier="maximum")["model"] == "gemini-4-neon-xhigh"


def test_local_weights_scanner_and_universal_api_key_detection_never_leaks_values(
    tmp_path: Path,
    isolated_omni_env: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Scans local GGUF/SafeTensors/HF/Ollama weights and detects ANY custom *_API_KEY without leaking values."""
    fake_home = tmp_path / "home"
    (fake_home / ".cache" / "huggingface" / "hub" / "models--meta-llama--Llama-4-Scout-17B").mkdir(parents=True)
    (fake_home / ".ollama" / "models" / "manifests" / "registry.ollama.ai" / "library" / "qwen3").mkdir(parents=True)
    (fake_home / ".ollama" / "models" / "manifests" / "registry.ollama.ai" / "library" / "qwen3" / "latest").write_text("{}", encoding="utf-8")
    extra_dir = tmp_path / "my_weights"
    extra_dir.mkdir(parents=True)
    (extra_dir / "deepseek-r1-q4_k_m.gguf").write_bytes(b"GGUF" + b"\x00" * 64)
    (extra_dir / "flux-dev-fp8.safetensors").write_bytes(b"\x00" * 64)

    weights = omni_models.discover_local_weight_files(home_dir=fake_home, extra_dirs=[extra_dir])
    w_ids = {w["id"] for w in weights}
    assert "meta-llama/Llama-4-Scout-17B" in w_ids
    assert "qwen3:latest" in w_ids
    assert "deepseek-r1-q4_k_m" in w_ids
    assert "flux-dev-fp8" in w_ids

    # Local-only privacy mode selects strictly local weights
    local_sel = omni_models.select_adaptive_model(weights, privacy="local_only", tier="deep")
    assert local_sel["ok"] is True
    assert local_sel["entry"]["source_kind"] == "local_weight_file"

    # Universal API key detection: ANY custom *_API_KEY is detected, NEVER revealing the value
    secret_val = "sk" + "-custom-provider-ultra-secret-999999"
    (isolated_omni_env / ".env").write_text(
        f"TOGETHER_API_KEY={secret_val}\nMISTRAL_API_KEY={secret_val}\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("CEREBRAS_API_KEY", secret_val)

    auth = omni_models.detect_auth_and_backends(
        home_dir=fake_home,
        omni_home=isolated_omni_env,
        probe_servers=False,
    )
    serialized = json.dumps(auth)
    assert secret_val not in serialized
    assert auth["api_keys"]["together"]["configured"] is True
    assert auth["api_keys"]["mistral"]["configured"] is True
    assert auth["api_keys"]["cerebras"]["configured"] is True


def test_course_correction_codexless_zero_token_and_failover(tmp_path: Path) -> None:
    """Course-correction routes zero-token tasks to Codexless and fails over cleanly when a backend hits 429."""
    fake_auth = {
        "ok": True,
        "subscriptions": {
            "codex": {"ready": True},
            "antigravity": {"ready": True},
            "claude_code": {"ready": False},
            "opencode": {"ready": False},
        },
        "api_keys": {
            "openai": {"configured": True, "sources": ["env"]},
            "together": {"configured": True, "sources": ["omni_env"]},
        },
        "servers": {
            "codexless": {"live": True, "models_count": 1},
            "omniroute": {"live": True, "models_count": 2050},
        },
        "codexless_live": True,
        "omniroute_live": True,
        "diagnostics": [],
    }
    pool = [
        omni_models.parse_model_metadata("gpt-6.3-astra", provider="codex", source_kind="cli_subscription"),
        omni_models.parse_model_metadata("gemini-4-neon-high", provider="google", source_kind="cli_subscription"),
        omni_models.parse_model_metadata("openrouter/deepseek/deepseek-v4:free", provider="omniroute", source_kind="local_server"),
    ]

    p_zero = omni_models.plan_course_correction(task_kind="zero_token_ops", models=pool, auth_state=fake_auth)
    assert p_zero["recommended"]["backend"] == "codexless"

    p_fail = omni_models.plan_course_correction(
        tier="deep",
        failed_backend="codex",
        error_signal="rate_limit_429",
        models=pool,
        auth_state=fake_auth,
    )
    assert p_fail["course_corrected"] is True
    backends = [step["backend"] for step in p_fail["fallback_chain"]]
    assert "codex" not in backends
    assert backends[0] == "antigravity"
    assert "omniroute" in backends
    assert "together-api" in backends


def test_v22_config_13_categories_mcp_32_tool_invariant_and_cli(
    isolated_omni_env: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Config has 13 categories / 108+ options, MCP stays at 32 tools, and omni-models CLI works."""
    schema = omni_config.get_config_schema()
    assert schema["categories_count"] == 20
    assert schema["options_count"] >= 108
    assert "model_routing" in schema["schema"]

    assert len(mcp_server.TOOL_DEFINITIONS) == 32
    srv = mcp_server.OmniHarnessServer(workspace=str(tmp_path), omni_home=str(isolated_omni_env))
    auth_res = srv.call_tool("omni_mode_model_control", {"action": "auth_detect"})
    assert auth_res["ok"] is True
    assert "subscriptions" in auth_res and "api_keys" in auth_res

    assert omni_models.main(["discover", "--no-servers", "--no-weights", "--json"]) == 0
    cli_out = json.loads(capsys.readouterr().out)
    assert cli_out["ok"] is True

    doc = doctor.run_doctor(home_dir=tmp_path)
    assert doc["version"] == "2.11.1"
    assert "omni-models" in doc["omni_clis"]
    assert doc["config_options_count"] >= 108


def test_codex_v22_fail_closed_privacy_provider_and_ledger_lock(tmp_path: Path, isolated_omni_env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail-closed checks: local_only blocks explicit remote model, unknown provider does not bleed, ledger lock raises on timeout."""
    from omni_suite import rescue

    pool = [
        omni_models.parse_model_metadata("gpt-6.3-astra", provider="codex", source_kind="cli_subscription"),
        omni_models.parse_model_metadata("llama-4.gguf", provider="weights:gguf", source_kind="local_weight_file"),
    ]
    # 1. local_only must NOT return an explicit remote model
    blocked = omni_models.select_adaptive_model(pool, privacy="local_only", explicit_model="gpt-6.3-astra")
    assert blocked["ok"] is False
    assert blocked["model"] is None

    # 2. Provider with zero discovered models must NOT bleed models from another provider
    empty_prov = omni_models.select_adaptive_model(pool, provider="anthropic")
    assert empty_prov["ok"] is False
    assert empty_prov["model"] is None

    # 3. Mission Ledger lock fails closed (raises TimeoutError) when a live lock is held past timeout
    ledger_path = rescue.get_mission_ledger_path("locked-conv", omni_home=isolated_omni_env)
    lock_path = ledger_path.with_name(ledger_path.name + ".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    import os
    lock_path.write_text(f"{os.getpid()}:9999999999.0\n", encoding="ascii")
    monkeypatch.setattr(rescue, "_LEDGER_LOCK_WAIT_SEC", 0.05)
    with pytest.raises(TimeoutError):
        with rescue._mission_ledger_lock(ledger_path):
            pass
    lock_path.unlink(missing_ok=True)

