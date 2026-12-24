"""Cross-surface auto-wiring, discipline rule sync, and desktop/swarm watchdog (``omni-wire``).

Pure Python >=3.10 standard library only (zero third-party runtime dependencies):
- ``render_discipline_rules`` & ``sync_discipline_rules``: compact (<4 KB) cross-surface
  token/context/swarm discipline rule synced idempotently with timestamped backups and
  lossless marker-bounded upserts.
- ``discover_surfaces``: inspects all 9 supported AI coding surfaces (Antigravity,
  Claude Code, Claude Desktop, Codex, Gemini CLI, OpenCode, Cursor, OpenHands, Hermes).
- ``inspect_context_and_swarm_health``: bounded <=64 KB tail-scan watchdog detecting
  >150K warn / >180K critical contexts, runaway ``swarm_monitor`` / polling loops, and
  cold-cache stale high-context threads, with optional <=500-word handoff staging.
- ``wire_all_surfaces``: one-command idempotent adapter wiring lifecycle hooks, synced
  discipline rules, unified native MCP servers (without clobbering user servers), and
  optional starter skills.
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
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from . import configure_utf8_stdio, ensure_omni_dirs, get_omni_home, guard, mcp_profiles

DISCIPLINE_MARKER_BEGIN = "<!-- BEGIN OMNI TOKEN & CONTEXT DISCIPLINE -->"
DISCIPLINE_MARKER_END = "<!-- END OMNI TOKEN & CONTEXT DISCIPLINE -->"
PRECISION_MARKER_BEGIN = "<!-- BEGIN OMNI PRECISION & LINGUISTICS -->"
PRECISION_MARKER_END = "<!-- END OMNI PRECISION & LINGUISTICS -->"

ALL_SURFACES: Tuple[str, ...] = (
    "antigravity",
    "claude-code",
    "claude-desktop",
    "codex",
    "gemini-cli",
    "opencode",
    "cursor",
    "openhands",
    "hermes",
)

RULE_TARGETS: Tuple[str, ...] = ("antigravity", "claude-code", "codex", "gemini-cli")

JSON_MCP_SURFACES: Tuple[str, ...] = (
    "antigravity",
    "claude-desktop",
    "claude-code",
    "gemini-cli",
    "opencode",
    "cursor",
)

NATIVE_MCP_SERVERS: Tuple[str, ...] = (
    "omni-harness",
    "omni-commander",
    "omni-gateway",
    "omni-senses",
    "omni-bridge",
)

_SURFACE_ALIASES: Dict[str, str] = {
    "antigravity": "antigravity",
    "agy": "antigravity",
    "claude": "claude-code",
    "claude-code": "claude-code",
    "claude_code": "claude-code",
    "claude-desktop": "claude-desktop",
    "claude_desktop": "claude-desktop",
    "codex": "codex",
    "gemini": "gemini-cli",
    "gemini-cli": "gemini-cli",
    "gemini_cli": "gemini-cli",
    "opencode": "opencode",
    "cursor": "cursor",
    "openhands": "openhands",
    "agent-canvas": "openhands",
    "hermes": "hermes",
}

_SURFACE_TO_PROFILE_KEY: Dict[str, str] = {
    "antigravity": "antigravity",
    "claude-desktop": "claude_desktop",
    "claude-code": "claude_code",
    "gemini-cli": "gemini_cli",
    "codex": "codex",
    "opencode": "opencode",
    "cursor": "cursor",
    "hermes": "hermes",
}

_SURFACE_CLI_PROBES: Dict[str, Tuple[str, ...]] = {
    "antigravity": ("agy", "antigravity"),
    "claude-code": ("claude",),
    "claude-desktop": (),
    "codex": ("codex",),
    "gemini-cli": ("gemini",),
    "opencode": ("opencode",),
    "cursor": ("cursor",),
    "openhands": ("openhands", "agent-canvas"),
    "hermes": ("hermes",),
}

_SURFACE_LABELS: Dict[str, str] = {
    "antigravity": "Antigravity (IDE / Desktop / CLI)",
    "claude-code": "Claude Code",
    "claude-desktop": "Claude Desktop",
    "codex": "OpenAI Codex",
    "gemini-cli": "Gemini CLI",
    "opencode": "OpenCode",
    "cursor": "Cursor",
    "openhands": "OpenHands / Agent Canvas",
    "hermes": "Hermes",
}

_TAIL_MAX_BYTES = 65536


def _utc_now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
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


def _atomic_write_json(path: Path, payload: Dict[str, Any]) -> None:
    _atomic_write_text(path, json.dumps(payload, indent=2, ensure_ascii=False) + "\n")


def _backup_file(path: Path, backup_dir: Path) -> Optional[str]:
    if not path.is_file():
        return None
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dest = backup_dir / f"{path.name}.{stamp}.bak"
    shutil.copy2(path, dest)
    return str(dest)


def _normalize_client_tokens(clients: Union[str, Sequence[str]]) -> List[str]:
    if isinstance(clients, str):
        items: Sequence[str] = (clients,)
    else:
        items = list(clients or ())
    tokens: List[str] = []
    for item in items:
        for part in str(item).split(","):
            tok = part.strip().lower()
            if tok:
                tokens.append(tok)
    return tokens or ["auto"]


def render_discipline_rules() -> str:
    """Return compact (<4 KB) cross-surface Omni token, context, and swarm discipline rules."""
    body = "\n".join(
        [
            DISCIPLINE_MARKER_BEGIN,
            "# Omni Suite Token, Context & Swarm Discipline",
            "",
            "Apply these four operating rules consistently across Desktop, IDE, and CLI sessions:",
            "",
            "1. **Command Compression & Telemetry (`omni-run` / `omni_execute_command`)**",
            "   - Route noisy builds, test suites, diffs, and log scans through `omni-run` (CLI) or `omni_execute_command` (MCP) with lossless output compression enabled so ANSI codes, progress bars, and duplicate lines do not inflate context.",
            "   - Keep file reads sliced to needed line ranges and let `omni-tokens` telemetry track token savings across runs.",
            "",
            "2. **150K-180K Desktop/IDE Auto-Handoff Ceiling**",
            "   - Treat **150K tokens** as the active session target cap and **180K tokens** as the hard phase handoff boundary to stay strictly below the 200K+ 2x long-context pricing cliff.",
            "   - When `auto_handoff.enabled` is active in `~/.omni-suite/config.json`, crossing 180K automatically stages an immutable <=500-word Phase Handoff and spawns a fresh continuation (clickable `conversation://<new-id>` link on Antigravity; configurable `auto_spawn|spawn_terminal|clipboard_and_file|file_only|warn_only|off` across surfaces) with idempotency locks, cooldowns, and chain-depth guards. Customize any setting via `omni-wire config show|get|set|preset`.",
            "   - Mark completed files `[settled]` in the handoff and do not re-read them unless actively editing.",
            "",
            "3. **~5-Minute Warm-Cache Sprint Discipline**",
            "   - Batch related reads, edits, and verification checks into focused `<5`-file sprints inside the ~5-minute prompt-cache TTL window rather than pausing mid-thread and paying cold-cache re-reads.",
            "   - Avoid per-prompt compaction anti-patterns; obey the 2-try stop rule on consecutive failures before pivoting, checkpointing, or escalating.",
            "",
            "4. **Prompt Swarm Worker & `swarm_monitor` Teardown**",
            "   - Keep swarm worker briefs tight and scoped to disjoint files; kill completed or idle helpers immediately after landing their work.",
            "   - Terminate `swarm_monitor` and board-polling loops (`read_board` / `swarm_wait`) as soon as work converges or approaches turn limits so idle monitors never burn quota or bloat transcripts.",
            "   - Run `omni-wire watchdog --json` (or `omni_surface_wire(action='watchdog')`) periodically to surface >150K/>180K threads, cold-cache stale sessions, and runaway polling monitors early.",
            "   - Synchronize cross-surface/IDE/terminal permissions via `omni-permissions sync` (or `omni-wire permissions`) and run sanctioned elevated commands via `omni-elevate` when Administrator/root privileges are required.",
            "   - Recall ancestors/siblings/family/cousins across CLIs, chats, and clouds via `omni-lineage recall` and resolve or scaffold missing skills/MCPs in quarantine via `omni-forge resolve|scaffold|verify`.",
            "   - Run `omni-radar scan --json`, `omni-radar verify <path> --strict --json`, and `omni-radar premortem --task <goal> --json` before shipping to catch drift, broken shims, symlink cycles, and static/purity defects proactively.",
            DISCIPLINE_MARKER_END,
        ]
    )
    return body


def render_precision_and_linguistics_rules() -> str:
    """Return compact (<3 KB) precision-boundary, anti-false-positive, and Omni-Linguistics rules."""
    body = "\n".join(
        [
            PRECISION_MARKER_BEGIN,
            "# Omni Suite Precision Boundaries, Anti-False-Positive & Omni-Linguistics",
            "",
            "Apply these three cross-surface engineering principles across Desktop, IDE, and CLI sessions:",
            "",
            "1. **Evidence-First Precision Boundaries (Zero Guess-Level Refusals)**",
            "   - Strictly honor real safety, legal, authorization, licensing, and provider Terms of Service boundaries — never guess or refuse from filenames or keyword heuristics alone.",
            "   - Verify primary evidence first (`LICENSE`, `NOTICE.md`, `PROVENANCE.md`, `README.md`, `omni-guard --inspect-rights <path> --json`, or actual code/AST) before calling anything restricted.",
            "   - Separate genuinely prohibited actions (copying unlicensed/proprietary code into MIT repos, patching signed binaries, bypassing auth/ToS, or shipping harmful payloads) from fully permissible work (read-only inspection of public docs/metadata and writing 100% original clean-room implementations of generic patterns).",
            "   - Execute everything permissible completely without hedging or lectures; if one layer hits a verified boundary, cite the exact file/license/rule in 1-2 sentences and complete every permissible layer.",
            "",
            "2. **Operational Anti-False-Positive Guard Discipline**",
            "   - In command guards, lifecycle hooks, linters, and diff reviews (`omni-guard`, `omni-parity review`), distinguish real destructive commands or live secret exfiltration (`$API_KEY`, `${SECRET_KEY}`, `cat .env`, `rm -rf /`, `git push --force main`) from benign quoted literals in docs, search patterns (`rg`, `grep`, `sls`), commit/tag/PR messages (`git commit`, `git tag`, `gh`), `.env.example`/`.env.sample`/`.env.template`, and test selectors (`pytest -k`).",
            "   - Never weaken blocking of genuine destructive operations, credential leaks, or command substitutions (`$(...)`, backticks).",
            "",
            "3. **Omni-Linguistics (Compact LLM-Native Interchange)**",
            "   - Prefer compact, unambiguous machine-native formats — JSON/JSONL, compact YAML, Markdown tables, Token-Oriented Object Notation (`toon`), and canonical AST coordinate maps (`path :: symbol :: Lstart-Lend`) — for agent-to-agent briefs, handoffs, tool payloads, and verification contracts.",
            "   - Match register to the audience: typed schemas and compact interchange between models and tools; concise, clear human prose in direct user replies.",
            PRECISION_MARKER_END,
        ]
    )
    return body


def _rule_target_specs(home: Path) -> Dict[str, Dict[str, Any]]:
    return {
        "antigravity": {
            "path": home / ".gemini" / "config" / "rules" / "omni_token_and_context_discipline.md",
            "precision_path": home / ".gemini" / "config" / "rules" / "omni_precision_and_linguistics.md",
            "detect_paths": (home / ".gemini" / "antigravity", home / ".gemini" / "config"),
            "mode": "standalone",
        },
        "claude-code": {
            "path": home / ".claude" / "CLAUDE.md",
            "precision_path": home / ".claude" / "CLAUDE.md",
            "detect_paths": (home / ".claude",),
            "mode": "marker-upsert",
        },
        "codex": {
            "path": home / ".codex" / "AGENTS.md",
            "precision_path": home / ".codex" / "AGENTS.md",
            "detect_paths": (home / ".codex",),
            "mode": "marker-upsert",
        },
        "gemini-cli": {
            "path": home / ".gemini" / "GEMINI.md",
            "precision_path": home / ".gemini" / "GEMINI.md",
            "detect_paths": (home / ".gemini",),
            "mode": "marker-upsert",
        },
    }


def _file_has_guard_hooks(path: Path, root_key: str) -> bool:
    if not path.is_file():
        return False
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        return False
    if not isinstance(data, dict):
        return False
    section = data.get(root_key)
    if not isinstance(section, dict):
        return False
    for entries in section.values():
        if isinstance(entries, list):
            for item in entries:
                if guard._entry_has_guard(item):
                    return True
    return False


def _file_has_markers(path: Path, begin_marker: str, end_marker: str) -> bool:
    if not path.is_file():
        return False
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return begin_marker in text and end_marker in text


def _file_has_discipline_markers(path: Path, *, allow_standalone: bool = False) -> bool:
    if _file_has_markers(path, DISCIPLINE_MARKER_BEGIN, DISCIPLINE_MARKER_END):
        return True
    if allow_standalone and path.is_file():
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return False
        has_heading = any(
            ln.lstrip().startswith("# Omni") and "Token, Context & Swarm Discipline" in ln
            for ln in text.splitlines()
        )
        return has_heading and "150K" in text and "180K" in text and "omni-run" in text
    return False


def _file_has_precision_markers(path: Path, *, allow_standalone: bool = False) -> bool:
    if _file_has_markers(path, PRECISION_MARKER_BEGIN, PRECISION_MARKER_END):
        return True
    if allow_standalone and path.is_file():
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return False
        has_heading = any(
            ln.lstrip().startswith("# Omni") and "Precision-Boundary" in ln
            for ln in text.splitlines()
        )
        return has_heading and "Omni-Linguistics" in text and "TOON" in text
    return False


def _detect_configured_omni_mcps(path: Path, mcp_format: str) -> List[str]:
    if not path.is_file():
        return []
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    if mcp_format == "json":
        try:
            data = json.loads(text)
        except Exception:
            return []
        if not isinstance(data, dict):
            return []
        found: List[str] = []
        for root_key in ("mcpServers", "mcp", "servers"):
            srv = data.get(root_key)
            if isinstance(srv, dict):
                for name in NATIVE_MCP_SERVERS:
                    if name in srv and name not in found:
                        found.append(name)
        return found
    return [name for name in NATIVE_MCP_SERVERS if name in text]


def discover_surfaces(
    config_root: Optional[Union[str, Path]] = None,
    workspace_root: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Inspect all 9 AI coding surfaces for installation, hooks, rules, and native MCP wiring."""
    home = Path(config_root).expanduser() if config_root is not None else Path.home()
    ws = Path(workspace_root).expanduser().resolve() if workspace_root is not None else None
    isolated = config_root is not None

    mcp_paths = mcp_profiles.detect_client_config_paths(home_dir=home)
    rule_specs = _rule_target_specs(home)

    surfaces: List[Dict[str, Any]] = []
    for sid in ALL_SURFACES:
        profile_key = _SURFACE_TO_PROFILE_KEY.get(sid)
        if profile_key is not None:
            cfg_path = mcp_paths[profile_key]
        else:
            # openhands
            cfg_path = home / ".openhands" / "config.toml"

        cfg_exists = cfg_path.is_file()
        dir_exists = cfg_path.parent.is_dir()
        if sid == "antigravity":
            dir_exists = (home / ".gemini" / "antigravity").exists() or (home / ".gemini" / "config").exists()
        elif sid == "claude-code":
            dir_exists = (home / ".claude").exists() or cfg_exists
        elif sid == "openhands":
            dir_exists = (home / ".openhands").exists() or (home / ".agent-canvas").exists()

        cli_binary: Optional[str] = None
        if not isolated:
            for probe in _SURFACE_CLI_PROBES.get(sid, ()):
                found = shutil.which(probe)
                if found:
                    cli_binary = found
                    break

        installed = bool(cfg_exists or dir_exists or cli_binary is not None)

        hooks_supported = sid in guard._HOOK_SPECS
        hooks_path: Optional[Path] = None
        hooks_wired = False
        if hooks_supported:
            hspec = guard._HOOK_SPECS[sid]
            hooks_path = home.joinpath(*hspec["relpath"])
            hooks_wired = _file_has_guard_hooks(hooks_path, str(hspec.get("root_key") or "hooks"))

        rules_supported = sid in rule_specs
        rules_path: Optional[Path] = None
        rules_synced = False
        precision_rules_path: Optional[Path] = None
        precision_rules_synced = False
        if rules_supported:
            is_standalone = rule_specs[sid].get("mode") == "standalone"
            rules_path = rule_specs[sid]["path"]
            rules_synced = _file_has_discipline_markers(rules_path, allow_standalone=is_standalone)
            precision_rules_path = rule_specs[sid]["precision_path"]
            precision_rules_synced = _file_has_precision_markers(
                precision_rules_path,
                allow_standalone=is_standalone,
            )

        if sid in JSON_MCP_SURFACES:
            mcp_format = "json"
            mcp_supported = True
        elif sid in ("codex", "openhands"):
            mcp_format = "toml"
            mcp_supported = True
        elif sid == "hermes":
            mcp_format = "yaml"
            mcp_supported = True
        else:
            mcp_format = "none"
            mcp_supported = False

        configured_mcps = _detect_configured_omni_mcps(cfg_path, mcp_format) if mcp_supported else []

        surfaces.append(
            {
                "id": sid,
                "label": _SURFACE_LABELS.get(sid, sid),
                "installed": installed,
                "config_path": str(cfg_path),
                "config_exists": cfg_exists,
                "cli_binary": cli_binary,
                "hooks_supported": hooks_supported,
                "hooks_path": str(hooks_path) if hooks_path is not None else None,
                "hooks_wired": hooks_wired,
                "rules_supported": rules_supported,
                "rules_path": str(rules_path) if rules_path is not None else None,
                "rules_synced": rules_synced,
                "precision_rules_path": str(precision_rules_path) if precision_rules_path is not None else None,
                "precision_rules_synced": precision_rules_synced,
                "mcp_supported": mcp_supported,
                "mcp_format": mcp_format,
                "mcp_servers_configured": configured_mcps,
            }
        )

    return {
        "ok": True,
        "config_root": str(home),
        "workspace_root": str(ws) if ws is not None else None,
        "total_surfaces": len(surfaces),
        "installed_count": sum(1 for s in surfaces if s["installed"]),
        "hooks_wired_count": sum(1 for s in surfaces if s["hooks_wired"]),
        "rules_synced_count": sum(1 for s in surfaces if s["rules_synced"]),
        "precision_rules_synced_count": sum(1 for s in surfaces if s["precision_rules_synced"]),
        "surfaces": surfaces,
    }


def _select_rule_targets(clients: Union[str, Sequence[str]], home: Path) -> List[str]:
    tokens = _normalize_client_tokens(clients)
    specs = _rule_target_specs(home)

    if tokens == ["auto"]:
        detected = [
            name
            for name in RULE_TARGETS
            if any(p.exists() for p in specs[name]["detect_paths"])
        ]
        return detected if detected else list(RULE_TARGETS)

    selected: List[str] = []
    for tok in tokens:
        if tok == "all":
            for name in RULE_TARGETS:
                if name not in selected:
                    selected.append(name)
            continue
        if tok == "auto":
            for name in RULE_TARGETS:
                if any(p.exists() for p in specs[name]["detect_paths"]) and name not in selected:
                    selected.append(name)
            continue
        canonical = _SURFACE_ALIASES.get(tok)
        if canonical is None:
            raise ValueError(f"Unknown surface/client '{tok}'. Supported: {', '.join(ALL_SURFACES)}, auto, all")
        if canonical in RULE_TARGETS and canonical not in selected:
            selected.append(canonical)
    return selected


def _upsert_marked_block(
    existing: str,
    block: str,
    *,
    begin_marker: str = DISCIPLINE_MARKER_BEGIN,
    end_marker: str = DISCIPLINE_MARKER_END,
) -> str:
    begin_idx = existing.find(begin_marker)
    end_idx = existing.find(end_marker)
    if begin_idx != -1 and end_idx != -1 and end_idx > begin_idx:
        after_end = end_idx + len(end_marker)
        return existing[:begin_idx] + block + existing[after_end:]
    if not existing.strip():
        return block + "\n"
    return existing.rstrip("\r\n") + "\n\n" + block + "\n"


def sync_discipline_rules(
    config_root: Optional[Union[str, Path]] = None,
    workspace_root: Optional[Union[str, Path]] = None,
    dry_run: bool = False,
    clients: Union[str, Sequence[str]] = ("auto",),
    include_precision: bool = True,
) -> Dict[str, Any]:
    """Idempotently sync compact Omni discipline & precision/linguistics rules across clients.

    Writes ``<home>/.gemini/config/rules/omni_token_and_context_discipline.md`` and
    (when ``include_precision=True``) ``<home>/.gemini/config/rules/omni_precision_and_linguistics.md``,
    and losslessly marker-upserts both blocks into ``<home>/.claude/CLAUDE.md``,
    ``<home>/.codex/AGENTS.md``, and ``<home>/.gemini/GEMINI.md`` with timestamped backups
    while preserving all user content outside markers.
    """
    home = Path(config_root).expanduser() if config_root is not None else Path.home()
    backup_dir = (
        home / ".omni-wire-backups"
        if config_root is not None
        else get_omni_home() / "backups"
    )
    specs = _rule_target_specs(home)

    try:
        target_clients = _select_rule_targets(clients, home)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}

    block = render_discipline_rules()
    precision_block = render_precision_and_linguistics_rules()
    actions: List[Dict[str, Any]] = []

    for cname in target_clients:
        spec = specs[cname]
        dest: Path = spec["path"]
        prec_dest: Path = spec["precision_path"]
        mode = str(spec["mode"])
        existed = dest.is_file()

        if existed:
            existing = dest.read_text(encoding="utf-8", errors="replace")
        else:
            existing = ""

        if mode == "standalone":
            disc_fm = (
                "---\n"
                "trigger: always_on\n"
                'description: "Omni Token, Context, Warm-Cache & Swarm Discipline."\n'
                "---\n\n"
            )
            prec_fm = (
                "---\n"
                "trigger: always_on\n"
                'description: "Omni Precision-Boundary, Anti-False-Positive & Omni-Linguistics."\n'
                "---\n\n"
            )
            desired = disc_fm + block + "\n"
            if existed and existing == desired:
                disc_raw_status = "unchanged"
            elif not existed:
                disc_raw_status = "added"
            else:
                disc_raw_status = "updated"

            backup_path: Optional[str] = None
            if not dry_run and disc_raw_status != "unchanged":
                if existed:
                    backup_path = _backup_file(dest, backup_dir)
                _atomic_write_text(dest, desired)

            prec_backup_path: Optional[str] = None
            if include_precision:
                prec_existed = prec_dest.is_file()
                prec_existing = (
                    prec_dest.read_text(encoding="utf-8", errors="replace") if prec_existed else ""
                )
                prec_desired = prec_fm + precision_block + "\n"
                if prec_existed and prec_existing == prec_desired:
                    prec_raw_status = "unchanged"
                elif not prec_existed:
                    prec_raw_status = "added"
                else:
                    prec_raw_status = "updated"

                if not dry_run and prec_raw_status != "unchanged":
                    if prec_existed:
                        prec_backup_path = _backup_file(prec_dest, backup_dir)
                    _atomic_write_text(prec_dest, prec_desired)
            else:
                prec_raw_status = "skipped"

            if disc_raw_status == "unchanged" and prec_raw_status in ("unchanged", "skipped"):
                combined_raw = "unchanged"
            elif "updated" in (disc_raw_status, prec_raw_status):
                combined_raw = "updated"
            else:
                combined_raw = "added"

            actions.append(
                {
                    "client": cname,
                    "path": str(dest),
                    "precision_path": str(prec_dest) if include_precision else None,
                    "mode": mode,
                    "existed": existed,
                    "status": f"planned-{combined_raw}" if dry_run and combined_raw != "unchanged" else combined_raw,
                    "precision_status": (
                        f"planned-{prec_raw_status}"
                        if dry_run and prec_raw_status not in ("unchanged", "skipped")
                        else prec_raw_status
                    ),
                    "backup_path": backup_path,
                    "precision_backup_path": prec_backup_path,
                }
            )
        else:
            desired = _upsert_marked_block(
                existing,
                block,
                begin_marker=DISCIPLINE_MARKER_BEGIN,
                end_marker=DISCIPLINE_MARKER_END,
            )
            if include_precision:
                desired = _upsert_marked_block(
                    desired,
                    precision_block,
                    begin_marker=PRECISION_MARKER_BEGIN,
                    end_marker=PRECISION_MARKER_END,
                )

            if existed and existing == desired:
                raw_status = "unchanged"
            elif not existed:
                raw_status = "added"
            else:
                raw_status = "updated"

            backup_path = None
            if not dry_run and raw_status != "unchanged":
                if existed:
                    backup_path = _backup_file(dest, backup_dir)
                _atomic_write_text(dest, desired)

            prec_status_out = (
                "skipped"
                if not include_precision
                else (f"planned-{raw_status}" if dry_run and raw_status != "unchanged" else raw_status)
            )
            actions.append(
                {
                    "client": cname,
                    "path": str(dest),
                    "precision_path": str(prec_dest) if include_precision else None,
                    "mode": mode,
                    "existed": existed,
                    "status": f"planned-{raw_status}" if dry_run and raw_status != "unchanged" else raw_status,
                    "precision_status": prec_status_out,
                    "backup_path": backup_path,
                    "precision_backup_path": backup_path if include_precision else None,
                }
            )

    return {
        "ok": True,
        "dry_run": bool(dry_run),
        "include_precision": bool(include_precision),
        "config_root": str(home),
        "workspace_root": str(Path(workspace_root).expanduser().resolve()) if workspace_root else None,
        "clients": target_clients,
        "rule_bytes": len(block.encode("utf-8")),
        "precision_rule_bytes": len(precision_block.encode("utf-8")),
        "actions": actions,
    }


def _collect_transcript_files(brain_path: Path) -> List[Path]:
    if brain_path.is_file():
        return [brain_path]
    if not brain_path.is_dir():
        return []
    seen: set[str] = set()
    files: List[Path] = []

    for candidate in sorted(brain_path.glob("*/.system_generated/logs/transcript.jsonl")):
        if candidate.is_file():
            key = str(candidate.resolve())
            if key not in seen:
                seen.add(key)
                files.append(candidate)

    for candidate in sorted(brain_path.glob("*.jsonl")):
        if candidate.is_file():
            key = str(candidate.resolve())
            if key not in seen:
                seen.add(key)
                files.append(candidate)

    return files


def _conversation_id_for_transcript(path: Path) -> str:
    parts = path.parts
    if (
        len(parts) >= 4
        and path.name == "transcript.jsonl"
        and path.parent.name == "logs"
        and path.parent.parent.name == ".system_generated"
    ):
        return path.parent.parent.parent.name
    return path.stem


def _scan_transcript_tail(
    path: Path,
    *,
    max_bytes: int = _TAIL_MAX_BYTES,
) -> Dict[str, Any]:
    cap = max(1, min(int(max_bytes), _TAIL_MAX_BYTES))
    file_size = 0
    mtime = 0.0
    try:
        st = path.stat()
        file_size = int(st.st_size)
        mtime = float(st.st_mtime)
        with path.open("rb") as fh:
            start = max(0, file_size - cap)
            fh.seek(start)
            raw = fh.read(cap)
    except OSError as exc:
        return {"error": str(exc), "file_size": 0, "mtime": 0.0}

    text = raw.decode("utf-8", errors="replace")
    lines = text.splitlines()
    if file_size > cap and len(lines) > 1:
        lines = lines[1:]

    latest_tokens: Optional[int] = None
    max_tokens = 0
    read_board_calls = 0
    swarm_wait_calls = 0
    swarm_monitor_hits = 0
    parsed_lines = 0
    max_turn_num = 0

    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        low = stripped.lower()
        if "swarm_monitor" in low:
            swarm_monitor_hits += 1
        if "read_board" in low:
            read_board_calls += 1
        if "swarm_wait" in low:
            swarm_wait_calls += 1

        if not stripped.startswith("{"):
            continue
        try:
            rec = json.loads(stripped)
        except json.JSONDecodeError:
            continue
        if not isinstance(rec, dict):
            continue
        parsed_lines += 1

        tok = guard._extract_tokens_from_record(rec)
        if tok is not None:
            latest_tokens = tok
            if tok > max_tokens:
                max_tokens = tok

        for tkey in ("turn", "turn_number", "turnNumber", "invocationNum", "step", "seq"):
            tval = guard._to_nonneg_int(rec.get(tkey))
            if tval is not None and tval > max_turn_num:
                max_turn_num = tval

    # Backwards chunk-stepping fallback when an oversized single JSONL line (>64 KB) hides token usage
    if latest_tokens is None and file_size > cap:
        try:
            from . import rescue as _rescue

            back = _rescue.scan_transcript_backwards_for_usage(
                path,
                initial_chunk_bytes=cap,
                max_backscan_bytes=2 * 1024 * 1024,
            )
            if int(back.get("active_tokens", 0)) > 0:
                latest_tokens = int(back["active_tokens"])
                if latest_tokens > max_tokens:
                    max_tokens = latest_tokens
        except Exception:
            pass

    observed_turns = max(parsed_lines, max_turn_num)
    return {
        "file_size": file_size,
        "bytes_scanned": len(raw),
        "mtime": mtime,
        "parsed_lines": parsed_lines,
        "observed_turns": observed_turns,
        "latest_tokens": latest_tokens if latest_tokens is not None else 0,
        "max_tokens": max_tokens,
        "read_board_calls": read_board_calls,
        "swarm_wait_calls": swarm_wait_calls,
        "swarm_monitor_hits": swarm_monitor_hits,
    }


def inspect_context_and_swarm_health(
    brain_dir: Optional[Union[str, Path]] = None,
    context_warn_tokens: int = 150000,
    context_critical_tokens: int = 180000,
    monitor_turn_limit: int = 50,
    stale_minutes: int = 15,
    stage_handoff: bool = False,
    omni_home: Optional[Union[str, Path]] = None,
    max_files: Optional[int] = None,
) -> Dict[str, Any]:
    """Read-only <=64 KB tail scan of conversation transcripts for context & swarm anomalies."""
    brain_path = (
        Path(brain_dir).expanduser()
        if brain_dir is not None
        else Path.home() / ".gemini" / "antigravity" / "brain"
    )
    resolved_omni_home = Path(omni_home).expanduser() if omni_home is not None else get_omni_home()
    now_epoch = time.time()

    files = _collect_transcript_files(brain_path)
    if max_files is not None and int(max_files) > 0 and len(files) > int(max_files):
        def _safe_mtime(p: Path) -> float:
            try:
                return float(p.stat().st_mtime)
            except OSError:
                return 0.0
        files = sorted(files, key=_safe_mtime, reverse=True)[: int(max_files)]
    records: List[Dict[str, Any]] = []
    alerts: List[Dict[str, Any]] = []
    staged_handoffs: List[Dict[str, Any]] = []

    warn_count = 0
    critical_count = 0
    runaway_monitor_count = 0
    cold_cache_stale_count = 0

    for tf in files:
        scan = _scan_transcript_tail(tf, max_bytes=_TAIL_MAX_BYTES)
        if "error" in scan:
            continue

        convo_id = _conversation_id_for_transcript(tf)
        latest_tokens = int(scan["latest_tokens"])
        observed_turns = int(scan["observed_turns"])
        polling_calls = int(scan["read_board_calls"]) + int(scan["swarm_wait_calls"])
        swarm_monitor_hits = int(scan["swarm_monitor_hits"])
        age_minutes = round(max(0.0, (now_epoch - float(scan["mtime"])) / 60.0), 2) if scan["mtime"] > 0 else 0.0

        reasons: List[str] = []
        severity = "ok"

        if latest_tokens >= int(context_critical_tokens):
            severity = "critical"
            reasons.append(
                f"Active context {latest_tokens:,} tokens crossed critical threshold ({int(context_critical_tokens):,})."
            )
        elif latest_tokens >= int(context_warn_tokens):
            severity = "warn"
            reasons.append(
                f"Active context {latest_tokens:,} tokens crossed warn threshold ({int(context_warn_tokens):,})."
            )

        runaway_monitor = bool(
            (swarm_monitor_hits > 0 and (observed_turns >= int(monitor_turn_limit) or polling_calls >= 6))
            or polling_calls >= 10
            or (observed_turns >= int(monitor_turn_limit) and polling_calls >= 3)
        )
        if runaway_monitor:
            runaway_monitor_count += 1
            if observed_turns >= int(monitor_turn_limit) or polling_calls >= int(monitor_turn_limit):
                severity = "critical"
            elif severity == "ok":
                severity = "warn"
            reasons.append(
                f"Runaway swarm_monitor/polling activity detected (turns={observed_turns}, "
                f"read_board={scan['read_board_calls']}, swarm_wait={scan['swarm_wait_calls']})."
            )

        cold_cache_stale = bool(
            latest_tokens >= int(context_warn_tokens) and age_minutes >= float(stale_minutes)
        )
        if cold_cache_stale:
            cold_cache_stale_count += 1
            if severity == "ok":
                severity = "warn"
            reasons.append(
                f"Cold-cache stale high-context thread ({latest_tokens:,} tokens, idle {age_minutes:.1f} min >= {stale_minutes} min)."
            )

        if severity == "critical":
            critical_count += 1
        elif severity == "warn":
            warn_count += 1

        staged_path: Optional[str] = None
        if stage_handoff and severity in ("warn", "critical"):
            from . import handoff

            watchdog_dir = resolved_omni_home / "watchdog"
            watchdog_dir.mkdir(parents=True, exist_ok=True)
            h_res = handoff.generate_phase_handoff(
                goal=f"Watchdog phase handoff for conversation {convo_id}",
                completed_phase=f"Automated watchdog scan flagged severity={severity} ({latest_tokens:,} tokens).",
                settled=[f"Conversation {convo_id} reached {latest_tokens:,} tokens (turns={observed_turns})."],
                dead_ends=(
                    ["Do not keep polling in runaway swarm_monitor / read_board / swarm_wait loops."]
                    if runaway_monitor
                    else None
                ),
                checks=[f"Watchdog reasons: {' '.join(reasons)}"],
                next_step="Open a fresh conversation using this staged handoff and terminate any idle swarm monitors.",
                tokens_used=latest_tokens,
                output_dir=watchdog_dir,
                dry_run=False,
                max_words=handoff.HARD_WORD_CAP,
            )
            staged_path = str(h_res.get("handoff_path") or h_res.get("output_path") or "")
            staged_handoffs.append(
                {
                    "conversation_id": convo_id,
                    "severity": severity,
                    "path": staged_path,
                    "word_count": int(h_res.get("word_count", 0)),
                }
            )

        entry: Dict[str, Any] = {
            "conversation_id": convo_id,
            "path": str(tf),
            "file_size": int(scan["file_size"]),
            "bytes_scanned": int(scan["bytes_scanned"]),
            "latest_tokens": latest_tokens,
            "observed_turns": observed_turns,
            "read_board_calls": int(scan["read_board_calls"]),
            "swarm_wait_calls": int(scan["swarm_wait_calls"]),
            "swarm_monitor_hits": swarm_monitor_hits,
            "age_minutes": age_minutes,
            "runaway_monitor": runaway_monitor,
            "cold_cache_stale": cold_cache_stale,
            "severity": severity,
            "reasons": reasons,
            "staged_handoff_path": staged_path,
        }
        records.append(entry)
        if severity in ("warn", "critical"):
            alerts.append(
                {
                    "conversation_id": convo_id,
                    "severity": severity,
                    "latest_tokens": latest_tokens,
                    "runaway_monitor": runaway_monitor,
                    "cold_cache_stale": cold_cache_stale,
                    "reasons": reasons,
                    "staged_handoff_path": staged_path,
                }
            )

    return {
        "ok": True,
        "brain_dir": str(brain_path),
        "brain_dir_exists": brain_path.exists(),
        "scanned_count": len(records),
        "warn_count": warn_count,
        "critical_count": critical_count,
        "runaway_monitor_count": runaway_monitor_count,
        "cold_cache_stale_count": cold_cache_stale_count,
        "thresholds": {
            "context_warn_tokens": int(context_warn_tokens),
            "context_critical_tokens": int(context_critical_tokens),
            "monitor_turn_limit": int(monitor_turn_limit),
            "stale_minutes": int(stale_minutes),
            "tail_bytes": _TAIL_MAX_BYTES,
        },
        "transcripts": records,
        "alerts": alerts,
        "staged_handoffs": staged_handoffs,
    }


def _select_mcp_surfaces(
    clients: Union[str, Sequence[str]],
    home: Path,
    mcp_paths: Dict[str, Path],
) -> List[str]:
    tokens = _normalize_client_tokens(clients)
    if tokens == ["auto"]:
        found = [
            sid
            for sid in JSON_MCP_SURFACES
            if mcp_paths[_SURFACE_TO_PROFILE_KEY[sid]].is_file()
            or (sid == "antigravity" and ((home / ".gemini" / "antigravity").exists() or (home / ".gemini" / "config").exists()))
            or (sid == "claude-code" and (home / ".claude").exists())
            or (sid == "gemini-cli" and (home / ".gemini").exists())
            or (sid == "cursor" and (home / ".cursor").exists())
            or (sid == "opencode" and (mcp_paths["opencode"].parent.exists()))
            or (sid == "claude-desktop" and (mcp_paths["claude_desktop"].parent.exists()))
        ]
        return found if found else ["antigravity"]

    selected: List[str] = []
    for tok in tokens:
        if tok == "all":
            for sid in JSON_MCP_SURFACES:
                if sid not in selected:
                    selected.append(sid)
            continue
        if tok == "auto":
            for sid in _select_mcp_surfaces(("auto",), home, mcp_paths):
                if sid not in selected:
                    selected.append(sid)
            continue
        canonical = _SURFACE_ALIASES.get(tok)
        if canonical is None:
            raise ValueError(f"Unknown surface/client '{tok}'. Supported: {', '.join(ALL_SURFACES)}, auto, all")
        if canonical not in selected:
            selected.append(canonical)
    return selected


def _wire_native_mcp_servers(
    clients: Union[str, Sequence[str]],
    *,
    home: Path,
    backup_dir: Path,
    profile: str,
    dry_run: bool,
) -> Dict[str, Any]:
    from . import setup_wizard

    mcp_paths = mcp_profiles.detect_client_config_paths(home_dir=home)
    try:
        targets = _select_mcp_surfaces(clients, home, mcp_paths)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}

    compact_default = bool(mcp_profiles.BASE_PROFILES[profile]["default_compact_gateway"])
    native_defs = setup_wizard._build_native_registry_servers(compact=compact_default)
    resolved_prof = mcp_profiles.resolve_profile_servers(
        profile,
        all_configured=NATIVE_MCP_SERVERS,
        compact_gateway=compact_default,
    )
    enabled_native = set(resolved_prof["enabled"])

    actions: List[Dict[str, Any]] = []
    for sid in targets:
        if sid not in JSON_MCP_SURFACES:
            prof_key = _SURFACE_TO_PROFILE_KEY.get(sid)
            cfg_path = mcp_paths[prof_key] if prof_key else home / ".openhands" / "config.toml"
            actions.append(
                {
                    "client": sid,
                    "config_path": str(cfg_path),
                    "config_existed": cfg_path.is_file(),
                    "format": cfg_path.suffix.lstrip(".") or "toml",
                    "changed": False,
                    "status": "skipped-non-json",
                    "added_servers": [],
                    "preserved_servers": [],
                    "backup_path": None,
                    "notes": [f"Non-JSON surface '{sid}' left untouched to preserve user config."],
                }
            )
            continue

        cfg_path = mcp_paths[_SURFACE_TO_PROFILE_KEY[sid]]
        existed = cfg_path.is_file()
        original: Dict[str, Any] = {}
        if existed:
            try:
                loaded = json.loads(cfg_path.read_text(encoding="utf-8", errors="replace"))
                if isinstance(loaded, dict):
                    original = loaded
            except Exception as exc:
                actions.append(
                    {
                        "client": sid,
                        "config_path": str(cfg_path),
                        "config_existed": existed,
                        "format": "json",
                        "changed": False,
                        "status": "skipped-invalid-json",
                        "added_servers": [],
                        "preserved_servers": [],
                        "backup_path": None,
                        "notes": [f"Skipped invalid JSON config: {exc}"],
                    }
                )
                continue

        updated = copy.deepcopy(original)
        root_key = "mcp" if (sid == "opencode" and "mcp" in updated) else "mcpServers"
        if not isinstance(updated.get(root_key), dict):
            updated[root_key] = {}
        servers: Dict[str, Any] = updated[root_key]

        added_servers: List[str] = []
        preserved_servers: List[str] = sorted(servers.keys())

        for srv_name in NATIVE_MCP_SERVERS:
            if srv_name in servers:
                continue
            spec = native_defs[srv_name]
            entry: Dict[str, Any] = {
                "command": spec["command"],
                "args": list(spec["args"]),
                "disabled": srv_name not in enabled_native,
            }
            if spec.get("env"):
                entry["env"] = dict(spec["env"])
            servers[srv_name] = entry
            added_servers.append(srv_name)

        changed = updated != original
        raw_status = "unchanged" if not changed else ("added" if not existed else "updated")
        backup_path: Optional[str] = None
        if changed and not dry_run:
            if existed:
                backup_path = _backup_file(cfg_path, backup_dir)
            _atomic_write_json(cfg_path, updated)

        notes: List[str] = []
        if added_servers:
            notes.append(f"Added native MCP server(s): {', '.join(added_servers)}")
        if preserved_servers:
            notes.append(f"Preserved {len(preserved_servers)} existing MCP server(s)")
        if changed and dry_run:
            notes.append("Dry-run: no files modified")

        actions.append(
            {
                "client": sid,
                "config_path": str(cfg_path),
                "config_existed": existed,
                "format": "json",
                "changed": changed,
                "status": f"planned-{raw_status}" if dry_run and changed else raw_status,
                "added_servers": added_servers,
                "preserved_servers": preserved_servers,
                "backup_path": backup_path,
                "notes": notes,
            }
        )

    return {
        "ok": True,
        "dry_run": bool(dry_run),
        "profile": profile,
        "servers": list(NATIVE_MCP_SERVERS),
        "actions": actions,
    }


def _filter_clients_for_subset(
    clients: Union[str, Sequence[str]],
    allowed_subset: Sequence[str],
) -> Tuple[str, ...]:
    tokens = _normalize_client_tokens(clients)
    if tokens == ["auto"]:
        return ("auto",)
    if tokens == ["all"]:
        return ("all",)
    chosen: List[str] = []
    for tok in tokens:
        if tok in ("auto", "all"):
            if tok not in chosen:
                chosen.append(tok)
            continue
        canonical = _SURFACE_ALIASES.get(tok)
        if canonical is None:
            raise ValueError(f"Unknown surface/client '{tok}'. Supported: {', '.join(ALL_SURFACES)}, auto, all")
        if canonical in allowed_subset and canonical not in chosen:
            chosen.append(canonical)
    return tuple(chosen)


def wire_all_surfaces(
    clients: Union[str, Sequence[str]] = ("auto",),
    *,
    config_root: Optional[Union[str, Path]] = None,
    workspace_root: Optional[Union[str, Path]] = None,
    omni_home: Optional[Union[str, Path]] = None,
    profile: str = "core-coding",
    dry_run: bool = False,
    include_mcp: bool = True,
    include_hooks: bool = True,
    include_rules: bool = True,
    include_skills: bool = False,
    include_permissions: Optional[bool] = None,
    permission_profile: Optional[str] = None,
) -> Dict[str, Any]:
    """One-command idempotent adapter wiring hooks, discipline rules, native MCP servers, permissions, and optional skills."""
    prof_key = (profile or "core-coding").strip().lower()
    if prof_key not in mcp_profiles.BASE_PROFILES:
        return {
            "ok": False,
            "error": f"Unknown profile '{profile}'. Valid: {', '.join(mcp_profiles.BASE_PROFILES)}",
        }

    home = Path(config_root).expanduser() if config_root is not None else Path.home()
    resolved_omni_home = Path(omni_home).expanduser() if omni_home is not None else get_omni_home()
    backup_dir = home / ".omni-wire-backups" if config_root is not None else resolved_omni_home / "backups"

    if not dry_run:
        ensure_omni_dirs(resolved_omni_home)

    hooks_res: Optional[Dict[str, Any]] = None
    if include_hooks:
        try:
            hook_clients = _filter_clients_for_subset(clients, guard.SUPPORTED_HOOK_CLIENTS)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        if hook_clients:
            hooks_res = guard.install_guard_hooks(
                clients=hook_clients,
                config_root=config_root,
                dry_run=dry_run,
                all_events=True,
            )
        else:
            hooks_res = {"ok": True, "dry_run": bool(dry_run), "clients": [], "actions": []}

    rules_res: Optional[Dict[str, Any]] = None
    if include_rules:
        try:
            rule_clients = _filter_clients_for_subset(clients, RULE_TARGETS)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        if rule_clients:
            rules_res = sync_discipline_rules(
                config_root=config_root,
                workspace_root=workspace_root,
                dry_run=dry_run,
                clients=rule_clients,
            )
        else:
            rules_res = {"ok": True, "dry_run": bool(dry_run), "clients": [], "actions": []}

    mcp_res: Optional[Dict[str, Any]] = None
    if include_mcp:
        mcp_res = _wire_native_mcp_servers(
            clients,
            home=home,
            backup_dir=backup_dir,
            profile=prof_key,
            dry_run=dry_run,
        )
        if not mcp_res.get("ok"):
            return {"ok": False, "error": mcp_res.get("error", "MCP wiring failed")}

    skills_res: Optional[Dict[str, Any]] = None
    if include_skills:
        try:
            from . import starter_skills

            skill_clients = _filter_clients_for_subset(clients, ("gemini-cli", "claude-code", "codex"))
            if skill_clients in (("auto",), ("all",)):
                resolved_skill_clients: Tuple[str, ...] = ("gemini-cli", "claude-code", "codex")
            else:
                resolved_skill_clients = skill_clients
            fn = starter_skills.install_starter_skills
            sig = inspect.signature(fn)
            kwargs: Dict[str, Any] = {
                "target_dir": resolved_omni_home / "skills",
                "dry_run": dry_run,
            }
            if "clients" in sig.parameters:
                kwargs["clients"] = resolved_skill_clients
            if "config_root" in sig.parameters and config_root is not None:
                kwargs["config_root"] = Path(config_root).expanduser()
            if "pack" in sig.parameters:
                kwargs["pack"] = "full"
            skills_res = fn(**kwargs)
        except Exception as exc:
            skills_res = {"ok": False, "error": f"starter_skills unavailable: {exc}"}

    discovery = discover_surfaces(config_root=config_root, workspace_root=workspace_root)

    perms_res: Optional[Dict[str, Any]] = None
    should_sync_perms = include_permissions
    if should_sync_perms is None:
        try:
            from . import config as omni_config

            loaded_cfg = omni_config.load_config(omni_home=resolved_omni_home, apply_env=True)
            should_sync_perms = bool((loaded_cfg.get("permissions") or {}).get("auto_sync_on_wire", True))
        except Exception:
            should_sync_perms = True

    if should_sync_perms:
        try:
            from . import permissions as omni_permissions

            perms_res = omni_permissions.sync_permissions(
                profile=permission_profile,
                targets="auto",
                config_root=config_root,
                omni_home=resolved_omni_home,
                dry_run=dry_run,
            )
        except Exception as exc:
            perms_res = {"ok": False, "error": f"permissions sync failed: {exc}"}

    overall_ok = all(
        res.get("ok", True)
        for res in (hooks_res, rules_res, mcp_res, skills_res, perms_res)
        if isinstance(res, dict)
    )

    return {
        "ok": overall_ok,
        "dry_run": bool(dry_run),
        "profile": prof_key,
        "config_root": str(home),
        "omni_home": str(resolved_omni_home),
        "hooks": hooks_res,
        "rules": rules_res,
        "mcp": mcp_res,
        "skills": skills_res,
        "permissions": perms_res,
        "discovery": discovery,
    }


def _build_parser() -> argparse.ArgumentParser:
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output.")

    parser = argparse.ArgumentParser(
        prog="omni-wire",
        parents=[shared],
        description="Cross-surface auto-wiring, discipline rule sync, and desktop/swarm watchdog.",
    )
    sub = parser.add_subparsers(dest="command")

    p_disc = sub.add_parser("discover", parents=[shared], help="Discover all 9 AI coding surfaces and wiring state.")
    p_disc.add_argument("--config-root", default=None, dest="config_root", help="Override home root for isolated runs.")
    p_disc.add_argument("--workspace", default=None, dest="workspace_root", help="Optional workspace root.")

    p_wire = sub.add_parser("wire-all", parents=[shared], help="Idempotently wire hooks, rules, and native MCP servers.")
    p_wire.add_argument("--clients", default="auto", help="Target clients: auto, all, or comma-separated list.")
    p_wire.add_argument(
        "--profile",
        choices=list(mcp_profiles.BASE_PROFILES.keys()),
        default="core-coding",
        help="MCP profile for native server enablement.",
    )
    p_wire.add_argument("--config-root", default=None, dest="config_root")
    p_wire.add_argument("--workspace", default=None, dest="workspace_root")
    p_wire.add_argument("--omni-home", default=None, dest="omni_home")
    p_wire.add_argument("--dry-run", action="store_true", dest="dry_run")
    p_wire.add_argument("--no-mcp", action="store_true", dest="no_mcp")
    p_wire.add_argument("--no-hooks", action="store_true", dest="no_hooks")
    p_wire.add_argument("--no-rules", action="store_true", dest="no_rules")
    p_wire.add_argument("--no-permissions", action="store_true", dest="no_permissions")
    p_wire.add_argument("--permission-profile", default=None, dest="permission_profile")
    p_wire.add_argument("--include-skills", action="store_true", dest="include_skills")

    p_rules = sub.add_parser("sync-rules", parents=[shared], help="Sync compact discipline & precision/linguistics rules.")
    p_rules.add_argument("--clients", default="auto", help="Target clients: auto, all, or comma-separated list.")
    p_rules.add_argument("--config-root", default=None, dest="config_root")
    p_rules.add_argument("--workspace", default=None, dest="workspace_root")
    p_rules.add_argument("--dry-run", action="store_true", dest="dry_run")
    p_rules.add_argument("--no-precision", action="store_true", dest="no_precision")

    p_wd = sub.add_parser("watchdog", parents=[shared], help="Scan conversation transcripts for context & swarm issues.")
    p_wd.add_argument("--brain-dir", default=None, dest="brain_dir")
    p_wd.add_argument("--warn-tokens", type=int, default=150000, dest="context_warn_tokens")
    p_wd.add_argument("--critical-tokens", type=int, default=180000, dest="context_critical_tokens")
    p_wd.add_argument("--monitor-turn-limit", type=int, default=50, dest="monitor_turn_limit")
    p_wd.add_argument("--stale-minutes", type=int, default=15, dest="stale_minutes")
    p_wd.add_argument("--stage-handoff", action="store_true", dest="stage_handoff")
    p_wd.add_argument("--omni-home", default=None, dest="omni_home")

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    configure_utf8_stdio()
    raw_argv = list(sys.argv[1:] if argv is None else argv)

    # Delegate `omni-wire config ...` cleanly to omni_suite.config CLI
    if raw_argv and raw_argv[0] == "config":
        from . import config as omni_config

        return omni_config.main(raw_argv[1:], prog="omni-wire config")

    # Delegate `omni-wire handoff ...` cleanly to omni_suite.handoff CLI
    if raw_argv and raw_argv[0] == "handoff":
        from . import handoff as omni_handoff

        return omni_handoff.main(raw_argv[1:])

    # Delegate `omni-wire permissions ...` cleanly to omni_suite.permissions CLI
    if raw_argv and raw_argv[0] == "permissions":
        from . import permissions as omni_permissions

        return omni_permissions.main(raw_argv[1:])

    parser = _build_parser()
    args = parser.parse_args(raw_argv)

    if not args.command:
        parser.print_help()
        return 0

    if args.command == "discover":
        res = discover_surfaces(config_root=args.config_root, workspace_root=args.workspace_root)
    elif args.command == "wire-all":
        res = wire_all_surfaces(
            clients=args.clients,
            config_root=args.config_root,
            workspace_root=args.workspace_root,
            omni_home=args.omni_home,
            profile=args.profile,
            dry_run=bool(args.dry_run),
            include_mcp=not bool(args.no_mcp),
            include_hooks=not bool(args.no_hooks),
            include_rules=not bool(args.no_rules),
            include_skills=bool(args.include_skills),
            include_permissions=False if bool(getattr(args, "no_permissions", False)) else None,
            permission_profile=getattr(args, "permission_profile", None),
        )
    elif args.command == "sync-rules":
        res = sync_discipline_rules(
            config_root=args.config_root,
            workspace_root=args.workspace_root,
            dry_run=bool(args.dry_run),
            clients=args.clients,
            include_precision=not bool(getattr(args, "no_precision", False)),
        )
    elif args.command == "watchdog":
        res = inspect_context_and_swarm_health(
            brain_dir=args.brain_dir,
            context_warn_tokens=int(args.context_warn_tokens),
            context_critical_tokens=int(args.context_critical_tokens),
            monitor_turn_limit=int(args.monitor_turn_limit),
            stale_minutes=int(args.stale_minutes),
            stage_handoff=bool(args.stage_handoff),
            omni_home=args.omni_home,
        )
    else:
        parser.print_help()
        return 0

    if args.as_json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        if not res.get("ok", True):
            print(f"omni-wire error: {res.get('error', 'unknown error')}", file=sys.stderr)
        elif args.command == "discover":
            print(
                f"[omni-wire discover] surfaces={res['total_surfaces']} "
                f"installed={res['installed_count']} hooks={res['hooks_wired_count']} "
                f"rules={res['rules_synced_count']}"
            )
            for s in res["surfaces"]:
                print(
                    f"  - {s['id']}: installed={s['installed']} "
                    f"hooks={s['hooks_wired']} rules={s['rules_synced']} "
                    f"mcps={len(s['mcp_servers_configured'])}"
                )
        elif args.command == "watchdog":
            print(
                f"[omni-wire watchdog] scanned={res['scanned_count']} "
                f"warn={res['warn_count']} critical={res['critical_count']} "
                f"runaway_monitors={res['runaway_monitor_count']} "
                f"cold_cache_stale={res['cold_cache_stale_count']}"
            )
            for alert in res["alerts"]:
                print(f"  - [{alert['severity'].upper()}] {alert['conversation_id']}: {'; '.join(alert['reasons'])}")
        else:
            print(json.dumps(res, indent=2, ensure_ascii=False))

    return 0 if res.get("ok", True) else 1


__all__ = [
    "DISCIPLINE_MARKER_BEGIN",
    "DISCIPLINE_MARKER_END",
    "PRECISION_MARKER_BEGIN",
    "PRECISION_MARKER_END",
    "ALL_SURFACES",
    "RULE_TARGETS",
    "JSON_MCP_SURFACES",
    "NATIVE_MCP_SERVERS",
    "render_discipline_rules",
    "render_precision_and_linguistics_rules",
    "discover_surfaces",
    "sync_discipline_rules",
    "inspect_context_and_swarm_health",
    "wire_all_surfaces",
    "main",
]

if __name__ == "__main__":
    raise SystemExit(main())
