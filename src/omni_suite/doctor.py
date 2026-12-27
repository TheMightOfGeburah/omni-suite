"""Cross-platform environment diagnostics and actionable setup advisor (``omni-doctor``)."""

from __future__ import annotations

import argparse
import importlib
import importlib.util
import json
import platform
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from . import __version__, configure_utf8_stdio, get_omni_home, mcp_profiles, token_telemetry
from .collaboration import detect_peers, list_providers

DIAGNOSTIC_RUNTIMES: Tuple[str, ...] = (
    "node",
    "bun",
    "uv",
    "pnpm",
    "git",
    "gh",
    "rg",
    "fd",
    "jq",
    "fzf",
    "sqlite3",
    "docker",
    "cosign",
    "multipass",
    "noca",
    "noca-agent",
)

OMNI_CLIS: Tuple[str, ...] = (
    "omni-setup",
    "omni-doctor",
    "omni-mcp-profile",
    "omni-gateway",
    "omni-run",
    "omni-tokens",
    "omni-harness",
    "omni-senses",
    "omni-commander",
    "omni-bridge",
    "omni-collab",
    "omni-skills",
    "omni-guard",
    "omni-catalog",
    "omni-handoff",
    "omni-prompt",
    "omni-parity",
    "omni-auto",
    "omni-wire",
    "omni-config",
    "omni-models",
    "omni-permissions",
    "omni-elevate",
    "omni-lineage",
    "omni-forge",
    "omni-bots",
    "omni-cua",
    "omni-schema",
    "omni-workspace",
    "omni-radar",
    "omni-gui",
)

OPTIONAL_EXTRA_SPECS: Tuple[Tuple[str, str], ...] = (
    ("PySide6", "PySide6"),
    ("Pillow", "PIL"),
    ("psutil", "psutil"),
    ("numpy", "numpy"),
    ("playwright", "playwright"),
)


def _count_starter_skills() -> int:
    try:
        from . import starter_skills

        items = starter_skills.list_starter_skills()
        if isinstance(items, dict):
            if "skills" in items and isinstance(items["skills"], list):
                return len(items["skills"])
            if "count" in items:
                return int(items["count"])
        if isinstance(items, list):
            return len(items)
    except Exception:
        return 0
    return 0


def _count_interchange_formats() -> int:
    try:
        from . import interchange

        fmts = getattr(interchange, "INTERCHANGE_FORMATS", None)
        if isinstance(fmts, (list, tuple, set)) and len(fmts) > 0:
            return len(fmts)
    except Exception:
        pass
    return 5


def _count_config_options() -> int:
    try:
        from . import config as omni_config

        return int(omni_config.count_schema_options())
    except Exception:
        return 0


def _count_config_presets() -> int:
    try:
        from . import config as omni_config

        return len(omni_config.CONFIG_PRESETS)
    except Exception:
        return 0


def _inspect_auto_handoff_status(omni_home: Path) -> Dict[str, Any]:
    try:
        from . import config as omni_config

        loaded = omni_config.load_config(omni_home=omni_home, apply_env=True, include_sources=True)
        ah = loaded["config"].get("auto_handoff", {})
        return {
            "enabled": bool(ah.get("enabled", True)),
            "mode": str(ah.get("mode", "auto_spawn")),
            "warn_tokens": int(ah.get("warn_tokens", 150_000)),
            "handoff_tokens": int(ah.get("handoff_tokens", 180_000)),
            "hard_tokens": int(ah.get("hard_tokens", 195_000)),
            "preset": str(loaded.get("preset", "omni-default")),
            "config_path": loaded.get("config_path"),
            "config_exists": bool(loaded.get("file_exists", False)),
        }
    except Exception as exc:
        return {"enabled": False, "mode": "unavailable", "error": str(exc)}


def _count_guard_rules() -> int:
    try:
        from . import guard

        rules = guard.load_rules()
        if isinstance(rules, list):
            return len(rules)
        if isinstance(rules, dict) and isinstance(rules.get("rules"), list):
            return len(rules["rules"])
    except Exception:
        return 0
    return 0


def _count_lifecycle_hook_events() -> int:
    try:
        from . import guard

        events = getattr(guard, "LIFECYCLE_EVENTS", None)
        if isinstance(events, (list, tuple, set)):
            return len(events)
    except Exception:
        return 0
    return 0


def _count_hook_clients() -> int:
    try:
        from . import guard

        clients = getattr(guard, "SUPPORTED_HOOK_CLIENTS", None)
        if isinstance(clients, (list, tuple, set)) and len(clients) > 0:
            return len(clients)
    except Exception:
        pass
    return 5


def _count_risk_tiers() -> int:
    try:
        from . import guard

        for attr in ("RISK_TIERS", "SECURITY_RISK_TIERS", "SHELL_RISK_TIERS"):
            tiers = getattr(guard, attr, None)
            if isinstance(tiers, (list, tuple, set, dict)) and len(tiers) > 0:
                return len(tiers)
    except Exception:
        pass
    return 4


def _inspect_surface_wiring_and_watchdog(
    home_dir: Optional[Union[str, Path]] = None,
) -> Tuple[int, bool]:
    try:
        from . import wire
    except ImportError:
        return 0, False
    except Exception:
        return 0, False

    surfaces_count = 0
    watchdog_ready = False
    try:
        discover_fn = getattr(wire, "discover_surfaces", None)
        if callable(discover_fn):
            try:
                res = discover_fn(config_root=home_dir)
            except TypeError:
                res = discover_fn()
            if isinstance(res, dict):
                if isinstance(res.get("total_surfaces"), int):
                    surfaces_count = int(res["total_surfaces"])
                elif isinstance(res.get("surfaces"), (list, dict)):
                    surfaces_count = len(res["surfaces"])
                elif isinstance(res.get("installed_count"), int):
                    surfaces_count = int(res["installed_count"])
            elif isinstance(res, list):
                surfaces_count = len(res)
    except Exception:
        surfaces_count = 0

    try:
        inspect_fn = getattr(wire, "inspect_context_and_swarm_health", None)
        if callable(inspect_fn):
            try:
                kwargs: Dict[str, Any] = {"max_files": 50}
                if home_dir is not None:
                    kwargs["brain_dir"] = Path(home_dir).expanduser() / ".gemini" / "antigravity" / "brain"
                wd_res = inspect_fn(**kwargs)
            except TypeError:
                wd_res = inspect_fn()
            if isinstance(wd_res, dict):
                watchdog_ready = bool(wd_res.get("ok", True))
            else:
                watchdog_ready = True
    except Exception:
        watchdog_ready = False

    return surfaces_count, watchdog_ready


def _inspect_automation_and_acp() -> Tuple[int, bool]:
    try:
        from . import automation
    except ImportError:
        return 0, False
    except Exception:
        return 0, False

    acp_count = 0
    engine_ready = False
    try:
        discover_fn = getattr(automation, "discover_acp_agents", None)
        if callable(discover_fn):
            res = discover_fn()
            if isinstance(res, dict):
                if isinstance(res.get("agents"), (list, dict)):
                    acp_count = len(res["agents"])
                elif isinstance(res.get("count"), int):
                    acp_count = int(res["count"])
                elif isinstance(res.get("available_count"), int):
                    acp_count = int(res["available_count"])
            elif isinstance(res, list):
                acp_count = len(res)
    except Exception:
        acp_count = 0

    try:
        list_fn = getattr(automation, "automation_list", None)
        if callable(list_fn):
            auto_res = list_fn()
            if isinstance(auto_res, dict):
                engine_ready = bool(auto_res.get("ok", True))
            else:
                engine_ready = True
        else:
            engine_ready = True
    except Exception:
        engine_ready = False

    return acp_count, engine_ready


def _count_catalog_entries() -> int:
    try:
        from . import catalog

        data = catalog.list_catalog()
        if isinstance(data, list):
            return len(data)
        if isinstance(data, dict):
            for key in ("entries", "items", "catalog"):
                if isinstance(data.get(key), list):
                    return len(data[key])
            if "count" in data:
                return int(data["count"])
    except Exception:
        return 0
    return 0


def _count_module_tools(module_name: str, fallback: int = 0) -> int:
    try:
        mod = importlib.import_module(f".{module_name}", package=__package__)
        defs = getattr(mod, "TOOL_DEFINITIONS", None)
        if isinstance(defs, (list, tuple, dict)):
            return len(defs)
    except Exception:
        return fallback
    return fallback


def _count_prompt_patterns() -> int:
    try:
        from . import prompts_and_recursion

        fn = getattr(prompts_and_recursion, "list_prompt_patterns", None)
        if callable(fn):
            res = fn()
            if isinstance(res, dict):
                if "count" in res and res["count"] is not None:
                    return int(res["count"])
                if isinstance(res.get("patterns"), list):
                    return len(res["patterns"])
        patterns = getattr(prompts_and_recursion, "OMNI_PROMPT_PATTERNS", None)
        if isinstance(patterns, (list, tuple)):
            return len(patterns)
    except Exception:
        return 0
    return 0


def _count_improvement_library_lessons() -> int:
    try:
        from . import prompts_and_recursion

        fn = getattr(prompts_and_recursion, "query_improvement_library", None)
        if callable(fn):
            res = fn(query="", limit=1000)
            if isinstance(res, dict):
                for key in ("total_lessons", "total_matches", "count"):
                    if key in res and res[key] is not None:
                        return int(res[key])
                for key in ("lessons", "results"):
                    if isinstance(res.get(key), list):
                        return len(res[key])
    except Exception:
        return 0
    return 0


def _detect_optional_extras() -> Dict[str, bool]:
    extras: Dict[str, bool] = {}
    for display_name, import_name in OPTIONAL_EXTRA_SPECS:
        try:
            extras[display_name] = importlib.util.find_spec(import_name) is not None
        except Exception:
            extras[display_name] = False
    return extras


def _build_auto_compact_summary() -> Dict[str, Any]:
    """Return non-secret auto-compact override summary via lazy handoff import."""
    env_var = "AGY_CLI_AUTO_COMPACT_OVERRIDE"
    try:
        from . import handoff

        res = handoff.configure_auto_compact()
        if isinstance(res, dict):
            parsed = res.get("parsed")
            safe_parsed: Optional[Dict[str, Any]] = None
            if isinstance(parsed, dict):
                safe_parsed = {
                    "normalized": parsed.get("normalized"),
                    "tokens": parsed.get("tokens"),
                    "percent_of_window": parsed.get("percent_of_window"),
                    "context_window": parsed.get("context_window"),
                }
            summary: Dict[str, Any] = {
                "ok": bool(res.get("ok", True)),
                "env_var": str(res.get("env_var") or env_var),
                "active_value": res.get("active_value"),
                "source": str(res.get("source") or "unset"),
                "parsed": safe_parsed,
            }
            if res.get("preset") is not None:
                summary["preset"] = str(res["preset"])
            if res.get("claude_pct") is not None:
                summary["claude_pct"] = res["claude_pct"]
            if isinstance(res.get("presets_available"), (list, tuple)):
                summary["presets_available"] = list(res["presets_available"])
            return summary
    except Exception:
        pass
    return {
        "ok": False,
        "env_var": env_var,
        "active_value": None,
        "source": "unavailable",
        "parsed": None,
    }


def _build_providers_summary() -> Dict[str, Any]:
    """Return strictly boolean/count provider readiness summary (never raw secrets)."""
    prov = list_providers()
    providers_map = prov.get("providers", {})
    return {
        "total_providers": int(prov.get("provider_count", len(providers_map))),
        "configured_count": int(prov.get("configured_count", 0)),
        "active_provider": prov.get("active_provider"),
        "configured_providers": list(prov.get("configured_providers", [])),
        "env_file_exists": bool(prov.get("env_file_exists", False)),
        "providers": {
            pname: {
                "configured": bool(pinfo.get("configured", False)),
                "key_configured": bool(pinfo.get("key_configured", False)),
                "dialect": str(pinfo.get("dialect", "openai")),
            }
            for pname, pinfo in providers_map.items()
        },
    }


def _inspect_antigravity_defaults_summary(home_dir: Optional[Union[str, Path]] = None) -> Dict[str, Any]:
    """Return a non-secret summary of Antigravity rules, camelCase CLI settings, and hooks."""
    base = (Path(home_dir).expanduser() if home_dir is not None else Path.home()) / ".gemini"
    rules_dir = base / "config" / "rules"
    rules_count = 0
    invalid_rules = 0
    if rules_dir.is_dir():
        try:
            for rf in sorted(rules_dir.glob("*.md")):
                rules_count += 1
                head = rf.read_text(encoding="utf-8", errors="replace").lstrip("\ufeff")[:300]
                if not head.startswith("---\n") or "trigger:" not in head:
                    invalid_rules += 1
        except OSError:
            pass
    cli_settings = base / "antigravity-cli" / "settings.json"
    cli_camelcase = True
    cli_configured = cli_settings.is_file()
    if cli_configured:
        try:
            raw = json.loads(cli_settings.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                legacy = {"approval_mode", "auto_approve_safe_tools", "allow_non_workspace_access", "max_auto_steps"}
                cli_camelcase = not any(k in raw for k in legacy)
        except Exception:
            cli_camelcase = False
    hooks_configured = (base / "config" / "hooks.json").is_file()
    return {
        "rules_count": rules_count,
        "rules_valid": invalid_rules == 0,
        "invalid_rules_count": invalid_rules,
        "cli_settings_exists": cli_configured,
        "cli_settings_camelcase": cli_camelcase,
        "hooks_configured": hooks_configured,
    }


def run_doctor(
    home_dir: Optional[Union[str, Path]] = None,
    *,
    probe_mcps: bool = False,
    probe_timeout: float = 10.0,
    config_path: Optional[Union[str, Path]] = None,
    include_telemetry: bool = False,
    trace_path: Optional[Union[str, Path]] = None,
    telemetry_window_hours: int = 24,
) -> Dict[str, Any]:
    """Collect cross-platform diagnostics without reading or returning any credentials."""
    omni_home = get_omni_home()
    runtimes = {
        name: {"available": bool(shutil.which(name)), "path": shutil.which(name) or ""}
        for name in DIAGNOSTIC_RUNTIMES
    }
    omni_entrypoints = {
        name: {"available": bool(shutil.which(name)), "path": shutil.which(name) or ""}
        for name in OMNI_CLIS
    }
    peer_clis = detect_peers()
    client_audit = mcp_profiles.cross_client_mcp_audit(home_dir=home_dir)
    profile_status = mcp_profiles.get_profile_status(config_path=config_path)
    telemetry = token_telemetry.get_summary(recent_limit=5, include_mcp_profile=False)
    starter_skills_count = _count_starter_skills()
    interchange_formats_count = _count_interchange_formats()
    guard_rules_count = _count_guard_rules()
    hook_clients_count = _count_hook_clients()
    lifecycle_hook_events_count = _count_lifecycle_hook_events()
    risk_tiers_count = _count_risk_tiers()
    catalog_entries_count = _count_catalog_entries()
    acp_agents_count, automation_engine_ready = _inspect_automation_and_acp()
    surfaces_discovered_count, watchdog_ready = _inspect_surface_wiring_and_watchdog(home_dir=home_dir)
    prompt_patterns_count = _count_prompt_patterns()
    improvement_library_lessons = _count_improvement_library_lessons()
    harness_tools_count = _count_module_tools("mcp_server")
    senses_tools_count = _count_module_tools("senses_mcp")
    commander_tools_count = _count_module_tools("commander")
    bridge_tools_count = _count_module_tools("peer_bridge")
    gateway_tools_count = 5
    total_native_mcp_tools = (
        harness_tools_count
        + senses_tools_count
        + commander_tools_count
        + bridge_tools_count
        + gateway_tools_count
    )
    optional_extras = _detect_optional_extras()
    providers_summary = _build_providers_summary()
    auto_compact_override = _build_auto_compact_summary()
    antigravity_defaults = _inspect_antigravity_defaults_summary(home_dir=home_dir)
    repo_parity: Dict[str, Any] = {"ok": True, "skipped": True}
    try:
        from . import radar as omni_radar

        orch_dir = (Path(home_dir).expanduser() if home_dir else Path.home()) / "Documents" / "OmniOrchestrator"
        pub_dir = Path(__file__).resolve().parents[2]
        if orch_dir.is_dir() and pub_dir.is_dir():
            rp = omni_radar.check_omni_repo_parity(orch_dir, pub_dir)
            repo_parity = {
                "ok": bool(rp.get("ok")),
                "drift_count": int(rp.get("drift_count", 0)),
                "checks": rp.get("checks") or {},
            }
    except Exception as exc:
        repo_parity = {"ok": False, "error": str(exc)}
    try:
        from . import permissions as omni_permissions

        elevation_status = omni_permissions.inspect_elevation_status(config_path=config_path, omni_home=omni_home)
    except Exception as exc:
        elevation_status = {"ok": False, "error": str(exc)}

    mcp_probe: Optional[Dict[str, Any]] = None
    if probe_mcps:
        mcp_probe = mcp_profiles.probe_mcp_fleet(
            enabled_only=True,
            timeout_s=float(probe_timeout),
            config_path=config_path,
        )

    tips: List[str] = []
    if not omni_home.exists():
        tips.append("Initialize Omni Suite directories and registry: omni-setup --profile core-coding --install-gateway")
    if client_audit["detected_clients"] == 0:
        tips.append("No AI agent client configs detected yet; pass --config or install an MCP client, then re-run omni-setup.")
    if profile_status.get("total_count", 0) > 10 and not profile_status.get("compact_gateway", False):
        tips.append(
            "Consider switching to compact 5-tool gateway mode to cut MCP schema overhead: "
            "omni-mcp-profile apply core-coding --compact"
        )
    if mcp_probe is not None and mcp_probe.get("failed_count", 0) > 0:
        tips.append(
            f"{mcp_probe['failed_count']} MCP server(s) failed live stdio probe; "
            "run 'omni-mcp-profile probe --json' for per-server details."
        )
    if not runtimes["uv"]["available"]:
        tips.append("Optional: install 'uv' for fast isolated Python virtual environments.")
    if not runtimes["rg"]["available"]:
        tips.append("Optional: install ripgrep ('rg') for faster workspace code search.")
    if not tips:
        tips.append("Environment looks healthy! Run 'omni-tokens bench' to verify token compression performance.")

    report: Dict[str, Any] = {
        "ok": True,
        "version": __version__,
        "system": {
            "platform": sys.platform,
            "os": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
            "python_version": platform.python_version(),
            "python_executable": sys.executable,
        },
        "omni_home": {
            "path": str(omni_home),
            "exists": omni_home.exists(),
            "registry_exists": (omni_home / "registry.json").is_file(),
        },
        "runtimes": runtimes,
        "available_runtimes": sorted(k for k, v in runtimes.items() if v["available"]),
        "omni_clis": omni_entrypoints,
        "peer_clis": peer_clis,
        "detected_ai_clients": client_audit,
        "mcp_profile": {
            "active_profile": profile_status.get("active_profile"),
            "config_path": profile_status.get("config_path"),
            "config_exists": profile_status.get("config_exists"),
            "enabled_count": profile_status.get("enabled_count", 0),
            "total_count": profile_status.get("total_count", 0),
            "compact_gateway": profile_status.get("compact_gateway", False),
            "estimated_tokens": profile_status.get("estimated_tokens", 0),
        },
        "telemetry": {
            "total_events": telemetry["total_events"],
            "total_saved_tokens": telemetry["total_saved_tokens"],
            "overall_savings_pct": telemetry["overall_savings_pct"],
            "db_path": telemetry["db_path"],
        },
        "starter_skills_count": starter_skills_count,
        "interchange_formats_count": interchange_formats_count,
        "guard_rules_count": guard_rules_count,
        "hook_clients_count": hook_clients_count,
        "lifecycle_hook_events_count": lifecycle_hook_events_count,
        "risk_tiers_count": risk_tiers_count,
        "catalog_entries_count": catalog_entries_count,
        "acp_agents_count": acp_agents_count,
        "automation_engine_ready": automation_engine_ready,
        "surfaces_discovered_count": surfaces_discovered_count,
        "watchdog_ready": watchdog_ready,
        "config_options_count": _count_config_options(),
        "config_presets_count": _count_config_presets(),
        "auto_handoff_status": _inspect_auto_handoff_status(omni_home),
        "prompt_patterns_count": prompt_patterns_count,
        "improvement_library_lessons": improvement_library_lessons,
        "harness_tools_count": harness_tools_count,
        "senses_tools_count": senses_tools_count,
        "commander_tools_count": commander_tools_count,
        "bridge_tools_count": bridge_tools_count,
        "gateway_tools_count": gateway_tools_count,
        "total_native_mcp_tools": total_native_mcp_tools,
        "optional_extras": optional_extras,
        "providers_summary": providers_summary,
        "auto_compact_override": auto_compact_override,
        "antigravity_defaults": antigravity_defaults,
        "repo_parity": repo_parity,
        "elevation_status": elevation_status,
        "recommendations": tips,
    }
    if mcp_probe is not None:
        report["mcp_probe"] = mcp_probe
    if include_telemetry:
        report["otel_telemetry"] = token_telemetry.summarize_trace_jsonl(
            trace_path=trace_path,
            window_hours=int(telemetry_window_hours),
        )
    return report


def main(argv: Optional[Sequence[str]] = None) -> int:
    configure_utf8_stdio()
    parser = argparse.ArgumentParser(prog="omni-doctor", description="Omni Suite cross-platform environment diagnostics")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    parser.add_argument("--home", default=None, help="Optional home directory override for client detection")
    parser.add_argument("--config", default=None, help="Optional explicit MCP JSON config path")
    parser.add_argument(
        "--probe-mcps",
        action="store_true",
        help="Live-probe enabled stdio MCP servers via JSON-RPC initialize + tools/list",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=10.0,
        help="Per-server timeout in seconds when --probe-mcps is enabled (default: 10)",
    )
    parser.add_argument(
        "--telemetry",
        action="store_true",
        help="Include OpenTelemetry JSONL trace latency & slow-hook (>2,000 ms) diagnostics",
    )
    parser.add_argument(
        "--trace-path",
        default=None,
        help="Optional explicit OTel JSONL trace file path for --telemetry",
    )
    parser.add_argument(
        "--window-hours",
        type=int,
        default=24,
        help="Lookback window in hours for --telemetry (default: 24)",
    )
    args = parser.parse_args(argv)

    report = run_doctor(
        home_dir=args.home,
        probe_mcps=bool(args.probe_mcps),
        probe_timeout=float(args.timeout),
        config_path=args.config,
        include_telemetry=bool(args.telemetry),
        trace_path=args.trace_path,
        telemetry_window_hours=int(args.window_hours),
    )
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        sys_info = report["system"]
        print(f"Omni Suite v{report['version']} | {sys_info['os']} ({sys_info['machine']}) | Python {sys_info['python_version']}")
        print(f"OMNI_HOME: {report['omni_home']['path']} (exists={report['omni_home']['exists']})")
        print(f"Runtimes: {', '.join(report['available_runtimes']) or 'none'}")
        ai_clients = [k for k, v in report["detected_ai_clients"]["clients"].items() if v["detected"]]
        print(f"Detected AI client configs: {', '.join(ai_clients) or 'none'}")
        prof = report["mcp_profile"]
        print(
            f"MCP Profile: {prof['active_profile']} | "
            f"Servers: {prof['enabled_count']}/{prof['total_count']} | "
            f"Compact gateway: {prof['compact_gateway']} | Est. tokens: ~{prof['estimated_tokens']}"
        )
        if "mcp_probe" in report:
            pr = report["mcp_probe"]
            print(
                f"MCP Live Probe: {pr['healthy_count']}/{pr['probed_count']} healthy "
                f"({pr['failed_count']} failed, {pr['skipped_count']} skipped) | "
                f"Live tools: {pr['total_tools']} (~{pr['total_estimated_tokens']} tokens)"
            )
        tel = report["telemetry"]
        print(
            f"Telemetry: {tel['total_events']} events | "
            f"Saved {tel['total_saved_tokens']} tokens ({tel['overall_savings_pct']}%)"
        )
        ps = report["providers_summary"]
        print(
            f"Ecosystem: {report['starter_skills_count']} starter skills | "
            f"{report['guard_rules_count']} guard rules ({report['hook_clients_count']} hook clients, "
            f"{report['lifecycle_hook_events_count']} hook events, "
            f"{report['risk_tiers_count']} risk tiers) | "
            f"{report['catalog_entries_count']} catalog entries | "
            f"Surfaces: {report['surfaces_discovered_count']} (watchdog_ready={report['watchdog_ready']}) | "
            f"ACP agents: {report['acp_agents_count']} (auto_ready={report['automation_engine_ready']}) | "
            f"{report['prompt_patterns_count']} prompt patterns | "
            f"{report['interchange_formats_count']} interchange formats | "
            f"{report['improvement_library_lessons']} library lessons | "
            f"Providers: {ps['configured_count']}/{ps['total_providers']} configured "
            f"(active={ps['active_provider']})"
        )
        print(
            f"Native MCP Tools: {report['total_native_mcp_tools']} total "
            f"(gateway={report['gateway_tools_count']}, harness={report['harness_tools_count']}, "
            f"commander={report['commander_tools_count']}, senses={report['senses_tools_count']}, "
            f"bridge={report['bridge_tools_count']})"
        )
        ac = report.get("auto_compact_override", {})
        ac_val = ac.get("active_value") or "unset"
        print(
            f"Auto-Compact Override ({ac.get('env_var', 'AGY_CLI_AUTO_COMPACT_OVERRIDE')}): "
            f"{ac_val} (source={ac.get('source', 'unset')})"
        )
        ag = report.get("antigravity_defaults", {})
        print(
            f"Antigravity Defaults: rules={ag.get('rules_count', 0)} (valid={ag.get('rules_valid', True)}) | "
            f"cli_camelcase={ag.get('cli_settings_camelcase', True)} | hooks={ag.get('hooks_configured', False)}"
        )
        extras_avail = [k for k, v in report["optional_extras"].items() if v]
        print(f"Optional extras installed: {', '.join(extras_avail) or 'none (pure stdlib mode)'}")
        print("Tips:")
        for tip in report["recommendations"]:
            print(f"  - {tip}")

    return 0


__all__ = ["DIAGNOSTIC_RUNTIMES", "OMNI_CLIS", "run_doctor", "main"]

if __name__ == "__main__":
    raise SystemExit(main())
