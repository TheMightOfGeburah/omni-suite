"""Portable Cross-Agent Peer Bridge (``omni-bridge``):
- Cross-harness CLI + 10-provider API peer discovery (zero raw secrets).
- Bounded peer consultation via API providers (``RouterClient``) or local CLIs
  (``codex``, ``claude``, ``gemini``, ``agy``, ``opencode``, ``hermes``) with
  ``OMNI_REVIEW_CHILD=1`` anti-recursion protection, ``dry_run`` preview, and
  persisted redacted JSON receipts under ``$OMNI_HOME/state/peer_consults``.
- Portable cross-agent workspace instruction sync (``AGENTS.md``, ``CLAUDE.md``, ``GEMINI.md``).
- Cross-harness parity audit and 4-tool stdio JSON-RPC 2.0 MCP server.

Pure Python >=3.10 standard library only. Zero hardcoded user paths or secrets.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any, BinaryIO, Dict, List, Optional, Sequence, Tuple, Union

from . import __version__, collaboration, configure_utf8_stdio, get_omni_home
from .harness_engine import _atomic_write_text, detect_local_harnesses

PROTOCOL_VERSION = "2024-11-05"

DETECTED_CLI_PEERS: Tuple[str, ...] = (
    "claude",
    "codex",
    "gemini",
    "agy",
    "opencode",
    "hermes",
    "aider",
)

DISPATCHABLE_CLI_PEERS: Tuple[str, ...] = (
    "codex",
    "claude",
    "gemini",
    "agy",
    "opencode",
    "hermes",
)

CONSULT_MODES: Dict[str, str] = {
    "review": "Perform an independent, evidence-driven technical review. Highlight correctness, security, edge cases, and concrete fixes.",
    "design": "Evaluate architecture, tradeoffs, interface contracts, and failure modes. Recommend the simplest robust design.",
    "debug": "Identify the root cause from the provided evidence and propose a minimal verified fix.",
    "plan": "Break the objective into ordered, testable steps with explicit verification criteria.",
    "general": "Answer concisely and accurately based on the provided prompt and context.",
}

_REDACT_PATTERNS: Tuple[re.Pattern[str], ...] = (
    re.compile(r"\b" + "AI" + r"za[0-9A-Za-z_-]{12,}\b"),
    re.compile(r"(?<![A-Za-z0-9_-])" + "sk" + r"-[A-Za-z0-9_-]{12,}\b"),
    re.compile(r"\b" + "gh" + r"[pousr]_[A-Za-z0-9_]{12,}\b"),
    re.compile(r"\b" + "github" + r"_pat_[A-Za-z0-9_]{12,}\b"),
    re.compile(r"\b" + "xox" + r"[baprs]-[A-Za-z0-9-]{10,}\b"),
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{8,}"),
    re.compile(r"-----" + r"BEGIN [A-Z ]*PRIVATE KEY" + r"-----"),
)

_OPTIONAL_EXTRAS: Tuple[Tuple[str, str], ...] = (
    ("PySide6", "omni-suite[gui]"),
    ("PIL", "omni-suite[senses]"),
    ("psutil", "omni-suite[senses]"),
    ("numpy", "omni-suite[senses]"),
    ("playwright", "omni-suite[browser]"),
    ("pytesseract", "omni-suite[senses]"),
)

_NATIVE_MCP_SERVERS: Tuple[Dict[str, Any], ...] = (
    {"name": "omni-gateway", "cli": "omni-gateway", "tools": 5, "role": "Compact 5-tool meta-MCP gateway"},
    {"name": "omni-harness", "cli": "omni-harness", "tools": 27, "role": "Unified agent harness & CUA/senses/bridge hub"},
    {"name": "omni-senses", "cli": "omni-senses", "tools": 19, "role": "Desktop vision, audio, motor, telemetry & adapter MCP"},
    {"name": "omni-commander", "cli": "omni-commander", "tools": 24, "role": "Stateful PTY, async jobs, code intel & OpenAPI server"},
    {"name": "omni-bridge", "cli": "omni-bridge", "tools": 4, "role": "Cross-agent peer consultation & instruction sync MCP"},
)


def _utc_now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _redact_text(text: str) -> str:
    cleaned = str(text or "")
    for pat in _REDACT_PATTERNS:
        cleaned = pat.sub("<redacted>", cleaned)
    return cleaned


def _redact_obj(obj: Any) -> Any:
    if isinstance(obj, str):
        return _redact_text(obj)
    if isinstance(obj, list):
        return [_redact_obj(x) for x in obj]
    if isinstance(obj, dict):
        out: Dict[str, Any] = {}
        for k, v in obj.items():
            kl = str(k).lower()
            if any(tok in kl for tok in ("api_key", "secret", "password", "private_key")) and "masked" not in kl:
                out[str(k)] = "<redacted>"
            else:
                out[str(k)] = _redact_obj(v)
        return out
    return obj


def detect_peer_agents(env_path: Optional[Union[str, Path]] = None) -> Dict[str, Any]:
    """Detect installed peer agent CLIs and masked status for all 10 API providers."""
    cli_peers: Dict[str, Dict[str, Any]] = {}
    for name in DETECTED_CLI_PEERS:
        found = shutil.which(name) or ""
        cli_peers[name] = {
            "available": bool(found),
            "path": found,
            "dispatchable": name in DISPATCHABLE_CLI_PEERS,
        }

    provider_summary = collaboration.list_providers(env_path=env_path)
    available_cli = sorted(k for k, v in cli_peers.items() if v["available"])

    return {
        "ok": True,
        "cli_peers": cli_peers,
        "available_cli_peers": available_cli,
        "dispatchable_cli_peers": [p for p in DISPATCHABLE_CLI_PEERS if cli_peers[p]["available"]],
        "provider_count": provider_summary["provider_count"],
        "configured_provider_count": provider_summary["configured_count"],
        "configured_providers": provider_summary["configured_providers"],
        "active_provider": provider_summary["active_provider"],
        "providers": provider_summary["providers"],
        "review_child_guard_active": collaboration.is_review_child(),
    }


def _build_cli_command(peer: str, exe: str, prompt: str, *, model: Optional[str] = None) -> List[str]:
    if peer == "codex":
        cmd = [exe, "exec"]
        if model:
            cmd.extend(["-m", model])
        cmd.append(prompt)
        return cmd
    if peer == "claude":
        cmd = [exe, "-p", prompt]
        if model:
            cmd.extend(["--model", model])
        return cmd
    if peer == "gemini":
        cmd = [exe, "-p", prompt]
        if model:
            cmd.extend(["-m", model])
        return cmd
    if peer == "agy":
        return [exe, "-p", prompt]
    if peer == "opencode":
        cmd = [exe, "run"]
        if model:
            cmd.extend(["-m", model])
        cmd.append(prompt)
        return cmd
    if peer == "hermes":
        return [exe, "ask", prompt]
    return [exe, prompt]


def _resolve_peer_route(
    peer: str,
    *,
    model: Optional[str],
    env_path: Optional[Union[str, Path]],
) -> Tuple[str, str]:
    """Resolve ``(route_kind, target_name)`` where ``route_kind`` is ``'self'``, ``'api'``, or ``'cli'``."""
    raw = (peer or "auto").strip().lower()
    if raw in ("self", "local:self"):
        return "self", "self"
    if raw.startswith("api:"):
        target = raw[4:].strip()
        if target not in collaboration.PROVIDER_PRESETS:
            raise ValueError(f"Unknown API provider '{target}'. Supported: {', '.join(collaboration.PROVIDER_PRIORITY)}")
        return "api", target
    if raw.startswith("cli:"):
        target = raw[4:].strip()
        if target not in DISPATCHABLE_CLI_PEERS:
            raise ValueError(f"Unknown CLI peer '{target}'. Supported: {', '.join(DISPATCHABLE_CLI_PEERS)}")
        return "cli", target

    providers = collaboration.list_providers(env_path=env_path)
    configured = providers["configured_providers"]

    if raw == "auto":
        if configured:
            return "api", str(providers["active_provider"])
        for cli_name in DISPATCHABLE_CLI_PEERS:
            if shutil.which(cli_name):
                return "cli", cli_name
        return "api", "ollama"

    in_api = raw in collaboration.PROVIDER_PRESETS
    in_cli = raw in DISPATCHABLE_CLI_PEERS

    if in_api and not in_cli:
        return "api", raw
    if in_cli and not in_api:
        return "cli", raw
    if in_api and in_cli:
        # Both API preset and CLI exist (e.g. gemini, opencode): prefer API if configured or model given or CLI absent
        if providers["providers"][raw]["configured"] or model or not shutil.which(raw):
            return "api", raw
        return "cli", raw

    valid = sorted(set(collaboration.PROVIDER_PRIORITY) | set(DISPATCHABLE_CLI_PEERS) | {"auto", "self"})
    raise ValueError(f"Unknown peer '{peer}'. Supported: {', '.join(valid)}")


def _persist_consult_receipt(
    omni_home: Optional[Union[str, Path]],
    consult_id: str,
    record: Dict[str, Any],
) -> Path:
    base = Path(omni_home).expanduser().resolve() if omni_home else get_omni_home().resolve()
    receipt_dir = base / "state" / "peer_consults"
    receipt_dir.mkdir(parents=True, exist_ok=True)
    receipt_path = receipt_dir / f"{consult_id}.json"
    safe_record = _redact_obj(record)
    _atomic_write_text(receipt_path, json.dumps(safe_record, indent=2, ensure_ascii=False) + "\n")
    return receipt_path


def consult_peer(
    peer: str,
    prompt: str,
    *,
    context: str = "",
    mode: str = "review",
    model: Optional[str] = None,
    dry_run: bool = False,
    timeout: int = 60,
    env_path: Optional[Union[str, Path]] = None,
    omni_home: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Consult a peer AI model (10 API providers) or local peer CLI with persisted redacted receipts."""
    prompt_text = str(prompt or "").strip()
    if not prompt_text:
        return {"ok": False, "error": "Prompt is required."}

    mode_key = (mode or "review").strip().lower()
    if mode_key not in CONSULT_MODES:
        mode_key = "general"
    system_instruction = CONSULT_MODES[mode_key]

    try:
        route_kind, target = _resolve_peer_route(peer, model=model, env_path=env_path)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}

    consult_id = f"consult-{uuid.uuid4().hex[:12]}"
    created_at = _utc_now_iso()
    user_body = prompt_text if not context.strip() else f"Context:\n{context.strip()}\n\nRequest:\n{prompt_text}"

    result: Dict[str, Any]
    if route_kind == "self":
        result = {
            "ok": True,
            "consult_id": consult_id,
            "created_at": created_at,
            "requested_peer": peer,
            "route": "self",
            "target": "self",
            "self_first": True,
            "mode": mode_key,
            "dry_run": bool(dry_run),
            "provider": "self",
            "model": (model or "").strip() or "self",
            "instruction": system_instruction,
            "prompt_chars": len(prompt_text),
            "message": "Self-first route selected; caller executes directly without external provider lock-in.",
        }
    elif route_kind == "api":
        client = collaboration.RouterClient(provider=target, env_path=env_path)
        messages = [
            {"role": "system", "content": system_instruction},
            {"role": "user", "content": user_body},
        ]
        res = client.chat_completion(
            messages,
            model=model,
            timeout=max(1, int(timeout)),
            dry_run=bool(dry_run),
        )
        result = {
            "ok": bool(res.get("ok")),
            "consult_id": consult_id,
            "created_at": created_at,
            "requested_peer": peer,
            "route": "api",
            "target": target,
            "mode": mode_key,
            "dry_run": bool(dry_run),
            "provider": res.get("provider", target),
            "dialect": res.get("dialect", client._effective_dialect()),
            "model": res.get("model", model or client.default_model),
        }
        if dry_run:
            result["dispatch_plan"] = {
                "endpoint": res.get("endpoint"),
                "base_url": res.get("base_url"),
                "headers": res.get("headers", {}),
                "requires_key": res.get("requires_key"),
                "key_configured": res.get("key_configured"),
                "masked_key": res.get("masked_key"),
                "payload_preview": {
                    "model": res.get("model"),
                    "message_count": len(messages),
                },
            }
        elif res.get("ok"):
            result["status"] = res.get("status")
            result["response"] = _redact_obj(res.get("response"))
        else:
            result["error"] = _redact_text(str(res.get("error", "API consultation failed")))
    else:
        full_cli_prompt = f"[{mode_key.upper()}] {system_instruction}\n\n{user_body}"
        exe = shutil.which(target)
        cmd = _build_cli_command(target, exe or target, full_cli_prompt, model=model)

        if collaboration.is_review_child():
            result = {
                "ok": False,
                "blocked": True,
                "consult_id": consult_id,
                "created_at": created_at,
                "requested_peer": peer,
                "route": "cli",
                "target": target,
                "mode": mode_key,
                "dry_run": bool(dry_run),
                "error": "OMNI_REVIEW_CHILD recursion guard is active; nested CLI consultation refused.",
            }
        elif dry_run:
            result = {
                "ok": True,
                "consult_id": consult_id,
                "created_at": created_at,
                "requested_peer": peer,
                "route": "cli",
                "target": target,
                "mode": mode_key,
                "model": model,
                "dry_run": True,
                "dispatch_plan": {
                    "peer_available": bool(exe),
                    "executable": exe or target,
                    "command": [cmd[0], *cmd[1:-1], _redact_text(cmd[-1])[:240]],
                    "env_injected": {"OMNI_REVIEW_CHILD": "1"},
                    "timeout": max(1, int(timeout)),
                },
            }
        elif not exe:
            result = {
                "ok": False,
                "consult_id": consult_id,
                "created_at": created_at,
                "requested_peer": peer,
                "route": "cli",
                "target": target,
                "mode": mode_key,
                "dry_run": False,
                "error": f"Peer CLI '{target}' not found on PATH.",
            }
        else:
            child_env = os.environ.copy()
            child_env["OMNI_REVIEW_CHILD"] = "1"
            try:
                proc = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=max(1, int(timeout)),
                    env=child_env,
                )
                if proc.returncode == 0:
                    result = {
                        "ok": True,
                        "consult_id": consult_id,
                        "created_at": created_at,
                        "requested_peer": peer,
                        "route": "cli",
                        "target": target,
                        "mode": mode_key,
                        "model": model,
                        "dry_run": False,
                        "exit_code": 0,
                        "output": _redact_text(proc.stdout or ""),
                    }
                else:
                    err_text = (proc.stderr or proc.stdout or f"exit code {proc.returncode}").strip()
                    result = {
                        "ok": False,
                        "consult_id": consult_id,
                        "created_at": created_at,
                        "requested_peer": peer,
                        "route": "cli",
                        "target": target,
                        "mode": mode_key,
                        "model": model,
                        "dry_run": False,
                        "exit_code": int(proc.returncode),
                        "error": _redact_text(err_text[:1000]),
                    }
            except subprocess.TimeoutExpired:
                result = {
                    "ok": False,
                    "consult_id": consult_id,
                    "created_at": created_at,
                    "requested_peer": peer,
                    "route": "cli",
                    "target": target,
                    "mode": mode_key,
                    "dry_run": False,
                    "error": f"CLI peer '{target}' timed out after {timeout}s.",
                }
            except Exception as exc:
                result = {
                    "ok": False,
                    "consult_id": consult_id,
                    "created_at": created_at,
                    "requested_peer": peer,
                    "route": "cli",
                    "target": target,
                    "mode": mode_key,
                    "dry_run": False,
                    "error": _redact_text(str(exc)),
                }

    receipt_record = dict(result)
    receipt_record["prompt_preview"] = _redact_text(prompt_text)[:240]
    receipt_path = _persist_consult_receipt(omni_home, consult_id, receipt_record)
    result["receipt_path"] = str(receipt_path)
    return result


def _render_agent_instructions(title: str, target_filename: str) -> str:
    return (
        f"# {title}\n\n"
        f"> Portable cross-agent workspace instructions (`{target_filename}`) synced by Omni Suite (`omni-bridge`).\n"
        "> Compatible with Claude Code (`CLAUDE.md`), OpenAI Codex (`AGENTS.md`), Gemini CLI (`GEMINI.md`), and Antigravity.\n\n"
        "## Core Workflow & Guardrails\n"
        "- **Verify before claiming done**: Run tests, linters, and static checks after every edit.\n"
        "- **Atomic & minimal edits**: Prefer compare-and-swap writes (`omni_write_file` / `fs_write_cas`) or scoped patches (`omni_codex_apply_patch`).\n"
        "- **Zero secret leakage**: Never print, log, or commit `.env` files, API keys, tokens, or personal local paths.\n"
        "- **Token efficiency**: Route large command outputs through `omni-run` / `omni_execute_command` and keep MCP servers lean via `omni-mcp-profile`.\n"
        "- **Cross-agent review**: For high-impact changes, consult an independent peer via `omni-bridge consult` (honoring `OMNI_REVIEW_CHILD=1`).\n\n"
        "## Omni Suite Native Tooling\n"
        "- `omni-gateway`: Compact 5-tool meta-MCP proxy for lazy on-demand tool discovery.\n"
        "- `omni-harness`: Unified 27-tool MCP server (files, PTY, CUA senses, browser harness, long-horizon loops, peer bridge, skills).\n"
        "- `omni-commander`: 24-tool local developer commander (stdio MCP + OpenAPI 3.1.0 HTTP server).\n"
        "- `omni-senses`: 19-tool cross-platform vision, OCR, UIA, audio, motor, telemetry, and FS snapshot MCP server.\n"
        "- `omni-guard`: Pre-execution shell safety hooks for Claude Code, Gemini CLI, Codex, and Cursor.\n"
        "- `omni-skills`: Portable YAML-frontmatter `SKILL.md` playbooks.\n"
    )


def sync_agent_instructions(
    workspace_root: Union[str, Path],
    *,
    targets: Sequence[str] = ("AGENTS.md", "CLAUDE.md", "GEMINI.md"),
    title: str = "Omni Workspace Agent Instructions",
    overwrite: bool = False,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Write or sync clean portable cross-agent instructions across workspace instruction files."""
    root = Path(workspace_root).expanduser().resolve()
    if not root.exists():
        if dry_run:
            pass
        else:
            root.mkdir(parents=True, exist_ok=True)
    elif not root.is_dir():
        return {"ok": False, "error": f"Workspace root is not a directory: {root}"}

    target_list = [str(t).strip() for t in targets if str(t).strip()]
    if not target_list:
        return {"ok": False, "error": "At least one target filename is required."}

    written: List[str] = []
    skipped: List[str] = []
    files_report: List[Dict[str, Any]] = []

    for rel_name in target_list:
        rel_path = Path(rel_name)
        if rel_path.is_absolute() or ".." in rel_path.parts:
            return {"ok": False, "error": f"Target path escapes workspace root: {rel_name}"}
        dest = (root / rel_path).resolve()
        try:
            dest.relative_to(root)
        except ValueError:
            return {"ok": False, "error": f"Target path escapes workspace root: {rel_name}"}

        existed = dest.is_file()
        if existed and not overwrite:
            skipped.append(rel_name)
            files_report.append(
                {
                    "target": rel_name,
                    "path": str(dest),
                    "status": "skipped",
                    "existed": True,
                }
            )
            continue

        content = _render_agent_instructions(title, rel_name)
        if not dry_run:
            _atomic_write_text(dest, content)
        written.append(rel_name)
        files_report.append(
            {
                "target": rel_name,
                "path": str(dest),
                "status": ("planned-overwrite" if existed else "planned-write") if dry_run else ("overwritten" if existed else "written"),
                "existed": existed,
                "bytes": len(content.encode("utf-8")),
            }
        )

    return {
        "ok": True,
        "workspace": str(root),
        "title": title,
        "dry_run": bool(dry_run),
        "overwrite": bool(overwrite),
        "written": written,
        "skipped": skipped,
        "written_count": len(written),
        "skipped_count": len(skipped),
        "files": files_report,
    }


def audit_harnesses(
    omni_home: Optional[Union[str, Path]] = None,
    env_path: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Generate a comprehensive cross-harness parity and readiness report (zero raw secrets)."""
    resolved_home = Path(omni_home).expanduser().resolve() if omni_home else get_omni_home().resolve()
    peers_info = detect_peer_agents(env_path=env_path)
    local_info = detect_local_harnesses()

    # Lazy imports to keep startup fast and resilient across parallel modules
    mcp_profile_names: List[str] = []
    mcp_pack_names: List[str] = []
    try:
        from . import mcp_profiles

        mcp_profile_names = sorted(mcp_profiles.BASE_PROFILES.keys())
        mcp_pack_names = sorted(mcp_profiles.DEFAULT_DOMAIN_PACKS.keys())
    except Exception:
        pass

    starter_skills_count = 0
    try:
        from . import starter_skills

        starter_skills_count = len(starter_skills.list_starter_skills())
    except Exception:
        pass

    guard_rules_count = 0
    try:
        from . import guard

        guard_rules_count = len(guard.load_rules())
    except Exception:
        pass

    catalog_entries_count = 0
    try:
        from . import catalog

        catalog_entries_count = int(catalog.list_catalog().get("count", 0))
    except Exception:
        pass

    optional_extras: Dict[str, Dict[str, Any]] = {}
    for mod_name, extra_hint in _OPTIONAL_EXTRAS:
        available = importlib.util.find_spec(mod_name) is not None
        optional_extras[mod_name] = {"available": available, "extra": extra_hint}

    return {
        "ok": True,
        "version": __version__,
        "omni_home": str(resolved_home),
        "cli_peers": peers_info["cli_peers"],
        "available_cli_peers": peers_info["available_cli_peers"],
        "available_runtimes": local_info["available_runtimes"],
        "providers_summary": {
            "provider_count": peers_info["provider_count"],
            "configured_count": peers_info["configured_provider_count"],
            "configured_providers": peers_info["configured_providers"],
            "active_provider": peers_info["active_provider"],
            "providers": {
                pname: {
                    "configured": bool(pdata.get("configured")),
                    "ready": bool(pdata.get("ready")),
                    "dialect": pdata.get("dialect"),
                    "default_model": pdata.get("default_model"),
                    "masked_key": pdata.get("masked_key"),
                }
                for pname, pdata in peers_info["providers"].items()
            },
        },
        "mcp_profiles": {
            "presets": mcp_profile_names,
            "preset_count": len(mcp_profile_names),
            "domain_packs": mcp_pack_names,
            "domain_pack_count": len(mcp_pack_names),
        },
        "bundled_skills_count": starter_skills_count,
        "guard_rules_count": guard_rules_count,
        "catalog_entries_count": catalog_entries_count,
        "optional_extras": optional_extras,
        "native_mcp_servers": list(_NATIVE_MCP_SERVERS),
        "review_child_guard_active": peers_info["review_child_guard_active"],
    }


TOOL_DEFINITIONS: List[Dict[str, Any]] = [
    {
        "name": "consult_peer",
        "description": "Consult self (model-agnostic self-first) or an external AI peer via any of the 10 API providers or local peer CLIs with redacted JSON receipts.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "peer": {"type": "string", "default": "auto"},
                "prompt": {"type": "string"},
                "context": {"type": "string", "default": ""},
                "mode": {"type": "string", "enum": list(CONSULT_MODES.keys()), "default": "review"},
                "model": {"type": "string"},
                "dry_run": {"type": "boolean", "default": False},
                "timeout": {"type": "integer", "default": 60},
                "env_path": {"type": "string"},
            },
            "required": ["prompt"],
        },
    },
    {
        "name": "peer_list",
        "description": "List detected local peer agent CLIs and masked configuration status of all 10 API providers.",
        "inputSchema": {
            "type": "object",
            "properties": {"env_path": {"type": "string"}},
        },
    },
    {
        "name": "sync_agent_instructions",
        "description": "Write or sync portable cross-agent instructions (AGENTS.md, CLAUDE.md, GEMINI.md) inside a workspace.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "workspace_root": {"type": "string"},
                "targets": {"type": "array", "items": {"type": "string"}},
                "title": {"type": "string", "default": "Omni Workspace Agent Instructions"},
                "overwrite": {"type": "boolean", "default": False},
                "dry_run": {"type": "boolean", "default": False},
            },
        },
    },
    {
        "name": "harness_audit",
        "description": "Return a cross-harness parity report covering CLIs, masked providers, MCP profiles, skills, guard rules, catalog, and optional extras.",
        "inputSchema": {
            "type": "object",
            "properties": {"env_path": {"type": "string"}},
        },
    },
]


class OmniBridgeServer:
    """4-tool stdio JSON-RPC 2.0 MCP server for cross-agent peer consultation and parity."""

    def __init__(
        self,
        workspace: Optional[Union[str, Path]] = None,
        omni_home: Optional[Union[str, Path]] = None,
    ) -> None:
        self.workspace = Path(workspace).expanduser().resolve() if workspace else Path.cwd().resolve()
        self.omni_home = Path(omni_home).expanduser().resolve() if omni_home else get_omni_home().resolve()

    def call_tool(self, name: str, arguments: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        args = dict(arguments or {})

        if name == "consult_peer":
            return consult_peer(
                str(args.get("peer", "auto")),
                str(args.get("prompt", "")),
                context=str(args.get("context", "")),
                mode=str(args.get("mode", "review")),
                model=args.get("model"),
                dry_run=bool(args.get("dry_run", False)),
                timeout=int(args.get("timeout", 60)),
                env_path=args.get("env_path"),
                omni_home=self.omni_home,
            )
        if name == "peer_list":
            return detect_peer_agents(env_path=args.get("env_path"))
        if name == "sync_agent_instructions":
            ws = args.get("workspace_root") or args.get("workspace") or str(self.workspace)
            raw_targets = args.get("targets")
            targets = tuple(raw_targets) if isinstance(raw_targets, (list, tuple)) and raw_targets else ("AGENTS.md", "CLAUDE.md", "GEMINI.md")
            return sync_agent_instructions(
                ws,
                targets=targets,
                title=str(args.get("title", "Omni Workspace Agent Instructions")),
                overwrite=bool(args.get("overwrite", False)),
                dry_run=bool(args.get("dry_run", False)),
            )
        if name == "harness_audit":
            return audit_harnesses(omni_home=self.omni_home, env_path=args.get("env_path"))

        return {"ok": False, "error": f"Unknown tool '{name}'"}

    def handle_jsonrpc(self, message: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        req_id = message.get("id")
        method = str(message.get("method", ""))
        params = message.get("params") if isinstance(message.get("params"), dict) else {}

        if method.startswith("notifications/") or (req_id is None and method == "initialized"):
            return None

        try:
            if method == "initialize":
                result: Dict[str, Any] = {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "omni-bridge", "version": __version__},
                }
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": TOOL_DEFINITIONS}
            elif method == "resources/list":
                result = {"resources": []}
            elif method == "prompts/list":
                result = {"prompts": []}
            elif method == "tools/call":
                p_dict: Dict[str, Any] = params if isinstance(params, dict) else {}
                tname = str(p_dict.get("name", ""))
                _raw_targs = p_dict.get("arguments")
                targs: Dict[str, Any] = _raw_targs if isinstance(_raw_targs, dict) else {}
                payload = self.call_tool(tname, targs)
                result = {
                    "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}],
                    "isError": not bool(payload.get("ok", True)),
                }
            else:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"Method not found: {method}"},
                }
            return {"jsonrpc": "2.0", "id": req_id, "result": result}
        except Exception as exc:
            return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32000, "message": str(exc)}}

    @staticmethod
    def _emit(writer: BinaryIO, payload: Dict[str, Any], use_cl: bool) -> None:
        encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        if use_cl:
            writer.write(f"Content-Length: {len(encoded)}\r\n\r\n".encode("ascii") + encoded)
        else:
            writer.write(encoded + b"\n")
        writer.flush()

    def serve_stdio(
        self,
        in_stream: Optional[BinaryIO] = None,
        out_stream: Optional[BinaryIO] = None,
    ) -> int:
        reader = in_stream or sys.stdin.buffer
        writer = out_stream or sys.stdout.buffer
        while True:
            line = reader.readline()
            if not line:
                break
            stripped = line.strip()
            if not stripped:
                continue
            use_cl = False
            if stripped.lower().startswith(b"content-length:"):
                use_cl = True
                length = int(stripped.split(b":", 1)[1].strip())
                while True:
                    hdr = reader.readline()
                    if not hdr or hdr in (b"\r\n", b"\n"):
                        break
                raw_body = reader.read(length)
            else:
                raw_body = stripped
            try:
                msg = json.loads(raw_body.decode("utf-8", errors="replace"))
            except json.JSONDecodeError:
                err = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
                self._emit(writer, err, use_cl)
                continue
            if not isinstance(msg, dict):
                continue
            resp = self.handle_jsonrpc(msg)
            if resp is not None:
                self._emit(writer, resp, use_cl)
        return 0


def _build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--json",
        action="store_true",
        default=argparse.SUPPRESS,
        dest="as_json",
        help="Emit machine-readable JSON output.",
    )

    parser = argparse.ArgumentParser(
        prog="omni-bridge",
        description="Cross-agent peer consultation, instruction sync, harness parity audit, and 4-tool MCP server.",
        parents=[common],
    )
    parser.add_argument("--stdio", action="store_true", help="Run stdio JSON-RPC 2.0 MCP server (default if no subcommand).")
    parser.add_argument("--list-tools", action="store_true", dest="list_tools", help="List the 4 MCP tools and exit.")
    parser.add_argument("--workspace", default=None, help="Default workspace directory.")
    parser.add_argument("--omni-home", default=None, dest="omni_home", help="Override OMNI_HOME directory.")

    sub = parser.add_subparsers(dest="command")

    p_peers = sub.add_parser("peers", parents=[common], help="List detected peer CLIs and masked API providers.")
    p_peers.add_argument("--env-file", default=None, dest="env_file", help="Optional .env override path.")

    p_consult = sub.add_parser("consult", parents=[common], help="Consult an API provider or local peer CLI.")
    p_consult.add_argument("--peer", default="auto", help="Target peer ('auto', API provider, or CLI name).")
    p_consult.add_argument("--prompt", required=True, help="Prompt text for the peer.")
    p_consult.add_argument("--context", default="", help="Optional context block.")
    p_consult.add_argument("--mode", default="review", choices=list(CONSULT_MODES.keys()), help="Consultation mode.")
    p_consult.add_argument("--model", default=None, help="Optional model override.")
    p_consult.add_argument("--timeout", type=int, default=60, help="Timeout in seconds.")
    p_consult.add_argument("--env-file", default=None, dest="env_file", help="Optional .env override path.")
    p_consult.add_argument("--omni-home", default=None, dest="sub_omni_home", help="Override OMNI_HOME directory.")
    p_consult.add_argument("--dry-run", action="store_true", dest="dry_run", help="Preview dispatch plan without executing.")

    p_sync = sub.add_parser("sync-instructions", parents=[common], help="Sync AGENTS.md / CLAUDE.md / GEMINI.md.")
    p_sync.add_argument("--workspace", default=None, dest="sub_workspace", help="Workspace directory (default: cwd).")
    p_sync.add_argument("--targets", nargs="+", default=["AGENTS.md", "CLAUDE.md", "GEMINI.md"], help="Target filenames.")
    p_sync.add_argument("--title", default="Omni Workspace Agent Instructions", help="Document title.")
    p_sync.add_argument("--overwrite", action="store_true", help="Overwrite existing instruction files.")
    p_sync.add_argument("--dry-run", action="store_true", dest="dry_run", help="Preview without writing files.")

    p_audit = sub.add_parser("audit", parents=[common], help="Run cross-harness parity and readiness audit.")
    p_audit.add_argument("--omni-home", default=None, dest="sub_omni_home", help="Override OMNI_HOME directory.")
    p_audit.add_argument("--env-file", default=None, dest="env_file", help="Optional .env override path.")

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    configure_utf8_stdio()
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    as_json = bool(getattr(args, "as_json", False))

    if args.list_tools:
        if as_json:
            print(json.dumps({"ok": True, "count": len(TOOL_DEFINITIONS), "tools": TOOL_DEFINITIONS}, indent=2))
        else:
            print(f"Omni Bridge tools ({len(TOOL_DEFINITIONS)}):")
            for tool in TOOL_DEFINITIONS:
                print(f"  - {tool['name']}: {tool['description']}")
        return 0

    if args.command == "peers":
        res = detect_peer_agents(env_path=args.env_file)
        if as_json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
        else:
            print(
                f"Peer CLIs: {', '.join(res['available_cli_peers']) or 'none'} | "
                f"Active API provider: {res['active_provider']} "
                f"({res['configured_provider_count']}/{res['provider_count']} configured)"
            )
        return 0

    if args.command == "consult":
        res = consult_peer(
            args.peer,
            args.prompt,
            context=args.context,
            mode=args.mode,
            model=args.model,
            dry_run=bool(args.dry_run),
            timeout=args.timeout,
            env_path=args.env_file,
            omni_home=args.sub_omni_home or args.omni_home,
        )
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0 if res.get("ok") else 1

    if args.command == "sync-instructions":
        ws = args.sub_workspace or args.workspace or str(Path.cwd())
        res = sync_agent_instructions(
            ws,
            targets=args.targets,
            title=args.title,
            overwrite=bool(args.overwrite),
            dry_run=bool(args.dry_run),
        )
        if as_json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
        elif res.get("ok"):
            mode_tag = "DRY-RUN" if res["dry_run"] else "SYNCED"
            print(f"[{mode_tag}] workspace={res['workspace']} written={res['written_count']} skipped={res['skipped_count']}")
            for item in res["files"]:
                print(f"  - {item['target']} ({item['status']}): {item['path']}")
        else:
            print(f"Error: {res.get('error')}", file=sys.stderr)
        return 0 if res.get("ok") else 1

    if args.command == "audit":
        res = audit_harnesses(
            omni_home=args.sub_omni_home or args.omni_home,
            env_path=args.env_file,
        )
        if as_json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
        else:
            ps = res["providers_summary"]
            print(
                f"Omni Bridge Audit v{res['version']} | "
                f"Peers: {len(res['available_cli_peers'])} CLI, "
                f"{ps['configured_count']}/{ps['provider_count']} API providers | "
                f"Skills: {res['bundled_skills_count']} | "
                f"Guard rules: {res['guard_rules_count']} | "
                f"Catalog: {res['catalog_entries_count']}"
            )
        return 0

    server = OmniBridgeServer(workspace=args.workspace, omni_home=args.omni_home)
    return server.serve_stdio()


__all__ = [
    "PROTOCOL_VERSION",
    "DETECTED_CLI_PEERS",
    "DISPATCHABLE_CLI_PEERS",
    "CONSULT_MODES",
    "TOOL_DEFINITIONS",
    "detect_peer_agents",
    "consult_peer",
    "sync_agent_instructions",
    "audit_harnesses",
    "OmniBridgeServer",
    "main",
]

if __name__ == "__main__":
    raise SystemExit(main())
