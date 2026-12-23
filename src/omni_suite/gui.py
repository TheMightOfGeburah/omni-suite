"""Optional cross-platform dark-themed PySide6 GUI Control Center (``omni-gui``).

PySide6 is strictly optional (``pip install "omni-suite[gui]"``).
Importing this module never crashes when PySide6 is absent; running ``main()``
without PySide6 prints installation guidance and exits with code 1.
"""

from __future__ import annotations

import argparse
import importlib
import inspect
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from . import __version__, collaboration, configure_utf8_stdio, mcp_profiles, token_reducer, token_telemetry

PYSIDE6_INSTALL_HINT = 'Install optional GUI support with: pip install "omni-suite[gui]"'

TAB_TITLES = (
    "1. MCP Profiles & Gateway",
    "2. BM25 Tool Finder & Live Prober",
    "3. Token Telemetry & Compressor",
    "4. Providers, Keys & Peer Bridge",
    "5. Computer Use, LCU & Senses",
    "6. Skills (48), Catalog, Parity, Auto, Wire & Guard",
    "7. Omni Options & Auto-Handoff",
)

DARK_STYLESHEET = """
QMainWindow, QWidget {
    background-color: #0f141c;
    color: #e6edf3;
    font-family: "Segoe UI", "Inter", "SF Pro Text", sans-serif;
    font-size: 13px;
}
QTabWidget::pane {
    border: 1px solid #263244;
    background-color: #131a24;
    border-radius: 6px;
}
QTabBar::tab {
    background-color: #161f2c;
    color: #9fb0c3;
    padding: 8px 12px;
    margin-right: 3px;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    border: 1px solid #243041;
}
QTabBar::tab:selected {
    background-color: #1f2b3d;
    color: #ffffff;
    border-bottom-color: #1f2b3d;
    font-weight: 600;
}
QGroupBox {
    border: 1px solid #263244;
    border-radius: 6px;
    margin-top: 10px;
    padding: 10px 8px 8px 8px;
    font-weight: 600;
    color: #7cc4fa;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 6px;
}
QPushButton {
    background-color: #213248;
    color: #e6edf3;
    border: 1px solid #355070;
    border-radius: 5px;
    padding: 6px 12px;
    font-weight: 500;
}
QPushButton:hover {
    background-color: #2b4260;
}
QPushButton:pressed {
    background-color: #192638;
}
QLineEdit, QTextEdit, QPlainTextEdit, QComboBox {
    background-color: #0d1219;
    color: #e6edf3;
    border: 1px solid #2b3a4e;
    border-radius: 4px;
    padding: 5px 8px;
}
QTableWidget {
    background-color: #0d1219;
    alternate-background-color: #121a24;
    color: #e6edf3;
    gridline-color: #202c3d;
    border: 1px solid #263244;
    border-radius: 4px;
}
QHeaderView::section {
    background-color: #182230;
    color: #b7c7d9;
    padding: 5px 8px;
    border: none;
    border-bottom: 1px solid #2a394d;
    font-weight: 600;
}
QLabel#HeaderTitle {
    font-size: 16px;
    font-weight: 700;
    color: #f0f6fc;
}
QLabel#HeaderSub {
    font-size: 12px;
    color: #8b9db2;
}
"""

SAMPLE_DOM_HTML = (
    "<html><head><title>Omni Demo</title><script>console.log('noise')</script></head>"
    "<body><main><h1>Control Panel</h1>"
    "<a href='https://example.com'>Docs</a>"
    "<button id='run-btn'>Run Check</button>"
    "<input name='query' placeholder='Search tools' />"
    "</main></body></html>"
)


# ---------------------------------------------------------------------------
# Safe lazy helpers (never fail hard when sibling modules or optional deps
# are absent; never echo raw secrets).
# ---------------------------------------------------------------------------

def _safe_count_module_tools(module_name: str, fallback: int = 0) -> int:
    try:
        mod = importlib.import_module(f".{module_name}", package=__package__)
        defs = getattr(mod, "TOOL_DEFINITIONS", None)
        if isinstance(defs, (list, tuple, dict)):
            return len(defs)
    except Exception:
        return fallback
    return fallback


def _safe_list_starter_skills(
    query: str = "",
    category: Optional[str] = None,
) -> List[Dict[str, Any]]:
    try:
        from . import starter_skills

        cat_norm = (category or "").strip().lower()
        if cat_norm == "all":
            cat_norm = ""

        data: Any
        if query.strip():
            data = starter_skills.search_starter_skills(query.strip(), limit=50)
            items = data.get("skills", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
        else:
            fn = starter_skills.list_starter_skills
            sig = inspect.signature(fn)
            if cat_norm and "category" in sig.parameters:
                data = fn(category=cat_norm)
            else:
                data = fn()
            if isinstance(data, list):
                items = data
            elif isinstance(data, dict) and isinstance(data.get("skills"), list):
                items = data["skills"]
            else:
                items = []

        cleaned = [x for x in items if isinstance(x, dict)]
        if cat_norm:
            # Filter if category field is present on items
            with_cat = [x for x in cleaned if str(x.get("category", "")).strip().lower() == cat_norm]
            if with_cat or any("category" in x for x in cleaned):
                return with_cat
        return cleaned
    except Exception:
        return []


def _safe_verify_starter_skills() -> Dict[str, Any]:
    try:
        from . import starter_skills

        res = starter_skills.verify_skills_dir()
        if isinstance(res, dict):
            return res
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": False, "error": "starter_skills unavailable"}


def _safe_install_starter_skills(*, pack: str = "full", dry_run: bool = True) -> Dict[str, Any]:
    try:
        from . import starter_skills

        fn = starter_skills.install_starter_skills
        sig = inspect.signature(fn)
        kwargs: Dict[str, Any] = {"dry_run": dry_run}
        if "pack" in sig.parameters:
            kwargs["pack"] = pack
        res = fn(**kwargs)
        if isinstance(res, dict):
            return res
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": False, "error": "starter_skills unavailable"}


def _safe_load_guard_rules() -> List[Dict[str, Any]]:
    try:
        from . import guard

        rules = guard.load_rules()
        if isinstance(rules, list):
            return [r for r in rules if isinstance(r, dict)]
        if isinstance(rules, dict) and isinstance(rules.get("rules"), list):
            return [r for r in rules["rules"] if isinstance(r, dict)]
    except Exception:
        return []
    return []


def _safe_eval_guard_command(command: str) -> Dict[str, Any]:
    try:
        from . import guard

        res = guard.evaluate_command(command)
        if isinstance(res, dict):
            return res
    except Exception as exc:
        return {"allowed": True, "action": "unavailable", "matches": [], "error": str(exc)}
    return {"allowed": True, "action": "unavailable", "matches": []}


def _safe_install_guard_hooks(*, dry_run: bool = True) -> Dict[str, Any]:
    try:
        from . import guard

        res = guard.install_guard_hooks(clients=("auto",), dry_run=dry_run)
        if isinstance(res, dict):
            return res
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": False, "error": "guard unavailable"}


def _safe_list_catalog(query: str = "", category: Optional[str] = None) -> List[Dict[str, Any]]:
    try:
        from . import catalog

        cat_arg = None if not category or category.strip().lower() == "all" else category.strip().lower()
        if query.strip():
            data = catalog.search_catalog(query.strip(), limit=50, category=cat_arg)
        else:
            data = catalog.list_catalog(category=cat_arg)
        if isinstance(data, list):
            return [e for e in data if isinstance(e, dict)]
        if isinstance(data, dict):
            for key in ("results", "entries", "items", "catalog"):
                if isinstance(data.get(key), list):
                    return [e for e in data[key] if isinstance(e, dict)]
    except Exception:
        return []
    return []


def _safe_wire_catalog_entry(entry_id: str, *, target: str = "registry", dry_run: bool = True) -> Dict[str, Any]:
    try:
        from . import catalog

        res = catalog.wire_catalog_entry(entry_id, target=target, dry_run=dry_run)
        if isinstance(res, dict):
            return res
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": False, "error": "catalog unavailable"}


def _safe_detect_peer_agents(env_path: Optional[str] = None) -> Dict[str, Any]:
    try:
        from . import peer_bridge

        fn = getattr(peer_bridge, "detect_peer_agents", None)
        if fn is None:
            return {"ok": False, "available": False, "error": "peer_bridge.detect_peer_agents unavailable"}
        sig = inspect.signature(fn)
        kwargs: Dict[str, Any] = {}
        if "env_path" in sig.parameters:
            kwargs["env_path"] = env_path
        res = fn(**kwargs)
        if isinstance(res, dict):
            return res
    except Exception as exc:
        return {"ok": False, "available": False, "error": f"peer_bridge unavailable: {exc}"}
    return {"ok": False, "available": False, "error": "peer_bridge unavailable"}


def _safe_consult_peer(
    peer: str,
    prompt: str,
    *,
    mode: str = "review",
    env_path: Optional[str] = None,
) -> Dict[str, Any]:
    try:
        from . import peer_bridge

        fn = getattr(peer_bridge, "consult_peer", None)
        if fn is None:
            return {"ok": False, "available": False, "error": "peer_bridge.consult_peer unavailable"}
        sig = inspect.signature(fn)
        kwargs: Dict[str, Any] = {"mode": mode, "dry_run": True}
        if "env_path" in sig.parameters:
            kwargs["env_path"] = env_path
        res = fn(peer, prompt, **kwargs)
        if isinstance(res, dict):
            return res
    except Exception as exc:
        return {"ok": False, "available": False, "error": f"peer_bridge unavailable: {exc}"}
    return {"ok": False, "available": False, "error": "peer_bridge unavailable"}


def _safe_sync_instructions_preview(workspace_root: Optional[Path] = None) -> Dict[str, Any]:
    try:
        from . import peer_bridge

        fn = getattr(peer_bridge, "sync_agent_instructions", None)
        if fn is None:
            return {"ok": False, "available": False, "error": "peer_bridge.sync_agent_instructions unavailable"}
        root = workspace_root if workspace_root is not None else Path.cwd()
        res = fn(root, dry_run=True)
        if isinstance(res, dict):
            return res
    except Exception as exc:
        return {"ok": False, "available": False, "error": f"peer_bridge unavailable: {exc}"}
    return {"ok": False, "available": False, "error": "peer_bridge unavailable"}


def _safe_lcu_doctor() -> Dict[str, Any]:
    try:
        from . import decoupled

        res = decoupled.lcu_computer_use("doctor")
        if isinstance(res, dict):
            return res
    except Exception as exc:
        return {"ok": False, "available": False, "error": f"decoupled.lcu_computer_use unavailable: {exc}"}
    return {"ok": False, "available": False, "error": "decoupled unavailable"}


def _safe_proprioception() -> Dict[str, Any]:
    try:
        from . import sensory

        engine = sensory.SensoryEngine()
        res = engine.proprioception_telemetry()
        if isinstance(res, dict):
            return res
    except Exception as exc:
        return {"ok": False, "available": False, "error": f"sensory.SensoryEngine unavailable: {exc}"}
    return {"ok": False, "available": False, "error": "sensory unavailable"}


def _safe_magnetoreception() -> Dict[str, Any]:
    try:
        from . import sensory

        engine = sensory.SensoryEngine()
        res = engine.magnetoreception_network()
        if isinstance(res, dict):
            return res
    except Exception as exc:
        return {"ok": False, "available": False, "error": f"sensory.SensoryEngine unavailable: {exc}"}
    return {"ok": False, "available": False, "error": "sensory unavailable"}


def _safe_browser_status() -> Dict[str, Any]:
    try:
        from . import decoupled

        res = decoupled.browser_harness_action("status")
        if isinstance(res, dict):
            return res
    except Exception as exc:
        return {"ok": False, "available": False, "error": f"decoupled.browser_harness_action unavailable: {exc}"}
    return {"ok": False, "available": False, "error": "decoupled unavailable"}


def _safe_distill_dom(html: str) -> Dict[str, Any]:
    try:
        from . import decoupled

        res = decoupled.distill_dom_html(html)
        if isinstance(res, dict):
            return res
    except Exception as exc:
        return {"ok": False, "available": False, "error": f"decoupled.distill_dom_html unavailable: {exc}"}
    return {"ok": False, "available": False, "error": "decoupled unavailable"}


def _safe_rea_inspect(target_path: str = "", *, action: str = "deconstruct") -> Dict[str, Any]:
    try:
        from . import decoupled

        cleaned = target_path.strip()
        if action == "deconstruct" and cleaned.lower().endswith(".asar"):
            res = decoupled.inspect_asar(cleaned, list_only=True)
        else:
            res = decoupled.rea_deconstruct(target_path=cleaned, action=action)
        if isinstance(res, dict):
            return res
    except Exception as exc:
        return {"ok": False, "available": False, "error": f"decoupled REA inspector unavailable: {exc}"}
    return {"ok": False, "available": False, "error": "decoupled unavailable"}


def _safe_configure_auto_compact(
    spec: Optional[str] = None,
    *,
    preset: Optional[str] = None,
    fallback_spec: Optional[str] = None,
    env_path: Optional[str] = None,
    unset: bool = False,
) -> Dict[str, Any]:
    env_var = "AGY_CLI_AUTO_COMPACT_OVERRIDE"
    try:
        from . import handoff

        fn = getattr(handoff, "configure_auto_compact", None)
        if fn is None:
            return {
                "ok": False,
                "env_var": env_var,
                "active_value": None,
                "source": "unavailable",
                "parsed": None,
                "error": "handoff.configure_auto_compact unavailable",
            }
        sig = inspect.signature(fn)
        kwargs: Dict[str, Any] = {"env_path": env_path, "unset": unset}
        if preset is not None and "preset" in sig.parameters:
            kwargs["preset"] = preset
            res = fn(**kwargs)
        elif spec is not None:
            res = fn(spec, **kwargs)
        elif fallback_spec is not None:
            res = fn(fallback_spec, **kwargs)
        else:
            res = fn(**kwargs)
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
            out: Dict[str, Any] = {
                "ok": bool(res.get("ok", True)),
                "env_var": str(res.get("env_var") or env_var),
                "active_value": res.get("active_value"),
                "source": str(res.get("source") or "unset"),
                "parsed": safe_parsed,
                "shell_snippets": res.get("shell_snippets") if isinstance(res.get("shell_snippets"), dict) else {},
            }
            for extra_key in (
                "preset",
                "agy",
                "claude_pct",
                "codex_toml_snippet",
                "gemini_json_snippet",
                "omni_env",
                "presets_available",
            ):
                if extra_key in res:
                    out[extra_key] = res[extra_key]
            return out
    except Exception as exc:
        return {
            "ok": False,
            "env_var": env_var,
            "active_value": None,
            "source": "unavailable",
            "parsed": None,
            "error": str(exc),
        }
    return {
        "ok": False,
        "env_var": env_var,
        "active_value": None,
        "source": "unavailable",
        "parsed": None,
        "error": "handoff unavailable",
    }


def _safe_evaluate_quota_governor(
    *,
    current_tokens: int = 85_000,
    seconds_since_last_turn: int = 90,
    files_in_task: int = 3,
    consecutive_retries: int = 0,
    compact_threshold: str = "180K",
    target_convo_cap: str = "150K",
    preset: Optional[str] = None,
    per_prompt_compact: bool = False,
) -> Dict[str, Any]:
    try:
        from . import handoff

        fn = getattr(handoff, "evaluate_quota_governor", None)
        if fn is None:
            return {"ok": False, "error": "handoff.evaluate_quota_governor unavailable"}
        sig = inspect.signature(fn)
        kwargs: Dict[str, Any] = {
            "current_tokens": current_tokens,
            "seconds_since_last_turn": seconds_since_last_turn,
            "files_in_task": files_in_task,
            "consecutive_retries": consecutive_retries,
            "compact_threshold": compact_threshold,
            "target_convo_cap": target_convo_cap,
            "per_prompt_compact": per_prompt_compact,
        }
        if preset is not None and "preset" in sig.parameters:
            kwargs["preset"] = preset
        res = fn(**kwargs)
        if isinstance(res, dict):
            return res
    except Exception as exc:
        return {"ok": False, "error": f"quota governor unavailable: {exc}"}
    return {"ok": False, "error": "handoff unavailable"}


def _safe_compute_adaptive_policy(
    *,
    model: str = "auto",
    plan_tier: str = "pro",
    remaining_quota_pct: float = 100.0,
    task_mode: str = "coding",
    current_tokens: int = 85_000,
    avg_turn_tokens: int = 8_000,
    seconds_since_last_turn: int = 90,
    files_in_task: int = 3,
    consecutive_retries: int = 0,
) -> Dict[str, Any]:
    try:
        from . import handoff

        fn = getattr(handoff, "compute_adaptive_policy", None)
        if fn is None:
            return {"ok": False, "error": "handoff.compute_adaptive_policy unavailable"}
        res = fn(
            model=model,
            plan_tier=plan_tier,
            remaining_quota_pct=remaining_quota_pct,
            task_mode=task_mode,
            current_tokens=current_tokens,
            avg_turn_tokens=avg_turn_tokens,
            seconds_since_last_turn=seconds_since_last_turn,
            files_in_task=files_in_task,
            consecutive_retries=consecutive_retries,
        )
        if isinstance(res, dict):
            return res
    except Exception as exc:
        return {"ok": False, "error": f"adaptive policy engine unavailable: {exc}"}
    return {"ok": False, "error": "handoff unavailable"}


def _safe_generate_phase_handoff_preview(
    *,
    goal: str = "Complete active <5-file implementation slice and verify checks",
    next_step: str = "Inspect [next] files, run targeted tests, and finalize slice",
) -> Dict[str, Any]:
    try:
        from . import handoff

        fn = getattr(handoff, "generate_phase_handoff", None)
        if fn is None:
            return {"ok": False, "error": "handoff.generate_phase_handoff unavailable"}
        res = fn(
            goal=goal,
            completed_phase="GUI dry-run preview",
            next_step=next_step,
            dry_run=True,
        )
        if isinstance(res, dict):
            return res
    except Exception as exc:
        return {"ok": False, "error": f"phase handoff preview unavailable: {exc}"}
    return {"ok": False, "error": "handoff unavailable"}


def _safe_prompt_patterns_count() -> int:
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


def _safe_improvement_library_lessons() -> int:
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


def _safe_expert_rewrite(
    request: str,
    *,
    role: str = "principal systems engineer",
    domain: str = "software engineering",
) -> Dict[str, Any]:
    cleaned = str(request or "").strip() or "Harden cross-platform MCP gateway with deterministic verification"
    try:
        from . import prompts_and_recursion

        fn = getattr(prompts_and_recursion, "rewrite_as_top_expert", None)
        if fn is None:
            return {"ok": False, "error": "prompts_and_recursion.rewrite_as_top_expert unavailable"}
        res = fn(cleaned, role=role, domain=domain)
        if isinstance(res, dict):
            return res
    except Exception as exc:
        return {"ok": False, "error": f"expert prompt rewriter unavailable: {exc}"}
    return {"ok": False, "error": "prompts_and_recursion unavailable"}


def _safe_harness2_recurse(
    task: str,
    *,
    mode: str = "parallel",
    k: int = 2,
    dry_run: bool = True,
) -> Dict[str, Any]:
    cleaned = str(task or "").strip() or "Harden cross-platform MCP gateway and guardrails"
    try:
        from . import prompts_and_recursion

        fn = getattr(prompts_and_recursion, "propose_probe_compose", None)
        if fn is None:
            return {"ok": False, "error": "prompts_and_recursion.propose_probe_compose unavailable"}
        res = fn(task=cleaned, mode=mode, k=k, dry_run=dry_run)
        if isinstance(res, dict):
            return res
    except Exception as exc:
        return {"ok": False, "error": f"recursive harness2 engine unavailable: {exc}"}
    return {"ok": False, "error": "prompts_and_recursion unavailable"}


def _safe_lifecycle_hook_events_count() -> int:
    try:
        from . import guard

        events = getattr(guard, "LIFECYCLE_EVENTS", None)
        if isinstance(events, (list, tuple, set)):
            return len(events)
    except Exception:
        return 0
    return 0


def _safe_hook_clients_count() -> int:
    try:
        from . import guard

        clients = getattr(guard, "SUPPORTED_HOOK_CLIENTS", None)
        if isinstance(clients, (list, tuple, set)) and len(clients) > 0:
            return len(clients)
    except Exception:
        pass
    return 5


def _safe_risk_tiers_count() -> int:
    try:
        from . import guard

        for attr in ("RISK_TIERS", "SECURITY_RISK_TIERS", "SHELL_RISK_TIERS"):
            tiers = getattr(guard, attr, None)
            if isinstance(tiers, (list, tuple, set, dict)) and len(tiers) > 0:
                return len(tiers)
    except Exception:
        pass
    return 4


def _safe_interchange_formats_count() -> int:
    try:
        from . import interchange

        fmts = getattr(interchange, "INTERCHANGE_FORMATS", None)
        if isinstance(fmts, (list, tuple, set)) and len(fmts) > 0:
            return len(fmts)
    except Exception:
        pass
    return 5


def _safe_inspect_surface_wiring_watchdog() -> Dict[str, Any]:
    try:
        from . import wire
    except ImportError as exc:
        return {
            "ok": False,
            "available": False,
            "total_surfaces": 0,
            "installed_count": 0,
            "hooks_wired_count": 0,
            "rules_synced_count": 0,
            "watchdog_ready": False,
            "error": f"wire module unavailable: {exc}",
        }
    except Exception as exc:
        return {
            "ok": False,
            "available": False,
            "total_surfaces": 0,
            "installed_count": 0,
            "hooks_wired_count": 0,
            "rules_synced_count": 0,
            "watchdog_ready": False,
            "error": f"wire module error: {exc}",
        }

    surfaces_res: Any = {}
    watchdog_res: Any = {}
    errors: List[str] = []

    discover_fn = getattr(wire, "discover_surfaces", None)
    if callable(discover_fn):
        try:
            surfaces_res = discover_fn()
        except Exception as exc:
            errors.append(f"discover_surfaces: {exc}")
    else:
        errors.append("wire.discover_surfaces unavailable")

    inspect_fn = getattr(wire, "inspect_context_and_swarm_health", None)
    if callable(inspect_fn):
        try:
            watchdog_res = inspect_fn()
        except Exception as exc:
            errors.append(f"inspect_context_and_swarm_health: {exc}")
    else:
        errors.append("wire.inspect_context_and_swarm_health unavailable")

    total_surfaces = 0
    installed_count = 0
    hooks_wired_count = 0
    rules_synced_count = 0
    if isinstance(surfaces_res, dict):
        if isinstance(surfaces_res.get("total_surfaces"), int):
            total_surfaces = int(surfaces_res["total_surfaces"])
        elif isinstance(surfaces_res.get("surfaces"), (list, dict)):
            total_surfaces = len(surfaces_res["surfaces"])
        if isinstance(surfaces_res.get("installed_count"), int):
            installed_count = int(surfaces_res["installed_count"])
        if isinstance(surfaces_res.get("hooks_wired_count"), int):
            hooks_wired_count = int(surfaces_res["hooks_wired_count"])
        if isinstance(surfaces_res.get("rules_synced_count"), int):
            rules_synced_count = int(surfaces_res["rules_synced_count"])
    elif isinstance(surfaces_res, list):
        total_surfaces = len(surfaces_res)

    watchdog_ready = bool(
        not errors
        and ((isinstance(watchdog_res, dict) and watchdog_res.get("ok", True)) or isinstance(watchdog_res, list))
    )
    return {
        "ok": len(errors) == 0,
        "available": True,
        "total_surfaces": total_surfaces,
        "installed_count": installed_count,
        "hooks_wired_count": hooks_wired_count,
        "rules_synced_count": rules_synced_count,
        "watchdog_ready": watchdog_ready,
        "surfaces": surfaces_res,
        "watchdog": watchdog_res,
        "errors": errors,
    }


def _safe_inspect_acp_automation() -> Dict[str, Any]:
    try:
        from . import automation
    except ImportError as exc:
        return {
            "ok": False,
            "available": False,
            "acp_agents_count": 0,
            "automations_count": 0,
            "automation_engine_ready": False,
            "error": f"automation module unavailable: {exc}",
        }
    except Exception as exc:
        return {
            "ok": False,
            "available": False,
            "acp_agents_count": 0,
            "automations_count": 0,
            "automation_engine_ready": False,
            "error": f"automation module error: {exc}",
        }

    acp_res: Any = {}
    auto_res: Any = {}
    errors: List[str] = []

    discover_fn = getattr(automation, "discover_acp_agents", None)
    if callable(discover_fn):
        try:
            acp_res = discover_fn()
        except Exception as exc:
            errors.append(f"discover_acp_agents: {exc}")
    else:
        errors.append("automation.discover_acp_agents unavailable")

    list_fn = getattr(automation, "automation_list", None)
    if callable(list_fn):
        try:
            auto_res = list_fn()
        except Exception as exc:
            errors.append(f"automation_list: {exc}")
    else:
        errors.append("automation.automation_list unavailable")

    acp_count = 0
    if isinstance(acp_res, dict):
        if isinstance(acp_res.get("agents"), (list, dict)):
            acp_count = len(acp_res["agents"])
        elif isinstance(acp_res.get("count"), int):
            acp_count = int(acp_res["count"])
        elif isinstance(acp_res.get("available_count"), int):
            acp_count = int(acp_res["available_count"])
    elif isinstance(acp_res, list):
        acp_count = len(acp_res)

    automations_count = 0
    if isinstance(auto_res, dict):
        if isinstance(auto_res.get("automations"), (list, dict)):
            automations_count = len(auto_res["automations"])
        elif isinstance(auto_res.get("count"), int):
            automations_count = int(auto_res["count"])
    elif isinstance(auto_res, list):
        automations_count = len(auto_res)

    engine_ready = bool(
        not errors
        and ((isinstance(auto_res, dict) and auto_res.get("ok", True)) or isinstance(auto_res, list))
    )
    return {
        "ok": len(errors) == 0,
        "available": True,
        "acp_agents_count": acp_count,
        "automations_count": automations_count,
        "automation_engine_ready": engine_ready,
        "acp": acp_res,
        "automations": auto_res,
        "errors": errors,
    }


def _safe_parity_matrix() -> Dict[str, Any]:
    try:
        from . import parity

        fn = getattr(parity, "compute_parity_matrix", None)
        if not callable(fn):
            return {"ok": False, "available": False, "error": "parity.compute_parity_matrix unavailable"}
        res = fn()
        if isinstance(res, dict):
            return res
    except Exception as exc:
        return {"ok": False, "available": False, "error": f"parity module unavailable: {exc}"}
    return {"ok": False, "available": False, "error": "parity unavailable"}


def _summarize_parity_counts(res: Dict[str, Any]) -> Dict[str, int]:
    counts: Dict[str, int] = {"native_omni": 0, "peer_delegated": 0, "cloud_only": 0}
    for container_key in ("summary", "status_counts", "counts"):
        sub = res.get(container_key)
        if isinstance(sub, dict) and any(k in sub for k in counts):
            for k in counts:
                val = sub.get(k)
                if isinstance(val, int):
                    counts[k] = val
            return counts
    caps = res.get("capabilities")
    if isinstance(caps, list):
        for item in caps:
            if isinstance(item, dict):
                st = str(item.get("status") or item.get("coverage") or "").strip()
                if st in counts:
                    counts[st] += 1
    elif isinstance(caps, dict):
        for item in caps.values():
            if isinstance(item, dict):
                st = str(item.get("status") or item.get("coverage") or "").strip()
                if st in counts:
                    counts[st] += 1
            elif isinstance(item, str) and item in counts:
                counts[item] += 1
    return counts


def _safe_load_omni_config() -> Dict[str, Any]:
    try:
        from . import config as omni_config

        loaded = omni_config.load_config(apply_env=True, include_sources=True)
        schema = omni_config.get_config_schema()
        return {
            "ok": True,
            "config_path": loaded.get("config_path"),
            "preset": loaded.get("preset", "omni-default"),
            "options_count": schema.get("options_count", 0),
            "presets_count": schema.get("presets_count", 0),
            "presets": list(omni_config.CONFIG_PRESETS.keys()),
            "categories": list(omni_config.CONFIG_SCHEMA.keys()),
            "config": loaded.get("config", {}),
            "sources": loaded.get("sources", {}),
            "schema": schema.get("schema", {}),
        }
    except Exception as exc:
        return {"ok": False, "error": f"config unavailable: {exc}", "options_count": 0, "presets_count": 0}


def _safe_set_omni_option(dotted_key: str, raw_value: str) -> Dict[str, Any]:
    try:
        from . import config as omni_config

        return omni_config.set_option(dotted_key, raw_value)
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _safe_apply_omni_preset(preset_name: str) -> Dict[str, Any]:
    try:
        from . import config as omni_config

        return omni_config.apply_preset(preset_name)
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _safe_reset_omni_config(section: Optional[str] = None) -> Dict[str, Any]:
    try:
        from . import config as omni_config

        return omni_config.reset_config(section=section)
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _safe_export_omni_config() -> Dict[str, Any]:
    try:
        from . import config as omni_config

        return omni_config.export_config()
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _safe_auto_handoff_dry_run(surface: str = "antigravity", mode: Optional[str] = None) -> Dict[str, Any]:
    try:
        from . import auto_handoff

        return auto_handoff.execute_auto_handoff(
            surface=surface,
            mode_override=mode or None,
            goal="GUI dry-run auto-handoff verification",
            next_step="Continue active slice cleanly in fresh session",
            active_tokens=185_000,
            dry_run=True,
        )
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _safe_handoff_history() -> Dict[str, Any]:
    try:
        from . import auto_handoff

        return auto_handoff.list_handoff_history(limit=25)
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _safe_run_simulation(scenario: str = "all") -> Dict[str, Any]:
    try:
        from . import rescue as omni_rescue

        return omni_rescue.run_simulation(scenario)
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _safe_fleet_rescue_dry_run() -> Dict[str, Any]:
    try:
        from . import rescue as omni_rescue

        return omni_rescue.rescue_all_sessions(dry_run=True, limit=25)
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _safe_discover_models_summary() -> Dict[str, Any]:
    try:
        from . import models as omni_models

        res = omni_models.discover_all_models(probe_live_clis=False)
        return {**res, "models": res["models"][:30], "truncated": len(res["models"]) > 30}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _safe_auth_course_correct() -> Dict[str, Any]:
    try:
        from . import models as omni_models

        auth = omni_models.detect_auth_and_backends()
        plan = omni_models.plan_course_correction(auth_state=auth)
        return {"ok": True, "auth": auth, "course_correction": plan}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _safe_sync_permissions_dry_run() -> Dict[str, Any]:
    try:
        from . import permissions as omni_permissions

        return omni_permissions.sync_permissions(dry_run=True)
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _safe_elevation_status() -> Dict[str, Any]:
    try:
        from . import permissions as omni_permissions

        return omni_permissions.inspect_elevation_status()
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _build_control_center_class() -> type:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import (
        QCheckBox,
        QComboBox,
        QGroupBox,
        QHBoxLayout,
        QHeaderView,
        QLabel,
        QLineEdit,
        QMainWindow,
        QPlainTextEdit,
        QPushButton,
        QSplitter,
        QTableWidget,
        QTableWidgetItem,
        QTabWidget,
        QVBoxLayout,
        QWidget,
    )

    class OmniSuiteControlCenter(QMainWindow):
        """Cross-platform 7-tab PySide6 control center for Omni Suite."""

        def __init__(
            self,
            *,
            config_path: Optional[str] = None,
            env_path: Optional[str] = None,
        ) -> None:
            super().__init__()
            self.config_path = config_path
            self.env_path = env_path
            self._last_state: Dict[str, Any] = {}

            self.setWindowTitle(f"Omni Suite Control Center v{__version__}")
            self.resize(1200, 800)
            self.setStyleSheet(DARK_STYLESHEET)

            central = QWidget(self)
            root_layout = QVBoxLayout(central)
            root_layout.setContentsMargins(12, 10, 12, 10)
            root_layout.setSpacing(8)

            # Header bar
            header = QHBoxLayout()
            title_box = QVBoxLayout()
            title_lbl = QLabel(f"Omni Suite Control Center  v{__version__}")
            title_lbl.setObjectName("HeaderTitle")
            self.subtitle_lbl = QLabel(
                "Portable MCP Gateway, Token Optimizer, Session Handoff/Cache-TTL, 10-Provider Bridge, LCU/Senses, 49 Skills, Parity, Auto, Wire & Guard"
            )
            self.subtitle_lbl.setObjectName("HeaderSub")
            title_box.addWidget(title_lbl)
            title_box.addWidget(self.subtitle_lbl)
            header.addLayout(title_box, 1)

            self.refresh_all_btn = QPushButton("Refresh All")
            self.refresh_all_btn.clicked.connect(self.refresh_all)
            header.addWidget(self.refresh_all_btn)
            root_layout.addLayout(header)

            self.tabs = QTabWidget()
            self.tabs.addTab(self._build_tab_profiles(), TAB_TITLES[0])
            self.tabs.addTab(self._build_tab_finder_prober(), TAB_TITLES[1])
            self.tabs.addTab(self._build_tab_telemetry(), TAB_TITLES[2])
            self.tabs.addTab(self._build_tab_providers_bridge(), TAB_TITLES[3])
            self.tabs.addTab(self._build_tab_senses(), TAB_TITLES[4])
            self.tabs.addTab(self._build_tab_skills_catalog_guard(), TAB_TITLES[5])
            self.tabs.addTab(self._build_tab_omni_options(), TAB_TITLES[6])
            root_layout.addWidget(self.tabs, 1)

            self.setCentralWidget(central)

        # ------------------------------------------------------------------
        # Tab 1: MCP Profiles & Gateway
        # ------------------------------------------------------------------
        def _build_tab_profiles(self) -> QWidget:
            widget = QWidget()
            layout = QVBoxLayout(widget)

            status_group = QGroupBox("Active MCP Profile & Gateway")
            status_layout = QVBoxLayout(status_group)
            self.profile_status_lbl = QLabel("Loading profile status...")
            self.profile_status_lbl.setWordWrap(True)
            status_layout.addWidget(self.profile_status_lbl)

            controls = QHBoxLayout()
            controls.addWidget(QLabel("Base Profile:"))
            self.profile_combo = QComboBox()
            for key in mcp_profiles.BASE_PROFILES:
                self.profile_combo.addItem(key)
            controls.addWidget(self.profile_combo)

            self.compact_chk = QCheckBox("Compact 5-Tool Gateway")
            self.compact_chk.setChecked(True)
            controls.addWidget(self.compact_chk)

            est_btn = QPushButton("Estimate")
            est_btn.clicked.connect(self._on_estimate_profile)
            controls.addWidget(est_btn)

            dry_btn = QPushButton("Apply (Dry-Run)")
            dry_btn.clicked.connect(lambda: self._on_apply_profile(dry_run=True))
            controls.addWidget(dry_btn)

            apply_btn = QPushButton("Apply Profile")
            apply_btn.clicked.connect(lambda: self._on_apply_profile(dry_run=False))
            controls.addWidget(apply_btn)
            controls.addStretch(1)
            status_layout.addLayout(controls)

            packs_row = QHBoxLayout()
            packs_row.addWidget(QLabel("Domain Packs:"))
            self.pack_checks: Dict[str, QCheckBox] = {}
            for pkey in mcp_profiles.DEFAULT_DOMAIN_PACKS:
                cb = QCheckBox(pkey)
                self.pack_checks[pkey] = cb
                packs_row.addWidget(cb)
            packs_row.addStretch(1)
            status_layout.addLayout(packs_row)
            layout.addWidget(status_group)

            audit_group = QGroupBox("Cross-Client MCP Audit & Estimate Output")
            audit_layout = QVBoxLayout(audit_group)
            self.clients_table = QTableWidget(0, 4)
            self.clients_table.setHorizontalHeaderLabels(["Client", "Detected", "Enabled / Total", "Config Path"])
            self.clients_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
            self.clients_table.setAlternatingRowColors(True)
            audit_layout.addWidget(self.clients_table, 2)

            self.profile_output = QPlainTextEdit()
            self.profile_output.setReadOnly(True)
            self.profile_output.setMaximumHeight(160)
            audit_layout.addWidget(self.profile_output, 1)
            layout.addWidget(audit_group, 1)
            return widget

        def _selected_packs(self) -> List[str]:
            return [k for k, cb in self.pack_checks.items() if cb.isChecked()]

        def _on_estimate_profile(self) -> None:
            prof = self.profile_combo.currentText()
            est = mcp_profiles.estimate_profile(
                prof,
                packs=self._selected_packs(),
                compact_gateway=self.compact_chk.isChecked(),
                config_path=self.config_path,
            )
            self.profile_output.setPlainText(json.dumps(est, indent=2, ensure_ascii=False))

        def _on_apply_profile(self, *, dry_run: bool) -> None:
            prof = self.profile_combo.currentText()
            res = mcp_profiles.apply_profile(
                prof,
                packs=self._selected_packs(),
                compact_gateway=self.compact_chk.isChecked(),
                dry_run=dry_run,
                config_path=self.config_path,
            )
            self.profile_output.setPlainText(json.dumps(res, indent=2, ensure_ascii=False))
            if not dry_run:
                self.refresh_tab_profiles()

        def refresh_tab_profiles(self) -> None:
            status = mcp_profiles.get_profile_status(config_path=self.config_path)
            self._last_state["active_profile"] = status.get("active_profile")
            self.profile_status_lbl.setText(
                f"Profile: {status.get('active_profile')}  |  "
                f"Enabled: {status.get('enabled_count', 0)}/{status.get('total_count', 0)}  |  "
                f"Compact Gateway: {status.get('compact_gateway', False)}  |  "
                f"Est. Tokens: ~{status.get('estimated_tokens', 0)}  |  "
                f"Config: {status.get('config_path')}"
            )
            active = str(status.get("active_profile") or "core-coding")
            idx = self.profile_combo.findText(active)
            if idx >= 0:
                self.profile_combo.setCurrentIndex(idx)
            self.compact_chk.setChecked(bool(status.get("compact_gateway", True)))

            audit = mcp_profiles.cross_client_mcp_audit()
            clients = audit.get("clients", {})
            self.clients_table.setRowCount(len(clients))
            for row, (cname, info) in enumerate(sorted(clients.items())):
                self.clients_table.setItem(row, 0, QTableWidgetItem(cname))
                self.clients_table.setItem(row, 1, QTableWidgetItem("Yes" if info.get("detected") else "No"))
                self.clients_table.setItem(
                    row,
                    2,
                    QTableWidgetItem(f"{info.get('enabled_servers', 0)} / {info.get('total_servers', 0)}"),
                )
                self.clients_table.setItem(row, 3, QTableWidgetItem(str(info.get("config_path", ""))))

        # ------------------------------------------------------------------
        # Tab 2: BM25 Tool Finder & Live Prober
        # ------------------------------------------------------------------
        def _build_tab_finder_prober(self) -> QWidget:
            widget = QWidget()
            layout = QVBoxLayout(widget)

            search_group = QGroupBox("Zero-Spawn BM25 Cached MCP Tool Finder")
            search_layout = QVBoxLayout(search_group)
            search_bar = QHBoxLayout()
            self.tool_search_input = QLineEdit()
            self.tool_search_input.setPlaceholderText("Search cached MCP tool schemas (e.g. filesystem, git, browser)...")
            self.tool_search_input.returnPressed.connect(self.refresh_tab_finder)
            search_bar.addWidget(self.tool_search_input, 1)

            search_btn = QPushButton("Search Tools")
            search_btn.clicked.connect(self.refresh_tab_finder)
            search_bar.addWidget(search_btn)
            search_layout.addLayout(search_bar)

            self.tool_search_lbl = QLabel("Ready")
            search_layout.addWidget(self.tool_search_lbl)

            self.tools_table = QTableWidget(0, 4)
            self.tools_table.setHorizontalHeaderLabels(["Server", "Tool", "Score", "Description"])
            self.tools_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
            self.tools_table.setAlternatingRowColors(True)
            search_layout.addWidget(self.tools_table, 1)
            layout.addWidget(search_group, 3)

            probe_group = QGroupBox("Live Stdio MCP Prober")
            probe_layout = QVBoxLayout(probe_group)
            probe_bar = QHBoxLayout()
            probe_btn = QPushButton("Probe Enabled MCPs")
            probe_btn.clicked.connect(self._on_probe_mcps)
            probe_bar.addWidget(probe_btn)
            self.probe_summary_lbl = QLabel("Click 'Probe Enabled MCPs' to run live JSON-RPC initialize + tools/list checks.")
            probe_bar.addWidget(self.probe_summary_lbl, 1)
            probe_layout.addLayout(probe_bar)

            self.probe_table = QTableWidget(0, 5)
            self.probe_table.setHorizontalHeaderLabels(["Server", "Status", "Tools", "Est. Tokens", "Latency (ms)"])
            self.probe_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
            self.probe_table.setAlternatingRowColors(True)
            probe_layout.addWidget(self.probe_table, 1)
            layout.addWidget(probe_group, 2)
            return widget

        def refresh_tab_finder(self) -> None:
            query = self.tool_search_input.text().strip()
            res = mcp_profiles.search_cached_tools(query, limit=25)
            matches = res.get("results", [])
            self.tool_search_lbl.setText(
                f"Matches: {res.get('total_matches', len(matches))} | Cache: {res.get('cache_dir', '')}"
            )
            self.tools_table.setRowCount(len(matches))
            for row, item in enumerate(matches):
                self.tools_table.setItem(row, 0, QTableWidgetItem(str(item.get("server", ""))))
                self.tools_table.setItem(row, 1, QTableWidgetItem(str(item.get("tool", ""))))
                self.tools_table.setItem(row, 2, QTableWidgetItem(str(item.get("score", 0))))
                self.tools_table.setItem(row, 3, QTableWidgetItem(str(item.get("description", ""))[:160]))

        def _on_probe_mcps(self) -> None:
            res = mcp_profiles.probe_mcp_fleet(enabled_only=True, timeout_s=8.0, config_path=self.config_path)
            self.probe_summary_lbl.setText(
                f"Healthy: {res.get('healthy_count', 0)}/{res.get('probed_count', 0)} | "
                f"Failed: {res.get('failed_count', 0)} | Skipped: {res.get('skipped_count', 0)} | "
                f"Tools: {res.get('total_tools', 0)} (~{res.get('total_estimated_tokens', 0)} tok)"
            )
            servers = res.get("servers", {})
            self.probe_table.setRowCount(len(servers))
            for row, (sname, info) in enumerate(sorted(servers.items())):
                status_txt = "OK" if info.get("ok") else str(info.get("status", "failed")).upper()
                self.probe_table.setItem(row, 0, QTableWidgetItem(sname))
                self.probe_table.setItem(row, 1, QTableWidgetItem(status_txt))
                self.probe_table.setItem(row, 2, QTableWidgetItem(str(info.get("tool_count", 0))))
                self.probe_table.setItem(row, 3, QTableWidgetItem(str(info.get("estimated_tokens", 0))))
                self.probe_table.setItem(row, 4, QTableWidgetItem(str(info.get("latency_ms", 0))))

        # ------------------------------------------------------------------
        # Tab 3: Token Telemetry & Compressor
        # ------------------------------------------------------------------
        def _build_tab_telemetry(self) -> QWidget:
            widget = QWidget()
            layout = QVBoxLayout(widget)

            tel_group = QGroupBox("Token Savings Telemetry Ledger")
            tel_layout = QVBoxLayout(tel_group)
            self.telemetry_summary_lbl = QLabel("Loading token telemetry...")
            self.telemetry_summary_lbl.setWordWrap(True)
            tel_layout.addWidget(self.telemetry_summary_lbl)

            self.mode_table = QTableWidget(0, 5)
            self.mode_table.setHorizontalHeaderLabels(["Mode", "Events", "Raw Tokens", "Saved Tokens", "Savings %"])
            self.mode_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
            self.mode_table.setAlternatingRowColors(True)
            tel_layout.addWidget(self.mode_table, 1)
            layout.addWidget(tel_group, 2)

            comp_group = QGroupBox("Interactive Token Compressor Preview")
            comp_layout = QVBoxLayout(comp_group)
            bar = QHBoxLayout()
            bar.addWidget(QLabel("Mode:"))
            self.comp_mode_combo = QComboBox()
            for mode in ("compress_cli_output", "compress_code_ast", "caveman_terse", "ponytail_audit"):
                self.comp_mode_combo.addItem(mode)
            bar.addWidget(self.comp_mode_combo)

            run_comp_btn = QPushButton("Compress Preview")
            run_comp_btn.clicked.connect(self._on_compress_preview)
            bar.addWidget(run_comp_btn)
            self.comp_stats_lbl = QLabel("Paste CLI output, code, or prose below to preview token reduction.")
            bar.addWidget(self.comp_stats_lbl, 1)
            comp_layout.addLayout(bar)

            splitter = QSplitter(Qt.Orientation.Horizontal)
            self.comp_input = QPlainTextEdit()
            self.comp_input.setPlaceholderText("Paste raw text here...")
            self.comp_output = QPlainTextEdit()
            self.comp_output.setReadOnly(True)
            self.comp_output.setPlaceholderText("Compressed output will appear here...")
            splitter.addWidget(self.comp_input)
            splitter.addWidget(self.comp_output)
            comp_layout.addWidget(splitter, 1)
            layout.addWidget(comp_group, 3)

            handoff_group = QGroupBox("Session Handoff, Cache-TTL Governor & Auto-Compact")
            handoff_layout = QVBoxLayout(handoff_group)

            preset_row = QHBoxLayout()
            preset_row.addWidget(QLabel("Omni Presets:"))
            self._compact_preset_buttons: Dict[str, QPushButton] = {}
            for label, preset_name, fallback_val in (
                ("Omni Optimal 180K", "omni-optimal", "180K"),
                ("Quota Saver 120K", "quota-saver", "120K"),
                ("Balanced 300K", "balanced-300k", "300K"),
                ("Deep 500K", "deep-research", "500K"),
            ):
                pbtn = QPushButton(label)
                pbtn.clicked.connect(
                    lambda _=False, pname=preset_name, fval=fallback_val: self._on_apply_compact_preset(
                        pname, fallback_spec=fval
                    )
                )
                self._compact_preset_buttons[preset_name] = pbtn
                preset_row.addWidget(pbtn)

            self.adaptive_tune_btn = QPushButton("Omni-Adaptive Auto-Tune")
            self.adaptive_tune_btn.clicked.connect(self._on_run_adaptive_autotune)
            preset_row.addWidget(self.adaptive_tune_btn)

            gov_btn = QPushButton("Cache-TTL Governor Check")
            gov_btn.clicked.connect(self._on_check_quota_governor)
            preset_row.addWidget(gov_btn)

            handoff_preview_btn = QPushButton("Dry-Run Phase Handoff Preview")
            handoff_preview_btn.clicked.connect(self._on_preview_phase_handoff)
            preset_row.addWidget(handoff_preview_btn)
            preset_row.addStretch(1)
            handoff_layout.addLayout(preset_row)

            ac_row = QHBoxLayout()
            ac_row.addWidget(QLabel("Custom AGY_CLI_AUTO_COMPACT_OVERRIDE:"))
            self.compact_threshold_input = QLineEdit()
            self.compact_threshold_input.setPlaceholderText("Custom threshold (e.g. 180K, 300K, 0.5M, 80%)")
            self.compact_threshold_input.returnPressed.connect(self._on_set_auto_compact)
            ac_row.addWidget(self.compact_threshold_input, 1)

            ac_set_btn = QPushButton("Set")
            ac_set_btn.clicked.connect(self._on_set_auto_compact)
            ac_row.addWidget(ac_set_btn)

            ac_chk_btn = QPushButton("Check")
            ac_chk_btn.clicked.connect(self._on_check_auto_compact)
            ac_row.addWidget(ac_chk_btn)
            handoff_layout.addLayout(ac_row)

            self.handoff_status_lbl = QLabel("Auto-Compact Override: loading...")
            self.handoff_status_lbl.setWordWrap(True)
            handoff_layout.addWidget(self.handoff_status_lbl)

            self.handoff_output = QPlainTextEdit()
            self.handoff_output.setReadOnly(True)
            self.handoff_output.setMaximumHeight(130)
            self.handoff_output.setPlaceholderText(
                "Omni preset status, Cache-TTL governor decision, or <=500-word dry-run handoff preview..."
            )
            handoff_layout.addWidget(self.handoff_output)
            layout.addWidget(handoff_group, 2)
            return widget

        def _on_apply_compact_preset(self, preset_name: str, *, fallback_spec: Optional[str] = None) -> None:
            res = _safe_configure_auto_compact(
                preset=preset_name,
                fallback_spec=fallback_spec,
                env_path=self.env_path,
            )
            active_val = res.get("active_value") or fallback_spec
            if active_val:
                self.compact_threshold_input.setText(str(active_val))
            self._update_auto_compact_display(res)
            self.handoff_output.setPlainText(json.dumps(res, indent=2, ensure_ascii=False))

        def _on_set_auto_compact(self) -> None:
            spec = self.compact_threshold_input.text().strip()
            if not spec:
                self._on_check_auto_compact()
                return
            res = _safe_configure_auto_compact(spec, env_path=self.env_path)
            self._update_auto_compact_display(res)
            self.handoff_output.setPlainText(json.dumps(res, indent=2, ensure_ascii=False))

        def _on_check_auto_compact(self) -> None:
            res = _safe_configure_auto_compact(env_path=self.env_path)
            self._update_auto_compact_display(res)
            self.handoff_output.setPlainText(json.dumps(res, indent=2, ensure_ascii=False))

        def _update_auto_compact_display(self, res: Dict[str, Any]) -> None:
            active_val = res.get("active_value")
            source = str(res.get("source") or "unset")
            env_var = str(res.get("env_var") or "AGY_CLI_AUTO_COMPACT_OVERRIDE")
            preset_val = res.get("preset")
            ac_state: Dict[str, Any] = {
                "ok": bool(res.get("ok", False)),
                "env_var": env_var,
                "active_value": active_val,
                "source": source,
            }
            if preset_val:
                ac_state["preset"] = str(preset_val)
            if res.get("claude_pct") is not None:
                ac_state["claude_pct"] = res["claude_pct"]
            self._last_state["auto_compact_override"] = ac_state
            if active_val and not self.compact_threshold_input.text().strip():
                self.compact_threshold_input.setText(str(active_val))
            parsed = res.get("parsed")
            tok_note = ""
            if isinstance(parsed, dict) and parsed.get("tokens"):
                tok_note = f" (~{parsed['tokens']} tok / {parsed.get('percent_of_window', 0)}%)"
            preset_note = f" | preset={preset_val}" if preset_val else ""
            claude_note = f" | claude={res['claude_pct']}%" if res.get("claude_pct") is not None else ""
            err_note = f" | error={res['error']}" if res.get("error") else ""
            self.handoff_status_lbl.setText(
                f"{env_var}: {active_val or 'unset'}{tok_note}{preset_note}{claude_note}  |  source={source}{err_note}"
            )

        def _on_run_adaptive_autotune(self) -> None:
            res = _safe_compute_adaptive_policy()
            self.handoff_output.setPlainText(json.dumps(res, indent=2, ensure_ascii=False))
            if res.get("ok"):
                _raw_limits = res.get("computed_limits")
                limits: Dict[str, Any] = _raw_limits if isinstance(_raw_limits, dict) else {}
                agy_ov = limits.get("agy_override")
                if agy_ov:
                    self.compact_threshold_input.setText(str(agy_ov))
                self.handoff_status_lbl.setText(
                    f"Omni-Adaptive: action={res.get('action')}  |  "
                    f"AGY={agy_ov or 'n/a'}  |  Claude={limits.get('claude_pct', 'n/a')}%  |  "
                    f"Codex={limits.get('codex_tokens', 'n/a')}  |  Gemini={limits.get('gemini_ratio', 'n/a')}  |  "
                    f"Handoff={limits.get('handoff_target_tokens', 'n/a')}  |  TTL={limits.get('cache_ttl_seconds', 'n/a')}s"
                )
            else:
                self.handoff_status_lbl.setText(f"Omni-Adaptive error: {res.get('error', 'unavailable')}")

        def _on_check_quota_governor(self) -> None:
            threshold = self.compact_threshold_input.text().strip() or "180K"
            res = _safe_evaluate_quota_governor(compact_threshold=threshold)
            self.handoff_output.setPlainText(json.dumps(res, indent=2, ensure_ascii=False))
            if res.get("ok"):
                self.handoff_status_lbl.setText(
                    f"Governor Action: {res.get('action')}  |  "
                    f"Cache Warm: {res.get('cache_warm')}  |  "
                    f"TTL Left: {res.get('seconds_until_ttl_expiry', 0)}s"
                )
            else:
                self.handoff_status_lbl.setText(f"Governor error: {res.get('error', 'unavailable')}")

        def _on_preview_phase_handoff(self) -> None:
            res = _safe_generate_phase_handoff_preview()
            if res.get("ok") and res.get("markdown"):
                preview = (
                    f"[DRY-RUN | words={res.get('word_count', 0)}/{res.get('max_words', 500)}]\n\n"
                    f"{res['markdown']}\n\n"
                    f"--- Closing Paste-Block ---\n{res.get('closing_paste_block', '')}"
                )
                self.handoff_output.setPlainText(preview)
                self.handoff_status_lbl.setText(
                    f"Dry-Run Handoff Ready: {res.get('word_count', 0)}/{res.get('max_words', 500)} words (no file written)"
                )
            else:
                self.handoff_output.setPlainText(json.dumps(res, indent=2, ensure_ascii=False))
                self.handoff_status_lbl.setText(f"Handoff preview error: {res.get('error', 'unavailable')}")

        def refresh_tab_telemetry(self) -> None:
            summary = token_telemetry.get_summary(recent_limit=10, include_mcp_profile=False)
            self._last_state["telemetry_events"] = int(summary.get("total_events", 0))
            self.telemetry_summary_lbl.setText(
                f"Events: {summary.get('total_events', 0)}  |  "
                f"Saved Tokens: {summary.get('total_saved_tokens', 0)}  |  "
                f"Overall Savings: {summary.get('overall_savings_pct', 0.0)}%  |  "
                f"DB: {summary.get('db_path', '')}"
            )
            by_mode = summary.get("by_mode", {})
            self.mode_table.setRowCount(len(by_mode))
            for row, (mname, stats) in enumerate(sorted(by_mode.items())):
                self.mode_table.setItem(row, 0, QTableWidgetItem(mname))
                self.mode_table.setItem(row, 1, QTableWidgetItem(str(stats.get("events", 0))))
                self.mode_table.setItem(row, 2, QTableWidgetItem(str(stats.get("raw_tokens", 0))))
                self.mode_table.setItem(row, 3, QTableWidgetItem(str(stats.get("saved_tokens", 0))))
                self.mode_table.setItem(row, 4, QTableWidgetItem(f"{stats.get('savings_pct', 0.0)}%"))
            ac = _safe_configure_auto_compact(env_path=self.env_path)
            self._update_auto_compact_display(ac)

        def _on_compress_preview(self) -> None:
            text = self.comp_input.toPlainText()
            mode = self.comp_mode_combo.currentText()
            if not text.strip():
                self.comp_output.setPlainText("")
                self.comp_stats_lbl.setText("Enter text to compress.")
                return
            res = token_reducer.run_token_optimizer(
                None,
                mode,
                {"text": text, "code": text, "record": False},
            )
            if "compressed" in res:
                self.comp_output.setPlainText(str(res["compressed"]))
            else:
                self.comp_output.setPlainText(json.dumps(res, indent=2, ensure_ascii=False))
            saved = res.get("saved_tokens", 0)
            pct = res.get("savings_pct", 0.0)
            self.comp_stats_lbl.setText(f"Mode={mode} | Saved ~{saved} tokens ({pct}%)")

        # ------------------------------------------------------------------
        # Tab 4: Providers, Keys & Peer Bridge
        # ------------------------------------------------------------------
        def _build_tab_providers_bridge(self) -> QWidget:
            widget = QWidget()
            layout = QVBoxLayout(widget)

            # Providers section
            prov_group = QGroupBox("10-Provider API Key Router (Masked Status Only)")
            prov_layout = QVBoxLayout(prov_group)
            self.providers_lbl = QLabel("Loading providers...")
            prov_layout.addWidget(self.providers_lbl)

            self.providers_table = QTableWidget(0, 6)
            self.providers_table.setHorizontalHeaderLabels(
                ["Provider", "Status", "Dialect", "Masked Key", "Source", "Default Model"]
            )
            self.providers_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
            self.providers_table.setAlternatingRowColors(True)
            prov_layout.addWidget(self.providers_table, 1)

            key_row = QHBoxLayout()
            key_row.addWidget(QLabel("Key Env:"))
            self.key_name_combo = QComboBox()
            for pname in collaboration.PROVIDER_PRIORITY:
                ek = collaboration.PROVIDER_PRESETS[pname]["env_key"]
                if self.key_name_combo.findText(ek) < 0:
                    self.key_name_combo.addItem(ek)
            key_row.addWidget(self.key_name_combo)

            self.key_value_input = QLineEdit()
            self.key_value_input.setEchoMode(QLineEdit.EchoMode.Password)
            self.key_value_input.setPlaceholderText("Paste API key to store in $OMNI_HOME/.env (never echoed)")
            key_row.addWidget(self.key_value_input, 1)

            save_key_btn = QPushButton("Save Key")
            save_key_btn.clicked.connect(self._on_save_key)
            key_row.addWidget(save_key_btn)

            unset_key_btn = QPushButton("Unset Key")
            unset_key_btn.clicked.connect(self._on_unset_key)
            key_row.addWidget(unset_key_btn)
            prov_layout.addLayout(key_row)
            layout.addWidget(prov_group, 3)

            # Peer Bridge section
            bridge_group = QGroupBox("Cross-Agent Peer Bridge (omni-bridge)")
            bridge_layout = QVBoxLayout(bridge_group)
            self.bridge_status_lbl = QLabel("Detecting peer CLIs...")
            bridge_layout.addWidget(self.bridge_status_lbl)

            consult_row = QHBoxLayout()
            consult_row.addWidget(QLabel("Peer:"))
            self.peer_combo = QComboBox()
            for peer_opt in (
                "auto",
                "codex",
                "claude",
                "gemini",
                "agy",
                "opencode",
                "hermes",
                *collaboration.PROVIDER_PRIORITY,
            ):
                if self.peer_combo.findText(peer_opt) < 0:
                    self.peer_combo.addItem(peer_opt)
            consult_row.addWidget(self.peer_combo)

            consult_row.addWidget(QLabel("Mode:"))
            self.peer_mode_combo = QComboBox()
            for m in ("review", "plan", "debug", "verify"):
                self.peer_mode_combo.addItem(m)
            consult_row.addWidget(self.peer_mode_combo)

            self.peer_prompt_input = QLineEdit()
            self.peer_prompt_input.setPlaceholderText("Enter review or consultation prompt for dry-run preview...")
            self.peer_prompt_input.returnPressed.connect(self._on_consult_peer_dry_run)
            consult_row.addWidget(self.peer_prompt_input, 1)

            consult_btn = QPushButton("Consult Peer (Dry-Run)")
            consult_btn.clicked.connect(self._on_consult_peer_dry_run)
            consult_row.addWidget(consult_btn)

            sync_btn = QPushButton("Preview Sync Instructions")
            sync_btn.clicked.connect(self._on_sync_instructions_preview)
            consult_row.addWidget(sync_btn)
            bridge_layout.addLayout(consult_row)

            bridge_split = QSplitter(Qt.Orientation.Horizontal)
            self.peers_table = QTableWidget(0, 3)
            self.peers_table.setHorizontalHeaderLabels(["Peer CLI", "Available", "Path"])
            self.peers_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
            self.peers_table.setAlternatingRowColors(True)
            bridge_split.addWidget(self.peers_table)

            self.bridge_output = QPlainTextEdit()
            self.bridge_output.setReadOnly(True)
            self.bridge_output.setPlaceholderText("Redacted peer consultation or instruction sync preview...")
            bridge_split.addWidget(self.bridge_output)
            bridge_layout.addWidget(bridge_split, 1)
            layout.addWidget(bridge_group, 2)
            return widget

        def _on_save_key(self) -> None:
            name = self.key_name_combo.currentText().strip()
            val = self.key_value_input.text().strip()
            self.key_value_input.clear()
            if not val:
                return
            collaboration.set_local_key(name, val, env_path=self.env_path)
            self.refresh_tab_providers_bridge()

        def _on_unset_key(self) -> None:
            name = self.key_name_combo.currentText().strip()
            self.key_value_input.clear()
            collaboration.unset_local_key(name, env_path=self.env_path)
            self.refresh_tab_providers_bridge()

        def _on_consult_peer_dry_run(self) -> None:
            peer = self.peer_combo.currentText().strip() or "auto"
            mode = self.peer_mode_combo.currentText().strip() or "review"
            prompt = self.peer_prompt_input.text().strip() or "Review current patch for regressions."
            res = _safe_consult_peer(peer, prompt, mode=mode, env_path=self.env_path)
            self.bridge_output.setPlainText(json.dumps(res, indent=2, ensure_ascii=False))

        def _on_sync_instructions_preview(self) -> None:
            res = _safe_sync_instructions_preview()
            self.bridge_output.setPlainText(json.dumps(res, indent=2, ensure_ascii=False))

        def refresh_tab_providers_bridge(self) -> None:
            # 1) Providers (masked ONLY)
            prov = collaboration.list_providers(env_path=self.env_path)
            providers_map = prov.get("providers", {})
            self._last_state["providers_total"] = int(prov.get("provider_count", len(providers_map)))
            self._last_state["providers_configured"] = int(prov.get("configured_count", 0))
            self._last_state["active_provider"] = prov.get("active_provider")
            self.providers_lbl.setText(
                f"Active auto-provider: {prov.get('active_provider')}  |  "
                f"Configured: {prov.get('configured_count', 0)}/{prov.get('provider_count', 0)}  |  "
                f"Env file: {prov.get('env_file', '')}"
            )
            self.providers_table.setRowCount(len(collaboration.PROVIDER_PRIORITY))
            for row, pname in enumerate(collaboration.PROVIDER_PRIORITY):
                info = providers_map.get(pname, {})
                state = "CONFIGURED" if info.get("configured") else ("LOCAL" if info.get("ready") else "unset")
                self.providers_table.setItem(row, 0, QTableWidgetItem(pname))
                self.providers_table.setItem(row, 1, QTableWidgetItem(state))
                self.providers_table.setItem(row, 2, QTableWidgetItem(str(info.get("dialect", ""))))
                self.providers_table.setItem(row, 3, QTableWidgetItem(str(info.get("masked_key", "(unset)"))))
                self.providers_table.setItem(row, 4, QTableWidgetItem(str(info.get("key_source", "unset"))))
                self.providers_table.setItem(row, 5, QTableWidgetItem(str(info.get("default_model", ""))))

            # 2) Peer Bridge detection (lazy)
            detected = _safe_detect_peer_agents(env_path=self.env_path)
            cli_peers = detected.get("cli_peers") or detected.get("peers") or {}
            if isinstance(cli_peers, dict):
                avail = [k for k, v in cli_peers.items() if isinstance(v, dict) and v.get("available")]
                self.bridge_status_lbl.setText(
                    f"Peer Bridge: ok={detected.get('ok', False)} | "
                    f"Detected CLI peers ({len(avail)}/{len(cli_peers)}): {', '.join(sorted(avail)) or 'none'}"
                )
                self.peers_table.setRowCount(len(cli_peers))
                for row, (cname, cinfo) in enumerate(sorted(cli_peers.items())):
                    is_avail = bool(cinfo.get("available")) if isinstance(cinfo, dict) else False
                    cpath = str(cinfo.get("path", "")) if isinstance(cinfo, dict) else ""
                    self.peers_table.setItem(row, 0, QTableWidgetItem(cname))
                    self.peers_table.setItem(row, 1, QTableWidgetItem("Yes" if is_avail else "No"))
                    self.peers_table.setItem(row, 2, QTableWidgetItem(cpath))
            else:
                self.bridge_status_lbl.setText(f"Peer Bridge status: {detected.get('error', 'unavailable')}")
                self.peers_table.setRowCount(0)

        # ------------------------------------------------------------------
        # Tab 5: Computer Use, LCU & Senses
        # ------------------------------------------------------------------
        def _build_tab_senses(self) -> QWidget:
            widget = QWidget()
            layout = QVBoxLayout(widget)

            top_group = QGroupBox("Computer Use (LCU), Sensory Telemetry & Browser Harness")
            top_layout = QVBoxLayout(top_group)
            self.senses_banner_lbl = QLabel("Loading LCU & Senses status...")
            self.senses_banner_lbl.setWordWrap(True)
            top_layout.addWidget(self.senses_banner_lbl)

            btn_row = QHBoxLayout()
            lcu_btn = QPushButton("LCU Doctor")
            lcu_btn.clicked.connect(self._on_run_lcu_doctor)
            btn_row.addWidget(lcu_btn)

            prop_btn = QPushButton("Proprioception Telemetry")
            prop_btn.clicked.connect(self._on_run_proprioception)
            btn_row.addWidget(prop_btn)

            net_btn = QPushButton("Magnetoreception Network")
            net_btn.clicked.connect(self._on_run_magnetoreception)
            btn_row.addWidget(net_btn)

            browser_btn = QPushButton("Browser Harness Status")
            browser_btn.clicked.connect(self._on_run_browser_status)
            btn_row.addWidget(browser_btn)
            btn_row.addStretch(1)
            top_layout.addLayout(btn_row)

            self.senses_output = QPlainTextEdit()
            self.senses_output.setReadOnly(True)
            self.senses_output.setMaximumHeight(200)
            top_layout.addWidget(self.senses_output, 1)
            layout.addWidget(top_group, 2)

            # Bottom splitter: DOM Distiller + REA .asar / Static Inspector
            lower = QSplitter(Qt.Orientation.Horizontal)

            dom_group = QGroupBox("DOM Distiller Test Box")
            dom_layout = QVBoxLayout(dom_group)
            dom_bar = QHBoxLayout()
            dom_btn = QPushButton("Distill DOM HTML")
            dom_btn.clicked.connect(self._on_distill_dom)
            dom_bar.addWidget(dom_btn)
            self.dom_stats_lbl = QLabel("Pure-stdlib HTML -> interactive elements & compact text")
            dom_bar.addWidget(self.dom_stats_lbl, 1)
            dom_layout.addLayout(dom_bar)

            self.dom_input = QPlainTextEdit()
            self.dom_input.setPlainText(SAMPLE_DOM_HTML)
            self.dom_input.setMaximumHeight(110)
            dom_layout.addWidget(self.dom_input)

            self.dom_output = QPlainTextEdit()
            self.dom_output.setReadOnly(True)
            dom_layout.addWidget(self.dom_output, 1)
            lower.addWidget(dom_group)

            rea_group = QGroupBox("REA .asar & Static Binary Inspector")
            rea_layout = QVBoxLayout(rea_group)
            rea_bar = QHBoxLayout()
            self.rea_path_input = QLineEdit()
            self.rea_path_input.setPlaceholderText("Path to .asar archive, binary, or directory...")
            self.rea_path_input.returnPressed.connect(self._on_rea_inspect)
            rea_bar.addWidget(self.rea_path_input, 1)

            rea_inspect_btn = QPushButton("Inspect Target / .asar")
            rea_inspect_btn.clicked.connect(self._on_rea_inspect)
            rea_bar.addWidget(rea_inspect_btn)

            rea_playbooks_btn = QPushButton("Playbooks")
            rea_playbooks_btn.clicked.connect(self._on_rea_playbooks)
            rea_bar.addWidget(rea_playbooks_btn)
            rea_layout.addLayout(rea_bar)

            self.rea_output = QPlainTextEdit()
            self.rea_output.setReadOnly(True)
            self.rea_output.setPlaceholderText("REA static deconstruction, .asar index, or methodology playbooks...")
            rea_layout.addWidget(self.rea_output, 1)
            lower.addWidget(rea_group)

            layout.addWidget(lower, 3)
            return widget

        def _on_run_lcu_doctor(self) -> None:
            res = _safe_lcu_doctor()
            self.senses_output.setPlainText(json.dumps(res, indent=2, ensure_ascii=False))

        def _on_run_proprioception(self) -> None:
            res = _safe_proprioception()
            self.senses_output.setPlainText(json.dumps(res, indent=2, ensure_ascii=False))

        def _on_run_magnetoreception(self) -> None:
            res = _safe_magnetoreception()
            self.senses_output.setPlainText(json.dumps(res, indent=2, ensure_ascii=False))

        def _on_run_browser_status(self) -> None:
            res = _safe_browser_status()
            self.senses_output.setPlainText(json.dumps(res, indent=2, ensure_ascii=False))

        def _on_distill_dom(self) -> None:
            html = self.dom_input.toPlainText()
            res = _safe_distill_dom(html)
            self.dom_output.setPlainText(json.dumps(res, indent=2, ensure_ascii=False))
            if res.get("ok"):
                self.dom_stats_lbl.setText(
                    f"Interactive: {res.get('interactive_element_count', 0)} | "
                    f"Reduction: {res.get('reduction_pct', 0)}%"
                )

        def _on_rea_inspect(self) -> None:
            target = self.rea_path_input.text().strip()
            if not target:
                self._on_rea_playbooks()
                return
            res = _safe_rea_inspect(target, action="deconstruct")
            self.rea_output.setPlainText(json.dumps(res, indent=2, ensure_ascii=False))

        def _on_rea_playbooks(self) -> None:
            res = _safe_rea_inspect("", action="list_playbooks")
            self.rea_output.setPlainText(json.dumps(res, indent=2, ensure_ascii=False))

        def refresh_tab_senses(self) -> None:
            harness_tools = _safe_count_module_tools("mcp_server")
            senses_tools = _safe_count_module_tools("senses_mcp")
            commander_tools = _safe_count_module_tools("commander")
            bridge_tools = _safe_count_module_tools("peer_bridge")
            self._last_state["harness_tools_count"] = harness_tools
            self._last_state["senses_tools_count"] = senses_tools
            self._last_state["commander_tools_count"] = commander_tools
            self._last_state["bridge_tools_count"] = bridge_tools

            lcu = _safe_lcu_doctor()
            prop = _safe_proprioception()
            browser = _safe_browser_status()
            total_tools = harness_tools + senses_tools + commander_tools + bridge_tools + 5

            self.senses_banner_lbl.setText(
                f"Native MCP Tools: {total_tools} "
                f"(gateway=5, harness={harness_tools}, commander={commander_tools}, "
                f"senses={senses_tools}, bridge={bridge_tools})  |  "
                f"LCU ok={lcu.get('ok', False)}  |  "
                f"Telemetry ok={prop.get('ok', False)}  |  "
                f"Browser ok={browser.get('ok', False)}"
            )
            snapshot = {
                "lcu_doctor": lcu,
                "proprioception": prop,
                "browser_status": browser,
            }
            self.senses_output.setPlainText(json.dumps(snapshot, indent=2, ensure_ascii=False))

        # ------------------------------------------------------------------
        # Tab 6: Skills (49), Catalog, Parity, Auto, Wire & Guard
        # ------------------------------------------------------------------
        def _build_tab_skills_catalog_guard(self) -> QWidget:
            widget = QWidget()
            layout = QVBoxLayout(widget)
            splitter = QSplitter(Qt.Orientation.Horizontal)

            # 1) Bundled Skills pane (49 MIT skills w/ category filter)
            skills_group = QGroupBox("Bundled Skills (omni-skills)")
            skills_layout = QVBoxLayout(skills_group)
            sk_bar = QHBoxLayout()
            self.skills_search_input = QLineEdit()
            self.skills_search_input.setPlaceholderText("Search 49 skills...")
            self.skills_search_input.returnPressed.connect(self._refresh_skills)
            sk_bar.addWidget(self.skills_search_input, 1)

            self.skills_cat_combo = QComboBox()
            for cat in ("all", "core", "orchestration", "engineering", "creative", "science"):
                self.skills_cat_combo.addItem(cat)
            self.skills_cat_combo.currentTextChanged.connect(lambda _: self._refresh_skills())
            sk_bar.addWidget(self.skills_cat_combo)

            sk_filter_btn = QPushButton("Search")
            sk_filter_btn.clicked.connect(self._refresh_skills)
            sk_bar.addWidget(sk_filter_btn)
            skills_layout.addLayout(sk_bar)

            self.skills_lbl = QLabel("Bundled starter skills: 0")
            skills_layout.addWidget(self.skills_lbl)

            self.skills_table = QTableWidget(0, 3)
            self.skills_table.setHorizontalHeaderLabels(["Skill", "Category", "Description"])
            self.skills_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
            self.skills_table.setAlternatingRowColors(True)
            skills_layout.addWidget(self.skills_table, 1)

            sk_actions = QHBoxLayout()
            verify_btn = QPushButton("Verify")
            verify_btn.clicked.connect(self._on_verify_skills)
            sk_actions.addWidget(verify_btn)

            sk_dry_btn = QPushButton("Install (Dry-Run)")
            sk_dry_btn.clicked.connect(lambda: self._on_install_skills(dry_run=True))
            sk_actions.addWidget(sk_dry_btn)

            sk_install_btn = QPushButton("Install Pack")
            sk_install_btn.clicked.connect(lambda: self._on_install_skills(dry_run=False))
            sk_actions.addWidget(sk_install_btn)
            skills_layout.addLayout(sk_actions)
            splitter.addWidget(skills_group)

            # 2) Upstream Catalog pane (46 entries)
            cat_group = QGroupBox("Upstream Catalog (omni-catalog)")
            cat_layout = QVBoxLayout(cat_group)
            cat_bar = QHBoxLayout()
            self.catalog_search_input = QLineEdit()
            self.catalog_search_input.setPlaceholderText("Filter 46 entries...")
            self.catalog_search_input.returnPressed.connect(self._refresh_catalog)
            cat_bar.addWidget(self.catalog_search_input, 1)

            self.catalog_cat_combo = QComboBox()
            for cat in ("all", "mcp-server", "harness", "gateway", "standard"):
                self.catalog_cat_combo.addItem(cat)
            self.catalog_cat_combo.currentTextChanged.connect(lambda _: self._refresh_catalog())
            cat_bar.addWidget(self.catalog_cat_combo)

            cat_btn = QPushButton("Search")
            cat_btn.clicked.connect(self._refresh_catalog)
            cat_bar.addWidget(cat_btn)
            cat_layout.addLayout(cat_bar)

            self.catalog_lbl = QLabel("Catalog entries: 0")
            cat_layout.addWidget(self.catalog_lbl)

            self.catalog_table = QTableWidget(0, 3)
            self.catalog_table.setHorizontalHeaderLabels(["ID", "Category", "Name"])
            self.catalog_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
            self.catalog_table.setAlternatingRowColors(True)
            cat_layout.addWidget(self.catalog_table, 1)

            cat_actions = QHBoxLayout()
            wire_dry_btn = QPushButton("Wire Selected (Dry-Run)")
            wire_dry_btn.clicked.connect(lambda: self._on_wire_catalog(dry_run=True))
            cat_actions.addWidget(wire_dry_btn)

            wire_btn = QPushButton("Wire to Registry")
            wire_btn.clicked.connect(lambda: self._on_wire_catalog(dry_run=False))
            cat_actions.addWidget(wire_btn)
            cat_layout.addLayout(cat_actions)
            splitter.addWidget(cat_group)

            # 3) Safety Guard pane
            guard_group = QGroupBox("Safety Guard & Hooks (omni-guard)")
            guard_layout = QVBoxLayout(guard_group)
            self.guard_lbl = QLabel("Active safety guard rules: 0")
            guard_layout.addWidget(self.guard_lbl)

            guard_bar = QHBoxLayout()
            self.guard_cmd_input = QLineEdit()
            self.guard_cmd_input.setPlaceholderText("Test shell command (e.g. git push --force origin main)")
            self.guard_cmd_input.returnPressed.connect(self._on_test_guard)
            guard_bar.addWidget(self.guard_cmd_input, 1)
            guard_btn = QPushButton("Test")
            guard_btn.clicked.connect(self._on_test_guard)
            guard_bar.addWidget(guard_btn)
            guard_layout.addLayout(guard_bar)

            hook_bar = QHBoxLayout()
            hook_dry_btn = QPushButton("Preview Hooks (Dry-Run)")
            hook_dry_btn.clicked.connect(lambda: self._on_install_hooks(dry_run=True))
            hook_bar.addWidget(hook_dry_btn)

            hook_install_btn = QPushButton("Install Hooks")
            hook_install_btn.clicked.connect(lambda: self._on_install_hooks(dry_run=False))
            hook_bar.addWidget(hook_install_btn)
            guard_layout.addLayout(hook_bar)

            self.guard_result_box = QPlainTextEdit()
            self.guard_result_box.setReadOnly(True)
            self.guard_result_box.setPlaceholderText("Guard command evaluation or hook install results...")
            guard_layout.addWidget(self.guard_result_box, 1)
            splitter.addWidget(guard_group)

            layout.addWidget(splitter, 3)

            # 4) Expert Prompt Rewriter, Recursive Harness2, Parity Matrix, ACP/Auto & Surface Wire/Watchdog pane
            prompts_group = QGroupBox(
                "Expert Prompt Rewriter, Recursive Harness², Parity Matrix, ACP/Auto & Surface Wire/Watchdog"
            )
            prompts_layout = QVBoxLayout(prompts_group)

            prompts_bar = QHBoxLayout()
            prompts_bar.addWidget(QLabel("Request / Task:"))
            self.prompt_request_input = QLineEdit()
            self.prompt_request_input.setPlaceholderText(
                "Describe a big task (e.g. Harden cross-OS MCP gateway with deterministic tests)..."
            )
            self.prompt_request_input.returnPressed.connect(self._on_expert_rewrite)
            prompts_bar.addWidget(self.prompt_request_input, 1)

            self.expert_rewrite_btn = QPushButton("Ask What I'm Missing (Expert Rewrite)")
            self.expert_rewrite_btn.clicked.connect(self._on_expert_rewrite)
            prompts_bar.addWidget(self.expert_rewrite_btn)

            self.harness2_recurse_btn = QPushButton("Recursive Harness² Dry-Run")
            self.harness2_recurse_btn.clicked.connect(self._on_harness2_recurse)
            prompts_bar.addWidget(self.harness2_recurse_btn)

            self.parity_matrix_btn = QPushButton("Run Parity Matrix")
            self.parity_matrix_btn.clicked.connect(self._on_run_parity_matrix)
            prompts_bar.addWidget(self.parity_matrix_btn)

            self.auto_acp_btn = QPushButton("Inspect ACP & Automation Engine")
            self.auto_acp_btn.clicked.connect(self._on_inspect_acp_automation)
            prompts_bar.addWidget(self.auto_acp_btn)

            self.wire_watchdog_btn = QPushButton("Inspect Surface Wiring & Watchdog")
            self.wire_watchdog_btn.clicked.connect(self._on_inspect_wire_watchdog)
            prompts_bar.addWidget(self.wire_watchdog_btn)
            prompts_layout.addLayout(prompts_bar)

            self.prompts_status_lbl = QLabel("Prompt patterns: 0  |  Improvement Library lessons: 0")
            self.prompts_status_lbl.setWordWrap(True)
            prompts_layout.addWidget(self.prompts_status_lbl)

            self.prompts_output = QPlainTextEdit()
            self.prompts_output.setReadOnly(True)
            self.prompts_output.setMaximumHeight(130)
            self.prompts_output.setPlaceholderText(
                "Expert-gap rewritten prompt, Harness² Propose-Probe-Compose dry-run, or live Parity Matrix..."
            )
            prompts_layout.addWidget(self.prompts_output, 1)
            layout.addWidget(prompts_group, 2)
            return widget

        def _refresh_skills(self) -> None:
            query = self.skills_search_input.text().strip()
            cat = self.skills_cat_combo.currentText().strip()
            skills = _safe_list_starter_skills(query=query, category=cat)
            if not query and cat == "all":
                self._last_state["starter_skills_count"] = len(skills)
            self.skills_lbl.setText(f"Bundled starter skills shown: {len(skills)} (category={cat})")
            self.skills_table.setRowCount(len(skills))
            for row, sk in enumerate(skills):
                self.skills_table.setItem(row, 0, QTableWidgetItem(str(sk.get("name", ""))))
                self.skills_table.setItem(row, 1, QTableWidgetItem(str(sk.get("category", "core"))))
                self.skills_table.setItem(row, 2, QTableWidgetItem(str(sk.get("description", ""))[:120]))

        def _on_verify_skills(self) -> None:
            res = _safe_verify_starter_skills()
            self.skills_lbl.setText(
                f"Verify: ok={res.get('ok', False)} | valid={res.get('valid', 0)}/{res.get('checked', 0)}"
            )

        def _on_install_skills(self, *, dry_run: bool) -> None:
            cat = self.skills_cat_combo.currentText().strip()
            pack = "full" if cat == "all" else cat
            res = _safe_install_starter_skills(pack=pack, dry_run=dry_run)
            mode = "DRY-RUN" if dry_run else "INSTALLED"
            self.skills_lbl.setText(
                f"[{mode}] pack={pack} ok={res.get('ok', False)} "
                f"installed={res.get('installed_count', 0)} skipped={res.get('skipped_count', 0)}"
            )

        def _refresh_catalog(self) -> None:
            query = self.catalog_search_input.text().strip()
            cat = self.catalog_cat_combo.currentText().strip()
            entries = _safe_list_catalog(query=query, category=cat)
            if not query and cat == "all":
                self._last_state["catalog_entries_count"] = len(entries)
            self.catalog_lbl.setText(f"Catalog entries shown: {len(entries)} (category={cat})")
            self.catalog_table.setRowCount(len(entries))
            for row, item in enumerate(entries):
                self.catalog_table.setItem(row, 0, QTableWidgetItem(str(item.get("id", item.get("name", "")))))
                self.catalog_table.setItem(row, 1, QTableWidgetItem(str(item.get("category", ""))))
                self.catalog_table.setItem(row, 2, QTableWidgetItem(str(item.get("name", item.get("title", "")))))

        def _on_wire_catalog(self, *, dry_run: bool) -> None:
            row = self.catalog_table.currentRow()
            if row < 0:
                self.catalog_lbl.setText("Select an mcp-server row in the catalog table first.")
                return
            id_item = self.catalog_table.item(row, 0)
            entry_id = id_item.text().strip() if id_item is not None else ""
            if not entry_id:
                return
            res = _safe_wire_catalog_entry(entry_id, target="registry", dry_run=dry_run)
            if res.get("ok"):
                mode = "DRY-RUN" if dry_run else "WIRED"
                self.catalog_lbl.setText(f"[{mode}] {entry_id} -> {res.get('path', '')}")
            else:
                self.catalog_lbl.setText(f"Wire error: {res.get('error', 'failed')}")

        def _on_test_guard(self) -> None:
            cmd = self.guard_cmd_input.text().strip()
            if not cmd:
                return
            res = _safe_eval_guard_command(cmd)
            self.guard_result_box.setPlainText(json.dumps(res, indent=2, ensure_ascii=False))

        def _on_install_hooks(self, *, dry_run: bool) -> None:
            res = _safe_install_guard_hooks(dry_run=dry_run)
            self.guard_result_box.setPlainText(json.dumps(res, indent=2, ensure_ascii=False))

        def _on_expert_rewrite(self) -> None:
            req = self.prompt_request_input.text().strip()
            res = _safe_expert_rewrite(req)
            self.prompts_output.setPlainText(json.dumps(res, indent=2, ensure_ascii=False))
            if res.get("ok"):
                checks = len(res.get("missing_professional_checks") or [])
                warns = len(res.get("goodhart_warnings") or [])
                self.prompts_status_lbl.setText(
                    f"Expert Rewrite ready | role={res.get('role', 'principal systems engineer')} | "
                    f"unprompted checks={checks} | goodhart_warnings={warns}"
                )
            else:
                self.prompts_status_lbl.setText(f"Expert Rewrite: {res.get('error', 'unavailable')}")

        def _on_harness2_recurse(self) -> None:
            task = self.prompt_request_input.text().strip()
            res = _safe_harness2_recurse(task, mode="parallel", k=2, dry_run=True)
            self.prompts_output.setPlainText(json.dumps(res, indent=2, ensure_ascii=False))
            if res.get("ok"):
                self.prompts_status_lbl.setText(
                    f"Harness² Dry-Run ready | mode={res.get('mode', 'parallel')} | "
                    f"candidates={res.get('candidates_count', 0)} | "
                    f"v{res.get('base_version', 0)} -> v{res.get('composed_version', 0)}"
                )
            else:
                self.prompts_status_lbl.setText(f"Harness² Dry-Run: {res.get('error', 'unavailable')}")

        def _on_run_parity_matrix(self) -> None:
            res = _safe_parity_matrix()
            self.prompts_output.setPlainText(json.dumps(res, indent=2, ensure_ascii=False))
            if res.get("ok"):
                counts = _summarize_parity_counts(res)
                self.prompts_status_lbl.setText(
                    f"Parity Matrix ready | native_omni={counts['native_omni']} | "
                    f"peer_delegated={counts['peer_delegated']} | "
                    f"cloud_only={counts['cloud_only']}"
                )
            else:
                self.prompts_status_lbl.setText(f"Parity Matrix: {res.get('error', 'unavailable')}")

        def _on_inspect_acp_automation(self) -> None:
            res = _safe_inspect_acp_automation()
            self.prompts_output.setPlainText(json.dumps(res, indent=2, ensure_ascii=False))
            if res.get("ok"):
                self.prompts_status_lbl.setText(
                    f"ACP & Automation Engine ready | acp_agents={res.get('acp_agents_count', 0)} | "
                    f"automations={res.get('automations_count', 0)} | "
                    f"engine_ready={res.get('automation_engine_ready', False)}"
                )
            else:
                err = res.get("error") or "; ".join(res.get("errors") or []) or "unavailable"
                self.prompts_status_lbl.setText(f"ACP & Automation Engine: {err}")

        def _on_inspect_wire_watchdog(self) -> None:
            res = _safe_inspect_surface_wiring_watchdog()
            self.prompts_output.setPlainText(json.dumps(res, indent=2, ensure_ascii=False))
            if res.get("ok"):
                self.prompts_status_lbl.setText(
                    f"Surface Wiring & Watchdog ready | surfaces={res.get('total_surfaces', 0)} | "
                    f"installed={res.get('installed_count', 0)} | "
                    f"hooks={res.get('hooks_wired_count', 0)} | "
                    f"rules={res.get('rules_synced_count', 0)} | "
                    f"watchdog_ready={res.get('watchdog_ready', False)}"
                )
            else:
                err = res.get("error") or "; ".join(res.get("errors") or []) or "unavailable"
                self.prompts_status_lbl.setText(f"Surface Wiring & Watchdog: {err}")

        def refresh_tab_skills_catalog_guard(self) -> None:
            self._refresh_skills()
            self._refresh_catalog()
            rules = _safe_load_guard_rules()
            hook_clients_count = _safe_hook_clients_count()
            lifecycle_events_count = _safe_lifecycle_hook_events_count()
            risk_tiers_count = _safe_risk_tiers_count()
            self._last_state["guard_rules_count"] = len(rules)
            self._last_state["hook_clients_count"] = hook_clients_count
            self._last_state["lifecycle_hook_events_count"] = lifecycle_events_count
            self._last_state["risk_tiers_count"] = risk_tiers_count
            self.guard_lbl.setText(
                f"Active safety guard rules: {len(rules)} | "
                f"Hook clients: {hook_clients_count} | "
                f"Lifecycle events: {lifecycle_events_count} | Risk tiers: {risk_tiers_count}"
            )
            patterns_count = _safe_prompt_patterns_count()
            lessons_count = _safe_improvement_library_lessons()
            interchange_formats_count = _safe_interchange_formats_count()
            self._last_state["prompt_patterns_count"] = patterns_count
            self._last_state["improvement_library_lessons"] = lessons_count
            self._last_state["interchange_formats_count"] = interchange_formats_count
            self.prompts_status_lbl.setText(
                f"Prompt patterns: {patterns_count}  |  Improvement Library lessons: {lessons_count}"
            )

        def refresh_tab_ecosystem(self) -> None:
            """Backward-compatible helper refreshing Tabs 4 and 6."""
            self.refresh_tab_providers_bridge()
            self.refresh_tab_skills_catalog_guard()

        # ------------------------------------------------------------------
        # Tab 7: Omni Options ("Options for Absolutely Everything") & Auto-Handoff
        # ------------------------------------------------------------------
        def _build_tab_omni_options(self) -> QWidget:
            widget = QWidget()
            layout = QVBoxLayout(widget)

            top_group = QGroupBox("Unified Omni Configuration (~/.omni-suite/config.json) & Presets")
            top_layout = QVBoxLayout(top_group)

            self.options_banner_lbl = QLabel("Loading Omni configuration schema...")
            self.options_banner_lbl.setWordWrap(True)
            top_layout.addWidget(self.options_banner_lbl)

            preset_bar = QHBoxLayout()
            preset_bar.addWidget(QLabel("Preset:"))
            self.options_preset_combo = QComboBox()
            for pname in ("omni-default", "omni-autonomous", "quota-saver", "paranoid-safe", "deep-research", "manual-only"):
                self.options_preset_combo.addItem(pname)
            preset_bar.addWidget(self.options_preset_combo)

            self.options_apply_preset_btn = QPushButton("Apply Preset")
            self.options_apply_preset_btn.clicked.connect(self._on_apply_omni_preset)
            preset_bar.addWidget(self.options_apply_preset_btn)

            self.options_reset_btn = QPushButton("Reset All Defaults")
            self.options_reset_btn.clicked.connect(self._on_reset_omni_config)
            preset_bar.addWidget(self.options_reset_btn)

            self.options_export_btn = QPushButton("Export Portable JSON")
            self.options_export_btn.clicked.connect(self._on_export_omni_config)
            preset_bar.addWidget(self.options_export_btn)
            preset_bar.addStretch(1)
            top_layout.addLayout(preset_bar)

            filter_bar = QHBoxLayout()
            filter_bar.addWidget(QLabel("Category:"))
            self.options_cat_combo = QComboBox()
            self.options_cat_combo.addItem("all")
            self.options_cat_combo.currentTextChanged.connect(lambda _: self._populate_options_table())
            filter_bar.addWidget(self.options_cat_combo)

            self.options_search_input = QLineEdit()
            self.options_search_input.setPlaceholderText("Filter all options by key or description...")
            self.options_search_input.textChanged.connect(lambda _: self._populate_options_table())
            filter_bar.addWidget(self.options_search_input, 1)
            top_layout.addLayout(filter_bar)

            self.options_table = QTableWidget(0, 5)
            self.options_table.setHorizontalHeaderLabels(["Option Key", "Value", "Type / Choices", "Source", "Description"])
            self.options_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
            self.options_table.setAlternatingRowColors(True)
            self.options_table.cellClicked.connect(self._on_option_row_selected)
            top_layout.addWidget(self.options_table, 1)

            edit_bar = QHBoxLayout()
            edit_bar.addWidget(QLabel("Edit Key:"))
            self.option_key_input = QLineEdit()
            self.option_key_input.setPlaceholderText("e.g. auto_handoff.handoff_tokens")
            edit_bar.addWidget(self.option_key_input, 1)

            edit_bar.addWidget(QLabel("Value:"))
            self.option_val_input = QLineEdit()
            self.option_val_input.setPlaceholderText("e.g. 180000, true, auto_spawn")
            self.option_val_input.returnPressed.connect(self._on_set_omni_option)
            edit_bar.addWidget(self.option_val_input, 1)

            self.option_set_btn = QPushButton("Save Option")
            self.option_set_btn.clicked.connect(self._on_set_omni_option)
            edit_bar.addWidget(self.option_set_btn)
            top_layout.addLayout(edit_bar)

            layout.addWidget(top_group, 3)

            ah_group = QGroupBox("Universal Auto-Handoff Tester & Ledger (Zero-Copy-Paste Continuation)")
            ah_layout = QVBoxLayout(ah_group)
            ah_bar = QHBoxLayout()
            ah_bar.addWidget(QLabel("Surface:"))
            self.handoff_surface_combo = QComboBox()
            for sname in ("antigravity", "claude-code", "codex", "gemini-cli", "cursor", "opencode"):
                self.handoff_surface_combo.addItem(sname)
            ah_bar.addWidget(self.handoff_surface_combo)

            ah_bar.addWidget(QLabel("Mode:"))
            self.handoff_mode_combo = QComboBox()
            for mname in ("auto_spawn", "spawn_terminal", "clipboard_and_file", "file_only", "warn_only", "off"):
                self.handoff_mode_combo.addItem(mname)
            ah_bar.addWidget(self.handoff_mode_combo)

            self.handoff_dry_btn = QPushButton("Dry-Run Auto-Handoff")
            self.handoff_dry_btn.clicked.connect(self._on_auto_handoff_dry_run)
            ah_bar.addWidget(self.handoff_dry_btn)

            self.handoff_history_btn = QPushButton("View Handoff History")
            self.handoff_history_btn.clicked.connect(self._on_view_handoff_history)
            ah_bar.addWidget(self.handoff_history_btn)

            self.rescue_sim_btn = QPushButton("Run 7-Scenario Stress Sim")
            self.rescue_sim_btn.clicked.connect(self._on_run_rescue_sim)
            ah_bar.addWidget(self.rescue_sim_btn)

            self.fleet_rescue_btn = QPushButton("Fleet Rescue (Dry-Run)")
            self.fleet_rescue_btn.clicked.connect(self._on_fleet_rescue_dry_run)
            ah_bar.addWidget(self.fleet_rescue_btn)

            self.discover_models_btn = QPushButton("Discover All Models")
            self.discover_models_btn.clicked.connect(self._on_discover_all_models)
            ah_bar.addWidget(self.discover_models_btn)

            self.auth_course_btn = QPushButton("Auth & Course-Correct")
            self.auth_course_btn.clicked.connect(self._on_auth_course_correct)
            ah_bar.addWidget(self.auth_course_btn)

            self.perms_sync_btn = QPushButton("Sync Permissions (Dry-Run)")
            self.perms_sync_btn.clicked.connect(self._on_sync_permissions_dry_run)
            ah_bar.addWidget(self.perms_sync_btn)

            self.elev_status_btn = QPushButton("Elevation Status")
            self.elev_status_btn.clicked.connect(self._on_elevation_status)
            ah_bar.addWidget(self.elev_status_btn)
            ah_bar.addStretch(1)
            ah_layout.addLayout(ah_bar)

            self.options_output = QPlainTextEdit()
            self.options_output.setReadOnly(True)
            self.options_output.setMaximumHeight(150)
            self.options_output.setPlaceholderText("Config updates, portable export JSON, or auto-handoff dry-run receipts...")
            ah_layout.addWidget(self.options_output, 1)
            layout.addWidget(ah_group, 2)

            self._cached_options_data: Dict[str, Any] = {}
            return widget

        def _populate_options_table(self) -> None:
            data = self._cached_options_data or {}
            schema = data.get("schema") or {}
            cfg = data.get("config") or {}
            sources = data.get("sources") or {}
            cat_filter = self.options_cat_combo.currentText().strip() if hasattr(self, "options_cat_combo") else "all"
            query = self.options_search_input.text().strip().lower() if hasattr(self, "options_search_input") else ""

            rows: List[tuple[str, str, str, str, str]] = []
            for section, fields in schema.items():
                if cat_filter and cat_filter != "all" and section != cat_filter:
                    continue
                sec_vals = cfg.get(section) or {}
                for field, meta in fields.items():
                    dotted = f"{section}.{field}"
                    desc = str(meta.get("description", ""))
                    if query and query not in dotted.lower() and query not in desc.lower():
                        continue
                    val = sec_vals.get(field, meta.get("default"))
                    val_str = json.dumps(val, ensure_ascii=False) if isinstance(val, (dict, list)) else str(val)
                    typ = str(meta.get("type", "str"))
                    if meta.get("choices"):
                        typ = f"{typ}: {'|'.join(map(str, meta['choices']))}"
                    elif "min" in meta or "max" in meta:
                        typ = f"{typ} [{meta.get('min', '')}..{meta.get('max', '')}]"
                    src = str(sources.get(dotted, "default"))
                    rows.append((dotted, val_str, typ, src, desc))

            self.options_table.setRowCount(len(rows))
            for r_idx, (k, v, t, s, d) in enumerate(rows):
                self.options_table.setItem(r_idx, 0, QTableWidgetItem(k))
                self.options_table.setItem(r_idx, 1, QTableWidgetItem(v))
                self.options_table.setItem(r_idx, 2, QTableWidgetItem(t))
                self.options_table.setItem(r_idx, 3, QTableWidgetItem(s))
                self.options_table.setItem(r_idx, 4, QTableWidgetItem(d))

        def _on_option_row_selected(self, row: int, _col: int) -> None:
            k_item = self.options_table.item(row, 0)
            v_item = self.options_table.item(row, 1)
            if k_item is not None:
                self.option_key_input.setText(k_item.text())
            if v_item is not None:
                self.option_val_input.setText(v_item.text())

        def _on_set_omni_option(self) -> None:
            key = self.option_key_input.text().strip()
            val = self.option_val_input.text().strip()
            if not key:
                return
            res = _safe_set_omni_option(key, val)
            self.options_output.setPlainText(json.dumps(res, indent=2, ensure_ascii=False))
            if res.get("ok"):
                self.refresh_tab_omni_options()

        def _on_apply_omni_preset(self) -> None:
            pname = self.options_preset_combo.currentText().strip()
            res = _safe_apply_omni_preset(pname)
            self.options_output.setPlainText(json.dumps(res, indent=2, ensure_ascii=False))
            if res.get("ok"):
                self.refresh_tab_omni_options()

        def _on_reset_omni_config(self) -> None:
            res = _safe_reset_omni_config()
            self.options_output.setPlainText(json.dumps(res, indent=2, ensure_ascii=False))
            if res.get("ok"):
                self.refresh_tab_omni_options()

        def _on_export_omni_config(self) -> None:
            res = _safe_export_omni_config()
            self.options_output.setPlainText(json.dumps(res, indent=2, ensure_ascii=False))

        def _on_auto_handoff_dry_run(self) -> None:
            surf = self.handoff_surface_combo.currentText().strip()
            mode = self.handoff_mode_combo.currentText().strip()
            res = _safe_auto_handoff_dry_run(surface=surf, mode=mode)
            self.options_output.setPlainText(json.dumps(res, indent=2, ensure_ascii=False))

        def _on_view_handoff_history(self) -> None:
            res = _safe_handoff_history()
            self.options_output.setPlainText(json.dumps(res, indent=2, ensure_ascii=False))

        def _on_run_rescue_sim(self) -> None:
            res = _safe_run_simulation("all")
            self.options_output.setPlainText(json.dumps(res, indent=2, ensure_ascii=False))

        def _on_fleet_rescue_dry_run(self) -> None:
            res = _safe_fleet_rescue_dry_run()
            self.options_output.setPlainText(json.dumps(res, indent=2, ensure_ascii=False))

        def _on_discover_all_models(self) -> None:
            res = _safe_discover_models_summary()
            self.options_output.setPlainText(json.dumps(res, indent=2, ensure_ascii=False))

        def _on_auth_course_correct(self) -> None:
            res = _safe_auth_course_correct()
            self.options_output.setPlainText(json.dumps(res, indent=2, ensure_ascii=False))

        def _on_sync_permissions_dry_run(self) -> None:
            res = _safe_sync_permissions_dry_run()
            self.options_output.setPlainText(json.dumps(res, indent=2, ensure_ascii=False))

        def _on_elevation_status(self) -> None:
            res = _safe_elevation_status()
            self.options_output.setPlainText(json.dumps(res, indent=2, ensure_ascii=False))

        def refresh_tab_omni_options(self) -> None:
            data = _safe_load_omni_config()
            self._cached_options_data = data
            opts_cnt = int(data.get("options_count", 0))
            presets_cnt = int(data.get("presets_count", 0))
            cfg = data.get("config") or {}
            ah = cfg.get("auto_handoff") or {}
            self._last_state["config_options_count"] = opts_cnt
            self._last_state["config_presets_count"] = presets_cnt
            self._last_state["auto_handoff_enabled"] = bool(ah.get("enabled", True))
            self._last_state["auto_handoff_mode"] = str(ah.get("mode", "auto_spawn"))

            cats = data.get("categories") or []
            if cats and self.options_cat_combo.count() <= 1:
                for c in cats:
                    self.options_cat_combo.addItem(c)

            self.options_banner_lbl.setText(
                f"Preset: {data.get('preset', 'omni-default')}  |  "
                f"Options: {opts_cnt} across {len(cats)} categories  |  "
                f"Auto-Handoff: enabled={ah.get('enabled', True)}, mode={ah.get('mode', 'auto_spawn')}, "
                f"warn={ah.get('warn_tokens', 150000):,}, handoff={ah.get('handoff_tokens', 180000):,}  |  "
                f"Config: {data.get('config_path', '')}"
            )
            self._populate_options_table()

        # ------------------------------------------------------------------
        # Unified Refresh & Smoke Summary
        # ------------------------------------------------------------------
        def refresh_all(self) -> List[str]:
            errors: List[str] = []
            for label, fn in (
                ("tab1_profiles", self.refresh_tab_profiles),
                ("tab2_finder", self.refresh_tab_finder),
                ("tab3_telemetry", self.refresh_tab_telemetry),
                ("tab4_providers_bridge", self.refresh_tab_providers_bridge),
                ("tab5_senses_lcu", self.refresh_tab_senses),
                ("tab6_skills_catalog_guard", self.refresh_tab_skills_catalog_guard),
                ("tab7_omni_options", self.refresh_tab_omni_options),
            ):
                try:
                    fn()
                except Exception as exc:
                    errors.append(f"{label}: {exc}")
            return errors

        def build_smoke_summary(self, errors: Sequence[str]) -> Dict[str, Any]:
            err_list = list(errors)
            return {
                "ok": len(err_list) == 0 and self.tabs.count() == 7,
                "version": __version__,
                "tabs": self.tabs.count(),
                "tab_titles": [self.tabs.tabText(i) for i in range(self.tabs.count())],
                "active_profile": self._last_state.get("active_profile"),
                "providers_total": self._last_state.get("providers_total", 0),
                "providers_configured": self._last_state.get("providers_configured", 0),
                "active_provider": self._last_state.get("active_provider"),
                "starter_skills_count": self._last_state.get("starter_skills_count", 0),
                "interchange_formats_count": self._last_state.get("interchange_formats_count", 5),
                "guard_rules_count": self._last_state.get("guard_rules_count", 0),
                "hook_clients_count": self._last_state.get("hook_clients_count", 0),
                "lifecycle_hook_events_count": self._last_state.get("lifecycle_hook_events_count", 0),
                "risk_tiers_count": self._last_state.get("risk_tiers_count", 4),
                "catalog_entries_count": self._last_state.get("catalog_entries_count", 0),
                "prompt_patterns_count": self._last_state.get("prompt_patterns_count", 0),
                "improvement_library_lessons": self._last_state.get("improvement_library_lessons", 0),
                "config_options_count": self._last_state.get("config_options_count", 0),
                "config_presets_count": self._last_state.get("config_presets_count", 0),
                "auto_handoff_enabled": self._last_state.get("auto_handoff_enabled", True),
                "auto_handoff_mode": self._last_state.get("auto_handoff_mode", "auto_spawn"),
                "harness_tools_count": self._last_state.get("harness_tools_count", 0),
                "senses_tools_count": self._last_state.get("senses_tools_count", 0),
                "commander_tools_count": self._last_state.get("commander_tools_count", 0),
                "bridge_tools_count": self._last_state.get("bridge_tools_count", 0),
                "telemetry_events": self._last_state.get("telemetry_events", 0),
                "auto_compact_override": self._last_state.get("auto_compact_override"),
                "errors": err_list,
            }

    return OmniSuiteControlCenter


_CONTROL_CENTER_CLS: Optional[type] = None


def _get_control_center_class() -> type:
    global _CONTROL_CENTER_CLS
    if _CONTROL_CENTER_CLS is None:
        _CONTROL_CENTER_CLS = _build_control_center_class()
    return _CONTROL_CENTER_CLS


def __getattr__(name: str) -> Any:
    if name == "OmniSuiteControlCenter":
        return _get_control_center_class()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def create_control_center(
    *,
    config_path: Optional[str] = None,
    env_path: Optional[str] = None,
) -> Any:
    """Instantiate ``OmniSuiteControlCenter`` (requires optional PySide6 dependency)."""
    cls = _get_control_center_class()
    return cls(config_path=config_path, env_path=env_path)


def main(argv: Optional[Sequence[str]] = None) -> int:
    configure_utf8_stdio()
    parser = argparse.ArgumentParser(
        prog="omni-gui",
        description="Optional dark-themed 7-tab PySide6 Control Center for Omni Suite",
    )
    parser.add_argument(
        "--smoke-test",
        action="store_true",
        help="Build and refresh all 7 tabs offscreen, emit compact JSON summary, and exit 0",
    )
    parser.add_argument("--config", default=None, help="Optional explicit MCP JSON config path")
    parser.add_argument("--env-file", default=None, help="Optional explicit .env file path")
    args = parser.parse_args(argv)

    if args.smoke_test and not os.environ.get("QT_QPA_PLATFORM"):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"

    try:
        from PySide6.QtWidgets import QApplication
    except ImportError:
        sys.stderr.write(f"PySide6 is not available. {PYSIDE6_INSTALL_HINT}\n")
        return 1

    app = QApplication.instance()
    created_app = False
    if app is None:
        app = QApplication([sys.argv[0] if sys.argv else "omni-gui"])
        created_app = True

    window = create_control_center(config_path=args.config, env_path=args.env_file)
    errors = window.refresh_all()

    if args.smoke_test:
        app.processEvents()
        summary = window.build_smoke_summary(errors)
        window.close()
        app.processEvents()
        print(json.dumps(summary, indent=2, ensure_ascii=False))
        return 0 if summary["ok"] else 1

    window.show()
    if created_app:
        return int(app.exec())
    return 0


__all__ = [
    "PYSIDE6_INSTALL_HINT",
    "TAB_TITLES",
    "create_control_center",
    "main",
]

if __name__ == "__main__":
    raise SystemExit(main())
