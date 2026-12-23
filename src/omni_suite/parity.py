"""Clean-room cross-harness parity core for Omni Suite v1.7.0 (``omni-parity``).

Pure Python >=3.10 standard library only (zero third-party runtime dependencies):
1. Checkpoints & Rewind (``checkpoint_create``, ``checkpoint_list``, ``checkpoint_diff``,
   ``checkpoint_rewind``) with strict workspace containment and atomic snapshots.
2. Git Worktree Isolation (``worktree_create``, ``worktree_list``, ``worktree_diff``,
   ``worktree_remove``) creating isolated ``omni-wt/<slug>`` branches.
3. Independent Non-Interactive Code Review (``review_diff``) with deterministic secret/PII
   scanning, Python/JSON/TOML syntax verification, risky pattern auditing, scope checks,
   and an independent peer-review prompt.
4. Durable Cross-Harness Sessions (``session_create``, ``session_list``, ``session_fork``,
   ``session_export``, ``session_import``, ``session_archive``) with secret-redacted bundles.
5. Live Honest Capability Parity Matrix (``compute_parity_matrix``) reporting installed
   harnesses (including OpenHands / Agent Canvas) and 18 capability tiers honestly labeled
   ``native_omni``, ``peer_delegated``, or ``cloud_only``.
"""

from __future__ import annotations

import argparse
import ast
import copy
import datetime as _dt
import difflib
import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

try:
    import tomllib  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - Python 3.10 fallback
    tomllib = None  # type: ignore[assignment]

from . import configure_utf8_stdio, get_omni_home

MAX_CHECKPOINTS = 100

_SESSION_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_WORKTREE_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,48}$")
_CHECKPOINT_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,95}$")
_WIN_DRIVE_RE = re.compile(r"^[A-Za-z]:")

_CHECKPOINT_SEQ = 0

_SOURCE_EXTENSIONS = {
    ".py",
    ".js",
    ".mjs",
    ".cjs",
    ".ts",
    ".tsx",
    ".jsx",
    ".go",
    ".rs",
    ".java",
    ".kt",
    ".cs",
    ".c",
    ".cc",
    ".cpp",
    ".h",
    ".hpp",
    ".rb",
    ".php",
    ".swift",
    ".sh",
    ".ps1",
}

_RISKY_PATTERNS: Tuple[Tuple[str, re.Pattern[str], str], ...] = (
    (
        "risky_eval",
        re.compile(r"\beval\s*\("),
        "Use of eval() can execute arbitrary untrusted code.",
    ),
    (
        "risky_exec",
        re.compile(r"\bexec\s*\("),
        "Use of exec() can execute arbitrary untrusted code.",
    ),
    (
        "risky_shell_true",
        re.compile(r"\bshell\s*=\s*True\b"),
        "subprocess call with shell=True risks shell injection.",
    ),
    (
        "bare_except",
        re.compile(r"^\s*except\s*:"),
        "Bare except: catches SystemExit/KeyboardInterrupt and masks errors.",
    ),
    (
        "tls_verification_disabled",
        re.compile(r"(?i)\bNODE_TLS_REJECT_UNAUTHORIZED\s*=\s*[\"']?0[\"']?"),
        "Disabling TLS certificate verification (NODE_TLS_REJECT_UNAUTHORIZED=0) is unsafe.",
    ),
)

_DETECTED_HARNESS_CLIS: Tuple[str, ...] = (
    "claude",
    "codex",
    "gemini",
    "agy",
    "opencode",
    "openhands",
    "hermes",
)

_HARNESS_CLI_ALIASES: Dict[str, Tuple[str, ...]] = {
    "openhands": ("openhands", "agent-canvas"),
}


def _utc_now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _resolve_omni_home(omni_home: Optional[Union[str, Path]] = None) -> Path:
    if omni_home is not None and str(omni_home).strip():
        return Path(omni_home).expanduser().resolve()
    return get_omni_home().resolve()


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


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


def _atomic_write_text(path: Path, text: str) -> None:
    _atomic_write_bytes(path, text.encode("utf-8", errors="replace"))


def _atomic_write_json(path: Path, payload: Any) -> None:
    text = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    _atomic_write_text(path, text)


def _validate_session_slug(session_id: str) -> str:
    cleaned = str(session_id or "").strip()
    if not cleaned or not _SESSION_SLUG_RE.match(cleaned):
        raise ValueError(
            f"Invalid session_id {session_id!r}: must match ^[a-z0-9][a-z0-9_-]{{0,63}}$"
        )
    return cleaned


def _validate_worktree_slug(name: str) -> str:
    cleaned = str(name or "").strip()
    if not cleaned or not _WORKTREE_SLUG_RE.match(cleaned):
        raise ValueError(
            f"Invalid worktree name {name!r}: must match ^[a-z0-9][a-z0-9_-]{{0,48}}$"
        )
    return cleaned


def _validate_checkpoint_id(checkpoint_id: str) -> str:
    cleaned = str(checkpoint_id or "").strip()
    if (
        not cleaned
        or ".." in cleaned
        or "/" in cleaned
        or "\\" in cleaned
        or not _CHECKPOINT_ID_RE.match(cleaned)
    ):
        raise ValueError(f"Invalid checkpoint_id {checkpoint_id!r}")
    return cleaned


def _safe_workspace_file(workspace: Union[str, Path], raw_path: Union[str, Path]) -> Tuple[Path, str]:
    """Resolve a file path strictly inside ``workspace``; raise ``ValueError`` on ``..`` or escape."""
    ws_root = Path(workspace).expanduser().resolve()
    cleaned = str(raw_path or "").strip()
    if not cleaned:
        raise ValueError("File path cannot be empty")
    if "\x00" in cleaned:
        raise ValueError(f"File path contains NUL byte: {raw_path!r}")

    norm_parts = cleaned.replace("\\", "/").split("/")
    if any(part == ".." for part in norm_parts):
        raise ValueError(f"Path traversal ('..') is forbidden: {raw_path!r}")

    raw_p = Path(cleaned)
    is_abs = cleaned.startswith(("/", "\\")) or bool(_WIN_DRIVE_RE.match(cleaned)) or raw_p.is_absolute()
    if is_abs:
        candidate = raw_p.expanduser().resolve()
    else:
        rel_parts = [part for part in norm_parts if part and part != "."]
        if not rel_parts:
            raise ValueError(f"File path must reference a file inside workspace: {raw_path!r}")
        candidate = (ws_root / Path(*rel_parts)).resolve()

    try:
        rel_obj = candidate.relative_to(ws_root)
    except ValueError as exc:
        raise ValueError(f"Path escapes workspace root: {raw_path!r}") from exc

    rel_posix = rel_obj.as_posix()
    if not rel_posix or rel_posix == ".":
        raise ValueError(f"Path must point to a file, not the workspace root: {raw_path!r}")
    if candidate.exists() and candidate.is_dir():
        raise ValueError(f"Expected file path, got directory: {raw_path!r}")

    return candidate, rel_posix


def _run_git(repo_path: Path, args: Sequence[str], timeout: float = 30.0) -> Tuple[int, str, str]:
    git_bin = shutil.which("git")
    if not git_bin:
        return 127, "", "git executable not found on PATH"
    try:
        proc = subprocess.run(
            [git_bin, "-C", str(repo_path), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        return int(proc.returncode), proc.stdout, proc.stderr
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, "", str(exc)


def _require_git_root(repo_path: Union[str, Path]) -> Path:
    resolved = Path(repo_path).expanduser().resolve()
    if not resolved.exists():
        raise FileNotFoundError(f"Repository path not found: {repo_path}")
    rc, out, err = _run_git(resolved, ["rev-parse", "--show-toplevel"])
    if rc != 0 or not out.strip():
        detail = (err or out).strip() or "not a git repository"
        raise ValueError(f"Not a valid git repository ({resolved}): {detail}")
    return Path(out.strip()).resolve()


def _redact_recursive(value: Any) -> Any:
    """Recursively redact strings inside nested dicts/lists via ``handoff.redact_sensitive_text``."""
    from . import handoff

    if isinstance(value, str):
        return handoff.redact_sensitive_text(value)
    if isinstance(value, list):
        return [_redact_recursive(item) for item in value]
    if isinstance(value, tuple):
        return [_redact_recursive(item) for item in value]
    if isinstance(value, dict):
        return {str(k): _redact_recursive(v) for k, v in value.items()}
    return value


# =============================================================================
# 1. Checkpoints & Rewind
# =============================================================================


def _checkpoints_session_dir(session_id: str, omni_home: Optional[Union[str, Path]] = None) -> Path:
    slug = _validate_session_slug(session_id)
    return _resolve_omni_home(omni_home) / "state" / "checkpoints" / slug


def _next_checkpoint_id() -> Tuple[str, int, str]:
    global _CHECKPOINT_SEQ
    _CHECKPOINT_SEQ += 1
    now = _dt.datetime.now(_dt.timezone.utc)
    stamp = now.strftime("%Y%m%dT%H%M%S")
    usec = now.microsecond
    seq = _CHECKPOINT_SEQ
    token = secrets.token_hex(2)
    cp_id = f"cp-{stamp}-{usec:06d}-{seq:06d}-{token}"
    iso = now.replace(microsecond=0).isoformat().replace("+00:00", "Z")
    return cp_id, seq, iso


def _load_checkpoint_manifests(session_dir: Path) -> List[Tuple[Path, Dict[str, Any]]]:
    if not session_dir.is_dir():
        return []
    loaded: List[Tuple[Path, Dict[str, Any]]] = []
    for child in session_dir.iterdir():
        if not child.is_dir():
            continue
        manifest_path = child / "manifest.json"
        if not manifest_path.is_file():
            continue
        try:
            data = json.loads(manifest_path.read_text(encoding="utf-8", errors="replace"))
        except Exception:
            continue
        if isinstance(data, dict) and data.get("checkpoint_id"):
            loaded.append((child, data))
    loaded.sort(
        key=lambda item: (
            float(item[1].get("created_epoch", 0.0)),
            int(item[1].get("created_seq", 0)),
            str(item[1].get("checkpoint_id", "")),
        )
    )
    return loaded


def checkpoint_create(
    workspace: Union[str, Path],
    files: Sequence[Union[str, Path]],
    *,
    session_id: str = "default",
    label: str = "",
    state_snapshot: Optional[Dict[str, Any]] = None,
    omni_home: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Atomically snapshot workspace files + optional state under ``$OMNI_HOME/state/checkpoints/<session_id>/``."""
    slug = _validate_session_slug(session_id)
    ws_root = Path(workspace).expanduser().resolve()
    if not ws_root.is_dir():
        raise FileNotFoundError(f"Workspace directory not found: {workspace}")

    raw_files: Sequence[Union[str, Path]] = [files] if isinstance(files, (str, Path)) else list(files or ())

    # Pre-validate ALL file paths before writing anything on disk
    resolved_files: List[Tuple[Path, str]] = []
    seen_rel: set[str] = set()
    for raw_file in raw_files:
        abs_path, rel_posix = _safe_workspace_file(ws_root, raw_file)
        if rel_posix not in seen_rel:
            seen_rel.add(rel_posix)
            resolved_files.append((abs_path, rel_posix))

    cp_id, seq, created_at = _next_checkpoint_id()
    created_epoch = time.time()
    session_dir = _checkpoints_session_dir(slug, omni_home=omni_home)
    cp_dir = session_dir / cp_id
    blobs_dir = cp_dir / "blobs"
    blobs_dir.mkdir(parents=True, exist_ok=True)

    file_records: List[Dict[str, Any]] = []
    for idx, (abs_path, rel_posix) in enumerate(resolved_files):
        if abs_path.is_file():
            raw_bytes = abs_path.read_bytes()
            digest = _sha256_bytes(raw_bytes)
            blob_name = f"{idx:04d}_{digest[:16]}.blob"
            _atomic_write_bytes(blobs_dir / blob_name, raw_bytes)
            file_records.append(
                {
                    "relative_path": rel_posix,
                    "existed": True,
                    "sha256": digest,
                    "size_bytes": len(raw_bytes),
                    "blob_name": blob_name,
                }
            )
        else:
            file_records.append(
                {
                    "relative_path": rel_posix,
                    "existed": False,
                    "sha256": None,
                    "size_bytes": 0,
                    "blob_name": None,
                }
            )

    manifest: Dict[str, Any] = {
        "schema_version": "1.0",
        "checkpoint_id": cp_id,
        "session_id": slug,
        "label": str(label or "").strip(),
        "created_at": created_at,
        "created_epoch": created_epoch,
        "created_seq": seq,
        "workspace": str(ws_root),
        "files": file_records,
        "state_snapshot": copy.deepcopy(state_snapshot) if state_snapshot is not None else None,
    }
    _atomic_write_json(cp_dir / "manifest.json", manifest)

    # Prune oldest checkpoints beyond MAX_CHECKPOINTS
    pruned_count = 0
    existing = _load_checkpoint_manifests(session_dir)
    if len(existing) > MAX_CHECKPOINTS:
        overflow = len(existing) - MAX_CHECKPOINTS
        for old_dir, _old_manifest in existing[:overflow]:
            if old_dir.resolve() == cp_dir.resolve():
                continue
            try:
                shutil.rmtree(old_dir)
                pruned_count += 1
            except OSError:
                pass

    return {
        "ok": True,
        "checkpoint_id": cp_id,
        "session_id": slug,
        "label": manifest["label"],
        "created_at": created_at,
        "workspace": str(ws_root),
        "checkpoint_dir": str(cp_dir),
        "file_count": len(file_records),
        "files": [rec["relative_path"] for rec in file_records],
        "file_digests": {rec["relative_path"]: rec["sha256"] for rec in file_records},
        "has_state_snapshot": state_snapshot is not None,
        "pruned_count": pruned_count,
        "max_checkpoints": MAX_CHECKPOINTS,
    }


def checkpoint_list(
    *,
    session_id: str = "default",
    omni_home: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """List checkpoints for ``session_id`` newest-first."""
    slug = _validate_session_slug(session_id)
    session_dir = _checkpoints_session_dir(slug, omni_home=omni_home)
    manifests = _load_checkpoint_manifests(session_dir)

    items: List[Dict[str, Any]] = []
    for _dir, data in reversed(manifests):
        _raw_fe = data.get("files")
        f_entries: List[Any] = _raw_fe if isinstance(_raw_fe, list) else []
        rel_files = [
            str(entry.get("relative_path") or "")
            for entry in f_entries
            if isinstance(entry, dict) and entry.get("relative_path")
        ]
        items.append(
            {
                "checkpoint_id": str(data.get("checkpoint_id") or ""),
                "label": str(data.get("label") or ""),
                "created_at": str(data.get("created_at") or ""),
                "file_count": len(rel_files),
                "files": rel_files,
                "has_state_snapshot": data.get("state_snapshot") is not None,
            }
        )

    return {
        "ok": True,
        "session_id": slug,
        "count": len(items),
        "checkpoints": items,
    }


def _load_single_checkpoint(
    checkpoint_id: str,
    *,
    session_id: str = "default",
    omni_home: Optional[Union[str, Path]] = None,
) -> Tuple[Path, Dict[str, Any]]:
    slug = _validate_session_slug(session_id)
    cp_id = _validate_checkpoint_id(checkpoint_id)
    cp_dir = _checkpoints_session_dir(slug, omni_home=omni_home) / cp_id
    manifest_path = cp_dir / "manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Checkpoint {cp_id!r} not found in session {slug!r}")
    data = json.loads(manifest_path.read_text(encoding="utf-8", errors="replace"))
    if not isinstance(data, dict):
        raise ValueError(f"Corrupted checkpoint manifest: {manifest_path}")
    return cp_dir, data


def checkpoint_diff(
    workspace: Union[str, Path],
    checkpoint_id: str,
    *,
    session_id: str = "default",
    omni_home: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Compute ``difflib.unified_diff`` per snapshotted file between checkpoint and current workspace."""
    slug = _validate_session_slug(session_id)
    cp_dir, manifest = _load_single_checkpoint(checkpoint_id, session_id=slug, omni_home=omni_home)
    ws_root = Path(workspace).expanduser().resolve()

    file_diffs: List[Dict[str, Any]] = []
    diffs_by_path: Dict[str, str] = {}
    combined_chunks: List[str] = []
    changed_count = 0

    for rec in manifest.get("files") or []:
        if not isinstance(rec, dict):
            continue
        rel_posix = str(rec.get("relative_path") or "")
        target_path, _ = _safe_workspace_file(ws_root, rel_posix)

        existed_cp = bool(rec.get("existed", False))
        cp_sha = rec.get("sha256")
        cp_text = ""
        if existed_cp and rec.get("blob_name"):
            blob_path = cp_dir / "blobs" / str(rec["blob_name"])
            if blob_path.is_file():
                cp_text = blob_path.read_bytes().decode("utf-8", errors="replace")

        existed_cur = target_path.is_file()
        cur_sha: Optional[str] = None
        cur_text = ""
        if existed_cur:
            cur_bytes = target_path.read_bytes()
            cur_sha = _sha256_bytes(cur_bytes)
            cur_text = cur_bytes.decode("utf-8", errors="replace")

        if existed_cp and not existed_cur:
            status = "deleted"
        elif not existed_cp and existed_cur:
            status = "created"
        elif cp_sha == cur_sha:
            status = "unchanged"
        else:
            status = "modified"

        diff_lines = list(
            difflib.unified_diff(
                cp_text.splitlines(),
                cur_text.splitlines(),
                fromfile=f"checkpoint/{rel_posix}",
                tofile=f"workspace/{rel_posix}",
                lineterm="",
            )
        )
        diff_str = "\n".join(diff_lines)
        changed = status != "unchanged"
        if changed:
            changed_count += 1
        if diff_str:
            combined_chunks.append(diff_str)

        diffs_by_path[rel_posix] = diff_str
        file_diffs.append(
            {
                "relative_path": rel_posix,
                "status": status,
                "changed": changed,
                "checkpoint_sha256": cp_sha,
                "current_sha256": cur_sha,
                "diff": diff_str,
            }
        )

    return {
        "ok": True,
        "checkpoint_id": str(manifest["checkpoint_id"]),
        "session_id": slug,
        "workspace": str(ws_root),
        "changed_count": changed_count,
        "files": file_diffs,
        "diffs": diffs_by_path,
        "unified_diff": "\n".join(combined_chunks),
    }


def checkpoint_rewind(
    workspace: Union[str, Path],
    checkpoint_id: str,
    *,
    mode: str = "restore_code",
    session_id: str = "default",
    dry_run: bool = False,
    omni_home: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Rewind workspace files and/or captured state snapshot from a checkpoint."""
    clean_mode = str(mode or "restore_code").strip().lower()
    if clean_mode not in ("restore_code", "restore_state", "restore_both"):
        raise ValueError(
            f"Unsupported rewind mode {mode!r}. Allowed: restore_code, restore_state, restore_both"
        )

    slug = _validate_session_slug(session_id)
    cp_dir, manifest = _load_single_checkpoint(checkpoint_id, session_id=slug, omni_home=omni_home)
    ws_root = Path(workspace).expanduser().resolve()

    restored_files: List[str] = []
    removed_files: List[str] = []

    if clean_mode in ("restore_code", "restore_both"):
        plan: List[Tuple[Dict[str, Any], Path, str]] = []
        for rec in manifest.get("files") or []:
            if not isinstance(rec, dict):
                continue
            rel_posix = str(rec.get("relative_path") or "")
            target_path, safe_rel = _safe_workspace_file(ws_root, rel_posix)
            plan.append((rec, target_path, safe_rel))

        for rec, target_path, safe_rel in plan:
            if rec.get("existed", False):
                blob_name = str(rec.get("blob_name") or "")
                blob_path = cp_dir / "blobs" / blob_name
                if not blob_path.is_file():
                    raise FileNotFoundError(f"Checkpoint blob missing for {safe_rel}: {blob_name}")
                if not dry_run:
                    _atomic_write_bytes(target_path, blob_path.read_bytes())
                restored_files.append(safe_rel)
            else:
                if target_path.is_file():
                    if not dry_run:
                        target_path.unlink()
                    removed_files.append(safe_rel)

    state_out = (
        copy.deepcopy(manifest.get("state_snapshot"))
        if clean_mode in ("restore_state", "restore_both")
        else None
    )

    return {
        "ok": True,
        "checkpoint_id": str(manifest["checkpoint_id"]),
        "session_id": slug,
        "workspace": str(ws_root),
        "mode": clean_mode,
        "dry_run": bool(dry_run),
        "restored_files": restored_files,
        "removed_files": removed_files,
        "state_snapshot": state_out,
    }


# =============================================================================
# 2. Git Worktree Isolation
# =============================================================================


def worktree_create(
    repo_path: Union[str, Path],
    name: str,
    *,
    base_ref: str = "HEAD",
    worktrees_root: Optional[Union[str, Path]] = None,
    dry_run: bool = False,
    omni_home: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Create an isolated git worktree on branch ``omni-wt/<name>``."""
    slug = _validate_worktree_slug(name)
    repo_root = _require_git_root(repo_path)
    repo_slug = re.sub(r"[^A-Za-z0-9_.-]+", "-", repo_root.name).strip("-") or "repo"
    branch = f"omni-wt/{slug}"
    clean_base = str(base_ref or "HEAD").strip() or "HEAD"

    if worktrees_root is not None and str(worktrees_root).strip():
        target_path = (Path(worktrees_root).expanduser().resolve() / slug).resolve()
    else:
        target_path = (_resolve_omni_home(omni_home) / "worktrees" / repo_slug / slug).resolve()

    git_args = ["worktree", "add", "-b", branch, str(target_path), clean_base]
    if dry_run:
        return {
            "ok": True,
            "dry_run": True,
            "created": False,
            "repo_root": str(repo_root),
            "name": slug,
            "branch": branch,
            "base_ref": clean_base,
            "worktree_path": str(target_path),
            "command": ["git", "-C", str(repo_root), *git_args],
        }

    target_path.parent.mkdir(parents=True, exist_ok=True)
    rc, out, err = _run_git(repo_root, git_args)
    if rc != 0:
        return {
            "ok": False,
            "dry_run": False,
            "created": False,
            "repo_root": str(repo_root),
            "name": slug,
            "branch": branch,
            "worktree_path": str(target_path),
            "error": (err or out).strip() or f"git worktree add exited with code {rc}",
        }

    return {
        "ok": True,
        "dry_run": False,
        "created": True,
        "repo_root": str(repo_root),
        "name": slug,
        "branch": branch,
        "base_ref": clean_base,
        "worktree_path": str(target_path.resolve()),
    }


def worktree_list(repo_path: Union[str, Path]) -> Dict[str, Any]:
    """Parse ``git worktree list --porcelain`` into structured entries."""
    repo_root = _require_git_root(repo_path)
    rc, out, err = _run_git(repo_root, ["worktree", "list", "--porcelain"])
    if rc != 0:
        return {
            "ok": False,
            "repo_root": str(repo_root),
            "count": 0,
            "worktrees": [],
            "error": (err or out).strip() or f"git worktree list exited with code {rc}",
        }

    worktrees: List[Dict[str, Any]] = []
    current: Dict[str, Any] = {}

    def _flush() -> None:
        nonlocal current
        if not current:
            return
        branch_ref = str(current.get("branch_ref") or "")
        branch_short = branch_ref[len("refs/heads/") :] if branch_ref.startswith("refs/heads/") else branch_ref
        worktrees.append(
            {
                "path": str(current.get("path") or ""),
                "head": str(current.get("head") or ""),
                "branch": branch_short,
                "branch_ref": branch_ref,
                "detached": bool(current.get("detached", False)),
                "bare": bool(current.get("bare", False)),
                "locked": bool(current.get("locked", False)),
                "prunable": bool(current.get("prunable", False)),
                "is_omni_worktree": branch_short.startswith("omni-wt/"),
            }
        )
        current = {}

    for raw_line in out.splitlines():
        line = raw_line.strip()
        if not line:
            _flush()
            continue
        if line.startswith("worktree "):
            _flush()
            current["path"] = line[len("worktree ") :].strip()
        elif line.startswith("HEAD "):
            current["head"] = line[len("HEAD ") :].strip()
        elif line.startswith("branch "):
            current["branch_ref"] = line[len("branch ") :].strip()
        elif line == "detached":
            current["detached"] = True
        elif line == "bare":
            current["bare"] = True
        elif line.startswith("locked"):
            current["locked"] = True
        elif line.startswith("prunable"):
            current["prunable"] = True
    _flush()

    return {
        "ok": True,
        "repo_root": str(repo_root),
        "count": len(worktrees),
        "worktrees": worktrees,
    }


def worktree_diff(
    worktree_path: Union[str, Path],
    *,
    base_ref: str = "HEAD",
    max_diff_chars: int = 16_000,
) -> Dict[str, Any]:
    """Return changed files and a bounded diff summary for ``worktree_path``."""
    wt_root = _require_git_root(worktree_path)
    clean_base = str(base_ref or "HEAD").strip() or "HEAD"
    cap = max(512, int(max_diff_chars))

    changed_set: set[str] = set()
    rc_names, out_names, _ = _run_git(wt_root, ["diff", "--name-only", clean_base])
    if rc_names == 0:
        for ln in out_names.splitlines():
            if ln.strip():
                changed_set.add(ln.strip())

    rc_st, out_st, _ = _run_git(wt_root, ["status", "--porcelain"])
    untracked: List[str] = []
    if rc_st == 0:
        for ln in out_st.splitlines():
            if not ln.strip():
                continue
            code = ln[:2]
            rel = ln[3:].strip() if len(ln) > 3 else ""
            if " -> " in rel:
                rel = rel.split(" -> ", 1)[1].strip()
            if rel:
                changed_set.add(rel)
                if code == "??":
                    untracked.append(rel)

    rc_stat, out_stat, _ = _run_git(wt_root, ["diff", "--stat", clean_base])
    rc_diff, out_diff, err_diff = _run_git(wt_root, ["diff", clean_base])
    if rc_diff != 0:
        rc_diff, out_diff, err_diff = _run_git(wt_root, ["diff"])
        if rc_diff != 0:
            return {
                "ok": False,
                "worktree_path": str(wt_root),
                "base_ref": clean_base,
                "error": (err_diff or out_diff).strip() or "git diff failed",
            }

    truncated = len(out_diff) > cap
    bounded_diff = out_diff[:cap] + ("\n... [diff truncated]" if truncated else "")
    changed_files = sorted(changed_set)

    return {
        "ok": True,
        "worktree_path": str(wt_root),
        "base_ref": clean_base,
        "changed_count": len(changed_files),
        "changed_files": changed_files,
        "untracked_files": sorted(untracked),
        "stat": out_stat.strip() if rc_stat == 0 else "",
        "diff": bounded_diff,
        "truncated": truncated,
    }


def worktree_remove(
    repo_path: Union[str, Path],
    worktree_path: Union[str, Path],
    *,
    force: bool = False,
    delete_branch: bool = False,
) -> Dict[str, Any]:
    """Remove a git worktree via ``git worktree remove`` and optionally delete its branch."""
    repo_root = _require_git_root(repo_path)
    wt_resolved = Path(worktree_path).expanduser().resolve()
    wt_norm = os.path.normcase(str(wt_resolved))

    branch_name = ""
    listed = worktree_list(repo_root)
    if listed.get("ok"):
        for item in listed.get("worktrees", []):
            item_path = item.get("path") or ""
            try:
                cand_norm = os.path.normcase(str(Path(item_path).expanduser().resolve()))
            except OSError:
                cand_norm = os.path.normcase(item_path)
            if cand_norm == wt_norm:
                branch_name = str(item.get("branch") or "")
                break

    args = ["worktree", "remove"]
    if force:
        args.append("--force")
    args.append(str(wt_resolved))

    rc, out, err = _run_git(repo_root, args)
    if rc != 0:
        return {
            "ok": False,
            "removed": False,
            "repo_root": str(repo_root),
            "worktree_path": str(wt_resolved),
            "branch": branch_name,
            "branch_deleted": False,
            "error": (err or out).strip() or f"git worktree remove exited with code {rc}",
        }

    branch_deleted = False
    branch_error = ""
    if delete_branch and branch_name and branch_name not in ("main", "master", "HEAD"):
        rc_b, out_b, err_b = _run_git(repo_root, ["branch", "-D", branch_name])
        if rc_b == 0:
            branch_deleted = True
        else:
            branch_error = (err_b or out_b).strip()

    res: Dict[str, Any] = {
        "ok": True,
        "removed": True,
        "repo_root": str(repo_root),
        "worktree_path": str(wt_resolved),
        "branch": branch_name,
        "branch_deleted": branch_deleted,
    }
    if branch_error:
        res["branch_delete_warning"] = branch_error
    return res


# =============================================================================
# 3. Independent Non-Interactive Code Review (codex review parity)
# =============================================================================


def _is_test_path(rel_path: str) -> bool:
    norm = rel_path.replace("\\", "/").lower()
    parts = norm.split("/")
    name = parts[-1] if parts else norm
    if any(p in ("test", "tests", "__tests__", "spec", "specs") for p in parts[:-1]):
        return True
    if name.startswith("test_") or name.endswith("_test.py") or name.endswith(".spec.ts") or name.endswith(".test.ts"):
        return True
    if name.endswith(".spec.js") or name.endswith(".test.js") or name.endswith("_test.go"):
        return True
    return False


def _is_source_path(rel_path: str) -> bool:
    if _is_test_path(rel_path):
        return False
    return Path(rel_path).suffix.lower() in _SOURCE_EXTENSIONS


def _read_review_file_content(
    repo_root: Path,
    rel_path: str,
    *,
    mode: str,
    commit_ref: str,
) -> Optional[str]:
    if mode == "commit":
        rc, out, _ = _run_git(repo_root, ["show", f"{commit_ref}:{rel_path}"])
        if rc == 0:
            return out
    disk_path = repo_root / Path(*rel_path.replace("\\", "/").split("/"))
    if disk_path.is_file():
        try:
            raw = disk_path.read_bytes()
        except OSError:
            return None
        if b"\x00" in raw[:4096]:
            return None
        return raw.decode("utf-8", errors="replace")
    return None


def review_diff(
    repo_path: Union[str, Path],
    *,
    mode: str = "uncommitted",
    base_ref: str = "main",
    commit_ref: str = "HEAD",
    custom_focus: str = "",
    max_files_warn: int = 5,
) -> Dict[str, Any]:
    """Run deterministic non-interactive code review over uncommitted, base-branch, or commit diffs."""
    from . import handoff

    clean_mode = str(mode or "uncommitted").strip().lower()
    if clean_mode not in ("uncommitted", "base", "commit"):
        raise ValueError(f"Unsupported review mode {mode!r}. Allowed: uncommitted, base, commit")

    repo_root = _require_git_root(repo_path)
    files_set: set[str] = set()
    diff_text = ""

    if clean_mode == "uncommitted":
        rc_st, out_st, _ = _run_git(repo_root, ["status", "--porcelain"])
        if rc_st == 0:
            for ln in out_st.splitlines():
                if not ln.strip():
                    continue
                rel = ln[3:].strip() if len(ln) > 3 else ""
                if " -> " in rel:
                    rel = rel.split(" -> ", 1)[1].strip()
                if rel:
                    files_set.add(rel.replace("\\", "/"))
        rc_d, out_d, _ = _run_git(repo_root, ["diff", "HEAD"])
        if rc_d != 0:
            _, out_d, _ = _run_git(repo_root, ["diff"])
        diff_text = out_d

    elif clean_mode == "base":
        ref = str(base_ref or "main").strip() or "main"
        rc_n, out_n, _ = _run_git(repo_root, ["diff", "--name-only", f"{ref}...HEAD"])
        if rc_n != 0:
            rc_n, out_n, _ = _run_git(repo_root, ["diff", "--name-only", f"{ref}..HEAD"])
        if rc_n == 0:
            for ln in out_n.splitlines():
                if ln.strip():
                    files_set.add(ln.strip().replace("\\", "/"))
        rc_d, out_d, _ = _run_git(repo_root, ["diff", f"{ref}...HEAD"])
        if rc_d != 0:
            _, out_d, _ = _run_git(repo_root, ["diff", f"{ref}..HEAD"])
        diff_text = out_d

    else:  # commit
        cref = str(commit_ref or "HEAD").strip() or "HEAD"
        rc_n, out_n, _ = _run_git(repo_root, ["show", "--pretty=", "--name-only", cref])
        if rc_n == 0:
            for ln in out_n.splitlines():
                if ln.strip():
                    files_set.add(ln.strip().replace("\\", "/"))
        _, out_d, _ = _run_git(repo_root, ["show", "--format=", cref])
        diff_text = out_d

    files_changed = sorted(files_set)
    findings: List[Dict[str, Any]] = []

    for rel in files_changed:
        content = _read_review_file_content(repo_root, rel, mode=clean_mode, commit_ref=commit_ref)
        if content is None:
            continue

        suffix = Path(rel).suffix.lower()

        # 1. Secret / PII scan (P0) using handoff.redact_sensitive_text
        for line_no, line in enumerate(content.splitlines(), start=1):
            redacted_line = handoff.redact_sensitive_text(line)
            if redacted_line != line:
                detected_kinds = handoff._detect_sensitive_findings(line)
                kind_note = ", ".join(detected_kinds) if detected_kinds else "sensitive_pattern"
                findings.append(
                    {
                        "severity": "P0",
                        "rule": "secret_or_pii_detected",
                        "file": rel,
                        "line": line_no,
                        "message": f"Potential secret or personal home path detected ({kind_note}).",
                    }
                )

        # 2. Syntax verification (P0): Python / JSON / TOML
        if suffix == ".py":
            try:
                ast.parse(content, filename=rel)
            except SyntaxError as exc:
                findings.append(
                    {
                        "severity": "P0",
                        "rule": "python_syntax_error",
                        "file": rel,
                        "line": int(exc.lineno or 0),
                        "message": f"Python syntax error: {exc.msg}",
                    }
                )
        elif suffix == ".json":
            try:
                json.loads(content)
            except json.JSONDecodeError as exc:
                findings.append(
                    {
                        "severity": "P0",
                        "rule": "json_syntax_error",
                        "file": rel,
                        "line": int(exc.lineno or 0),
                        "message": f"JSON syntax error: {exc.msg}",
                    }
                )
        elif suffix == ".toml" and tomllib is not None:
            try:
                tomllib.loads(content)
            except Exception as exc:
                findings.append(
                    {
                        "severity": "P0",
                        "rule": "toml_syntax_error",
                        "file": rel,
                        "line": 0,
                        "message": f"TOML syntax error: {exc}",
                    }
                )

        # 3. Risky patterns (P1)
        for line_no, line in enumerate(content.splitlines(), start=1):
            for rule_id, pattern, message in _RISKY_PATTERNS:
                if pattern.search(line):
                    findings.append(
                        {
                            "severity": "P1",
                            "rule": rule_id,
                            "file": rel,
                            "line": line_no,
                            "message": message,
                        }
                    )

    # 4. Scope warning (P2)
    warn_limit = max(1, int(max_files_warn))
    if len(files_changed) > warn_limit:
        findings.append(
            {
                "severity": "P2",
                "rule": "scope_exceeds_max_files",
                "file": "",
                "line": 0,
                "message": f"Diff touches {len(files_changed)} files (exceeds recommended cap of {warn_limit}).",
            }
        )

    # 5. Source changed without test updates (P2)
    source_files = [f for f in files_changed if _is_source_path(f)]
    test_files = [f for f in files_changed if _is_test_path(f)]
    if source_files and not test_files:
        findings.append(
            {
                "severity": "P2",
                "rule": "source_without_tests",
                "file": source_files[0],
                "line": 0,
                "message": f"{len(source_files)} source file(s) changed without corresponding test updates.",
            }
        )

    severity_counts = {
        "P0": sum(1 for f in findings if f["severity"] == "P0"),
        "P1": sum(1 for f in findings if f["severity"] == "P1"),
        "P2": sum(1 for f in findings if f["severity"] == "P2"),
    }

    if severity_counts["P0"] > 0:
        verdict = "FAIL"
    elif severity_counts["P1"] + severity_counts["P2"] > 0:
        verdict = "WARN"
    else:
        verdict = "PASS"

    redacted_diff_excerpt = handoff.redact_sensitive_text(diff_text[:4000])
    focus_line = f"\nCustom focus: {handoff.redact_sensitive_text(custom_focus.strip())}" if str(custom_focus or "").strip() else ""
    peer_review_prompt = (
        f"Independent Code Review Request (mode={clean_mode}, verdict={verdict})\n"
        f"Files changed ({len(files_changed)}): {', '.join(files_changed[:25]) or '(none)'}\n"
        f"Automated findings: P0={severity_counts['P0']}, P1={severity_counts['P1']}, P2={severity_counts['P2']}"
        f"{focus_line}\n"
        f"Instructions: Review the diff below for correctness bugs, security/privacy regressions, edge cases, "
        f"and missing verification. Rank issues P0/P1/P2 with concrete file:line citations.\n\n"
        f"```diff\n{redacted_diff_excerpt}\n```"
    )

    return {
        "ok": True,
        "mode": clean_mode,
        "repo_root": str(repo_root),
        "base_ref": base_ref if clean_mode == "base" else None,
        "commit_ref": commit_ref if clean_mode == "commit" else None,
        "custom_focus": str(custom_focus or ""),
        "files_changed": files_changed,
        "file_count": len(files_changed),
        "severity_counts": severity_counts,
        "findings": findings,
        "verdict": verdict,
        "peer_review_prompt": peer_review_prompt,
    }


# =============================================================================
# 4. Durable Cross-Harness Sessions
# =============================================================================


def _sessions_dir(omni_home: Optional[Union[str, Path]] = None) -> Path:
    return _resolve_omni_home(omni_home) / "state" / "sessions"


def _new_session_id() -> str:
    stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%d-%H%M%S")
    return f"sess-{stamp}-{secrets.token_hex(3)}"


def _load_session(session_id: str, *, omni_home: Optional[Union[str, Path]] = None) -> Tuple[Path, Dict[str, Any]]:
    slug = _validate_session_slug(session_id)
    path = _sessions_dir(omni_home) / f"{slug}.json"
    if not path.is_file():
        raise FileNotFoundError(f"Session not found: {slug}")
    data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    if not isinstance(data, dict):
        raise ValueError(f"Corrupted session file: {path}")
    return path, data


def session_create(
    title: str,
    *,
    harness: str = "omni",
    workspace: str = "",
    metadata: Optional[Dict[str, Any]] = None,
    omni_home: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Create and persist a durable cross-harness session."""
    clean_title = " ".join(str(title or "").split())
    if not clean_title:
        raise ValueError("title is required and cannot be empty")

    sid = _new_session_id()
    now = _utc_now_iso()
    sdir = _sessions_dir(omni_home)
    path = sdir / f"{sid}.json"
    record: Dict[str, Any] = {
        "schema_version": "1.0",
        "session_id": sid,
        "title": clean_title,
        "harness": str(harness or "omni").strip() or "omni",
        "workspace": str(workspace or ""),
        "parent_id": None,
        "checkpoint_link": None,
        "archived": False,
        "metadata": copy.deepcopy(dict(metadata)) if isinstance(metadata, dict) else {},
        "history": [],
        "created_at": now,
        "updated_at": now,
    }
    _atomic_write_json(path, record)
    return {"ok": True, "session_path": str(path), **record}


def session_list(
    *,
    include_archived: bool = False,
    omni_home: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """List durable sessions sorted newest-first."""
    sdir = _sessions_dir(omni_home)
    items: List[Dict[str, Any]] = []
    if sdir.is_dir():
        for fp in sdir.glob("*.json"):
            try:
                data = json.loads(fp.read_text(encoding="utf-8", errors="replace"))
            except Exception:
                continue
            if not isinstance(data, dict) or not data.get("session_id"):
                continue
            if data.get("archived") and not include_archived:
                continue
            items.append(data)

    items.sort(
        key=lambda d: (
            str(d.get("updated_at") or ""),
            str(d.get("created_at") or ""),
            str(d.get("session_id") or ""),
        ),
        reverse=True,
    )
    return {
        "ok": True,
        "count": len(items),
        "include_archived": bool(include_archived),
        "sessions": items,
    }


def session_fork(
    session_id: str,
    *,
    new_title: str = "",
    omni_home: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Fork an existing session into a child session preserving history, metadata, and checkpoint link."""
    _parent_path, parent = _load_session(session_id, omni_home=omni_home)
    parent_id = str(parent["session_id"])

    latest_cp: Optional[str] = None
    cp_listing = checkpoint_list(session_id=parent_id, omni_home=omni_home)
    if cp_listing.get("checkpoints"):
        latest_cp = str(cp_listing["checkpoints"][0]["checkpoint_id"])

    child_id = _new_session_id()
    now = _utc_now_iso()
    title_clean = " ".join(str(new_title or "").split()) or f"{parent.get('title', parent_id)} (fork)"

    child: Dict[str, Any] = {
        "schema_version": "1.0",
        "session_id": child_id,
        "title": title_clean,
        "harness": str(parent.get("harness") or "omni"),
        "workspace": str(parent.get("workspace") or ""),
        "parent_id": parent_id,
        "checkpoint_link": {
            "source_session_id": parent_id,
            "checkpoint_id": latest_cp,
        },
        "archived": False,
        "metadata": copy.deepcopy(parent.get("metadata") if isinstance(parent.get("metadata"), dict) else {}),
        "history": copy.deepcopy(parent.get("history") if isinstance(parent.get("history"), list) else []),
        "created_at": now,
        "updated_at": now,
    }

    dest = _sessions_dir(omni_home) / f"{child_id}.json"
    _atomic_write_json(dest, child)
    return {"ok": True, "session_path": str(dest), **child}


def session_export(
    session_id: str,
    output_path: Optional[Union[str, Path]] = None,
    *,
    omni_home: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Export a session as a secret- and home-path-redacted portable JSON bundle."""
    _src_path, data = _load_session(session_id, omni_home=omni_home)
    sanitized = _redact_recursive(data)
    bundle: Dict[str, Any] = {
        "schema_version": "1.0",
        "bundle_type": "omni_session_export",
        "exported_at": _utc_now_iso(),
        "redacted": True,
        "session": sanitized,
    }

    if output_path is not None and str(output_path).strip():
        dest = Path(output_path).expanduser().resolve()
    else:
        dest = (_sessions_dir(omni_home) / "exports" / f"{data['session_id']}.export.json").resolve()

    _atomic_write_json(dest, bundle)
    return {
        "ok": True,
        "session_id": str(data["session_id"]),
        "output_path": str(dest),
        "redacted": True,
        "bundle": bundle,
    }


def session_import(
    bundle_path: Union[str, Path],
    *,
    omni_home: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Validate, sanitize, and import a portable session JSON bundle."""
    src = Path(bundle_path).expanduser().resolve()
    if not src.is_file():
        raise FileNotFoundError(f"Session bundle not found: {bundle_path}")

    try:
        raw = json.loads(src.read_text(encoding="utf-8", errors="replace"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid session bundle JSON: {exc}") from exc

    if not isinstance(raw, dict):
        raise ValueError("Session bundle root must be a JSON object")

    if raw.get("bundle_type") == "omni_session_export" or isinstance(raw.get("session"), dict):
        sess_raw = raw.get("session")
    else:
        sess_raw = raw

    if not isinstance(sess_raw, dict):
        raise ValueError("Session bundle is missing a valid 'session' object")

    sanitized = _redact_recursive(sess_raw)
    title = " ".join(str(sanitized.get("title") or "").split())
    if not title:
        raise ValueError("Session bundle 'title' is required and cannot be empty")

    sdir = _sessions_dir(omni_home)
    orig_id = str(sanitized.get("session_id") or "").strip()
    if orig_id and _SESSION_SLUG_RE.match(orig_id) and not (sdir / f"{orig_id}.json").exists():
        new_sid = orig_id
    else:
        new_sid = _new_session_id()

    now = _utc_now_iso()
    imported: Dict[str, Any] = {
        "schema_version": "1.0",
        "session_id": new_sid,
        "title": title,
        "harness": str(sanitized.get("harness") or "omni"),
        "workspace": str(sanitized.get("workspace") or ""),
        "parent_id": sanitized.get("parent_id"),
        "checkpoint_link": sanitized.get("checkpoint_link"),
        "archived": bool(sanitized.get("archived", False)),
        "metadata": sanitized.get("metadata") if isinstance(sanitized.get("metadata"), dict) else {},
        "history": sanitized.get("history") if isinstance(sanitized.get("history"), list) else [],
        "created_at": str(sanitized.get("created_at") or now),
        "updated_at": now,
        "imported_at": now,
    }
    if orig_id and orig_id != new_sid:
        imported["imported_from_id"] = orig_id

    dest = sdir / f"{new_sid}.json"
    _atomic_write_json(dest, imported)
    return {
        "ok": True,
        "imported": True,
        "session_path": str(dest),
        **imported,
    }


def session_archive(
    session_id: str,
    *,
    archived: bool = True,
    omni_home: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Archive or unarchive a durable session."""
    path, data = _load_session(session_id, omni_home=omni_home)
    data["archived"] = bool(archived)
    data["updated_at"] = _utc_now_iso()
    _atomic_write_json(path, data)
    return {"ok": True, "session_path": str(path), **data}


# =============================================================================
# 5. Live Honest Capability Parity Matrix
# =============================================================================


def compute_parity_matrix(*, omni_home: Optional[Union[str, Path]] = None) -> Dict[str, Any]:
    """Detect installed peer CLIs and report Omni Suite's 18 capabilities honestly."""
    resolved_home = _resolve_omni_home(omni_home)
    installed_clis: Dict[str, Optional[str]] = {}
    for cli in _DETECTED_HARNESS_CLIS:
        probes = _HARNESS_CLI_ALIASES.get(cli, (cli,))
        resolved_bin: Optional[str] = None
        for probe in probes:
            found = shutil.which(probe)
            if found:
                resolved_bin = found
                break
        installed_clis[cli] = resolved_bin
    available_clis = [cli for cli, path in installed_clis.items() if path]
    git_available = bool(shutil.which("git"))
    peer_review_clis = [cli for cli in ("codex", "claude", "gemini", "agy", "openhands") if installed_clis.get(cli)]

    capabilities: List[Dict[str, Any]] = [
        {
            "id": "cas_edits_v4a_patch",
            "status": "native_omni",
            "available": True,
            "module": "omni_suite.harness_engine + omni_suite.decoupled",
            "summary": "SHA-256 compare-and-swap atomic edits and Codex V4A Begin/End Patch applier.",
        },
        {
            "id": "mcp_gateway_token_opt",
            "status": "native_omni",
            "available": True,
            "module": "omni_suite.meta_gateway + omni_suite.token_reducer",
            "summary": "5-tool MCP meta-gateway, profile slicing, and lossless CLI output compression.",
        },
        {
            "id": "checkpoints_rewind",
            "status": "native_omni",
            "available": True,
            "module": "omni_suite.parity",
            "summary": "Atomic workspace file + state checkpoints with unified diffs and 3-mode rewind.",
        },
        {
            "id": "git_worktrees",
            "status": "native_omni",
            "available": git_available,
            "module": "omni_suite.parity",
            "summary": "Isolated omni-wt/<slug> git worktrees with porcelain listing, diff, and cleanup.",
        },
        {
            "id": "lifecycle_hooks_6_events",
            "status": "native_omni",
            "available": True,
            "module": "omni_suite.guard",
            "summary": "6 lifecycle hook events (PreToolUse, PostToolUse, PreCompact, UserPromptSubmit, SessionStart, Stop).",
        },
        {
            "id": "independent_code_review",
            "status": "native_omni",
            "available": git_available,
            "module": "omni_suite.parity",
            "peer_delegation_clis": peer_review_clis,
            "summary": "Deterministic non-interactive diff review (secrets, syntax, risky patterns) plus peer-review prompt.",
        },
        {
            "id": "session_fork_export",
            "status": "native_omni",
            "available": True,
            "module": "omni_suite.parity",
            "summary": "Durable cross-harness sessions with parent/child forking, archiving, and secret-redacted JSON export/import.",
        },
        {
            "id": "adaptive_compaction_handoff",
            "status": "native_omni",
            "available": True,
            "module": "omni_suite.handoff",
            "summary": "Cache-TTL quota governor, Omni-Adaptive multi-harness policies, and <=500-word immutable handoffs.",
        },
        {
            "id": "recursive_harness2_ifeval",
            "status": "native_omni",
            "available": True,
            "module": "omni_suite.prompts_and_recursion",
            "summary": "12 expert prompt patterns, deterministic IFEval constraint verifier, and BM25 Harness^2 refinement.",
        },
        {
            "id": "desktop_cua_senses",
            "status": "native_omni",
            "available": True,
            "module": "omni_suite.sensory + omni_suite.decoupled",
            "summary": "Cross-platform sensory & LCU computer-use dispatcher with graceful headless fallbacks.",
        },
        {
            "id": "browser_dom_cdp",
            "status": "native_omni",
            "available": True,
            "module": "omni_suite.decoupled",
            "summary": "Stdlib HTML DOM distiller, local CDP port/target probing, and optional Playwright support.",
        },
        {
            "id": "stuck_detection_and_atomic_condenser",
            "status": "native_omni",
            "available": True,
            "module": "omni_suite.automation",
            "summary": "5-pattern stuck-loop detector and atomic event-view condenser preserving tool_call_matching, batch_atomicity, and observation_uniqueness.",
        },
        {
            "id": "automation_cron_kv_phase_and_critic",
            "status": "native_omni",
            "available": True,
            "module": "omni_suite.automation",
            "summary": "Pure-stdlib 5-field cron & event-filter scheduler, scoped SQLite KV store with TTL/FIFO queues, 409-guarded phase reporting, and deterministic critic gate.",
        },
        {
            "id": "acp_protocol_and_risk_rails",
            "status": "native_omni",
            "available": True,
            "module": "omni_suite.automation + omni_suite.guard",
            "summary": "ACP JSON-RPC 2.0 agent discovery/envelopes, 4-tier shell risk confirmation rails, trigger-based skill matching, and extension manifest validation.",
        },
        {
            "id": "cross_surface_auto_wiring_and_rules",
            "status": "native_omni",
            "available": True,
            "module": "omni_suite.wire + omni_suite.guard",
            "summary": "Idempotent 9-surface discovery, 5-client lifecycle hooks (including strict Antigravity protojson), synced token/context discipline rules, and unified native MCP wiring.",
        },
        {
            "id": "desktop_context_and_swarm_watchdog",
            "status": "native_omni",
            "available": True,
            "module": "omni_suite.wire + omni_suite.guard + omni_suite.handoff",
            "summary": "Bounded 64 KB tail-scan context (>150K warn / >180K critical), runaway swarm_monitor/polling detector, cold-cache stale alert, and debounced Antigravity PreInvocation watchdog.",
        },
        {
            "id": "anti_false_positive_guard_and_omni_linguistics",
            "status": "native_omni",
            "available": True,
            "module": "omni_suite.guard + omni_suite.interchange + omni_suite.wire",
            "summary": "Structural shell-segment anti-false-positive command guard (zero bypasses on real threats), dual precision/linguistics rule sync, and compact TOON/YAML/Markdown/AST symbol-map interchange.",
        },
        {
            "id": "cloud_hosted_voice_and_vm",
            "status": "cloud_only",
            "available": False,
            "module": None,
            "summary": "Cloud-hosted realtime voice pipelines and remote ephemeral cloud VMs require external hosted services.",
        },
    ]

    tier_counts = {
        "native_omni": sum(1 for c in capabilities if c["status"] == "native_omni"),
        "peer_delegated": sum(1 for c in capabilities if c["status"] == "peer_delegated"),
        "cloud_only": sum(1 for c in capabilities if c["status"] == "cloud_only"),
    }

    return {
        "ok": True,
        "omni_home": str(resolved_home),
        "git_available": git_available,
        "installed_clis": installed_clis,
        "available_clis": available_clis,
        "capability_count": len(capabilities),
        "tier_counts": tier_counts,
        "capabilities": capabilities,
    }


# =============================================================================
# 6. CLI Entrypoint (`omni-parity`)
# =============================================================================


def _build_parser() -> argparse.ArgumentParser:
    json_parent = argparse.ArgumentParser(add_help=False)
    json_parent.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output.")
    json_parent.add_argument("--omni-home", default=None, dest="omni_home", help="Override OMNI_HOME directory.")

    parser = argparse.ArgumentParser(
        prog="omni-parity",
        parents=[json_parent],
        description="Omni Suite v1.7.0 clean-room cross-harness parity CLI.",
    )
    sub = parser.add_subparsers(dest="command")

    # checkpoint
    p_cp = sub.add_parser("checkpoint", parents=[json_parent], help="Manage workspace checkpoints and rewind.")
    cp_sub = p_cp.add_subparsers(dest="subcommand")

    p_cp_create = cp_sub.add_parser("create", parents=[json_parent], help="Create a checkpoint snapshot.")
    p_cp_create.add_argument("--workspace", required=True)
    p_cp_create.add_argument("--files", nargs="+", required=True)
    p_cp_create.add_argument("--session-id", default="default", dest="session_id")
    p_cp_create.add_argument("--label", default="")
    p_cp_create.add_argument("--state-json", default=None, dest="state_json")

    p_cp_list = cp_sub.add_parser("list", parents=[json_parent], help="List checkpoints newest-first.")
    p_cp_list.add_argument("--session-id", default="default", dest="session_id")

    p_cp_diff = cp_sub.add_parser("diff", parents=[json_parent], help="Diff checkpoint against workspace.")
    p_cp_diff.add_argument("--workspace", required=True)
    p_cp_diff.add_argument("--checkpoint-id", required=True, dest="checkpoint_id")
    p_cp_diff.add_argument("--session-id", default="default", dest="session_id")

    p_cp_rewind = cp_sub.add_parser("rewind", parents=[json_parent], help="Rewind workspace/state to checkpoint.")
    p_cp_rewind.add_argument("--workspace", required=True)
    p_cp_rewind.add_argument("--checkpoint-id", required=True, dest="checkpoint_id")
    p_cp_rewind.add_argument(
        "--mode",
        choices=["restore_code", "restore_state", "restore_both"],
        default="restore_code",
    )
    p_cp_rewind.add_argument("--session-id", default="default", dest="session_id")
    p_cp_rewind.add_argument("--dry-run", action="store_true", dest="dry_run")

    # worktree
    p_wt = sub.add_parser("worktree", parents=[json_parent], help="Manage isolated git worktrees.")
    wt_sub = p_wt.add_subparsers(dest="subcommand")

    p_wt_create = wt_sub.add_parser("create", parents=[json_parent], help="Create an isolated git worktree.")
    p_wt_create.add_argument("--repo", required=True)
    p_wt_create.add_argument("--name", required=True)
    p_wt_create.add_argument("--base-ref", default="HEAD", dest="base_ref")
    p_wt_create.add_argument("--worktrees-root", default=None, dest="worktrees_root")
    p_wt_create.add_argument("--dry-run", action="store_true", dest="dry_run")

    p_wt_list = wt_sub.add_parser("list", parents=[json_parent], help="List git worktrees.")
    p_wt_list.add_argument("--repo", required=True)

    p_wt_diff = wt_sub.add_parser("diff", parents=[json_parent], help="Diff a git worktree.")
    p_wt_diff.add_argument("--worktree", required=True)
    p_wt_diff.add_argument("--base-ref", default="HEAD", dest="base_ref")

    p_wt_remove = wt_sub.add_parser("remove", parents=[json_parent], help="Remove a git worktree.")
    p_wt_remove.add_argument("--repo", required=True)
    p_wt_remove.add_argument("--worktree", required=True)
    p_wt_remove.add_argument("--force", action="store_true")
    p_wt_remove.add_argument("--delete-branch", action="store_true", dest="delete_branch")

    # review
    p_rev = sub.add_parser("review", parents=[json_parent], help="Run independent non-interactive diff review.")
    p_rev.add_argument("--repo", default=".")
    p_rev.add_argument("--mode", choices=["uncommitted", "base", "commit"], default="uncommitted")
    p_rev.add_argument("--base-ref", default="main", dest="base_ref")
    p_rev.add_argument("--commit-ref", default="HEAD", dest="commit_ref")
    p_rev.add_argument("--focus", default="", dest="custom_focus")
    p_rev.add_argument("--max-files-warn", type=int, default=5, dest="max_files_warn")

    # session
    p_sess = sub.add_parser("session", parents=[json_parent], help="Manage durable cross-harness sessions.")
    sess_sub = p_sess.add_subparsers(dest="subcommand")

    p_s_create = sess_sub.add_parser("create", parents=[json_parent], help="Create a session.")
    p_s_create.add_argument("--title", required=True)
    p_s_create.add_argument("--harness", default="omni")
    p_s_create.add_argument("--workspace", default="")
    p_s_create.add_argument("--metadata-json", default=None, dest="metadata_json")

    p_s_list = sess_sub.add_parser("list", parents=[json_parent], help="List sessions.")
    p_s_list.add_argument("--include-archived", action="store_true", dest="include_archived")

    p_s_fork = sess_sub.add_parser("fork", parents=[json_parent], help="Fork a session.")
    p_s_fork.add_argument("--session-id", required=True, dest="session_id")
    p_s_fork.add_argument("--title", default="", dest="new_title")

    p_s_export = sess_sub.add_parser("export", parents=[json_parent], help="Export a redacted session bundle.")
    p_s_export.add_argument("--session-id", required=True, dest="session_id")
    p_s_export.add_argument("--output", default=None, dest="output_path")

    p_s_import = sess_sub.add_parser("import", parents=[json_parent], help="Import a session bundle.")
    p_s_import.add_argument("--bundle", required=True, dest="bundle_path")

    p_s_archive = sess_sub.add_parser("archive", parents=[json_parent], help="Archive/unarchive a session.")
    p_s_archive.add_argument("--session-id", required=True, dest="session_id")
    p_s_archive.add_argument("--unarchive", action="store_true")

    # matrix
    sub.add_parser("matrix", parents=[json_parent], help="Show live honest capability parity matrix.")

    return parser


def _emit(result: Dict[str, Any], as_json: bool) -> int:
    if as_json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        if not result.get("ok", True):
            print(f"Error: {result.get('error', 'unknown error')}", file=sys.stderr)
        else:
            print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result.get("ok", True) else 1


def main(argv: Optional[Sequence[str]] = None) -> int:
    configure_utf8_stdio()
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    if not args.command:
        parser.print_help()
        return 0

    try:
        if args.command == "checkpoint":
            if args.subcommand == "create":
                state_snap = json.loads(args.state_json) if args.state_json else None
                res = checkpoint_create(
                    args.workspace,
                    args.files,
                    session_id=args.session_id,
                    label=args.label,
                    state_snapshot=state_snap,
                    omni_home=args.omni_home,
                )
            elif args.subcommand == "list":
                res = checkpoint_list(session_id=args.session_id, omni_home=args.omni_home)
            elif args.subcommand == "diff":
                res = checkpoint_diff(
                    args.workspace,
                    args.checkpoint_id,
                    session_id=args.session_id,
                    omni_home=args.omni_home,
                )
            elif args.subcommand == "rewind":
                res = checkpoint_rewind(
                    args.workspace,
                    args.checkpoint_id,
                    mode=args.mode,
                    session_id=args.session_id,
                    dry_run=args.dry_run,
                    omni_home=args.omni_home,
                )
            else:
                parser.parse_args(["checkpoint", "--help"])
                return 0
            return _emit(res, args.as_json)

        if args.command == "worktree":
            if args.subcommand == "create":
                res = worktree_create(
                    args.repo,
                    args.name,
                    base_ref=args.base_ref,
                    worktrees_root=args.worktrees_root,
                    dry_run=args.dry_run,
                    omni_home=args.omni_home,
                )
            elif args.subcommand == "list":
                res = worktree_list(args.repo)
            elif args.subcommand == "diff":
                res = worktree_diff(args.worktree, base_ref=args.base_ref)
            elif args.subcommand == "remove":
                res = worktree_remove(
                    args.repo,
                    args.worktree,
                    force=args.force,
                    delete_branch=args.delete_branch,
                )
            else:
                parser.parse_args(["worktree", "--help"])
                return 0
            return _emit(res, args.as_json)

        if args.command == "review":
            res = review_diff(
                args.repo,
                mode=args.mode,
                base_ref=args.base_ref,
                commit_ref=args.commit_ref,
                custom_focus=args.custom_focus,
                max_files_warn=args.max_files_warn,
            )
            return _emit(res, args.as_json)

        if args.command == "session":
            if args.subcommand == "create":
                meta = json.loads(args.metadata_json) if args.metadata_json else None
                res = session_create(
                    args.title,
                    harness=args.harness,
                    workspace=args.workspace,
                    metadata=meta,
                    omni_home=args.omni_home,
                )
            elif args.subcommand == "list":
                res = session_list(include_archived=args.include_archived, omni_home=args.omni_home)
            elif args.subcommand == "fork":
                res = session_fork(
                    args.session_id,
                    new_title=args.new_title,
                    omni_home=args.omni_home,
                )
            elif args.subcommand == "export":
                res = session_export(
                    args.session_id,
                    output_path=args.output_path,
                    omni_home=args.omni_home,
                )
            elif args.subcommand == "import":
                res = session_import(args.bundle_path, omni_home=args.omni_home)
            elif args.subcommand == "archive":
                res = session_archive(
                    args.session_id,
                    archived=not args.unarchive,
                    omni_home=args.omni_home,
                )
            else:
                parser.parse_args(["session", "--help"])
                return 0
            return _emit(res, args.as_json)

        if args.command == "matrix":
            res = compute_parity_matrix(omni_home=args.omni_home)
            return _emit(res, args.as_json)

    except (ValueError, FileNotFoundError, json.JSONDecodeError) as exc:
        return _emit({"ok": False, "error": str(exc)}, args.as_json)

    parser.print_help()
    return 0


__all__ = [
    "MAX_CHECKPOINTS",
    "checkpoint_create",
    "checkpoint_list",
    "checkpoint_diff",
    "checkpoint_rewind",
    "worktree_create",
    "worktree_list",
    "worktree_diff",
    "worktree_remove",
    "review_diff",
    "session_create",
    "session_list",
    "session_fork",
    "session_export",
    "session_import",
    "session_archive",
    "compute_parity_matrix",
    "main",
]

if __name__ == "__main__":
    raise SystemExit(main())
