"""Universal Capability Resolver, Subscription-First Router & Dynamic Skill/MCP Forge (``omni-forge``).

Pure Python >=3.10 standard library only. Zero hardcoded user paths or secrets.

Solves the "capabilities for every possible scenario — even ones that don't exist yet"
problem across CLIs, IDEs, Chats, and Clouds with strict engineering discipline:

1. **Discover & Resolve Existing Capabilities First**:
   - Searches starter/local skills, the 45+ MCP catalog, signed-in subscription
     CLIs (``claude``, ``codex``, ``agy``, ``gemini``, ``opencode``), chat
     connectors (ChatGPT Private MCP Tunnel, Claude Desktop, Mumo), and cloud
     CLIs (``gh``, ``cf`` vs ``wrangler`` honoring Cloudflare rules, ``gcloud``,
     ``firebase``, ``vercel``, ``netlify``, ``docker``, ``kubectl``).
   - Separates ``catalog_match``, ``callable_route``, and ``verified_probe``
     statuses so installed tools are never confused with verified execution.
2. **Subscription-First Routing (Fail-Closed on Paid Spend)**:
   - Prefers signed-in subscriptions first and refuses paid API fallback unless
     explicitly enabled by ``capability_forge.allow_paid_api_fallback``.
3. **Deterministic On-Demand Skill + Stdio MCP Server Forge (Quarantine-First)**:
   - When no existing skill or MCP covers a novel scenario, deterministically
     scaffolds into an isolated quarantine folder:
     - ``SKILL.md`` (concise frontmatter + 6-step Omni-Method + typed receipt)
     - ``server.py`` (real runnable zero-dep stdio JSON-RPC 2.0 MCP server with
       pinned protocol version ``2025-11-25``, protocol-only stdout, typed tool
       binding, validated argv, zero ``shell=True``)
     - ``manifest.json`` (explicit filesystem roots, network OFF by default,
       side-effect class, content SHA-256)
     - ``test_server.py`` (fresh-process stdlib ``unittest`` smoke test)
     - ``registration_draft.json`` (reviewable config snippets for Antigravity,
       Claude, Codex, Gemini CLI, OpenCode, and Chat/Cloud connectors)
   - Forged artifacts remain inert/quarantined until ``verify_forged_capability``
     passes in a fresh subprocess AND explicit promotion is requested.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import configure_utf8_stdio, ensure_omni_dirs
from .catalog import search_catalog
from .starter_skills import list_starter_skills

MCP_PROTOCOL_VERSION = "2025-11-25"
VALID_SCOPES: Tuple[str, ...] = ("cli", "ide", "chat", "cloud", "universal")
VALID_SIDE_EFFECTS: Tuple[str, ...] = ("read_only", "local_write", "network")
_SLUG_RE = re.compile(r"[^a-z0-9]+")
_WORD_RE = re.compile(r"[a-z0-9][a-z0-9_-]{1,}")

OMNI_METHOD_RECEIPT_SCHEMA: Dict[str, Any] = {
    "outcome": "",
    "invariant": "",
    "access_proof": {"op": "", "result": ""},
    "baseline": {"cmd": "", "exit": 1, "fails_for": ""},
    "change": {"paths": [], "pre_hash": "", "post_hash": ""},
    "verify": {"cmd": "", "exit": 0, "fresh_process": True, "boundary_case": ""},
    "limits": [],
    "untested": [],
    "next_check": "",
    "lesson": "",
}


def _utc_now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def slugify(name: str) -> str:
    s = _SLUG_RE.sub("-", name.strip().lower()).strip("-")
    return (s[:48] or "custom-capability").strip("-")


def _load_forge_config(
    *,
    config_path: Optional[Path] = None,
    omni_home: Optional[Path] = None,
) -> Dict[str, Any]:
    defaults: Dict[str, Any] = {
        "enabled": True,
        "auto_resolve_missing": True,
        "auto_scaffold_on_gap": True,
        "quarantine_before_register": True,
        "require_smoke_test_pass": True,
        "default_network_access": False,
        "prefer_subscriptions_first": True,
        "allow_paid_api_fallback": False,
        "subscription_cli_order": ["claude", "codex", "agy", "gemini", "opencode"],
        "omni_method_receipt_required": True,
    }
    try:
        from . import config as omni_config

        loaded = omni_config.load_config(
            config_path=config_path,
            omni_home=omni_home,
            apply_env=True,
            include_sources=False,
        )
        section = loaded.get("capability_forge", {}) if isinstance(loaded, dict) else {}
        if isinstance(section, dict):
            merged = dict(defaults)
            merged.update(section)
            return merged
    except Exception:
        pass
    return defaults


def _has_wrangler_config(project_dir: Optional[Path]) -> bool:
    if project_dir is None or not project_dir.is_dir():
        return False
    return any(
        (project_dir / fname).is_file()
        for fname in ("wrangler.toml", "wrangler.json", "wrangler.jsonc")
    )


def discover_subscription_routes(
    *,
    home_dir: Optional[Path] = None,
    project_dir: Optional[Path] = None,
    config_path: Optional[Path] = None,
    omni_home: Optional[Path] = None,
) -> Dict[str, Any]:
    """Inspect signed-in subscription CLIs, Chat connectors, and Cloud CLIs without printing secrets."""
    home = Path(home_dir) if home_dir is not None else Path.home()
    cfg = _load_forge_config(config_path=config_path, omni_home=omni_home)
    raw_order = cfg.get("subscription_cli_order") or ["claude", "codex", "agy", "gemini", "opencode"]
    if isinstance(raw_order, str):
        order = [s.strip().lower() for s in raw_order.split(",") if s.strip()]
    else:
        order = [str(s).strip().lower() for s in raw_order if str(s).strip()]
    if not order:
        order = ["claude", "codex", "agy", "gemini", "opencode"]

    auth_markers: Dict[str, Tuple[Path, ...]] = {
        "claude": (home / ".claude" / ".credentials.json", home / ".claude.json"),
        "codex": (home / ".codex" / "auth.json",),
        "agy": (home / ".gemini" / "antigravity-cli" / "settings.json", home / ".gemini" / "antigravity" / "mcp_config.json"),
        "gemini": (home / ".gemini" / "oauth_creds.json", home / ".gemini" / "settings.json"),
        "opencode": (home / ".config" / "opencode" / "opencode.json",),
    }

    subscription_clis: List[Dict[str, Any]] = []
    for cli_name in order:
        exe = shutil.which(cli_name)
        markers = auth_markers.get(cli_name, ())
        has_auth = any(m.is_file() and m.stat().st_size > 2 for m in markers)
        status = "callable_route" if (exe and has_auth) else ("installed_no_auth" if exe else "not_installed")
        subscription_clis.append(
            {
                "name": cli_name,
                "scope": "cli",
                "billing_mode": "subscription",
                "installed": bool(exe),
                "auth_detected": has_auth,
                "status": status,
            }
        )

    # Chat connectors
    tunnel_file = home / ".omni-commander" / "private_tunnel_state.json"
    tunnel_ok = False
    if tunnel_file.is_file():
        try:
            tdata = json.loads(tunnel_file.read_text(encoding="utf-8", errors="replace"))
            tunnel_ok = str(tdata.get("status", "")).upper() == "HEALTHY"
        except Exception:
            tunnel_ok = False

    claude_desktop_cfg = (
        home / "AppData" / "Roaming" / "Claude" / "claude_desktop_config.json"
        if sys.platform == "win32"
        else home / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
    )
    chat_routes: List[Dict[str, Any]] = [
        {
            "name": "chatgpt-private-tunnel",
            "scope": "chat",
            "billing_mode": "subscription",
            "status": "callable_route" if tunnel_ok else ("configured" if tunnel_file.is_file() else "not_configured"),
        },
        {
            "name": "claude-desktop-mcp",
            "scope": "chat",
            "billing_mode": "subscription",
            "status": "configured" if claude_desktop_cfg.is_file() else "not_configured",
        },
        {
            "name": "antigravity-conversations",
            "scope": "chat",
            "billing_mode": "subscription",
            "status": (
                "callable_route"
                if (os.environ.get("ANTIGRAVITY_LS_ADDRESS") and os.environ.get("ANTIGRAVITY_CSRF_TOKEN"))
                else "host_shell_only"
            ),
        },
    ]

    # Cloud CLIs (explicitly honor Cloudflare rule: cf default unless wrangler config present)
    wrangler_cfg = _has_wrangler_config(project_dir)
    preferred_cf = "wrangler" if wrangler_cfg else "cf"
    cloud_specs: Tuple[Tuple[str, str], ...] = (
        ("github", "gh"),
        ("cloudflare", preferred_cf),
        ("gcp", "gcloud"),
        ("firebase", "firebase"),
        ("vercel", "vercel"),
        ("netlify", "netlify"),
        ("docker", "docker"),
        ("kubernetes", "kubectl"),
    )
    cloud_routes: List[Dict[str, Any]] = []
    for provider, bin_name in cloud_specs:
        exe = shutil.which(bin_name)
        cloud_routes.append(
            {
                "provider": provider,
                "cli": bin_name,
                "scope": "cloud",
                "installed": bool(exe),
                "status": "callable_route" if exe else "not_installed",
                "note": (
                    "wrangler selected (project wrangler config detected)"
                    if (provider == "cloudflare" and wrangler_cfg)
                    else ("cf selected by default (no wrangler config)" if provider == "cloudflare" else "")
                ),
            }
        )

    active_subs = [c["name"] for c in subscription_clis if c["status"] == "callable_route"]
    return {
        "ok": True,
        "checked_at": _utc_now_iso(),
        "prefer_subscriptions_first": bool(cfg.get("prefer_subscriptions_first", True)),
        "allow_paid_api_fallback": bool(cfg.get("allow_paid_api_fallback", False)),
        "active_subscription_clis": active_subs,
        "subscription_clis": subscription_clis,
        "chat_routes": chat_routes,
        "cloud_routes": cloud_routes,
    }


def resolve_capability(
    scenario: str,
    *,
    scope: str = "universal",
    home_dir: Optional[Path] = None,
    project_dir: Optional[Path] = None,
    config_path: Optional[Path] = None,
    omni_home: Optional[Path] = None,
) -> Dict[str, Any]:
    """Search existing skills, MCP catalog, subscription CLIs, chats, and clouds before scaffolding."""
    tokens = set(_WORD_RE.findall(scenario.lower()))
    # 1. Starter skills match
    raw_skills = list_starter_skills()
    skills_iter = raw_skills.get("skills", []) if isinstance(raw_skills, dict) else (raw_skills or [])
    skill_matches: List[Dict[str, Any]] = []
    for sk in skills_iter:
        if not isinstance(sk, dict):
            continue
        hay = f"{sk.get('id', '')} {sk.get('name', '')} {sk.get('description', '')} {' '.join(sk.get('tags', []))}".lower()
        overlap = sorted(tokens & set(_WORD_RE.findall(hay)))
        if overlap:
            skill_matches.append(
                {
                    "id": sk.get("id") or sk.get("name"),
                    "description": sk.get("description", ""),
                    "score": len(overlap),
                    "matched_terms": overlap[:6],
                    "status": "catalog_match",
                }
            )
    skill_matches.sort(key=lambda x: (-x["score"], str(x["id"])))

    # 2. MCP catalog match
    catalog_raw = search_catalog(scenario, limit=6)
    catalog_entries = catalog_raw.get("results", []) if isinstance(catalog_raw, dict) else (catalog_raw or [])
    catalog_matches: List[Dict[str, Any]] = []
    for entry in catalog_entries:
        if not isinstance(entry, dict):
            continue
        hay = f"{entry.get('id', '')} {entry.get('name', '')} {entry.get('description', '')} {' '.join(entry.get('tags', []))}".lower()
        overlap = sorted(tokens & set(_WORD_RE.findall(hay)))
        catalog_matches.append(
            {
                "id": entry.get("id") or entry.get("name"),
                "category": entry.get("category", ""),
                "description": entry.get("description", ""),
                "matched_terms": overlap[:6],
                "term_overlap": len(overlap),
                "score": float(entry.get("score", 0.0)),
                "status": "catalog_match",
            }
        )

    # 3. Live subscription / chat / cloud routes
    routes = discover_subscription_routes(
        home_dir=home_dir,
        project_dir=project_dir,
        config_path=config_path,
        omni_home=omni_home,
    )
    matching_routes: List[Dict[str, Any]] = []
    for r in routes["subscription_clis"] + routes["chat_routes"] + routes["cloud_routes"]:
        hay = f"{r.get('name', '')} {r.get('provider', '')} {r.get('cli', '')} {r.get('scope', '')}".lower()
        if tokens & set(_WORD_RE.findall(hay)):
            matching_routes.append(r)

    min_terms = 1 if len(tokens) <= 1 else 2
    strong_hit = bool(
        (skill_matches and skill_matches[0]["score"] >= min_terms)
        or (catalog_matches and catalog_matches[0]["term_overlap"] >= min_terms)
        or any(r.get("status") == "callable_route" for r in matching_routes)
    )
    resolution_status = "covered" if strong_hit else "unmet_capability"
    return {
        "ok": True,
        "scenario": scenario,
        "scope": scope if scope in VALID_SCOPES else "universal",
        "status": resolution_status,
        "needs_forge": not strong_hit,
        "skill_matches": skill_matches[:5],
        "catalog_matches": catalog_matches[:5],
        "matching_routes": matching_routes[:6],
        "active_subscription_clis": routes["active_subscription_clis"],
        "recommended_slug": slugify(scenario),
    }


def _render_skill_md(
    *,
    slug: str,
    title: str,
    scenario: str,
    scope: str,
    tool_name: str,
) -> str:
    short_desc = f"Omni-Forge {scope} capability for {title}."
    if len(short_desc) > 120:
        short_desc = short_desc[:117].rstrip() + "..."
    receipt_json = json.dumps(OMNI_METHOD_RECEIPT_SCHEMA, indent=2)
    return (
        f"---\n"
        f"name: {slug}\n"
        f"description: {short_desc}\n"
        f"---\n\n"
        f"# {title}\n\n"
        f"Forged for scenario: `{scenario}` (scope: `{scope}`, MCP tool: `{tool_name}`).\n\n"
        f"## Omni-Method Execution Steps\n"
        f"1. **Outcome & Invariant**: Define the exact target outcome, what must remain unchanged, and a discriminating test case.\n"
        f"2. **Access Proof**: Verify local/chat/cloud interface access with a small read before writing.\n"
        f"3. **Baseline**: Record a pre-change hash or failing baseline check (`exit != 0`).\n"
        f"4. **Smallest Scoped Change**: Apply atomic changes inside declared filesystem/service roots only.\n"
        f"5. **Fresh-Process Verification**: Run `{tool_name}` and `python -B -m unittest` in a fresh process.\n"
        f"6. **Typed Receipt**: Emit the machine-checkable Omni-Method receipt before promoting out of quarantine:\n\n"
        f"```json\n{receipt_json}\n```\n"
    )


def _render_stdio_mcp_server(
    *,
    slug: str,
    title: str,
    scope: str,
    tool_name: str,
    description: str,
    side_effect_class: str,
) -> str:
    safe_desc = description.replace('"', '\\"')
    safe_title = title.replace('"', '\\"')
    return f'''#!/usr/bin/env python3
"""Quarantined stdio JSON-RPC 2.0 MCP Server generated by Omni-Forge.

Capability: {safe_title} ({slug})
Scope: {scope} | Side-Effect Class: {side_effect_class}
Protocol: MCP {MCP_PROTOCOL_VERSION} (protocol-only stdout; diagnostics to stderr).
"""

from __future__ import annotations

import hashlib
import json
import sys
from typing import Any, Dict

PROTOCOL_VERSION = "{MCP_PROTOCOL_VERSION}"
SERVER_INFO = {{"name": "{slug}-mcp", "version": "0.1.0"}}
TOOL_NAME = "{tool_name}"
TOOL_SCHEMA = {{
    "name": TOOL_NAME,
    "description": "{safe_desc}",
    "inputSchema": {{
        "type": "object",
        "properties": {{
            "action": {{
                "type": "string",
                "enum": ["inspect", "plan", "verify"],
                "default": "inspect",
            }},
            "payload": {{
                "type": "object",
                "default": {{}},
            }},
        }},
        "additionalProperties": False,
    }},
}}


def execute_tool(arguments: Dict[str, Any]) -> Dict[str, Any]:
    action = str(arguments.get("action") or "inspect").strip().lower()
    if action not in ("inspect", "plan", "verify"):
        raise ValueError(f"Unsupported action: {{action}}")
    payload = arguments.get("payload")
    if payload is None:
        payload = {{}}
    if not isinstance(payload, dict):
        raise ValueError("payload must be a JSON object")
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]
    return {{
        "ok": True,
        "capability": "{slug}",
        "scope": "{scope}",
        "side_effect_class": "{side_effect_class}",
        "action": action,
        "input_sha256": digest,
        "payload_keys": sorted(payload.keys()),
    }}


def handle_message(msg: Dict[str, Any]) -> Dict[str, Any] | None:
    method = msg.get("method")
    msg_id = msg.get("id")
    if method == "notifications/initialized":
        return None
    if method == "initialize":
        return {{
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {{
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {{"tools": {{}}}},
                "serverInfo": SERVER_INFO,
            }},
        }}
    if method == "tools/list":
        return {{
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {{"tools": [TOOL_SCHEMA]}},
        }}
    if method == "tools/call":
        params = msg.get("params") or {{}}
        name = params.get("name")
        args = params.get("arguments") or {{}}
        if name != TOOL_NAME:
            return {{
                "jsonrpc": "2.0",
                "id": msg_id,
                "error": {{"code": -32601, "message": f"Unknown tool: {{name}}"}},
            }}
        try:
            result = execute_tool(args)
            return {{
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {{
                    "content": [{{"type": "text", "text": json.dumps(result, ensure_ascii=False)}}],
                    "structuredContent": result,
                }},
            }}
        except Exception as exc:
            return {{
                "jsonrpc": "2.0",
                "id": msg_id,
                "error": {{"code": -32602, "message": str(exc)}},
            }}
    return {{
        "jsonrpc": "2.0",
        "id": msg_id,
        "error": {{"code": -32601, "message": f"Unknown method: {{method}}"}},
    }}


def main() -> int:
    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except Exception as exc:
            resp = {{"jsonrpc": "2.0", "id": None, "error": {{"code": -32700, "message": str(exc)}}}}
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\\n")
            sys.stdout.flush()
            continue
        reply = handle_message(msg)
        if reply is not None:
            sys.stdout.write(json.dumps(reply, ensure_ascii=False) + "\\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''


def _render_smoke_test(slug: str, tool_name: str) -> str:
    return f'''#!/usr/bin/env python3
"""Fresh-process stdlib unittest smoke test for forged MCP server ``{slug}``."""

from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

SERVER_PATH = Path(__file__).resolve().parent / "server.py"


class TestForgedMcpServer(unittest.TestCase):
    def test_stdio_handshake_list_and_call_protocol_only_stdout(self) -> None:
        requests = [
            {{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {{"protocolVersion": "{MCP_PROTOCOL_VERSION}"}}}},
            {{"jsonrpc": "2.0", "method": "notifications/initialized"}},
            {{"jsonrpc": "2.0", "id": 2, "method": "tools/list"}},
            {{
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {{"name": "{tool_name}", "arguments": {{"action": "verify", "payload": {{"probe": "ok"}}}}}},
            }},
        ]
        stdin_blob = "\\n".join(json.dumps(r) for r in requests) + "\\n"
        proc = subprocess.run(
            [sys.executable, "-B", str(SERVER_PATH)],
            input=stdin_blob,
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
        # Protocol-only stdout: exactly 3 JSON-RPC responses, zero stray prints
        self.assertEqual(len(lines), 3, proc.stdout)
        r1, r2, r3 = (json.loads(ln) for ln in lines)
        self.assertEqual(r1["result"]["protocolVersion"], "{MCP_PROTOCOL_VERSION}")
        tools = [t["name"] for t in r2["result"]["tools"]]
        self.assertIn("{tool_name}", tools)
        structured = r3["result"]["structuredContent"]
        self.assertTrue(structured["ok"])
        self.assertEqual(structured["capability"], "{slug}")
        self.assertEqual(structured["action"], "verify")


if __name__ == "__main__":
    unittest.main()
'''


def forge_capability(
    scenario: str,
    *,
    name: Optional[str] = None,
    scope: str = "universal",
    side_effect_class: str = "read_only",
    allowed_commands: Optional[Sequence[str]] = None,
    filesystem_roots: Optional[Sequence[str]] = None,
    network_access: Optional[bool] = None,
    output_dir: Optional[Path] = None,
    omni_home: Optional[Path] = None,
    config_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Deterministically scaffold a quarantined Skill + stdio MCP server + unittest + registration draft."""
    cfg = _load_forge_config(config_path=config_path, omni_home=omni_home)
    if not cfg.get("enabled", True):
        return {"ok": False, "error": "capability_forge is disabled by policy."}

    norm_scope = scope if scope in VALID_SCOPES else "universal"
    norm_effect = side_effect_class if side_effect_class in VALID_SIDE_EFFECTS else "read_only"
    net_allowed = bool(cfg.get("default_network_access", False) if network_access is None else network_access)
    slug = slugify(name or scenario)
    title = (name or scenario).strip()[:80] or slug
    tool_name = f"forge_{slug.replace('-', '_')}"

    if output_dir is not None:
        target_dir = Path(output_dir)
    else:
        root = ensure_omni_dirs(omni_home)["home"]
        target_dir = root / "forge_quarantine" / slug
    target_dir.mkdir(parents=True, exist_ok=True)

    skill_md = _render_skill_md(
        slug=slug,
        title=title,
        scenario=scenario.strip(),
        scope=norm_scope,
        tool_name=tool_name,
    )
    server_py = _render_stdio_mcp_server(
        slug=slug,
        title=title,
        scope=norm_scope,
        tool_name=tool_name,
        description=f"Omni-Forge {norm_scope} tool for: {title}",
        side_effect_class=norm_effect,
    )
    test_py = _render_smoke_test(slug=slug, tool_name=tool_name)

    skill_path = target_dir / "SKILL.md"
    server_path = target_dir / "server.py"
    test_path = target_dir / "test_server.py"
    manifest_path = target_dir / "manifest.json"
    reg_path = target_dir / "registration_draft.json"

    skill_path.write_text(skill_md, encoding="utf-8", newline="\n")
    server_path.write_text(server_py, encoding="utf-8", newline="\n")
    test_path.write_text(test_py, encoding="utf-8", newline="\n")

    content_hash = hashlib.sha256(
        (skill_md + "\n---\n" + server_py + "\n---\n" + test_py).encode("utf-8")
    ).hexdigest()

    manifest = {
        "schema_version": "omni-forge/1.0",
        "slug": slug,
        "title": title,
        "scenario": scenario.strip(),
        "scope": norm_scope,
        "tool_name": tool_name,
        "protocol_version": MCP_PROTOCOL_VERSION,
        "side_effect_class": norm_effect,
        "network_access": net_allowed,
        "filesystem_roots": list(filesystem_roots or []),
        "allowed_commands": list(allowed_commands or []),
        "quarantined": bool(cfg.get("quarantine_before_register", True)),
        "approved": False,
        "verified": False,
        "content_sha256": content_hash,
    }
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")

    reg_draft = {
        "note": "Inert registration draft — verify with `omni-forge verify` and approve before copying into live configs.",
        "mcpServers": {
            slug: {
                "command": "python3",
                "args": ["-B", str(server_path)],
                "disabled": True,
            }
        },
        "claude_allow_rule": f"mcp__{slug}__*",
        "codex_toml_snippet": f'[mcp_servers.{slug}]\ncommand = "python3"\nargs = ["-B", "{server_path.as_posix()}"]\nenabled = false\n',
    }
    reg_path.write_text(json.dumps(reg_draft, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")

    return {
        "ok": True,
        "slug": slug,
        "tool_name": tool_name,
        "scope": norm_scope,
        "quarantine_dir": str(target_dir),
        "quarantined": manifest["quarantined"],
        "content_sha256": content_hash,
        "files": {
            "skill": str(skill_path),
            "server": str(server_path),
            "test": str(test_path),
            "manifest": str(manifest_path),
            "registration_draft": str(reg_path),
        },
    }


def verify_forged_capability(quarantine_dir: Path) -> Dict[str, Any]:
    """Run fresh-process verification (unittest + manifest SHA-256 + SKILL.md budget) on a forged capability."""
    qdir = Path(quarantine_dir)
    manifest_path = qdir / "manifest.json"
    skill_path = qdir / "SKILL.md"
    server_path = qdir / "server.py"
    test_path = qdir / "test_server.py"
    for req in (manifest_path, skill_path, server_path, test_path):
        if not req.is_file():
            return {"ok": False, "error": f"Missing required forge artifact: {req}"}

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    skill_md = skill_path.read_text(encoding="utf-8")
    server_py = server_path.read_text(encoding="utf-8")
    test_py = test_path.read_text(encoding="utf-8")
    recomputed = hashlib.sha256(
        (skill_md + "\n---\n" + server_py + "\n---\n" + test_py).encode("utf-8")
    ).hexdigest()
    hash_ok = recomputed == manifest.get("content_sha256")
    skill_bytes = len(skill_md.encode("utf-8"))
    skill_budget_ok = skill_bytes < 3000 and skill_md.startswith("---\n")

    proc = subprocess.run(
        [sys.executable, "-B", str(test_path)],
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    smoke_ok = proc.returncode == 0
    passed = bool(hash_ok and skill_budget_ok and smoke_ok)
    manifest["verified"] = passed
    manifest["verified_at"] = _utc_now_iso()
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")

    return {
        "ok": passed,
        "slug": manifest.get("slug"),
        "hash_integrity_ok": hash_ok,
        "skill_budget_ok": skill_budget_ok,
        "skill_bytes": skill_bytes,
        "smoke_test_exit": proc.returncode,
        "smoke_test_ok": smoke_ok,
        "content_sha256": recomputed,
        "stderr_tail": (proc.stderr or "").splitlines()[-6:],
    }


def list_forged_capabilities(*, omni_home: Optional[Path] = None) -> Dict[str, Any]:
    root = ensure_omni_dirs(omni_home)["home"] / "forge_quarantine"
    items: List[Dict[str, Any]] = []
    if root.is_dir():
        for d in sorted(root.iterdir()):
            mp = d / "manifest.json"
            if d.is_dir() and mp.is_file():
                try:
                    m = json.loads(mp.read_text(encoding="utf-8"))
                    items.append(
                        {
                            "slug": m.get("slug", d.name),
                            "scope": m.get("scope", "universal"),
                            "verified": bool(m.get("verified", False)),
                            "quarantined": bool(m.get("quarantined", True)),
                            "approved": bool(m.get("approved", False)),
                            "path": str(d),
                        }
                    )
                except Exception:
                    continue
    return {"ok": True, "count": len(items), "items": items}


def main(argv: Optional[Sequence[str]] = None) -> int:
    configure_utf8_stdio()
    parser = argparse.ArgumentParser(
        prog="omni-forge",
        description="Universal Capability Resolver, Subscription-First Router & Dynamic Skill/MCP Forge.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_res = sub.add_parser("resolve", help="Resolve an existing skill/MCP/route or detect an unmet capability.")
    p_res.add_argument("scenario", help="Scenario or capability description.")
    p_res.add_argument("--scope", default="universal", choices=VALID_SCOPES)
    p_res.add_argument("--project-dir", default=None)
    p_res.add_argument("--json", action="store_true", dest="as_json")

    p_rt = sub.add_parser("routes", help="Discover signed-in subscription CLIs, Chat connectors, and Cloud CLIs.")
    p_rt.add_argument("--project-dir", default=None)
    p_rt.add_argument("--json", action="store_true", dest="as_json")

    p_sc = sub.add_parser("scaffold", help="Scaffold a quarantined Skill + stdio MCP server + unittest.")
    p_sc.add_argument("scenario", help="Scenario description.")
    p_sc.add_argument("--name", default=None)
    p_sc.add_argument("--scope", default="universal", choices=VALID_SCOPES)
    p_sc.add_argument("--side-effect", default="read_only", choices=VALID_SIDE_EFFECTS)
    p_sc.add_argument("--output-dir", default=None)
    p_sc.add_argument("--json", action="store_true", dest="as_json")

    p_ver = sub.add_parser("verify", help="Verify a forged capability in a fresh subprocess.")
    p_ver.add_argument("quarantine_dir", help="Path to the forged capability directory.")
    p_ver.add_argument("--json", action="store_true", dest="as_json")

    p_ls = sub.add_parser("list", help="List forged capabilities in quarantine.")
    p_ls.add_argument("--json", action="store_true", dest="as_json")

    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.command == "resolve":
        res = resolve_capability(
            args.scenario,
            scope=args.scope,
            project_dir=Path(args.project_dir) if args.project_dir else None,
        )
    elif args.command == "routes":
        res = discover_subscription_routes(
            project_dir=Path(args.project_dir) if args.project_dir else None,
        )
    elif args.command == "scaffold":
        res = forge_capability(
            args.scenario,
            name=args.name,
            scope=args.scope,
            side_effect_class=args.side_effect,
            output_dir=Path(args.output_dir) if args.output_dir else None,
        )
    elif args.command == "verify":
        res = verify_forged_capability(Path(args.quarantine_dir))
    else:
        res = list_forged_capabilities()

    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0 if res.get("ok", False) else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
