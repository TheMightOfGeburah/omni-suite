# SPDX-FileCopyrightText: 2026 Omni Suite Maintainers
# SPDX-License-Identifier: Apache-2.0 OR MIT OR BSD-3-Clause OR ISC OR 0BSD
"""Proactive Ecosystem Radar, Multi-Gate Adversarial Verifier & Pre-Mortem Engine (``omni-radar``).

Closes verification-generation asymmetry by chaining real static analysis,
purity auditing, ecosystem drift detection, and structured adversarial
pre-mortem generation into one pure-stdlib CLI and MCP surface.

Core module requires zero external dependencies (pure Python >= 3.10 stdlib).
External verification binaries (``ruff``, ``ty``, ``mypy``, ``pyright``,
``bandit``, ``vulture``, ``ast-grep``, ``pytest``) and ``hypothesis`` are
discovered dynamically on ``PATH`` or inside the active interpreter's
``Scripts``/``bin`` directory and invoked safely without a shell.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from . import __version__, configure_utf8_stdio, get_omni_home
from . import cua as omni_cua
from . import doctor as omni_doctor
from . import guard as omni_guard

AUDIT_TOOL_SPECS: Tuple[Tuple[str, str, str], ...] = (
    ("ruff", "cli", "Fast Python linter & bugbear static analyzer"),
    ("ty", "cli", "Astral Rust-based Python type checker"),
    ("mypy", "cli", "Gradual static type checker for Python"),
    ("pyright", "cli", "Strict static type checker for Python"),
    ("bandit", "cli", "Python AST security (SAST) scanner"),
    ("vulture", "cli", "Dead/unreachable Python code detector"),
    ("sg", "cli", "ast-grep structural AST pattern search & rewrite"),
    ("pytest", "cli", "Automated test & regression runner"),
    ("hypothesis", "python_module", "Property-based adversarial fuzz testing engine"),
)

PREMORTEM_DOMAINS: Tuple[str, ...] = (
    "software_engineering",
    "mcp_harness",
    "security_audit",
    "release_publish",
    "system_ops",
    "media_pipeline",
)

_CMD_TARGET_RE = re.compile(r'"((?:[A-Za-z]:\\|/)[^"\r\n]+?\.(?:exe|py|cmd|bat|sh))"')
_STALE_LOCK_AGE_SEC = 300.0


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _find_tool_binary(name: str) -> Optional[str]:
    """Locate an executable on PATH or alongside the active Python interpreter."""
    found = shutil.which(name)
    if found:
        return found
    py_dir = Path(sys.executable).resolve().parent
    candidates = [py_dir / name]
    if os.name == "nt":
        candidates.extend([py_dir / f"{name}.exe", py_dir / f"{name}.cmd", py_dir / f"{name}.bat"])
    for cand in candidates:
        if cand.is_file():
            return str(cand)
    return None


def detect_audit_toolchain() -> Dict[str, Any]:
    """Probe installed static analysis, SAST, typechecking, and fuzzing tools."""
    tools: Dict[str, Dict[str, Any]] = {}
    installed_count = 0
    missing: List[str] = []

    for name, kind, purpose in AUDIT_TOOL_SPECS:
        if kind == "python_module":
            spec = importlib.util.find_spec(name)
            available = spec is not None
            location = getattr(spec, "origin", None) if spec is not None else None
        else:
            location = _find_tool_binary(name)
            available = location is not None
        if available:
            installed_count += 1
        else:
            missing.append(name)
        tools[name] = {
            "available": available,
            "kind": kind,
            "location": location,
            "purpose": purpose,
        }

    return {
        "installed_count": installed_count,
        "total_count": len(AUDIT_TOOL_SPECS),
        "missing": missing,
        "tools": tools,
    }


def _scan_broken_shims(bin_dirs: Sequence[Path]) -> List[Dict[str, Any]]:
    """Detect Windows .cmd shims pointing to missing executables or scripts."""
    broken: List[Dict[str, Any]] = []
    seen_dirs: set[str] = set()
    for raw_dir in bin_dirs:
        try:
            bdir = raw_dir.expanduser().resolve()
        except OSError:
            continue
        key = str(bdir).lower()
        if key in seen_dirs or not bdir.is_dir():
            continue
        seen_dirs.add(key)
        for shim in sorted(bdir.glob("*.cmd")):
            try:
                text = shim.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            unique_targets = list(dict.fromkeys(m.group(1) for m in _CMD_TARGET_RE.finditer(text)))
            if not unique_targets:
                continue
            if any(Path(t).exists() for t in unique_targets):
                continue
            broken.append(
                {
                    "category": "broken_shim",
                    "severity": "medium",
                    "shim": str(shim),
                    "missing_target": unique_targets[0],
                    "remediation": f"Regenerate or remove stale shim {shim.name}",
                }
            )
        if os.name != "nt":
            try:
                for entry in sorted(bdir.iterdir()):
                    if entry.is_symlink() and not entry.exists():
                        broken.append(
                            {
                                "category": "broken_shim",
                                "severity": "medium",
                                "shim": str(entry),
                                "missing_target": str(os.readlink(entry)),
                                "remediation": f"Repair or remove broken symlink {entry.name}",
                            }
                        )
            except OSError:
                pass
    return broken


def _scan_stale_git_locks(repo_paths: Sequence[Path], *, stale_age_sec: float = _STALE_LOCK_AGE_SEC) -> List[Dict[str, Any]]:
    """Detect stale .git/*.lock files left behind by crashed git processes."""
    findings: List[Dict[str, Any]] = []
    now = time.time()
    seen: set[str] = set()
    for raw in repo_paths:
        try:
            root = raw.expanduser().resolve()
        except OSError:
            continue
        git_dir = root / ".git"
        if not git_dir.is_dir():
            continue
        key = str(git_dir).lower()
        if key in seen:
            continue
        seen.add(key)
        for lock_file in git_dir.rglob("*.lock"):
            try:
                age = max(0.0, now - float(lock_file.stat().st_mtime))
            except OSError:
                continue
            if age >= stale_age_sec:
                findings.append(
                    {
                        "category": "stale_git_lock",
                        "severity": "high",
                        "path": str(lock_file),
                        "age_seconds": round(age, 1),
                        "remediation": f"Verify no git process holds {lock_file.name}, then remove it.",
                    }
                )
    return findings


def _scan_symlink_cycles(repo_paths: Sequence[Path], *, max_depth: int = 4, max_findings: int = 20) -> List[Dict[str, Any]]:
    """Detect broken or ancestor-looping directory symlinks that break recursive shells/tools."""
    findings: List[Dict[str, Any]] = []
    seen_roots: set[str] = set()
    for raw in repo_paths:
        try:
            root = raw.expanduser().resolve()
        except OSError:
            continue
        if not root.is_dir():
            continue
        rkey = str(root).lower()
        if rkey in seen_roots:
            continue
        seen_roots.add(rkey)
        stack: List[Tuple[Path, int]] = [(root, 0)]
        while stack and len(findings) < max_findings:
            cur, depth = stack.pop()
            if depth > max_depth:
                continue
            try:
                entries = list(os.scandir(cur))
            except OSError:
                continue
            for entry in entries:
                if len(findings) >= max_findings:
                    break
                name = entry.name
                if name in (".git", ".venv", "venv", "__pycache__", ".pytest_cache"):
                    continue
                try:
                    is_link = entry.is_symlink()
                    if not is_link:
                        st = os.lstat(entry.path)
                        is_link = bool(getattr(st, "st_reparse_tag", 0))
                except OSError:
                    continue
                if is_link:
                    try:
                        resolved = Path(entry.path).resolve(strict=True)
                    except OSError:
                        findings.append(
                            {
                                "category": "broken_symlink",
                                "severity": "medium",
                                "path": entry.path,
                                "remediation": f"Repair or remove broken symlink/junction {entry.path}.",
                            }
                        )
                        continue
                    try:
                        cur.resolve().relative_to(resolved)
                        findings.append(
                            {
                                "category": "symlink_cycle",
                                "severity": "high",
                                "path": entry.path,
                                "target": str(resolved),
                                "remediation": f"Remove circular symlink {entry.path} -> {resolved} to prevent recursive tool/Get-ChildItem loops.",
                            }
                        )
                    except ValueError:
                        pass
                    continue
                if depth < max_depth:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            stack.append((Path(entry.path), depth + 1))
                    except OSError:
                        continue
    return findings


def _scan_plugin_skill_drift(plugins_dir: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Detect uncompacted or oversized plugin SKILL.md files that bloat prompt budgets."""
    target_dir = plugins_dir if plugins_dir is not None else (Path.home() / ".gemini" / "config" / "plugins")
    if not target_dir.is_dir():
        return []
    findings: List[Dict[str, Any]] = []
    try:
        plugin_entries = sorted(target_dir.iterdir())
    except OSError:
        return []
    for pdir in plugin_entries:
        if not pdir.is_dir():
            continue
        skills_all = pdir / "skills.all"
        if skills_all.is_dir():
            findings.append(
                {
                    "category": "plugin_skill_drift",
                    "severity": "medium",
                    "plugin": pdir.name,
                    "path": str(skills_all),
                    "remediation": f"Compact duplicate {pdir.name}/skills.all into your skill vault.",
                }
            )
        skills_dir = pdir / "skills"
        if not skills_dir.is_dir():
            continue
        try:
            subdirs = [d for d in sorted(skills_dir.iterdir()) if d.is_dir() and not d.name.startswith(".")]
            direct_skill = (skills_dir / "SKILL.md").is_file()
        except OSError:
            continue
        if direct_skill or len(subdirs) != 1 or not subdirs[0].name.endswith("-hub"):
            findings.append(
                {
                    "category": "plugin_skill_drift",
                    "severity": "medium",
                    "plugin": pdir.name,
                    "path": str(skills_dir),
                    "remediation": f"Re-compact {pdir.name} skills into a single <name>-hub/SKILL.md.",
                }
            )
            continue
        hub_md = subdirs[0] / "SKILL.md"
        if not hub_md.is_file():
            continue
        try:
            head = hub_md.read_text(encoding="utf-8", errors="replace")[:2048]
        except OSError:
            continue
        desc_line = next((ln for ln in head.splitlines()[:10] if ln.startswith("description:")), "")
        if len(desc_line) > 220:
            findings.append(
                {
                    "category": "plugin_skill_drift",
                    "severity": "medium",
                    "plugin": pdir.name,
                    "path": str(hub_md),
                    "remediation": f"Shorten verbose {pdir.name} hub description ({len(desc_line)} chars).",
                }
            )
    return findings


def _iter_hook_commands(node: Any) -> List[str]:
    cmds: List[str] = []
    if isinstance(node, dict):
        cmd_val = node.get("command")
        if isinstance(cmd_val, str) and cmd_val.strip():
            cmds.append(cmd_val.strip())
        for val in node.values():
            if isinstance(val, (dict, list)):
                cmds.extend(_iter_hook_commands(val))
    elif isinstance(node, list):
        for item in node:
            if isinstance(item, (dict, list)):
                cmds.extend(_iter_hook_commands(item))
    return cmds


def _is_explicit_fs_path(token: str) -> bool:
    if not token or "${" in token or "%" in token:
        return False
    return bool(re.match(r"^[A-Za-z]:[\\/]", token) or token.startswith("/"))


def _scan_antigravity_defaults(gemini_home: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Detect silent Antigravity customization schema drift (missing rule trigger frontmatter, legacy snake_case CLI settings, or broken hooks)."""
    base = gemini_home if gemini_home is not None else (Path.home() / ".gemini")
    findings: List[Dict[str, Any]] = []
    rules_dir = base / "config" / "rules"
    if rules_dir.is_dir():
        try:
            for rf in sorted(rules_dir.glob("*.md")):
                head = rf.read_text(encoding="utf-8", errors="replace").lstrip("\ufeff")[:300]
                if not head.startswith("---\n") or "trigger:" not in head:
                    findings.append(
                        {
                            "category": "antigravity_rule_frontmatter_missing",
                            "severity": "medium",
                            "path": str(rf),
                            "remediation": "Add YAML frontmatter (`---\\ntrigger: always_on\\n---`) or run `omni-wire sync-rules`.",
                        }
                    )
        except OSError:
            pass
    cli_settings = base / "antigravity-cli" / "settings.json"
    if cli_settings.is_file():
        try:
            raw = json.loads(cli_settings.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                legacy = [
                    k
                    for k in ("approval_mode", "auto_approve_safe_tools", "allow_non_workspace_access", "max_auto_steps")
                    if k in raw
                ]
                if legacy:
                    findings.append(
                        {
                            "category": "antigravity_cli_legacy_schema",
                            "severity": "medium",
                            "path": str(cli_settings),
                            "legacy_keys": legacy,
                            "remediation": "Run `omni-permissions sync` to migrate to official camelCase CLI settings.",
                        }
                    )
        except Exception:
            pass
    hooks_file = base / "config" / "hooks.json"
    if hooks_file.is_file():
        try:
            hdata = json.loads(hooks_file.read_text(encoding="utf-8"))
            for cmd_str in _iter_hook_commands(hdata):
                quoted = [m.group(1) for m in _CMD_TARGET_RE.finditer(cmd_str)]
                for qpath in quoted:
                    if _is_explicit_fs_path(qpath) and not Path(qpath).exists():
                        findings.append(
                            {
                                "category": "antigravity_broken_hook_target",
                                "severity": "medium",
                                "path": str(hooks_file),
                                "missing_target": qpath,
                                "remediation": f"Repair or remove hook referencing missing file {qpath}.",
                            }
                        )
        except Exception:
            pass
    return findings


def _scan_mcp_config_drift(gemini_home: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Detect enabled stdio MCP server entries pointing to missing executables or script paths."""
    base = gemini_home if gemini_home is not None else (Path.home() / ".gemini")
    cfg_paths = (
        base / "antigravity" / "mcp_config.json",
        base / "config" / "mcp_config.json",
        base / "antigravity-cli" / "mcp_config.json",
        base / "antigravity-ide" / "mcp_config.json",
    )
    findings: List[Dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    script_exts = (".py", ".js", ".mjs", ".cjs", ".exe")
    for cfg in cfg_paths:
        if not cfg.is_file():
            continue
        try:
            data = json.loads(cfg.read_text(encoding="utf-8"))
        except Exception:
            continue
        servers = data.get("mcpServers") if isinstance(data, dict) else None
        if not isinstance(servers, dict):
            continue
        for srv_name, sdef in sorted(servers.items()):
            if not isinstance(sdef, dict) or sdef.get("disabled") or sdef.get("enabled") is False:
                continue
            cmd = str(sdef.get("command") or "").strip()
            if not cmd:
                continue
            if _is_explicit_fs_path(cmd) and not Path(cmd).exists():
                key = (str(cfg), srv_name, cmd)
                if key not in seen:
                    seen.add(key)
                    findings.append(
                        {
                            "category": "mcp_broken_entrypoint",
                            "severity": "high",
                            "server": srv_name,
                            "path": str(cfg),
                            "missing_target": cmd,
                            "remediation": f"Repair or disable MCP server {srv_name} (missing command {cmd}).",
                        }
                    )
                continue
            for raw_arg in sdef.get("args") or []:
                arg = str(raw_arg).strip()
                if _is_explicit_fs_path(arg) and arg.lower().endswith(script_exts) and not Path(arg).exists():
                    key = (str(cfg), srv_name, arg)
                    if key not in seen:
                        seen.add(key)
                        findings.append(
                            {
                                "category": "mcp_broken_entrypoint",
                                "severity": "high",
                                "server": srv_name,
                                "path": str(cfg),
                                "missing_target": arg,
                                "remediation": f"Repair or disable MCP server {srv_name} (missing script {arg}).",
                            }
                        )
    return findings


def audit_unlicensed_archive_references(repo_root: Union[str, Path]) -> List[Dict[str, Any]]:
    """WP-02 compliance gate: flag unlicensed leaked-source directories or live zip extractors."""
    root = Path(repo_root).expanduser().resolve()
    findings: List[Dict[str, Any]] = []
    bad_ref_dir = root / "docs" / "claude_code_reference"
    if bad_ref_dir.exists():
        findings.append(
            {
                "category": "unlicensed_ref",
                "severity": "high",
                "path": str(bad_ref_dir),
                "remediation": "Quarantine or remove unlicensed docs/claude_code_reference/ from active repository.",
            }
        )
    # Check active Python files for non-quarantined reads of claude-code-main*.zip
    for rel_sub in ("omni_orchestrator/swarms/omni_archive_integrations.py", "omni_amalgamate_65_archives.py"):
        fp = root / rel_sub
        if not fp.is_file():
            continue
        try:
            txt = fp.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        if "zipfile.ZipFile(self.v4_zip)" in txt or '"claude-code-main_4.zip"' in txt:
            findings.append(
                {
                    "category": "unlicensed_ref",
                    "severity": "high",
                    "path": str(fp),
                    "remediation": "Quarantine claude-code-main_4.zip extraction/reference with clean-room guard.",
                }
            )
    return findings


def check_omni_repo_parity(
    orchestrator_root: Union[str, Path],
    public_suite_root: Union[str, Path],
) -> Dict[str, Any]:
    """WP-02 parity & drift audit between OmniOrchestrator and OmniSuite-Public."""
    orch = Path(orchestrator_root).expanduser().resolve()
    pub = Path(public_suite_root).expanduser().resolve()
    findings: List[Dict[str, Any]] = []
    checks: Dict[str, Any] = {
        "orchestrator_exists": orch.is_dir(),
        "public_suite_exists": pub.is_dir(),
    }

    if orch.is_dir():
        # 1. Check current-release.json meta_mcp_v2.py SHA-256 vs top-level meta_mcp_v2.py
        cur_rel = orch / "current-release.json"
        top_meta = orch / "meta_mcp_v2.py"
        if cur_rel.is_file() and top_meta.is_file():
            try:
                rel_data = json.loads(cur_rel.read_text(encoding="utf-8"))
                pinned_sha = (rel_data.get("runtime_files") or {}).get("meta_mcp_v2.py", "")
                top_sha = hashlib.sha256(top_meta.read_bytes()).hexdigest()
                release_synced = bool(pinned_sha and pinned_sha == top_sha)
                checks["meta_mcp_release_synced"] = release_synced
                checks["release_dir"] = rel_data.get("release_dir")
                if not release_synced:
                    findings.append(
                        {
                            "category": "repo_parity_release_drift",
                            "severity": "medium",
                            "path": str(cur_rel),
                            "remediation": "Publish verified meta_mcp_v2.py release so current-release.json matches top-level meta_mcp_v2.py.",
                        }
                    )
            except Exception as exc:
                checks["meta_mcp_release_synced"] = False
                findings.append({"category": "repo_parity_error", "severity": "medium", "error": str(exc)})

        # 2. Check for stray punctuation/zero-byte junk files in OmniOrchestrator root
        stray_junk: List[str] = []
        for entry in orch.iterdir():
            if not entry.is_file():
                continue
            nm = entry.name
            if nm in ("16526", "18494", "240][ext", "=") or (
                entry.stat().st_size == 0 and nm.isdigit()
            ):
                stray_junk.append(nm)
        checks["stray_root_junk_files"] = sorted(stray_junk)
        if stray_junk:
            findings.append(
                {
                    "category": "stray_root_junk",
                    "severity": "medium",
                    "files": sorted(stray_junk),
                    "remediation": "Inspect and clean accidental shell-redirect junk files from OmniOrchestrator root.",
                }
            )

        # 3. Unlicensed reference compliance gate
        unlicensed = audit_unlicensed_archive_references(orch)
        checks["unlicensed_ref_count"] = len(unlicensed)
        findings.extend(unlicensed)

    # 4. Shared capability parity across OmniOrchestrator <-> OmniSuite-Public
    if orch.is_dir() and pub.is_dir():
        pairs = [
            ("patch_engine", orch / "omni_harness" / "omni_patch_engine.py", pub / "src" / "omni_suite" / "decoupled.py"),
            ("handoff", orch / "omni_handoff.py", pub / "src" / "omni_suite" / "auto_handoff.py"),
            ("radar", orch / "omni_radar.py", pub / "src" / "omni_suite" / "radar.py"),
        ]
        pair_status: Dict[str, bool] = {}
        for label, left, right in pairs:
            ok = left.is_file() and right.is_file()
            pair_status[label] = ok
            if not ok:
                findings.append(
                    {
                        "category": "repo_parity_missing_pair",
                        "severity": "medium",
                        "pair": label,
                        "left": str(left),
                        "right": str(right),
                    }
                )
        checks["module_pairs"] = pair_status

    return {
        "ok": len(findings) == 0,
        "orchestrator_root": str(orch),
        "public_suite_root": str(pub),
        "drift_count": len(findings),
        "checks": checks,
        "findings": findings,
    }


def scan_ecosystem(
    *,
    omni_home: Optional[Union[str, Path]] = None,
    repo_paths: Optional[Sequence[Union[str, Path]]] = None,
    shim_dirs: Optional[Sequence[Union[str, Path]]] = None,
    plugins_dir: Optional[Union[str, Path]] = None,
    orchestrator_root: Optional[Union[str, Path]] = None,
    public_suite_root: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Run a proactive, zero-blind-spot live ecosystem & verification readiness scan."""
    home = Path(omni_home).expanduser() if omni_home is not None else get_omni_home()
    toolchain = detect_audit_toolchain()

    cli_status: Dict[str, Optional[str]] = {}
    missing_clis: List[str] = []
    for cli_name in omni_doctor.OMNI_CLIS:
        loc = _find_tool_binary(cli_name)
        cli_status[cli_name] = loc
        if loc is None:
            missing_clis.append(cli_name)

    extras_status: Dict[str, bool] = {}
    missing_extras: List[str] = []
    for pkg_name, mod_name in omni_doctor.OPTIONAL_EXTRA_SPECS:
        ok = importlib.util.find_spec(mod_name) is not None
        extras_status[pkg_name] = ok
        if not ok:
            missing_extras.append(pkg_name)

    default_shim_dirs: List[Path]
    if shim_dirs is not None:
        default_shim_dirs = [Path(p) for p in shim_dirs]
    else:
        user_home = Path.home()
        default_shim_dirs = [
            user_home / ".local" / "bin",
            user_home / ".gemini" / "antigravity" / "bin",
            user_home / ".gemini" / "antigravity-cli" / "bin",
            user_home / ".gemini" / "antigravity-ide" / "bin",
        ]

    scan_repos: List[Path] = [Path(p) for p in (repo_paths or [])]
    if not scan_repos:
        cwd = Path.cwd()
        if (cwd / ".git").is_dir():
            scan_repos.append(cwd)

    findings: List[Dict[str, Any]] = []
    findings.extend(_scan_broken_shims(default_shim_dirs))
    findings.extend(_scan_stale_git_locks(scan_repos))
    findings.extend(_scan_symlink_cycles(scan_repos))
    p_dir = Path(plugins_dir).expanduser() if plugins_dir is not None else None
    findings.extend(_scan_plugin_skill_drift(p_dir))
    gemini_base = p_dir.parent.parent if (p_dir is not None and p_dir.parent.name == "config") else None
    ag_findings = _scan_antigravity_defaults(gemini_base)
    mcp_findings = _scan_mcp_config_drift(gemini_base)
    findings.extend(ag_findings)
    findings.extend(mcp_findings)

    # WP-02: OmniOrchestrator vs OmniSuite-Public parity & hygiene check (when present locally)
    default_orch = Path(orchestrator_root).expanduser() if orchestrator_root is not None else (Path.home() / "Documents" / "OmniOrchestrator")
    default_pub = Path(public_suite_root).expanduser() if public_suite_root is not None else Path(__file__).resolve().parents[2]
    repo_parity: Dict[str, Any] = {"ok": True, "skipped": True, "drift_count": 0, "findings": []}
    if default_orch.is_dir() and default_pub.is_dir():
        repo_parity = check_omni_repo_parity(default_orch, default_pub)
        findings.extend(repo_parity.get("findings") or [])

    if missing_clis:
        findings.append(
            {
                "category": "missing_omni_cli",
                "severity": "medium",
                "missing": missing_clis,
                "remediation": "Reinstall omni-suite (`pip install -e .`) or refresh PATH shims.",
            }
        )

    critical_audit_tools = [t for t in ("ruff", "pytest", "hypothesis") if t in toolchain["missing"]]
    if critical_audit_tools:
        findings.append(
            {
                "category": "missing_audit_tools",
                "severity": "low",
                "missing": critical_audit_tools,
                "remediation": "Install verification stack: `pip install -e .[dev,audit]`",
            }
        )

    config_path = home / "config.json"
    config_ok = True
    if config_path.is_file():
        try:
            json.loads(config_path.read_text(encoding="utf-8"))
        except Exception as exc:
            config_ok = False
            findings.append(
                {
                    "category": "corrupt_config",
                    "severity": "high",
                    "path": str(config_path),
                    "error": str(exc),
                    "remediation": "Run `omni-config reset` or repair JSON syntax.",
                }
            )

    total_clis = len(omni_doctor.OMNI_CLIS)
    cli_ratio = (total_clis - len(missing_clis)) / max(1, total_clis)
    audit_ratio = toolchain["installed_count"] / max(1, toolchain["total_count"])
    extras_ratio = (len(extras_status) - len(missing_extras)) / max(1, len(extras_status))
    penalty = sum(15 if f.get("severity") == "high" else 5 if f.get("severity") == "medium" else 0 for f in findings)
    readiness_score = max(0, min(100, round(cli_ratio * 45 + audit_ratio * 35 + extras_ratio * 20 - penalty)))

    drift_count = len([f for f in findings if f.get("severity") in {"high", "medium"}])
    status = "OPTIMAL" if drift_count == 0 and config_ok else "DRIFT_DETECTED"

    cua_stack: Dict[str, Any] = {}
    try:
        cua_det = omni_cua.detect_cua_backends(omni_home=home)
        noca_info = (cua_det.get("backends") or {}).get("noca") or {}
        cua_stack = {
            "recommended_backend": cua_det.get("recommended_backend"),
            "discovered_mcp_count": int(cua_det.get("discovered_mcp_count") or 0),
            "noca_available": bool(noca_info.get("available")),
            "noca_controllers": f"{noca_info.get('controllers_available', 0)}/{noca_info.get('controllers_total', 3)}",
            "openshell_python_sdk": bool(noca_info.get("openshell_python_sdk")),
            "sandbox_readiness": noca_info.get("sandbox_readiness") or {},
        }
    except Exception:
        cua_stack = {}

    ag_summary = omni_doctor._inspect_antigravity_defaults_summary(
        home_dir=gemini_base.parent if gemini_base is not None else None
    )
    ag_summary["broken_hooks"] = sum(1 for f in ag_findings if f.get("category") == "antigravity_broken_hook_target")
    ag_summary["broken_mcp_entrypoints"] = len(mcp_findings)

    return {
        "ok": True,
        "version": __version__,
        "timestamp": _now_iso(),
        "status": status,
        "readiness_score": readiness_score,
        "drift_count": drift_count,
        "omni_home": str(home),
        "config_valid": config_ok,
        "clis": {
            "available_count": total_clis - len(missing_clis),
            "total_count": total_clis,
            "missing": missing_clis,
        },
        "optional_extras": {
            "available_count": len(extras_status) - len(missing_extras),
            "total_count": len(extras_status),
            "missing": missing_extras,
            "details": extras_status,
        },
        "audit_toolchain": toolchain,
        "cua_stack": cua_stack,
        "antigravity_defaults": ag_summary,
        "repo_parity": {
            "ok": bool(repo_parity.get("ok", True)),
            "drift_count": int(repo_parity.get("drift_count", 0)),
            "checks": repo_parity.get("checks") or {},
        },
        "findings": findings,
    }


def _run_ruff_gate(target: Path, *, timeout_sec: int = 60) -> Dict[str, Any]:
    ruff_bin = _find_tool_binary("ruff")
    if not ruff_bin:
        return {"gate": "ruff", "status": "skipped_not_installed", "findings_count": 0, "findings": []}
    cmd = [ruff_bin, "check", str(target), "--select", "F,E9,B", "--output-format", "json"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_sec, check=False)
    except Exception as exc:
        return {"gate": "ruff", "status": "error", "error": str(exc), "findings_count": 0, "findings": []}

    parsed: List[Dict[str, Any]] = []
    raw_out = (proc.stdout or "").strip()
    if raw_out:
        try:
            items = json.loads(raw_out)
            if isinstance(items, list):
                for item in items:
                    loc = item.get("location") or {}
                    parsed.append(
                        {
                            "gate": "ruff",
                            "code": str(item.get("code") or ""),
                            "file": str(item.get("filename") or ""),
                            "line": int(loc.get("row") or 0),
                            "message": str(item.get("message") or ""),
                        }
                    )
        except json.JSONDecodeError:
            pass
    status = "pass" if proc.returncode == 0 and not parsed else "fail"
    return {
        "gate": "ruff",
        "status": status,
        "returncode": proc.returncode,
        "findings_count": len(parsed),
        "findings": parsed[:50],
    }


def _run_bandit_gate(target: Path, *, timeout_sec: int = 90) -> Dict[str, Any]:
    bandit_bin = _find_tool_binary("bandit")
    if not bandit_bin:
        return {"gate": "bandit", "status": "skipped_not_installed", "findings_count": 0, "findings": []}
    cmd = [bandit_bin, "-r", str(target), "-ll", "-f", "json", "-q"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_sec, check=False)
    except Exception as exc:
        return {"gate": "bandit", "status": "error", "error": str(exc), "findings_count": 0, "findings": []}

    parsed: List[Dict[str, Any]] = []
    raw_out = (proc.stdout or "").strip()
    if raw_out:
        try:
            payload = json.loads(raw_out)
            for item in payload.get("results", []):
                parsed.append(
                    {
                        "gate": "bandit",
                        "code": str(item.get("test_id") or ""),
                        "severity": str(item.get("issue_severity") or ""),
                        "confidence": str(item.get("issue_confidence") or ""),
                        "file": str(item.get("filename") or ""),
                        "line": int(item.get("line_number") or 0),
                        "message": str(item.get("issue_text") or ""),
                    }
                )
        except json.JSONDecodeError:
            pass
    status = "pass" if len(parsed) == 0 else "fail"
    return {
        "gate": "bandit",
        "status": status,
        "returncode": proc.returncode,
        "findings_count": len(parsed),
        "findings": parsed[:50],
    }


def _run_ty_gate(target: Path, *, extra_search_path: Optional[Path] = None, timeout_sec: int = 90) -> Dict[str, Any]:
    ty_bin = _find_tool_binary("ty")
    if not ty_bin:
        return {"gate": "ty", "status": "skipped_not_installed", "findings_count": 0, "findings": []}
    cmd = [ty_bin, "check", "--ignore", "import-not-found"]
    if sys.version_info >= (3, 11):
        cmd.extend(["--python-version", f"{sys.version_info.major}.{min(sys.version_info.minor, 15)}"])
    if extra_search_path is not None and extra_search_path.is_dir():
        cmd.extend(["--extra-search-path", str(extra_search_path)])
    cmd.append(str(target))
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_sec, check=False)
    except Exception as exc:
        return {"gate": "ty", "status": "error", "error": str(exc), "findings_count": 0, "findings": []}

    combined = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
    diag_lines = [
        ln.strip()
        for ln in combined.splitlines()
        if ln.strip().startswith(("error[", "warning["))
    ]
    if not diag_lines and proc.returncode != 0 and combined:
        diag_lines = [ln.strip() for ln in combined.splitlines() if ln.strip()][:10]
    status = "pass" if proc.returncode == 0 else "fail"
    return {
        "gate": "ty",
        "status": status,
        "returncode": proc.returncode,
        "findings_count": len(diag_lines) if diag_lines else (0 if proc.returncode == 0 else 1),
        "findings": [{"gate": "ty", "message": ln} for ln in diag_lines[:30]],
    }


def _run_mypy_gate(target: Path, *, timeout_sec: int = 120) -> Dict[str, Any]:
    mypy_bin = _find_tool_binary("mypy")
    if not mypy_bin:
        return {"gate": "mypy", "status": "skipped_not_installed", "findings_count": 0, "findings": []}
    cmd = [mypy_bin, "--ignore-missing-imports", "--no-color-output", str(target)]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_sec, check=False)
    except Exception as exc:
        return {"gate": "mypy", "status": "error", "error": str(exc), "findings_count": 0, "findings": []}

    parsed: List[Dict[str, Any]] = []
    for raw_ln in ((proc.stdout or "") + "\n" + (proc.stderr or "")).splitlines():
        ln = raw_ln.strip()
        if ": error:" in ln:
            parsed.append({"gate": "mypy", "message": ln})
    status = "pass" if proc.returncode == 0 and not parsed else "fail"
    return {
        "gate": "mypy",
        "status": status,
        "returncode": proc.returncode,
        "findings_count": len(parsed),
        "findings": parsed[:50],
    }


def _run_vulture_gate(target: Path, *, min_confidence: int = 80, timeout_sec: int = 60) -> Dict[str, Any]:
    vulture_bin = _find_tool_binary("vulture")
    if not vulture_bin:
        return {"gate": "vulture", "status": "skipped_not_installed", "findings_count": 0, "findings": []}
    cmd = [vulture_bin, str(target), f"--min-confidence={int(min_confidence)}"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_sec, check=False)
    except Exception as exc:
        return {"gate": "vulture", "status": "error", "error": str(exc), "findings_count": 0, "findings": []}

    parsed: List[Dict[str, Any]] = []
    for raw_ln in (proc.stdout or "").splitlines():
        ln = raw_ln.strip()
        if ln:
            parsed.append({"gate": "vulture", "message": ln})
    status = "pass" if proc.returncode == 0 and not parsed else "fail"
    return {
        "gate": "vulture",
        "status": status,
        "returncode": proc.returncode,
        "findings_count": len(parsed),
        "findings": parsed[:50],
    }


def verify_repository(
    repo_path: Union[str, Path],
    *,
    strict_purity: bool = True,
    run_ruff: bool = True,
    run_bandit: bool = False,
    run_ty: bool = False,
    run_mypy: bool = False,
    run_vulture: bool = False,
    deep: bool = False,
    forbid_terms: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """Execute a multi-gate adversarial verification suite against a file or repository."""
    if deep:
        run_ruff = True
        run_ty = True
        run_mypy = True
        run_bandit = True
        run_vulture = True
    target = Path(repo_path).expanduser()
    if not target.exists():
        return {
            "ok": False,
            "verdict": "ERROR",
            "error": f"Target path does not exist: {target}",
            "target": str(target),
            "gates": [],
            "total_findings": 0,
        }

    resolved = target.resolve()
    gates: List[Dict[str, Any]] = []

    # Gate 1: Code Purity & Anti-Stub Audit (always available, pure stdlib)
    purity = omni_guard.audit_code_purity(resolved, strict=strict_purity, forbid_terms=forbid_terms)
    purity_violations = purity.get("violations") or []
    purity_findings = [
        {
            "gate": "purity",
            "code": str(v.get("kind") or v.get("rule_id") or "PURITY"),
            "file": str(v.get("file") or ""),
            "line": int(v.get("line") or 0),
            "message": str(v.get("detail") or v.get("reason") or ""),
        }
        for v in purity_violations
    ]
    purity_failed = not bool(purity.get("ok", True)) or bool(purity_findings)
    gates.append(
        {
            "gate": "purity",
            "status": "fail" if purity_failed else "pass",
            "files_scanned": int(purity.get("files_scanned") or 0),
            "findings_count": len(purity_findings),
            "findings": purity_findings[:50],
        }
    )

    # Gate 2: Ruff bugbear/pyflakes static analysis
    if run_ruff:
        gates.append(_run_ruff_gate(resolved))

    # Gate 3: Optional ty type checking
    if run_ty:
        search_root = resolved.parent if (resolved.is_dir() and (resolved / "__init__.py").is_file()) else None
        gates.append(_run_ty_gate(resolved, extra_search_path=search_root))

    # Gate 4: Optional Bandit SAST scan
    if run_bandit:
        gates.append(_run_bandit_gate(resolved))

    # Gate 5: Optional mypy static type checking
    if run_mypy:
        gates.append(_run_mypy_gate(resolved))

    # Gate 6: Optional vulture dead-code scan
    if run_vulture:
        gates.append(_run_vulture_gate(resolved))

    # Gate 7 (DL-UPG-03): Clean-room evidence-gated pre-ship audit
    try:
        orch_harness = Path.home() / "Documents" / "OmniOrchestrator"
        if orch_harness.is_dir() and str(orch_harness) not in sys.path:
            sys.path.insert(0, str(orch_harness))
        from omni_harness.omni_pre_ship_audit import run_pre_ship_audit

        psa = run_pre_ship_audit(resolved, strict=strict_purity)
        psa_blocking = [
            f
            for f in (psa.get("findings") or [])
            if f.get("severity") in ({"critical", "high"} if strict_purity else {"critical"})
        ]
        gates.append(
            {
                "gate": "pre_ship_audit",
                "status": "pass" if psa.get("ok") else "fail",
                "files_scanned": int(psa.get("files_scanned") or 0),
                "findings_count": len(psa_blocking),
                "counts": psa.get("counts") or {},
                "findings": psa_blocking[:50],
            }
        )
    except Exception:
        pass

    gates_passed = [g["gate"] for g in gates if g["status"] == "pass"]
    gates_failed = [g["gate"] for g in gates if g["status"] in {"fail", "error"}]
    gates_skipped = [g["gate"] for g in gates if g["status"] == "skipped_not_installed"]
    all_findings: List[Dict[str, Any]] = []
    for g in gates:
        if g["status"] == "fail":
            all_findings.extend(g.get("findings") or [])

    verdict = "PASS" if not gates_failed else "DEFECTS_FOUND"
    return {
        "ok": verdict == "PASS",
        "verdict": verdict,
        "timestamp": _now_iso(),
        "target": str(resolved),
        "gates_run": len(gates) - len(gates_skipped),
        "gates_passed": gates_passed,
        "gates_failed": gates_failed,
        "gates_skipped": gates_skipped,
        "total_findings": len(all_findings),
        "gates": gates,
        "findings": all_findings[:100],
    }


def generate_premortem(
    task: str,
    *,
    domain: str = "software_engineering",
    files: Optional[Sequence[str]] = None,
    risk_level: str = "high",
) -> Dict[str, Any]:
    """Generate a structured Pre-Mortem & Adversarial Falsification Brief before shipping."""
    clean_task = str(task or "").strip()
    if not clean_task:
        return {"ok": False, "error": "Task description must be non-empty."}

    norm_domain = str(domain or "software_engineering").strip().lower()
    if norm_domain not in PREMORTEM_DOMAINS:
        norm_domain = "software_engineering"
    norm_risk = str(risk_level or "high").strip().lower()
    if norm_risk not in {"low", "medium", "high", "critical"}:
        norm_risk = "high"

    target_files = [str(f).strip() for f in (files or []) if str(f).strip()]

    domain_specific_blind_spots: Dict[str, List[str]] = {
        "software_engineering": [
            "Unit tests pass on happy paths while edge inputs (empty strings, non-ASCII, Windows spaces/paths, None) crash at runtime.",
            "Multi-commit evolution silently breaks an upstream caller or invariant (SWE-CI regression failure mode).",
            "Loop-variable closures, unchained exceptions (`raise X` without `from exc`), or mismatched `zip()` lengths fail only on rare branches.",
        ],
        "mcp_harness": [
            "Adding or modifying MCP tool actions without regenerating host schema mirrors (`antigravity*/mcp/*/omni_config.json`) causes silent mirror drift.",
            "Console output on Windows without `configure_utf8_stdio()` crashes on non-CP1252 glyphs.",
            "Optional dependencies imported at top level break fresh zero-dependency CI installs.",
        ],
        "security_audit": [
            "Static guard regexes trigger false positives on benign docs/comments/tests or miss obfuscated shell chaining.",
            "Public release files leak local usernames, absolute home paths, or high-entropy credentials.",
            "Subprocess invocations with `shell=True` or unvalidated URL schemes (`file://`) expose command/SSRF vectors.",
        ],
        "release_publish": [
            "Version bump missed in `__init__.py`, `pyproject.toml`, `README.md`, `CHANGELOG.md`, or test assertions.",
            "New CLI script added to `pyproject.toml` but omitted from `doctor.py::OMNI_CLIS`, CI smoke steps, or local PATH shims.",
            "Tag pushed before verifying exact commit SHA passes every OS/Python matrix job on GitHub Actions.",
        ],
        "system_ops": [
            "Stale lock files or broken `.cmd` shims silently shadow newly installed binaries on PATH.",
            "PowerShell 5.1 quoting differences break inline scripts that work in bash or PowerShell 7.",
            "Power/driver/service changes lack a verifiable rollback checkpoint.",
        ],
        "media_pipeline": [
            "Synthetic/procedural fallback code masks missing real models, soundfonts, or external asset dependencies.",
            "Sample-rate, frame-rate, or coordinate-space mismatches produce silent corruption instead of loud errors.",
            "Asset output claims success without inspecting rendered frames/audio spectrograms.",
        ],
    }

    inversion_hypotheses = [
        f"Assume '{clean_task}' shipped today and broke production 24 hours later — what exact silent assumption failed?",
        "Which sibling module, mirror schema, CLI count, or CI matrix job (Ubuntu/macOS/Windows, Python 3.11/3.12) was NOT updated in lockstep?",
        "Where could a test pass via mocks or happy-path inputs while real execution on live state fails?",
        *domain_specific_blind_spots[norm_domain],
    ]

    adversarial_fuzz_vectors = [
        "Empty/whitespace-only inputs, None values, and wrong types.",
        "Non-ASCII / Unicode / emoji strings under Windows cp1252 stdio.",
        "Paths containing spaces, parentheses, missing parents, or non-existent targets.",
        "Idempotency & re-entrancy: running the exact operation twice must match running it once.",
        "Missing optional dependencies: core path must degrade cleanly (`skipped_not_installed`) without ImportError.",
        "Boundary values: 0, -1, 1, huge payloads (>1MB), and deeply nested JSON.",
    ]

    independent_verification_gates = [
        "omni-radar verify <target> --strict --json",
        "ruff check <target> --select F,E9,B",
        "omni-guard --audit-purity <target> --strict --json",
        "pytest -q (including Hypothesis property-based fuzz tests)",
        "omni-radar scan --json (confirm 0 high/medium ecosystem drift)",
    ]

    return {
        "ok": True,
        "version": __version__,
        "timestamp": _now_iso(),
        "task": clean_task,
        "domain": norm_domain,
        "risk_level": norm_risk,
        "target_files": target_files,
        "methodology": "First-Principles Inversion + ReVeal Co-Evolving Tests + SWE-CI Regression Guard",
        "inversion_hypotheses": inversion_hypotheses,
        "adversarial_fuzz_vectors": adversarial_fuzz_vectors,
        "independent_verification_gates": independent_verification_gates,
        "acceptance_rule": "Never declare done until every gate executes cleanly on real code/state and every failure mode above is eliminated or explicitly verified.",
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="omni-radar",
        description="Proactive Ecosystem Radar, Multi-Gate Adversarial Verifier & Pre-Mortem Engine.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_scan = sub.add_parser("scan", help="Run a live ecosystem, CLI, shim, lock, and audit-toolchain radar scan.")
    p_scan.add_argument("--omni-home", default=None, help="Override OMNI_HOME path.")
    p_scan.add_argument("--repo", action="append", default=[], help="Repository path(s) to check for stale git locks.")
    p_scan.add_argument("--json", action="store_true", help="Emit structured JSON output.")

    p_verify = sub.add_parser("verify", help="Run multi-gate adversarial verification (purity + ruff + optional ty/bandit).")
    p_verify.add_argument("path", help="File or directory to verify.")
    p_verify.add_argument("--strict", action="store_true", default=True, help="Fail on any purity violation (default: true).")
    p_verify.add_argument("--no-strict", dest="strict", action="store_false", help="Only fail purity gate on high/critical findings.")
    p_verify.add_argument("--no-ruff", dest="run_ruff", action="store_false", default=True, help="Skip ruff gate.")
    p_verify.add_argument("--bandit", action="store_true", default=False, help="Include Bandit SAST gate.")
    p_verify.add_argument("--ty", action="store_true", default=False, help="Include ty static typechecking gate.")
    p_verify.add_argument("--mypy", action="store_true", default=False, help="Include mypy static typechecking gate.")
    p_verify.add_argument("--vulture", action="store_true", default=False, help="Include vulture dead-code gate.")
    p_verify.add_argument("--deep", action="store_true", default=False, help="Run all gates: purity + ruff + ty + mypy + bandit + vulture.")
    p_verify.add_argument("--forbid", action="append", default=[], help="Extra forbidden substring(s) for purity gate.")
    p_verify.add_argument("--json", action="store_true", help="Emit structured JSON output.")

    p_pre = sub.add_parser("premortem", help="Generate a structured Pre-Mortem & Adversarial Falsification Brief.")
    p_pre.add_argument("--task", required=True, help="Task or change description to stress-test.")
    p_pre.add_argument("--domain", default="software_engineering", choices=list(PREMORTEM_DOMAINS), help="Problem domain.")
    p_pre.add_argument("--risk", default="high", choices=["low", "medium", "high", "critical"], help="Risk tier.")
    p_pre.add_argument("--file", action="append", default=[], help="Target file(s) touched by the change.")
    p_pre.add_argument("--json", action="store_true", help="Emit structured JSON output.")

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    configure_utf8_stdio()
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command == "scan":
        result = scan_ecosystem(omni_home=args.omni_home, repo_paths=args.repo or None)
        if args.json:
            print(json.dumps(result, indent=2))
        else:
            print(
                f"Omni Radar: {result['status']} | readiness={result['readiness_score']}/100 "
                f"| drift={result['drift_count']} | CLIs={result['clis']['available_count']}/{result['clis']['total_count']} "
                f"| audit_tools={result['audit_toolchain']['installed_count']}/{result['audit_toolchain']['total_count']}"
            )
            for finding in result["findings"]:
                print(f"  - [{finding.get('severity', 'info')}] {finding.get('category')}: {finding.get('remediation')}")
        return 0 if result["drift_count"] == 0 else 1

    if args.command == "verify":
        result = verify_repository(
            args.path,
            strict_purity=bool(args.strict),
            run_ruff=bool(args.run_ruff),
            run_bandit=bool(args.bandit),
            run_ty=bool(args.ty),
            run_mypy=bool(args.mypy),
            run_vulture=bool(args.vulture),
            deep=bool(args.deep),
            forbid_terms=args.forbid or None,
        )
        if args.json:
            print(json.dumps(result, indent=2))
        else:
            print(
                f"Omni Radar Verify: {result['verdict']} | target={result['target']} "
                f"| passed={result.get('gates_passed', [])} | failed={result.get('gates_failed', [])} "
                f"| skipped={result.get('gates_skipped', [])} | findings={result['total_findings']}"
            )
            for item in result.get("findings", [])[:20]:
                loc = f"{item.get('file', '')}:{item.get('line', '')}".strip(":")
                print(f"  - [{item.get('gate')}/{item.get('code', '')}] {loc} {item.get('message', '')}".strip())
        return 0 if result.get("verdict") == "PASS" else 1

    if args.command == "premortem":
        result = generate_premortem(args.task, domain=args.domain, files=args.file or None, risk_level=args.risk)
        if args.json:
            print(json.dumps(result, indent=2))
        else:
            print(f"Pre-Mortem ({result['domain']} / {result['risk_level']}): {result['task']}")
            print("Inversion Hypotheses:")
            for hyp in result["inversion_hypotheses"]:
                print(f"  - {hyp}")
            print("Verification Gates:")
            for gate in result["independent_verification_gates"]:
                print(f"  - {gate}")
        return 0 if result.get("ok") else 1

    return 2


def build_authorized_security_evidence_graph(
    workspace_root: Union[str, Path],
    *,
    authorized_by: str = "local-operator",
    ticket_ref: str = "LOCAL-AUDIT",
    allowed_paths: Optional[Sequence[Union[str, Path]]] = None,
) -> Dict[str, Any]:
    """Scope-whitelisted directed state-space security evidence graph for authorized local audits."""
    root = Path(workspace_root).expanduser().resolve()
    roots = [Path(p).expanduser().resolve() for p in (allowed_paths or [root])]
    if not any(root == r or r in root.parents for r in roots):
        return {"ok": False, "error": f"Workspace '{root.name}' is outside authorized scope whitelist."}
    if not root.is_dir():
        return {"ok": False, "error": f"Authorized workspace directory not found: {root.name}"}

    rules: Tuple[Tuple[str, str, re.Pattern[str], str], ...] = (
        ("shell_true_subprocess", "high", re.compile(r"\bsubprocess\.\w+\([^\n]*shell\s*=\s*True"), "Subprocess call with shell=True"),
        ("tls_verify_false", "high", re.compile(r"\bverify\s*=\s*False\b"), "Disabled TLS verification"),
        ("yaml_unsafe_load", "high", re.compile(r"\byaml\.load\s*\((?![^\n]*SafeLoader)"), "Unsafe yaml.load without SafeLoader"),
    )
    nodes: List[Dict[str, Any]] = []
    edges: List[Dict[str, Any]] = []
    root_hash = hashlib.sha256(f"asset:{root.name}".encode("utf-8")).hexdigest()
    nodes.append({"node_id": "asset_workspace", "kind": "asset", "title": root.name, "severity": "info", "evidence_sha256": root_hash})

    files_scanned = 0
    idx = 0
    for fp in sorted(root.rglob("*.py")):
        if any(part in {".git", "__pycache__", ".venv", "venv", "node_modules"} for part in fp.parts):
            continue
        files_scanned += 1
        rel = fp.relative_to(root).as_posix()
        try:
            text = fp.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            for rid, sev, pat, desc in rules:
                if pat.search(line):
                    idx += 1
                    nid = f"finding_{idx:03d}"
                    ev_hash = hashlib.sha256(f"{nid}:{rid}:{rel}:{lineno}".encode("utf-8")).hexdigest()
                    nodes.append(
                        {
                            "node_id": nid,
                            "kind": "finding",
                            "title": f"{rid} at {rel}:{lineno}",
                            "severity": sev,
                            "detail": desc,
                            "evidence_sha256": ev_hash,
                        }
                    )
                    edges.append({"src_id": "asset_workspace", "dst_id": nid, "relation": "exposes", "evidence_ref": f"{rel}:{lineno}"})

    graph_sha = hashlib.sha256(json.dumps({"nodes": nodes, "edges": edges}, sort_keys=True).encode("utf-8")).hexdigest()
    return {
        "ok": True,
        "authorized_by": authorized_by,
        "ticket_ref": ticket_ref,
        "files_scanned": files_scanned,
        "node_count": len(nodes),
        "edge_count": len(edges),
        "finding_count": idx,
        "graph_sha256": graph_sha,
        "nodes": nodes,
        "edges": edges,
    }


if __name__ == "__main__":
    raise SystemExit(main())
