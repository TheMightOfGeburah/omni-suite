"""Thread-safe WAL SQLite token savings ledger, atomic JSON summary mirror, and raw CLI log archiver.

All paths resolve dynamically via environment variables or ``get_omni_home()``.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import re
import sqlite3
import tempfile
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from . import get_omni_home

_DB_LOCK = threading.RLock()
_LABEL_SAFE_RE = re.compile(r"[^A-Za-z0-9_.-]+")

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS savings_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    caller TEXT NOT NULL,
    mode TEXT NOT NULL,
    label TEXT NOT NULL DEFAULT '',
    raw_chars INTEGER NOT NULL,
    compressed_chars INTEGER NOT NULL,
    raw_tokens INTEGER NOT NULL,
    compressed_tokens INTEGER NOT NULL,
    saved_tokens INTEGER NOT NULL,
    savings_pct REAL NOT NULL,
    raw_log_path TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_savings_events_ts ON savings_events(ts);
CREATE INDEX IF NOT EXISTS idx_savings_events_mode ON savings_events(mode);
"""


def _utc_now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def get_db_path(db_path: Optional[Union[str, Path]] = None) -> Path:
    """Resolve the SQLite telemetry database path."""
    if db_path is not None and str(db_path).strip():
        return Path(db_path).expanduser()
    env_db = os.environ.get("OMNI_TOKEN_TELEMETRY_DB", "").strip()
    if env_db:
        return Path(env_db).expanduser()
    return get_omni_home() / "state" / "token_telemetry.sqlite3"


def get_summary_path(db_path: Optional[Union[str, Path]] = None) -> Path:
    """Return the atomic JSON summary mirror path paired with ``db_path``."""
    resolved = get_db_path(db_path)
    return resolved.with_name("token_telemetry_summary.json")


def get_cmd_log_dir(log_dir: Optional[Union[str, Path]] = None) -> Path:
    """Resolve the directory used to store lossless raw CLI logs."""
    if log_dir is not None and str(log_dir).strip():
        return Path(log_dir).expanduser()
    env_dir = os.environ.get("OMNI_CMD_LOG_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser()
    return get_omni_home() / "state" / "cmd_logs"


def _atomic_write_json(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(serialized)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _connect(db_file: Path) -> sqlite3.Connection:
    db_file.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_file), timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    conn.executescript(_SCHEMA_SQL)
    return conn


def save_raw_log(
    content: str,
    label: str = "cmd",
    *,
    log_dir: Optional[Union[str, Path]] = None,
    max_keep: int = 200,
) -> str:
    """Persist verbatim CLI output to ``cmd_logs`` and prune oldest logs beyond ``max_keep``.

    Returns the saved log file path as a string.
    """
    target_dir = get_cmd_log_dir(log_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")
    safe_label = _LABEL_SAFE_RE.sub("_", (label or "cmd").strip())[:40].strip("_") or "cmd"
    digest = hashlib.sha256(content.encode("utf-8", errors="replace")).hexdigest()[:8]
    log_path = target_dir / f"{stamp}_{safe_label}_{digest}.log"

    fd, tmp_name = tempfile.mkstemp(prefix=".rawlog.", suffix=".tmp", dir=str(target_dir))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", errors="replace", newline="\n") as handle:
            handle.write(content)
            handle.flush()
        os.replace(tmp_path, log_path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise

    if max_keep > 0:
        try:
            logs = sorted(
                (p for p in target_dir.glob("*.log") if p.is_file()),
                key=lambda p: (p.stat().st_mtime_ns, p.name),
            )
            excess = len(logs) - max_keep
            for old_file in logs[: max(0, excess)]:
                try:
                    old_file.unlink(missing_ok=True)
                except OSError:
                    pass
        except OSError:
            pass

    return str(log_path)


def _compute_summary_unlocked(
    conn: sqlite3.Connection,
    db_file: Path,
    recent_limit: int = 20,
    include_mcp_profile: bool = False,
) -> Dict[str, Any]:
    totals_row = conn.execute(
        """
        SELECT
            COUNT(*) AS total_events,
            COALESCE(SUM(raw_chars), 0) AS total_raw_chars,
            COALESCE(SUM(compressed_chars), 0) AS total_compressed_chars,
            COALESCE(SUM(raw_tokens), 0) AS total_raw_tokens,
            COALESCE(SUM(compressed_tokens), 0) AS total_compressed_tokens,
            COALESCE(SUM(saved_tokens), 0) AS total_saved_tokens
        FROM savings_events
        """
    ).fetchone()

    total_events = int(totals_row["total_events"])
    total_raw_tokens = int(totals_row["total_raw_tokens"])
    total_compressed_tokens = int(totals_row["total_compressed_tokens"])
    total_saved_tokens = int(totals_row["total_saved_tokens"])
    overall_pct = round((total_saved_tokens / total_raw_tokens) * 100.0, 2) if total_raw_tokens > 0 else 0.0

    by_mode: Dict[str, Dict[str, Any]] = {}
    for row in conn.execute(
        """
        SELECT
            mode,
            COUNT(*) AS events,
            COALESCE(SUM(raw_tokens), 0) AS raw_tokens,
            COALESCE(SUM(compressed_tokens), 0) AS compressed_tokens,
            COALESCE(SUM(saved_tokens), 0) AS saved_tokens
        FROM savings_events
        GROUP BY mode
        ORDER BY saved_tokens DESC, mode ASC
        """
    ):
        r_tok = int(row["raw_tokens"])
        s_tok = int(row["saved_tokens"])
        by_mode[str(row["mode"])] = {
            "events": int(row["events"]),
            "raw_tokens": r_tok,
            "compressed_tokens": int(row["compressed_tokens"]),
            "saved_tokens": s_tok,
            "savings_pct": round((s_tok / r_tok) * 100.0, 2) if r_tok > 0 else 0.0,
        }

    by_caller: Dict[str, Dict[str, Any]] = {}
    for row in conn.execute(
        """
        SELECT
            caller,
            COUNT(*) AS events,
            COALESCE(SUM(raw_tokens), 0) AS raw_tokens,
            COALESCE(SUM(saved_tokens), 0) AS saved_tokens
        FROM savings_events
        GROUP BY caller
        ORDER BY saved_tokens DESC, caller ASC
        """
    ):
        r_tok = int(row["raw_tokens"])
        s_tok = int(row["saved_tokens"])
        by_caller[str(row["caller"])] = {
            "events": int(row["events"]),
            "raw_tokens": r_tok,
            "saved_tokens": s_tok,
            "savings_pct": round((s_tok / r_tok) * 100.0, 2) if r_tok > 0 else 0.0,
        }

    recent: List[Dict[str, Any]] = []
    limit = max(0, int(recent_limit))
    if limit > 0:
        for row in conn.execute(
            """
            SELECT id, ts, caller, mode, label, raw_chars, compressed_chars,
                   raw_tokens, compressed_tokens, saved_tokens, savings_pct, raw_log_path
            FROM savings_events
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ):
            recent.append(dict(row))

    summary: Dict[str, Any] = {
        "updated_at": _utc_now_iso(),
        "db_path": str(db_file),
        "total_events": total_events,
        "total_raw_chars": int(totals_row["total_raw_chars"]),
        "total_compressed_chars": int(totals_row["total_compressed_chars"]),
        "total_raw_tokens": total_raw_tokens,
        "total_compressed_tokens": total_compressed_tokens,
        "total_saved_tokens": total_saved_tokens,
        "overall_savings_pct": overall_pct,
        "by_mode": by_mode,
        "by_caller": by_caller,
        "recent": recent,
    }

    if include_mcp_profile:
        try:
            from . import mcp_profiles

            status = mcp_profiles.get_profile_status()
            summary["mcp_profile"] = {
                "active_profile": status.get("active_profile"),
                "enabled_servers": status.get("enabled_count", 0),
                "total_servers": status.get("total_count", 0),
                "estimated_tokens": status.get("estimated_tokens", 0),
                "compact_gateway": status.get("compact_gateway", False),
            }
        except Exception:
            summary["mcp_profile"] = None

    return summary


def record_savings(
    *,
    caller: str,
    mode: str,
    raw_chars: int,
    compressed_chars: int,
    raw_tokens: int,
    compressed_tokens: int,
    label: str = "",
    raw_log_path: str = "",
    db_path: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Record a token compression event and atomically refresh the JSON summary mirror."""
    db_file = get_db_path(db_path)
    raw_t = max(0, int(raw_tokens))
    comp_t = max(0, int(compressed_tokens))
    saved_t = max(0, raw_t - comp_t)
    pct = round((saved_t / raw_t) * 100.0, 2) if raw_t > 0 else 0.0
    ts = _utc_now_iso()

    with _DB_LOCK:
        conn = _connect(db_file)
        try:
            cur = conn.execute(
                """
                INSERT INTO savings_events (
                    ts, caller, mode, label, raw_chars, compressed_chars,
                    raw_tokens, compressed_tokens, saved_tokens, savings_pct, raw_log_path
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ts,
                    str(caller or "unknown"),
                    str(mode or "unknown"),
                    str(label or ""),
                    max(0, int(raw_chars)),
                    max(0, int(compressed_chars)),
                    raw_t,
                    comp_t,
                    saved_t,
                    pct,
                    str(raw_log_path or ""),
                ),
            )
            conn.commit()
            event_id = int(cur.lastrowid or 0)
            mirror = _compute_summary_unlocked(conn, db_file, recent_limit=20, include_mcp_profile=False)
        finally:
            conn.close()
        _atomic_write_json(get_summary_path(db_file), mirror)

    return {
        "id": event_id,
        "ts": ts,
        "caller": str(caller or "unknown"),
        "mode": str(mode or "unknown"),
        "label": str(label or ""),
        "raw_chars": max(0, int(raw_chars)),
        "compressed_chars": max(0, int(compressed_chars)),
        "raw_tokens": raw_t,
        "compressed_tokens": comp_t,
        "saved_tokens": saved_t,
        "savings_pct": pct,
        "raw_log_path": str(raw_log_path or ""),
    }


def get_summary(
    recent_limit: int = 20,
    include_mcp_profile: bool = True,
    db_path: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Return aggregated telemetry totals, per-mode/caller breakdowns, and recent events."""
    db_file = get_db_path(db_path)
    with _DB_LOCK:
        if not db_file.exists():
            empty: Dict[str, Any] = {
                "updated_at": _utc_now_iso(),
                "db_path": str(db_file),
                "total_events": 0,
                "total_raw_chars": 0,
                "total_compressed_chars": 0,
                "total_raw_tokens": 0,
                "total_compressed_tokens": 0,
                "total_saved_tokens": 0,
                "overall_savings_pct": 0.0,
                "by_mode": {},
                "by_caller": {},
                "recent": [],
            }
            if include_mcp_profile:
                try:
                    from . import mcp_profiles

                    status = mcp_profiles.get_profile_status()
                    empty["mcp_profile"] = {
                        "active_profile": status.get("active_profile"),
                        "enabled_servers": status.get("enabled_count", 0),
                        "total_servers": status.get("total_count", 0),
                        "estimated_tokens": status.get("estimated_tokens", 0),
                        "compact_gateway": status.get("compact_gateway", False),
                    }
                except Exception:
                    empty["mcp_profile"] = None
            return empty

        conn = _connect(db_file)
        try:
            return _compute_summary_unlocked(
                conn,
                db_file,
                recent_limit=recent_limit,
                include_mcp_profile=include_mcp_profile,
            )
        finally:
            conn.close()


def reset_telemetry(
    db_path: Optional[Union[str, Path]] = None,
    *,
    clear_logs: bool = False,
    log_dir: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Clear all telemetry events and refresh the atomic summary mirror."""
    db_file = get_db_path(db_path)
    deleted_events = 0
    deleted_logs = 0

    with _DB_LOCK:
        if db_file.exists():
            conn = _connect(db_file)
            try:
                cur = conn.execute("DELETE FROM savings_events")
                deleted_events = int(cur.rowcount or 0)
                conn.commit()
                mirror = _compute_summary_unlocked(conn, db_file, recent_limit=20, include_mcp_profile=False)
            finally:
                conn.close()
            _atomic_write_json(get_summary_path(db_file), mirror)

    if clear_logs:
        target_dir = get_cmd_log_dir(log_dir)
        if target_dir.exists():
            for log_file in target_dir.glob("*.log"):
                try:
                    log_file.unlink(missing_ok=True)
                    deleted_logs += 1
                except OSError:
                    pass

    return {
        "ok": True,
        "db_path": str(db_file),
        "deleted_events": deleted_events,
        "deleted_logs": deleted_logs,
    }


def get_otel_trace_path(trace_path: Optional[Union[str, Path]] = None) -> Path:
    """Resolve the rotating OTel JSONL trace sink path."""
    if trace_path is not None and str(trace_path).strip():
        return Path(trace_path).expanduser()
    env_path = os.environ.get("OMNI_OTEL_TRACE_PATH", "").strip()
    if env_path:
        return Path(env_path).expanduser()
    return get_omni_home() / "state" / "otel_traces.jsonl"


def _otel_percentile(sorted_vals: List[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return round(float(sorted_vals[0]), 3)
    k = (len(sorted_vals) - 1) * (pct / 100.0)
    lo = int(k)
    hi = min(len(sorted_vals) - 1, lo + 1)
    if lo == hi:
        return round(float(sorted_vals[lo]), 3)
    return round(float(sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (k - lo)), 3)


def summarize_trace_jsonl(
    trace_path: Optional[Union[str, Path]] = None,
    window_hours: int = 24,
    *,
    slow_hook_threshold_ms: float = 2000.0,
) -> Dict[str, Any]:
    """Summarize rotating OTel JSONL spans (p50/p95 latencies, error rates, hooks > 2,000 ms)."""
    p = get_otel_trace_path(trace_path).resolve()
    cutoff = _dt.datetime.now(_dt.timezone.utc) - _dt.timedelta(hours=max(1, int(window_hours)))
    files = [f for f in [p, *(p.with_name(f"{p.name}.{i}") for i in range(1, 10))] if f.is_file()]

    spans: List[Dict[str, Any]] = []
    for fpath in files:
        try:
            text = fpath.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for line in text.splitlines():
            s = line.strip()
            if not s or not s.startswith("{"):
                continue
            try:
                obj = json.loads(s)
            except json.JSONDecodeError:
                continue
            if not isinstance(obj, dict):
                continue
            ts_raw = str(obj.get("timestamp_utc") or "")
            if ts_raw:
                try:
                    ts_dt = _dt.datetime.fromisoformat(ts_raw.replace("Z", "+00:00"))
                    if ts_dt < cutoff:
                        continue
                except ValueError:
                    pass
            spans.append(obj)

    all_durs: List[float] = []
    errors = 0
    buckets: Dict[str, Dict[str, Dict[str, Any]]] = {"tool": {}, "hook": {}, "mcp_server": {}, "other": {}}
    slow_hooks: List[Dict[str, Any]] = []

    for sp in spans:
        dur = float(sp.get("duration_ms") or 0.0)
        is_err = str(sp.get("status", "OK")).upper() == "ERROR"
        all_durs.append(dur)
        if is_err:
            errors += 1
        raw_attrs = sp.get("attributes")
        attrs: Dict[str, Any] = raw_attrs if isinstance(raw_attrs, dict) else {}
        name = str(sp.get("name") or "unknown")
        if "hook" in attrs or name.lower().startswith("hook"):
            bkind, bkey = "hook", str(attrs.get("hook") or attrs.get("hook.event") or name)
        elif "mcp_server" in attrs or "mcp.server" in attrs or name.lower().startswith("mcp"):
            bkind, bkey = "mcp_server", str(attrs.get("mcp_server") or attrs.get("mcp.server") or name)
        elif "tool" in attrs or "tool.name" in attrs or name.lower().startswith("tool"):
            bkind, bkey = "tool", str(attrs.get("tool") or attrs.get("tool.name") or name)
        else:
            bkind, bkey = "other", name
        rec = buckets[bkind].setdefault(bkey, {"durs": [], "errors": 0, "count": 0})
        rec["durs"].append(dur)
        rec["count"] += 1
        if is_err:
            rec["errors"] += 1
        if bkind == "hook" and dur > slow_hook_threshold_ms:
            slow_hooks.append(
                {
                    "hook": bkey,
                    "name": name,
                    "trace_id": sp.get("trace_id"),
                    "span_id": sp.get("span_id"),
                    "duration_ms": round(dur, 3),
                    "threshold_ms": slow_hook_threshold_ms,
                }
            )

    def _agg(m: Dict[str, Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
        out: Dict[str, Dict[str, Any]] = {}
        for k, v in sorted(m.items()):
            sd = sorted(v["durs"])
            c = v["count"]
            out[k] = {
                "count": c,
                "error_count": v["errors"],
                "error_rate": round(v["errors"] / c, 4) if c else 0.0,
                "p50_ms": _otel_percentile(sd, 50.0),
                "p95_ms": _otel_percentile(sd, 95.0),
                "max_ms": round(max(sd), 3) if sd else 0.0,
            }
        return out

    all_sorted = sorted(all_durs)
    total = len(spans)
    return {
        "ok": True,
        "trace_path": str(p),
        "window_hours": int(window_hours),
        "total_spans": total,
        "error_count": errors,
        "error_rate": round(errors / total, 4) if total else 0.0,
        "p50_ms": _otel_percentile(all_sorted, 50.0),
        "p95_ms": _otel_percentile(all_sorted, 95.0),
        "max_ms": round(max(all_sorted), 3) if all_sorted else 0.0,
        "by_tool": _agg(buckets["tool"]),
        "by_hook": _agg(buckets["hook"]),
        "by_mcp_server": _agg(buckets["mcp_server"]),
        "slow_hook_threshold_ms": slow_hook_threshold_ms,
        "slow_hooks_count": len(slow_hooks),
        "slow_hooks": slow_hooks,
    }


__all__ = [
    "get_db_path",
    "get_summary_path",
    "get_cmd_log_dir",
    "get_otel_trace_path",
    "save_raw_log",
    "record_savings",
    "get_summary",
    "reset_telemetry",
    "summarize_trace_jsonl",
]
