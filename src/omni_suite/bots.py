"""Persistent AI Employee Roster, Per-Bot Model Router, Anywhere Context Inbox & Playbooks (``omni-bots``).

Pure Python >=3.10 standard library only. Zero hardcoded user paths or PII.

Provides a vendor-independent, MIT-licensed architecture for running named
persistent AI teammates ("bots / employees") locally:
1. **Named Persistent Bot Roster**: Each bot owns an isolated directory under
   ``$OMNI_HOME/bots/<slug>/`` with its profile, append-only memory log
   (``memory.jsonl``), and task/context inbox (``inbox.jsonl``).
2. **Per-Bot Model & Subscription-First Router**: Bind any bot independently to
   any provider/model (signed-in CLIs ``claude``, ``codex``, ``agy``, ``gemini``,
   ``opencode``, local servers/weights, or explicitly authorized APIs) while
   failing closed on paid API fallback by default.
3. **Anywhere Context Drop**: Send text, file pointers (SHA-256 + ``~``-normalized
   paths), or workspace snippets from CLI, Explorer drop, clipboard, chat, or
   cron directly into any bot's persistent inbox with zero-PII scrubbing.
4. **Decoupled MIT Playbook Catalog**: 12 built-in, engine-agnostic playbooks
   for PR watching, code review, research dossiers, release engineering,
   game-dev validation, workspace triage, and daily briefings.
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
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import configure_utf8_stdio, ensure_omni_dirs
from .forge import discover_subscription_routes, slugify
from .lineage import sanitize_path_display, sanitize_text

BILLING_POLICIES: Tuple[str, ...] = ("subscription_first", "local_only", "allow_paid_api")
INBOX_CHANNELS: Tuple[str, ...] = ("cli", "file_drop", "clipboard", "chat", "webhook", "cron")

BUILT_IN_PLAYBOOKS: Tuple[Dict[str, Any], ...] = (
    {
        "id": "pr-watch-digest",
        "name": "PR Watch & CI Triage",
        "category": "engineering",
        "recommended_role": "pr-watcher",
        "description": "Monitor pull requests, failing CI runs, and review threads; emit concise actionable fix briefs.",
        "triggers": ["pr", "github", "ci", "review", "digest"],
        "steps": [
            "List open PRs and failed checks via `gh pr status` / `gh run list`.",
            "Group failures by root cause and affected files.",
            "Emit a bounded triage digest with exact failing commands and suggested minimal fixes.",
        ],
    },
    {
        "id": "release-changelog-ship",
        "name": "Release Engineering & Changelog",
        "category": "devops",
        "recommended_role": "release-manager",
        "description": "Audit git diff since last tag, verify privacy/tests, bump semantic version, and draft release notes.",
        "triggers": ["release", "changelog", "tag", "publish", "version"],
        "steps": [
            "Inspect commits and changed files since latest git tag.",
            "Run privacy audit, unit/integration suite, and clean build smoke check.",
            "Generate structured Keep-a-Changelog release notes and tag verification checklist.",
        ],
    },
    {
        "id": "multi-model-consensus",
        "name": "Multi-Model Peer Review",
        "category": "engineering",
        "recommended_role": "reviewer",
        "description": "Route architecture specs or diffs across independent model families using signed-in subscriptions first.",
        "triggers": ["consensus", "peer", "review", "audit", "codex", "claude"],
        "steps": [
            "Package exact diff, invariants, and test evidence with zero credentials.",
            "Consult an independent subscription peer (Claude / Codex / Gemini).",
            "Synthesize P0/P1/P2 findings and add regression tests for each confirmed bug.",
        ],
    },
    {
        "id": "anywhere-context-triage",
        "name": "Anywhere Context Drop & File Triage",
        "category": "productivity",
        "recommended_role": "personal-chief",
        "description": "Ingest dropped files, logs, or clipboard snippets from any directory and route them into structured actions.",
        "triggers": ["drop", "anywhere", "clipboard", "file", "summarize", "inbox"],
        "steps": [
            "Hash and inspect dropped file metadata without executing untrusted payloads.",
            "Classify intent (bug log, spec, dataset, media, doc) and extract key facts.",
            "Route follow-up tasks to the best specialist bot in the roster.",
        ],
    },
    {
        "id": "daily-ops-briefing",
        "name": "Daily Engineering & System Briefing",
        "category": "ops",
        "recommended_role": "ops-automator",
        "description": "Compile active repo status, background jobs, disk/CPU/network health, and open tasks into one morning brief.",
        "triggers": ["daily", "briefing", "morning", "ops", "status", "health"],
        "steps": [
            "Check local services, git worktrees, and open task ledgers.",
            "Flag stalled background jobs or high-context sessions nearing 150K tokens.",
            "Emit a <=25-line prioritized action brief.",
        ],
    },
    {
        "id": "research-dossier-builder",
        "name": "Evidence-Backed Research Dossier",
        "category": "research",
        "recommended_role": "researcher",
        "description": "Synthesize primary documentation, benchmarks, and codebase evidence into a cited decision memo.",
        "triggers": ["research", "dossier", "compare", "benchmark", "docs"],
        "steps": [
            "Gather primary docs and local codebase evidence first.",
            "Separate confirmed observations, assumptions, and unknowns explicitly.",
            "Deliver a decision matrix with concrete tradeoffs and next checks.",
        ],
    },
    {
        "id": "bug-repro-regression",
        "name": "Failing-First Bug Repro & Fix",
        "category": "engineering",
        "recommended_role": "engineer",
        "description": "Reproduce a defect with a failing baseline test, apply the smallest scoped fix, and verify in a fresh process.",
        "triggers": ["bug", "fix", "repro", "regression", "debug", "tdd"],
        "steps": [
            "Write an isolated regression test confirming `baseline.exit != 0`.",
            "Apply the minimal root-cause patch with bad-input guards.",
            "Re-run from a fresh process and record the Omni-Method receipt.",
        ],
    },
    {
        "id": "gamedev-asset-build-gate",
        "name": "Game-Dev Asset & Build Validator",
        "category": "creative",
        "recommended_role": "gamedev-director",
        "description": "Validate 2D/3D asset budgets, naming conventions, fixed-timestep tests, and headless engine builds.",
        "triggers": ["gamedev", "unity", "godot", "unreal", "blender", "sprite", "asset"],
        "steps": [
            "Audit mesh/texture/audio budgets and naming prefixes.",
            "Run headless unit and deterministic simulation checks.",
            "Report frame-time/VRAM deltas and asset lint violations.",
        ],
    },
    {
        "id": "cloud-infra-watchdog",
        "name": "Cloud & Service Health Watchdog",
        "category": "cloud",
        "recommended_role": "ops-automator",
        "description": "Verify GitHub Actions, Cloudflare (`cf` default / `wrangler` when configured), Firebase, and local tunnels.",
        "triggers": ["cloud", "cloudflare", "firebase", "github", "tunnel", "watchdog"],
        "steps": [
            "Probe local servers and remote endpoints read-only.",
            "Check Cloudflare using `cf` unless a project wrangler config exists.",
            "Surface drift or failed deployments without mutating live prod silently.",
        ],
    },
    {
        "id": "dependency-hygiene-audit",
        "name": "Dependency & License Hygiene Audit",
        "category": "security",
        "recommended_role": "reviewer",
        "description": "Inspect pinned dependencies, outdated packages, secret leaks, and license compatibility across repos.",
        "triggers": ["dependency", "license", "security", "audit", "sbom", "upgrade"],
        "steps": [
            "Run public privacy/secret audit and lockfile checks.",
            "Flag unpinned dependencies, known CVEs, and license mismatches.",
            "Stage minimal, test-verified version bumps.",
        ],
    },
    {
        "id": "test-suite-pruner",
        "name": "Flaky & Redundant Test Auditor",
        "category": "engineering",
        "recommended_role": "engineer",
        "description": "Identify slow, flaky, or sleep-dependent tests and convert them to fast deterministic checks.",
        "triggers": ["test", "flaky", "prune", "pytest", "unittest", "speed"],
        "steps": [
            "Profile test durations and flag wall-clock sleeps or external flakiness.",
            "Replace brittle timing waits with deterministic fixtures.",
            "Verify full suite passes twice consecutively with identical results.",
        ],
    },
    {
        "id": "knowledge-memory-curator",
        "name": "Cross-Agent Memory & Kinship Curator",
        "category": "productivity",
        "recommended_role": "personal-chief",
        "description": "Distill verified lessons from completed tasks into shared Omni-Memory and lineage pointers.",
        "triggers": ["memory", "knowledge", "curate", "lineage", "lessons"],
        "steps": [
            "Recall recent ancestor/sibling digests via `omni-lineage recall`.",
            "Deduplicate and redact secrets/PII before saving.",
            "Persist durable verified architecture lessons to shared memory.",
        ],
    },
)

DEFAULT_STARTER_BOTS: Tuple[Dict[str, Any], ...] = (
    {
        "slug": "engineer",
        "name": "Omni Engineer",
        "role": "Full-stack implementation, debugging, and fresh-process verification specialist.",
        "provider": "auto",
        "model": "auto",
        "effort": "high",
        "playbooks": ["bug-repro-regression", "test-suite-pruner"],
    },
    {
        "slug": "reviewer",
        "name": "Omni Reviewer",
        "role": "Independent code review, P0/P1/P2 audit, and dependency/license hygiene specialist.",
        "provider": "codex",
        "model": "auto",
        "effort": "high",
        "playbooks": ["multi-model-consensus", "dependency-hygiene-audit"],
    },
    {
        "slug": "researcher",
        "name": "Omni Researcher",
        "role": "Primary-source documentation synthesis, benchmarking, and architecture comparison.",
        "provider": "claude",
        "model": "auto",
        "effort": "medium",
        "playbooks": ["research-dossier-builder", "knowledge-memory-curator"],
    },
    {
        "slug": "ops-automator",
        "name": "Omni Ops",
        "role": "Daily briefings, release pipelines, local servers, tunnels, and cloud health monitoring.",
        "provider": "agy",
        "model": "auto",
        "effort": "medium",
        "playbooks": ["daily-ops-briefing", "release-changelog-ship", "cloud-infra-watchdog"],
    },
    {
        "slug": "personal-chief",
        "name": "Omni Anywhere Inbox",
        "role": "Default catch-all teammate for anywhere context drops, file triage, and routing.",
        "provider": "auto",
        "model": "auto",
        "effort": "medium",
        "playbooks": ["anywhere-context-triage", "knowledge-memory-curator"],
    },
)


def _utc_now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _atomic_write_json(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(payload, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        os.replace(tmp_name, path)
    finally:
        if os.path.exists(tmp_name):
            try:
                os.unlink(tmp_name)
            except OSError:
                pass


def _load_bot_fleet_config(
    *,
    config_path: Optional[Path] = None,
    omni_home: Optional[Path] = None,
) -> Dict[str, Any]:
    defaults: Dict[str, Any] = {
        "enabled": True,
        "default_billing_policy": "subscription_first",
        "default_provider": "auto",
        "default_model": "auto",
        "max_concurrent_bots": 4,
        "inbox_max_items": 200,
        "memory_max_entries": 500,
        "auto_route_by_task": True,
        "allow_anywhere_context_drop": True,
        "require_omni_method_receipt": True,
    }
    try:
        from . import config as omni_config

        loaded = omni_config.load_config(
            config_path=config_path,
            omni_home=omni_home,
            apply_env=True,
            include_sources=False,
        )
        section = loaded.get("bot_fleet", {}) if isinstance(loaded, dict) else {}
        if isinstance(section, dict):
            merged = dict(defaults)
            merged.update(section)
            return merged
    except Exception:
        pass
    return defaults


def _bots_root(omni_home: Optional[Path] = None) -> Path:
    root = ensure_omni_dirs(omni_home)["home"] / "bots"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _roster_path(omni_home: Optional[Path] = None) -> Path:
    return _bots_root(omni_home) / "roster.json"


def _load_roster(omni_home: Optional[Path] = None) -> Dict[str, Any]:
    rp = _roster_path(omni_home)
    if rp.is_file():
        try:
            data = json.loads(rp.read_text(encoding="utf-8", errors="replace"))
            if isinstance(data, dict) and isinstance(data.get("bots"), dict):
                return data
        except Exception:
            pass
    return {"schema_version": "omni-bots/1.0", "updated_at": _utc_now_iso(), "bots": {}}


def _save_roster(roster: Dict[str, Any], omni_home: Optional[Path] = None) -> Path:
    roster["updated_at"] = _utc_now_iso()
    rp = _roster_path(omni_home)
    _atomic_write_json(rp, roster)
    return rp


def seed_starter_roster(*, omni_home: Optional[Path] = None, overwrite: bool = False) -> Dict[str, Any]:
    """Ensure the 5 default decoupled starter AI employees exist in the local roster."""
    roster = _load_roster(omni_home)
    added: List[str] = []
    for spec in DEFAULT_STARTER_BOTS:
        slug = spec["slug"]
        if slug in roster["bots"] and not overwrite:
            continue
        res = create_bot(
            name=spec["name"],
            role=spec["role"],
            slug=slug,
            provider=spec["provider"],
            model=spec["model"],
            effort=spec["effort"],
            playbooks=spec["playbooks"],
            omni_home=omni_home,
            overwrite=overwrite,
        )
        if res.get("ok"):
            added.append(slug)
    return {"ok": True, "seeded": added, "total_bots": len(_load_roster(omni_home)["bots"])}


def create_bot(
    *,
    name: str,
    role: str,
    slug: Optional[str] = None,
    provider: str = "auto",
    model: str = "auto",
    effort: str = "medium",
    billing_policy: Optional[str] = None,
    workspace: Optional[str] = None,
    playbooks: Optional[Sequence[str]] = None,
    schedule_cron: str = "",
    omni_home: Optional[Path] = None,
    config_path: Optional[Path] = None,
    overwrite: bool = False,
) -> Dict[str, Any]:
    """Create or update a persistent named AI employee with isolated memory & inbox."""
    cfg = _load_bot_fleet_config(config_path=config_path, omni_home=omni_home)
    if not cfg.get("enabled", True):
        return {"ok": False, "error": "bot_fleet is disabled by policy."}

    clean_name = sanitize_text(name, max_lines=1, max_chars=80)
    clean_role = sanitize_text(role, max_lines=3, max_chars=260)
    if not clean_name or not clean_role:
        return {"ok": False, "error": "Both bot name and role are required."}

    bot_slug = slugify(slug or clean_name)
    policy = billing_policy or str(cfg.get("default_billing_policy", "subscription_first"))
    if policy not in BILLING_POLICIES:
        return {"ok": False, "error": f"Invalid billing_policy '{policy}'. Valid: {', '.join(BILLING_POLICIES)}"}

    roster = _load_roster(omni_home)
    if bot_slug in roster["bots"] and not overwrite:
        return {"ok": False, "error": f"Bot '{bot_slug}' already exists. Pass overwrite=True to update."}

    bot_dir = _bots_root(omni_home) / bot_slug
    bot_dir.mkdir(parents=True, exist_ok=True)
    ws_clean = sanitize_text(workspace or "", max_lines=1, max_chars=180)
    valid_pb_ids = {pb["id"] for pb in BUILT_IN_PLAYBOOKS}
    pb_list = [str(p).strip() for p in (playbooks or []) if str(p).strip() in valid_pb_ids]

    profile = {
        "slug": bot_slug,
        "name": clean_name,
        "role": clean_role,
        "provider": (provider or str(cfg.get("default_provider", "auto"))).strip().lower(),
        "model": (model or str(cfg.get("default_model", "auto"))).strip(),
        "effort": (effort or "medium").strip().lower(),
        "billing_policy": policy,
        "workspace": ws_clean,
        "playbooks": pb_list,
        "schedule_cron": sanitize_text(schedule_cron, max_lines=1, max_chars=64),
        "created_at": roster["bots"].get(bot_slug, {}).get("created_at") or _utc_now_iso(),
        "updated_at": _utc_now_iso(),
        "bot_dir": sanitize_path_display(bot_dir),
    }
    _atomic_write_json(bot_dir / "profile.json", profile)
    for fname in ("memory.jsonl", "inbox.jsonl"):
        fp = bot_dir / fname
        if not fp.exists():
            fp.write_text("", encoding="utf-8")

    roster["bots"][bot_slug] = profile
    _save_roster(roster, omni_home)
    return {"ok": True, "bot": profile}


def list_bots(*, omni_home: Optional[Path] = None, auto_seed: bool = False) -> Dict[str, Any]:
    roster = _load_roster(omni_home)
    if auto_seed and not roster["bots"]:
        seed_starter_roster(omni_home=omni_home)
        roster = _load_roster(omni_home)
    items = [roster["bots"][k] for k in sorted(roster["bots"].keys())]
    return {"ok": True, "count": len(items), "bots": items}


def delete_bot(bot_slug: str, *, omni_home: Optional[Path] = None, purge_files: bool = False) -> Dict[str, Any]:
    slug = slugify(bot_slug)
    roster = _load_roster(omni_home)
    if slug not in roster["bots"]:
        return {"ok": False, "error": f"Unknown bot '{bot_slug}'."}
    roster["bots"].pop(slug, None)
    _save_roster(roster, omni_home)
    if purge_files:
        bdir = _bots_root(omni_home) / slug
        if bdir.is_dir():
            shutil.rmtree(bdir, ignore_errors=True)
    return {"ok": True, "deleted": slug, "purged_files": bool(purge_files)}


def route_bot_model(
    bot_slug: str,
    *,
    provider: Optional[str] = None,
    model: Optional[str] = None,
    effort: Optional[str] = None,
    billing_policy: Optional[str] = None,
    home_dir: Optional[Path] = None,
    omni_home: Optional[Path] = None,
    config_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Resolve (and optionally update) a bot's model route honoring subscription-first / fail-closed billing."""
    slug = slugify(bot_slug)
    roster = _load_roster(omni_home)
    if slug not in roster["bots"]:
        return {"ok": False, "error": f"Unknown bot '{bot_slug}'."}

    bot = dict(roster["bots"][slug])
    mutated = False
    if provider is not None:
        bot["provider"] = provider.strip().lower()
        mutated = True
    if model is not None:
        bot["model"] = model.strip()
        mutated = True
    if effort is not None:
        bot["effort"] = effort.strip().lower()
        mutated = True
    if billing_policy is not None:
        if billing_policy not in BILLING_POLICIES:
            return {"ok": False, "error": f"Invalid billing_policy '{billing_policy}'."}
        bot["billing_policy"] = billing_policy
        mutated = True

    if mutated:
        bot["updated_at"] = _utc_now_iso()
        roster["bots"][slug] = bot
        _save_roster(roster, omni_home)
        _atomic_write_json(_bots_root(omni_home) / slug / "profile.json", bot)

    routes = discover_subscription_routes(home_dir=home_dir, omni_home=omni_home, config_path=config_path)
    active_subs = routes.get("active_subscription_clis", [])
    pref_prov = bot["provider"]
    policy = bot["billing_policy"]

    selected_route = ""
    route_kind = ""
    blocked_reason = None

    if pref_prov in ("auto", ""):
        if active_subs:
            selected_route = active_subs[0]
            route_kind = "cli_subscription"
        elif policy == "allow_paid_api":
            selected_route = "openai_compatible_api"
            route_kind = "paid_api"
        else:
            blocked_reason = "No active subscription CLI detected and paid API fallback is disabled (fail-closed)."
    elif pref_prov in ("claude", "codex", "agy", "gemini", "opencode"):
        if pref_prov in active_subs:
            selected_route = pref_prov
            route_kind = "cli_subscription"
        elif active_subs and policy == "subscription_first":
            selected_route = active_subs[0]
            route_kind = "cli_subscription_fallback"
        elif policy == "allow_paid_api":
            selected_route = f"{pref_prov}_api"
            route_kind = "paid_api"
        else:
            blocked_reason = f"Requested subscription CLI '{pref_prov}' is not active and paid API fallback is disabled."
    elif pref_prov in ("ollama", "lmstudio", "local"):
        selected_route = pref_prov
        route_kind = "local_server"
    else:
        if policy == "allow_paid_api":
            selected_route = pref_prov
            route_kind = "paid_api"
        else:
            blocked_reason = f"Provider '{pref_prov}' requires paid API authorization (billing_policy='{policy}')."

    return {
        "ok": blocked_reason is None,
        "bot": slug,
        "requested_provider": pref_prov,
        "requested_model": bot["model"],
        "effort": bot["effort"],
        "billing_policy": policy,
        "selected_route": selected_route or None,
        "route_kind": route_kind or None,
        "active_subscription_clis": active_subs,
        "blocked_reason": blocked_reason,
    }


def drop_context(
    bot_slug: str,
    *,
    text: str = "",
    files: Optional[Sequence[str]] = None,
    channel: str = "cli",
    tags: Optional[Sequence[str]] = None,
    omni_home: Optional[Path] = None,
    config_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Drop sanitized text or file pointers from anywhere into a bot's persistent inbox."""
    cfg = _load_bot_fleet_config(config_path=config_path, omni_home=omni_home)
    if not cfg.get("allow_anywhere_context_drop", True):
        return {"ok": False, "error": "Anywhere context drop is disabled by policy."}

    slug = slugify(bot_slug)
    roster = _load_roster(omni_home)
    if slug not in roster["bots"]:
        return {"ok": False, "error": f"Unknown bot '{bot_slug}'."}

    ch = channel if channel in INBOX_CHANNELS else "cli"
    clean_text = sanitize_text(text, max_lines=6, max_chars=800)
    file_entries: List[Dict[str, Any]] = []
    for raw_f in (files or []):
        fp = Path(str(raw_f)).expanduser()
        if not fp.exists():
            file_entries.append({"path": sanitize_path_display(fp), "exists": False})
            continue
        sha = ""
        size = 0
        if fp.is_file():
            size = fp.stat().st_size
            h = hashlib.sha256()
            with fp.open("rb") as fh:
                for chunk in iter(lambda: fh.read(65536), b""):
                    h.update(chunk)
            sha = h.hexdigest()[:16]
        file_entries.append(
            {
                "path": sanitize_path_display(fp),
                "exists": True,
                "is_dir": fp.is_dir(),
                "bytes": size,
                "sha256": sha,
            }
        )

    if not clean_text and not file_entries:
        return {"ok": False, "error": "Provide text or at least one file path to drop."}

    item = {
        "id": hashlib.sha256(f"{slug}|{_utc_now_iso()}|{clean_text}|{len(file_entries)}".encode("utf-8")).hexdigest()[:12],
        "timestamp": _utc_now_iso(),
        "channel": ch,
        "text": clean_text,
        "files": file_entries,
        "tags": [sanitize_text(str(t), max_lines=1, max_chars=32) for t in (tags or []) if str(t).strip()][:8],
        "status": "queued",
        "untrusted_data": True,
    }
    inbox_path = _bots_root(omni_home) / slug / "inbox.jsonl"
    existing_lines: List[str] = []
    if inbox_path.is_file():
        existing_lines = [ln for ln in inbox_path.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()]
    max_items = max(10, int(cfg.get("inbox_max_items", 200)))
    existing_lines.append(json.dumps(item, ensure_ascii=False))
    trimmed = existing_lines[-max_items:]
    inbox_path.write_text("\n".join(trimmed) + "\n", encoding="utf-8", newline="\n")
    return {"ok": True, "bot": slug, "item": item, "inbox_count": len(trimmed)}


def read_inbox(bot_slug: str, *, limit: int = 20, omni_home: Optional[Path] = None) -> Dict[str, Any]:
    slug = slugify(bot_slug)
    inbox_path = _bots_root(omni_home) / slug / "inbox.jsonl"
    if not inbox_path.is_file():
        return {"ok": True, "bot": slug, "count": 0, "items": []}
    items: List[Dict[str, Any]] = []
    for ln in inbox_path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not ln.strip():
            continue
        try:
            items.append(json.loads(ln))
        except Exception:
            continue
    cap = max(1, int(limit))
    return {"ok": True, "bot": slug, "count": len(items), "items": items[-cap:]}


def append_bot_memory(
    bot_slug: str,
    note: str,
    *,
    kind: str = "lesson",
    omni_home: Optional[Path] = None,
    config_path: Optional[Path] = None,
) -> Dict[str, Any]:
    slug = slugify(bot_slug)
    roster = _load_roster(omni_home)
    if slug not in roster["bots"]:
        return {"ok": False, "error": f"Unknown bot '{bot_slug}'."}
    cfg = _load_bot_fleet_config(config_path=config_path, omni_home=omni_home)
    clean_note = sanitize_text(note, max_lines=4, max_chars=400)
    if not clean_note:
        return {"ok": False, "error": "Memory note cannot be empty."}
    entry = {
        "timestamp": _utc_now_iso(),
        "kind": sanitize_text(kind, max_lines=1, max_chars=24) or "lesson",
        "note": clean_note,
        "sha256": hashlib.sha256(clean_note.encode("utf-8")).hexdigest()[:16],
    }
    mem_path = _bots_root(omni_home) / slug / "memory.jsonl"
    lines = [ln for ln in mem_path.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()] if mem_path.is_file() else []
    max_entries = max(20, int(cfg.get("memory_max_entries", 500)))
    lines.append(json.dumps(entry, ensure_ascii=False))
    trimmed = lines[-max_entries:]
    mem_path.write_text("\n".join(trimmed) + "\n", encoding="utf-8", newline="\n")
    return {"ok": True, "bot": slug, "entry": entry, "memory_count": len(trimmed)}


def list_playbooks(*, category: Optional[str] = None, query: str = "") -> Dict[str, Any]:
    cat = (category or "").strip().lower()
    q_tokens = set(re.findall(r"[a-z0-9]+", query.lower())) if query else set()
    matched: List[Tuple[int, Dict[str, Any]]] = []
    for pb in BUILT_IN_PLAYBOOKS:
        if cat and pb["category"] != cat:
            continue
        if q_tokens:
            hay = f"{pb['id']} {pb['name']} {pb['description']} {' '.join(pb['triggers'])}".lower()
            overlap = len(q_tokens & set(re.findall(r"[a-z0-9]+", hay)))
            if overlap == 0:
                continue
            matched.append((overlap, dict(pb)))
        else:
            matched.append((1, dict(pb)))
    matched.sort(key=lambda pair: (-pair[0], pair[1]["id"]))
    items = [pb for _, pb in matched]
    return {"ok": True, "count": len(items), "playbooks": items}


def dispatch_bot_task(
    bot_slug: str,
    prompt: str,
    *,
    dry_run: bool = True,
    timeout: int = 90,
    home_dir: Optional[Path] = None,
    omni_home: Optional[Path] = None,
    config_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Plan (or execute via signed-in CLI argv, never shell=True) a task on a named bot."""
    route = route_bot_model(
        bot_slug,
        home_dir=home_dir,
        omni_home=omni_home,
        config_path=config_path,
    )
    if not route.get("ok"):
        return route
    cli = str(route.get("selected_route") or "")
    clean_prompt = sanitize_text(prompt, max_lines=10, max_chars=2000)
    if not clean_prompt:
        return {"ok": False, "error": "Task prompt is required."}

    cli_bin = shutil.which(cli) if cli in ("claude", "codex", "agy", "gemini", "opencode") else None
    argv: List[str] = []
    if cli == "claude" and cli_bin:
        argv = [cli_bin, "-p", "--output-format", "text"]
    elif cli == "agy" and cli_bin:
        argv = [cli_bin, "-p", clean_prompt, "--output-format", "json"]
    elif cli == "codex" and cli_bin:
        argv = [cli_bin, "exec", clean_prompt]
    elif cli == "gemini" and cli_bin:
        argv = [cli_bin, "-p", clean_prompt]

    if dry_run or not argv:
        return {
            "ok": True,
            "dry_run": True,
            "bot": route["bot"],
            "selected_route": cli,
            "route_kind": route["route_kind"],
            "argv_preview": argv,
            "prompt_sha256": hashlib.sha256(clean_prompt.encode("utf-8")).hexdigest()[:16],
        }

    stdin_data = clean_prompt if cli == "claude" else None
    proc = subprocess.run(
        argv,
        input=stdin_data,
        capture_output=True,
        text=True,
        timeout=max(10, int(timeout)),
        check=False,
    )
    return {
        "ok": proc.returncode == 0,
        "dry_run": False,
        "bot": route["bot"],
        "selected_route": cli,
        "exit_code": proc.returncode,
        "stdout": (proc.stdout or "")[:4000],
        "stderr": (proc.stderr or "")[:1000],
    }


def plan_docker_sandbox(
    bot_slug: str,
    *,
    workspace: Optional[str] = None,
    command: Optional[Sequence[str]] = None,
    image: str = "python:3.12-slim",
    network: str = "none",
    cpus: str = "2.0",
    memory: str = "2g",
    pids_limit: int = 128,
    read_only_workspace: bool = True,
    dry_run: bool = True,
    timeout: int = 120,
    omni_home: Optional[Path] = None,
) -> Dict[str, Any]:
    """Plan (or run when ``dry_run=False``) an isolated local Docker sandbox for a bot task.

    Clean-room stdlib implementation using strict argv (never shell=True), bounded CPU/RAM/PIDs,
    ``--network none`` default, and non-root / read-only root filesystem hygiene.
    """
    slug = slugify(bot_slug)
    roster = _load_roster(omni_home)
    if slug not in roster["bots"]:
        return {"ok": False, "error": f"Unknown bot '{bot_slug}'."}

    net_mode = str(network or "none").strip().lower()
    if net_mode not in ("none", "bridge"):
        return {"ok": False, "error": f"Unsupported sandbox network '{network}'. Allowed: none, bridge."}
    clean_img = sanitize_text(image, max_lines=1, max_chars=128)
    if not clean_img or not re.match(r"^[A-Za-z0-9._/@:-]+$", clean_img):
        return {"ok": False, "error": f"Invalid container image identifier: {image!r}"}

    ws_path = Path(workspace).expanduser().resolve() if workspace else Path.cwd().resolve()
    if not ws_path.exists():
        return {"ok": False, "error": f"Workspace path does not exist: {workspace}"}
    mount_mode = "ro" if read_only_workspace else "rw"
    docker_bin = shutil.which("docker")
    cmd_args = [str(x) for x in (command or ["python3", "--version"]) if str(x).strip()]

    argv: List[str] = [
        docker_bin or "docker",
        "run",
        "--rm",
        "--read-only",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        f"--network={net_mode}",
        f"--cpus={str(cpus).strip()}",
        f"--memory={str(memory).strip()}",
        f"--pids-limit={max(16, int(pids_limit))}",
        "--tmpfs",
        "/tmp:rw,noexec,nosuid,size=256m",  # nosec: B108
        "-v",
        f"{ws_path}:/workspace:{mount_mode}",
        "-w",
        "/workspace",
        clean_img,
        *cmd_args,
    ]

    if dry_run:
        return {
            "ok": True,
            "dry_run": True,
            "bot": slug,
            "docker_available": bool(docker_bin),
            "image": clean_img,
            "network": net_mode,
            "workspace": sanitize_path_display(ws_path),
            "workspace_mode": mount_mode,
            "argv": argv,
        }

    if not docker_bin:
        return {
            "ok": False,
            "dry_run": False,
            "bot": slug,
            "docker_available": False,
            "error": "Docker CLI not found in PATH. Install Docker Desktop / Engine or run with dry_run=True.",
        }

    proc = subprocess.run(
        argv,
        capture_output=True,
        text=True,
        timeout=max(10, int(timeout)),
        check=False,
    )
    return {
        "ok": proc.returncode == 0,
        "dry_run": False,
        "bot": slug,
        "docker_available": True,
        "image": clean_img,
        "network": net_mode,
        "exit_code": proc.returncode,
        "stdout": (proc.stdout or "")[:4000],
        "stderr": (proc.stderr or "")[:1000],
    }


def _usage_ledger_path(omni_home: Optional[Path] = None) -> Path:
    return _bots_root(omni_home) / "usage.jsonl"


def record_usage(
    bot_slug: str,
    *,
    provider: str,
    model: str = "auto",
    input_tokens: int = 0,
    output_tokens: int = 0,
    cached_tokens: int = 0,
    billing_class: str = "subscription",
    estimated_usd: float = 0.0,
    omni_home: Optional[Path] = None,
) -> Dict[str, Any]:
    """Append a local per-bot, per-provider usage/cost entry to ``$OMNI_HOME/bots/usage.jsonl``."""
    slug = slugify(bot_slug)
    bclass = str(billing_class or "subscription").strip().lower()
    if bclass not in ("subscription", "local", "paid_api"):
        return {"ok": False, "error": f"Invalid billing_class '{billing_class}'. Allowed: subscription, local, paid_api."}

    in_tok = max(0, int(input_tokens))
    out_tok = max(0, int(output_tokens))
    cache_tok = max(0, int(cached_tokens))
    usd = 0.0 if bclass in ("subscription", "local") else max(0.0, round(float(estimated_usd), 6))

    entry = {
        "timestamp": _utc_now_iso(),
        "bot": slug,
        "provider": sanitize_text(provider, max_lines=1, max_chars=48).lower() or "unknown",
        "model": sanitize_text(model, max_lines=1, max_chars=96) or "auto",
        "input_tokens": in_tok,
        "output_tokens": out_tok,
        "cached_tokens": cache_tok,
        "total_tokens": in_tok + out_tok,
        "billing_class": bclass,
        "estimated_usd": usd,
    }
    path = _usage_ledger_path(omni_home)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return {"ok": True, "entry": entry, "ledger_path": sanitize_path_display(path)}


def usage_summary(
    *,
    bot_slug: Optional[str] = None,
    provider: Optional[str] = None,
    omni_home: Optional[Path] = None,
) -> Dict[str, Any]:
    """Aggregate local per-provider and per-bot token/cost totals from ``usage.jsonl``."""
    path = _usage_ledger_path(omni_home)
    filter_bot = slugify(bot_slug) if bot_slug else None
    filter_prov = provider.strip().lower() if provider else None

    entries: List[Dict[str, Any]] = []
    if path.is_file():
        for ln in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if not ln.strip():
                continue
            try:
                rec = json.loads(ln)
            except Exception:
                continue
            if not isinstance(rec, dict):
                continue
            if filter_bot and rec.get("bot") != filter_bot:
                continue
            if filter_prov and rec.get("provider") != filter_prov:
                continue
            entries.append(rec)

    by_provider: Dict[str, Dict[str, Any]] = {}
    by_bot: Dict[str, Dict[str, Any]] = {}
    tot_in = tot_out = tot_cache = 0
    tot_usd = 0.0

    for rec in entries:
        p = str(rec.get("provider") or "unknown")
        b = str(rec.get("bot") or "unknown")
        it = int(rec.get("input_tokens") or 0)
        ot = int(rec.get("output_tokens") or 0)
        ct = int(rec.get("cached_tokens") or 0)
        usd = float(rec.get("estimated_usd") or 0.0)
        tot_in += it
        tot_out += ot
        tot_cache += ct
        tot_usd += usd

        for bucket, key in ((by_provider, p), (by_bot, b)):
            row = bucket.setdefault(
                key,
                {"events": 0, "input_tokens": 0, "output_tokens": 0, "cached_tokens": 0, "estimated_usd": 0.0},
            )
            row["events"] += 1
            row["input_tokens"] += it
            row["output_tokens"] += ot
            row["cached_tokens"] += ct
            row["estimated_usd"] = round(row["estimated_usd"] + usd, 6)

    cache_hit_pct = round((tot_cache / tot_in) * 100.0, 2) if tot_in > 0 else 0.0
    return {
        "ok": True,
        "events": len(entries),
        "totals": {
            "input_tokens": tot_in,
            "output_tokens": tot_out,
            "cached_tokens": tot_cache,
            "total_tokens": tot_in + tot_out,
            "cache_hit_pct": cache_hit_pct,
            "estimated_usd": round(tot_usd, 6),
        },
        "by_provider": by_provider,
        "by_bot": by_bot,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    configure_utf8_stdio()
    parser = argparse.ArgumentParser(
        prog="omni-bots",
        description="Persistent AI Employee Roster, Per-Bot Model Router, Anywhere Inbox & Playbooks.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_ros = sub.add_parser("roster", help="List persistent AI employees (optionally seed defaults).")
    p_ros.add_argument("--seed", action="store_true")
    p_ros.add_argument("--json", action="store_true", dest="as_json")

    p_cr = sub.add_parser("create", help="Create a named persistent AI employee.")
    p_cr.add_argument("name")
    p_cr.add_argument("--role", required=True)
    p_cr.add_argument("--slug", default=None)
    p_cr.add_argument("--provider", default="auto")
    p_cr.add_argument("--model", default="auto")
    p_cr.add_argument("--effort", default="medium")
    p_cr.add_argument("--billing-policy", default=None, choices=BILLING_POLICIES)
    p_cr.add_argument("--playbooks", default="")
    p_cr.add_argument("--overwrite", action="store_true")
    p_cr.add_argument("--json", action="store_true", dest="as_json")

    p_rt = sub.add_parser("route", help="Inspect or update a bot's model route.")
    p_rt.add_argument("bot")
    p_rt.add_argument("--provider", default=None)
    p_rt.add_argument("--model", default=None)
    p_rt.add_argument("--effort", default=None)
    p_rt.add_argument("--billing-policy", default=None, choices=BILLING_POLICIES)
    p_rt.add_argument("--json", action="store_true", dest="as_json")

    p_dr = sub.add_parser("drop", help="Drop text or file pointers into a bot's anywhere inbox.")
    p_dr.add_argument("bot")
    p_dr.add_argument("--text", default="")
    p_dr.add_argument("--file", action="append", default=[])
    p_dr.add_argument("--channel", default="cli", choices=INBOX_CHANNELS)
    p_dr.add_argument("--json", action="store_true", dest="as_json")

    p_in = sub.add_parser("inbox", help="Read a bot's queued inbox items.")
    p_in.add_argument("bot")
    p_in.add_argument("--limit", type=int, default=20)
    p_in.add_argument("--json", action="store_true", dest="as_json")

    p_pb = sub.add_parser("playbooks", help="List or search decoupled MIT bot playbooks.")
    p_pb.add_argument("--category", default=None)
    p_pb.add_argument("--query", default="")
    p_pb.add_argument("--json", action="store_true", dest="as_json")

    p_run = sub.add_parser("run", help="Plan or dispatch a task on a bot via subscription-first CLI.")
    p_run.add_argument("bot")
    p_run.add_argument("prompt")
    p_run.add_argument("--execute", action="store_true")
    p_run.add_argument("--json", action="store_true", dest="as_json")

    p_sb = sub.add_parser("sandbox", help="Plan or run a local Docker sandbox for a bot workspace.")
    p_sb.add_argument("bot")
    p_sb.add_argument("--workspace", default=None)
    p_sb.add_argument("--image", default="python:3.12-slim")
    p_sb.add_argument("--network", default="none", choices=("none", "bridge"))
    p_sb.add_argument("--cpus", default="2.0")
    p_sb.add_argument("--memory", default="2g")
    p_sb.add_argument("--rw", action="store_true")
    p_sb.add_argument("--execute", action="store_true")
    p_sb.add_argument("--json", action="store_true", dest="as_json")

    p_usg = sub.add_parser("usage", help="Record or summarize per-provider local bot usage and costs.")
    p_usg.add_argument("--record", action="store_true")
    p_usg.add_argument("--bot", default=None)
    p_usg.add_argument("--provider", default=None)
    p_usg.add_argument("--model", default="auto")
    p_usg.add_argument("--input-tokens", type=int, default=0)
    p_usg.add_argument("--output-tokens", type=int, default=0)
    p_usg.add_argument("--cached-tokens", type=int, default=0)
    p_usg.add_argument("--billing-class", default="subscription", choices=("subscription", "local", "paid_api"))
    p_usg.add_argument("--usd", type=float, default=0.0)
    p_usg.add_argument("--json", action="store_true", dest="as_json")

    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.command == "roster":
        res = list_bots(auto_seed=args.seed)
    elif args.command == "create":
        pbs = [p.strip() for p in args.playbooks.split(",") if p.strip()]
        res = create_bot(
            name=args.name,
            role=args.role,
            slug=args.slug,
            provider=args.provider,
            model=args.model,
            effort=args.effort,
            billing_policy=args.billing_policy,
            playbooks=pbs,
            overwrite=args.overwrite,
        )
    elif args.command == "route":
        res = route_bot_model(
            args.bot,
            provider=args.provider,
            model=args.model,
            effort=args.effort,
            billing_policy=args.billing_policy,
        )
    elif args.command == "drop":
        res = drop_context(args.bot, text=args.text, files=args.file, channel=args.channel)
    elif args.command == "inbox":
        res = read_inbox(args.bot, limit=args.limit)
    elif args.command == "playbooks":
        res = list_playbooks(category=args.category, query=args.query)
    elif args.command == "sandbox":
        res = plan_docker_sandbox(
            args.bot,
            workspace=args.workspace,
            image=args.image,
            network=args.network,
            cpus=args.cpus,
            memory=args.memory,
            read_only_workspace=not args.rw,
            dry_run=not args.execute,
        )
    elif args.command == "usage":
        if args.record:
            res = record_usage(
                args.bot or "personal-chief",
                provider=args.provider or "auto",
                model=args.model,
                input_tokens=args.input_tokens,
                output_tokens=args.output_tokens,
                cached_tokens=args.cached_tokens,
                billing_class=args.billing_class,
                estimated_usd=args.usd,
            )
        else:
            res = usage_summary(bot_slug=args.bot, provider=args.provider)
    else:
        res = dispatch_bot_task(args.bot, args.prompt, dry_run=not args.execute)

    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0 if res.get("ok", False) else 1


def schedule_bot_routine(
    bot_slug: str,
    routine_id: str,
    schedule_cron: str,
    prompt: str,
    *,
    omni_home: Optional[Path] = None,
    enabled: bool = True,
) -> Dict[str, Any]:
    """Attach a declarative scheduled routine to a persistent bot directory."""
    slug = slugify(bot_slug)
    roster = _load_roster(omni_home)
    if slug not in roster.get("bots", {}):
        return {"ok": False, "error": f"Unknown bot '{bot_slug}'."}
    bot_dir = _bots_root(omni_home) / slug
    bot_dir.mkdir(parents=True, exist_ok=True)
    rpath = bot_dir / "routines.json"
    routines: List[Dict[str, Any]] = []
    if rpath.is_file():
        try:
            loaded = json.loads(rpath.read_text(encoding="utf-8"))
            raw_list = loaded.get("routines") if isinstance(loaded, dict) else loaded
            if isinstance(raw_list, list):
                routines = [r for r in raw_list if isinstance(r, dict) and r.get("routine_id") != routine_id]
        except (OSError, json.JSONDecodeError):
            routines = []
    entry = {
        "routine_id": str(routine_id).strip(),
        "schedule_cron": str(schedule_cron).strip(),
        "prompt": sanitize_text(prompt, max_lines=3, max_chars=260),
        "enabled": bool(enabled),
        "updated_at": _utc_now_iso(),
    }
    routines.append(entry)
    _atomic_write_json(rpath, {"routines": routines})
    return {"ok": True, "bot": slug, "routine": entry, "routines_path": sanitize_path_display(rpath)}


def build_context_drop_launcher_contract(
    bot_slug: str,
    *,
    channels: Sequence[str] = INBOX_CHANNELS,
    omni_home: Optional[Path] = None,
) -> Dict[str, Any]:
    """Emit a declarative zero-PII context-drop launcher contract for a persistent bot."""
    slug = slugify(bot_slug)
    bot_dir = _bots_root(omni_home) / slug
    return {
        "ok": True,
        "schema_version": "omni-context-drop/1.0",
        "bot": slug,
        "bot_dir": sanitize_path_display(bot_dir),
        "channels": list(channels),
        "cli_command_template": f'omni-bots drop {slug} --channel {{channel}} --text "{{text}}" --file "{{path}}" --json',
        "invariants": {
            "zero_pii_redaction": True,
            "isolated_bot_directory": True,
            "no_auto_exec": True,
        },
    }


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
