"""Portable Cross-Agent Collaborator (``omni-collab``):
- SQLite WAL coordination job queue (``RESERVED -> RUNNING -> DONE | FAILED | UNKNOWN``)
  with fail-closed ``reconcile_unknown`` recovery.
- OpenAI-compatible HTTP multi-provider router adapter (env vars only, zero hardcoded secrets).
- Bounded CLI peer-review dispatcher (``codex``, ``claude``, ``gemini``, ``agy``, ``opencode``,
  ``hermes``) honoring the ``OMNI_REVIEW_CHILD=1`` anti-recursion guard.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import threading
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from . import get_omni_home

JOB_STATES: Tuple[str, ...] = ("RESERVED", "RUNNING", "DONE", "FAILED", "UNKNOWN")
SUPPORTED_PEERS: Tuple[str, ...] = ("codex", "claude", "gemini", "agy", "opencode", "hermes")
PROVIDER_ENV_KEYS: Tuple[str, ...] = (
    "OMNI_ROUTER_BASE_URL",
    "OMNI_ROUTER_API_KEY",
    "OPENAI_API_KEY",
    "GEMINI_API_KEY",
    "ANTHROPIC_API_KEY",
)

_QUEUE_LOCK = threading.RLock()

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
    """OpenAI-compatible multi-provider HTTP router adapter reading strictly from env vars."""

    def __init__(
        self,
        base_url: Optional[str] = None,
        api_key: Optional[str] = None,
    ) -> None:
        self.base_url = (base_url or os.environ.get("OMNI_ROUTER_BASE_URL", "")).strip().rstrip("/")
        self._api_key = (
            api_key
            or os.environ.get("OMNI_ROUTER_API_KEY", "")
            or os.environ.get("OPENAI_API_KEY", "")
        ).strip()

    def configured_providers(self) -> Dict[str, bool]:
        """Report which provider environment variables are set (booleans only, never key values)."""
        return {key: bool(os.environ.get(key, "").strip()) for key in PROVIDER_ENV_KEYS}

    def check(self, *, probe_http: bool = False, timeout: int = 5) -> Dict[str, Any]:
        env_flags = self.configured_providers()
        result: Dict[str, Any] = {
            "ok": True,
            "base_url_configured": bool(self.base_url),
            "base_url": self.base_url if self.base_url else None,
            "providers_configured": env_flags,
            "http_reachable": None,
        }
        if probe_http and self.base_url:
            url = f"{self.base_url}/models"
            headers = {"Accept": "application/json"}
            if self._api_key:
                headers["Authorization"] = f"Bearer {self._api_key}"
            req = urllib.request.Request(url, headers=headers, method="GET")
            try:
                with urllib.request.urlopen(req, timeout=max(1, int(timeout))) as resp:
                    result["http_reachable"] = 200 <= resp.status < 300
                    result["http_status"] = int(resp.status)
            except Exception as exc:
                result["http_reachable"] = False
                result["http_error"] = str(exc)
        return result

    def chat_completion(
        self,
        messages: Sequence[Dict[str, Any]],
        *,
        model: str = "gpt-4o-mini",
        timeout: int = 30,
    ) -> Dict[str, Any]:
        if not self.base_url:
            return {"ok": False, "error": "OMNI_ROUTER_BASE_URL is not configured"}
        url = f"{self.base_url}/chat/completions"
        payload = json.dumps({"model": model, "messages": list(messages)}).encode("utf-8")
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        req = urllib.request.Request(url, data=payload, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=max(1, int(timeout))) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
                return {"ok": True, "status": int(resp.status), "response": data}
        except urllib.error.HTTPError as exc:
            return {"ok": False, "status": int(exc.code), "error": f"HTTP {exc.code}: {exc.reason}"}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}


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
    parser = argparse.ArgumentParser(prog="omni-collab", description="Cross-agent collaborator & coordination queue")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    sub = parser.add_subparsers(dest="command")

    p_status = sub.add_parser("status", help="Show detected peers, router env readiness, and queue status")
    p_status.add_argument("--json", action="store_true", dest="sub_json")

    p_queue = sub.add_parser("queue", help="List or reconcile coordination jobs")
    p_queue.add_argument("--limit", type=int, default=20)
    p_queue.add_argument("--status", default=None)
    p_queue.add_argument("--reconcile", action="store_true", help="Mark stale in-flight jobs UNKNOWN (fail-closed)")
    p_queue.add_argument("--stale-seconds", type=int, default=300)
    p_queue.add_argument("--json", action="store_true", dest="sub_json")

    p_ask = sub.add_parser("ask", help="Dispatch a bounded peer review request")
    p_ask.add_argument("peer", choices=list(SUPPORTED_PEERS))
    p_ask.add_argument("prompt")
    p_ask.add_argument("--timeout", type=int, default=60)
    p_ask.add_argument("--dry-run", action="store_true")
    p_ask.add_argument("--json", action="store_true", dest="sub_json")

    p_router = sub.add_parser("router-check", help="Check configured multi-provider router env vars")
    p_router.add_argument("--probe", action="store_true", help="Perform HTTP GET /models probe if base URL is set")
    p_router.add_argument("--json", action="store_true", dest="sub_json")

    args = parser.parse_args(argv)
    cmd = args.command or "status"
    as_json = bool(args.json or getattr(args, "sub_json", False))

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
        result = RouterClient().check(probe_http=bool(args.probe))
    else:
        parser.print_help()
        return 2

    if as_json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        if cmd == "status":
            print(
                f"Peers available: {', '.join(result['available_peers']) or 'none'} | "
                f"Router URL configured: {result['router']['base_url_configured']} | "
                f"Recent jobs: {result['recent_job_count']}"
            )
        else:
            print(json.dumps(result, indent=2, ensure_ascii=False))

    return 0 if result.get("ok", True) else 1


__all__ = [
    "JOB_STATES",
    "SUPPORTED_PEERS",
    "PROVIDER_ENV_KEYS",
    "get_collab_db_path",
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
