"""Curated upstream MCP server, agent harness, gateway, and standard catalog (``omni-catalog``).

Reads ``omni_suite/data/catalog.json`` (pointing to official upstream URLs and
``npx``/``uvx`` commands only, with zero vendored third-party code), provides
BM25-ranked search, and atomically wires MCP servers into ``$OMNI_HOME/registry.json``
or ``mcp_config.json`` with timestamped backups and existing-secret preservation.

Pure Python >=3.10 standard library only.
"""

from __future__ import annotations

import argparse
import copy
import datetime as _dt
import json
import math
import os
import re
import shutil
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from . import configure_utf8_stdio, get_omni_home

_CATEGORY_ALIASES: Dict[str, str] = {
    "mcp": "mcp-server",
    "mcp-server": "mcp-server",
    "mcp-servers": "mcp-server",
    "server": "mcp-server",
    "servers": "mcp-server",
    "harness": "harness",
    "harnesses": "harness",
    "gateway": "gateway",
    "gateways": "gateway",
    "proxy": "gateway",
    "proxies": "gateway",
    "standard": "standard",
    "standards": "standard",
    "spec": "standard",
    "specs": "standard",
}

_TOKEN_RE = re.compile(r"[a-z0-9]+")
_PLACEHOLDER_ENV_RE = re.compile(r"^\$\{[A-Za-z0-9_]+\}$")


def get_catalog_path() -> Path:
    """Return the package-relative path to ``data/catalog.json``."""
    return Path(__file__).resolve().parent / "data" / "catalog.json"


def load_catalog() -> Dict[str, Any]:
    """Load and parse the bundled ``catalog.json`` manifest."""
    path = get_catalog_path()
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("entries"), list):
        raise ValueError(f"Malformed catalog manifest at {path}")
    return data


def _normalize_category(category: Optional[str]) -> Optional[str]:
    if category is None:
        return None
    raw = str(category).strip().lower()
    if not raw or raw == "all":
        return None
    return _CATEGORY_ALIASES.get(raw, raw)


def list_catalog(category: Optional[str] = None) -> Dict[str, Any]:
    """Return all catalog entries, optionally filtered by category."""
    manifest = load_catalog()
    all_entries: List[Dict[str, Any]] = [
        copy.deepcopy(item) for item in manifest.get("entries", []) if isinstance(item, dict)
    ]
    categories = sorted({str(e.get("category", "")) for e in all_entries if e.get("category")})

    cat_filter = _normalize_category(category)
    if cat_filter is not None:
        filtered = [e for e in all_entries if str(e.get("category", "")).lower() == cat_filter]
    else:
        filtered = all_entries

    return {
        "ok": True,
        "version": str(manifest.get("version", "")),
        "category": cat_filter or "all",
        "categories": categories,
        "count": len(filtered),
        "entries": filtered,
    }


def _tokenize(text: str) -> List[str]:
    return _TOKEN_RE.findall((text or "").lower())


def search_catalog(
    query: str,
    limit: int = 20,
    *,
    category: Optional[str] = None,
) -> Dict[str, Any]:
    """Search catalog entries using Okapi BM25 ranking with Lucene-smoothed IDF."""
    cap = max(1, int(limit))
    listed = list_catalog(category=category)
    entries: List[Dict[str, Any]] = listed["entries"]
    query_tokens = _tokenize(query)

    if not query_tokens:
        results = [dict(item, score=1.0) for item in entries[:cap]]
        return {
            "ok": True,
            "query": query,
            "category": listed["category"],
            "ranking": "bm25",
            "count": len(results),
            "total_matches": len(entries),
            "results": results,
        }

    indexed: List[Dict[str, Any]] = []
    for entry in entries:
        t_id = _tokenize(str(entry.get("id", "")))
        t_name = _tokenize(str(entry.get("name", "")))
        t_tags = _tokenize(" ".join(str(t) for t in (entry.get("tags") or [])))
        t_pkg = _tokenize(str(entry.get("package", "")))
        t_cat = _tokenize(str(entry.get("category", "")))
        t_desc = _tokenize(
            f"{entry.get('description', '')} {entry.get('security_notes', '')} {entry.get('homepage', '')}"
        )
        dl = max(
            1.0,
            4.0 * len(t_id)
            + 3.0 * len(t_name)
            + 2.5 * len(t_tags)
            + 2.0 * len(t_pkg)
            + 1.5 * len(t_cat)
            + 1.0 * len(t_desc),
        )
        indexed.append(
            {
                "entry": entry,
                "t_id": t_id,
                "t_name": t_name,
                "t_tags": t_tags,
                "t_pkg": t_pkg,
                "t_cat": t_cat,
                "t_desc": t_desc,
                "c_id": Counter(t_id),
                "c_name": Counter(t_name),
                "c_tags": Counter(t_tags),
                "c_pkg": Counter(t_pkg),
                "c_cat": Counter(t_cat),
                "c_desc": Counter(t_desc),
                "dl": dl,
            }
        )

    doc_count = len(indexed)
    avgdl = (sum(d["dl"] for d in indexed) / doc_count) if doc_count else 1.0
    k1 = 1.5
    b = 0.75

    def _weighted_tf(term: str, doc: Dict[str, Any]) -> float:
        exact = (
            4.0 * doc["c_id"].get(term, 0)
            + 3.0 * doc["c_name"].get(term, 0)
            + 2.5 * doc["c_tags"].get(term, 0)
            + 2.0 * doc["c_pkg"].get(term, 0)
            + 1.5 * doc["c_cat"].get(term, 0)
            + 1.0 * doc["c_desc"].get(term, 0)
        )
        if exact > 0.0:
            return exact
        if len(term) < 2:
            return 0.0
        sub = 0.0
        if any(term in tok for tok in doc["t_id"]):
            sub += 4.0
        if any(term in tok for tok in doc["t_name"]):
            sub += 3.0
        if any(term in tok for tok in doc["t_tags"]):
            sub += 2.5
        if any(term in tok for tok in doc["t_pkg"]):
            sub += 2.0
        if any(term in tok for tok in doc["t_cat"]):
            sub += 1.5
        if any(term in tok for tok in doc["t_desc"]):
            sub += 1.0
        return sub * 0.5

    unique_terms = list(dict.fromkeys(query_tokens))
    term_tfs: Dict[str, List[float]] = {}
    term_idf: Dict[str, float] = {}
    for term in unique_terms:
        tfs = [_weighted_tf(term, doc) for doc in indexed]
        df = sum(1 for val in tfs if val > 0.0)
        term_tfs[term] = tfs
        term_idf[term] = math.log(1.0 + (doc_count - df + 0.5) / (df + 0.5))

    matches: List[Dict[str, Any]] = []
    for idx, doc in enumerate(indexed):
        score = 0.0
        length_norm = 1.0 - b + b * (doc["dl"] / avgdl)
        for term in query_tokens:
            tf = term_tfs[term][idx]
            if tf <= 0.0:
                continue
            score += term_idf[term] * ((tf * (k1 + 1.0)) / (tf + k1 * length_norm))
        if score > 0.0:
            item = copy.deepcopy(doc["entry"])
            item["score"] = round(float(score), 4)
            matches.append(item)

    matches.sort(key=lambda item: (-item["score"], str(item.get("id", ""))))
    return {
        "ok": True,
        "query": query,
        "category": listed["category"],
        "ranking": "bm25",
        "count": min(cap, len(matches)),
        "total_matches": len(matches),
        "results": matches[:cap],
    }


def get_catalog_entry(entry_id: str) -> Dict[str, Any]:
    """Return a single catalog entry by exact ID."""
    target = str(entry_id or "").strip().lower()
    if not target:
        return {"ok": False, "error": "Catalog entry ID is required."}

    manifest = load_catalog()
    for item in manifest.get("entries", []):
        if isinstance(item, dict) and str(item.get("id", "")).lower() == target:
            return {"ok": True, "entry": copy.deepcopy(item)}

    available = [str(item.get("id", "")) for item in manifest.get("entries", []) if isinstance(item, dict)]
    return {
        "ok": False,
        "error": f"Catalog entry '{entry_id}' not found. Available IDs: {', '.join(available)}",
    }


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


def _merge_env_preserving_secrets(
    existing_env: Any,
    template_env: Any,
) -> Tuple[Dict[str, str], List[str]]:
    merged: Dict[str, str] = {}
    preserved: List[str] = []

    if isinstance(existing_env, dict):
        for k, v in existing_env.items():
            merged[str(k)] = str(v)

    if isinstance(template_env, dict):
        for k, v in template_env.items():
            key = str(k)
            tmpl_val = str(v)
            if key in merged and merged[key].strip() and not _PLACEHOLDER_ENV_RE.match(merged[key].strip()):
                preserved.append(key)
            elif key not in merged or not merged[key].strip():
                merged[key] = tmpl_val

    return merged, sorted(preserved)


def wire_catalog_entry(
    entry_id: str,
    *,
    target: str = "registry",
    target_path: Optional[Union[str, Path]] = None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Atomically wire an MCP server catalog entry into ``registry.json`` or ``mcp_config.json``.

    Creates a timestamped backup before editing an existing file and never
    overwrites existing non-placeholder user env secrets.
    """
    lookup = get_catalog_entry(entry_id)
    if not lookup.get("ok"):
        return lookup

    entry = lookup["entry"]
    if str(entry.get("category", "")).lower() != "mcp-server":
        return {
            "ok": False,
            "error": (
                f"Entry '{entry['id']}' has category '{entry.get('category')}' and is not a "
                "wireable MCP server. Only 'mcp-server' entries can be wired."
            ),
        }

    install = entry.get("install")
    is_remote = isinstance(install, dict) and bool(install.get("url"))
    is_stdio = isinstance(install, dict) and bool(install.get("command"))
    if not is_remote and not is_stdio:
        return {"ok": False, "error": f"Entry '{entry['id']}' has no stdio command or remote MCP URL."}

    target_norm = (target or "registry").strip().lower().replace("-", "_")
    if target_norm not in ("registry", "mcp_config"):
        return {
            "ok": False,
            "error": f"Unknown target '{target}'. Supported: registry, mcp_config",
        }

    if target_path is not None:
        dest = Path(target_path).expanduser()
        backup_dir = dest.parent / ".omni-catalog-backups"
    elif target_norm == "registry":
        dest = get_omni_home() / "registry.json"
        backup_dir = get_omni_home() / "backups"
    else:
        dest = get_omni_home() / "mcp_config.json"
        backup_dir = get_omni_home() / "backups"

    root_key = "servers" if target_norm == "registry" else "mcpServers"
    existed = dest.is_file()

    if existed:
        try:
            loaded = json.loads(dest.read_text(encoding="utf-8", errors="replace"))
            data: Dict[str, Any] = loaded if isinstance(loaded, dict) else {}
        except Exception:
            data = {}
    else:
        data = {"version": "1.0", "servers": {}} if target_norm == "registry" else {"mcpServers": {}}

    container = data.get(root_key)
    if not isinstance(container, dict):
        container = {}
        data[root_key] = container

    server_id = str(entry["id"])
    _raw_existing = container.get(server_id)
    existing_spec: Dict[str, Any] = _raw_existing if isinstance(_raw_existing, dict) else {}
    merged_env, preserved_env_keys = _merge_env_preserving_secrets(
        existing_spec.get("env"),
        install.get("env") or {},
    )

    if is_remote and not is_stdio:
        new_spec: Dict[str, Any] = {
            "url": str(install["url"]),
            "transport": str(install.get("transport") or "streamable-http"),
        }
        if install.get("stdio_bridge"):
            new_spec["stdio_bridge"] = copy.deepcopy(install["stdio_bridge"])
        if merged_env:
            new_spec["env"] = merged_env
    else:
        new_spec = {
            "command": str(install["command"]),
            "args": [str(a) for a in (install.get("args") or [])],
            "env": merged_env,
        }
        if is_remote:
            new_spec["url"] = str(install["url"])
            new_spec["transport"] = str(install.get("transport") or "streamable-http")
    if target_norm == "registry":
        new_spec["tags"] = list(entry.get("tags") or [])
        new_spec["description"] = str(entry.get("description") or "")
        if entry.get("min_version"):
            new_spec["min_version"] = str(entry["min_version"])
    else:
        new_spec["disabled"] = bool(existing_spec.get("disabled", False))

    container[server_id] = new_spec

    backup_path: Optional[str] = None
    if not dry_run:
        if existed:
            backup_path = _backup_file(dest, backup_dir)
        _atomic_write_json(dest, data)

    # Return a redacted view of env keys so no existing secret values are ever echoed.
    redacted_spec = copy.deepcopy(new_spec)
    if isinstance(redacted_spec.get("env"), dict):
        redacted_spec["env"] = {
            k: ("<preserved>" if k in preserved_env_keys else v)
            for k, v in redacted_spec["env"].items()
        }

    return {
        "ok": True,
        "entry_id": server_id,
        "target": target_norm,
        "root_key": root_key,
        "path": str(dest),
        "dry_run": bool(dry_run),
        "file_existed": existed,
        "backup_path": backup_path,
        "preserved_env_keys": preserved_env_keys,
        "config": redacted_spec,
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
        prog="omni-catalog",
        description="Browse, search, and wire curated upstream MCP servers, harnesses, gateways, and standards.",
        parents=[common],
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_list = sub.add_parser("list", parents=[common], help="List catalog entries.")
    p_list.add_argument("--category", default=None, help="Filter by category (mcp-server, harness, gateway, standard).")

    p_search = sub.add_parser("search", parents=[common], help="BM25-ranked search across catalog entries.")
    p_search.add_argument("query", nargs="*", help="Search keywords.")
    p_search.add_argument("--category", default=None, help="Optional category filter.")
    p_search.add_argument("--limit", type=int, default=20, help="Maximum results to return.")

    p_info = sub.add_parser("info", parents=[common], help="Show full details for a catalog entry.")
    p_info.add_argument("entry_id", help="Catalog entry ID (e.g. filesystem, fetch, litellm).")

    p_wire = sub.add_parser("wire", parents=[common], help="Wire an MCP server entry into registry.json or mcp_config.json.")
    p_wire.add_argument("entry_id", help="MCP server catalog entry ID to wire.")
    p_wire.add_argument(
        "--target",
        default="registry",
        choices=["registry", "mcp_config", "mcp-config"],
        help="Destination config format (default: registry).",
    )
    p_wire.add_argument("--target-path", type=Path, default=None, help="Explicit destination JSON file path.")
    p_wire.add_argument("--dry-run", action="store_true", help="Preview wiring without writing files.")

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    configure_utf8_stdio()
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    as_json = bool(getattr(args, "as_json", False))

    if args.command == "list":
        res = list_catalog(category=args.category)
        if as_json:
            print(json.dumps(res, indent=2))
        else:
            print(f"Omni Catalog ({res['count']} entries, category={res['category']}):")
            for item in res["entries"]:
                ver = f" (>={item['min_version']})" if item.get("min_version") else ""
                print(f"  - [{item['category']}] {item['id']}{ver}: {item['description']}")
        return 0

    if args.command == "search":
        query_text = " ".join(args.query).strip()
        res = search_catalog(query_text, limit=args.limit, category=args.category)
        if as_json:
            print(json.dumps(res, indent=2))
        else:
            print(f"Catalog search {query_text!r} ({res['count']}/{res['total_matches']} matches, ranking={res['ranking']}):")
            for item in res["results"]:
                print(f"  - [{item['category']}] {item['id']} [score={item['score']}]: {item['description']}")
        return 0

    if args.command == "info":
        res = get_catalog_entry(args.entry_id)
        if as_json:
            print(json.dumps(res, indent=2))
        elif res.get("ok"):
            e = res["entry"]
            print(f"{e['name']} ({e['id']}) [{e['category']}]")
            print(f"  Homepage: {e.get('homepage', '')}")
            if e.get("package"):
                ver = f" (>={e['min_version']})" if e.get("min_version") else ""
                print(f"  Package:  {e['package']}{ver}")
            print(f"  Summary:  {e.get('description', '')}")
            if e.get("security_notes"):
                print(f"  Security: {e['security_notes']}")
            if isinstance(e.get("install"), dict):
                cmd = " ".join([str(e["install"].get("command", "")), *(str(a) for a in e["install"].get("args", []))])
                print(f"  Command:  {cmd.strip()}")
        else:
            print(f"Error: {res.get('error')}", file=sys.stderr)
        return 0 if res.get("ok") else 1

    if args.command == "wire":
        res = wire_catalog_entry(
            args.entry_id,
            target=args.target,
            target_path=args.target_path,
            dry_run=args.dry_run,
        )
        if as_json:
            print(json.dumps(res, indent=2))
        elif res.get("ok"):
            mode = "DRY-RUN" if res["dry_run"] else "WIRED"
            print(f"[{mode}] {res['entry_id']} -> {res['path']} ({res['root_key']})")
            if res.get("backup_path"):
                print(f"  Backup: {res['backup_path']}")
            if res.get("preserved_env_keys"):
                print(f"  Preserved secrets: {', '.join(res['preserved_env_keys'])}")
        else:
            print(f"Error: {res.get('error')}", file=sys.stderr)
        return 0 if res.get("ok") else 1

    return 1


__all__ = [
    "get_catalog_path",
    "load_catalog",
    "list_catalog",
    "search_catalog",
    "get_catalog_entry",
    "wire_catalog_entry",
    "main",
]

if __name__ == "__main__":
    raise SystemExit(main())
