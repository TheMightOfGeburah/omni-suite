"""OmniSuite Universal Agent Workspace (``omni-workspace`` — CLI #30).

100% original, pure-stdlib clean-room implementation delivering cross-surface
developer-agent capabilities across Windows, macOS, and Linux:
- **Scoped Tool-Allowlist & Multi-Dir Containment Policy** (``evaluate_tool_policy``, ``check_dir_access``)
- **Versioned Canvas / Artifact Staging Engine** (``canvas_create``, ``canvas_update``, ``canvas_diff``, ``canvas_rollback``, ``canvas_list``)
- **Unified Token, Cache & Cost Analytics** (``collect_workspace_stats``)
- **GitHub PR Worktree Inspection & Purity Review Planner** (``plan_pr_review``)
- **Native Shell Completion Generator** (PowerShell, Bash, Zsh for all 31 OmniSuite CLIs)
- **Rights & Purity-Verified Plugin Bundle Manager** (``plugin_list``, ``plugin_verify``, ``plugin_install``)
- **Headless Local HTTP/Web Workspace & Remote Attach** (``create_workspace_server``, ``attach_workspace``)
"""

from __future__ import annotations

import argparse
import ast
import difflib
import fnmatch
import hashlib
import hmac
import html
import json
import os
import re
import sqlite3
import urllib.error
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from . import __version__, configure_utf8_stdio, get_omni_home
from . import bots as omni_bots
from . import doctor as omni_doctor
from . import guard as omni_guard
from . import parity as omni_parity

SUPPORTED_SHELLS = ("powershell", "bash", "zsh")
POLICY_EFFECTS = ("allow", "deny", "ask")


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _safe_slug(raw: str) -> str:
    return re.sub(r"[^a-z0-9_-]+", "-", str(raw or "").strip().lower()).strip("-")


def _workspace_dir(omni_home: Optional[Path] = None) -> Path:
    base = Path(omni_home) if omni_home is not None else get_omni_home()
    d = base / "workspace"
    d.mkdir(parents=True, exist_ok=True)
    return d


# ---------------------------------------------------------------------------
# 1. Scoped Tool-Allowlist & Multi-Directory Containment Policy
# ---------------------------------------------------------------------------

def _parse_policy_rule(rule: str) -> Tuple[str, str]:
    """Parse ``tool(pattern)`` or bare ``tool`` into ``(tool_glob, arg_glob)``."""
    raw = str(rule or "").strip()
    m = re.match(r"^([A-Za-z0-9_:*.-]+)\((.*)\)$", raw)
    if m:
        return m.group(1).strip().lower(), m.group(2).strip()
    return raw.lower(), "*"


def evaluate_tool_policy(
    tool_name: str,
    argument: str = "",
    *,
    allow_rules: Optional[Sequence[str]] = None,
    deny_rules: Optional[Sequence[str]] = None,
    default_effect: str = "ask",
) -> Dict[str, Any]:
    """Evaluate granular Claude/Codex/OpenCode-style tool allow/deny rules (deny takes precedence)."""
    t_norm = str(tool_name or "").strip().lower()
    if not t_norm:
        return {"ok": False, "error": "tool_name is required"}
    arg_str = str(argument or "")
    eff_default = default_effect if default_effect in POLICY_EFFECTS else "ask"

    for rule in deny_rules or []:
        t_pat, a_pat = _parse_policy_rule(rule)
        if fnmatch.fnmatchcase(t_norm, t_pat) and fnmatch.fnmatchcase(arg_str, a_pat):
            return {
                "ok": True,
                "tool": tool_name,
                "argument": arg_str,
                "decision": "deny",
                "matched_rule": str(rule),
                "reason": "Matched explicit deny rule",
            }

    for rule in allow_rules or []:
        t_pat, a_pat = _parse_policy_rule(rule)
        if fnmatch.fnmatchcase(t_norm, t_pat) and fnmatch.fnmatchcase(arg_str, a_pat):
            return {
                "ok": True,
                "tool": tool_name,
                "argument": arg_str,
                "decision": "allow",
                "matched_rule": str(rule),
                "reason": "Matched explicit allow rule",
            }

    return {
        "ok": True,
        "tool": tool_name,
        "argument": arg_str,
        "decision": eff_default,
        "matched_rule": None,
        "reason": f"No explicit rule matched; fell back to default '{eff_default}'",
    }


def check_dir_access(
    target_path: str | Path,
    allowed_dirs: Sequence[str | Path],
) -> Dict[str, Any]:
    """Verify target_path stays strictly inside one of allowed_dirs (symlink & traversal safe)."""
    try:
        resolved_target = Path(target_path).expanduser().resolve()
    except OSError as exc:
        return {"ok": False, "allowed": False, "error": str(exc)}

    resolved_roots: List[Path] = []
    for d in allowed_dirs:
        try:
            resolved_roots.append(Path(d).expanduser().resolve())
        except OSError:
            continue

    for root in resolved_roots:
        try:
            resolved_target.relative_to(root)
            return {
                "ok": True,
                "allowed": True,
                "target": str(resolved_target),
                "matched_root": str(root),
            }
        except ValueError:
            continue

    return {
        "ok": True,
        "allowed": False,
        "target": str(resolved_target),
        "matched_root": None,
        "reason": "Path escapes all granted workspace directories",
    }


# ---------------------------------------------------------------------------
# 2. Versioned Canvas / Artifact Staging Engine (Diff + Rollback + Syntax Check)
# ---------------------------------------------------------------------------

def _canvas_root(omni_home: Optional[Path] = None) -> Path:
    d = _workspace_dir(omni_home) / "canvas"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _validate_canvas_syntax(kind: str, content: str) -> Dict[str, Any]:
    k = str(kind or "text").strip().lower()
    if k == "python":
        try:
            ast.parse(content)
            return {"checked": True, "valid": True, "error": None}
        except SyntaxError as exc:
            return {"checked": True, "valid": False, "error": f"L{exc.lineno}: {exc.msg}"}
    if k == "json":
        try:
            json.loads(content)
            return {"checked": True, "valid": True, "error": None}
        except json.JSONDecodeError as exc:
            return {"checked": True, "valid": False, "error": str(exc)}
    return {"checked": False, "valid": True, "error": None}


def canvas_save(
    artifact_id: str,
    content: str,
    *,
    title: str = "",
    kind: str = "markdown",
    note: str = "",
    omni_home: Optional[Path] = None,
) -> Dict[str, Any]:
    """Create or append a new immutable revision of a local Canvas artifact."""
    slug = _safe_slug(artifact_id)
    if not slug:
        return {"ok": False, "error": "artifact_id is required"}
    adir = _canvas_root(omni_home) / slug
    adir.mkdir(parents=True, exist_ok=True)
    meta_path = adir / "meta.json"
    meta: Dict[str, Any]
    if meta_path.is_file():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    else:
        meta = {
            "id": slug,
            "title": title or slug,
            "kind": str(kind or "markdown").lower(),
            "created_at": _utc_now(),
            "revisions": [],
        }

    if title:
        meta["title"] = title
    if kind:
        meta["kind"] = str(kind).lower()

    rev_num = len(meta["revisions"]) + 1
    rev_file = f"v{rev_num}.txt"
    (adir / rev_file).write_text(content, encoding="utf-8")
    digest = hashlib.sha256(content.encode("utf-8")).hexdigest()[:16]
    syntax = _validate_canvas_syntax(meta["kind"], content)
    rev_entry = {
        "rev": rev_num,
        "file": rev_file,
        "sha256": digest,
        "bytes": len(content.encode("utf-8")),
        "lines": len(content.splitlines()),
        "note": str(note or ""),
        "syntax": syntax,
        "created_at": _utc_now(),
    }
    meta["revisions"].append(rev_entry)
    meta["current_rev"] = rev_num
    meta["updated_at"] = _utc_now()
    meta_path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    return {"ok": True, "id": slug, "revision": rev_entry, "total_revisions": len(meta["revisions"])}


def canvas_diff(
    artifact_id: str,
    *,
    from_rev: Optional[int] = None,
    to_rev: Optional[int] = None,
    omni_home: Optional[Path] = None,
) -> Dict[str, Any]:
    """Return a unified diff between two revisions of a Canvas artifact."""
    slug = _safe_slug(artifact_id)
    adir = _canvas_root(omni_home) / slug
    meta_path = adir / "meta.json"
    if not meta_path.is_file():
        return {"ok": False, "error": f"Canvas artifact '{slug}' not found"}
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    total = len(meta.get("revisions", []))
    if total == 0:
        return {"ok": False, "error": "Artifact has no revisions"}
    r_to = int(to_rev or meta.get("current_rev", total))
    r_from = int(from_rev or max(1, r_to - 1))
    p_from = adir / f"v{r_from}.txt"
    p_to = adir / f"v{r_to}.txt"
    if not p_from.is_file() or not p_to.is_file():
        return {"ok": False, "error": f"Revision v{r_from} or v{r_to} not found"}
    diff_lines = list(
        difflib.unified_diff(
            p_from.read_text(encoding="utf-8").splitlines(keepends=True),
            p_to.read_text(encoding="utf-8").splitlines(keepends=True),
            fromfile=f"{slug}@v{r_from}",
            tofile=f"{slug}@v{r_to}",
        )
    )
    return {"ok": True, "id": slug, "from_rev": r_from, "to_rev": r_to, "diff": "".join(diff_lines)}


def canvas_rollback(
    artifact_id: str,
    target_rev: int,
    *,
    omni_home: Optional[Path] = None,
) -> Dict[str, Any]:
    """Non-destructively roll back a Canvas artifact by recording target_rev content as a new revision."""
    slug = _safe_slug(artifact_id)
    adir = _canvas_root(omni_home) / slug
    src = adir / f"v{int(target_rev)}.txt"
    if not src.is_file():
        return {"ok": False, "error": f"Revision v{target_rev} not found for '{slug}'"}
    return canvas_save(
        slug,
        src.read_text(encoding="utf-8"),
        note=f"rollback to v{int(target_rev)}",
        omni_home=omni_home,
    )


def canvas_list(*, omni_home: Optional[Path] = None) -> Dict[str, Any]:
    root = _canvas_root(omni_home)
    items: List[Dict[str, Any]] = []
    for d in sorted(root.iterdir()):
        mp = d / "meta.json"
        if d.is_dir() and mp.is_file():
            try:
                m = json.loads(mp.read_text(encoding="utf-8"))
                items.append(
                    {
                        "id": m.get("id", d.name),
                        "title": m.get("title", d.name),
                        "kind": m.get("kind", "markdown"),
                        "current_rev": m.get("current_rev", 0),
                        "updated_at": m.get("updated_at", ""),
                    }
                )
            except Exception:
                continue
    return {"ok": True, "count": len(items), "artifacts": items}


# ---------------------------------------------------------------------------
# 3. Unified Cross-Surface Usage, Compression & Cost Analytics (omni-workspace stats)
# ---------------------------------------------------------------------------

def collect_workspace_stats(*, omni_home: Optional[Path] = None) -> Dict[str, Any]:
    """Aggregate live token compression telemetry, bot/provider usage ledger, and canvas/session counts."""
    home = Path(omni_home) if omni_home is not None else get_omni_home()
    usage = omni_bots.usage_summary(omni_home=home)
    bots_info = omni_bots.list_bots(omni_home=home, auto_seed=False)
    canvases = canvas_list(omni_home=home)

    tel_db = home / "state" / "token_telemetry.sqlite3"
    tel_events = 0
    tel_saved = 0
    if tel_db.is_file():
        try:
            conn = sqlite3.connect(str(tel_db))
            try:
                row = conn.execute("SELECT COUNT(*), COALESCE(SUM(saved_tokens), 0) FROM events").fetchone()
                if row:
                    tel_events = int(row[0] or 0)
                    tel_saved = int(row[1] or 0)
            finally:
                conn.close()
        except Exception:
            pass

    return {
        "ok": True,
        "version": __version__,
        "omni_home": str(home),
        "bots_count": bots_info.get("count", 0),
        "canvas_count": canvases.get("count", 0),
        "telemetry": {"events": tel_events, "saved_tokens": tel_saved},
        "usage": {
            "events": usage.get("events", 0),
            "totals": usage.get("totals", {}),
            "by_provider": usage.get("by_provider", {}),
        },
        "cli_count": len(omni_doctor.OMNI_CLIS),
    }


# ---------------------------------------------------------------------------
# 4. GitHub PR Isolated Worktree Review Planner
# ---------------------------------------------------------------------------

def plan_pr_review(
    pr_number: int,
    *,
    repo: str = "",
    workspace: Optional[str | Path] = None,
) -> Dict[str, Any]:
    """Generate a safe, isolated-worktree GitHub PR inspection + diff/purity review plan."""
    num = int(pr_number)
    if num <= 0:
        return {"ok": False, "error": "pr_number must be a positive integer"}
    slug = f"pr-{num}"
    repo_flags = ["--repo", repo.strip()] if repo.strip() else []
    ws_str = str(Path(workspace).expanduser()) if workspace else "."
    return {
        "ok": True,
        "pr_number": num,
        "worktree_branch": f"omni-wt/{slug}",
        "workspace": ws_str,
        "steps": [
            {"id": "fetch_meta", "argv": ["gh", "pr", "view", str(num), *repo_flags, "--json", "number,title,headRefName,baseRefName,files,statusCheckRollup"]},
            {"id": "fetch_diff", "argv": ["gh", "pr", "diff", str(num), *repo_flags]},
            {"id": "create_worktree", "argv": ["omni-parity", "worktree", "create", slug, "--workspace", ws_str, "--json"]},
            {"id": "deterministic_review", "argv": ["omni-parity", "review", "--workspace", ws_str, "--json"]},
            {"id": "purity_audit", "argv": ["omni-guard", "--audit-purity", ws_str, "--strict", "--json"]},
        ],
    }


# ---------------------------------------------------------------------------
# 5. Native Shell Completion Generator (PowerShell, Bash, Zsh)
# ---------------------------------------------------------------------------

def generate_shell_completion(shell: str = "powershell") -> Dict[str, Any]:
    """Generate native tab-completion scripts covering all OmniSuite CLIs."""
    sh = str(shell or "powershell").strip().lower()
    if sh not in SUPPORTED_SHELLS:
        return {"ok": False, "error": f"Unsupported shell '{shell}'; expected {', '.join(SUPPORTED_SHELLS)}"}
    clis = list(omni_doctor.OMNI_CLIS)
    if sh == "powershell":
        names_ps = ", ".join(f"'{c}'" for c in clis)
        script = (
            "# OmniSuite PowerShell completion\n"
            f"$OmniSuiteClis = @({names_ps})\n"
            "Register-ArgumentCompleter -Native -CommandName $OmniSuiteClis -ScriptBlock {\n"
            "    param($wordToComplete, $commandAst, $cursorPosition)\n"
            "    @('--help', '--json', '--dry-run', '--strict', 'status', 'discover', 'detect', 'roster', 'stats', 'verify') |\n"
            "        Where-Object { $_ -like \"$wordToComplete*\" } |\n"
            "        ForEach-Object { [System.Management.Automation.CompletionResult]::new($_, $_, 'ParameterValue', $_) }\n"
            "}\n"
        )
    elif sh == "bash":
        names_sh = " ".join(clis)
        script = (
            "# OmniSuite Bash completion\n"
            "_omni_suite_complete() {\n"
            "    local cur=\"${COMP_WORDS[COMP_CWORD]}\"\n"
            "    COMPREPLY=( $(compgen -W \"--help --json --dry-run --strict status discover detect roster stats verify\" -- \"$cur\") )\n"
            "}\n"
            f"complete -F _omni_suite_complete {names_sh}\n"
        )
    else:
        names_sh = " ".join(clis)
        script = (
            "# OmniSuite Zsh completion\n"
            "_omni_suite_complete() {\n"
            "    compadd -- --help --json --dry-run --strict status discover detect roster stats verify\n"
            "}\n"
            f"compdef _omni_suite_complete {names_sh}\n"
        )
    return {"ok": True, "shell": sh, "cli_count": len(clis), "script": script}


# ---------------------------------------------------------------------------
# 6. Rights & Purity-Verified Plugin Bundle Manager
# ---------------------------------------------------------------------------

def _plugins_root(omni_home: Optional[Path] = None) -> Path:
    d = _workspace_dir(omni_home) / "plugins"
    d.mkdir(parents=True, exist_ok=True)
    return d


def plugin_verify(source_path: str | Path, *, strict_purity: bool = False) -> Dict[str, Any]:
    """Run evidence-first rights inspection AND AST purity audit on a candidate plugin directory."""
    src = Path(source_path).expanduser()
    if not src.exists():
        return {"ok": False, "error": f"Plugin path not found: {src}"}
    rights = omni_guard.inspect_source_rights(src)
    purity = omni_guard.audit_code_purity(src, strict=strict_purity) if src.is_dir() else {"ok": True, "verdict": "CLEAN", "violation_count": 0}
    passed = bool(rights.get("ok")) and purity.get("verdict") == "CLEAN" and not rights.get("redistribution_warnings")
    return {
        "ok": True,
        "path": str(src),
        "verified": passed,
        "rights": rights,
        "purity": purity,
    }


def plugin_list(*, omni_home: Optional[Path] = None) -> Dict[str, Any]:
    root = _plugins_root(omni_home)
    reg_file = root / "registry.json"
    plugins: Dict[str, Any] = {}
    if reg_file.is_file():
        try:
            loaded = json.loads(reg_file.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                plugins = loaded
        except Exception:
            plugins = {}
    return {"ok": True, "count": len(plugins), "plugins": plugins}


def plugin_register(
    name: str,
    source_path: str | Path,
    *,
    enabled: bool = True,
    omni_home: Optional[Path] = None,
) -> Dict[str, Any]:
    """Verify rights + AST purity and register a local plugin bundle under $OMNI_HOME/workspace/plugins/."""
    slug = _safe_slug(name)
    if not slug:
        return {"ok": False, "error": "Plugin name is required"}
    ver = plugin_verify(source_path)
    if not ver.get("ok"):
        return ver
    if not ver.get("verified"):
        return {"ok": False, "error": "Plugin failed rights or AST purity verification", "verification": ver}
    root = _plugins_root(omni_home)
    reg_file = root / "registry.json"
    reg = plugin_list(omni_home=omni_home)["plugins"]
    entry = {
        "name": slug,
        "path": str(Path(source_path).expanduser().resolve()),
        "enabled": bool(enabled),
        "integration_lane": ver["rights"].get("integration_lane"),
        "registered_at": _utc_now(),
    }
    reg[slug] = entry
    reg_file.write_text(json.dumps(reg, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return {"ok": True, "plugin": entry, "verification": ver}


# ---------------------------------------------------------------------------
# 7. Headless HTTP + Built-In Dark Web Workspace & Remote Attach
# ---------------------------------------------------------------------------

def _render_web_ui_html(stats: Mapping[str, Any]) -> str:
    ver = html.escape(str(stats.get("version", __version__)))
    clis = int(stats.get("cli_count", 0))
    bots_cnt = int(stats.get("bots_count", 0))
    canv_cnt = int(stats.get("canvas_count", 0))
    return (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'/>"
        f"<title>OmniSuite Workspace v{ver}</title>"
        "<style>body{font-family:system-ui,sans-serif;background:#0b1120;color:#e2e8f0;margin:2rem;}"
        ".grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:1rem;}"
        ".card{background:#111827;border:1px solid #1f2937;border-radius:10px;padding:1rem;}"
        "code{color:#38bdf8;}</style></head><body>"
        f"<h1>OmniSuite Universal Workspace <code>v{ver}</code></h1>"
        "<div class='grid'>"
        f"<div class='card'><h3>CLIs</h3><p>{clis}</p></div>"
        f"<div class='card'><h3>Persistent Bots</h3><p>{bots_cnt}</p></div>"
        f"<div class='card'><h3>Canvas Artifacts</h3><p>{canv_cnt}</p></div>"
        "</div><p>JSON Endpoints: <code>/api/health</code>, <code>/api/stats</code>, "
        "<code>/api/canvas</code>, <code>/api/parity</code></p></body></html>"
    )


def create_workspace_server(
    host: str = "127.0.0.1",
    port: int = 0,
    *,
    omni_home: Optional[Path] = None,
    auth_token: Optional[str] = None,
) -> ThreadingHTTPServer:
    """Create a thread-safe headless HTTP + Web UI server for OmniSuite Workspace."""
    home = Path(omni_home) if omni_home is not None else get_omni_home()
    token = (auth_token or os.environ.get("OMNI_WORKSPACE_TOKEN") or "").strip()

    class _Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def _authorized(self) -> bool:
            if not token:
                return True
            hdr = (self.headers.get("Authorization") or "").strip()
            return hmac.compare_digest(hdr, f"Bearer {token}")

        def _send_json(self, payload: Mapping[str, Any], code: int = 200) -> None:
            raw = json.dumps(dict(payload), indent=2, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:
            if self.path == "/api/health":
                self._send_json({"ok": True, "service": "omni-workspace", "version": __version__})
                return
            if not self._authorized():
                self._send_json({"ok": False, "error": "Unauthorized"}, code=401)
                return
            if self.path in ("/", "/index.html"):
                body = _render_web_ui_html(collect_workspace_stats(omni_home=home)).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path == "/api/stats":
                self._send_json(collect_workspace_stats(omni_home=home))
                return
            if self.path == "/api/canvas":
                self._send_json(canvas_list(omni_home=home))
                return
            if self.path == "/api/parity":
                self._send_json(omni_parity.compute_parity_matrix(omni_home=home))
                return
            self._send_json({"ok": False, "error": "Not found"}, code=404)

    return ThreadingHTTPServer((host, int(port)), _Handler)


def attach_workspace(url: str, *, auth_token: Optional[str] = None, timeout: int = 5) -> Dict[str, Any]:
    """Attach to a running local or remote OmniSuite Workspace HTTP server and fetch live stats."""
    base = str(url or "").strip().rstrip("/")
    if not base.startswith(("http://", "https://")):
        return {"ok": False, "error": "url must start with http:// or https://"}
    headers: Dict[str, str] = {}
    if auth_token:
        headers["Authorization"] = f"Bearer {auth_token.strip()}"
    req = urllib.request.Request(f"{base}/api/stats", headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=int(timeout)) as resp:  # nosec B310 - scheme validated as http/https above
            data = json.loads(resp.read().decode("utf-8"))
            return {"ok": True, "url": base, "status": resp.status, "stats": data}
    except (urllib.error.URLError, urllib.error.HTTPError, OSError, json.JSONDecodeError) as exc:
        return {"ok": False, "url": base, "error": str(exc)}


# ---------------------------------------------------------------------------
# CLI Entrypoint
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="omni-workspace",
        description="OmniSuite Universal Agent Workspace (serve, attach, pr, policy, stats, canvas, completion, plugin)",
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    p_stats = sub.add_parser("stats", help="Aggregate token, cache, bot, and canvas analytics")
    p_stats.add_argument("--json", action="store_true")

    p_pol = sub.add_parser("policy", help="Evaluate granular tool allow/deny rules")
    p_pol.add_argument("--tool", required=True)
    p_pol.add_argument("--arg", default="")
    p_pol.add_argument("--allow", action="append", default=[])
    p_pol.add_argument("--deny", action="append", default=[])
    p_pol.add_argument("--default", default="ask", choices=POLICY_EFFECTS)
    p_pol.add_argument("--json", action="store_true")

    p_pr = sub.add_parser("pr", help="Plan isolated worktree PR inspection & AST purity review")
    p_pr.add_argument("number", type=int)
    p_pr.add_argument("--repo", default="")
    p_pr.add_argument("--workspace", default=".")
    p_pr.add_argument("--json", action="store_true")

    p_can = sub.add_parser("canvas", help="Manage versioned Canvas artifacts (list|save|diff|rollback)")
    p_can.add_argument("action", choices=("list", "save", "diff", "rollback"))
    p_can.add_argument("--id", default="")
    p_can.add_argument("--title", default="")
    p_can.add_argument("--kind", default="markdown")
    p_can.add_argument("--content", default="")
    p_can.add_argument("--note", default="")
    p_can.add_argument("--rev", type=int, default=1)
    p_can.add_argument("--json", action="store_true")

    p_comp = sub.add_parser("completion", help="Generate shell completion script (powershell|bash|zsh)")
    p_comp.add_argument("--shell", default="powershell", choices=SUPPORTED_SHELLS)
    p_comp.add_argument("--json", action="store_true")

    p_plug = sub.add_parser("plugin", help="Verify, list, or register local plugin bundles")
    p_plug.add_argument("action", choices=("list", "verify", "register"))
    p_plug.add_argument("--name", default="")
    p_plug.add_argument("--path", default="")
    p_plug.add_argument("--json", action="store_true")

    p_srv = sub.add_parser("serve", help="Start headless HTTP + Web UI workspace server")
    p_srv.add_argument("--host", default="127.0.0.1")
    p_srv.add_argument("--port", type=int, default=8787)
    p_srv.add_argument("--dry-run", action="store_true")
    p_srv.add_argument("--json", action="store_true")

    p_att = sub.add_parser("attach", help="Attach to a running OmniSuite workspace server")
    p_att.add_argument("url")
    p_att.add_argument("--json", action="store_true")

    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    configure_utf8_stdio()
    ns = build_parser().parse_args(argv)
    if ns.cmd == "stats":
        res = collect_workspace_stats()
    elif ns.cmd == "policy":
        res = evaluate_tool_policy(ns.tool, ns.arg, allow_rules=ns.allow, deny_rules=ns.deny, default_effect=ns.default)
    elif ns.cmd == "pr":
        res = plan_pr_review(ns.number, repo=ns.repo, workspace=ns.workspace)
    elif ns.cmd == "canvas":
        if ns.action == "list":
            res = canvas_list()
        elif ns.action == "save":
            res = canvas_save(ns.id, ns.content, title=ns.title, kind=ns.kind, note=ns.note)
        elif ns.action == "diff":
            res = canvas_diff(ns.id)
        else:
            res = canvas_rollback(ns.id, ns.rev)
    elif ns.cmd == "completion":
        res = generate_shell_completion(ns.shell)
    elif ns.cmd == "plugin":
        if ns.action == "list":
            res = plugin_list()
        elif ns.action == "verify":
            res = plugin_verify(ns.path)
        else:
            res = plugin_register(ns.name, ns.path)
    elif ns.cmd == "serve":
        if ns.dry_run:
            res = {"ok": True, "dry_run": True, "url": f"http://{ns.host}:{ns.port}/", "version": __version__}
        else:
            srv = create_workspace_server(ns.host, ns.port)
            print(json.dumps({"ok": True, "listening": f"http://{ns.host}:{srv.server_address[1]}/"}), flush=True)
            try:
                srv.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                srv.server_close()
            return 0
    elif ns.cmd == "attach":
        res = attach_workspace(ns.url)
    else:
        res = {"ok": False, "error": f"Unknown command {ns.cmd}"}

    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
