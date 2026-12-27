"""Bundled MIT-licensed starter skills pack and manager (``omni-skills``).

Reads bundled ``SKILL.md`` playbooks from ``omni_suite/data/skills/``, supports
keyword search, YAML frontmatter verification, and safe idempotent installation
into ``$OMNI_HOME/skills`` and popular agent client skill directories.

Pure Python >=3.10 standard library only. Zero hardcoded user paths.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from . import configure_utf8_stdio, get_omni_home

CLIENT_SKILL_RELPATHS: Dict[str, Tuple[str, ...]] = {
    "gemini-cli": (".gemini", "skills"),
    "claude-code": (".claude", "skills"),
    "codex": (".codex", "skills"),
    "antigravity": (".gemini", "antigravity", "skills"),
    "cursor": (".cursor", "skills"),
    "opencode": (".config", "opencode", "skills"),
    "openhands": (".openhands", "skills"),
}

_CLIENT_ALIASES: Dict[str, str] = {
    "gemini": "gemini-cli",
    "gemini-cli": "gemini-cli",
    "gemini_cli": "gemini-cli",
    "claude": "claude-code",
    "claude-code": "claude-code",
    "claude_code": "claude-code",
    "codex": "codex",
    "antigravity": "antigravity",
    "cursor": "cursor",
    "opencode": "opencode",
    "openhands": "openhands",
}

CORE_SKILL_NAMES: Tuple[str, ...] = (
    "omni-cua-safety",
    "omni-gateway-workflow",
    "omni-mcp-fleet-doctor",
    "omni-memory-and-todos",
    "omni-multi-agent-collab",
    "omni-safety-guard",
    "omni-token-efficiency",
    "omni-web-extraction-tiers",
)

_TOKEN_RE = re.compile(r"[a-z0-9]+")
_FRONTMATTER_KEY_RE = re.compile(r"^([A-Za-z0-9_-]+)\s*:\s*(.*)$")
_SKILL_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,63}$")
_CATEGORY_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")


def get_bundled_skills_dir() -> Path:
    """Return the package-relative directory containing bundled starter skills."""
    return Path(__file__).resolve().parent / "data" / "skills"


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


def _strip_yaml_quotes(value: str) -> str:
    val = value.strip()
    if len(val) >= 2 and ((val[0] == '"' and val[-1] == '"') or (val[0] == "'" and val[-1] == "'")):
        return val[1:-1].strip()
    return val


def parse_skill_frontmatter(text: str) -> Tuple[Dict[str, str], str, List[str]]:
    """Parse YAML ``---`` frontmatter from a ``SKILL.md`` document.

    Returns ``(metadata, body, errors)``.
    """
    errors: List[str] = []
    normalized = text.lstrip("\ufeff")
    lines = normalized.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, normalized, ["Missing opening YAML frontmatter delimiter '---'"]

    closing_idx: Optional[int] = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            closing_idx = idx
            break

    if closing_idx is None:
        return {}, normalized, ["Missing closing YAML frontmatter delimiter '---'"]

    meta: Dict[str, str] = {}
    fm_lines = lines[1:closing_idx]
    idx = 0
    while idx < len(fm_lines):
        raw_line = fm_lines[idx]
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            idx += 1
            continue
        match = _FRONTMATTER_KEY_RE.match(raw_line)
        if not match:
            errors.append(f"Invalid frontmatter line {idx + 2}: {raw_line.strip()[:80]}")
            idx += 1
            continue
        key = match.group(1).strip().lower()
        val = match.group(2).strip()
        if val in (">", "|", ">-", "|-"):
            block_lines: List[str] = []
            idx += 1
            while idx < len(fm_lines):
                next_line = fm_lines[idx]
                if next_line.startswith((" ", "\t")) or not next_line.strip():
                    block_lines.append(next_line.strip())
                    idx += 1
                else:
                    break
            joiner = "\n" if val.startswith("|") else " "
            meta[key] = joiner.join(part for part in block_lines if part).strip()
            continue
        if val == "":
            list_items: List[str] = []
            lookahead = idx + 1
            while lookahead < len(fm_lines):
                next_line = fm_lines[lookahead]
                next_stripped = next_line.strip()
                if not next_stripped:
                    lookahead += 1
                    continue
                if next_stripped.startswith("- "):
                    list_items.append(_strip_yaml_quotes(next_stripped[2:].strip()))
                    lookahead += 1
                else:
                    break
            if list_items:
                meta[key] = ", ".join(item for item in list_items if item)
                idx = lookahead
                continue
        meta[key] = _strip_yaml_quotes(val)
        idx += 1

    body = "\n".join(lines[closing_idx + 1 :]).strip()
    return meta, body, errors


def _format_yaml_scalar(value: str) -> str:
    single_line = " ".join((value or "").split()).strip()
    if not single_line:
        return '""'
    needs_quotes = (
        ": " in single_line
        or single_line.endswith(":")
        or " #" in single_line
        or single_line[0] in ("#", "-", "?", ":", "{", "}", "[", "]", ",", "&", "*", "!", "|", ">", "'", '"', "%", "@", "`")
    )
    if needs_quotes:
        escaped = single_line.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'
    return single_line


_TRIGGER_STOP_WORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "in",
        "into",
        "is",
        "it",
        "of",
        "on",
        "or",
        "that",
        "the",
        "this",
        "to",
        "use",
        "using",
        "with",
        "without",
        "via",
        "omni",
    }
)


def _parse_trigger_list(raw: str) -> List[str]:
    text = (raw or "").strip()
    if not text:
        return []
    if text.startswith("[") and text.endswith("]"):
        text = text[1:-1].strip()
    items: List[str] = []
    seen: set[str] = set()
    for part in text.split(","):
        cleaned = _strip_yaml_quotes(part.strip())
        if not cleaned:
            continue
        low = cleaned.lower()
        if low not in seen:
            seen.add(low)
            items.append(cleaned)
    return items


def _load_skill_record(skill_md: Path) -> Dict[str, Any]:
    raw_bytes = skill_md.read_bytes()
    text = raw_bytes.decode("utf-8", errors="replace")
    meta, body, _ = parse_skill_frontmatter(text)
    name = meta.get("name") or skill_md.parent.name
    description = meta.get("description", "")
    raw_cat = (meta.get("category") or "").strip().lower()
    if not raw_cat:
        raw_cat = "core" if name in CORE_SKILL_NAMES else "general"
    triggers: List[str] = []
    seen_trigs: set[str] = set()
    for fm_key in ("triggers", "keywords"):
        for trig in _parse_trigger_list(meta.get(fm_key, "")):
            low = trig.lower()
            if low not in seen_trigs:
                seen_trigs.add(low)
                triggers.append(trig)
    return {
        "name": name,
        "description": description,
        "category": raw_cat,
        "triggers": triggers,
        "bytes": len(raw_bytes),
        "path": str(skill_md),
        "_content": text,
        "_body": body,
    }


def list_starter_skills(category: Optional[str] = None) -> List[Dict[str, Any]]:
    """Return metadata for bundled starter skills under ``data/skills/*/SKILL.md``,
    optionally filtered by ``category``.
    """
    skills_dir = get_bundled_skills_dir()
    if not skills_dir.is_dir():
        return []

    cat_filter = (category or "").strip().lower()
    if cat_filter == "all":
        cat_filter = ""

    records: List[Dict[str, Any]] = []
    for skill_md in sorted(skills_dir.glob("*/SKILL.md")):
        if not skill_md.is_file():
            continue
        rec = _load_skill_record(skill_md)
        if cat_filter and rec["category"] != cat_filter:
            continue
        records.append(
            {
                "name": rec["name"],
                "description": rec["description"],
                "category": rec["category"],
                "bytes": rec["bytes"],
                "path": rec["path"],
            }
        )
    records.sort(key=lambda item: item["name"])
    return records


def read_starter_skill(name: str) -> Dict[str, Any]:
    """Read a bundled starter skill by exact name."""
    target = str(name or "").strip()
    if not target:
        return {"ok": False, "error": "Skill name is required."}
    if "/" in target or "\\" in target or ".." in target:
        return {"ok": False, "error": f"Invalid skill name '{target}'."}

    skills_dir = get_bundled_skills_dir()
    candidate = skills_dir / target / "SKILL.md"
    if candidate.is_file():
        rec = _load_skill_record(candidate)
        return {
            "ok": True,
            "name": rec["name"],
            "description": rec["description"],
            "category": rec["category"],
            "bytes": rec["bytes"],
            "path": rec["path"],
            "content": rec["_content"],
            "body": rec["_body"],
        }

    # Fallback lookup by frontmatter name
    if skills_dir.is_dir():
        for skill_md in sorted(skills_dir.glob("*/SKILL.md")):
            rec = _load_skill_record(skill_md)
            if rec["name"].lower() == target.lower():
                return {
                    "ok": True,
                    "name": rec["name"],
                    "description": rec["description"],
                    "category": rec["category"],
                    "bytes": rec["bytes"],
                    "path": rec["path"],
                    "content": rec["_content"],
                    "body": rec["_body"],
                }

    available = [item["name"] for item in list_starter_skills()]
    return {
        "ok": False,
        "error": f"Starter skill '{target}' not found. Available: {', '.join(available)}",
    }


def _tokenize(text: str) -> List[str]:
    return _TOKEN_RE.findall((text or "").lower())


def search_starter_skills(
    query: str,
    limit: int = 10,
    *,
    category: Optional[str] = None,
) -> Dict[str, Any]:
    """Search bundled starter skills using BM25 scoring across name, description, and body."""
    skills_dir = get_bundled_skills_dir()
    cap = max(1, int(limit))
    if not skills_dir.is_dir():
        return {"ok": True, "query": query, "count": 0, "total_matches": 0, "skills": []}

    cat_filter = (category or "").strip().lower()
    if cat_filter == "all":
        cat_filter = ""

    docs: List[Dict[str, Any]] = []
    for skill_md in sorted(skills_dir.glob("*/SKILL.md")):
        if not skill_md.is_file():
            continue
        rec = _load_skill_record(skill_md)
        if cat_filter and rec["category"] != cat_filter:
            continue
        t_name = _tokenize(rec["name"])
        t_desc = _tokenize(rec["description"])
        t_body = _tokenize(rec["_body"])
        docs.append(
            {
                "rec": rec,
                "t_name": t_name,
                "t_desc": t_desc,
                "t_body": t_body,
                "c_name": Counter(t_name),
                "c_desc": Counter(t_desc),
                "c_body": Counter(t_body),
                "dl": max(1.0, 3.0 * len(t_name) + 2.0 * len(t_desc) + float(len(t_body))),
            }
        )

    query_tokens = _tokenize(query)
    if not query_tokens:
        items = [
            {
                "name": d["rec"]["name"],
                "description": d["rec"]["description"],
                "category": d["rec"]["category"],
                "bytes": d["rec"]["bytes"],
                "path": d["rec"]["path"],
                "score": 1.0,
            }
            for d in docs
        ]
        items.sort(key=lambda item: item["name"])
        return {
            "ok": True,
            "query": query,
            "count": min(cap, len(items)),
            "total_matches": len(items),
            "skills": items[:cap],
        }

    doc_count = len(docs)
    avgdl = (sum(d["dl"] for d in docs) / doc_count) if doc_count else 1.0
    k1 = 1.5
    b = 0.75

    def _weighted_tf(term: str, doc: Dict[str, Any]) -> float:
        exact = (
            3.5 * doc["c_name"].get(term, 0)
            + 2.2 * doc["c_desc"].get(term, 0)
            + 1.0 * doc["c_body"].get(term, 0)
        )
        if exact > 0.0:
            return exact
        if len(term) < 2:
            return 0.0
        sub = 0.0
        if any(term in tok for tok in doc["t_name"]):
            sub += 3.5
        if any(term in tok for tok in doc["t_desc"]):
            sub += 2.2
        if any(term in tok for tok in doc["t_body"]):
            sub += 1.0
        return sub * 0.5

    unique_terms = list(dict.fromkeys(query_tokens))
    term_tfs: Dict[str, List[float]] = {}
    term_idf: Dict[str, float] = {}
    for term in unique_terms:
        tfs = [_weighted_tf(term, doc) for doc in docs]
        df = sum(1 for val in tfs if val > 0.0)
        term_tfs[term] = tfs
        term_idf[term] = math.log(1.0 + (doc_count - df + 0.5) / (df + 0.5))

    matches: List[Dict[str, Any]] = []
    for idx, doc in enumerate(docs):
        score = 0.0
        length_norm = 1.0 - b + b * (doc["dl"] / avgdl)
        for term in query_tokens:
            tf = term_tfs[term][idx]
            if tf <= 0.0:
                continue
            score += term_idf[term] * ((tf * (k1 + 1.0)) / (tf + k1 * length_norm))
        if score > 0.0:
            rec = doc["rec"]
            matches.append(
                {
                    "name": rec["name"],
                    "description": rec["description"],
                    "category": rec["category"],
                    "bytes": rec["bytes"],
                    "path": rec["path"],
                    "score": round(score, 4),
                }
            )

    matches.sort(key=lambda item: (-item["score"], item["name"]))
    return {
        "ok": True,
        "query": query,
        "count": min(cap, len(matches)),
        "total_matches": len(matches),
        "skills": matches[:cap],
    }


def match_skill_triggers(
    prompt_text: str,
    active_files: Optional[Sequence[str]] = None,
    limit: int = 5,
) -> Dict[str, Any]:
    """Match bundled starter skills via YAML ``triggers``/``keywords`` frontmatter,
    skill names, descriptions, and active file paths for progressive disclosure.
    """
    skills_dir = get_bundled_skills_dir()
    cap = max(1, int(limit))
    query_str = str(prompt_text or "")

    if not skills_dir.is_dir():
        return {
            "ok": True,
            "query": query_str,
            "matched_count": 0,
            "total_skills": 0,
            "matches": [],
        }

    records: List[Dict[str, Any]] = []
    for skill_md in sorted(skills_dir.glob("*/SKILL.md")):
        if skill_md.is_file():
            records.append(_load_skill_record(skill_md))

    total_skills = len(records)
    prompt_lower = query_str.lower()
    prompt_tokens = set(_tokenize(prompt_lower))

    file_strings: List[str] = []
    file_tokens: set[str] = set()
    if active_files:
        for raw_f in active_files:
            for part in str(raw_f).split(","):
                cleaned = part.strip()
                if not cleaned:
                    continue
                low_f = cleaned.replace("\\", "/").lower()
                file_strings.append(low_f)
                file_tokens.update(_tokenize(low_f))

    combined_lower = " ".join([prompt_lower, *file_strings]).strip()
    combined_tokens = prompt_tokens | file_tokens
    if not combined_tokens:
        return {
            "ok": True,
            "query": query_str,
            "matched_count": 0,
            "total_skills": total_skills,
            "matches": [],
        }

    scored: List[Dict[str, Any]] = []
    for rec in records:
        score = 0.0
        matched_triggers: List[str] = []
        seen_matched: set[str] = set()

        def _add_matched(
            label: str,
            _seen: set[str] = seen_matched,
            _out: List[str] = matched_triggers,
        ) -> None:
            key = label.lower()
            if key not in _seen:
                _seen.add(key)
                _out.append(label)

        # 1) Explicit frontmatter triggers / keywords
        for trig in rec.get("triggers", []):
            trig_low = trig.lower().strip()
            if not trig_low:
                continue
            trig_toks = _tokenize(trig_low)
            if " " in trig_low or len(trig_toks) > 1:
                if trig_low in combined_lower:
                    score += 5.0
                    _add_matched(trig)
                elif trig_toks and all(tok in combined_tokens for tok in trig_toks):
                    score += 3.5
                    _add_matched(trig)
            else:
                tok = trig_toks[0] if trig_toks else trig_low
                if tok in prompt_tokens:
                    score += 4.0
                    _add_matched(trig)
                elif tok in file_tokens:
                    score += 3.0
                    _add_matched(trig)
                elif len(tok) >= 4 and (
                    any(tok in qtok or qtok.startswith(tok) for qtok in combined_tokens)
                ):
                    score += 2.5
                    _add_matched(trig)

        # 2) Skill slug / name tokens (excluding generic 'omni' & stop words)
        name_toks = [t for t in _tokenize(rec["name"]) if len(t) >= 3 and t not in _TRIGGER_STOP_WORDS]
        for ntok in dict.fromkeys(name_toks):
            if ntok in prompt_tokens:
                score += 1.5
                _add_matched(ntok)
            elif ntok in file_tokens:
                score += 1.25
                _add_matched(ntok)

        # 3) Description tokens (exact non-stopword matches)
        desc_toks = [t for t in _tokenize(rec["description"]) if len(t) >= 3 and t not in _TRIGGER_STOP_WORDS]
        for dtok in dict.fromkeys(desc_toks):
            if dtok in prompt_tokens:
                score += 0.6
                if dtok not in seen_matched:
                    _add_matched(dtok)
            elif dtok in file_tokens:
                score += 0.4
                if dtok not in seen_matched:
                    _add_matched(dtok)

        if score > 0.0:
            scored.append(
                {
                    "name": rec["name"],
                    "description": rec["description"],
                    "score": round(score, 4),
                    "matched_triggers": matched_triggers,
                    "path": rec["path"],
                }
            )

    scored.sort(key=lambda item: (-item["score"], item["name"]))
    top = scored[:cap]
    return {
        "ok": True,
        "query": query_str,
        "matched_count": len(top),
        "total_skills": total_skills,
        "matches": top,
    }


def _normalize_clients(clients: Sequence[str]) -> List[str]:
    normalized: List[str] = []
    for raw_item in clients:
        for part in str(raw_item).split(","):
            key = part.strip().lower()
            if not key:
                continue
            if key == "all":
                for c in CLIENT_SKILL_RELPATHS:
                    if c not in normalized:
                        normalized.append(c)
                continue
            canonical = _CLIENT_ALIASES.get(key)
            if canonical is None:
                supported = ", ".join(sorted(CLIENT_SKILL_RELPATHS))
                raise ValueError(f"Unknown client '{part.strip()}'. Supported: {supported}, all")
            if canonical not in normalized:
                normalized.append(canonical)
    return normalized


def resolve_client_skills_dir(client: str, *, config_root: Optional[Union[str, Path]] = None) -> Path:
    """Resolve the skill directory for a named agent client under ``config_root`` or ``Path.home()``."""
    canonical = _CLIENT_ALIASES.get((client or "").strip().lower())
    if canonical is None:
        supported = ", ".join(sorted(CLIENT_SKILL_RELPATHS))
        raise ValueError(f"Unknown client '{client}'. Supported: {supported}")
    home = Path(config_root).expanduser() if config_root is not None else Path.home()
    return home.joinpath(*CLIENT_SKILL_RELPATHS[canonical])


def install_starter_skills(
    target_dir: Optional[Union[str, Path]] = None,
    *,
    clients: Sequence[str] = (),
    config_root: Optional[Union[str, Path]] = None,
    overwrite: bool = False,
    dry_run: bool = False,
    pack: str = "full",
) -> Dict[str, Any]:
    """Install bundled starter skills into ``target_dir`` (default ``$OMNI_HOME/skills``)
    and/or named client skill directories.

    ``pack`` selects which bundled skills to install:
    - ``"full"`` (default) or ``"all"``: all bundled skills
    - ``"core"``: the original 8 core skills (``CORE_SKILL_NAMES``)
    - any skill category name (e.g. ``"orchestration"``, ``"engineering"``, ``"creative"``, ``"science"``)

    Never overwrites existing ``SKILL.md`` files unless ``overwrite=True``.
    """
    skills_dir = get_bundled_skills_dir()
    all_bundled = sorted(skills_dir.glob("*/SKILL.md")) if skills_dir.is_dir() else []
    if not all_bundled:
        return {"ok": False, "error": f"No bundled starter skills found under {skills_dir}"}

    pack_norm = (pack or "full").strip().lower()
    if pack_norm in ("full", "all"):
        bundled = all_bundled
    elif pack_norm == "core":
        core_set = set(CORE_SKILL_NAMES)
        bundled = [p for p in all_bundled if p.parent.name in core_set]
    else:
        bundled = [p for p in all_bundled if _load_skill_record(p)["category"] == pack_norm]
        if not bundled:
            available_cats = sorted({_load_skill_record(p)["category"] for p in all_bundled})
            supported = ", ".join(["full", "core", *(c for c in available_cats if c != "core")])
            return {"ok": False, "error": f"Unknown skill pack '{pack}'. Supported: {supported}"}

    try:
        resolved_clients = _normalize_clients(clients)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}

    destinations: List[Tuple[str, Path]] = []
    if target_dir is not None:
        destinations.append(("target", Path(target_dir).expanduser()))
    for client_name in resolved_clients:
        destinations.append((client_name, resolve_client_skills_dir(client_name, config_root=config_root)))
    if not destinations:
        destinations.append(("omni-home", get_omni_home() / "skills"))

    installed: List[str] = []
    overwritten: List[str] = []
    skipped: List[str] = []
    dest_reports: List[Dict[str, Any]] = []

    for label, dest_root in destinations:
        d_installed: List[str] = []
        d_overwritten: List[str] = []
        d_skipped: List[str] = []
        for src_md in bundled:
            skill_name = src_md.parent.name
            dest_md = dest_root / skill_name / "SKILL.md"
            existed = dest_md.is_file()
            if existed and not overwrite:
                d_skipped.append(skill_name)
                skipped.append(str(dest_md))
                continue
            if not dry_run:
                content = src_md.read_text(encoding="utf-8", errors="replace")
                _atomic_write_text(dest_md, content)
            if existed:
                d_overwritten.append(skill_name)
                overwritten.append(str(dest_md))
            else:
                d_installed.append(skill_name)
                installed.append(str(dest_md))

        dest_reports.append(
            {
                "label": label,
                "path": str(dest_root),
                "installed": d_installed,
                "overwritten": d_overwritten,
                "skipped": d_skipped,
            }
        )

    return {
        "ok": True,
        "pack": pack_norm,
        "dry_run": bool(dry_run),
        "overwrite": bool(overwrite),
        "skill_count": len(bundled),
        "destinations": dest_reports,
        "installed": installed,
        "overwritten": overwritten,
        "skipped": skipped,
        "installed_count": len(installed),
        "overwritten_count": len(overwritten),
        "skipped_count": len(skipped),
    }


def create_custom_skill(
    name: str,
    description: str,
    body: str,
    *,
    category: str = "custom",
    target_dir: Optional[Union[str, Path]] = None,
    overwrite: bool = False,
) -> Dict[str, Any]:
    """Create a validated custom ``SKILL.md`` under ``target_dir`` (default ``$OMNI_HOME/skills``).

    Enforces strict lowercase kebab-case slugs (``^[a-z0-9][a-z0-9-]{1,63}$``) and
    path containment to prevent path traversal.
    """
    slug = str(name or "").strip()
    if not _SKILL_SLUG_RE.match(slug):
        return {
            "ok": False,
            "error": (
                f"Invalid skill name '{name}'. Must match ^[a-z0-9][a-z0-9-]{{1,63}}$ "
                "(lowercase letters, digits, hyphens; 2-64 chars)."
            ),
        }

    clean_desc = " ".join(str(description or "").split()).strip()
    if not clean_desc:
        return {"ok": False, "error": "Skill description is required."}

    clean_body = str(body or "").strip()
    if not clean_body:
        return {"ok": False, "error": "Skill body is required."}

    clean_cat = (str(category or "").strip().lower() or "custom")
    if not _CATEGORY_SLUG_RE.match(clean_cat):
        return {
            "ok": False,
            "error": f"Invalid category '{category}'. Must match ^[a-z0-9][a-z0-9_-]{{0,31}}$.",
        }

    dest_root = (
        Path(target_dir).expanduser().resolve()
        if target_dir is not None
        else (get_omni_home() / "skills").resolve()
    )
    dest_md = (dest_root / slug / "SKILL.md").resolve()
    try:
        dest_md.relative_to(dest_root)
    except ValueError:
        return {"ok": False, "error": f"Refusing path traversal outside target directory '{dest_root}'."}

    existed = dest_md.is_file()
    if existed and not overwrite:
        return {
            "ok": False,
            "error": f"Skill '{slug}' already exists at {dest_md}. Pass overwrite=True to replace.",
        }

    content = (
        "---\n"
        f"name: {slug}\n"
        f"description: {_format_yaml_scalar(clean_desc)}\n"
        f"category: {clean_cat}\n"
        "license: MIT\n"
        "---\n\n"
        f"{clean_body}\n"
    )

    _, _, parse_errors = parse_skill_frontmatter(content)
    if parse_errors:
        return {"ok": False, "error": f"Generated frontmatter failed validation: {'; '.join(parse_errors)}"}

    _atomic_write_text(dest_md, content)
    return {
        "ok": True,
        "name": slug,
        "description": clean_desc,
        "category": clean_cat,
        "path": str(dest_md),
        "bytes": len(content.encode("utf-8")),
        "overwritten": existed,
    }


def verify_skills_dir(target_dir: Optional[Union[str, Path]] = None) -> Dict[str, Any]:
    """Validate YAML ``---`` frontmatter (``name`` and ``description``) on every ``SKILL.md``
    under ``target_dir`` (or the bundled starter skills directory if omitted).
    """
    root = Path(target_dir).expanduser() if target_dir is not None else get_bundled_skills_dir()
    if not root.is_dir():
        return {
            "ok": False,
            "target_dir": str(root),
            "checked": 0,
            "valid": 0,
            "invalid": [{"path": str(root), "errors": ["Skills directory does not exist"]}],
        }

    skill_files = sorted(root.rglob("SKILL.md"))
    if not skill_files:
        return {
            "ok": False,
            "target_dir": str(root),
            "checked": 0,
            "valid": 0,
            "invalid": [{"path": str(root), "errors": ["No SKILL.md files found"]}],
        }

    invalid: List[Dict[str, Any]] = []
    valid_count = 0
    seen_names: Dict[str, str] = {}

    for skill_md in skill_files:
        file_errors: List[str] = []
        try:
            text = skill_md.read_text(encoding="utf-8")
        except OSError as exc:
            invalid.append({"path": str(skill_md), "errors": [f"Unable to read file: {exc}"]})
            continue

        meta, body, parse_errors = parse_skill_frontmatter(text)
        file_errors.extend(parse_errors)

        name = meta.get("name", "").strip()
        description = meta.get("description", "").strip()

        if not name:
            file_errors.append("Missing required frontmatter field 'name'")
        else:
            key = name.lower()
            if key in seen_names:
                file_errors.append(f"Duplicate skill name '{name}' (already defined in {seen_names[key]})")
            else:
                seen_names[key] = str(skill_md)

        if not description:
            file_errors.append("Missing required frontmatter field 'description'")
        if not body:
            file_errors.append("Skill markdown body is empty")

        if file_errors:
            invalid.append({"path": str(skill_md), "name": name or skill_md.parent.name, "errors": file_errors})
        else:
            valid_count += 1

    return {
        "ok": len(invalid) == 0,
        "target_dir": str(root),
        "checked": len(skill_files),
        "valid": valid_count,
        "invalid": invalid,
    }


def _build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--json",
        action="store_true",
        default=argparse.SUPPRESS,
        dest="as_json",
        help="Emit JSON output.",
    )

    parser = argparse.ArgumentParser(
        prog="omni-skills",
        description="Manage bundled MIT-licensed Omni Suite starter skills.",
        parents=[common],
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_list = sub.add_parser("list", parents=[common], help="List bundled starter skills.")
    p_list.add_argument(
        "--category",
        default=None,
        help="Optional category filter (core, orchestration, engineering, creative, science).",
    )

    p_read = sub.add_parser("read", parents=[common], help="Read a bundled starter skill.")
    p_read.add_argument("name", help="Skill name (e.g. omni-gateway-workflow).")

    p_search = sub.add_parser("search", parents=[common], help="Search bundled starter skills.")
    p_search.add_argument("query", nargs="*", help="Search keywords.")
    p_search.add_argument("--limit", type=int, default=10, help="Maximum matches to return.")
    p_search.add_argument("--category", default=None, help="Optional category filter.")

    p_match = sub.add_parser(
        "match",
        parents=[common],
        help="Match bundled skills via YAML triggers/keywords and active file paths.",
    )
    p_match.add_argument("prompt", nargs="*", help="Prompt text to match against skill triggers.")
    p_match.add_argument(
        "--files",
        nargs="*",
        action="extend",
        default=[],
        help="Optional active file paths for context-aware skill matching.",
    )
    p_match.add_argument("--limit", type=int, default=5, help="Maximum matches to return (default: 5).")

    p_install = sub.add_parser("install", parents=[common], help="Install bundled starter skills.")
    p_install.add_argument("--target", type=Path, default=None, help="Explicit target skills directory.")
    p_install.add_argument(
        "--pack",
        default="full",
        help="Skill pack to install: full (all 39), core (original 8), or a category name (orchestration, engineering, creative, science).",
    )
    p_install.add_argument(
        "--clients",
        nargs="+",
        action="extend",
        default=[],
        help="Client skill directories to install into (gemini-cli, claude-code, codex, antigravity, cursor, opencode, openhands, all).",
    )
    p_install.add_argument(
        "--config-root",
        type=Path,
        default=None,
        help="Override home directory root when resolving --clients paths.",
    )
    p_install.add_argument("--overwrite", action="store_true", help="Overwrite existing SKILL.md files.")
    p_install.add_argument("--dry-run", action="store_true", help="Preview installation without writing files.")

    p_create = sub.add_parser("create", parents=[common], help="Create a custom SKILL.md playbook.")
    p_create.add_argument("--name", required=True, help="Lowercase kebab-case skill slug (^[a-z0-9][a-z0-9-]{1,63}$).")
    p_create.add_argument("--description", required=True, help="Concise one-line skill description.")
    p_create.add_argument("--body", required=True, help="Markdown body content for the skill.")
    p_create.add_argument("--category", default="custom", help="Skill category tag (default: custom).")
    p_create.add_argument("--target", type=Path, default=None, help="Target skills root directory (default: $OMNI_HOME/skills).")
    p_create.add_argument("--overwrite", action="store_true", help="Overwrite existing SKILL.md if present.")

    p_verify = sub.add_parser("verify", parents=[common], help="Verify YAML frontmatter on SKILL.md files.")
    p_verify.add_argument("--target", type=Path, default=None, help="Directory to verify (default: bundled skills).")

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    configure_utf8_stdio()
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    as_json = bool(getattr(args, "as_json", False))

    if args.command == "list":
        skills = list_starter_skills(category=args.category)
        if as_json:
            print(json.dumps({"ok": True, "count": len(skills), "skills": skills}, indent=2))
        else:
            print(f"Bundled starter skills ({len(skills)}):")
            for item in skills:
                print(f"  - [{item['category']}] {item['name']} ({item['bytes']} B): {item['description']}")
        return 0

    if args.command == "read":
        res = read_starter_skill(args.name)
        if as_json:
            print(json.dumps(res, indent=2))
        elif res.get("ok"):
            print(res["content"])
        else:
            print(f"Error: {res.get('error')}", file=sys.stderr)
        return 0 if res.get("ok") else 1

    if args.command == "search":
        query_text = " ".join(args.query).strip()
        res = search_starter_skills(query_text, limit=args.limit, category=args.category)
        if as_json:
            print(json.dumps(res, indent=2))
        else:
            print(f"Matches for {query_text!r} ({res['count']}/{res['total_matches']}):")
            for item in res["skills"]:
                print(f"  - [{item['category']}] {item['name']} [score={item['score']}]: {item['description']}")
        return 0

    if args.command == "match":
        prompt_text = " ".join(args.prompt).strip()
        res = match_skill_triggers(prompt_text, active_files=args.files, limit=args.limit)
        if as_json:
            print(json.dumps(res, indent=2))
        else:
            print(f"Trigger matches for {prompt_text!r} ({res['matched_count']}/{res['total_skills']} skills):")
            for item in res["matches"]:
                trigs = ", ".join(item["matched_triggers"])
                print(f"  - {item['name']} [score={item['score']}] ({trigs}): {item['description']}")
        return 0

    if args.command == "install":
        res = install_starter_skills(
            target_dir=args.target,
            clients=args.clients,
            config_root=args.config_root,
            overwrite=args.overwrite,
            dry_run=args.dry_run,
            pack=args.pack,
        )
        if as_json:
            print(json.dumps(res, indent=2))
        elif res.get("ok"):
            mode = "DRY-RUN" if res["dry_run"] else "INSTALLED"
            print(
                f"[{mode}] pack={res['pack']} installed={res['installed_count']} "
                f"overwritten={res['overwritten_count']} skipped={res['skipped_count']}"
            )
            for dest in res["destinations"]:
                print(
                    f"  - {dest['label']} ({dest['path']}): "
                    f"+{len(dest['installed'])} ~{len(dest['overwritten'])} ={len(dest['skipped'])}"
                )
        else:
            print(f"Error: {res.get('error')}", file=sys.stderr)
        return 0 if res.get("ok") else 1

    if args.command == "create":
        res = create_custom_skill(
            name=args.name,
            description=args.description,
            body=args.body,
            category=args.category,
            target_dir=args.target,
            overwrite=args.overwrite,
        )
        if as_json:
            print(json.dumps(res, indent=2))
        elif res.get("ok"):
            action = "OVERWRITTEN" if res["overwritten"] else "CREATED"
            print(f"[{action}] {res['name']} [{res['category']}] -> {res['path']} ({res['bytes']} B)")
        else:
            print(f"Error: {res.get('error')}", file=sys.stderr)
        return 0 if res.get("ok") else 1

    if args.command == "verify":
        res = verify_skills_dir(args.target)
        if as_json:
            print(json.dumps(res, indent=2))
        else:
            status = "PASS" if res["ok"] else "FAIL"
            print(f"[omni-skills verify] {status}: checked={res['checked']} valid={res['valid']} invalid={len(res['invalid'])}")
            for item in res["invalid"]:
                print(f"  - {item['path']}: {'; '.join(item['errors'])}")
        return 0 if res.get("ok") else 1

    return 1


def parse_skill_mcp_manifest(skill_md: Union[str, Path]) -> List[Dict[str, Any]]:
    """Parse optional ``mcp:`` frontmatter block from a ``SKILL.md`` document."""
    p = Path(skill_md).expanduser().resolve()
    if not p.is_file():
        return []
    text = p.read_text(encoding="utf-8", errors="replace").lstrip("\ufeff")
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return []
    end_idx: Optional[int] = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx is None:
        return []
    fm_lines = lines[1:end_idx]
    skill_name = p.parent.name
    mcp_start: Optional[int] = None
    inline_val = ""
    for idx, line in enumerate(fm_lines):
        if re.match(r"^name\s*:\s*", line):
            skill_name = _strip_yaml_quotes(line.split(":", 1)[1].strip()) or skill_name
        if re.match(r"^mcp\s*:", line):
            mcp_start = idx
            inline_val = line.split(":", 1)[1].strip()
            break
    if mcp_start is None:
        return []

    raw_entries: List[Dict[str, Any]] = []
    if inline_val:
        try:
            loaded = json.loads(inline_val)
            if isinstance(loaded, dict):
                raw_entries.append(loaded)
            elif isinstance(loaded, list):
                raw_entries.extend(x for x in loaded if isinstance(x, dict))
        except json.JSONDecodeError:
            pass
    else:
        current: Dict[str, Any] = {}
        for line in fm_lines[mcp_start + 1 :]:
            if not line.strip():
                continue
            if not line.startswith((" ", "\t")):
                break
            st = line.strip()
            if st.startswith("- "):
                if current:
                    raw_entries.append(current)
                    current = {}
                st = st[2:].strip()
            if ":" in st:
                k, v = st.split(":", 1)
                key = k.strip()
                val = v.strip()
                if val.startswith("[") and val.endswith("]"):
                    try:
                        current[key] = json.loads(val)
                    except json.JSONDecodeError:
                        current[key] = [_strip_yaml_quotes(x.strip()) for x in val[1:-1].split(",") if x.strip()]
                else:
                    current[key] = _strip_yaml_quotes(val)
        if current:
            raw_entries.append(current)

    out: List[Dict[str, Any]] = []
    for idx, item in enumerate(raw_entries):
        cmd = str(item.get("command") or "").strip()
        if not cmd:
            continue
        raw_args = item.get("args", [])
        args_list = [str(a) for a in raw_args] if isinstance(raw_args, list) else ([str(raw_args)] if raw_args else [])
        out.append(
            {
                "name": str(item.get("name") or f"{skill_name}-{idx}").strip(),
                "command": cmd,
                "args": args_list,
                "protocol_version": str(item.get("protocol_version") or "2024-11-05").strip(),
                "idle_timeout_s": int(item.get("idle_timeout_s") or 180),
                "skill_path": str(p),
            }
        )
    return out


def sync_curated_agents(
    vault_dir: Union[str, Path],
    target_dir: Union[str, Path],
    *,
    profile: str = "core",
    dry_run: bool = True,
    max_agents: int = 16,
) -> Dict[str, Any]:
    """Selectively sync curated specialist agent markdown files from ``vault_dir`` to ``target_dir`` under a cap."""
    vdir = Path(vault_dir).expanduser().resolve()
    tdir = Path(target_dir).expanduser().resolve()
    if not vdir.is_dir():
        return {"ok": False, "error": f"Agents vault directory not found: {vdir}"}
    profiles: Dict[str, Tuple[str, ...]] = {
        "core": (
            "architect-reviewer.md",
            "code-reviewer.md",
            "debugger.md",
            "security-auditor.md",
            "test-automator.md",
            "python-pro.md",
            "performance-engineer.md",
            "documentation-engineer.md",
            "devops-engineer.md",
            "ai-engineer.md",
        ),
        "security": (
            "security-auditor.md",
            "ad-security-reviewer.md",
            "code-reviewer.md",
            "architect-reviewer.md",
        ),
    }
    prof = str(profile or "core").strip().lower()
    if prof not in profiles:
        return {"ok": False, "error": f"Unknown profile '{profile}'. Allowed: {', '.join(sorted(profiles))}"}
    cap = max(1, int(max_agents))
    available = {p.name: p for p in sorted(vdir.glob("*.md")) if p.is_file()}
    existing = {p.name for p in sorted(tdir.glob("*.md")) if p.is_file()} if tdir.is_dir() else set()
    chosen = [n for n in profiles[prof] if n in available] or sorted(available)[:cap]
    slots = max(0, cap - len(existing))
    already_present: List[str] = []
    synced: List[str] = []
    skipped_cap: List[str] = []
    for name in chosen:
        if name in existing:
            already_present.append(name)
            continue
        if len(synced) >= slots:
            skipped_cap.append(name)
            continue
        if not dry_run:
            _atomic_write_text(tdir / name, available[name].read_text(encoding="utf-8", errors="replace"))
        synced.append(name)
    return {
        "ok": True,
        "profile": prof,
        "dry_run": bool(dry_run),
        "vault_available_count": len(available),
        "existing_count": len(existing),
        "roster_cap": cap,
        "already_present": already_present,
        "synced": synced,
        "synced_count": len(synced),
        "skipped_due_to_cap": skipped_cap,
        "final_count": len(existing) + len(synced),
    }


__all__ = [
    "CLIENT_SKILL_RELPATHS",
    "CORE_SKILL_NAMES",
    "get_bundled_skills_dir",
    "parse_skill_frontmatter",
    "parse_skill_mcp_manifest",
    "sync_curated_agents",
    "list_starter_skills",
    "read_starter_skill",
    "search_starter_skills",
    "match_skill_triggers",
    "resolve_client_skills_dir",
    "install_starter_skills",
    "create_custom_skill",
    "verify_skills_dir",
    "main",
]

if __name__ == "__main__":
    raise SystemExit(main())
