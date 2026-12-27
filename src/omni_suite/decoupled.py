"""Portable Decoupled Agent Harnesses for Omni Suite v1.3.0.

Pure Python >=3.10 standard library core with zero required runtime dependencies:
1. ``codex_apply_patch``: Full Codex V4A ``*** Begin Patch`` parser with strict
   workspace containment, context matching, atomic writes, and SHA-256 receipts.
2. ``scale_coordinates`` & ``lcu_computer_use``: LCU / Set-of-Marks computer-use
   adapter backed by ``SensoryEngine`` with graceful headless / optional-dep fallbacks.
3. ``distill_dom_html`` & ``browser_harness_action``: Stdlib HTML DOM distiller,
   Playwright / CDP port probes, and scheme-validated HTTP/HTTPS fetch distillation.
4. ``long_horizon_loop``: Persistent Plan -> Act -> Verify -> Compact ledger engine
   under ``$OMNI_HOME/state/long_horizon/`` integrated with ``token_reducer`` and
   ``OmniContextGuard``.
5. ``inspect_asar`` & ``rea_deconstruct``: Pure stdlib Electron ``.asar`` header
   parser, static binary/file/directory magic-byte inspector, portable validated REA
   evidence bundle (``schema_version: "1.0"``), and static-analysis / decomp playbooks.
6. ``pixelworld_peap``: Plan-Execute-Assess-Polish convergence ledger under
   ``$OMNI_HOME/state/peap/``.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import importlib.util
import json
import os
import platform
import re
import shutil
import socket
import stat
import struct
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
import uuid
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from . import get_omni_home, token_reducer
from .context_guard import OmniContextGuard
from .sensory import SensoryEngine

_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]{0,127}$")
_WIN_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_SKIP_WALK_DIRS = {
    ".git",
    "__pycache__",
    "node_modules",
    ".venv",
    "venv",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
}


def _utc_now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _has_module(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except Exception:
        return False


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_text(text: str) -> str:
    return _sha256_bytes(text.encode("utf-8", errors="replace"))


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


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


def _validate_run_id(run_id: str) -> str:
    cleaned = str(run_id or "").strip()
    if not cleaned or ".." in cleaned or "/" in cleaned or "\\" in cleaned or not _SAFE_ID_RE.match(cleaned):
        raise ValueError(f"Invalid run_id {run_id!r}: must match ^[A-Za-z0-9][A-Za-z0-9_.-]{{0,127}}$")
    return cleaned


def _resolve_state_home(omni_home: Optional[Union[str, Path]] = None) -> Path:
    if omni_home is not None and str(omni_home).strip():
        return Path(omni_home).expanduser().resolve()
    return get_omni_home().resolve()


# =============================================================================
# 1. Hardened Transactional Patch & Hash-Anchored Edit Engine (WP-01)
# =============================================================================


class PatchSecurityError(ValueError):
    """Raised when a patch or edit attempts to escape workspace_root or traverse symlinks."""


_UNICODE_NORM_TABLE = str.maketrans(
    {
        "\u2018": "'",
        "\u2019": "'",
        "\u201a": "'",
        "\u201b": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u201e": '"',
        "\u201f": '"',
        "\u2010": "-",
        "\u2011": "-",
        "\u2012": "-",
        "\u2013": "-",
        "\u2014": "-",
        "\u2015": "-",
        "\u2212": "-",
        "\u00a0": " ",
        "\u2007": " ",
        "\u202f": " ",
    }
)
_HASH_ANCHOR_RE = re.compile(r"^(\d+)#([0-9a-fA-F]{2})$")


def _normalize_unicode_line(line: str) -> str:
    return line.translate(_UNICODE_NORM_TABLE).replace("\u2026", "...").strip()


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _safe_workspace_path(workspace_root: Path, raw_path: str) -> Path:
    """Resolve ``raw_path`` inside ``workspace_root``; fail closed on traversal, absolute escape, or symlink exit."""
    cleaned = str(raw_path or "").strip()
    if not cleaned:
        raise PatchSecurityError("Patch file path cannot be empty")
    if "\x00" in cleaned:
        raise PatchSecurityError(f"Patch path contains NUL byte: {raw_path!r}")
    if cleaned.startswith(("/", "\\")) or _WIN_DRIVE_RE.match(cleaned) or Path(cleaned).is_absolute():
        raise PatchSecurityError(f"Absolute path is forbidden in workspace patch: {raw_path!r}")

    norm_parts = [p for p in cleaned.replace("\\", "/").split("/") if p not in ("", ".")]
    if any(part == ".." for part in norm_parts):
        raise PatchSecurityError(f"Path traversal ('..') escapes workspace root: {raw_path!r}")

    root_resolved = workspace_root.expanduser().resolve()
    cur = root_resolved
    for part in norm_parts:
        cur = cur / part
        if cur.exists() or cur.is_symlink():
            if not cur.resolve().is_relative_to(root_resolved):
                raise PatchSecurityError(f"Symlink component escapes workspace root: {raw_path!r}")

    candidate = cur.resolve()
    if not candidate.is_relative_to(root_resolved) or candidate == root_resolved:
        raise PatchSecurityError(f"Resolved path escapes workspace root: {raw_path!r}")
    return candidate


def resolve_jailed_path(workspace_root: Union[str, Path], rel_path: Union[str, Path]) -> Path:
    """Resolve `rel_path` strictly inside `workspace_root`, failing closed on escape or symlink exit."""
    root = Path(workspace_root).expanduser().resolve()
    raw = str(rel_path or "").strip()
    if not raw or "\x00" in raw:
        raise PatchSecurityError(f"Invalid target path: {rel_path!r}")
    if raw.startswith(("\\\\", "//")):
        raise PatchSecurityError(f"UNC path forbidden outside workspace_root: {raw!r}")
    cand_in = Path(raw)
    if cand_in.is_absolute() or _WIN_DRIVE_RE.match(raw):
        resolved_abs = cand_in.expanduser().resolve()
        if not resolved_abs.is_relative_to(root) or resolved_abs == root:
            raise PatchSecurityError(f"Absolute path escapes workspace_root: {raw!r}")
        rel_posix = resolved_abs.relative_to(root).as_posix()
        return _safe_workspace_path(root, rel_posix)
    return _safe_workspace_path(root, raw)


def seek_sequence_4pass(
    lines: Sequence[str],
    pattern: Sequence[str],
    start: int = 0,
    anchor: Optional[str] = None,
    eof: bool = False,
) -> Optional[int]:
    """4-pass fuzzy line matcher (exact, rstrip, strip, unicode-norm) with `@@` anchor and EOF support."""
    if not pattern:
        return len(lines) if eof else max(0, min(start, len(lines)))

    transforms: Tuple[Optional[Any], ...] = (
        None,
        lambda s: s.rstrip(),
        lambda s: s.strip(),
        _normalize_unicode_line,
    )

    def _matches(idx: int, tf: Any) -> bool:
        plen = len(pattern)
        if idx < 0 or idx + plen > len(lines):
            return False
        if tf is None:
            return list(lines[idx : idx + plen]) == list(pattern)
        return all(tf(lines[idx + o]) == tf(pattern[o]) for o in range(plen))

    eff_start = max(0, start)
    anchored = False
    if anchor and anchor.strip():
        atxt = anchor.strip()
        for tf in transforms:
            hit_a: Optional[int] = None
            for idx in list(range(min(eff_start, len(lines)), len(lines))) + list(range(0, min(eff_start, len(lines)))):
                cand = lines[idx] if tf is None else tf(lines[idx])
                tgt = atxt if tf is None else tf(atxt)
                if cand == tgt or (tf is not None and tgt in cand):
                    hit_a = idx
                    break
            if hit_a is not None:
                eff_start = hit_a
                anchored = True
                break

    max_idx = len(lines) - len(pattern)
    if max_idx < 0:
        return None
    clamped = max(0, min(eff_start, max_idx))

    if (anchored or clamped > 0) and not eof:
        for tf in transforms:
            for idx in range(clamped, max_idx + 1):
                if _matches(idx, tf):
                    return idx

    for tf in transforms:
        if eof:
            if _matches(max_idx, tf):
                return max_idx
            for idx in range(max_idx - 1, -1, -1):
                if _matches(idx, tf):
                    return idx
        else:
            for idx in range(clamped, max_idx + 1):
                if _matches(idx, tf):
                    return idx
            for idx in range(0, clamped):
                if _matches(idx, tf):
                    return idx
    return None


def _apply_hunks(orig_lines: Sequence[str], hunks: Sequence[Any]) -> List[str]:
    lines = list(orig_lines)
    search_start = 0

    for hunk in hunks:
        if isinstance(hunk, dict):
            h_lines = hunk.get("lines") or []
            anchor = hunk.get("anchor")
            eof = bool(hunk.get("eof", False))
        else:
            h_lines = list(hunk)
            anchor = None
            eof = False

        old_seq: List[str] = []
        new_seq: List[str] = []
        for raw in h_lines:
            if raw.startswith(" "):
                old_seq.append(raw[1:])
                new_seq.append(raw[1:])
            elif raw.startswith("-"):
                old_seq.append(raw[1:])
            elif raw.startswith("+"):
                new_seq.append(raw[1:])

        if not old_seq:
            if anchor and not eof:
                apos = seek_sequence_4pass(lines, [anchor], start=search_start, eof=False)
                ins = (apos + 1) if apos is not None else len(lines)
                lines = lines[:ins] + new_seq + lines[ins:]
                search_start = ins + len(new_seq)
            else:
                lines.extend(new_seq)
                search_start = len(lines)
            continue

        match_idx = seek_sequence_4pass(lines, old_seq, start=search_start, anchor=anchor, eof=eof)
        if match_idx is None:
            preview = old_seq[:3]
            raise ValueError(f"Patch hunk context not found: {preview}")

        lines = lines[:match_idx] + new_seq + lines[match_idx + len(old_seq) :]
        search_start = match_idx + len(new_seq)

    return lines


def codex_apply_patch(
    workspace_root: Union[str, Path],
    patch_text: str,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Parse and transactionally apply a Codex V4A ``*** Begin Patch`` envelope inside ``workspace_root``."""
    root = Path(workspace_root).expanduser().resolve()
    raw_lines = str(patch_text or "").replace("\r\n", "\n").splitlines()
    if "*** Begin Patch" not in raw_lines or "*** End Patch" not in raw_lines:
        raise ValueError("Patch must contain '*** Begin Patch' and '*** End Patch'")

    start = raw_lines.index("*** Begin Patch") + 1
    try:
        end = raw_lines.index("*** End Patch", start)
    except ValueError as exc:
        raise ValueError("'*** End Patch' must appear after '*** Begin Patch'") from exc

    body = raw_lines[start:end]
    ops: List[Dict[str, Any]] = []
    i = 0
    while i < len(body):
        ln = body[i]
        if ln.startswith("*** Add File: "):
            rel = ln[len("*** Add File: ") :].strip()
            i += 1
            added: List[str] = []
            while i < len(body) and not body[i].startswith("*** "):
                added.append(body[i][1:] if body[i].startswith("+") else body[i])
                i += 1
            ops.append({"op": "add", "path": rel, "content": "\n".join(added) + ("\n" if added else "")})
        elif ln.startswith("*** Delete File: "):
            rel = ln[len("*** Delete File: ") :].strip()
            ops.append({"op": "delete", "path": rel})
            i += 1
        elif ln.startswith("*** Update File: "):
            rel = ln[len("*** Update File: ") :].strip()
            i += 1
            move_to: Optional[str] = None
            if i < len(body) and body[i].startswith("*** Move to: "):
                move_to = body[i][len("*** Move to: ") :].strip()
                i += 1
            hunks: List[Dict[str, Any]] = []
            cur_hunk: List[str] = []
            cur_anchor: Optional[str] = None
            cur_eof = False

            def _flush(target_hunks: List[Dict[str, Any]] = hunks) -> None:
                nonlocal cur_hunk, cur_anchor, cur_eof
                if cur_hunk:
                    target_hunks.append({"anchor": cur_anchor, "lines": cur_hunk, "eof": cur_eof})
                    cur_hunk = []
                    cur_anchor = None
                    cur_eof = False

            while i < len(body):
                cur = body[i]
                if cur.strip() == "*** End of File":
                    cur_eof = True
                    _flush()
                    i += 1
                    continue
                if cur.startswith("*** "):
                    break
                if cur.startswith("@@"):
                    _flush()
                    ab = cur[2:].strip()
                    if ab.endswith("@@"):
                        ab = ab[:-2].strip()
                    cur_anchor = None if re.match(r"^-\d+(?:,\d+)?\s+\+\d+(?:,\d+)?$", ab) else (ab or None)
                elif cur.startswith((" ", "+", "-")):
                    cur_hunk.append(cur)
                i += 1
            _flush()
            ops.append({"op": "update", "path": rel, "move_to": move_to, "hunks": hunks})
        else:
            i += 1

    # Phase 1: Validate all jailed paths and simulate all edits in memory before touching disk
    virtual_fs: Dict[Path, Optional[bytes]] = {}
    touched: List[Path] = []
    results: List[Dict[str, Any]] = []

    def _track(p: Path) -> None:
        if p not in touched:
            touched.append(p)

    def _vread(p: Path) -> Optional[bytes]:
        if p in virtual_fs:
            return virtual_fs[p]
        return p.read_bytes() if p.is_file() else None

    for item in ops:
        target = _safe_workspace_path(root, item["path"])
        dest = _safe_workspace_path(root, item["move_to"]) if item.get("move_to") else None
        op = item["op"]

        if op == "add":
            content = str(item["content"])
            new_bytes = content.encode("utf-8")
            virtual_fs[target] = new_bytes
            _track(target)
            results.append(
                {
                    "op": "add",
                    "path": str(target),
                    "relative_path": target.relative_to(root).as_posix(),
                    "sha256": _sha256_bytes(new_bytes),
                    "bytes": len(new_bytes),
                    "dry_run": bool(dry_run),
                }
            )
        elif op == "delete":
            existing = _vread(target)
            if existing is None:
                raise FileNotFoundError(f"Cannot delete missing file: {target}")
            virtual_fs[target] = None
            _track(target)
            results.append(
                {
                    "op": "delete",
                    "path": str(target),
                    "relative_path": target.relative_to(root).as_posix(),
                    "old_sha256": _sha256_bytes(existing),
                    "dry_run": bool(dry_run),
                }
            )
        elif op == "update":
            existing = _vread(target)
            if existing is None:
                raise FileNotFoundError(f"Cannot update missing file: {target}")
            old_text = existing.decode("utf-8", errors="replace").replace("\r\n", "\n")
            trailing_nl = old_text.endswith("\n")
            new_lines = _apply_hunks(old_text.splitlines(), item["hunks"])
            new_text = "\n".join(new_lines) + ("\n" if trailing_nl and new_lines else "")
            new_bytes = new_text.encode("utf-8")
            final_dest = dest or target
            virtual_fs[final_dest] = new_bytes
            _track(final_dest)
            if final_dest != target:
                virtual_fs[target] = None
                _track(target)
            rec: Dict[str, Any] = {
                "op": "move_update" if dest is not None else "update",
                "path": str(final_dest),
                "relative_path": final_dest.relative_to(root).as_posix(),
                "old_sha256": _sha256_bytes(existing),
                "sha256": _sha256_bytes(new_bytes),
                "hunks": len(item["hunks"]),
                "dry_run": bool(dry_run),
            }
            if dest is not None:
                rec["moved_from"] = target.relative_to(root).as_posix()
            results.append(rec)

    # Phase 2: Atomic commit with full rollback on any I/O failure
    if not dry_run:
        pre_images: Dict[Path, Optional[bytes]] = {p: (p.read_bytes() if p.is_file() else None) for p in touched}
        written: List[Path] = []
        try:
            for p in touched:
                desired = virtual_fs[p]
                if desired is None:
                    if p.exists():
                        p.unlink()
                else:
                    _atomic_write_bytes(p, desired)
                written.append(p)
        except Exception:
            for p in reversed(written):
                orig = pre_images[p]
                try:
                    if orig is None:
                        p.unlink(missing_ok=True)
                    else:
                        _atomic_write_bytes(p, orig)
                except Exception:
                    pass
            raise

    return {
        "ok": True,
        "applied": not dry_run,
        "dry_run": bool(dry_run),
        "workspace_root": str(root),
        "operation_count": len(results),
        "operations": results,
    }


apply_patch_transactional = codex_apply_patch


def format_hashlines(text: str, start_line: int = 1) -> List[str]:
    """Emit `<line>#<2-char-tag>|<content>` hashlines using BLAKE2s."""
    raw_lines = str(text or "").replace("\r\n", "\n").splitlines()
    start = max(1, int(start_line))
    return [
        f"{start + i}#{hashlib.blake2s(ln.encode('utf-8'), digest_size=2).hexdigest()[:2]}|{ln}"
        for i, ln in enumerate(raw_lines)
    ]


def apply_hashline_edits(
    target_path: Union[str, Path],
    workspace_root: Union[str, Path],
    edits: Sequence[Dict[str, Any]],
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Apply hash-anchored `N#HH` edits with stale-hash rejection inside `workspace_root`."""
    root = Path(workspace_root).expanduser().resolve()
    target = resolve_jailed_path(root, target_path)
    if not target.is_file():
        raise FileNotFoundError(f"Target file not found: {target}")
    orig_text = target.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
    trailing_nl = orig_text.endswith("\n")
    lines = orig_text.splitlines()

    def _verify(anchor: str) -> int:
        tok = str(anchor).strip().split("|", 1)[0].strip()
        m = _HASH_ANCHOR_RE.match(tok)
        if not m:
            raise ValueError(f"Invalid hash anchor {anchor!r}")
        ln_no = int(m.group(1))
        if ln_no < 1 or ln_no > len(lines):
            raise ValueError(f"Anchor line {ln_no} out of range (1..{len(lines)})")
        actual = hashlib.blake2s(lines[ln_no - 1].encode("utf-8"), digest_size=2).hexdigest()[:2]
        if actual != m.group(2).lower():
            raise ValueError(f"Stale hash at line {ln_no}: expected {m.group(2).lower()!r}, actual {actual!r}")
        return ln_no - 1

    parsed: List[Tuple[int, int, str, List[str]]] = []
    for e in edits:
        op = str(e.get("op") or "replace").lower()
        s_idx = _verify(str(e["start_anchor"] if "start_anchor" in e else e["anchor"]))
        e_idx = _verify(str(e["end_anchor"])) if "end_anchor" in e else s_idx
        nlines = list(e.get("new_lines") or [])
        parsed.append((s_idx, e_idx, op, nlines))
    parsed.sort(key=lambda t: (t[0], t[1]), reverse=True)
    out_lines = list(lines)
    for s_idx, e_idx, op, nlines in parsed:
        if op == "replace":
            out_lines = out_lines[:s_idx] + nlines + out_lines[e_idx + 1 :]
        elif op == "delete":
            out_lines = out_lines[:s_idx] + out_lines[e_idx + 1 :]
        elif op == "insert_after":
            out_lines = out_lines[: e_idx + 1] + nlines + out_lines[e_idx + 1 :]
        elif op == "insert_before":
            out_lines = out_lines[:s_idx] + nlines + out_lines[s_idx:]
    new_text = "\n".join(out_lines) + ("\n" if trailing_nl and out_lines else "")
    if not dry_run:
        _atomic_write_text(target, new_text)
    return {
        "ok": True,
        "applied": not dry_run,
        "dry_run": bool(dry_run),
        "path": str(target),
        "old_sha256": _sha256_text(orig_text),
        "sha256": _sha256_text(new_text),
        "edits_applied": len(parsed),
    }


def compile_structured_patch(operations: Sequence[Dict[str, Any]]) -> str:
    """Validate strict JSON patch operations and compile a V4A `*** Begin Patch` envelope."""
    if not operations:
        raise ValueError("operations must be non-empty")
    out: List[str] = ["*** Begin Patch"]
    allowed_ops = {"add": {"op", "path", "lines"}, "delete": {"op", "path"}, "update": {"op", "path", "move_to", "hunks"}}
    for op_obj in operations:
        op_type = op_obj.get("op")
        if op_type not in allowed_ops:
            raise ValueError(f"Invalid op: {op_type!r}")
        unk = set(op_obj.keys()) - allowed_ops[op_type]
        if unk:
            raise ValueError(f"Unknown keys in {op_type}: {sorted(unk)}")
        path = str(op_obj.get("path") or "").strip()
        if not path or "\n" in path or "\r" in path:
            raise ValueError("Invalid path in operation")
        if op_type == "add":
            out.append(f"*** Add File: {path}")
            for ln in op_obj.get("lines") or []:
                if "\n" in ln or "\r" in ln:
                    raise ValueError("Embedded newline forbidden in logical line")
                out.append(f"+{ln}")
        elif op_type == "delete":
            out.append(f"*** Delete File: {path}")
        elif op_type == "update":
            out.append(f"*** Update File: {path}")
            if op_obj.get("move_to"):
                out.append(f"*** Move to: {str(op_obj['move_to']).strip()}")
            hunks = op_obj.get("hunks") or []
            if not hunks:
                raise ValueError("update operation requires non-empty hunks")
            for h in hunks:
                anc = h.get("anchor")
                out.append(f"@@ {anc}" if anc else "@@")
                for ln in h.get("lines") or []:
                    if "\n" in ln or "\r" in ln:
                        raise ValueError("Embedded newline forbidden in hunk line")
                    out.append(ln)
                if h.get("eof"):
                    out.append("*** End of File")
    out.append("*** End Patch")
    return "\n".join(out) + "\n"


# =============================================================================
# 2. LCU Computer-Use + Coordinate Scaling + Set-of-Marks (SoM) Overlay
# =============================================================================


def _parse_size_pair(size: Union[Sequence[Union[int, float]], Dict[str, Any]]) -> Tuple[float, float]:
    if isinstance(size, dict):
        w_raw = size.get("width", size.get("w", 1))
        h_raw = size.get("height", size.get("h", 1))
        w = float(1 if w_raw is None else w_raw)
        h = float(1 if h_raw is None else h_raw)
        return max(1.0, w), max(1.0, h)
    if isinstance(size, (list, tuple)) and len(size) >= 2:
        return max(1.0, float(size[0])), max(1.0, float(size[1]))
    raise ValueError(f"Expected 2-element size sequence or {{width, height}} dict, got {size!r}")


def scale_coordinates(
    x: Union[int, float],
    y: Union[int, float],
    from_size: Union[Sequence[Union[int, float]], Dict[str, Any]],
    to_size: Union[Sequence[Union[int, float]], Dict[str, Any]],
) -> Dict[str, int]:
    """Scale pixel/normalized coordinates ``(x, y)`` from ``from_size`` to ``to_size``."""
    sw, sh = _parse_size_pair(from_size)
    dw, dh = _parse_size_pair(to_size)
    return {
        "x": int(round(float(x) * (dw / sw))),
        "y": int(round(float(y) * (dh / sh))),
    }


def _discover_lcu_runtime() -> Dict[str, Any]:
    """Discover optional ``lcu`` / ``@oai/sky`` executables via PATH and environment variables ONLY."""
    lcu_bin = os.environ.get("OMNI_LCU_BIN", "").strip() or shutil.which("lcu") or ""
    sky_bin = (
        os.environ.get("OAI_SKY_BIN", "").strip()
        or shutil.which("oai-sky")
        or shutil.which("sky")
        or ""
    )
    lcu_root = os.environ.get("OMNI_LCU_ROOT", "").strip()
    return {
        "lcu_bin": lcu_bin or None,
        "lcu_available": bool(lcu_bin),
        "oai_sky_bin": sky_bin or None,
        "oai_sky_available": bool(sky_bin),
        "lcu_root_env_set": bool(lcu_root and Path(lcu_root).expanduser().is_dir()),
    }


def lcu_computer_use(
    action: str = "doctor",
    params: Optional[Dict[str, Any]] = None,
    *,
    sensory: Optional[SensoryEngine] = None,
) -> Dict[str, Any]:
    """Portable LCU / Set-of-Marks computer-use dispatcher backed by ``SensoryEngine``."""
    p = dict(params or {})
    act = str(action or "doctor").strip().lower()
    sens = sensory if sensory is not None else SensoryEngine()

    if act == "doctor":
        caps = sens.vision_capabilities()
        discovery = _discover_lcu_runtime()
        return {
            "ok": True,
            "available": True,
            "engine": "omni_lcu_computer_use",
            "os": platform.system(),
            "platform": sys.platform,
            "vision_capabilities": caps,
            "optional_deps": {
                "pillow": _has_module("PIL"),
                "psutil": _has_module("psutil"),
                "playwright": _has_module("playwright"),
                "numpy": _has_module("numpy"),
            },
            "lcu_discovery": discovery,
        }

    if act == "scale_coordinates":
        src = p.get("from_size") or [1000, 1000]
        dst = p.get("to_size") or [1920, 1080]
        scaled = scale_coordinates(float(p.get("x", 0)), float(p.get("y", 0)), src, dst)
        return {
            "ok": True,
            "scaled": scaled,
            "x": scaled["x"],
            "y": scaled["y"],
            "from_size": src,
            "to_size": dst,
        }

    if act == "screenshot_som":
        if not _has_module("PIL"):
            return {
                "ok": False,
                "available": False,
                "action": "screenshot_som",
                "hint": "Install Pillow (`pip install pillow`) to capture and draw Set-of-Marks [1]..[N] overlays.",
            }
        cap = sens.vision_capture(
            monitor=int(p.get("monitor", 1)),
            region=p.get("region"),
            window_title=p.get("window_title"),
            return_base64=bool(p.get("return_base64", False)),
            output_path=p.get("output_path"),
        )
        if not cap.get("ok") or not cap.get("captured") or not cap.get("path"):
            return {
                "ok": False,
                "available": False,
                "action": "screenshot_som",
                "capture": cap,
                "hint": cap.get("hint") or "Screen capture unavailable in this environment (headless or missing display).",
            }

        from PIL import Image, ImageDraw

        img_path = Path(cap["path"])
        cols = max(1, min(20, int(p.get("cols", 6))))
        rows = max(1, min(20, int(p.get("rows", 4))))
        with Image.open(img_path) as im:
            annotated = im.convert("RGB")
            draw = ImageDraw.Draw(annotated)
            w, h = annotated.size
            cw, ch = max(1, w // cols), max(1, h // rows)
            cells: List[Dict[str, Any]] = []
            idx = 1
            for r in range(rows):
                for c in range(cols):
                    x0, y0 = c * cw, r * ch
                    x1, y1 = min(w - 1, x0 + cw), min(h - 1, y0 + ch)
                    draw.rectangle([x0, y0, x1, y1], outline=(255, 80, 0), width=1)
                    draw.text((x0 + 4, y0 + 4), f"[{idx}]", fill=(255, 220, 0))
                    cells.append(
                        {
                            "id": idx,
                            "center_x": x0 + (x1 - x0) // 2,
                            "center_y": y0 + (y1 - y0) // 2,
                            "bbox": [x0, y0, x1, y1],
                        }
                    )
                    idx += 1
            som_path = img_path.with_name(f"{img_path.stem}_som.png")
            annotated.save(som_path, format="PNG")

        return {
            **cap,
            "ok": True,
            "available": True,
            "action": "screenshot_som",
            "som_annotated_path": str(som_path),
            "som_grid": {"cols": cols, "rows": rows, "cell_count": len(cells)},
            "som_grid_cells": cells,
        }

    dry_run = bool(p.get("dry_run", False))

    if act == "screenshot":
        return sens.vision_capture(
            monitor=int(p.get("monitor", 1)),
            region=p.get("region"),
            window_title=p.get("window_title"),
            return_base64=bool(p.get("return_base64", p.get("include_base64", False))),
            output_path=p.get("output_path", p.get("save_path")),
        )
    if act == "ocr":
        return sens.vision_ocr(
            image_path=p.get("image_path"),
            monitor=int(p.get("monitor", 1)),
            window_title=p.get("window_title"),
            region=p.get("region"),
        )
    if act == "ui_tree":
        return sens.vision_ui_tree(
            window_title=p.get("window_title"),
            max_depth=int(p.get("max_depth", 4)),
            max_elements=int(p.get("max_elements", p.get("max_nodes", 150))),
        )
    if act == "click":
        return sens.motor_mouse(
            action="click",
            x=p.get("x"),
            y=p.get("y"),
            button=str(p.get("button", "left")),
            clicks=int(p.get("clicks", 1)),
            dry_run=dry_run,
        )
    if act == "type":
        return sens.motor_keyboard(
            action="type",
            text=str(p.get("text", "")),
            dry_run=dry_run,
        )
    if act == "hotkey":
        return sens.motor_keyboard(
            action="hotkey",
            keys=p.get("keys") or p.get("text"),
            dry_run=dry_run,
        )
    if act == "window_list":
        return sens.motor_window(action="list", title=p.get("title", p.get("title_query")))
    if act == "clipboard":
        return sens.motor_clipboard(
            action=str(p.get("clipboard_action", p.get("mode", "read"))),
            text=p.get("text"),
            dry_run=dry_run,
        )

    raise ValueError(f"Unsupported lcu_computer_use action: {action!r}")


# =============================================================================
# 3. Browser Harness (Stdlib DOM Distiller + CDP / Playwright Probe)
# =============================================================================


class _DomDistiller(HTMLParser):
    _SKIP_TAGS = {"script", "style", "svg", "noscript"}
    _INTERACTIVE_TAGS = {"a", "button", "input", "select", "textarea"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._cur_tag = ""
        self._cur_attrs: Dict[str, str] = {}
        self._cur_text: List[str] = []
        self.title = ""
        self.elements: List[Dict[str, Any]] = []
        self.text_chunks: List[str] = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        if t in self._SKIP_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth > 0:
            return
        ad = {k.lower(): (v or "") for k, v in attrs}
        if t in self._INTERACTIVE_TAGS or t == "title":
            self._cur_tag = t
            self._cur_attrs = ad
            self._cur_text = []
            if t in ("input", "textarea", "select"):
                self.elements.append(
                    {
                        "idx": len(self.elements),
                        "tag": t,
                        "type": ad.get("type", ""),
                        "name": ad.get("name", "") or ad.get("id", ""),
                        "id": ad.get("id", ""),
                        "placeholder": ad.get("placeholder", ""),
                        "aria_label": ad.get("aria-label", ""),
                    }
                )

    def handle_startendtag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        if t in self._SKIP_TAGS or self._skip_depth > 0:
            return
        ad = {k.lower(): (v or "") for k, v in attrs}
        if t in ("input", "textarea", "select"):
            self.elements.append(
                {
                    "idx": len(self.elements),
                    "tag": t,
                    "type": ad.get("type", ""),
                    "name": ad.get("name", "") or ad.get("id", ""),
                    "id": ad.get("id", ""),
                    "placeholder": ad.get("placeholder", ""),
                    "aria_label": ad.get("aria-label", ""),
                }
            )

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in self._SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
            return
        if self._skip_depth > 0:
            return
        txt = " ".join(" ".join(self._cur_text).split())
        if t == "title" and txt:
            self.title = txt
        elif t in ("a", "button") and self._cur_tag == t:
            self.elements.append(
                {
                    "idx": len(self.elements),
                    "tag": t,
                    "text": txt[:120],
                    "href": self._cur_attrs.get("href", "")[:200],
                    "id": self._cur_attrs.get("id", ""),
                    "aria_label": self._cur_attrs.get("aria-label", ""),
                }
            )
        if self._cur_tag == t:
            self._cur_tag = ""
            self._cur_attrs = {}
            self._cur_text = []

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        cleaned = " ".join(data.split())
        if not cleaned:
            return
        if self._cur_tag:
            self._cur_text.append(cleaned)
        if self._cur_tag != "title":
            self.text_chunks.append(cleaned)


def distill_dom_html(
    html: str,
    max_elements: int = 80,
    max_text_chars: int = 4000,
) -> Dict[str, Any]:
    """Strip scripts/styles/SVGs/noscript and extract compact interactive DOM + visible text."""
    raw = str(html or "")
    parser = _DomDistiller()
    parser.feed(raw)
    parser.close()

    cap_el = max(0, int(max_elements))
    cap_txt = max(0, int(max_text_chars))
    elements = parser.elements[:cap_el]
    distilled_text = " ".join(parser.text_chunks)[:cap_txt]
    original_chars = len(raw)
    distilled_chars = len(distilled_text) + len(json.dumps(elements, ensure_ascii=False))
    reduction_pct = (
        round(max(0.0, (1.0 - (distilled_chars / float(original_chars))) * 100.0), 2)
        if original_chars > 0
        else 0.0
    )

    return {
        "ok": True,
        "title": parser.title,
        "interactive_element_count": len(parser.elements),
        "interactive_elements": elements,
        "distilled_text": distilled_text,
        "original_chars": original_chars,
        "distilled_chars": distilled_chars,
        "reduction_pct": reduction_pct,
    }


def browser_harness_action(
    action: str = "status",
    params: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Decoupled browser harness supporting Playwright/CDP status, DOM distillation, and safe HTTP fetch."""
    p = dict(params or {})
    act = str(action or "status").strip().lower()

    if act == "status":
        cdp_ports: Dict[str, bool] = {}
        for port in (9222, 9223):
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                sock.settimeout(0.25)
                cdp_ports[str(port)] = sock.connect_ex(("127.0.0.1", port)) == 0
        pw = _has_module("playwright")
        return {
            "ok": True,
            "available": True,
            "playwright_available": pw,
            "playwright_installed": pw,
            "cdp_ports": cdp_ports,
        }

    if act == "distill_dom":
        return distill_dom_html(
            str(p.get("html") or ""),
            max_elements=int(p.get("max_elements", 80)),
            max_text_chars=int(p.get("max_text_chars", 4000)),
        )

    if act == "cdp_targets":
        port = int(p.get("port", 9222))
        if not (1 <= port <= 65535):
            raise ValueError(f"Invalid CDP port: {port}")
        timeout_s = max(0.2, min(float(p.get("timeout_s", 2.0)), 10.0))
        url = f"http://127.0.0.1:{port}/json/list"
        try:
            with urllib.request.urlopen(url, timeout=timeout_s) as resp:  # nosec B310 - hardcoded http://127.0.0.1 loopback CDP endpoint
                targets = json.loads(resp.read().decode("utf-8", errors="replace"))
            return {"ok": True, "available": True, "port": port, "target_count": len(targets), "targets": targets}
        except Exception as exc:
            return {
                "ok": False,
                "available": False,
                "port": port,
                "targets": [],
                "error": str(exc),
                "hint": f"Start Chrome/Chromium with `--remote-debugging-port={port}` to query local CDP targets.",
            }

    if act == "fetch_distilled":
        url = str(p.get("url") or "").strip()
        if not url:
            raise ValueError("url is required for fetch_distilled")
        parsed = urllib.parse.urlparse(url)
        scheme = (parsed.scheme or "").lower()
        if scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError(
                f"Unsupported URL scheme {parsed.scheme!r} for fetch_distilled; only http:// and https:// are allowed"
            )
        timeout_s = max(0.5, min(float(p.get("timeout_s", 10.0)), 30.0))
        req = urllib.request.Request(url, headers={"User-Agent": "OmniSuite-BrowserHarness/1.3"})
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:  # nosec B310 - scheme validated as http/https directly above
            html = resp.read().decode("utf-8", errors="replace")
        distilled = distill_dom_html(
            html,
            max_elements=int(p.get("max_elements", 80)),
            max_text_chars=int(p.get("max_text_chars", 4000)),
        )
        return {"url": url, **distilled}

    raise ValueError(f"Unsupported browser_harness_action: {action!r}")


# =============================================================================
# 4. LongHorizon Plan -> Act -> Verify -> Compact Ledger Engine
# =============================================================================


def _compact_entries_with_guard(
    entries: Sequence[Dict[str, Any]],
    *,
    role: str,
    budget: int,
) -> Tuple[List[Dict[str, Any]], int]:
    """Trim oldest ledger entries to fit ``budget`` tokens via ``OmniContextGuard``."""
    items = list(entries)
    if not items:
        return [], 0

    synth = [
        {"role": role, "content": json.dumps(entry, ensure_ascii=False), "_orig_idx": idx}
        for idx, entry in enumerate(items)
    ]
    guard = OmniContextGuard(max_tokens=max(256, int(budget)), safety_margin=1.0)
    trim_to_cap = getattr(guard, "trim_to_cap", None)
    if callable(trim_to_cap):
        kept_synth, dropped_count = trim_to_cap(synth, context_cap=budget)
    else:
        kept_synth, stats = guard.trim_messages(synth, max_tokens=budget, keep_recent=1)
        dropped_count = int(stats.get("dropped_messages", 0))

    if dropped_count <= 0 or not kept_synth:
        return items, 0

    first_kept = kept_synth[0].get("_orig_idx") if isinstance(kept_synth[0], dict) else None
    start_idx = int(first_kept) if isinstance(first_kept, int) else max(0, len(items) - len(kept_synth))
    tail = items[start_idx:] if start_idx < len(items) else items[-1:]
    archived = max(0, len(items) - len(tail))
    return tail, archived


def long_horizon_loop(
    workspace_root: Union[str, Path],
    action: str = "status",
    params: Optional[Dict[str, Any]] = None,
    *,
    omni_home: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Persistent Plan -> Act -> Verify -> Compact ledger under ``$OMNI_HOME/state/long_horizon/``."""
    p = dict(params or {})
    act = str(action or "status").strip().lower()
    work_root = Path(workspace_root).expanduser().resolve()
    state_dir = _resolve_state_home(omni_home) / "state" / "long_horizon"
    state_dir.mkdir(parents=True, exist_ok=True)
    raw_run_id = str(p.get("run_id") or "").strip()

    if act == "list":
        runs = sorted(fp.stem for fp in state_dir.glob("*.json"))
        return {"ok": True, "state_dir": str(state_dir), "run_count": len(runs), "runs": runs}

    if act == "plan":
        rid = _validate_run_id(raw_run_id) if raw_run_id else f"lh_{uuid.uuid4().hex[:10]}"
        steps = [
            {"id": idx + 1, "description": str(step), "status": "pending"}
            for idx, step in enumerate(p.get("steps") or [])
        ]
        ledger: Dict[str, Any] = {
            "run_id": rid,
            "phase": "plan",
            "workspace_root": str(work_root),
            "objective": str(p.get("objective") or "Unspecified long-horizon objective"),
            "steps": steps,
            "verify_criteria": [str(c) for c in (p.get("verify_criteria") or [])],
            "trajectory": [],
            "content_blocks": [],
            "verifications": [],
            "created_at": _utc_now_iso(),
            "updated_at": _utc_now_iso(),
        }
        _atomic_write_text(state_dir / f"{rid}.json", json.dumps(ledger, indent=2, ensure_ascii=False) + "\n")
        return {
            "ok": True,
            **ledger,
            "estimated_tokens": token_reducer.estimate_tokens(json.dumps(ledger, ensure_ascii=False)),
        }

    if act == "governor":
        from . import handoff

        est_tokens: Optional[int] = None
        rid_out: Optional[str] = None
        if raw_run_id:
            rid_out = _validate_run_id(raw_run_id)
            fpath_gov = state_dir / f"{rid_out}.json"
            if not fpath_gov.is_file():
                raise FileNotFoundError(f"LongHorizon run not found: {rid_out}")
            gov_ledger = json.loads(fpath_gov.read_text(encoding="utf-8", errors="replace"))
            est_tokens = token_reducer.estimate_tokens(json.dumps(gov_ledger, ensure_ascii=False))

        cur_tok = int(p["current_tokens"]) if p.get("current_tokens") is not None else int(est_tokens or 0)
        gov_res = handoff.evaluate_quota_governor(
            current_tokens=cur_tok,
            seconds_since_last_turn=int(p.get("seconds_since_last_turn", 0)),
            files_in_task=int(p.get("files_in_task", 0)),
            consecutive_retries=int(p.get("consecutive_retries", 0)),
            compact_threshold=p.get("compact_threshold"),
            target_convo_cap=p.get("target_convo_cap"),
            cache_ttl_seconds=int(p["cache_ttl_seconds"]) if p.get("cache_ttl_seconds") is not None else None,
            context_window=int(p.get("context_window", 1_000_000)),
            per_prompt_compact=bool(p.get("per_prompt_compact", False)),
            preset=p.get("preset"),
            max_files_per_task=int(p["max_files_per_task"]) if p.get("max_files_per_task") is not None else None,
            max_retries=int(p["max_retries"]) if p.get("max_retries") is not None else None,
        )
        if rid_out is not None:
            gov_res["run_id"] = rid_out
        return gov_res

    if act == "adaptive":
        from . import handoff

        est_tokens_adp: Optional[int] = None
        rid_adp: Optional[str] = None
        if raw_run_id:
            rid_adp = _validate_run_id(raw_run_id)
            fpath_adp = state_dir / f"{rid_adp}.json"
            if not fpath_adp.is_file():
                raise FileNotFoundError(f"LongHorizon run not found: {rid_adp}")
            adp_ledger = json.loads(fpath_adp.read_text(encoding="utf-8", errors="replace"))
            est_tokens_adp = token_reducer.estimate_tokens(json.dumps(adp_ledger, ensure_ascii=False))

        cur_tok_adp = int(p["current_tokens"]) if p.get("current_tokens") is not None else int(est_tokens_adp or 0)
        adp_res = handoff.compute_adaptive_policy(
            model=str(p.get("model") or "auto"),
            context_window=int(p["context_window"]) if p.get("context_window") is not None else None,
            plan_tier=str(p.get("plan_tier") or "pro"),
            remaining_quota_pct=float(p.get("remaining_quota_pct", 100.0)),
            task_mode=str(p.get("task_mode") or "coding"),
            current_tokens=cur_tok_adp,
            avg_turn_tokens=int(p.get("avg_turn_tokens", 8_000)),
            seconds_since_last_turn=int(p.get("seconds_since_last_turn", 0)),
            files_in_task=int(p.get("files_in_task", 0)),
            consecutive_retries=int(p.get("consecutive_retries", 0)),
            cache_ttl_seconds=int(p["cache_ttl_seconds"]) if p.get("cache_ttl_seconds") is not None else None,
            is_subagent=bool(p.get("is_subagent", False)),
            per_prompt_compact=bool(p.get("per_prompt_compact", False)),
        )
        if rid_adp is not None:
            adp_res["run_id"] = rid_adp
        return adp_res

    if act == "handoff":
        from . import handoff

        ledger_obj: Optional[Dict[str, Any]] = None
        fpath_ho: Optional[Path] = None
        rid_ho: Optional[str] = None
        if raw_run_id:
            rid_ho = _validate_run_id(raw_run_id)
            fpath_ho = state_dir / f"{rid_ho}.json"
            if not fpath_ho.is_file():
                raise FileNotFoundError(f"LongHorizon run not found: {rid_ho}")
            ledger_obj = json.loads(fpath_ho.read_text(encoding="utf-8", errors="replace"))

        default_goal = (
            str(ledger_obj.get("objective") or f"Long-horizon run {rid_ho}")
            if ledger_obj is not None
            else "Workspace phase handoff"
        )
        goal = str(p.get("goal") or p.get("objective") or default_goal)

        completed_phase = str(p.get("completed_phase") or "")
        if not completed_phase and ledger_obj is not None:
            done_steps = [
                str(st.get("description") or "")
                for st in ledger_obj.get("steps", [])
                if st.get("status") == "completed" and st.get("description")
            ]
            if done_steps:
                completed_phase = "; ".join(done_steps)

        checks_val = p.get("checks")
        if checks_val is None and ledger_obj is not None:
            checks_val = [
                f"`{v.get('criterion', 'check')}` -> {'PASS' if v.get('passed') else 'FAIL'}"
                for v in ledger_obj.get("verifications", [])
            ]

        next_step = str(p.get("next_step") or "")
        if not next_step and ledger_obj is not None:
            for st in ledger_obj.get("steps", []):
                if st.get("status") != "completed" and st.get("description"):
                    next_step = str(st["description"])
                    break

        done_criterion = str(p.get("done_criterion") or "")
        if not done_criterion and ledger_obj is not None and ledger_obj.get("verify_criteria"):
            done_criterion = "; ".join(str(c) for c in ledger_obj["verify_criteria"])

        tokens_used = p.get("tokens_used")
        if tokens_used is None and ledger_obj is not None:
            tokens_used = token_reducer.estimate_tokens(json.dumps(ledger_obj, ensure_ascii=False))

        dry_run = bool(p.get("dry_run", False))
        handoff_res = handoff.generate_phase_handoff(
            goal=goal,
            workspace=p.get("workspace") or work_root,
            extra_repos=p.get("extra_repos"),
            completed_phase=completed_phase,
            approved_scope=str(p.get("approved_scope") or ""),
            needs_approval=str(
                p.get("needs_approval") or "commits, pushes, destructive ops, deploys, paid calls"
            ),
            settled=p.get("settled"),
            dead_ends=p.get("dead_ends"),
            lesson_candidates=p.get("lesson_candidates"),
            file_map=p.get("file_map"),
            checks=checks_val,
            unverified=p.get("unverified"),
            next_step=next_step,
            done_criterion=done_criterion,
            execution_mode=str(p.get("execution_mode") or "execute immediately"),
            tokens_used=tokens_used,
            quota_note=str(p.get("quota_note") or ""),
            output_dir=p.get("output_dir"),
            output_path=p.get("output_path"),
            dry_run=dry_run,
            max_words=int(p.get("max_words", handoff.HARD_WORD_CAP)),
        )
        if ledger_obj is not None and fpath_ho is not None and rid_ho is not None:
            if not dry_run:
                ledger_obj["phase"] = "handoff"
                ledger_obj.setdefault("handoffs", []).append(
                    {
                        "ts": _utc_now_iso(),
                        "path": handoff_res["handoff_path"],
                        "word_count": handoff_res["word_count"],
                    }
                )
                ledger_obj["updated_at"] = _utc_now_iso()
                _atomic_write_text(fpath_ho, json.dumps(ledger_obj, indent=2, ensure_ascii=False) + "\n")
            handoff_res["run_id"] = rid_ho
        return handoff_res

    if not raw_run_id:
        if act == "status":
            runs = sorted(fp.stem for fp in state_dir.glob("*.json"))
            return {
                "ok": True,
                "status": "READY",
                "state_dir": str(state_dir),
                "active_runs": len(runs),
                "runs": runs[-10:],
            }
        raise ValueError("run_id is required for this long_horizon_loop action")

    rid = _validate_run_id(raw_run_id)
    fpath = state_dir / f"{rid}.json"
    if not fpath.is_file():
        raise FileNotFoundError(f"LongHorizon run not found: {rid}")
    ledger = json.loads(fpath.read_text(encoding="utf-8", errors="replace"))

    if act == "status":
        return {
            "ok": True,
            **ledger,
            "estimated_tokens": token_reducer.estimate_tokens(json.dumps(ledger, ensure_ascii=False)),
        }

    if act == "act":
        ledger["phase"] = "act"
        entry = {
            "ts": _utc_now_iso(),
            "step_id": p.get("step_id"),
            "action": str(p.get("action_summary") or p.get("note") or ""),
            "result": str(p.get("result") or ""),
        }
        result_str = str(entry["result"] or "")
        ledger.setdefault("trajectory", []).append(entry)
        ledger.setdefault("content_blocks", []).append({"type": "tool_result", "content": result_str[:2000]})
        if p.get("step_id") is not None:
            for st in ledger.get("steps", []):
                if st.get("id") == p.get("step_id"):
                    st["status"] = str(p.get("step_status") or "completed")

    elif act == "verify":
        ledger["phase"] = "verify"
        cmd = p.get("command")
        passed = bool(p.get("passed", True))
        exit_code: Optional[int] = None
        output = str(p.get("evidence") or "")
        if cmd:
            timeout_s = max(1, min(int(p.get("timeout", 30)), 300))
            is_shell = isinstance(cmd, str)
            try:
                proc = subprocess.run(
                    cmd,
                    cwd=str(work_root),
                    shell=is_shell,  # nosec B602 - intentional verify-command runner for string commands
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=timeout_s,
                )
                exit_code = int(proc.returncode)
                passed = exit_code == 0
                output = "\n".join(part for part in (proc.stdout.strip(), proc.stderr.strip()) if part)
            except subprocess.TimeoutExpired as exc:
                exit_code = 124
                passed = False
                output = f"Verification command timed out after {timeout_s}s: {exc}"
        compressed = token_reducer.compress_cli_output(
            output,
            max_lines=int(p.get("max_lines", 40)),
            record=False,
            caller="omni_long_horizon_verify",
        )["compressed"]
        vrec: Dict[str, Any] = {
            "ts": _utc_now_iso(),
            "criterion": str(p.get("criterion") or "default"),
            "passed": passed,
            "evidence": compressed,
        }
        if exit_code is not None:
            vrec["exit_code"] = exit_code
        ledger.setdefault("verifications", []).append(vrec)

    elif act == "compact":
        cap_param = p.get("context_cap") if p.get("context_cap") is not None else p.get("max_tokens")
        if cap_param is not None:
            budget = max(256, int(cap_param))
            traj = list(ledger.get("trajectory") or [])
            tail_t, archived_t = _compact_entries_with_guard(traj, role="user", budget=budget)
            if archived_t > 0:
                ledger["trajectory"] = [{"compacted_entries": archived_t}] + tail_t

            blocks = list(ledger.get("content_blocks") or [])
            tail_b, archived_b = _compact_entries_with_guard(blocks, role="assistant", budget=budget)
            if archived_b > 0:
                ledger["content_blocks"] = tail_b
        else:
            keep_recent = max(1, int(p.get("keep_recent", 12)))
            traj = list(ledger.get("trajectory") or [])
            if len(traj) > keep_recent:
                archived = len(traj) - keep_recent
                ledger["trajectory"] = [{"compacted_entries": archived}] + traj[-keep_recent:]
            blocks = list(ledger.get("content_blocks") or [])
            if len(blocks) > keep_recent:
                ledger["content_blocks"] = blocks[-keep_recent:]
    else:
        raise ValueError(f"Unsupported long_horizon_loop action: {action!r}")

    ledger["updated_at"] = _utc_now_iso()
    _atomic_write_text(fpath, json.dumps(ledger, indent=2, ensure_ascii=False) + "\n")
    return {
        "ok": True,
        **ledger,
        "estimated_tokens": token_reducer.estimate_tokens(json.dumps(ledger, ensure_ascii=False)),
    }


# =============================================================================
# 5. Pure Stdlib ASAR Parser, Static Binary Inspector & Portable REA Playbooks
# =============================================================================

_MAX_ASAR_HEADER_BYTES = 64 * 1024 * 1024  # 64 MiB safety cap

_REA_PLAYBOOKS: Dict[str, Dict[str, Any]] = {
    "static-triage": {
        "id": "static-triage",
        "title": "Static Binary & Package Triage",
        "summary": "Safe read-only identification of container format, magic bytes, hashes, and entry inventory before execution.",
        "steps": [
            "Record immutable SHA-256 hash and file size before inspecting payloads.",
            "Classify container magic bytes (PE/MZ, ELF, Mach-O, ZIP/VSIX/JAR, SQLite, ASAR, PNG, PDF).",
            "Enumerate embedded file trees or section tables without executing untrusted code.",
            "Emit a structured REA evidence bundle capturing verified static facts and residual unknowns.",
        ],
    },
    "asar-electron-audit": {
        "id": "asar-electron-audit",
        "title": "Electron ASAR Archive Static Audit",
        "summary": "Inspect Chromium pickle header, JSON TOC, unpacked entries, preload scripts, and IPC channels without launching Electron.",
        "steps": [
            "Parse the 16-byte little-endian Chromium pickle header and validate payload bounds.",
            "Inspect the UTF-8 JSON file index for main entrypoints, preload bridges, and native `.node` addons.",
            "Verify no indexed offset+size escapes the archive length and record unpacked assets separately.",
            "Audit package.json entrypoints and IPC channel names statically.",
        ],
    },
    "pe-elf-macho-decomp": {
        "id": "pe-elf-macho-decomp",
        "title": "Native Binary Decompilation Workflow",
        "summary": "Systematic triage and structural recovery for PE, ELF, and Mach-O executables.",
        "steps": [
            "Identify architecture, ABI, symbol table presence, and entropy to detect packing.",
            "Map imports, exports, and string cross-references to locate core dispatch routines.",
            "Reconstruct data structures and calling conventions before translating control flow.",
            "Cross-check decompiled logic against deterministic static test vectors.",
        ],
    },
    "matching-decomp-wall-breaker": {
        "id": "matching-decomp-wall-breaker",
        "title": "Matching Decompilation Wall-Breaker",
        "summary": "Diagnose and resolve register allocation, stack frame, and compiler-inlining mismatches in byte-matching decompilation.",
        "steps": [
            "Isolate the earliest instruction divergence (prologue/stack size vs body regalloc vs epilogue).",
            "Check variable declaration order, signedness, loop induction form, and short-circuit boolean order.",
            "Test minimal source permutations (`if/else` vs ternary, temporary variable reuse, inline helpers).",
            "Lock in compiler flags and verify ABI struct alignment before chasing local scheduling diffs.",
        ],
    },
    "protocol-and-ipc-recovery": {
        "id": "protocol-and-ipc-recovery",
        "title": "Protocol, Schema & IPC Surface Recovery",
        "summary": "Recover message framing, JSON-RPC / protobuf / REST contracts, and schema invariants from static bundles.",
        "steps": [
            "Locate message dispatch tables, method string constants, and schema validators.",
            "Separate transport framing (Content-Length, NDJSON, WebSocket, HTTP) from payload schemas.",
            "Document every observed request/response field alongside explicit residual unknowns.",
        ],
    },
}


_ASAR_SCAN_CHUNK_BYTES = 256 * 1024
_ASAR_SCAN_OVERLAP_BYTES = 128
_ASAR_SCANNABLE_EXTENSIONS = {
    ".js",
    ".mjs",
    ".cjs",
    ".ts",
    ".tsx",
    ".jsx",
    ".json",
    ".py",
    ".md",
    ".html",
    ".htm",
}

_ASAR_SIGNAL_PATTERNS: Dict[str, re.Pattern[bytes]] = {
    "ipc_channels": re.compile(
        rb"(?:ipcMain|ipcRenderer)\.(?:handle|on|once|invoke|send|sendSync)\s*\(|contextBridge\.exposeInMainWorld\s*\("
    ),
    "mcp_refs": re.compile(
        rb"(?i)\b(?:mcp_server|mcpServer|mcpServers|modelcontextprotocol|tools/list|tools/call|jsonrpc)\b"
    ),
    "hook_refs": re.compile(
        rb"\b(?:PreToolUse|PostToolUse|PreCompact|UserPromptSubmit|SessionStart|BeforeTool|AfterTool|beforeShellExecution)\b"
    ),
    "tool_refs": re.compile(
        rb"(?i)\b(?:inputSchema|tool_input|tool_call|functionCall|registerTool|defineTool)\b"
    ),
}


def inspect_asar(
    asar_path: Union[str, Path],
    list_only: bool = True,
    *,
    full_scan: bool = True,
    max_scan_mb: int = 64,
    max_entries: int = 500,
) -> Dict[str, Any]:
    """Pure stdlib Electron ``.asar`` streaming TOC, metadata, and bounded capability scanner."""
    path = Path(asar_path).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(f"ASAR file not found: {asar_path}")

    file_size = path.stat().st_size
    with path.open("rb") as stream:
        head = stream.read(16)
        if len(head) != 16:
            raise ValueError("Truncated ASAR header (expected at least 16 bytes)")
        size_pickle, header_size, payload_size, json_size = struct.unpack("<IIII", head)
        if (
            size_pickle != 4
            or header_size < 8
            or payload_size + 4 != header_size
            or json_size > payload_size - 4
            or 8 + header_size > file_size
        ):
            raise ValueError("Invalid ASAR pickle header sizes")
        if json_size > _MAX_ASAR_HEADER_BYTES:
            raise ValueError("ASAR JSON header exceeds 64 MiB inspection safety limit")
        raw_toc = stream.read(json_size)

        try:
            toc = json.loads(raw_toc.decode("utf-8"))
        except Exception as exc:
            raise ValueError(f"Invalid ASAR UTF-8 JSON index: {exc}") from exc

        if not isinstance(toc, dict) or not isinstance(toc.get("files"), dict):
            raise ValueError("ASAR JSON index is missing root 'files' object")

        cap = max(1, int(max_entries))
        file_count = 0
        dir_count = 0
        total_indexed_bytes = 0
        total_payload_bytes = 0
        extension_counts_raw: Dict[str, int] = {}
        all_files_meta: List[Tuple[int, str, bool]] = []
        entries: List[Dict[str, Any]] = []
        package_json_loc: Optional[Tuple[int, int]] = None
        scannable_files: List[Tuple[int, int]] = []
        data_offset_base = 8 + header_size

        stack: List[Tuple[str, Dict[str, Any]]] = [("", toc["files"])]
        while stack:
            prefix, mapping = stack.pop()
            for name in sorted(mapping.keys(), reverse=True):
                node = mapping[name]
                if not isinstance(name, str) or not isinstance(node, dict):
                    raise ValueError(f"Malformed ASAR entry at {prefix}{name!r}")
                rel = f"{prefix}{name}"
                if "files" in node:
                    if not isinstance(node["files"], dict):
                        raise ValueError(f"Malformed ASAR directory node: {rel}")
                    dir_count += 1
                    stack.append((f"{rel}/", node["files"]))
                else:
                    size_val = int(node.get("size", 0))
                    if size_val < 0:
                        raise ValueError(f"Negative ASAR entry size for {rel}")
                    unpacked = bool(node.get("unpacked", False))
                    offset_val: Optional[int] = None
                    if "offset" in node and not unpacked:
                        offset_val = int(node["offset"])
                        if offset_val < 0 or (data_offset_base + offset_val + size_val) > file_size:
                            raise ValueError(f"ASAR entry escapes archive payload bounds: {rel}")

                    file_count += 1
                    total_indexed_bytes += size_val
                    if not unpacked:
                        total_payload_bytes += size_val

                    ext = Path(rel).suffix.lower() or "(no_ext)"
                    extension_counts_raw[ext] = extension_counts_raw.get(ext, 0) + 1
                    all_files_meta.append((size_val, rel, unpacked))

                    if rel == "package.json" and not unpacked and offset_val is not None:
                        package_json_loc = (offset_val, size_val)

                    if (
                        full_scan
                        and not unpacked
                        and offset_val is not None
                        and size_val > 0
                        and ext in _ASAR_SCANNABLE_EXTENSIONS
                    ):
                        scannable_files.append((offset_val, size_val))

                    if len(entries) < cap:
                        item: Dict[str, Any] = {"path": rel, "size": size_val, "unpacked": unpacked}
                        if not list_only and offset_val is not None:
                            item["offset"] = offset_val
                        entries.append(item)

        package_metadata: Optional[Dict[str, Any]] = None
        if package_json_loc is not None:
            pkg_offset, pkg_size = package_json_loc
            if 0 < pkg_size <= 2 * 1024 * 1024:
                stream.seek(data_offset_base + pkg_offset)
                raw_pkg = stream.read(pkg_size)
                try:
                    pkg_doc = json.loads(raw_pkg.decode("utf-8", errors="replace"))
                    if isinstance(pkg_doc, dict):
                        deps = pkg_doc.get("dependencies")
                        dev_deps = pkg_doc.get("devDependencies")
                        scripts = pkg_doc.get("scripts")
                        package_metadata = {
                            "name": str(pkg_doc.get("name") or ""),
                            "version": str(pkg_doc.get("version") or ""),
                            "main": str(pkg_doc.get("main") or ""),
                            "dependencies_count": len(deps) if isinstance(deps, dict) else 0,
                            "dev_dependencies_count": len(dev_deps) if isinstance(dev_deps, dict) else 0,
                            "scripts": sorted(str(k) for k in scripts.keys()) if isinstance(scripts, dict) else [],
                        }
                except Exception:
                    package_metadata = None

        signal_counts: Dict[str, int] = {
            "ipc_channels": 0,
            "mcp_refs": 0,
            "hook_refs": 0,
            "tool_refs": 0,
        }
        bytes_scanned = 0
        hit_scan_cap = False
        max_scan_bytes = max(0, int(max_scan_mb)) * 1024 * 1024

        if full_scan and max_scan_bytes > 0:
            for f_offset, f_size in scannable_files:
                if bytes_scanned >= max_scan_bytes:
                    hit_scan_cap = True
                    break
                stream.seek(data_offset_base + f_offset)
                remaining = f_size
                carry = b""
                while remaining > 0:
                    budget_left = max_scan_bytes - bytes_scanned
                    if budget_left <= 0:
                        hit_scan_cap = True
                        break
                    to_read = min(_ASAR_SCAN_CHUNK_BYTES, remaining, budget_left)
                    chunk = stream.read(to_read)
                    if not chunk:
                        break
                    bytes_scanned += len(chunk)
                    remaining -= len(chunk)
                    overlap_len = len(carry)
                    window = carry + chunk
                    for sig_key, pattern in _ASAR_SIGNAL_PATTERNS.items():
                        for match in pattern.finditer(window):
                            if match.end() > overlap_len:
                                signal_counts[sig_key] += 1
                    carry = window[-_ASAR_SCAN_OVERLAP_BYTES:] if len(window) > _ASAR_SCAN_OVERLAP_BYTES else window
                if hit_scan_cap:
                    break
        elif full_scan and max_scan_bytes == 0 and scannable_files:
            hit_scan_cap = True

    extension_counts = dict(sorted(extension_counts_raw.items(), key=lambda kv: (-kv[1], kv[0])))
    all_files_meta.sort(key=lambda item: (-item[0], item[1]))
    largest_files = [
        {"path": rel, "size": size_val, "unpacked": unpacked}
        for size_val, rel, unpacked in all_files_meta[:15]
    ]
    capability_signals: Dict[str, Any] = {
        **signal_counts,
        "bytes_scanned": bytes_scanned,
        "full_scan_complete": bool(full_scan and not hit_scan_cap),
    }

    return {
        "ok": True,
        "kind": "electron_asar",
        "path": str(path),
        "size_bytes": file_size,
        "header_size": int(header_size),
        "json_size": int(json_size),
        "file_count": file_count,
        "directory_count": dir_count,
        "total_indexed_bytes": total_indexed_bytes,
        "total_payload_bytes": total_payload_bytes,
        "extension_counts": extension_counts,
        "largest_files": largest_files,
        "package_metadata": package_metadata,
        "capability_signals": capability_signals,
        "entries": entries,
        "files": [e["path"] for e in entries],
        "entries_omitted": max(0, file_count - len(entries)),
        "list_only": bool(list_only),
        "payload_executed": False,
    }


def _detect_magic_format(path: Path, head: bytes, file_size: int) -> str:
    if len(head) >= 16:
        size_pickle, header_size, payload_size, json_size = struct.unpack("<IIII", head[:16])
        if (
            size_pickle == 4
            and header_size >= 8
            and payload_size + 4 == header_size
            and json_size <= payload_size - 4
            and 8 + header_size <= file_size
            and (path.suffix.lower() == ".asar" or head[16:17] == b"{")
        ):
            return "ASAR"
    if head.startswith(b"MZ"):
        return "PE/MZ"
    if head.startswith(b"\x7fELF"):
        return "ELF"
    if head[:4] in (
        b"\xfe\xed\xfa\xce",
        b"\xfe\xed\xfa\xcf",
        b"\xce\xfa\xed\xfe",
        b"\xcf\xfa\xed\xfe",
        b"\xca\xfe\xba\xbe",
        b"\xbe\xba\xfe\xca",
    ):
        return "Mach-O"
    if head.startswith((b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")):
        return "ZIP/VSIX/JAR"
    if head.startswith(b"SQLite format 3\x00"):
        return "SQLite"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "PNG"
    if head.startswith(b"%PDF-"):
        return "PDF"
    if path.suffix.lower() == ".asar":
        return "ASAR"
    if b"\x00" not in head[:512]:
        return "TEXT"
    return "BINARY"


def _classify_decomp_wall(symptom: str) -> Dict[str, Any]:
    s = str(symptom or "").strip().lower()
    if any(tok in s for tok in ("reg", "register", "stack", "frame", "spill", "prologue", "epilogue", "sched")):
        wall = "regalloc_or_stack_frame_mismatch"
        playbook = "matching-decomp-wall-breaker"
        actions = [
            "Compare stack frame size and callee-saved register list first.",
            "Reorder local variable declarations to match compiler allocation order.",
            "Check loop variable scope and temporary expression lifetimes.",
        ]
    elif any(tok in s for tok in ("inline", "inlin", "opt", "o2", "o3", "flag", "compiler")):
        wall = "compiler_optimization_or_inlining_drift"
        playbook = "matching-decomp-wall-breaker"
        actions = [
            "Verify exact compiler version and optimization flags before rewriting logic.",
            "Inspect whether helper functions are marked static/inline in translation unit.",
        ]
    elif any(tok in s for tok in ("asar", "electron", "webpack", "bundle", "minify", "sourcemap", "ipc")):
        wall = "electron_asar_or_js_bundle"
        playbook = "asar-electron-audit"
        actions = [
            "Run `inspect_asar` to enumerate archive index without executing code.",
            "Trace preload scripts, contextBridge calls, and IPC handler registrations.",
        ]
    elif any(tok in s for tok in ("pack", "upx", "entropy", "obfuscat", "anti-debug", "vmprotect", "encrypt")):
        wall = "packed_or_obfuscated_binary"
        playbook = "pe-elf-macho-decomp"
        actions = [
            "Measure section entropy and inspect import table sparsity statically.",
            "Identify standard packer signatures before attempting decompilation.",
        ]
    else:
        wall = "general_static_triage_needed"
        playbook = "static-triage"
        actions = [
            "Collect SHA-256 identity, magic format, and structural inventory via `rea_deconstruct`.",
            "Narrow down the specific divergence or target subsystem before deep decompilation.",
        ]

    return {
        "ok": True,
        "symptom": symptom,
        "wall_type": wall,
        "recommended_playbook": playbook,
        "next_actions": actions,
    }


def rea_deconstruct(
    target_path: str = "",
    action: str = "deconstruct",
    max_files: int = 500,
    query: str = "",
    symptom: str = "",
    limit: int = 20,
) -> Dict[str, Any]:
    """Portable static file/directory/binary inspector, validated REA bundle builder, and methodology playbooks."""
    act = str(action or "deconstruct").strip().lower()

    if act == "list_playbooks":
        items = [
            {"id": pb["id"], "title": pb["title"], "summary": pb["summary"]}
            for pb in list(_REA_PLAYBOOKS.values())[: max(1, int(limit))]
        ]
        return {"ok": True, "count": len(items), "playbooks": items}

    if act == "get_playbook":
        key = str(query or target_path or symptom or "").strip().lower()
        if key in _REA_PLAYBOOKS:
            return {"ok": True, "playbook": _REA_PLAYBOOKS[key]}
        for pid, pb in _REA_PLAYBOOKS.items():
            haystack = f"{pid} {pb['title']} {pb['summary']}".lower()
            if key and key in haystack:
                return {"ok": True, "playbook": pb}
        return {
            "ok": False,
            "error": f"Playbook {key!r} not found",
            "available_playbooks": sorted(_REA_PLAYBOOKS.keys()),
        }

    if act == "classify_wall":
        return _classify_decomp_wall(symptom or query)

    if act != "deconstruct":
        raise ValueError(
            f"Unsupported rea_deconstruct action: {action!r}. "
            "Allowed: deconstruct, list_playbooks, get_playbook, classify_wall"
        )

    if not str(target_path or "").strip():
        raise ValueError("target_path is required when action='deconstruct'")

    path = Path(target_path).expanduser().resolve()
    if not path.exists():
        raise FileNotFoundError(f"Target path not found: {target_path}")

    cap = max(1, min(int(max_files), 10_000))
    now_iso = _utc_now_iso()
    records: List[Dict[str, Any]] = []
    artifacts: List[Dict[str, Any]] = []
    extra: Dict[str, Any] = {}

    if path.is_dir():
        files_inventory: List[Dict[str, Any]] = []
        ext_counts: Dict[str, int] = {}
        total_files = 0
        total_bytes = 0
        skipped_links = 0
        pending = [path]

        while pending:
            folder = pending.pop()
            try:
                with os.scandir(folder) as it:
                    entries_sorted = sorted(it, key=lambda e: e.name)
            except OSError:
                continue
            for entry in entries_sorted:
                try:
                    st = entry.stat(follow_symlinks=False)
                except OSError:
                    continue
                is_reparse = bool(getattr(st, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))
                if entry.is_symlink() or is_reparse:
                    skipped_links += 1
                    continue
                item_path = Path(entry.path)
                if entry.is_dir(follow_symlinks=False):
                    if entry.name not in _SKIP_WALK_DIRS:
                        pending.append(item_path)
                elif entry.is_file(follow_symlinks=False):
                    total_files += 1
                    total_bytes += int(st.st_size)
                    ext = item_path.suffix.lower() or "(no_ext)"
                    ext_counts[ext] = ext_counts.get(ext, 0) + 1
                    if len(files_inventory) < cap:
                        files_inventory.append(
                            {"path": item_path.relative_to(path).as_posix(), "size_bytes": int(st.st_size)}
                        )

        target_meta = {
            "path": str(path),
            "kind": "directory",
            "file_count": total_files,
            "total_bytes": total_bytes,
            "links_skipped": skipped_links,
        }
        artifacts.append(
            {
                "id": "art-directory-tree",
                "kind": "directory_inventory",
                "path": str(path),
                "file_count": total_files,
                "total_bytes": total_bytes,
            }
        )
        records.append(
            {
                "id": "rec-dir-summary",
                "kind": "static_observation",
                "artifact_id": "art-directory-tree",
                "summary": f"Static inventory of {total_files} regular files ({total_bytes} bytes).",
                "extensions": dict(sorted(ext_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:25]),
                "sample_files": files_inventory,
                "files_omitted": max(0, total_files - len(files_inventory)),
            }
        )
    elif path.is_file():
        st = path.stat()
        size_bytes = int(st.st_size)
        sha256 = _sha256_file(path)
        with path.open("rb") as fh:
            head = fh.read(512)
        magic_format = _detect_magic_format(path, head, size_bytes)

        target_meta = {
            "path": str(path),
            "kind": "file",
            "size_bytes": size_bytes,
            "sha256": sha256,
            "magic_format": magic_format,
        }
        artifacts.append(
            {
                "id": "art-primary-file",
                "kind": "binary_or_file",
                "path": str(path),
                "size_bytes": size_bytes,
                "sha256": sha256,
                "magic_format": magic_format,
            }
        )
        records.append(
            {
                "id": "rec-file-magic",
                "kind": "static_observation",
                "artifact_id": "art-primary-file",
                "magic_format": magic_format,
                "magic_hex_prefix": head[:16].hex(),
                "size_bytes": size_bytes,
                "sha256": sha256,
            }
        )
        if magic_format == "ASAR":
            try:
                asar_info = inspect_asar(path, list_only=True, max_entries=cap)
                extra["asar_inspection"] = asar_info
                records.append(
                    {
                        "id": "rec-asar-toc",
                        "kind": "static_observation",
                        "artifact_id": "art-primary-file",
                        "file_count": asar_info["file_count"],
                        "directory_count": asar_info["directory_count"],
                        "total_indexed_bytes": asar_info["total_indexed_bytes"],
                    }
                )
            except ValueError as exc:
                extra["asar_inspection"] = {"ok": False, "error": str(exc)}
                records.append(
                    {
                        "id": "rec-asar-error",
                        "kind": "static_observation",
                        "artifact_id": "art-primary-file",
                        "parse_error": str(exc),
                    }
                )
    else:
        raise ValueError(f"Target must be a regular file or directory: {target_path}")

    bundle: Dict[str, Any] = {
        "schema_version": "1.0",
        "bundle_id": f"rea-{uuid.uuid4().hex[:12]}",
        "generated_at": now_iso,
        "payload_executed": False,
        "target": target_meta,
        "artifacts": artifacts,
        "records": records,
        "limitations": [
            "Static metadata and structural inspection only; target payload was never executed."
        ],
    }

    return {
        "ok": True,
        "target_path": str(path),
        "schema_version": "1.0",
        "validated": True,
        "evidence_record_count": len(records),
        "artifact_count": len(artifacts),
        "bundle": bundle,
        **extra,
    }


# =============================================================================
# 6. PixelWorld PEAP (Plan-Execute-Assess-Polish) Convergence Ledger
# =============================================================================


def pixelworld_peap(
    action: str = "status",
    params: Optional[Dict[str, Any]] = None,
    *,
    omni_home: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Plan-Execute-Assess-Polish convergence ledger persisted under ``$OMNI_HOME/state/peap/``."""
    p = dict(params or {})
    act = str(action or "status").strip().lower()
    state_dir = _resolve_state_home(omni_home) / "state" / "peap"
    state_dir.mkdir(parents=True, exist_ok=True)
    raw_run_id = str(p.get("run_id") or "").strip()

    if act == "list":
        runs = sorted(fp.stem for fp in state_dir.glob("*.json"))
        return {"ok": True, "state_dir": str(state_dir), "run_count": len(runs), "runs": runs}

    if act == "plan":
        rid = _validate_run_id(raw_run_id) if raw_run_id else f"peap_{uuid.uuid4().hex[:10]}"
        target_score = max(0.0, min(1.0, float(p.get("target_score", 0.9))))
        max_iter = max(1, int(p.get("max_iterations", 5)))
        ledger: Dict[str, Any] = {
            "run_id": rid,
            "phase": "plan",
            "status": "in_progress",
            "objective": str(p.get("objective") or "Unspecified PEAP convergence objective"),
            "criteria": [str(c) for c in (p.get("criteria") or [])],
            "target_score": target_score,
            "max_iterations": max_iter,
            "best_score": 0.0,
            "converged": False,
            "iterations": [],
            "created_at": _utc_now_iso(),
            "updated_at": _utc_now_iso(),
        }
        _atomic_write_text(state_dir / f"{rid}.json", json.dumps(ledger, indent=2, ensure_ascii=False) + "\n")
        return {"ok": True, **ledger}

    if not raw_run_id:
        if act == "status":
            runs = sorted(fp.stem for fp in state_dir.glob("*.json"))
            return {
                "ok": True,
                "status": "READY",
                "state_dir": str(state_dir),
                "active_runs": len(runs),
                "runs": runs[-10:],
                "optional_deps": {"pillow": _has_module("PIL"), "numpy": _has_module("numpy")},
            }
        raise ValueError("run_id is required for this pixelworld_peap action")

    rid = _validate_run_id(raw_run_id)
    fpath = state_dir / f"{rid}.json"
    if not fpath.is_file():
        raise FileNotFoundError(f"PEAP ledger run not found: {rid}")
    ledger = json.loads(fpath.read_text(encoding="utf-8", errors="replace"))

    if act == "status":
        return {"ok": True, **ledger}

    if act == "assess":
        score = max(0.0, min(1.0, float(p.get("score", 0.0))))
        target_score = float(ledger.get("target_score", 0.9))
        iters = list(ledger.get("iterations") or [])
        iter_num = len(iters) + 1
        passed = bool(p.get("passed", score >= target_score))
        rec = {
            "iteration": iter_num,
            "ts": _utc_now_iso(),
            "score": round(score, 4),
            "passed": passed,
            "notes": str(p.get("notes") or ""),
            "polish_actions": [str(a) for a in (p.get("polish_actions") or [])],
            "evidence": str(p.get("evidence") or ""),
        }
        iters.append(rec)
        ledger["iterations"] = iters
        ledger["best_score"] = round(max(float(ledger.get("best_score", 0.0)), score), 4)
        converged = passed or ledger["best_score"] >= target_score
        ledger["converged"] = converged
        ledger["phase"] = "converged" if converged else "polish"
        ledger["updated_at"] = _utc_now_iso()
        _atomic_write_text(fpath, json.dumps(ledger, indent=2, ensure_ascii=False) + "\n")
        return {"ok": True, **ledger}

    if act == "complete":
        ledger["phase"] = "complete"
        ledger["status"] = "completed"
        ledger["final_summary"] = str(p.get("summary") or p.get("final_summary") or "")
        ledger["completed_at"] = _utc_now_iso()
        ledger["updated_at"] = _utc_now_iso()
        _atomic_write_text(fpath, json.dumps(ledger, indent=2, ensure_ascii=False) + "\n")
        return {"ok": True, **ledger}

    raise ValueError(f"Unsupported pixelworld_peap action: {action!r}. Allowed: status, list, plan, assess, complete")


__all__ = [
    "codex_apply_patch",
    "scale_coordinates",
    "lcu_computer_use",
    "distill_dom_html",
    "browser_harness_action",
    "long_horizon_loop",
    "inspect_asar",
    "rea_deconstruct",
    "pixelworld_peap",
]
