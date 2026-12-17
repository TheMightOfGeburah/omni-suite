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
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from . import get_omni_home
from .config import load_config

CONSENT_MODES = ("elicit", "allow", "deny")
SUPPORTED_PROVIDERS = ("cua_driver", "gemini_cua", "deepseek_cua", "omni_senses")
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
        },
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

    plan = {
        "ok": True,
        "app_id": norm_app,
        "action": act,
        "tier": tier,
        "background_first": not steals_focus,
        "steals_focus": steals_focus,
        "element_token": str(element_token or "") or None,
        "coordinates": {"x": int(x), "y": int(y)} if has_coords else None,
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
) -> Dict[str, Any]:
    """Translate a canonical Omni CUA action into Cua Driver, Gemini CUA (0..999), or DeepSeek CUA schema."""
    prov = str(target_provider or "").strip().lower()
    if prov not in SUPPORTED_PROVIDERS:
        return {"ok": False, "error": f"Unknown provider '{target_provider}'; valid: {', '.join(SUPPORTED_PROVIDERS)}"}
    act = str(action or "").strip().lower()
    if act not in CANONICAL_ACTIONS:
        return {"ok": False, "error": f"Unknown action '{action}'"}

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
    p_tr.add_argument("--provider", required=True, choices=SUPPORTED_PROVIDERS)
    p_tr.add_argument("--action", required=True)
    p_tr.add_argument("--element-token")
    p_tr.add_argument("--x", type=int)
    p_tr.add_argument("--y", type=int)
    p_tr.add_argument("--width", type=int, default=1920)
    p_tr.add_argument("--height", type=int, default=1080)
    p_tr.add_argument("--text")
    p_tr.add_argument("--key")
    p_tr.add_argument("--hold-ms", type=int, default=0)
    p_tr.add_argument("--json", action="store_true")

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
