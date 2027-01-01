"""Portable composable MCP Profile Manager, Token Estimator, Zero-Spawn Cache Search,
and Cross-Client MCP Audit.

Pure Python >=3.10 stdlib, UTF-8, atomic writes via sibling temp file + ``os.replace``.
Never deletes user MCP servers, never mutates credentials/args/unrelated env vars,
and never logs, prints, persists, or returns secrets or env blocks.
"""

from __future__ import annotations

import argparse
import copy
import datetime as _dt
import json
import math
import os
import queue
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple, Union

try:
    import tomllib  # type: ignore[attr-defined]
except ImportError:  # Python 3.10 fallback
    tomllib = None  # type: ignore[assignment]

from . import __version__, configure_utf8_stdio, get_omni_home
from .token_reducer import estimate_tokens

META_GATEWAY_CORE_TOOLS: Tuple[str, ...] = (
    "omni_status",
    "omni_refresh",
    "omni_search_tools",
    "omni_describe_tool",
    "omni_call_tool",
)

GATEWAY_SERVER_NAMES: Tuple[str, ...] = ("omni-orchestrator", "omni-gateway")

PRE_DISABLED_SERVERS: Tuple[str, ...] = (
    "antimetal",
    "windsor",
)

META_GATEWAY_SERVERS: Tuple[str, ...] = (
    "omni-harness",
    "omni-memory",
    "omni-collaboration",
    "omni-orchestrator",
    "omni-gateway",
)

BASE_PROFILES: Dict[str, Dict[str, Any]] = {
    "meta-gateway": {
        "label": "Meta-Gateway (Leanest)",
        "description": (
            "Minimal core with omni-orchestrator/omni-gateway in compact 5-tool gateway "
            "mode for lazy on-demand discovery and execution of downstream MCP tools."
        ),
        "servers": META_GATEWAY_SERVERS,
        "all_servers": False,
        "default_compact_gateway": True,
    },
    "core-coding": {
        "label": "Core Coding (Recommended)",
        "description": (
            "Lean daily coding profile: meta-gateway core plus direct filesystem, "
            "shell, browser automation, and peer code-review servers."
        ),
        "servers": META_GATEWAY_SERVERS
        + (
            "filesystem",
            "omni-filesystem",
            "desktop-commander",
            "playwright",
            "omni-playwright",
            "github",
            "codex-code-review",
        ),
        "all_servers": False,
        "default_compact_gateway": True,
    },
    "desktop-cua": {
        "label": "Desktop CUA & Senses",
        "description": (
            "Computer-Use Agent profile enabling omni-senses, omni-commander, "
            "omni-harness, and omni-gateway alongside desktop and browser automation servers."
        ),
        "servers": META_GATEWAY_SERVERS
        + (
            "omni-senses",
            "omni-commander",
            "filesystem",
            "omni-filesystem",
            "desktop-commander",
            "playwright",
            "omni-playwright",
        ),
        "all_servers": False,
        "default_compact_gateway": True,
    },
    "full-parity": {
        "label": "Full Parity (All 5 Omni Native MCPs)",
        "description": (
            "Full Omni Suite native parity profile enabling all five built-in MCP servers "
            "(omni-gateway, omni-harness, omni-commander, omni-senses, omni-bridge) "
            "plus core coding and browser servers."
        ),
        "servers": META_GATEWAY_SERVERS
        + (
            "omni-commander",
            "omni-senses",
            "omni-bridge",
            "filesystem",
            "omni-filesystem",
            "desktop-commander",
            "playwright",
            "omni-playwright",
            "github",
            "codex-code-review",
        ),
        "all_servers": False,
        "default_compact_gateway": True,
    },
    "full-omni": {
        "label": "Full Omni (All Configured)",
        "description": (
            "All configured MCP servers enabled (excluding pre-disabled connectors), "
            "with full downstream tool aliases exposed."
        ),
        "servers": (),
        "all_servers": True,
        "default_compact_gateway": False,
    },
}

DEFAULT_DOMAIN_PACKS: Dict[str, Dict[str, Any]] = {
    "files-shell": {
        "label": "Files & Shell",
        "description": "Direct filesystem and terminal command servers.",
        "servers": ["filesystem", "omni-filesystem", "omni-commander", "desktop-commander", "shell"],
    },
    "desktop-cua": {
        "label": "Desktop CUA & Senses",
        "description": "Desktop vision, OCR, UI Automation, and stateful command servers.",
        "servers": ["omni-senses", "omni-commander", "desktop-commander"],
    },
    "web-browser": {
        "label": "Web & Browser",
        "description": "Playwright, Qualien QE gateway, Puppeteer, and Chrome DevTools automation.",
        "servers": ["playwright", "omni-playwright", "qualien-mcp", "chrome-devtools", "puppeteer", "fetch"],
    },
    "cross-device-remote": {
        "label": "Cross-Device Remote (Mobile / Web / Desktop)",
        "description": "Zero-install remote Streamable HTTP MCP connectors (Composio Connect) plus portable QE gateways.",
        "servers": ["composio-connect", "qualien-mcp", "omni-gateway", "omni-senses"],
    },
    "code-review": {
        "label": "Code Review & Git",
        "description": "Git, GitHub, GitLab, and peer code review servers.",
        "servers": ["git", "github", "gitlab", "codex-code-review", "codexless"],
    },
    "data-science": {
        "label": "Data & Analytics",
        "description": "SQL, notebooks, data visualization, and scientific research servers.",
        "servers": ["postgres", "sqlite", "bigquery", "notebooks", "visualization"],
    },
    "cloud-devops": {
        "label": "Cloud & DevOps",
        "description": "Docker, Kubernetes, Cloudflare, Vercel, and cloud management.",
        "servers": ["docker", "kubernetes", "cloudflare", "vercel", "cloudrun"],
    },
    "docs-office": {
        "label": "Docs & Productivity",
        "description": "Google Workspace, Notion, Linear, Slack, and office suites.",
        "servers": ["gdrive", "gdocs", "gsheets", "notion", "linear", "slack"],
    },
    "creative-media": {
        "label": "Creative & 3D Media",
        "description": "Blender, Aseprite, ComfyUI, Figma, and audio/media pipelines.",
        "servers": ["blender", "aseprite", "comfyui", "figma", "unity", "unreal"],
    },
    "memory-knowledge": {
        "label": "Memory & Knowledge",
        "description": "Knowledge graphs, vector memory, and documentation lookups.",
        "servers": ["memory", "omni-memory", "engram", "context7"],
    },
}


def _utc_now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _atomic_write_json(path: Path, data: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def detect_client_config_paths(
    home_dir: Optional[Union[str, Path]] = None,
    platform: Optional[str] = None,
) -> Dict[str, Path]:
    """Return standard MCP client configuration file paths for the active OS."""
    home = Path(home_dir).expanduser() if home_dir is not None else Path.home()
    plat = (platform or sys.platform).lower()

    if plat.startswith("win"):
        appdata = Path(os.environ.get("APPDATA", str(home / "AppData" / "Roaming")))
        if home_dir is not None:
            appdata = home / "AppData" / "Roaming"
        claude_desktop = appdata / "Claude" / "claude_desktop_config.json"
        dotconfig_opencode = home / ".config" / "opencode" / "opencode.json"
        opencode_cfg = (
            dotconfig_opencode
            if dotconfig_opencode.exists()
            else appdata / "opencode" / "opencode.json"
        )
    elif plat == "darwin":
        claude_desktop = home / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
        opencode_cfg = home / ".config" / "opencode" / "opencode.json"
    else:
        xdg = Path(os.environ.get("XDG_CONFIG_HOME", str(home / ".config")))
        if home_dir is not None:
            xdg = home / ".config"
        claude_desktop = xdg / "Claude" / "claude_desktop_config.json"
        opencode_cfg = xdg / "opencode" / "opencode.json"

    return {
        "antigravity": home / ".gemini" / "antigravity" / "mcp_config.json",
        "claude_desktop": claude_desktop,
        "claude_code": home / ".claude.json",
        "gemini_cli": home / ".gemini" / "settings.json",
        "codex": home / ".codex" / "config.toml",
        "opencode": opencode_cfg,
        "cursor": home / ".cursor" / "mcp.json",
        "hermes": home / ".hermes" / "config.yaml",
    }


def resolve_mcp_config_path(config_path: Optional[Union[str, Path]] = None) -> Path:
    """Resolve the target MCP JSON config path from arg, ``OMNI_MCP_CONFIG``, or client auto-detection."""
    if config_path is not None and str(config_path).strip():
        return Path(config_path).expanduser()
    env_cfg = os.environ.get("OMNI_MCP_CONFIG", "").strip()
    if env_cfg:
        return Path(env_cfg).expanduser()

    clients = detect_client_config_paths()
    for key in ("antigravity", "claude_desktop", "claude_code", "cursor", "gemini_cli", "opencode"):
        candidate = clients[key]
        if candidate.is_file():
            return candidate

    return get_omni_home() / "mcp_config.json"


def resolve_cache_dir(cache_dir: Optional[Union[str, Path]] = None) -> Path:
    """Resolve the cached MCP tool schema directory."""
    if cache_dir is not None and str(cache_dir).strip():
        return Path(cache_dir).expanduser()
    env_dir = os.environ.get("OMNI_MCP_CACHE_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser()
    ag_cache = Path.home() / ".gemini" / "antigravity" / "mcp"
    if ag_cache.is_dir():
        return ag_cache
    return get_omni_home() / "mcp_cache"


def _default_backup_path(config_path: Path) -> Path:
    return get_omni_home() / "backups" / f"{config_path.stem}.golden.backup.json"


def _profile_state_path() -> Path:
    return get_omni_home() / "state" / "mcp_profile_state.json"


def _load_json_safe(path: Path) -> Dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _extract_servers_dict(config_data: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
    for key in ("mcpServers", "mcp", "servers"):
        val = config_data.get(key)
        if isinstance(val, dict):
            return key, val
    return "mcpServers", {}


def load_domain_packs(configured_servers: Optional[Iterable[str]] = None) -> Dict[str, Dict[str, Any]]:
    """Load built-in generic domain packs merged with optional ``$OMNI_HOME/packs.json``
    plus a dynamic ``custom-other`` catch-all pack for unknown user servers.
    """
    packs: Dict[str, Dict[str, Any]] = copy.deepcopy(DEFAULT_DOMAIN_PACKS)
    user_packs_file = get_omni_home() / "packs.json"
    user_data = _load_json_safe(user_packs_file)
    raw_user_packs = user_data.get("packs", user_data) if isinstance(user_data, dict) else {}
    if isinstance(raw_user_packs, dict):
        for pack_name, spec in raw_user_packs.items():
            if isinstance(spec, list):
                packs[pack_name] = {
                    "label": pack_name,
                    "description": "User-defined custom domain pack.",
                    "servers": [str(s) for s in spec],
                }
            elif isinstance(spec, dict) and isinstance(spec.get("servers"), list):
                packs[pack_name] = {
                    "label": str(spec.get("label", pack_name)),
                    "description": str(spec.get("description", "User-defined custom domain pack.")),
                    "servers": [str(s) for s in spec["servers"]],
                }

    known: Set[str] = set()
    for base in BASE_PROFILES.values():
        known.update(base.get("servers", ()))
    for spec in packs.values():
        known.update(spec.get("servers", ()))

    custom_servers = sorted(s for s in (configured_servers or ()) if s not in known and s not in PRE_DISABLED_SERVERS)
    packs["custom-other"] = {
        "label": "Custom / Other Servers",
        "description": "Dynamic catch-all pack for user-configured servers not in built-in packs.",
        "servers": custom_servers,
    }
    return packs


def ensure_golden_backup(
    config_path: Optional[Union[str, Path]] = None,
    backup_path: Optional[Union[str, Path]] = None,
    *,
    force: bool = False,
) -> Dict[str, Any]:
    """Create a golden backup of the MCP config if one does not already exist."""
    cfg = resolve_mcp_config_path(config_path)
    bkp = Path(backup_path).expanduser() if backup_path is not None else _default_backup_path(cfg)

    if not cfg.is_file():
        return {"ok": False, "created": False, "config_path": str(cfg), "backup_path": str(bkp), "error": "config_not_found"}

    if bkp.is_file() and not force:
        return {"ok": True, "created": False, "config_path": str(cfg), "backup_path": str(bkp)}

    data = _load_json_safe(cfg)
    _atomic_write_json(bkp, data)
    return {"ok": True, "created": True, "config_path": str(cfg), "backup_path": str(bkp)}


def measure_server_tokens(
    server_name: str,
    server_cfg: Optional[Dict[str, Any]] = None,
    *,
    compact_gateway: bool = False,
    cache_dir: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Estimate tool schema prompt tokens for a single MCP server without spawning it."""
    _ = server_cfg
    cdir = resolve_cache_dir(cache_dir)
    srv_dir = cdir / server_name
    tool_files: List[Path] = []
    if srv_dir.is_dir():
        tool_files = sorted(p for p in srv_dir.glob("*.json") if p.is_file())

    if server_name in GATEWAY_SERVER_NAMES and compact_gateway:
        if tool_files:
            core_files = [p for p in tool_files if p.stem in META_GATEWAY_CORE_TOOLS]
            if core_files:
                total_tok = sum(estimate_tokens(p.read_text(encoding="utf-8", errors="replace")) for p in core_files)
                return {
                    "server": server_name,
                    "tool_count": len(core_files),
                    "estimated_tokens": total_tok,
                    "source": "cache_compact",
                }
        return {
            "server": server_name,
            "tool_count": len(META_GATEWAY_CORE_TOOLS),
            "estimated_tokens": 420,
            "source": "heuristic_compact",
        }

    if tool_files:
        total_tok = sum(estimate_tokens(p.read_text(encoding="utf-8", errors="replace")) for p in tool_files)
        return {
            "server": server_name,
            "tool_count": len(tool_files),
            "estimated_tokens": total_tok,
            "source": "cache",
        }

    # Check single-file catalog cache
    for catalog_candidate in (cdir / "tool_catalog_cache.json", get_omni_home() / "tool_catalog_cache.json"):
        if catalog_candidate.is_file():
            cat = _load_json_safe(catalog_candidate)
            srv_entry = cat.get("servers", cat).get(server_name) if isinstance(cat, dict) else None
            if isinstance(srv_entry, list):
                tok = estimate_tokens(json.dumps(srv_entry, ensure_ascii=False))
                return {
                    "server": server_name,
                    "tool_count": len(srv_entry),
                    "estimated_tokens": tok,
                    "source": "catalog_cache",
                }

    # Conservative deterministic fallback when uncached
    default_tok = 950 if server_name in GATEWAY_SERVER_NAMES else 650
    return {
        "server": server_name,
        "tool_count": 0,
        "estimated_tokens": default_tok,
        "source": "heuristic",
    }


def resolve_profile_servers(
    profile: str,
    packs: Optional[Sequence[str]] = None,
    all_configured: Optional[Iterable[str]] = None,
    *,
    compact_gateway: Optional[bool] = None,
) -> Dict[str, Any]:
    """Compute the enabled and disabled server sets for ``profile`` + optional ``packs``."""
    prof_key = (profile or "core-coding").strip().lower()
    if prof_key not in BASE_PROFILES:
        raise ValueError(f"Unknown profile '{profile}'. Valid profiles: {', '.join(BASE_PROFILES)}")

    spec = BASE_PROFILES[prof_key]
    configured = sorted(set(str(s) for s in (all_configured or ())))
    domain_packs = load_domain_packs(configured)
    pack_list = [p.strip().lower() for p in (packs or ()) if str(p).strip()]
    unknown_packs = [p for p in pack_list if p not in domain_packs]
    if unknown_packs:
        raise ValueError(f"Unknown pack(s): {', '.join(unknown_packs)}")

    use_compact = spec["default_compact_gateway"] if compact_gateway is None else bool(compact_gateway)

    if spec["all_servers"]:
        enabled_set = {s for s in configured if s not in PRE_DISABLED_SERVERS}
    else:
        wanted: Set[str] = set(spec["servers"])
        for p in pack_list:
            wanted.update(domain_packs[p]["servers"])
        if configured:
            enabled_set = {s for s in configured if s in wanted}
        else:
            enabled_set = set(wanted)

    disabled_set = {s for s in configured if s not in enabled_set}
    return {
        "profile": prof_key,
        "packs": pack_list,
        "compact_gateway": use_compact,
        "enabled": sorted(enabled_set),
        "disabled": sorted(disabled_set),
    }


def list_profiles(config_path: Optional[Union[str, Path]] = None) -> Dict[str, Any]:
    """Return available base profiles and domain packs (including dynamic ``custom-other``)."""
    cfg_path = resolve_mcp_config_path(config_path)
    cfg = _load_json_safe(cfg_path)
    _, servers = _extract_servers_dict(cfg)
    packs = load_domain_packs(servers.keys())

    profiles_out = {
        name: {
            "label": spec["label"],
            "description": spec["description"],
            "all_servers": spec["all_servers"],
            "default_compact_gateway": spec["default_compact_gateway"],
            "base_servers": list(spec["servers"]),
        }
        for name, spec in BASE_PROFILES.items()
    }
    return {
        "config_path": str(cfg_path),
        "configured_server_count": len(servers),
        "profiles": profiles_out,
        "packs": packs,
    }


def get_profile_status(
    config_path: Optional[Union[str, Path]] = None,
    cache_dir: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Inspect current enabled/disabled servers, gateway compaction mode, and token estimate."""
    cfg_path = resolve_mcp_config_path(config_path)
    cfg = _load_json_safe(cfg_path)
    _, servers = _extract_servers_dict(cfg)

    enabled: List[str] = []
    disabled: List[str] = []
    compact_gateway = False
    gateway_mode = "unknown"

    for name, entry in sorted(servers.items()):
        if not isinstance(entry, dict):
            continue
        is_disabled = bool(entry.get("disabled", False))
        if is_disabled:
            disabled.append(name)
        else:
            enabled.append(name)
        if name in GATEWAY_SERVER_NAMES:
            _raw_env = entry.get("env")
            env_map: Dict[str, Any] = _raw_env if isinstance(_raw_env, dict) else {}
            mode_val = str(env_map.get("OMNI_ORCHESTRATOR_MODE", "")).strip().lower()
            compact_val = str(env_map.get("OMNI_META_COMPACT", "")).strip()
            if mode_val:
                gateway_mode = mode_val
            if mode_val == "gateway" or compact_val == "1":
                compact_gateway = True

    per_server: Dict[str, Dict[str, Any]] = {}
    total_tokens = 0
    for name in enabled:
        m = measure_server_tokens(name, servers.get(name), compact_gateway=compact_gateway, cache_dir=cache_dir)
        per_server[name] = m
        total_tokens += int(m["estimated_tokens"])

    state_meta = _load_json_safe(_profile_state_path())
    active_profile = state_meta.get("active_profile")
    if not active_profile:
        if not servers:
            active_profile = "unconfigured"
        elif len(disabled) == 0 or (set(disabled) <= set(PRE_DISABLED_SERVERS)):
            active_profile = "full-omni"
        elif compact_gateway and set(enabled) <= set(META_GATEWAY_SERVERS):
            active_profile = "meta-gateway"
        else:
            active_profile = "custom"

    return {
        "config_path": str(cfg_path),
        "config_exists": cfg_path.is_file(),
        "active_profile": active_profile,
        "active_packs": state_meta.get("packs", []),
        "compact_gateway": compact_gateway,
        "gateway_mode": gateway_mode,
        "enabled_count": len(enabled),
        "disabled_count": len(disabled),
        "total_count": len(enabled) + len(disabled),
        "enabled_servers": enabled,
        "disabled_servers": disabled,
        "estimated_tokens": total_tokens,
        "per_server_tokens": per_server,
    }


def estimate_profile(
    profile: str,
    packs: Optional[Sequence[str]] = None,
    compact_gateway: Optional[bool] = None,
    config_path: Optional[Union[str, Path]] = None,
    cache_dir: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Estimate enabled servers and token overhead for a candidate profile without modifying config."""
    cfg_path = resolve_mcp_config_path(config_path)
    cfg = _load_json_safe(cfg_path)
    _, servers = _extract_servers_dict(cfg)

    resolved = resolve_profile_servers(profile, packs=packs, all_configured=servers.keys(), compact_gateway=compact_gateway)
    use_compact = bool(resolved["compact_gateway"])

    total_tokens = 0
    breakdown: Dict[str, Dict[str, Any]] = {}
    for name in resolved["enabled"]:
        m = measure_server_tokens(name, servers.get(name), compact_gateway=use_compact, cache_dir=cache_dir)
        breakdown[name] = m
        total_tokens += int(m["estimated_tokens"])

    # Baseline all-servers estimate for savings comparison
    full_tokens = 0
    for name in servers:
        if name in PRE_DISABLED_SERVERS:
            continue
        m = measure_server_tokens(name, servers.get(name), compact_gateway=False, cache_dir=cache_dir)
        full_tokens += int(m["estimated_tokens"])

    saved_vs_full = max(0, full_tokens - total_tokens)
    savings_pct = round((saved_vs_full / full_tokens) * 100.0, 2) if full_tokens > 0 else 0.0

    return {
        "profile": resolved["profile"],
        "packs": resolved["packs"],
        "compact_gateway": use_compact,
        "enabled_count": len(resolved["enabled"]),
        "disabled_count": len(resolved["disabled"]),
        "total_count": len(servers),
        "enabled_servers": resolved["enabled"],
        "disabled_servers": resolved["disabled"],
        "estimated_tokens": total_tokens,
        "full_baseline_tokens": full_tokens,
        "saved_tokens_vs_full": saved_vs_full,
        "savings_pct_vs_full": savings_pct,
        "per_server_tokens": breakdown,
    }


def _strip_allowed_mutations(config_data: Dict[str, Any]) -> Dict[str, Any]:
    """Deep-copy config removing ONLY ``disabled`` and allowed gateway mode env keys."""
    stripped = copy.deepcopy(config_data)
    _, servers = _extract_servers_dict(stripped)
    for name, entry in servers.items():
        if not isinstance(entry, dict):
            continue
        entry.pop("disabled", None)
        if name in GATEWAY_SERVER_NAMES and isinstance(entry.get("env"), dict):
            entry["env"].pop("OMNI_ORCHESTRATOR_MODE", None)
            entry["env"].pop("OMNI_META_COMPACT", None)
            if not entry["env"]:
                entry.pop("env", None)
    return stripped


def apply_profile(
    profile: str,
    packs: Optional[Sequence[str]] = None,
    compact_gateway: Optional[bool] = None,
    dry_run: bool = False,
    config_path: Optional[Union[str, Path]] = None,
    backup_path: Optional[Union[str, Path]] = None,
    cache_dir: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Apply an MCP profile safely with golden backup and stripped-equality verification."""
    cfg_path = resolve_mcp_config_path(config_path)
    if not cfg_path.is_file():
        return {"ok": False, "error": f"MCP config not found at {cfg_path}"}

    original = _load_json_safe(cfg_path)
    root_key, orig_servers = _extract_servers_dict(original)
    if not orig_servers:
        return {"ok": False, "error": f"No MCP server entries found under {cfg_path}"}

    resolved = resolve_profile_servers(profile, packs=packs, all_configured=orig_servers.keys(), compact_gateway=compact_gateway)
    enabled_set = set(resolved["enabled"])
    use_compact = bool(resolved["compact_gateway"])

    updated = copy.deepcopy(original)
    upd_servers = updated[root_key]
    for name, entry in upd_servers.items():
        if not isinstance(entry, dict):
            continue
        entry["disabled"] = name not in enabled_set
        if name in GATEWAY_SERVER_NAMES:
            env_map = entry.get("env")
            if not isinstance(env_map, dict):
                env_map = {}
                entry["env"] = env_map
            env_map["OMNI_ORCHESTRATOR_MODE"] = "gateway" if use_compact else "delta"
            env_map["OMNI_META_COMPACT"] = "1" if use_compact else "0"

    # Strict safety invariant: stripped configs must be 100% identical
    if _strip_allowed_mutations(original) != _strip_allowed_mutations(updated):
        return {
            "ok": False,
            "error": "Safety invariant failed: mutation attempted outside allowed disabled/gateway-mode keys.",
        }

    estimate = estimate_profile(
        profile,
        packs=packs,
        compact_gateway=use_compact,
        config_path=cfg_path,
        cache_dir=cache_dir,
    )

    if dry_run:
        return {
            "ok": True,
            "dry_run": True,
            "config_path": str(cfg_path),
            **estimate,
        }

    backup_res = ensure_golden_backup(config_path=cfg_path, backup_path=backup_path)
    _atomic_write_json(cfg_path, updated)
    _atomic_write_json(
        _profile_state_path(),
        {
            "updated_at": _utc_now_iso(),
            "config_path": str(cfg_path),
            "active_profile": resolved["profile"],
            "packs": resolved["packs"],
            "compact_gateway": use_compact,
            "enabled_count": len(resolved["enabled"]),
            "total_count": len(orig_servers),
        },
    )

    return {
        "ok": True,
        "dry_run": False,
        "config_path": str(cfg_path),
        "backup": backup_res,
        **estimate,
    }


def restore_golden_backup(
    config_path: Optional[Union[str, Path]] = None,
    backup_path: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Atomically restore the MCP config from its golden backup."""
    cfg_path = resolve_mcp_config_path(config_path)
    bkp = Path(backup_path).expanduser() if backup_path is not None else _default_backup_path(cfg_path)
    if not bkp.is_file():
        return {"ok": False, "error": f"Golden backup not found at {bkp}"}
    data = _load_json_safe(bkp)
    if not data:
        return {"ok": False, "error": f"Golden backup at {bkp} is empty or invalid JSON"}
    _atomic_write_json(cfg_path, data)
    return {"ok": True, "config_path": str(cfg_path), "backup_path": str(bkp)}


_BM25_K1 = 1.5
_BM25_B = 0.75
_BM25_WEIGHT_TOOL = 3.0
_BM25_WEIGHT_SERVER = 2.0
_BM25_WEIGHT_PACK = 1.5
_BM25_WEIGHT_DESC = 1.0
_BM25_SUBSTRING_FACTOR = 0.35

_CAMEL_BOUNDARY_RE = re.compile(r"([a-z0-9])([A-Z])")
_SEARCH_TOKEN_RE = re.compile(r"[a-z0-9]+")

_PROBE_PROTOCOL_VERSION = "2024-11-05"
_DIAG_REDACT_PATTERNS: Tuple[re.Pattern[str], ...] = (
    re.compile(r"\b" + "AI" + r"za[0-9A-Za-z_-]{12,}\b"),
    re.compile(r"(?<![A-Za-z0-9_-])" + "sk" + r"-[A-Za-z0-9_-]{12,}\b"),
    re.compile(r"\b" + "gh" + r"[pousr]_[A-Za-z0-9_]{12,}\b"),
    re.compile(r"\b" + "github" + r"_pat_[A-Za-z0-9_]{12,}\b"),
    re.compile(r"\b" + "xox" + r"[baprs]-[A-Za-z0-9-]{10,}\b"),
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{8,}"),
    re.compile(r"(?i)\b([A-Z0-9_]*(?:KEY|TOKEN|SECRET|PASS|AUTH)[A-Z0-9_]*)\s*=\s*\S+"),
)


def _tokenize_search_text(text: str) -> List[str]:
    """Tokenize identifiers and prose into lowercase alphanumeric search terms."""
    if not text:
        return []
    expanded = _CAMEL_BOUNDARY_RE.sub(r"\1 \2", str(text))
    return _SEARCH_TOKEN_RE.findall(expanded.lower())


def _redact_diagnostic(text: str, max_chars: int = 240) -> str:
    """Sanitize error diagnostics so secrets or tokens are never leaked."""
    cleaned = " ".join((text or "").split())
    for pat in _DIAG_REDACT_PATTERNS:
        cleaned = pat.sub("<redacted>", cleaned)
    if len(cleaned) > max_chars:
        return cleaned[: max_chars - 3] + "..."
    return cleaned


def search_cached_tools(
    query: str = "",
    limit: int = 15,
    cache_dir: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Zero-spawn Okapi BM25-ranked search across cached MCP tool schema files.

    Applies Okapi BM25 (``k1=1.5``, ``b=0.75``) over field-weighted tokenized
    tool name (``3x``), server name (``2x``), pack id (``1.5x``), and
    description (``1x``).
    """
    cdir = resolve_cache_dir(cache_dir)
    query_tokens = _tokenize_search_text(query or "")

    raw_docs: List[Tuple[str, str, str, Path]] = []
    discovered_servers: Set[str] = set()

    if cdir.is_dir():
        for server_dir in sorted(p for p in cdir.iterdir() if p.is_dir()):
            server_name = server_dir.name
            discovered_servers.add(server_name)
            for tool_file in sorted(server_dir.glob("*.json")):
                data = _load_json_safe(tool_file)
                tool_name = str(data.get("name", tool_file.stem))
                desc = str(data.get("description", ""))
                raw_docs.append((server_name, tool_name, desc, tool_file))

    domain_packs = load_domain_packs(discovered_servers)
    server_to_packs: Dict[str, List[str]] = {}
    for pack_id, spec in domain_packs.items():
        for srv in spec.get("servers", ()):
            server_to_packs.setdefault(str(srv), []).append(pack_id)

    matches: List[Dict[str, Any]] = []
    doc_count = len(raw_docs)

    if doc_count > 0:
        if not query_tokens:
            for server_name, tool_name, desc, tool_file in raw_docs:
                matches.append(
                    {
                        "server": server_name,
                        "tool": tool_name,
                        "description": desc[:240],
                        "packs": sorted(server_to_packs.get(server_name, [])),
                        "score": 1.0,
                        "schema_path": str(tool_file),
                    }
                )
        else:
            indexed_docs: List[Dict[str, Any]] = []
            total_dl = 0.0
            for server_name, tool_name, desc, tool_file in raw_docs:
                packs_for_srv = sorted(server_to_packs.get(server_name, []))
                t_tool = _tokenize_search_text(tool_name)
                t_server = _tokenize_search_text(server_name)
                t_pack = _tokenize_search_text(" ".join(packs_for_srv))
                t_desc = _tokenize_search_text(desc)

                dl = (
                    _BM25_WEIGHT_TOOL * len(t_tool)
                    + _BM25_WEIGHT_SERVER * len(t_server)
                    + _BM25_WEIGHT_PACK * len(t_pack)
                    + _BM25_WEIGHT_DESC * len(t_desc)
                )
                total_dl += dl
                indexed_docs.append(
                    {
                        "server": server_name,
                        "tool": tool_name,
                        "description": desc,
                        "packs": packs_for_srv,
                        "schema_path": str(tool_file),
                        "t_tool": t_tool,
                        "t_server": t_server,
                        "t_pack": t_pack,
                        "t_desc": t_desc,
                        "c_tool": Counter(t_tool),
                        "c_server": Counter(t_server),
                        "c_pack": Counter(t_pack),
                        "c_desc": Counter(t_desc),
                        "dl": dl,
                    }
                )

            avgdl = (total_dl / doc_count) if total_dl > 0.0 else 1.0

            def _weighted_tf(term: str, doc: Dict[str, Any]) -> float:
                exact_tf = (
                    _BM25_WEIGHT_TOOL * doc["c_tool"].get(term, 0)
                    + _BM25_WEIGHT_SERVER * doc["c_server"].get(term, 0)
                    + _BM25_WEIGHT_PACK * doc["c_pack"].get(term, 0)
                    + _BM25_WEIGHT_DESC * doc["c_desc"].get(term, 0)
                )
                if exact_tf > 0.0:
                    return exact_tf
                if len(term) < 2:
                    return 0.0
                sub_tf = 0.0
                if any(term in tok for tok in doc["t_tool"]):
                    sub_tf += _BM25_WEIGHT_TOOL
                if any(term in tok for tok in doc["t_server"]):
                    sub_tf += _BM25_WEIGHT_SERVER
                if any(term in tok for tok in doc["t_pack"]):
                    sub_tf += _BM25_WEIGHT_PACK
                if any(term in tok for tok in doc["t_desc"]):
                    sub_tf += _BM25_WEIGHT_DESC
                return sub_tf * _BM25_SUBSTRING_FACTOR

            unique_terms = list(dict.fromkeys(query_tokens))
            term_tfs: Dict[str, List[float]] = {}
            term_idf: Dict[str, float] = {}
            for term in unique_terms:
                tfs = [_weighted_tf(term, doc) for doc in indexed_docs]
                df = sum(1 for val in tfs if val > 0.0)
                term_tfs[term] = tfs
                # Lucene-smoothed Robertson-Sparck Jones IDF (strictly positive even when N == 1)
                term_idf[term] = math.log(1.0 + (doc_count - df + 0.5) / (df + 0.5))

            for idx, doc in enumerate(indexed_docs):
                bm25_score = 0.0
                length_norm = 1.0 - _BM25_B + _BM25_B * (doc["dl"] / avgdl)
                for term in query_tokens:
                    tf = term_tfs[term][idx]
                    if tf <= 0.0:
                        continue
                    denom = tf + _BM25_K1 * length_norm
                    bm25_score += term_idf[term] * ((tf * (_BM25_K1 + 1.0)) / denom)
                if bm25_score > 0.0:
                    matches.append(
                        {
                            "server": doc["server"],
                            "tool": doc["tool"],
                            "description": doc["description"][:240],
                            "packs": doc["packs"],
                            "score": round(float(bm25_score), 4),
                            "schema_path": doc["schema_path"],
                        }
                    )

    matches.sort(key=lambda item: (-item["score"], item["server"], item["tool"]))
    cap = max(1, int(limit))
    return {
        "query": query,
        "cache_dir": str(cdir),
        "ranking": "bm25",
        "total_matches": len(matches),
        "results": matches[:cap],
    }


def _terminate_process_tree(
    proc: subprocess.Popen[bytes],
    reader_thread: Optional[threading.Thread] = None,
) -> None:
    """Guarantee teardown of a spawned stdio MCP server and all descendant processes.

    Terminates the child process tree *before* closing ``stdout``/``stderr`` so a
    blocked reader thread holding CPython's stream lock never deadlocks teardown.
    """
    if proc.stdin is not None:
        try:
            proc.stdin.close()
        except Exception:
            pass

    if proc.poll() is None:
        if sys.platform == "win32":
            try:
                subprocess.run(
                    ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=5,
                    check=False,
                )
            except Exception:
                pass
            if proc.poll() is None:
                try:
                    proc.kill()
                except Exception:
                    pass
        else:
            try:
                pgid = os.getpgid(proc.pid)
                os.killpg(pgid, signal.SIGTERM)
                try:
                    proc.wait(timeout=1.5)
                except subprocess.TimeoutExpired:
                    os.killpg(pgid, signal.SIGKILL)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
    try:
        proc.wait(timeout=2.0)
    except Exception:
        pass

    if reader_thread is not None and reader_thread.is_alive():
        reader_thread.join(timeout=1.0)

    for stream in (proc.stdout, proc.stderr):
        if stream is not None:
            try:
                stream.close()
            except Exception:
                pass


def _stdio_reader_worker(stdout: Any, out_queue: "queue.Queue[Any]") -> None:
    """Read newline-delimited or Content-Length-framed JSON-RPC messages from a child stdout."""
    try:
        while True:
            line = stdout.readline()
            if not line:
                break
            stripped = line.strip()
            if not stripped:
                continue
            if stripped.lower().startswith(b"content-length:"):
                try:
                    length = int(stripped.split(b":", 1)[1].strip())
                except ValueError:
                    continue
                while True:
                    hdr = stdout.readline()
                    if not hdr or hdr in (b"\r\n", b"\n"):
                        break
                body = stdout.read(length)
                if not body:
                    break
                try:
                    msg = json.loads(body.decode("utf-8", errors="replace"))
                    if isinstance(msg, dict):
                        out_queue.put(msg)
                except json.JSONDecodeError:
                    continue
                continue
            try:
                msg = json.loads(stripped.decode("utf-8", errors="replace"))
                if isinstance(msg, dict):
                    out_queue.put(msg)
            except json.JSONDecodeError:
                continue
    except Exception:
        pass
    finally:
        out_queue.put(None)


def _probe_single_stdio_server(
    name: str,
    entry: Dict[str, Any],
    timeout_s: float,
) -> Dict[str, Any]:
    """Probe one configured stdio MCP server via initialize + notifications/initialized + tools/list."""
    started = time.monotonic()
    is_disabled = bool(entry.get("disabled", False))
    cmd = entry.get("command")

    if not cmd or not str(cmd).strip():
        has_remote = any(bool(entry.get(k)) for k in ("url", "serverUrl", "httpUrl", "sseUrl"))
        return {
            "server": name,
            "ok": False,
            "status": "skipped_non_stdio" if has_remote else "invalid_config",
            "disabled": is_disabled,
            "latency_ms": round((time.monotonic() - started) * 1000.0, 2),
            "protocol_version": "",
            "server_info": {},
            "tool_count": 0,
            "tool_names": [],
            "estimated_tokens": 0,
            "error": (
                "Non-stdio server (remote URL configured; local stdio probe skipped)"
                if has_remote
                else "Server entry has no 'command' configured"
            ),
        }

    cmd_str = str(cmd).strip()
    resolved_cmd = shutil.which(cmd_str) or cmd_str
    args = [str(a) for a in (entry.get("args") or [])]
    argv = [resolved_cmd, *args]

    env = os.environ.copy()
    extra_env = entry.get("env")
    if isinstance(extra_env, dict):
        for k, v in extra_env.items():
            env[str(k)] = str(v)

    cwd = entry.get("cwd") or None
    popen_kwargs: Dict[str, Any] = {
        "stdin": subprocess.PIPE,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "cwd": cwd,
        "env": env,
    }
    if sys.platform == "win32":
        popen_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | getattr(
            subprocess, "CREATE_NO_WINDOW", 0
        )
    else:
        popen_kwargs["start_new_session"] = True

    proc: Optional[subprocess.Popen[Any]] = None
    reader_thread: Optional[threading.Thread] = None
    budget_s = max(0.2, float(timeout_s))
    deadline = started + budget_s

    try:
        proc = subprocess.Popen(argv, **popen_kwargs)
        assert proc.stdin is not None and proc.stdout is not None
        msg_queue: "queue.Queue[Any]" = queue.Queue()
        reader_thread = threading.Thread(
            target=_stdio_reader_worker,
            args=(proc.stdout, msg_queue),
            daemon=True,
        )
        reader_thread.start()

        def _send(payload: Dict[str, Any]) -> None:
            assert proc is not None and proc.stdin is not None
            raw = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
            proc.stdin.write(raw)
            proc.stdin.flush()

        def _await_response(expected_id: int) -> Dict[str, Any]:
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError(f"Timed out after {budget_s:.1f}s waiting for JSON-RPC response")
                try:
                    msg = msg_queue.get(timeout=remaining)
                except queue.Empty as exc:
                    raise TimeoutError(f"Timed out after {budget_s:.1f}s waiting for JSON-RPC response") from exc
                if msg is None:
                    raise RuntimeError("Server closed stdout before completing MCP handshake")
                if msg.get("id") == expected_id:
                    if "error" in msg and msg["error"] is not None:
                        err = msg["error"]
                        err_msg = err.get("message", str(err)) if isinstance(err, dict) else str(err)
                        raise RuntimeError(f"JSON-RPC error: {err_msg}")
                    res = msg.get("result")
                    return res if isinstance(res, dict) else {}

        _send(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": _PROBE_PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {"name": "omni-mcp-prober", "version": __version__},
                },
            }
        )
        init_result = _await_response(1)
        _send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        _send({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        tools_result = _await_response(2)

        raw_tools = tools_result.get("tools", [])
        tools = [t for t in raw_tools if isinstance(t, dict)] if isinstance(raw_tools, list) else []
        tool_names = [str(t.get("name", "")) for t in tools if t.get("name")]
        est_tokens = estimate_tokens(json.dumps(tools, ensure_ascii=False)) if tools else 0

        raw_info = init_result.get("serverInfo")
        server_info: Dict[str, str] = {}
        if isinstance(raw_info, dict):
            if raw_info.get("name"):
                server_info["name"] = str(raw_info["name"])
            if raw_info.get("version"):
                server_info["version"] = str(raw_info["version"])

        return {
            "server": name,
            "ok": True,
            "status": "healthy",
            "disabled": is_disabled,
            "latency_ms": round((time.monotonic() - started) * 1000.0, 2),
            "protocol_version": str(init_result.get("protocolVersion", "")),
            "server_info": server_info,
            "tool_count": len(tools),
            "tool_names": tool_names,
            "estimated_tokens": est_tokens,
            "error": "",
        }
    except TimeoutError as exc:
        return {
            "server": name,
            "ok": False,
            "status": "timeout",
            "disabled": is_disabled,
            "latency_ms": round((time.monotonic() - started) * 1000.0, 2),
            "protocol_version": "",
            "server_info": {},
            "tool_count": 0,
            "tool_names": [],
            "estimated_tokens": 0,
            "error": _redact_diagnostic(str(exc)),
        }
    except Exception as exc:
        return {
            "server": name,
            "ok": False,
            "status": "error",
            "disabled": is_disabled,
            "latency_ms": round((time.monotonic() - started) * 1000.0, 2),
            "protocol_version": "",
            "server_info": {},
            "tool_count": 0,
            "tool_names": [],
            "estimated_tokens": 0,
            "error": _redact_diagnostic(str(exc)),
        }
    finally:
        if proc is not None:
            _terminate_process_tree(proc, reader_thread=reader_thread)
        elif reader_thread is not None and reader_thread.is_alive():
            reader_thread.join(timeout=1.0)


def probe_mcp_fleet(
    servers: Optional[Sequence[str]] = None,
    *,
    enabled_only: bool = True,
    timeout_s: float = 10.0,
    config_path: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Live-probe configured stdio MCP servers via JSON-RPC 2.0 handshake and ``tools/list``.

    Enforces a strict per-server timeout, guarantees process-tree teardown on
    Windows and POSIX, and never exposes environment variables, credentials, or
    command arguments in the returned report.
    """
    cfg_path = resolve_mcp_config_path(config_path)
    config_exists = cfg_path.is_file()
    cfg = _load_json_safe(cfg_path) if config_exists else {}
    _, all_servers = _extract_servers_dict(cfg)

    results: Dict[str, Dict[str, Any]] = {}
    requested = [str(s).strip() for s in (servers or ()) if str(s).strip()]

    if requested:
        target_names = list(dict.fromkeys(requested))
    else:
        target_names = []
        for sname, entry in sorted(all_servers.items()):
            if not isinstance(entry, dict):
                continue
            if enabled_only and bool(entry.get("disabled", False)):
                continue
            target_names.append(sname)

    for sname in target_names:
        entry = all_servers.get(sname)
        if not isinstance(entry, dict):
            results[sname] = {
                "server": sname,
                "ok": False,
                "status": "not_found",
                "disabled": False,
                "latency_ms": 0.0,
                "protocol_version": "",
                "server_info": {},
                "tool_count": 0,
                "tool_names": [],
                "estimated_tokens": 0,
                "error": f"Server '{sname}' not found in MCP config",
            }
            continue
        results[sname] = _probe_single_stdio_server(sname, entry, timeout_s=timeout_s)

    healthy_count = sum(1 for r in results.values() if r["ok"])
    skipped_count = sum(1 for r in results.values() if r["status"] == "skipped_non_stdio")
    failed_count = sum(1 for r in results.values() if not r["ok"] and r["status"] != "skipped_non_stdio")
    total_tools = sum(int(r.get("tool_count", 0)) for r in results.values())
    total_est_tokens = sum(int(r.get("estimated_tokens", 0)) for r in results.values())

    return {
        "ok": failed_count == 0,
        "config_path": str(cfg_path),
        "config_exists": config_exists,
        "enabled_only": bool(enabled_only),
        "timeout_s": float(timeout_s),
        "probed_count": len(results),
        "healthy_count": healthy_count,
        "failed_count": failed_count,
        "skipped_count": skipped_count,
        "total_tools": total_tools,
        "total_estimated_tokens": total_est_tokens,
        "servers": results,
    }


def _parse_toml_mcp_servers(path: Path) -> List[str]:
    text = path.read_text(encoding="utf-8", errors="replace")
    if tomllib is not None:
        try:
            data = tomllib.loads(text)
            mcp = data.get("mcp_servers") or data.get("mcpServers") or {}
            if isinstance(mcp, dict):
                return sorted(str(k) for k in mcp.keys())
        except Exception:
            pass
    # Safe regex fallback for Python 3.10 or partial TOML
    found = re.findall(r"(?m)^\s*\[(?:mcp_servers|mcpServers)\.([A-Za-z0-9_.-]+)\]\s*$", text)
    return sorted(set(found))


def _parse_yaml_mcp_servers(path: Path) -> List[str]:
    text = path.read_text(encoding="utf-8", errors="replace")
    servers: List[str] = []
    in_section = False
    section_indent = 0
    for line in text.splitlines():
        if re.match(r"^\s*mcp_servers\s*:\s*$", line):
            in_section = True
            section_indent = len(line) - len(line.lstrip())
            continue
        if in_section:
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            indent = len(line) - len(line.lstrip())
            if indent <= section_indent:
                in_section = False
                continue
            m = re.match(r"^\s+([A-Za-z0-9_.-]+)\s*:\s*$", line)
            if m and indent == section_indent + 2:
                servers.append(m.group(1))
    return sorted(set(servers))


def cross_client_mcp_audit(
    home_dir: Optional[Union[str, Path]] = None,
    platform: Optional[str] = None,
) -> Dict[str, Any]:
    """Audit MCP configurations across installed AI clients without reading or exposing any secrets."""
    paths = detect_client_config_paths(home_dir=home_dir, platform=platform)
    clients_report: Dict[str, Dict[str, Any]] = {}
    total_detected = 0
    total_enabled = 0

    for client_name, path in paths.items():
        if not path.is_file():
            clients_report[client_name] = {
                "detected": False,
                "config_path": str(path),
                "total_servers": 0,
                "enabled_servers": 0,
                "disabled_servers": 0,
                "server_names": [],
            }
            continue

        total_detected += 1
        enabled_names: List[str] = []
        disabled_names: List[str] = []

        if path.suffix.lower() == ".toml":
            enabled_names = _parse_toml_mcp_servers(path)
        elif path.suffix.lower() in (".yaml", ".yml"):
            enabled_names = _parse_yaml_mcp_servers(path)
        else:
            data = _load_json_safe(path)
            _, servers = _extract_servers_dict(data)
            for sname, cfg in sorted(servers.items()):
                if isinstance(cfg, dict) and bool(cfg.get("disabled", False)):
                    disabled_names.append(sname)
                else:
                    enabled_names.append(sname)

        total_enabled += len(enabled_names)
        clients_report[client_name] = {
            "detected": True,
            "config_path": str(path),
            "total_servers": len(enabled_names) + len(disabled_names),
            "enabled_servers": len(enabled_names),
            "disabled_servers": len(disabled_names),
            "server_names": sorted(enabled_names + disabled_names),
        }

    return {
        "detected_clients": total_detected,
        "total_enabled_servers": total_enabled,
        "clients": clients_report,
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="omni-mcp-profile", description="Composable MCP profile manager")
    parser.add_argument("--config", default=None, help="Explicit MCP JSON config path")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    sub = parser.add_subparsers(dest="command")

    p_list = sub.add_parser("list", help="List available base profiles and domain packs")
    p_list.add_argument("--json", action="store_true", dest="sub_json")

    p_status = sub.add_parser("status", help="Show active MCP profile status")
    p_status.add_argument("--json", action="store_true", dest="sub_json")

    p_est = sub.add_parser("estimate", help="Estimate tokens for a profile + optional packs")
    p_est.add_argument("profile", nargs="?", default="core-coding")
    p_est.add_argument("--packs", default="", help="Comma-separated domain packs")
    p_est.add_argument("--compact", action="store_true", default=None)
    p_est.add_argument("--full-aliases", action="store_false", dest="compact")
    p_est.add_argument("--json", action="store_true", dest="sub_json")

    p_apply = sub.add_parser("apply", help="Apply a profile safely with golden backup")
    p_apply.add_argument("profile", nargs="?", default="core-coding")
    p_apply.add_argument("--packs", default="", help="Comma-separated domain packs")
    p_apply.add_argument("--compact", action="store_true", default=None)
    p_apply.add_argument("--full-aliases", action="store_false", dest="compact")
    p_apply.add_argument("--dry-run", action="store_true")
    p_apply.add_argument("--json", action="store_true", dest="sub_json")

    p_restore = sub.add_parser("restore", help="Restore golden backup")
    p_restore.add_argument("--json", action="store_true", dest="sub_json")

    p_search = sub.add_parser("search", help="Zero-spawn search across cached MCP tool schemas")
    p_search.add_argument("query", nargs="?", default="")
    p_search.add_argument("--limit", type=int, default=15)
    p_search.add_argument("--json", action="store_true", dest="sub_json")

    p_audit = sub.add_parser("audit", help="Audit MCP configs across local AI clients (zero secrets)")
    p_audit.add_argument("--json", action="store_true", dest="sub_json")

    p_probe = sub.add_parser("probe", help="Live-probe stdio MCP servers via JSON-RPC initialize + tools/list")
    p_probe.add_argument("--all", action="store_true", dest="probe_all", help="Include disabled servers")
    p_probe.add_argument(
        "--server",
        action="append",
        default=[],
        help="Specific server name to probe (repeatable)",
    )
    p_probe.add_argument("--timeout", type=float, default=10.0, help="Per-server timeout in seconds")
    p_probe.add_argument("--json", action="store_true", dest="sub_json")

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    configure_utf8_stdio()
    parser = _build_parser()
    args = parser.parse_args(argv)
    cmd = args.command or "status"
    as_json = bool(args.json or getattr(args, "sub_json", False))

    try:
        if cmd == "list":
            result = list_profiles(config_path=args.config)
        elif cmd == "status":
            result = get_profile_status(config_path=args.config)
        elif cmd == "estimate":
            packs = [p.strip() for p in args.packs.split(",") if p.strip()]
            result = estimate_profile(args.profile, packs=packs, compact_gateway=args.compact, config_path=args.config)
        elif cmd == "apply":
            packs = [p.strip() for p in args.packs.split(",") if p.strip()]
            result = apply_profile(
                args.profile,
                packs=packs,
                compact_gateway=args.compact,
                dry_run=args.dry_run,
                config_path=args.config,
            )
        elif cmd == "restore":
            result = restore_golden_backup(config_path=args.config)
        elif cmd == "search":
            result = search_cached_tools(args.query, limit=args.limit)
        elif cmd == "audit":
            result = cross_client_mcp_audit()
        elif cmd == "probe":
            result = probe_mcp_fleet(
                servers=args.server or None,
                enabled_only=not bool(args.probe_all),
                timeout_s=float(args.timeout),
                config_path=args.config,
            )
        else:
            parser.print_help()
            return 2
    except Exception as exc:
        if as_json:
            print(json.dumps({"ok": False, "error": str(exc)}, indent=2))
        else:
            sys.stderr.write(f"omni-mcp-profile error: {exc}\n")
        return 1

    if as_json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        if cmd == "list":
            print(f"MCP Config: {result['config_path']} ({result['configured_server_count']} configured)")
            print("Base Profiles:")
            for k, v in result["profiles"].items():
                print(f"  - {k}: {v['label']} — {v['description']}")
            print("Domain Packs:")
            for k, v in result["packs"].items():
                print(f"  - {k}: {v['label']} ({len(v['servers'])} servers)")
        elif cmd == "status":
            print(
                f"Active profile: {result['active_profile']} | "
                f"Enabled: {result['enabled_count']}/{result['total_count']} | "
                f"Compact gateway: {result['compact_gateway']} | "
                f"Est. tokens: ~{result['estimated_tokens']}"
            )
        elif cmd in ("estimate", "apply"):
            prefix = "[DRY-RUN] " if result.get("dry_run") else ""
            print(
                f"{prefix}Profile: {result.get('profile')} | "
                f"Enabled: {result.get('enabled_count')}/{result.get('total_count')} | "
                f"Est. tokens: ~{result.get('estimated_tokens')} "
                f"(saves {result.get('savings_pct_vs_full', 0)}% vs full)"
            )
        elif cmd == "search":
            print(f"Found {result['total_matches']} cached tools for '{result['query']}':")
            for item in result["results"]:
                print(f"  - {item['server']}.{item['tool']}: {item['description'][:80]}")
        elif cmd == "audit":
            print(f"Detected {result['detected_clients']} client(s), {result['total_enabled_servers']} enabled server(s):")
            for cname, info in result["clients"].items():
                if info["detected"]:
                    print(f"  - {cname}: {info['enabled_servers']}/{info['total_servers']} enabled ({info['config_path']})")
        elif cmd == "probe":
            print(
                f"Probed {result['probed_count']} MCP server(s): "
                f"{result['healthy_count']} healthy, {result['failed_count']} failed, "
                f"{result['skipped_count']} skipped | Tools: {result['total_tools']} "
                f"(~{result['total_estimated_tokens']} tokens)"
            )
            for sname, info in result["servers"].items():
                if info["ok"]:
                    print(
                        f"  - {sname}: OK ({info['tool_count']} tools, "
                        f"~{info['estimated_tokens']} tok, {info['latency_ms']}ms)"
                    )
                else:
                    print(f"  - {sname}: {info['status'].upper()} ({info['latency_ms']}ms) — {info['error']}")
        else:
            print(json.dumps(result, indent=2, ensure_ascii=False))

    return 0 if result.get("ok", True) else 1


__all__ = [
    "META_GATEWAY_CORE_TOOLS",
    "BASE_PROFILES",
    "DEFAULT_DOMAIN_PACKS",
    "detect_client_config_paths",
    "resolve_mcp_config_path",
    "load_domain_packs",
    "ensure_golden_backup",
    "measure_server_tokens",
    "resolve_profile_servers",
    "list_profiles",
    "get_profile_status",
    "estimate_profile",
    "apply_profile",
    "restore_golden_backup",
    "search_cached_tools",
    "probe_mcp_fleet",
    "cross_client_mcp_audit",
    "main",
]

if __name__ == "__main__":
    raise SystemExit(main())
