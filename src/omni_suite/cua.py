"""OmniSuite Computer-Use 2.0 (``omni-cua``) & Kinetic Motion-Graphics Video Planner.

Clean, decoupled, pure-stdlib orchestration layer unifying:
- **Cua Driver** (background-first accessibility tree + element tokens + visual confirmation,
  zero cursor/focus stealing via OS UIA / AXPerformAction / AT-SPI, MCP ``cua-driver mcp``)
- **DeepSeek Computer Use / DSH** (``dsh --profile cua-mcp``, per-app consent policy
  ``elicit|allow|deny``, ``cua/operation-submit`` event log, ``WINDOW_CHANGED`` /
  ``SCREENSHOT_REQUIRED`` coordinate invalidation invariants, ``holdMs``, CJK clipboard routing)
- **Gemini Computer Use** (normalized ``0..999`` coordinate space + structured reasoning intents)
- **OmniSenses** (Win32 UIA/OCR/dHash/scan-code motor fallback)
- **Kinetic Video Studio** (narrated motion-graphics pipeline planner: research -> script ->
  word-timed narration -> section-by-section Canvas 2D -> 160+ SFX -> seamless joins -> FFmpeg)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Sequence

from . import get_omni_home
from .config import load_config

CONSENT_MODES = ("elicit", "allow", "deny")
SUPPORTED_PROVIDERS = ("cua_driver", "gemini_cua", "deepseek_cua", "omni_senses", "noca")
FIVE_CONTROLS = (
    "separation_of_authority",
    "observation_bound_actions",
    "reconciliation_instead_of_replay",
    "exact_call_approvals",
    "evidence_gated_completion",
)
_SECRET_LITERAL_RE = re.compile(
    r"(?i)(?:sk-[a-z0-9_-]{16,}|ghp_[a-z0-9]{20,}|github_pat_[a-z0-9_]{20,}|"
    r"AIza[0-9A-Za-z_-]{20,}|xox[baprs]-[a-z0-9-]{16,}|AKIA[0-9A-Z]{16}|"
    r"(?:api[_-]?key|auth[_-]?token|bearer|password|client[_-]?secret)\s*[:=]\s*['\"]?[^\s'\"]{8,})"
)
_MUTATING_CUA_ACTIONS = frozenset({
    "click",
    "double_click",
    "right_click",
    "move",
    "drag",
    "scroll",
    "type_text",
    "press_key",
    "set_value",
    "select_text",
    "perform_secondary_action",
    "write",
    "delete",
    "execute",
})
CANONICAL_ACTIONS = (
    "list_apps",
    "get_window_state",
    "get_accessibility_tree",
    "click",
    "double_click",
    "right_click",
    "move",
    "drag",
    "scroll",
    "type_text",
    "press_key",
    "set_value",
    "select_text",
    "perform_secondary_action",
    "wait",
    "screenshot",
)
KINETIC_FORMATS = ("horizontal", "vertical")
KINETIC_STAGES = (
    "setup",
    "research",
    "script",
    "voice",
    "storyboard",
    "sections",
    "join",
    "export",
)

_CJK_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]")


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _cua_dir(omni_home: Optional[Path] = None) -> Path:
    root = Path(omni_home) if omni_home is not None else get_omni_home()
    d = root / "cua"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _consent_path(omni_home: Optional[Path] = None) -> Path:
    return _cua_dir(omni_home) / "consent.json"


def _events_path(omni_home: Optional[Path] = None) -> Path:
    return _cua_dir(omni_home) / "events.jsonl"


def _sessions_path(omni_home: Optional[Path] = None) -> Path:
    return _cua_dir(omni_home) / "window_state.json"


def _normalize_app_id(app_id: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9._-]+", "_", str(app_id or "").strip().lower()).strip("_")
    return cleaned


def _bounds_signature(bounds: Optional[Mapping[str, Any]]) -> str:
    if not isinstance(bounds, Mapping):
        return ""
    norm = {
        "x": int(bounds.get("x", 0)),
        "y": int(bounds.get("y", 0)),
        "width": int(bounds.get("width", 0)),
        "height": int(bounds.get("height", 0)),
    }
    raw = json.dumps(norm, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def _contains_cjk(text: str) -> bool:
    return bool(_CJK_RE.search(str(text or "")))


def _append_cua_event(
    event_type: str,
    payload: Mapping[str, Any],
    *,
    omni_home: Optional[Path] = None,
) -> Dict[str, Any]:
    record = {
        "ts": _utc_now(),
        "event": event_type,
        "payload": dict(payload),
    }
    ep = _events_path(omni_home)
    with ep.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    return record


def _find_noca_assets(
    *,
    env: Optional[Mapping[str, str]] = None,
    omni_home: Optional[Path] = None,
) -> Dict[str, Any]:
    """Locate NVIDIA NOCA CLI, agent, controllers, OpenShell, Cosign, Multipass & Chromium dynamically."""
    import importlib.util as _iu

    env_map = dict(os.environ if env is None else env)
    noca_cli = shutil.which("noca") or shutil.which("noca.exe") or shutil.which("noca.cmd")
    noca_agent_cli = shutil.which("noca-agent") or shutil.which("noca-agent.exe") or shutil.which("noca-agent.cmd")
    openshell_bin = shutil.which("openshell") or shutil.which("openshell.exe") or shutil.which("openshell.cmd")
    cosign_bin = env_map.get("NOCA_COSIGN_BIN") or shutil.which("cosign") or shutil.which("cosign.exe") or ""
    multipass_bin = shutil.which("multipass") or shutil.which("multipass.exe") or ""
    docker_bin = shutil.which("docker") or shutil.which("docker.exe") or ""
    wsl_bin = shutil.which("wsl") or shutil.which("wsl.exe") or ""

    openshell_py_sdk = False
    openshell_py_version: Optional[str] = None
    if _iu.find_spec("openshell") is not None:
        openshell_py_sdk = True
        try:
            import importlib.metadata as _md

            openshell_py_version = _md.version("openshell")
        except Exception:
            openshell_py_version = None

    search_roots: list[Path] = []
    if env_map.get("NOCA_HOME"):
        search_roots.append(Path(env_map["NOCA_HOME"]).expanduser())
    home_root = Path(omni_home) if omni_home is not None else get_omni_home()
    search_roots.append(home_root / "integrations" / "noca")
    if noca_cli:
        cli_path = Path(noca_cli).resolve()
        search_roots.append(cli_path.parent)
        if cli_path.suffix.lower() in (".cmd", ".bat") and cli_path.is_file():
            try:
                shim_txt = cli_path.read_text(encoding="utf-8", errors="ignore")
                m_tgt = re.search(r'"([^"]+noca(?:\.exe)?)"', shim_txt, re.IGNORECASE)
                if m_tgt:
                    tgt_parent = Path(m_tgt.group(1)).resolve().parent
                    if tgt_parent not in search_roots:
                        search_roots.append(tgt_parent)
            except OSError:
                pass

    controllers: Dict[str, str] = {}
    ctrl_names = ("computer_controller", "browser_controller", "terminal_controller")
    for cname in ctrl_names:
        found = shutil.which(cname) or shutil.which(f"{cname}.exe")
        if not found:
            for root in search_roots:
                if not root.is_dir():
                    continue
                for cand in (
                    root / f"{cname}.exe",
                    root / cname,
                    *sorted(root.glob(f"controllers-*/{cname}.exe")),
                    *sorted(root.glob(f"controllers-*/{cname}")),
                ):
                    if cand.is_file():
                        found = str(cand)
                        break
                if found:
                    break
        controllers[cname] = found or ""

    manifest_found = ""
    agent_image_digest = ""
    openshell_runtime_dir = ""
    for root in search_roots:
        if not root.is_dir():
            continue
        if not manifest_found:
            for cand in (root / "manifests" / "agent-image.json", root / "agent-image.json"):
                if cand.is_file():
                    manifest_found = str(cand)
                    try:
                        meta = json.loads(cand.read_text(encoding="utf-8"))
                        if isinstance(meta, dict):
                            agent_image_digest = str(meta.get("digest") or "")
                    except Exception:
                        pass
                    break
        if not openshell_runtime_dir:
            for cand in sorted(root.glob("openshell-*")):
                if cand.is_dir() and any(cand.glob("openshell*.tar.gz")):
                    openshell_runtime_dir = str(cand)
                    break

    if not noca_cli:
        for root in search_roots:
            for cand in (root / "noca.exe", root / "noca"):
                if cand.is_file():
                    noca_cli = str(cand)
                    break
            if noca_cli:
                break

    if not noca_agent_cli:
        for root in search_roots:
            for cand in (root / ".venv" / "Scripts" / "noca-agent.exe", root / ".venv" / "bin" / "noca-agent"):
                if cand.is_file():
                    noca_agent_cli = str(cand)
                    break
            if noca_agent_cli:
                break

    browser_root = env_map.get("NOCA_BROWSER_ROOT") or (r"C:\noca-browsers" if platform.system().lower() == "windows" else "")
    noca_chromium = ""
    if browser_root:
        chrome_cand = Path(browser_root) / "chromium" / "chrome-win" / "chrome.exe"
        if chrome_cand.is_file():
            noca_chromium = str(chrome_cand)

    ctrl_available = any(bool(v) for v in controllers.values())
    ctrl_count = sum(1 for v in controllers.values() if v)
    return {
        "available": bool(noca_cli or noca_agent_cli or ctrl_available),
        "cli_binary": noca_cli or "",
        "agent_binary": noca_agent_cli or "",
        "controllers": controllers,
        "controllers_available": ctrl_count,
        "controllers_total": len(ctrl_names),
        "noca_chromium": noca_chromium,
        "openshell_binary": openshell_bin or "",
        "openshell_python_sdk": openshell_py_sdk,
        "openshell_python_version": openshell_py_version,
        "openshell_runtime_dir": openshell_runtime_dir,
        "cosign_binary": cosign_bin,
        "multipass_binary": multipass_bin,
        "docker_binary": docker_bin,
        "wsl_binary": wsl_bin,
        "sandbox_readiness": {
            "controllers": f"{ctrl_count}/{len(ctrl_names)}",
            "docker": bool(docker_bin),
            "multipass": bool(multipass_bin),
            "openshell_cli": bool(openshell_bin),
            "openshell_sdk": openshell_py_sdk,
            "wsl": bool(wsl_bin),
        },
        "agent_image_manifest": manifest_found,
        "agent_image_digest": agent_image_digest,
        "transport": "https_controllers",
        "license": "Apache-2.0",
        "five_controls": list(FIVE_CONTROLS),
    }


def _discover_mcp_cua_backends(omni_home: Optional[Path] = None) -> Dict[str, Dict[str, Any]]:
    """Dynamically discover CUA/desktop/browser/sensory MCP backends from registry & host configs."""
    home_root = Path(omni_home) if omni_home is not None else get_omni_home()
    candidates = [
        home_root / "registry.json",
        Path.home() / ".gemini" / "antigravity" / "mcp_config.json",
        Path.home() / ".gemini" / "config" / "mcp_config.json",
    ]
    cua_terms = ("cua", "computer", "desktop", "browser", "senses", "sensory", "noca", "playwright", "chrome", "uia", "accessibility")
    discovered: Dict[str, Dict[str, Any]] = {}
    for cfg_path in candidates:
        if not cfg_path.is_file():
            continue
        try:
            data = json.loads(cfg_path.read_text(encoding="utf-8", errors="replace"))
        except Exception:
            continue
        if not isinstance(data, dict):
            continue
        servers = data.get("servers") or data.get("mcpServers") or {}
        if not isinstance(servers, dict):
            continue
        for srv_name, srv_cfg in servers.items():
            if not isinstance(srv_cfg, dict) or srv_cfg.get("disabled"):
                continue
            blob = f"{srv_name} {srv_cfg.get('description', '')} {' '.join(str(a) for a in (srv_cfg.get('args') or []))}".lower()
            if any(tok in blob for tok in cua_terms):
                if srv_name not in discovered:
                    discovered[str(srv_name)] = {
                        "source": str(cfg_path.name),
                        "command": str(srv_cfg.get("command") or srv_cfg.get("serverUrl") or srv_cfg.get("url") or ""),
                    }
    return discovered


def detect_cua_backends(
    *,
    env: Optional[Mapping[str, str]] = None,
    omni_home: Optional[Path] = None,
) -> Dict[str, Any]:
    """Detect all locally available Computer-Use 2.0 and Kinetic video backends."""
    env_map = dict(os.environ if env is None else env)
    cua_bin = shutil.which("cua-driver") or shutil.which("cua-driver.cmd") or shutil.which("cua-driver.exe")
    dsh_bin = shutil.which("dsh") or shutil.which("dsh.cmd")
    kinetic_bin = shutil.which("kinetic") or shutil.which("kinetic.cmd")
    ffmpeg_bin = shutil.which("ffmpeg")
    node_bin = shutil.which("node")
    agy_bin = shutil.which("agy") or shutil.which("agy.exe")
    omni_senses_bin = shutil.which("omni-senses") or shutil.which("omni-senses.cmd")
    browser_use_bin = shutil.which("browser-use") or shutil.which("browser-use.exe") or shutil.which("bu")
    noca_info = _find_noca_assets(env=env_map, omni_home=omni_home)
    discovered_mcp = _discover_mcp_cua_backends(omni_home=omni_home)

    chrome_canary = ""
    if platform.system().lower() == "windows":
        local_app = env_map.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        cand = Path(local_app) / "Google" / "Chrome SxS" / "Application" / "chrome.exe"
        if cand.is_file():
            chrome_canary = str(cand)

    cua_py_sdk = False
    cua_py_version = None
    try:
        import importlib.metadata as _md

        cua_py_version = _md.version("cua-driver")
        cua_py_sdk = True
    except Exception:
        cua_py_sdk = False

    has_gemini_key = bool(env_map.get("GEMINI_API_KEY") or env_map.get("GOOGLE_API_KEY"))
    has_deepseek_key = bool(env_map.get("DEEPSEEK_API_KEY"))
    has_elevenlabs_key = bool(env_map.get("ELEVENLABS_API_KEY"))

    cfg = load_config(omni_home=omni_home)
    cua_cfg = cfg.get("cua_driver", {}) if isinstance(cfg, dict) else {}
    default_consent = str(env_map.get("DSH_CUA_CONSENT") or cua_cfg.get("consent_mode") or "elicit").lower()
    if default_consent not in CONSENT_MODES:
        default_consent = "elicit"

    # Choose optimal default backend order: background-first native Cua Driver > DSH > OmniSenses
    recommended_backend = "omni_senses"
    if cua_bin or cua_py_sdk:
        recommended_backend = "cua_driver"
    elif dsh_bin:
        recommended_backend = "deepseek_cua"

    return {
        "ok": True,
        "platform": platform.system().lower(),
        "recommended_backend": recommended_backend,
        "consent_mode": default_consent,
        "backends": {
            "cua_driver": {
                "available": bool(cua_bin or cua_py_sdk),
                "binary": cua_bin or "",
                "python_sdk": cua_py_sdk,
                "python_sdk_version": cua_py_version,
                "transport": "stdio_mcp_or_sdk",
                "background_first": True,
            },
            "deepseek_harness_cua": {
                "available": bool(dsh_bin),
                "binary": dsh_bin or "",
                "api_key_present": has_deepseek_key,
                "mcp_args": ["--profile", "cua-mcp"],
                "consent_env": default_consent,
            },
            "gemini_cua": {
                "available": bool(has_gemini_key or agy_bin),
                "api_key_present": has_gemini_key,
                "agy_cli": agy_bin or "",
                "coordinate_grid": "normalized_0_999",
            },
            "omni_senses": {
                "available": bool(omni_senses_bin),
                "binary": omni_senses_bin or "",
                "capabilities": ["uia", "ocr", "dhash", "scan_code_motor"],
            },
            "browser_use": {
                "available": bool(browser_use_bin),
                "binary": browser_use_bin or "",
                "chrome_canary": chrome_canary,
            },
            "noca": noca_info,
        },
        "discovered_mcp_backends": discovered_mcp,
        "discovered_mcp_count": len(discovered_mcp),
        "kinetic_studio": {
            "available": bool(kinetic_bin and node_bin and ffmpeg_bin),
            "kinetic_binary": kinetic_bin or "",
            "node_binary": node_bin or "",
            "ffmpeg_binary": ffmpeg_bin or "",
            "elevenlabs_key_present": has_elevenlabs_key,
            "voice_fallback": "silent_or_local_recording" if not has_elevenlabs_key else "elevenlabs",
        },
    }


def _load_consent_store(omni_home: Optional[Path] = None) -> Dict[str, Any]:
    cp = _consent_path(omni_home)
    if cp.is_file():
        try:
            data = json.loads(cp.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data.setdefault("default_mode", "elicit")
                data.setdefault("apps", {})
                return data
        except Exception:
            pass
    return {"default_mode": "elicit", "apps": {}}


def _save_consent_store(store: Mapping[str, Any], omni_home: Optional[Path] = None) -> None:
    cp = _consent_path(omni_home)
    cp.write_text(json.dumps(dict(store), indent=2, sort_keys=True) + "\n", encoding="utf-8")


def list_app_consents(*, omni_home: Optional[Path] = None) -> Dict[str, Any]:
    """Return current default consent mode and all per-application CUA grants."""
    store = _load_consent_store(omni_home=omni_home)
    return {
        "ok": True,
        "default_mode": store.get("default_mode", "elicit"),
        "apps": store.get("apps", {}),
        "count": len(store.get("apps", {})),
    }


def set_app_consent(
    app_id: str,
    decision: str,
    *,
    reason: str = "",
    omni_home: Optional[Path] = None,
) -> Dict[str, Any]:
    """Grant, deny, elicit, or revoke per-application CUA access (DSH ctx.cuaAccess model)."""
    norm_app = _normalize_app_id(app_id)
    if not norm_app:
        return {"ok": False, "error": "app_id is required"}
    dec = str(decision or "").strip().lower()
    if dec not in ("allow", "deny", "elicit", "revoke"):
        return {"ok": False, "error": f"Invalid decision '{decision}'; expected allow|deny|elicit|revoke"}

    store = _load_consent_store(omni_home=omni_home)
    apps = dict(store.get("apps", {}))
    if dec == "revoke":
        removed = apps.pop(norm_app, None) is not None
        store["apps"] = apps
        _save_consent_store(store, omni_home=omni_home)
        _append_cua_event(
            "cua/consent-revoked",
            {"app_id": norm_app, "removed": removed, "reason": reason},
            omni_home=omni_home,
        )
        return {"ok": True, "app_id": norm_app, "decision": "revoked", "removed": removed}

    entry = {"decision": dec, "updated_at": _utc_now(), "reason": str(reason or "").strip()}
    apps[norm_app] = entry
    store["apps"] = apps
    _save_consent_store(store, omni_home=omni_home)
    _append_cua_event(
        "cua/consent-updated",
        {"app_id": norm_app, "decision": dec, "reason": entry["reason"]},
        omni_home=omni_home,
    )
    return {"ok": True, "app_id": norm_app, **entry}


def check_app_consent(
    app_id: str,
    *,
    consent_mode_override: Optional[str] = None,
    omni_home: Optional[Path] = None,
) -> Dict[str, Any]:
    """Evaluate effective CUA consent verdict for an application before action dispatch."""
    norm_app = _normalize_app_id(app_id)
    if not norm_app:
        return {"ok": False, "error": "app_id is required"}

    store = _load_consent_store(omni_home=omni_home)
    apps = store.get("apps", {})
    if norm_app in apps and isinstance(apps[norm_app], dict):
        dec = str(apps[norm_app].get("decision", "elicit"))
        return {
            "ok": True,
            "app_id": norm_app,
            "decision": dec,
            "allowed": dec == "allow",
            "requires_user_prompt": dec == "elicit",
            "source": "app_override",
        }

    mode = str(consent_mode_override or os.environ.get("DSH_CUA_CONSENT") or store.get("default_mode") or "elicit").lower()
    if mode not in CONSENT_MODES:
        mode = "elicit"
    return {
        "ok": True,
        "app_id": norm_app,
        "decision": mode,
        "allowed": mode == "allow",
        "requires_user_prompt": mode == "elicit",
        "source": "default_policy",
    }


def record_window_observation(
    session_id: str,
    app_id: str,
    *,
    window_id: str,
    bounds: Mapping[str, Any],
    screenshot_id: str = "",
    element_tokens: Optional[Sequence[str]] = None,
    omni_home: Optional[Path] = None,
) -> Dict[str, Any]:
    """Record latest window bounds, screenshot_id, and element_tokens for WINDOW_CHANGED checks."""
    sid = str(session_id or "default").strip() or "default"
    sp = _sessions_path(omni_home)
    state: Dict[str, Any] = {}
    if sp.is_file():
        try:
            loaded = json.loads(sp.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                state = loaded
        except Exception:
            state = {}

    b_sig = _bounds_signature(bounds)
    sc_id = str(screenshot_id or "").strip() or f"shot-{b_sig[:8]}"
    entry = {
        "session_id": sid,
        "app_id": _normalize_app_id(app_id),
        "window_id": str(window_id),
        "bounds": {
            "x": int(bounds.get("x", 0)),
            "y": int(bounds.get("y", 0)),
            "width": int(bounds.get("width", 0)),
            "height": int(bounds.get("height", 0)),
        },
        "bounds_hash": b_sig,
        "screenshot_id": sc_id,
        "element_tokens": [str(t) for t in (element_tokens or [])][:256],
        "observed_at": _utc_now(),
    }
    state[sid] = entry
    sp.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return {"ok": True, **entry}


def plan_cua_action(
    app_id: str,
    action: str,
    *,
    element_token: Optional[str] = None,
    x: Optional[int] = None,
    y: Optional[int] = None,
    text: Optional[str] = None,
    key: Optional[str] = None,
    hold_ms: int = 0,
    window_bounds: Optional[Mapping[str, Any]] = None,
    screenshot_id: Optional[str] = None,
    session_id: str = "default",
    consent_mode: Optional[str] = None,
    omni_home: Optional[Path] = None,
) -> Dict[str, Any]:
    """Plan a background-first Computer-Use 2.0 action with consent + WINDOW_CHANGED invariants."""
    act = str(action or "").strip().lower()
    if act not in CANONICAL_ACTIONS:
        return {"ok": False, "error": f"Unsupported action '{action}'; valid: {', '.join(CANONICAL_ACTIONS)}"}

    norm_app = _normalize_app_id(app_id)
    if not norm_app:
        return {"ok": False, "error": "app_id is required"}

    # 1. Per-app consent gate (observation actions still check consent unless read-only list_apps)
    consent = check_app_consent(norm_app, consent_mode_override=consent_mode, omni_home=omni_home)
    if act != "list_apps":
        if consent["decision"] == "deny":
            return {
                "ok": False,
                "error_code": "CONSENT_DENIED",
                "error": f"CUA access to '{norm_app}' is denied by policy.",
                "consent": consent,
            }
        if consent["decision"] == "elicit":
            return {
                "ok": False,
                "error_code": "CONSENT_REQUIRED",
                "error": f"User approval required before dispatching '{act}' to '{norm_app}' (set DSH_CUA_CONSENT=allow or grant via omni-cua consent).",
                "consent": consent,
            }

    # 2. Background-first action ladder
    has_token = bool(str(element_token or "").strip())
    has_coords = x is not None and y is not None
    coord_actions = {"click", "double_click", "right_click", "move", "drag", "scroll"}

    if has_token:
        tier = "tier1_background_accessibility"
        steals_focus = False
    elif act in ("set_value", "select_text", "perform_secondary_action"):
        tier = "tier2_semantic_control"
        steals_focus = False
    elif act in ("list_apps", "get_window_state", "get_accessibility_tree", "screenshot", "wait"):
        tier = "tier0_observation"
        steals_focus = False
    elif has_coords:
        tier = "tier3_coordinate_fallback"
        steals_focus = True
    elif act in ("type_text", "press_key"):
        tier = "tier2_keyboard_input"
        steals_focus = False
    else:
        return {
            "ok": False,
            "error_code": "TARGET_REQUIRED",
            "error": f"Action '{act}' requires an element_token (preferred background target) or verified (x, y) coordinates.",
        }

    # 3. Strict WINDOW_CHANGED / SCREENSHOT_REQUIRED invariant on coordinate fallbacks
    if tier == "tier3_coordinate_fallback" and act in coord_actions:
        sp = _sessions_path(omni_home)
        recorded: Optional[Dict[str, Any]] = None
        if sp.is_file():
            try:
                loaded = json.loads(sp.read_text(encoding="utf-8"))
                if isinstance(loaded, dict) and isinstance(loaded.get(session_id), dict):
                    recorded = loaded[session_id]
            except Exception:
                recorded = None

        if recorded is None:
            return {
                "ok": False,
                "error_code": "SCREENSHOT_REQUIRED",
                "error": "Coordinate fallback requires a prior window observation/screenshot for this session.",
            }
        if screenshot_id and screenshot_id != recorded.get("screenshot_id"):
            return {
                "ok": False,
                "error_code": "SCREENSHOT_REQUIRED",
                "error": f"Stale screenshot_id '{screenshot_id}'; latest observed is '{recorded.get('screenshot_id')}'.",
            }
        if window_bounds is not None:
            live_hash = _bounds_signature(window_bounds)
            if live_hash != recorded.get("bounds_hash"):
                return {
                    "ok": False,
                    "error_code": "WINDOW_CHANGED",
                    "error": "Window geometry changed since last screenshot; re-observe get_window_state before coordinate input.",
                    "expected_bounds_hash": recorded.get("bounds_hash"),
                    "actual_bounds_hash": live_hash,
                }

    # 4. CJK clipboard routing for type_text (DeepSeek / DSH invariant)
    input_method = "direct"
    if act == "type_text" and text is not None and _contains_cjk(text):
        input_method = "clipboard_paste_cjk"

    coords_dict: Optional[Dict[str, int]] = {"x": int(x), "y": int(y)} if (x is not None and y is not None) else None
    plan = {
        "ok": True,
        "app_id": norm_app,
        "action": act,
        "tier": tier,
        "background_first": not steals_focus,
        "steals_focus": steals_focus,
        "element_token": str(element_token or "") or None,
        "coordinates": coords_dict,
        "text_length": len(text) if text is not None else 0,
        "input_method": input_method,
        "key": key,
        "hold_ms": max(0, int(hold_ms)),
        "consent": consent,
    }
    _append_cua_event(
        "cua/operation-submit",
        {
            "app_id": norm_app,
            "action": act,
            "tier": tier,
            "background_first": not steals_focus,
            "input_method": input_method,
        },
        omni_home=omni_home,
    )
    return plan


def evaluate_cua_five_controls(
    app_id: str,
    action: str,
    *,
    payload: Optional[Mapping[str, Any]] = None,
    state_id: Optional[str] = None,
    expected_state_id: Optional[str] = None,
    window_bounds: Optional[Mapping[str, Any]] = None,
    expected_bounds_hash: Optional[str] = None,
    previous_attempt_status: Optional[str] = None,
    reconciled: bool = False,
    require_approval: bool = False,
    approved_fingerprint: Optional[str] = None,
    sandbox_isolated: bool = True,
    claiming_completion: bool = False,
    evidence_refs: Optional[Sequence[str]] = None,
    omni_home: Optional[Path] = None,
) -> Dict[str, Any]:
    """Deterministically enforce NVIDIA NOCA's Five Controls outside the model.

    Controls evaluated:
    1. ``separation_of_authority`` — reject credential literals in payloads and verify isolation.
    2. ``observation_bound_actions`` — bind mutating/coordinate actions to a fresh matching ``state_id`` / bounds.
    3. ``reconciliation_instead_of_replay`` — block blind replay after timeout/ambiguous outcomes.
    4. ``exact_call_approvals`` — match approvals against canonical SHA-256 ``action_fingerprint``.
    5. ``evidence_gated_completion`` — require recorded evidence refs before declaring completion.
    """
    norm_app = _normalize_app_id(app_id)
    act = str(action or "").strip().lower()
    if not norm_app:
        return {"ok": False, "error": "app_id is required"}
    if not act:
        return {"ok": False, "error": "action is required"}

    body_dict = dict(payload) if isinstance(payload, Mapping) else {}
    canonical_call = {
        "app_id": norm_app,
        "action": act,
        "payload": body_dict,
    }
    action_fingerprint = hashlib.sha256(
        json.dumps(canonical_call, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    ).hexdigest()

    controls: Dict[str, Dict[str, str]] = {}
    blocked_by: list[str] = []

    # 1. Separation of Authority
    serialized_payload = json.dumps(body_dict, ensure_ascii=False)
    has_secret_literal = bool(_SECRET_LITERAL_RE.search(serialized_payload))
    if has_secret_literal:
        controls["separation_of_authority"] = {
            "status": "fail",
            "reason": "Credential literal detected in action payload; pass *_ref or *_file indirection via the host router instead.",
        }
        blocked_by.append("separation_of_authority")
    elif not sandbox_isolated:
        controls["separation_of_authority"] = {
            "status": "fail",
            "reason": "Action is not running under an isolated agent/controller boundary (sandbox_isolated=false).",
        }
        blocked_by.append("separation_of_authority")
    else:
        controls["separation_of_authority"] = {
            "status": "pass",
            "reason": "No literal credentials in payload and host/sandbox boundary is isolated.",
        }

    # 2. Observation-Bound Actions
    if act in _MUTATING_CUA_ACTIONS:
        sid = str(state_id or "").strip()
        exp_sid = str(expected_state_id or "").strip()
        live_bhash = _bounds_signature(window_bounds) if window_bounds is not None else ""
        exp_bhash = str(expected_bounds_hash or "").strip()
        if not sid:
            controls["observation_bound_actions"] = {
                "status": "fail",
                "reason": f"Mutating action '{act}' requires a fresh observation state_id.",
            }
            blocked_by.append("observation_bound_actions")
        elif exp_sid and sid != exp_sid:
            controls["observation_bound_actions"] = {
                "status": "fail",
                "reason": f"Stale state_id '{sid}' does not match latest observation '{exp_sid}'.",
            }
            blocked_by.append("observation_bound_actions")
        elif exp_bhash and live_bhash and live_bhash != exp_bhash:
            controls["observation_bound_actions"] = {
                "status": "fail",
                "reason": f"Window geometry changed (expected bounds_hash={exp_bhash}, got={live_bhash}).",
            }
            blocked_by.append("observation_bound_actions")
        else:
            controls["observation_bound_actions"] = {
                "status": "pass",
                "reason": f"Action bound to verified observation state_id='{sid}'.",
            }
    else:
        controls["observation_bound_actions"] = {
            "status": "not_applicable",
            "reason": f"Read-only or non-mutating action '{act}'.",
        }

    # 3. Reconciliation Instead of Replay
    prev = str(previous_attempt_status or "").strip().lower()
    if prev in ("timeout", "ambiguous", "unknown", "interrupted", "network_error"):
        if not reconciled:
            controls["reconciliation_instead_of_replay"] = {
                "status": "fail",
                "reason": f"Prior attempt ended as '{prev}'; reconcile live target state before retrying instead of blind replay.",
            }
            blocked_by.append("reconciliation_instead_of_replay")
        else:
            controls["reconciliation_instead_of_replay"] = {
                "status": "pass",
                "reason": f"Prior '{prev}' state explicitly reconciled before retry.",
            }
    else:
        controls["reconciliation_instead_of_replay"] = {
            "status": "pass",
            "reason": "No ambiguous prior attempt pending reconciliation.",
        }

    # 4. Exact-Call Approvals
    if require_approval:
        appr = str(approved_fingerprint or "").strip().lower()
        if not appr:
            controls["exact_call_approvals"] = {
                "status": "fail",
                "reason": f"Approval required for exact call fingerprint '{action_fingerprint}'.",
            }
            blocked_by.append("exact_call_approvals")
        elif appr != action_fingerprint:
            controls["exact_call_approvals"] = {
                "status": "fail",
                "reason": f"Approval fingerprint mismatch (approved={appr[:12]}..., actual={action_fingerprint[:12]}...).",
            }
            blocked_by.append("exact_call_approvals")
        else:
            controls["exact_call_approvals"] = {
                "status": "pass",
                "reason": "Exact SHA-256 call fingerprint matches approved action.",
            }
    else:
        controls["exact_call_approvals"] = {
            "status": "not_applicable",
            "reason": "Exact-call approval gate not required for this action.",
        }

    # 5. Evidence-Gated Completion
    if claiming_completion:
        clean_refs = [str(r).strip() for r in (evidence_refs or []) if str(r).strip()]
        if not clean_refs:
            controls["evidence_gated_completion"] = {
                "status": "fail",
                "reason": "Completion claim rejected: at least one recorded evidence reference is required.",
            }
            blocked_by.append("evidence_gated_completion")
        else:
            controls["evidence_gated_completion"] = {
                "status": "pass",
                "reason": f"Completion supported by {len(clean_refs)} recorded evidence reference(s).",
            }
    else:
        controls["evidence_gated_completion"] = {
            "status": "not_applicable",
            "reason": "Not a task completion claim.",
        }

    verdict = "ALLOW" if not blocked_by else "BLOCK"
    result: Dict[str, Any] = {
        "ok": verdict == "ALLOW",
        "verdict": verdict,
        "app_id": norm_app,
        "action": act,
        "action_fingerprint": action_fingerprint,
        "blocked_by": blocked_by,
        "controls": controls,
        "framework": "NVIDIA NOCA Five Controls (Apache-2.0 clean-room policy engine)",
    }
    _append_cua_event(
        "cua/five-controls-eval",
        {
            "app_id": norm_app,
            "action": act,
            "verdict": verdict,
            "blocked_by": blocked_by,
            "action_fingerprint": action_fingerprint,
        },
        omni_home=omni_home,
    )
    return result


def translate_cua_action(
    target_provider: str,
    action: str,
    *,
    element_token: Optional[str] = None,
    x: Optional[int] = None,
    y: Optional[int] = None,
    viewport_width: int = 1920,
    viewport_height: int = 1080,
    text: Optional[str] = None,
    key: Optional[str] = None,
    hold_ms: int = 0,
    state_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Translate a canonical Omni CUA action into Cua Driver, Gemini CUA (0..999), or DeepSeek CUA schema."""
    prov = str(target_provider or "").strip().lower()
    if prov == "gemini":
        prov = "gemini_cua"
    is_dynamic_mcp = prov.startswith("mcp:") and len(prov) > 4
    if prov not in SUPPORTED_PROVIDERS and not is_dynamic_mcp:
        return {"ok": False, "error": f"Unknown provider '{target_provider}'; valid: {', '.join(SUPPORTED_PROVIDERS)} or mcp:<server>"}
    act = str(action or "").strip().lower()
    if act not in CANONICAL_ACTIONS:
        return {"ok": False, "error": f"Unknown action '{action}'"}

    if is_dynamic_mcp:
        server_name = prov[4:].strip()
        dyn_args: Dict[str, Any] = {"action": act}
        if element_token:
            dyn_args["element_token"] = element_token
        if x is not None and y is not None:
            dyn_args["x"] = int(x)
            dyn_args["y"] = int(y)
        if text is not None:
            dyn_args["text"] = text
        if key is not None:
            dyn_args["key"] = key
        if state_id:
            dyn_args["state_id"] = state_id
        if hold_ms > 0:
            dyn_args["hold_ms"] = int(hold_ms)
        return {
            "ok": True,
            "provider": prov,
            "coordinate_space": "dynamic_mcp_backend",
            "payload": {"mcp_server": server_name, "method": "tools/call", "arguments": dyn_args},
        }

    vw = max(1, int(viewport_width))
    vh = max(1, int(viewport_height))

    if prov == "gemini_cua":
        # Gemini Computer Use uses normalized 0..999 grid coordinates
        gx = None if x is None else max(0, min(999, round((int(x) / vw) * 999)))
        gy = None if y is None else max(0, min(999, round((int(y) / vh) * 999)))
        gemini_map = {
            "click": "click_at",
            "double_click": "double_click_at",
            "right_click": "right_click_at",
            "move": "hover_at",
            "type_text": "type_text_at",
            "press_key": "key_combination",
            "scroll": "scroll_at",
            "wait": "wait_5_seconds",
            "screenshot": "screenshot",
        }
        payload: Dict[str, Any] = {"name": gemini_map.get(act, act), "args": {}}
        if gx is not None and gy is not None:
            payload["args"]["x"] = gx
            payload["args"]["y"] = gy
        if text is not None:
            payload["args"]["text"] = text
        if key is not None:
            payload["args"]["keys"] = key
        return {"ok": True, "provider": prov, "coordinate_space": "normalized_0_999", "payload": payload}

    if prov == "deepseek_cua":
        payload = {"tool": f"computer_use_{act}", "arguments": {}}
        if element_token:
            payload["arguments"]["element_token"] = element_token
        if x is not None and y is not None:
            payload["arguments"]["x"] = int(x)
            payload["arguments"]["y"] = int(y)
        if text is not None:
            payload["arguments"]["text"] = text
            if _contains_cjk(text):
                payload["arguments"]["use_clipboard"] = True
        if key is not None:
            payload["arguments"]["key"] = key
        if hold_ms > 0:
            payload["arguments"]["holdMs"] = int(hold_ms)
        return {"ok": True, "provider": prov, "coordinate_space": "window_or_screenshot_px", "payload": payload}

    if prov == "cua_driver":
        payload = {"method": act, "params": {}}
        if element_token:
            payload["params"]["element_token"] = element_token
            payload["params"]["background"] = True
        elif x is not None and y is not None:
            payload["params"]["x"] = int(x)
            payload["params"]["y"] = int(y)
        if text is not None:
            payload["params"]["text"] = text
        if key is not None:
            payload["params"]["key"] = key
        return {"ok": True, "provider": prov, "coordinate_space": "element_token_or_px", "payload": payload}

    if prov == "noca":
        sid = str(state_id or "").strip() or "<state_id>"
        if act == "screenshot":
            payload = {"service": "computer", "method": "GET", "path": "/screenshot/", "body": {}}
        elif act == "get_accessibility_tree":
            payload = {
                "service": "computer",
                "method": "POST",
                "path": "/accessibility/snapshot",
                "body": {"scope": {"type": "active_window"}, "view": "actionable", "retain": True},
            }
        elif act == "click" and x is not None and y is not None:
            payload = {
                "service": "computer",
                "method": "POST",
                "path": "/mouse/click",
                "body": {"state_id": sid, "target": {"point": {"space": "capture_px", "x": int(x), "y": int(y)}}},
            }
        elif act == "click" and element_token:
            payload = {
                "service": "computer",
                "method": "POST",
                "path": "/mouse/click",
                "body": {"state_id": sid, "target": {"ref": element_token}},
            }
        elif act == "scroll" and x is not None and y is not None:
            payload = {
                "service": "computer",
                "method": "POST",
                "path": "/mouse/scroll",
                "body": {
                    "state_id": sid,
                    "target": {"point": {"space": "capture_px", "x": int(x), "y": int(y)}},
                    "direction": "down",
                    "amount": 3,
                },
            }
        elif act == "type_text":
            payload = {
                "service": "computer",
                "method": "POST",
                "path": "/keyboard/type",
                "body": {"state_id": sid, "target": {"focused": True}, "text": str(text or "")},
            }
        elif act == "press_key":
            payload = {
                "service": "computer",
                "method": "POST",
                "path": "/keyboard/keyPress",
                "body": {"state_id": sid, "target": {"focused": True}, "key": str(key or "")},
            }
        else:
            payload = {
                "service": "computer",
                "method": "POST",
                "path": f"/{act}",
                "body": {"state_id": sid},
            }
        return {"ok": True, "provider": prov, "coordinate_space": "capture_px_or_accessibility_ref", "payload": payload}

    # omni_senses fallback
    return {
        "ok": True,
        "provider": prov,
        "coordinate_space": "win32_screen_px",
        "payload": {
            "action": act,
            "element_token": element_token,
            "x": x,
            "y": y,
            "text": text,
            "key": key,
        },
    }


def render_cua_mcp_configs(
    *,
    cua_driver_path: Optional[str] = None,
    dsh_path: Optional[str] = None,
    consent_mode: str = "elicit",
) -> Dict[str, Any]:
    """Generate clean, cross-platform stdio MCP config snippets for Cua Driver & DSH CUA."""
    c_bin = cua_driver_path or shutil.which("cua-driver") or "cua-driver"
    d_bin = dsh_path or shutil.which("dsh") or "dsh"
    mode = consent_mode if consent_mode in CONSENT_MODES else "elicit"
    return {
        "ok": True,
        "mcpServers": {
            "cua-driver": {
                "command": c_bin,
                "args": ["mcp"],
            },
            "dsh-cua": {
                "command": d_bin,
                "args": ["--profile", "cua-mcp"],
                "env": {"DSH_CUA_CONSENT": mode},
            },
        },
    }


def plan_kinetic_project(
    project_id: str,
    title: str,
    *,
    video_format: str = "horizontal",
    duration_seconds: int = 180,
    env: Optional[Mapping[str, str]] = None,
) -> Dict[str, Any]:
    """Validate and generate an execution plan for a Kinetic narrated motion-graphics video."""
    pid = re.sub(r"[^a-z0-9-]+", "", str(project_id or "").strip().lower())
    if not pid:
        return {"ok": False, "error": "project_id must contain lowercase letters, digits, or hyphens"}
    clean_title = str(title or "").strip()
    if not clean_title:
        return {"ok": False, "error": "title is required"}
    fmt = str(video_format or "horizontal").strip().lower()
    if fmt not in KINETIC_FORMATS:
        return {"ok": False, "error": f"Invalid format '{video_format}'; expected horizontal|vertical"}

    dur = max(15, min(3600, int(duration_seconds)))
    if fmt == "vertical":
        resolution = "1080x1920"
        aspect = "9:16"
        burn_captions = True
        recommended_sections = max(1, min(3, round(dur / 30)))
    else:
        resolution = "1920x1080"
        aspect = "16:9"
        burn_captions = False
        recommended_sections = max(2, round(dur / 45))

    detected = detect_cua_backends(env=env)["kinetic_studio"]
    new_argv = ["kinetic", "new", pid, "--title", clean_title]
    if fmt == "vertical":
        new_argv.extend(["--format", "vertical"])

    return {
        "ok": True,
        "project_id": pid,
        "title": clean_title,
        "format": fmt,
        "aspect_ratio": aspect,
        "resolution": resolution,
        "duration_seconds": dur,
        "recommended_sections": recommended_sections,
        "burn_captions": burn_captions,
        "project_dir_rel": f"kinetic/projects/{pid}",
        "stages": list(KINETIC_STAGES),
        "init_argv": new_argv,
        "preflight": detected,
    }


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="omni-cua",
        description="OmniSuite Computer-Use 2.0 (Cua Driver + Gemini + DeepSeek CUA) & Kinetic Video CLI",
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    p_det = sub.add_parser("detect", help="Detect Cua Driver, DeepSeek DSH, Gemini CUA, OmniSenses & Kinetic")
    p_det.add_argument("--json", action="store_true")

    p_plan = sub.add_parser("plan", help="Plan a background-first CUA action with consent & WINDOW_CHANGED checks")
    p_plan.add_argument("--app", required=True)
    p_plan.add_argument("--action", required=True)
    p_plan.add_argument("--element-token")
    p_plan.add_argument("--x", type=int)
    p_plan.add_argument("--y", type=int)
    p_plan.add_argument("--text")
    p_plan.add_argument("--key")
    p_plan.add_argument("--hold-ms", type=int, default=0)
    p_plan.add_argument("--consent-mode", choices=CONSENT_MODES)
    p_plan.add_argument("--session", default="default")
    p_plan.add_argument("--json", action="store_true")

    p_con = sub.add_parser("consent", help="List or update per-app CUA consent policy")
    p_con.add_argument("--app")
    p_con.add_argument("--decision", choices=("allow", "deny", "elicit", "revoke"))
    p_con.add_argument("--reason", default="")
    p_con.add_argument("--json", action="store_true")

    p_tr = sub.add_parser("translate", help="Translate canonical CUA action to provider schema")
    p_tr.add_argument("--provider", required=True, help=f"Target provider ({', '.join(SUPPORTED_PROVIDERS)}, or mcp:<server>)")
    p_tr.add_argument("--action", required=True)
    p_tr.add_argument("--element-token")
    p_tr.add_argument("--x", type=int)
    p_tr.add_argument("--y", type=int)
    p_tr.add_argument("--width", type=int, default=1920)
    p_tr.add_argument("--height", type=int, default=1080)
    p_tr.add_argument("--text")
    p_tr.add_argument("--key")
    p_tr.add_argument("--hold-ms", type=int, default=0)
    p_tr.add_argument("--state-id")
    p_tr.add_argument("--json", action="store_true")

    p_fc = sub.add_parser("five-controls", help="Evaluate NVIDIA NOCA Five Controls scope policy deterministically")
    p_fc.add_argument("--app", required=True)
    p_fc.add_argument("--action", required=True)
    p_fc.add_argument("--payload-json", default="{}")
    p_fc.add_argument("--state-id")
    p_fc.add_argument("--expected-state-id")
    p_fc.add_argument("--previous-status")
    p_fc.add_argument("--reconciled", action="store_true", default=False)
    p_fc.add_argument("--require-approval", action="store_true", default=False)
    p_fc.add_argument("--approved-fingerprint")
    p_fc.add_argument("--not-isolated", dest="sandbox_isolated", action="store_false", default=True)
    p_fc.add_argument("--claiming-completion", action="store_true", default=False)
    p_fc.add_argument("--evidence-ref", action="append", default=[])
    p_fc.add_argument("--json", action="store_true")

    p_mcp = sub.add_parser("mcp-config", help="Render stdio MCP config for cua-driver and dsh-cua")
    p_mcp.add_argument("--consent-mode", default="elicit", choices=CONSENT_MODES)
    p_mcp.add_argument("--json", action="store_true")

    p_kin = sub.add_parser("kinetic-plan", help="Plan a Kinetic narrated motion-graphics video project")
    p_kin.add_argument("--id", required=True)
    p_kin.add_argument("--title", required=True)
    p_kin.add_argument("--format", default="horizontal", choices=KINETIC_FORMATS)
    p_kin.add_argument("--duration", type=int, default=180)
    p_kin.add_argument("--json", action="store_true")

    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    ns = parser.parse_args(argv)
    if ns.cmd == "detect":
        res = detect_cua_backends()
    elif ns.cmd == "plan":
        res = plan_cua_action(
            ns.app,
            ns.action,
            element_token=ns.element_token,
            x=ns.x,
            y=ns.y,
            text=ns.text,
            key=ns.key,
            hold_ms=ns.hold_ms,
            consent_mode=ns.consent_mode,
            session_id=ns.session,
        )
    elif ns.cmd == "consent":
        if ns.app and ns.decision:
            res = set_app_consent(ns.app, ns.decision, reason=ns.reason)
        else:
            res = list_app_consents()
    elif ns.cmd == "translate":
        res = translate_cua_action(
            ns.provider,
            ns.action,
            element_token=ns.element_token,
            x=ns.x,
            y=ns.y,
            viewport_width=ns.width,
            viewport_height=ns.height,
            text=ns.text,
            key=ns.key,
            hold_ms=ns.hold_ms,
            state_id=ns.state_id,
        )
    elif ns.cmd == "five-controls":
        try:
            parsed_payload = json.loads(ns.payload_json or "{}")
            if not isinstance(parsed_payload, dict):
                parsed_payload = {"value": parsed_payload}
        except json.JSONDecodeError as exc:
            print(json.dumps({"ok": False, "error": f"Invalid --payload-json: {exc}"}, indent=2))
            return 1
        res = evaluate_cua_five_controls(
            ns.app,
            ns.action,
            payload=parsed_payload,
            state_id=ns.state_id,
            expected_state_id=ns.expected_state_id,
            previous_attempt_status=ns.previous_status,
            reconciled=bool(ns.reconciled),
            require_approval=bool(ns.require_approval),
            approved_fingerprint=ns.approved_fingerprint,
            sandbox_isolated=bool(ns.sandbox_isolated),
            claiming_completion=bool(ns.claiming_completion),
            evidence_refs=ns.evidence_ref or None,
        )
    elif ns.cmd == "mcp-config":
        res = render_cua_mcp_configs(consent_mode=ns.consent_mode)
    elif ns.cmd == "kinetic-plan":
        res = plan_kinetic_project(ns.id, ns.title, video_format=ns.format, duration_seconds=ns.duration)
    else:
        res = {"ok": False, "error": f"Unknown command {ns.cmd}"}

    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
