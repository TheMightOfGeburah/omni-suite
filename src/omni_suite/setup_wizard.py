"""Cross-platform auto-detector and idempotent configurator (``omni-setup``) for
Antigravity, Claude Code, Claude Desktop, Codex, Gemini CLI, OpenCode, Cursor, and Hermes.

Always creates timestamped backups before modifying any existing config file and
never deletes user servers or credentials.
"""

from __future__ import annotations

import argparse
import copy
import datetime as _dt
import inspect
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from . import configure_utf8_stdio, ensure_omni_dirs, get_omni_home, mcp_profiles

SUPPORTED_CLIENTS: Tuple[str, ...] = (
    "antigravity",
    "claude_code",
    "claude_desktop",
    "codex",
    "gemini_cli",
    "opencode",
    "cursor",
    "hermes",
)

JSON_MCP_CLIENTS = {"antigravity", "claude_code", "claude_desktop", "gemini_cli", "opencode", "cursor"}


def _atomic_write_json(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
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


def _backup_file(path: Path, backup_dir: Path) -> Optional[str]:
    if not path.is_file():
        return None
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dest = backup_dir / f"{path.name}.{stamp}.bak"
    shutil.copy2(path, dest)
    return str(dest)


def _resolve_command(cli_name: str, module_name: str) -> Dict[str, Any]:
    found = shutil.which(cli_name)
    if found:
        return {"command": cli_name, "args": []}
    return {"command": sys.executable, "args": ["-m", module_name]}


def _build_harness_entry() -> Dict[str, Any]:
    base = _resolve_command("omni-harness", "omni_suite.mcp_server")
    return {
        "command": base["command"],
        "args": [*base["args"], "--transport", "stdio"],
        "disabled": False,
    }


def _build_gateway_entry(compact: bool = True) -> Dict[str, Any]:
    base = _resolve_command("omni-gateway", "omni_suite.meta_gateway")
    return {
        "command": base["command"],
        "args": list(base["args"]),
        "env": {
            "OMNI_ORCHESTRATOR_MODE": "gateway" if compact else "delta",
            "OMNI_META_COMPACT": "1" if compact else "0",
        },
        "disabled": False,
    }


def _build_native_registry_servers(compact: bool = True) -> Dict[str, Dict[str, Any]]:
    """Build portable stdio definitions for all 5 native Omni Suite MCP servers."""
    gw = _resolve_command("omni-gateway", "omni_suite.meta_gateway")
    harness = _resolve_command("omni-harness", "omni_suite.mcp_server")
    commander = _resolve_command("omni-commander", "omni_suite.commander")
    senses = _resolve_command("omni-senses", "omni_suite.senses_mcp")
    bridge = _resolve_command("omni-bridge", "omni_suite.peer_bridge")
    return {
        "omni-gateway": {
            "command": gw["command"],
            "args": list(gw["args"]),
            "env": {
                "OMNI_ORCHESTRATOR_MODE": "gateway" if compact else "delta",
                "OMNI_META_COMPACT": "1" if compact else "0",
            },
            "tags": ["gateway", "meta", "omni-native"],
            "description": "Omni Suite 5-tool compact meta-gateway with BM25 lazy discovery.",
        },
        "omni-harness": {
            "command": harness["command"],
            "args": [*harness["args"], "--transport", "stdio"],
            "env": {},
            "tags": ["harness", "mcp", "tokens", "memory", "omni-native"],
            "description": "Omni Suite 27-tool cross-platform developer harness MCP server.",
        },
        "omni-commander": {
            "command": commander["command"],
            "args": [*commander["args"], "--transport", "stdio"],
            "env": {},
            "tags": ["commander", "pty", "jobs", "code-intel", "omni-native"],
            "description": "Omni Suite 24-tool stateful PTY, jobs, CAS filesystem, and code-intel server.",
        },
        "omni-senses": {
            "command": senses["command"],
            "args": [*senses["args"], "--stdio"],
            "env": {},
            "tags": ["senses", "cua", "vision", "audio", "telemetry", "omni-native"],
            "description": "Omni Suite 19-tool cross-platform vision, audio, motor, and sensory MCP server.",
        },
        "omni-bridge": {
            "command": bridge["command"],
            "args": [*bridge["args"], "--stdio"],
            "env": {},
            "tags": ["bridge", "peers", "collab", "instructions", "omni-native"],
            "description": "Omni Suite 4-tool cross-agent peer consultation and instruction sync server.",
        },
    }


def _select_clients(clients_arg: str, detected_paths: Dict[str, Path]) -> List[str]:
    raw = (clients_arg or "auto").strip().lower()
    if raw == "all":
        return list(SUPPORTED_CLIENTS)
    if raw == "auto":
        found = [name for name in SUPPORTED_CLIENTS if detected_paths[name].is_file()]
        return found if found else ["antigravity"]
    selected: List[str] = []
    for item in raw.split(","):
        key = item.strip().lower().replace("-", "_")
        if key not in SUPPORTED_CLIENTS:
            raise ValueError(f"Unknown client '{item}'. Supported: {', '.join(SUPPORTED_CLIENTS)}")
        if key not in selected:
            selected.append(key)
    return selected


def _run_optional_skills_install(
    *,
    omni_home: Path,
    target_clients: Sequence[str],
    config_root: Optional[Path],
    dry_run: bool,
    skills_pack: str = "full",
) -> Dict[str, Any]:
    try:
        from . import starter_skills
    except Exception as exc:
        return {"ok": False, "available": False, "error": f"starter_skills unavailable: {exc}"}

    skill_clients = [
        c.replace("_", "-")
        for c in target_clients
        if c in ("gemini_cli", "claude_code", "codex")
    ]
    fn = starter_skills.install_starter_skills
    sig = inspect.signature(fn)
    kwargs: Dict[str, Any] = {
        "target_dir": omni_home / "skills",
        "dry_run": dry_run,
    }
    if "clients" in sig.parameters:
        kwargs["clients"] = tuple(skill_clients)
    if "config_root" in sig.parameters and config_root is not None:
        kwargs["config_root"] = config_root
    if "pack" in sig.parameters:
        kwargs["pack"] = skills_pack
    return fn(**kwargs)


def _run_optional_sync_instructions(
    *,
    workspace_root: Path,
    dry_run: bool,
) -> Dict[str, Any]:
    try:
        from . import peer_bridge
    except Exception as exc:
        return {"ok": False, "available": False, "error": f"peer_bridge unavailable: {exc}"}

    fn = getattr(peer_bridge, "sync_agent_instructions", None)
    if fn is None:
        return {"ok": False, "available": False, "error": "peer_bridge.sync_agent_instructions unavailable"}
    return fn(workspace_root, dry_run=dry_run)


def _run_optional_hooks_install(
    *,
    clients_arg: str,
    target_clients: Sequence[str],
    config_root: Optional[Path],
    dry_run: bool,
) -> Dict[str, Any]:
    try:
        from . import guard
    except Exception as exc:
        return {"ok": False, "available": False, "error": f"guard module unavailable: {exc}"}

    raw = (clients_arg or "auto").strip().lower()
    supported_hook_keys = ("antigravity", "gemini_cli", "claude_code", "codex", "cursor")
    if raw == "auto":
        hook_clients: Tuple[str, ...] = ("auto",)
    elif raw == "all":
        hook_clients = ("antigravity", "gemini-cli", "claude-code", "codex", "cursor")
    else:
        filtered = [c.replace("_", "-") for c in target_clients if c in supported_hook_keys]
        hook_clients = tuple(filtered) if filtered else ("auto",)

    fn = guard.install_guard_hooks
    sig = inspect.signature(fn)
    kwargs: Dict[str, Any] = {"dry_run": dry_run}
    if "clients" in sig.parameters:
        kwargs["clients"] = hook_clients
    if "config_root" in sig.parameters and config_root is not None:
        kwargs["config_root"] = config_root
    return fn(**kwargs)


def run_setup(
    *,
    clients: str = "auto",
    profile: str = "core-coding",
    dry_run: bool = False,
    install_mcp: bool = False,
    install_gateway: bool = False,
    install_skills: bool = False,
    install_hooks: bool = False,
    skills_pack: str = "full",
    sync_instructions: bool = False,
    wire_all: bool = False,
    config_root: Optional[Union[str, Path]] = None,
    omni_home: Optional[Union[str, Path]] = None,
    workspace_root: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Run idempotent Omni Suite detection and client configuration."""
    prof_key = (profile or "core-coding").strip().lower()
    if prof_key not in mcp_profiles.BASE_PROFILES:
        return {
            "ok": False,
            "error": f"Unknown profile '{profile}'. Valid: {', '.join(mcp_profiles.BASE_PROFILES)}",
        }

    resolved_pack = (skills_pack or "full").strip().lower()
    home_override = Path(config_root).expanduser() if config_root is not None else None
    detected_paths = mcp_profiles.detect_client_config_paths(home_dir=home_override)
    target_clients = _select_clients(clients, detected_paths)

    resolved_omni_home = Path(omni_home).expanduser() if omni_home is not None else get_omni_home()
    backup_dir = resolved_omni_home / "backups"
    registry_path = resolved_omni_home / "registry.json"

    compact_default = bool(mcp_profiles.BASE_PROFILES[prof_key]["default_compact_gateway"])
    actions: List[Dict[str, Any]] = []

    if not dry_run:
        ensure_omni_dirs(resolved_omni_home)
        if not registry_path.exists():
            _atomic_write_json(
                registry_path,
                {
                    "version": "1.3",
                    "servers": _build_native_registry_servers(compact=compact_default),
                    "notes": "Native Omni Suite MCP servers pre-wired; add downstream stdio MCP servers here to expose them through omni-gateway.",
                },
            )

    if wire_all:
        from . import wire

        wire_result = wire.wire_all_surfaces(
            clients=clients,
            config_root=home_override,
            workspace_root=workspace_root,
            omni_home=resolved_omni_home,
            profile=prof_key,
            dry_run=dry_run,
            include_mcp=True,
            include_hooks=True,
            include_rules=True,
            include_skills=bool(install_skills),
        )
        instructions_result: Optional[Dict[str, Any]] = None
        if sync_instructions:
            if workspace_root is not None:
                sync_root = Path(workspace_root).expanduser()
            elif home_override is not None:
                sync_root = home_override
            else:
                sync_root = Path.cwd()
            instructions_result = _run_optional_sync_instructions(
                workspace_root=sync_root,
                dry_run=dry_run,
            )
        mcp_actions = (
            list(wire_result.get("mcp", {}).get("actions", []))
            if isinstance(wire_result.get("mcp"), dict)
            else []
        )
        return {
            "ok": bool(wire_result.get("ok", True)),
            "dry_run": dry_run,
            "profile": prof_key,
            "skills_pack": resolved_pack,
            "omni_home": str(resolved_omni_home),
            "registry_path": str(registry_path),
            "detected_clients": sorted(k for k, p in detected_paths.items() if p.is_file()),
            "targeted_clients": target_clients,
            "actions": mcp_actions,
            "skills_install": wire_result.get("skills"),
            "hooks_install": wire_result.get("hooks"),
            "instructions_sync": instructions_result,
            "wire_all": wire_result,
        }

    for client_name in target_clients:
        cfg_path = detected_paths[client_name]
        existed = cfg_path.is_file()
        action: Dict[str, Any] = {
            "client": client_name,
            "config_path": str(cfg_path),
            "config_existed": existed,
            "format": cfg_path.suffix.lstrip(".") or "json",
            "changed": False,
            "backup_path": None,
            "notes": [],
        }

        if client_name not in JSON_MCP_CLIENTS:
            # Non-JSON configs (Codex TOML / Hermes YAML): report non-destructive guidance
            action["notes"].append(
                f"Detected {client_name} ({action['format']}); non-JSON config left untouched. "
                "See examples/ for ready-to-paste MCP block."
            )
            actions.append(action)
            continue

        if existed:
            try:
                original = json.loads(cfg_path.read_text(encoding="utf-8", errors="replace"))
                if not isinstance(original, dict):
                    original = {}
            except Exception as exc:
                action["notes"].append(f"Skipped invalid JSON config: {exc}")
                actions.append(action)
                continue
        else:
            original = {}

        updated = copy.deepcopy(original)
        root_key = "mcp" if (client_name == "opencode" and "mcp" in updated) else "mcpServers"
        if not isinstance(updated.get(root_key), dict):
            updated[root_key] = {}
        servers = updated[root_key]

        if install_mcp and "omni-harness" not in servers:
            servers["omni-harness"] = _build_harness_entry()
            action["notes"].append("Added omni-harness stdio MCP server")
        elif install_mcp:
            action["notes"].append("omni-harness already configured (preserved)")

        if install_gateway and "omni-gateway" not in servers and "omni-orchestrator" not in servers:
            servers["omni-gateway"] = _build_gateway_entry(compact=compact_default)
            action["notes"].append("Added omni-gateway 5-tool MCP server")
        elif install_gateway:
            action["notes"].append("Gateway server already configured (preserved)")

        # Apply profile disabled toggles non-destructively if any servers exist
        if servers:
            resolved = mcp_profiles.resolve_profile_servers(
                prof_key,
                all_configured=servers.keys(),
                compact_gateway=compact_default,
            )
            enabled_set = set(resolved["enabled"])
            for sname, sentry in servers.items():
                if not isinstance(sentry, dict):
                    continue
                sentry["disabled"] = sname not in enabled_set
                if sname in mcp_profiles.GATEWAY_SERVER_NAMES:
                    env_map = sentry.get("env")
                    if not isinstance(env_map, dict):
                        env_map = {}
                        sentry["env"] = env_map
                    env_map["OMNI_ORCHESTRATOR_MODE"] = "gateway" if compact_default else "delta"
                    env_map["OMNI_META_COMPACT"] = "1" if compact_default else "0"
            action["enabled_count"] = len(resolved["enabled"])
            action["total_count"] = len(servers)

        changed = updated != original or (not existed and (install_mcp or install_gateway))
        action["changed"] = changed

        if changed and not dry_run:
            if existed:
                action["backup_path"] = _backup_file(cfg_path, backup_dir)
            _atomic_write_json(cfg_path, updated)
        elif changed and dry_run:
            action["notes"].append("Dry-run: no files modified")

        actions.append(action)

    skills_result: Optional[Dict[str, Any]] = None
    if install_skills:
        skills_result = _run_optional_skills_install(
            omni_home=resolved_omni_home,
            target_clients=target_clients,
            config_root=home_override,
            dry_run=dry_run,
            skills_pack=resolved_pack,
        )

    hooks_result: Optional[Dict[str, Any]] = None
    if install_hooks:
        hooks_result = _run_optional_hooks_install(
            clients_arg=clients,
            target_clients=target_clients,
            config_root=home_override,
            dry_run=dry_run,
        )

    instructions_result: Optional[Dict[str, Any]] = None
    if sync_instructions:
        if workspace_root is not None:
            sync_root = Path(workspace_root).expanduser()
        elif home_override is not None:
            sync_root = home_override
        else:
            sync_root = Path.cwd()
        instructions_result = _run_optional_sync_instructions(
            workspace_root=sync_root,
            dry_run=dry_run,
        )

    return {
        "ok": True,
        "dry_run": dry_run,
        "profile": prof_key,
        "skills_pack": resolved_pack,
        "omni_home": str(resolved_omni_home),
        "registry_path": str(registry_path),
        "detected_clients": sorted(k for k, p in detected_paths.items() if p.is_file()),
        "targeted_clients": target_clients,
        "actions": actions,
        "skills_install": skills_result,
        "hooks_install": hooks_result,
        "instructions_sync": instructions_result,
        "wire_all": None,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    configure_utf8_stdio()
    parser = argparse.ArgumentParser(prog="omni-setup", description="Cross-platform Omni Suite setup wizard")
    parser.add_argument("--clients", default="auto", help="Target clients: auto, all, or comma-separated list")
    parser.add_argument(
        "--profile",
        choices=list(mcp_profiles.BASE_PROFILES.keys()),
        default="core-coding",
        help="MCP profile to configure",
    )
    parser.add_argument("--dry-run", action="store_true", help="Preview planned changes without writing files")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    parser.add_argument("--yes", action="store_true", help="Non-interactive confirmation")
    parser.add_argument("--install-mcp", action="store_true", help="Register omni-harness stdio MCP server")
    parser.add_argument("--install-gateway", action="store_true", help="Register omni-gateway 5-tool MCP server")
    parser.add_argument("--install-skills", action="store_true", help="Install bundled Omni Suite starter skills")
    parser.add_argument(
        "--skills-pack",
        choices=("full", "core"),
        default="full",
        help="Starter skills pack to install when --install-skills is set (default: full)",
    )
    parser.add_argument("--install-hooks", action="store_true", help="Install portable omni-guard safety hooks")
    parser.add_argument(
        "--sync-instructions",
        action="store_true",
        help="Sync portable AGENTS.md / CLAUDE.md / GEMINI.md instructions via omni-bridge",
    )
    parser.add_argument(
        "--wire-all",
        action="store_true",
        help="One-command idempotent wiring of 6-event hooks, discipline rules, and native MCP servers via omni-wire",
    )
    parser.add_argument("--config-root", default=None, help="Override home directory root (for isolated testing)")
    parser.add_argument("--workspace", default=None, help="Workspace directory for --sync-instructions")

    args = parser.parse_args(argv)
    try:
        result = run_setup(
            clients=args.clients,
            profile=args.profile,
            dry_run=bool(args.dry_run),
            install_mcp=bool(args.install_mcp),
            install_gateway=bool(args.install_gateway),
            install_skills=bool(args.install_skills),
            install_hooks=bool(args.install_hooks),
            skills_pack=args.skills_pack,
            sync_instructions=bool(args.sync_instructions),
            wire_all=bool(args.wire_all),
            config_root=args.config_root,
            workspace_root=args.workspace,
        )
    except Exception as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": str(exc)}, indent=2))
        else:
            sys.stderr.write(f"omni-setup error: {exc}\n")
        return 1

    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        prefix = "[DRY-RUN] " if result["dry_run"] else ""
        print(f"{prefix}Omni Suite setup (profile={result['profile']}, home={result['omni_home']})")
        print(f"Detected clients: {', '.join(result['detected_clients']) or 'none'}")
        for act in result["actions"]:
            status = "changed" if act["changed"] else "unchanged"
            print(f"  - {act['client']}: {status} ({act['config_path']})")
            for note in act["notes"]:
                print(f"      * {note}")
        if result.get("skills_install") is not None:
            sk = result["skills_install"]
            print(f"Starter skills ({result['skills_pack']}): ok={sk.get('ok', False)}")
        if result.get("hooks_install") is not None:
            hk = result["hooks_install"]
            print(f"Safety guard hooks: ok={hk.get('ok', False)}")
        if result.get("instructions_sync") is not None:
            ins = result["instructions_sync"]
            print(f"Agent instructions sync: ok={ins.get('ok', False)}")
        if result.get("wire_all") is not None:
            wa = result["wire_all"]
            disc = wa.get("discovery") or {}
            print(
                f"Cross-surface wire-all: ok={wa.get('ok', False)} "
                f"(surfaces={disc.get('total_surfaces', 0)}, "
                f"hooks={disc.get('hooks_wired_count', 0)}, "
                f"rules={disc.get('rules_synced_count', 0)})"
            )

    return 0 if result.get("ok", True) else 1


__all__ = ["SUPPORTED_CLIENTS", "run_setup", "main"]

if __name__ == "__main__":
    raise SystemExit(main())
