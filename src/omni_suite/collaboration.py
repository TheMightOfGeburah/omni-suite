"""Portable Cross-Agent Collaborator (``omni-collab``):
- SQLite WAL coordination job queue (``RESERVED -> RUNNING -> DONE | FAILED | UNKNOWN``)
  with fail-closed ``reconcile_unknown`` recovery.
- 10-provider universal API key auto-router (OpenAI-compatible + native Anthropic dialect)
  backed by process environment variables overlaid on gitignored ``$OMNI_HOME/.env``.
- Bounded CLI peer-review dispatcher (``codex``, ``claude``, ``gemini``, ``agy``, ``opencode``,
  ``hermes``) honoring the ``OMNI_REVIEW_CHILD=1`` anti-recursion guard.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import getpass
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from . import configure_utf8_stdio, get_omni_home, interchange

JOB_STATES: Tuple[str, ...] = ("RESERVED", "RUNNING", "DONE", "FAILED", "UNKNOWN")
SUPPORTED_PEERS: Tuple[str, ...] = ("codex", "claude", "gemini", "agy", "opencode", "hermes")

PROVIDER_PRIORITY: Tuple[str, ...] = (
    "router",
    "openai",
    "gemini",
    "anthropic",
    "openrouter",
    "opencode",
    "deepseek",
    "groq",
    "xai",
    "ollama",
)

PROVIDER_PRESETS: Dict[str, Dict[str, Any]] = {
    "router": {
        "env_key": "OMNI_ROUTER_API_KEY",
        "alt_env_keys": (),
        "base_url_env": "OMNI_ROUTER_BASE_URL",
        "default_base_url": "",
        "default_model": "gpt-4o-mini",
        "dialect": "openai",
        "requires_key": False,
    },
    "openai": {
        "env_key": "OPENAI_API_KEY",
        "alt_env_keys": (),
        "base_url_env": "OPENAI_BASE_URL",
        "default_base_url": "https://api.openai.com/v1",
        "default_model": "gpt-4o-mini",
        "dialect": "openai",
        "requires_key": True,
    },
    "gemini": {
        "env_key": "GEMINI_API_KEY",
        "alt_env_keys": ("GOOGLE_API_KEY",),
        "base_url_env": "GEMINI_BASE_URL",
        "default_base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "default_model": "gemini-2.5-flash",
        "dialect": "openai",
        "requires_key": True,
    },
    "anthropic": {
        "env_key": "ANTHROPIC_API_KEY",
        "alt_env_keys": (),
        "base_url_env": "ANTHROPIC_BASE_URL",
        "default_base_url": "https://api.anthropic.com",
        "default_model": "claude-sonnet-4-20250514",
        "dialect": "anthropic",
        "requires_key": True,
    },
    "openrouter": {
        "env_key": "OPENROUTER_API_KEY",
        "alt_env_keys": (),
        "base_url_env": "OPENROUTER_BASE_URL",
        "default_base_url": "https://openrouter.ai/api/v1",
        "default_model": "openai/gpt-4o-mini",
        "dialect": "openai",
        "requires_key": True,
    },
    "opencode": {
        "env_key": "OPENCODE_API_KEY",
        "alt_env_keys": ("ZEN_API_KEY",),
        "base_url_env": "OPENCODE_BASE_URL",
        "default_base_url": "https://opencode.ai/zen/v1",
        "default_model": "gpt-4o-mini",
        "dialect": "openai",
        "requires_key": True,
    },
    "deepseek": {
        "env_key": "DEEPSEEK_API_KEY",
        "alt_env_keys": (),
        "base_url_env": "DEEPSEEK_BASE_URL",
        "default_base_url": "https://api.deepseek.com/v1",
        "default_model": "deepseek-chat",
        "dialect": "openai",
        "requires_key": True,
    },
    "groq": {
        "env_key": "GROQ_API_KEY",
        "alt_env_keys": (),
        "base_url_env": "GROQ_BASE_URL",
        "default_base_url": "https://api.groq.com/openai/v1",
        "default_model": "llama-3.3-70b-versatile",
        "dialect": "openai",
        "requires_key": True,
    },
    "xai": {
        "env_key": "XAI_API_KEY",
        "alt_env_keys": (),
        "base_url_env": "XAI_BASE_URL",
        "default_base_url": "https://api.x.ai/v1",
        "default_model": "grok-3-mini",
        "dialect": "openai",
        "requires_key": True,
    },
    "ollama": {
        "env_key": "OLLAMA_API_KEY",
        "alt_env_keys": (),
        "base_url_env": "OLLAMA_BASE_URL",
        "default_base_url": "http://127.0.0.1:11434/v1",
        "default_model": "llama3.2",
        "dialect": "openai",
        "requires_key": False,
    },
}

PROVIDER_ENV_KEYS: Tuple[str, ...] = (
    "OMNI_ROUTER_BASE_URL",
    "OMNI_ROUTER_API_KEY",
    "OPENAI_API_KEY",
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "ANTHROPIC_API_KEY",
    "OPENROUTER_API_KEY",
    "OPENCODE_API_KEY",
    "DEEPSEEK_API_KEY",
    "GROQ_API_KEY",
    "XAI_API_KEY",
    "OLLAMA_BASE_URL",
    "OLLAMA_API_KEY",
)

_ENV_NAME_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,63}$")
_ANTHROPIC_VERSION = "2023-06-01"

_QUEUE_LOCK = threading.RLock()
_ENV_LOCK = threading.RLock()

_QUEUE_SCHEMA = """
CREATE TABLE IF NOT EXISTS collab_jobs (
    job_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    target TEXT NOT NULL,
    status TEXT NOT NULL,
    prompt_preview TEXT NOT NULL,
    result_text TEXT NOT NULL DEFAULT '',
    error_text TEXT NOT NULL DEFAULT '',
    metadata_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_collab_jobs_status ON collab_jobs(status);
"""


def _utc_now() -> _dt.datetime:
    return _dt.datetime.now(_dt.timezone.utc)


def _utc_iso(dt: Optional[_dt.datetime] = None) -> str:
    val = (dt or _utc_now()).replace(microsecond=0)
    return val.isoformat().replace("+00:00", "Z")


def get_collab_db_path(db_path: Optional[Union[str, Path]] = None) -> Path:
    if db_path is not None and str(db_path).strip():
        return Path(db_path).expanduser()
    env_db = os.environ.get("OMNI_COLLAB_DB", "").strip()
    if env_db:
        return Path(env_db).expanduser()
    return get_omni_home() / "state" / "collaboration.sqlite3"


def get_env_file_path(env_path: Optional[Union[str, Path]] = None) -> Path:
    """Resolve the local gitignored ``$OMNI_HOME/.env`` file path."""
    if env_path is not None and str(env_path).strip():
        return Path(env_path).expanduser()
    env_override = os.environ.get("OMNI_ENV_FILE", "").strip()
    if env_override:
        return Path(env_override).expanduser()
    return get_omni_home() / ".env"


def mask_secret(value: Optional[str]) -> str:
    """Return a safe masked representation of a secret value (never returning the raw secret)."""
    if value is None:
        return "(unset)"
    v = str(value).strip()
    if not v:
        return "(unset)"
    if len(v) > 12:
        return f"{v[:4]}...{v[-4:]}"
    return "***"


def _validate_env_name(env_name: str) -> str:
    cleaned = (env_name or "").strip()
    if not _ENV_NAME_RE.match(cleaned):
        raise ValueError(
            f"Invalid environment variable name '{env_name}'. "
            "Must match ^[A-Z][A-Z0-9_]{1,63}$."
        )
    return cleaned


def _parse_dotenv_line(line: str) -> Optional[Tuple[str, str]]:
    stripped = line.strip()
    if not stripped or stripped.startswith("#"):
        return None
    if stripped.startswith("export "):
        stripped = stripped[len("export ") :].strip()
    if "=" not in stripped:
        return None
    key, raw_val = stripped.split("=", 1)
    key = key.strip()
    if not _ENV_NAME_RE.match(key):
        return None
    val = raw_val.strip()
    if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
        quote = val[0]
        inner = val[1:-1]
        if quote == '"':
            inner = inner.replace('\\"', '"').replace("\\\\", "\\")
        val = inner
    return key, val


def _format_dotenv_value(value: str) -> str:
    if any(ch in value for ch in (" ", "\t", "#", '"', "'", "\\")):
        escaped = value.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'
    return value


def _atomic_write_env_lines(path: Path, lines: Sequence[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "\n".join(lines).rstrip("\n") + "\n" if lines else ""
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        if os.name != "nt":
            try:
                os.chmod(tmp_path, 0o600)
            except OSError:
                pass
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
        if os.name != "nt":
            try:
                os.chmod(path, 0o600)
            except OSError:
                pass
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def load_local_dotenv(env_path: Optional[Union[str, Path]] = None) -> Dict[str, str]:
    """Read key/value pairs from ``$OMNI_HOME/.env`` (process env always overrides in resolution)."""
    path = get_env_file_path(env_path)
    if not path.is_file():
        return {}
    parsed: Dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}
    for line in text.splitlines():
        item = _parse_dotenv_line(line)
        if item is not None:
            k, v = item
            parsed[k] = v
    return parsed


def _resolve_env_value(
    key: str,
    dotenv_map: Dict[str, str],
) -> Tuple[str, str]:
    """Return ``(value, source)`` where process env always overrides ``.env``."""
    proc_val = os.environ.get(key, "").strip()
    if proc_val:
        return proc_val, "env"
    dot_val = dotenv_map.get(key, "").strip()
    if dot_val:
        return dot_val, "dotenv"
    return "", "unset"


def set_local_key(
    env_name: str,
    value: str,
    env_path: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Atomically store a key in ``$OMNI_HOME/.env`` with POSIX ``0600`` and return masked status ONLY."""
    key = _validate_env_name(env_name)
    if value is None:
        raise ValueError("Secret value cannot be None")
    clean_val = str(value).strip()
    if not clean_val:
        raise ValueError("Secret value cannot be empty; use unset_local_key to remove a key")
    if "\n" in clean_val or "\r" in clean_val:
        raise ValueError("Secret value must be single-line without newline characters")

    target = get_env_file_path(env_path)
    formatted = f"{key}={_format_dotenv_value(clean_val)}"

    with _ENV_LOCK:
        existing_lines: List[str] = []
        if target.is_file():
            existing_lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
        new_lines: List[str] = []
        replaced = False
        for line in existing_lines:
            parsed = _parse_dotenv_line(line)
            if parsed is not None and parsed[0] == key:
                if not replaced:
                    new_lines.append(formatted)
                    replaced = True
                continue
            new_lines.append(line)
        if not replaced:
            if not new_lines:
                new_lines.append("# Omni Suite local provider keys (keep private; never commit)")
            new_lines.append(formatted)
        _atomic_write_env_lines(target, new_lines)

    return {
        "ok": True,
        "action": "set",
        "name": key,
        "env_file": str(target),
        "configured": True,
        "masked": mask_secret(clean_val),
    }


def unset_local_key(
    env_name: str,
    env_path: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Atomically remove a key from ``$OMNI_HOME/.env`` if present."""
    key = _validate_env_name(env_name)
    target = get_env_file_path(env_path)
    removed = False

    with _ENV_LOCK:
        if target.is_file():
            existing_lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
            new_lines: List[str] = []
            for line in existing_lines:
                parsed = _parse_dotenv_line(line)
                if parsed is not None and parsed[0] == key:
                    removed = True
                    continue
                new_lines.append(line)
            if removed:
                _atomic_write_env_lines(target, new_lines)

    return {
        "ok": True,
        "action": "unset",
        "name": key,
        "env_file": str(target),
        "removed": removed,
        "configured": False,
        "masked": "(unset)",
    }


def list_local_keys(env_path: Optional[Union[str, Path]] = None) -> Dict[str, Any]:
    """List keys stored in ``$OMNI_HOME/.env`` with strictly masked values (never raw secrets)."""
    target = get_env_file_path(env_path)
    dotenv_map = load_local_dotenv(target)
    entries = [
        {
            "name": k,
            "masked": mask_secret(v),
            "configured": bool(v.strip()),
            "overridden_by_env": bool(os.environ.get(k, "").strip()),
        }
        for k, v in sorted(dotenv_map.items())
    ]
    return {
        "ok": True,
        "env_file": str(target),
        "exists": target.is_file(),
        "count": len(entries),
        "keys": entries,
    }


def _inspect_provider(
    name: str,
    dotenv_map: Dict[str, str],
) -> Tuple[Dict[str, Any], str]:
    """Inspect one provider preset. Returns ``(public_safe_dict, raw_api_key)``."""
    preset = PROVIDER_PRESETS[name]
    env_key: str = preset["env_key"]
    alt_keys: Tuple[str, ...] = tuple(preset["alt_env_keys"])
    base_url_env: str = preset["base_url_env"]
    default_base_url: str = preset["default_base_url"]
    default_model: str = preset["default_model"]
    dialect: str = preset["dialect"]
    requires_key: bool = bool(preset["requires_key"])

    raw_key = ""
    key_source = "unset"
    active_key_env: Optional[str] = None
    for candidate_key in (env_key, *alt_keys):
        val, src = _resolve_env_value(candidate_key, dotenv_map)
        if val:
            raw_key = val
            key_source = src
            active_key_env = candidate_key
            break

    url_val, url_source = _resolve_env_value(base_url_env, dotenv_map)
    resolved_base_url = (url_val or default_base_url).strip().rstrip("/")
    if not url_val and default_base_url:
        url_source = "default"

    if name == "router":
        configured = bool(url_val)
    elif requires_key:
        configured = bool(raw_key)
    else:
        # Local keyless providers like ollama: explicitly configured if URL or key set,
        # and always available as local fallback.
        configured = bool(url_val or raw_key)

    ready = configured or (not requires_key and bool(resolved_base_url))

    info: Dict[str, Any] = {
        "provider": name,
        "env_key": env_key,
        "alt_env_keys": list(alt_keys),
        "base_url_env": base_url_env,
        "base_url": resolved_base_url or None,
        "base_url_source": url_source,
        "default_model": default_model,
        "dialect": dialect,
        "requires_key": requires_key,
        "configured": configured,
        "ready": ready,
        "key_configured": bool(raw_key),
        "active_key_env": active_key_env,
        "key_source": key_source,
        "masked_key": mask_secret(raw_key),
    }
    return info, raw_key


def list_providers(env_path: Optional[Union[str, Path]] = None) -> Dict[str, Any]:
    """Return masked status for all 10 providers plus resolved auto-provider (NEVER raw keys)."""
    target = get_env_file_path(env_path)
    dotenv_map = load_local_dotenv(target)

    providers: Dict[str, Dict[str, Any]] = {}
    configured_names: List[str] = []
    active_auto: Optional[str] = None

    for pname in PROVIDER_PRIORITY:
        info, _ = _inspect_provider(pname, dotenv_map)
        providers[pname] = info
        if info["configured"]:
            configured_names.append(pname)
            if active_auto is None:
                active_auto = pname

    if active_auto is None:
        active_auto = "ollama"

    return {
        "ok": True,
        "env_file": str(target),
        "env_file_exists": target.is_file(),
        "provider_count": len(providers),
        "configured_count": len(configured_names),
        "configured_providers": configured_names,
        "active_provider": active_auto,
        "priority": list(PROVIDER_PRIORITY),
        "providers": providers,
    }


class CollaborationQueue:
    """Thread-safe SQLite WAL job queue implementing fail-closed state transitions."""

    def __init__(self, db_path: Optional[Union[str, Path]] = None) -> None:
        self.db_path = get_collab_db_path(db_path)

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA busy_timeout=5000;")
        conn.executescript(_QUEUE_SCHEMA)
        return conn

    def reserve(self, target: str, prompt: str, metadata: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        job_id = f"job-{uuid.uuid4().hex[:12]}"
        now = _utc_iso()
        preview = (prompt or "").strip()[:240]
        meta_json = json.dumps(metadata or {}, ensure_ascii=False)
        with _QUEUE_LOCK:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    INSERT INTO collab_jobs (
                        job_id, created_at, updated_at, target, status, prompt_preview, metadata_json
                    ) VALUES (?, ?, ?, ?, 'RESERVED', ?, ?)
                    """,
                    (job_id, now, now, str(target), preview, meta_json),
                )
                conn.commit()
            finally:
                conn.close()
        return self.get_job(job_id) or {"job_id": job_id, "status": "RESERVED"}

    def _transition(
        self,
        job_id: str,
        status: str,
        *,
        result_text: Optional[str] = None,
        error_text: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        if status not in JOB_STATES:
            raise ValueError(f"Invalid job state '{status}'")
        now = _utc_iso()
        with _QUEUE_LOCK:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    UPDATE collab_jobs
                    SET status = ?,
                        updated_at = ?,
                        result_text = COALESCE(?, result_text),
                        error_text = COALESCE(?, error_text)
                    WHERE job_id = ?
                    """,
                    (status, now, result_text, error_text, job_id),
                )
                conn.commit()
            finally:
                conn.close()
        return self.get_job(job_id)

    def mark_running(self, job_id: str) -> Optional[Dict[str, Any]]:
        return self._transition(job_id, "RUNNING")

    def mark_done(self, job_id: str, result_text: str) -> Optional[Dict[str, Any]]:
        return self._transition(job_id, "DONE", result_text=result_text)

    def mark_failed(self, job_id: str, error_text: str) -> Optional[Dict[str, Any]]:
        return self._transition(job_id, "FAILED", error_text=error_text)

    def mark_unknown(self, job_id: str, reason: str) -> Optional[Dict[str, Any]]:
        return self._transition(job_id, "UNKNOWN", error_text=reason)

    def reconcile_unknown(self, stale_after_seconds: int = 300) -> Dict[str, Any]:
        """Fail-closed reconciliation: mark stale RESERVED/RUNNING jobs as UNKNOWN without re-running them."""
        cutoff = _utc_now() - _dt.timedelta(seconds=max(0, int(stale_after_seconds)))
        cutoff_iso = _utc_iso(cutoff)
        reconciled: List[str] = []

        with _QUEUE_LOCK:
            if not self.db_path.exists():
                return {"ok": True, "reconciled_count": 0, "job_ids": []}
            conn = self._connect()
            try:
                rows = conn.execute(
                    """
                    SELECT job_id FROM collab_jobs
                    WHERE status IN ('RESERVED', 'RUNNING') AND updated_at <= ?
                    """,
                    (cutoff_iso,),
                ).fetchall()
                now = _utc_iso()
                for row in rows:
                    jid = str(row["job_id"])
                    conn.execute(
                        """
                        UPDATE collab_jobs
                        SET status = 'UNKNOWN',
                            updated_at = ?,
                            error_text = CASE
                                WHEN error_text = '' THEN 'Fail-closed reconciliation: stale in-flight job marked UNKNOWN'
                                ELSE error_text
                            END
                        WHERE job_id = ?
                        """,
                        (now, jid),
                    )
                    reconciled.append(jid)
                conn.commit()
            finally:
                conn.close()

        return {"ok": True, "reconciled_count": len(reconciled), "job_ids": reconciled}

    def get_job(self, job_id: str) -> Optional[Dict[str, Any]]:
        with _QUEUE_LOCK:
            if not self.db_path.exists():
                return None
            conn = self._connect()
            try:
                row = conn.execute("SELECT * FROM collab_jobs WHERE job_id = ?", (job_id,)).fetchone()
                if row is None:
                    return None
                item = dict(row)
                try:
                    item["metadata"] = json.loads(item.pop("metadata_json", "{}") or "{}")
                except json.JSONDecodeError:
                    item["metadata"] = {}
                return item
            finally:
                conn.close()

    def list_jobs(self, limit: int = 20, status: Optional[str] = None) -> List[Dict[str, Any]]:
        with _QUEUE_LOCK:
            if not self.db_path.exists():
                return []
            conn = self._connect()
            try:
                if status:
                    rows = conn.execute(
                        "SELECT * FROM collab_jobs WHERE status = ? ORDER BY created_at DESC LIMIT ?",
                        (status.upper(), max(1, int(limit))),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT * FROM collab_jobs ORDER BY created_at DESC LIMIT ?",
                        (max(1, int(limit)),),
                    ).fetchall()
                out: List[Dict[str, Any]] = []
                for row in rows:
                    item = dict(row)
                    try:
                        item["metadata"] = json.loads(item.pop("metadata_json", "{}") or "{}")
                    except json.JSONDecodeError:
                        item["metadata"] = {}
                    out.append(item)
                return out
            finally:
                conn.close()


class RouterClient:
    """Universal 10-provider HTTP router adapter reading process env overlaid on ``$OMNI_HOME/.env``."""

    def __init__(
        self,
        base_url: Optional[str] = None,
        api_key: Optional[str] = None,
        provider: str = "auto",
        env_path: Optional[Union[str, Path]] = None,
    ) -> None:
        self.env_file = get_env_file_path(env_path)
        self.requested_provider = (provider or "auto").strip().lower()
        if self.requested_provider != "auto" and self.requested_provider not in PROVIDER_PRESETS:
            raise ValueError(
                f"Unknown provider '{provider}'. Supported: auto, {', '.join(PROVIDER_PRIORITY)}"
            )

        dotenv_map = load_local_dotenv(self.env_file)
        explicit_base = (base_url or "").strip().rstrip("/")
        explicit_key = (api_key or "").strip()

        if self.requested_provider == "auto":
            if explicit_base:
                chosen = "router"
            else:
                chosen = "ollama"
                for pname in PROVIDER_PRIORITY:
                    info, _ = _inspect_provider(pname, dotenv_map)
                    if info["configured"]:
                        chosen = pname
                        break
        else:
            chosen = self.requested_provider

        info, resolved_key = _inspect_provider(chosen, dotenv_map)
        self.provider: str = chosen
        self.dialect: str = info["dialect"]
        self.default_model: str = info["default_model"]
        self.requires_key: bool = bool(info["requires_key"])
        self.preset_env_key: str = info["env_key"]

        self.base_url: str = explicit_base or (info["base_url"] or "")
        if explicit_key:
            self._api_key = explicit_key
        elif chosen == "router" and not resolved_key:
            # Backwards-compatible fallback to OPENAI_API_KEY when router URL is set without router key
            fallback_key, _ = _resolve_env_value("OPENAI_API_KEY", dotenv_map)
            self._api_key = fallback_key
        else:
            self._api_key = resolved_key

    def _effective_dialect(self) -> str:
        if self.dialect == "anthropic":
            lower_url = self.base_url.lower()
            if "openai" in lower_url or lower_url.endswith("/chat/completions"):
                return "openai"
            return "anthropic"
        return "openai"

    def configured_providers(self) -> Dict[str, bool]:
        """Report which provider environment variables are set (booleans only, never key values)."""
        dotenv_map = load_local_dotenv(self.env_file)
        out: Dict[str, bool] = {}
        for key in PROVIDER_ENV_KEYS:
            val, _ = _resolve_env_value(key, dotenv_map)
            out[key] = bool(val)
        return out

    def check(self, *, probe_http: bool = False, timeout: int = 5) -> Dict[str, Any]:
        env_flags = self.configured_providers()
        summary = list_providers(self.env_file)
        result: Dict[str, Any] = {
            "ok": True,
            "requested_provider": self.requested_provider,
            "active_provider": self.provider,
            "dialect": self._effective_dialect(),
            "default_model": self.default_model,
            "base_url_configured": bool(self.base_url),
            "base_url": self.base_url if self.base_url else None,
            "key_configured": bool(self._api_key),
            "masked_key": mask_secret(self._api_key),
            "env_file": str(self.env_file),
            "providers_configured": env_flags,
            "configured_provider_count": summary["configured_count"],
            "http_reachable": None,
        }
        if probe_http and self.base_url:
            eff_dialect = self._effective_dialect()
            if eff_dialect == "anthropic":
                base = self.base_url.rstrip("/")
                url = f"{base}/models" if base.endswith("/v1") else f"{base}/v1/models"
                headers = {
                    "Accept": "application/json",
                    "anthropic-version": _ANTHROPIC_VERSION,
                }
                if self._api_key:
                    headers["x-api-key"] = self._api_key
            else:
                url = f"{self.base_url.rstrip('/')}/models"
                headers = {"Accept": "application/json"}
                if self._api_key:
                    headers["Authorization"] = f"Bearer {self._api_key}"
            if not url.startswith(("http://", "https://")):
                result["http_reachable"] = False
                result["http_error"] = f"Unsupported URL scheme in {url!r}"
                return result
            req = urllib.request.Request(url, headers=headers, method="GET")
            try:
                with urllib.request.urlopen(req, timeout=max(1, int(timeout))) as resp:  # nosec B310 - scheme validated as http/https above
                    result["http_reachable"] = 200 <= resp.status < 300
                    result["http_status"] = int(resp.status)
            except Exception as exc:
                result["http_reachable"] = False
                result["http_error"] = str(exc)
        return result

    def _build_request(
        self,
        messages: Sequence[Dict[str, Any]],
        *,
        model: Optional[str] = None,
        max_tokens: int = 1024,
    ) -> Tuple[str, str, Dict[str, str], Dict[str, str], Dict[str, Any]]:
        """Build ``(dialect, endpoint, real_headers, masked_headers, payload_dict)``."""
        eff_dialect = self._effective_dialect()
        resolved_model = (model or "").strip() or self.default_model
        base = self.base_url.rstrip("/")

        if eff_dialect == "anthropic":
            if base.endswith("/v1/messages") or base.endswith("/messages"):
                endpoint = base
            elif base.endswith("/v1"):
                endpoint = f"{base}/messages"
            else:
                endpoint = f"{base}/v1/messages" if base else "/v1/messages"

            system_parts: List[str] = []
            anth_messages: List[Dict[str, Any]] = []
            for msg in messages:
                role = str(msg.get("role", "user")).strip().lower()
                content = msg.get("content", "")
                if role == "system":
                    if content:
                        system_parts.append(str(content))
                else:
                    anth_messages.append(
                        {"role": role if role in ("user", "assistant") else "user", "content": content}
                    )
            if not anth_messages:
                anth_messages = [{"role": "user", "content": ""}]

            payload_dict: Dict[str, Any] = {
                "model": resolved_model,
                "max_tokens": max(1, int(max_tokens)),
                "messages": anth_messages,
            }
            if system_parts:
                payload_dict["system"] = "\n\n".join(system_parts)

            real_headers = {
                "Content-Type": "application/json",
                "Accept": "application/json",
                "anthropic-version": _ANTHROPIC_VERSION,
            }
            masked_headers = dict(real_headers)
            if self._api_key:
                real_headers["x-api-key"] = self._api_key
                masked_headers["x-api-key"] = mask_secret(self._api_key)
            return eff_dialect, endpoint, real_headers, masked_headers, payload_dict

        if base.endswith("/chat/completions"):
            endpoint = base
        else:
            endpoint = f"{base}/chat/completions" if base else "/chat/completions"

        payload_dict = {
            "model": resolved_model,
            "messages": list(messages),
        }
        real_headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        masked_headers = dict(real_headers)
        if self._api_key:
            real_headers["Authorization"] = f"Bearer {self._api_key}"
            masked_headers["Authorization"] = f"Bearer {mask_secret(self._api_key)}"
        return eff_dialect, endpoint, real_headers, masked_headers, payload_dict

    def chat_completion(
        self,
        messages: Sequence[Dict[str, Any]],
        *,
        model: Optional[str] = None,
        timeout: int = 30,
        max_tokens: int = 1024,
        dry_run: bool = False,
    ) -> Dict[str, Any]:
        eff_dialect, endpoint, real_headers, masked_headers, payload_dict = self._build_request(
            messages,
            model=model,
            max_tokens=max_tokens,
        )
        if dry_run:
            return {
                "ok": True,
                "dry_run": True,
                "provider": self.provider,
                "dialect": eff_dialect,
                "base_url": self.base_url or None,
                "endpoint": endpoint,
                "model": payload_dict["model"],
                "requires_key": self.requires_key,
                "key_configured": bool(self._api_key),
                "masked_key": mask_secret(self._api_key),
                "headers": masked_headers,
                "payload": payload_dict,
            }

        if not self.base_url:
            return {
                "ok": False,
                "provider": self.provider,
                "error": "OMNI_ROUTER_BASE_URL is not configured",
            }
        if self.requires_key and not self._api_key:
            return {
                "ok": False,
                "provider": self.provider,
                "error": (
                    f"API key not configured for provider '{self.provider}'. "
                    f"Set {self.preset_env_key} in environment or run: "
                    f"omni-collab keys set --name {self.preset_env_key} --stdin"
                ),
            }

        if not endpoint.startswith(("http://", "https://")):
            return {
                "ok": False,
                "provider": self.provider,
                "error": f"Unsupported endpoint URL scheme in {endpoint!r}; only http:// and https:// are allowed",
            }
        payload = json.dumps(payload_dict).encode("utf-8")
        req = urllib.request.Request(endpoint, data=payload, headers=real_headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=max(1, int(timeout))) as resp:  # nosec B310 - scheme validated as http/https above
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
                return {
                    "ok": True,
                    "status": int(resp.status),
                    "provider": self.provider,
                    "dialect": eff_dialect,
                    "model": payload_dict["model"],
                    "response": data,
                }
        except urllib.error.HTTPError as exc:
            return {
                "ok": False,
                "status": int(exc.code),
                "provider": self.provider,
                "error": f"HTTP {exc.code}: {exc.reason}",
            }
        except Exception as exc:
            return {"ok": False, "provider": self.provider, "error": str(exc)}


def is_review_child() -> bool:
    """Return True if the ``OMNI_REVIEW_CHILD`` anti-recursion environment guard is active."""
    val = os.environ.get("OMNI_REVIEW_CHILD", "").strip().lower()
    return val in ("1", "true", "yes", "on")


def detect_peers() -> Dict[str, Dict[str, Any]]:
    """Detect available peer agent CLIs cross-platform via ``shutil.which``."""
    return {
        peer: {"available": bool(shutil.which(peer)), "path": shutil.which(peer) or ""}
        for peer in SUPPORTED_PEERS
    }


def _build_peer_command(peer: str, exe: str, prompt: str) -> List[str]:
    if peer == "codex":
        return [exe, "exec", prompt]
    if peer == "claude":
        return [exe, "-p", prompt]
    if peer == "gemini":
        return [exe, "-p", prompt]
    if peer == "agy":
        return [exe, "-p", prompt]
    if peer == "opencode":
        return [exe, "run", prompt]
    if peer == "hermes":
        return [exe, "ask", prompt]
    return [exe, prompt]


def dispatch_peer_review(
    peer: str,
    prompt: str,
    *,
    timeout: int = 60,
    dry_run: bool = False,
    queue: Optional[CollaborationQueue] = None,
) -> Dict[str, Any]:
    """Dispatch a bounded peer review command with ``OMNI_REVIEW_CHILD=1`` recursion protection."""
    peer_name = (peer or "").strip().lower()
    if peer_name not in SUPPORTED_PEERS:
        return {"ok": False, "error": f"Unsupported peer '{peer}'. Supported: {', '.join(SUPPORTED_PEERS)}"}

    if is_review_child():
        return {
            "ok": False,
            "blocked": True,
            "peer": peer_name,
            "error": "OMNI_REVIEW_CHILD recursion guard is active; nested peer dispatch refused.",
        }

    q = queue or CollaborationQueue()
    exe = shutil.which(peer_name)
    if dry_run:
        cmd_preview = _build_peer_command(peer_name, exe or peer_name, prompt)
        return {
            "ok": True,
            "dry_run": True,
            "peer": peer_name,
            "peer_available": bool(exe),
            "command": cmd_preview,
            "env_injected": {"OMNI_REVIEW_CHILD": "1"},
        }

    if not exe:
        return {"ok": False, "peer": peer_name, "error": f"Peer CLI '{peer_name}' not found on PATH"}

    job = q.reserve(peer_name, prompt, metadata={"timeout": timeout})
    job_id = job["job_id"]
    q.mark_running(job_id)

    child_env = os.environ.copy()
    child_env["OMNI_REVIEW_CHILD"] = "1"
    cmd = _build_peer_command(peer_name, exe, prompt)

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
    except subprocess.TimeoutExpired:
        q.mark_unknown(job_id, f"Peer '{peer_name}' timed out after {timeout}s")
        return {
            "ok": False,
            "job_id": job_id,
            "status": "UNKNOWN",
            "peer": peer_name,
            "error": f"Timed out after {timeout}s (marked UNKNOWN fail-closed)",
        }
    except Exception as exc:
        q.mark_failed(job_id, str(exc))
        return {"ok": False, "job_id": job_id, "status": "FAILED", "peer": peer_name, "error": str(exc)}

    if proc.returncode == 0:
        q.mark_done(job_id, proc.stdout or "")
        return {
            "ok": True,
            "job_id": job_id,
            "status": "DONE",
            "peer": peer_name,
            "exit_code": 0,
            "output": proc.stdout or "",
        }

    err_msg = (proc.stderr or proc.stdout or f"exit code {proc.returncode}").strip()
    q.mark_failed(job_id, err_msg[:1000])
    return {
        "ok": False,
        "job_id": job_id,
        "status": "FAILED",
        "peer": peer_name,
        "exit_code": int(proc.returncode),
        "error": err_msg,
    }


def get_collab_status(db_path: Optional[Union[str, Path]] = None) -> Dict[str, Any]:
    queue = CollaborationQueue(db_path=db_path)
    router = RouterClient()
    peers = detect_peers()
    recent_jobs = queue.list_jobs(limit=10)
    return {
        "ok": True,
        "db_path": str(queue.db_path),
        "review_child_guard_active": is_review_child(),
        "peers": peers,
        "available_peers": sorted(k for k, v in peers.items() if v["available"]),
        "router": router.check(probe_http=False),
        "recent_job_count": len(recent_jobs),
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    configure_utf8_stdio()
    fmt_shared = argparse.ArgumentParser(add_help=False)
    fmt_shared.add_argument(
        "--format",
        choices=list(interchange.INTERCHANGE_FORMATS),
        default=argparse.SUPPRESS,
        dest="output_format",
        help="Emit output in structured interchange format (json, yaml, markdown, toon, symbols).",
    )

    parser = argparse.ArgumentParser(prog="omni-collab", description="Cross-agent collaborator & 10-provider API router")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    parser.add_argument(
        "--format",
        choices=list(interchange.INTERCHANGE_FORMATS),
        default=None,
        dest="output_format",
        help="Emit output in structured interchange format (json, yaml, markdown, toon, symbols).",
    )
    sub = parser.add_subparsers(dest="command")

    p_status = sub.add_parser("status", parents=[fmt_shared], help="Show detected peers, router readiness, and queue status")
    p_status.add_argument("--json", action="store_true", dest="sub_json")

    p_queue = sub.add_parser("queue", parents=[fmt_shared], help="List or reconcile coordination jobs")
    p_queue.add_argument("--limit", type=int, default=20)
    p_queue.add_argument("--status", default=None)
    p_queue.add_argument("--reconcile", action="store_true", help="Mark stale in-flight jobs UNKNOWN (fail-closed)")
    p_queue.add_argument("--stale-seconds", type=int, default=300)
    p_queue.add_argument("--json", action="store_true", dest="sub_json")

    p_ask = sub.add_parser("ask", parents=[fmt_shared], help="Dispatch a bounded peer review request")
    p_ask.add_argument("peer", choices=list(SUPPORTED_PEERS))
    p_ask.add_argument("prompt")
    p_ask.add_argument("--timeout", type=int, default=60)
    p_ask.add_argument("--dry-run", action="store_true")
    p_ask.add_argument("--json", action="store_true", dest="sub_json")

    p_router = sub.add_parser("router-check", parents=[fmt_shared], help="Check configured multi-provider router env vars")
    p_router.add_argument("--provider", default="auto", choices=["auto", *PROVIDER_PRIORITY])
    p_router.add_argument("--env-file", default=None, help="Optional override path for .env file")
    p_router.add_argument("--probe", action="store_true", help="Perform HTTP GET /models probe if base URL is set")
    p_router.add_argument("--json", action="store_true", dest="sub_json")

    p_providers = sub.add_parser("providers", parents=[fmt_shared], help="Show masked status of all 10 provider presets")
    p_providers.add_argument("--env-file", default=None, help="Optional override path for .env file")
    p_providers.add_argument("--json", action="store_true", dest="sub_json")

    p_keys = sub.add_parser("keys", parents=[fmt_shared], help="Manage local gitignored $OMNI_HOME/.env API keys (never echoes raw keys)")
    p_keys.add_argument("action", choices=["list", "set", "unset"])
    p_keys.add_argument("--name", default=None, help="Environment variable name (e.g. GEMINI_API_KEY)")
    p_keys.add_argument("--stdin", action="store_true", help="Read secret value from stdin (for 'set')")
    p_keys.add_argument("--env-file", default=None, help="Optional override path for .env file")
    p_keys.add_argument("--json", action="store_true", dest="sub_json")

    p_chat = sub.add_parser("chat", parents=[fmt_shared], help="Send a chat completion via any of the 10 provider presets")
    p_chat.add_argument("prompt", help="User prompt text")
    p_chat.add_argument("--provider", default="auto", choices=["auto", *PROVIDER_PRIORITY])
    p_chat.add_argument("--model", default=None, help="Optional model override")
    p_chat.add_argument("--system", default=None, help="Optional system prompt")
    p_chat.add_argument("--timeout", type=int, default=30)
    p_chat.add_argument("--max-tokens", type=int, default=1024)
    p_chat.add_argument("--env-file", default=None, help="Optional override path for .env file")
    p_chat.add_argument("--dry-run", action="store_true", help="Preview endpoint, dialect, and masked headers without sending HTTP")
    p_chat.add_argument("--json", action="store_true", dest="sub_json")

    args = parser.parse_args(argv)
    cmd = args.command or "status"
    as_json = bool(args.json or getattr(args, "sub_json", False))
    output_format = getattr(args, "output_format", None)

    try:
        if cmd == "status":
            result = get_collab_status()
        elif cmd == "queue":
            q = CollaborationQueue()
            if args.reconcile:
                rec = q.reconcile_unknown(stale_after_seconds=args.stale_seconds)
                result = {"ok": True, "reconciled": rec, "jobs": q.list_jobs(limit=args.limit, status=args.status)}
            else:
                result = {"ok": True, "db_path": str(q.db_path), "jobs": q.list_jobs(limit=args.limit, status=args.status)}
        elif cmd == "ask":
            result = dispatch_peer_review(args.peer, args.prompt, timeout=args.timeout, dry_run=args.dry_run)
        elif cmd == "router-check":
            result = RouterClient(provider=args.provider, env_path=args.env_file).check(probe_http=bool(args.probe))
        elif cmd == "providers":
            result = list_providers(env_path=args.env_file)
        elif cmd == "keys":
            if args.action == "list":
                result = list_local_keys(env_path=args.env_file)
            elif args.action == "set":
                if not args.name:
                    result = {"ok": False, "error": "--name is required for 'keys set'"}
                else:
                    if args.stdin or not sys.stdin.isatty():
                        raw_val = sys.stdin.read().strip()
                    else:
                        raw_val = getpass.getpass(f"Enter value for {args.name}: ").strip()
                    result = set_local_key(args.name, raw_val, env_path=args.env_file)
            elif args.action == "unset":
                if not args.name:
                    result = {"ok": False, "error": "--name is required for 'keys unset'"}
                else:
                    result = unset_local_key(args.name, env_path=args.env_file)
            else:
                result = {"ok": False, "error": f"Unknown keys action '{args.action}'"}
        elif cmd == "chat":
            client = RouterClient(provider=args.provider, env_path=args.env_file)
            messages: List[Dict[str, Any]] = []
            if args.system:
                messages.append({"role": "system", "content": args.system})
            messages.append({"role": "user", "content": args.prompt})
            result = client.chat_completion(
                messages,
                model=args.model,
                timeout=args.timeout,
                max_tokens=args.max_tokens,
                dry_run=bool(args.dry_run),
            )
        else:
            parser.print_help()
            return 2
    except Exception as exc:
        result = {"ok": False, "error": str(exc)}

    if output_format:
        print(interchange.render_interchange(result, fmt=output_format))
    elif as_json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        if cmd == "status":
            r_status: Dict[str, Any] = result
            print(
                f"Peers available: {', '.join(r_status['available_peers']) or 'none'} | "
                f"Active provider: {r_status['router'].get('active_provider')} | "
                f"Router URL configured: {r_status['router']['base_url_configured']} | "
                f"Recent jobs: {r_status['recent_job_count']}"
            )
        elif cmd == "providers" and result.get("ok"):
            r_prov: Dict[str, Any] = result
            print(
                f"Active auto-provider: {r_prov['active_provider']} "
                f"({r_prov['configured_count']}/{r_prov['provider_count']} configured) | "
                f"Env file: {r_prov['env_file']}"
            )
            for pname in PROVIDER_PRIORITY:
                info = r_prov["providers"][pname]
                state = "CONFIGURED" if info["configured"] else ("LOCAL" if info["ready"] else "unset")
                print(
                    f"  - {pname:10s} [{state:10s}] key={info['masked_key']:14s} "
                    f"dialect={info['dialect']:9s} model={info['default_model']}"
                )
        elif cmd == "keys" and result.get("ok"):
            r_keys: Dict[str, Any] = result
            if args.action == "list":
                print(f"Env file: {r_keys['env_file']} ({r_keys['count']} key(s))")
                for item in r_keys["keys"]:
                    ov = " (overridden by process env)" if item["overridden_by_env"] else ""
                    print(f"  - {item['name']} = {item['masked']}{ov}")
            else:
                print(f"{str(r_keys['action']).upper()} {r_keys['name']} -> {r_keys['masked']} ({r_keys['env_file']})")
        else:
            print(json.dumps(result, indent=2, ensure_ascii=False))

    return 0 if result.get("ok", True) else 1


__all__ = [
    "JOB_STATES",
    "SUPPORTED_PEERS",
    "PROVIDER_PRIORITY",
    "PROVIDER_PRESETS",
    "PROVIDER_ENV_KEYS",
    "get_collab_db_path",
    "get_env_file_path",
    "mask_secret",
    "load_local_dotenv",
    "set_local_key",
    "unset_local_key",
    "list_local_keys",
    "list_providers",
    "CollaborationQueue",
    "RouterClient",
    "is_review_child",
    "detect_peers",
    "dispatch_peer_review",
    "get_collab_status",
    "main",
]

if __name__ == "__main__":
    raise SystemExit(main())
