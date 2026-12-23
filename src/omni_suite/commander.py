"""Portable Omni Commander (``omni-commander``): cross-platform stateful PTY/shell sessions,
persistent async background jobs, AST/regex code intelligence, archive/CSV artifact inspection,
and a 24-tool MCP stdio + OpenAPI 3.1.0 HTTP server compatible with ChatGPT Custom GPT Actions.

Pure Python >=3.10 standard library only. Zero hardcoded user paths or secrets.
"""

from __future__ import annotations

import argparse
import ast
import codecs
import csv
import datetime as _dt
import fnmatch
import hashlib
import hmac
import io
import json
import os
import re
import shlex
import struct
import subprocess
import sys
import tarfile
import threading
import time
import uuid
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, BinaryIO, Dict, List, Optional, Sequence, Tuple, Union
from urllib.parse import urlparse

from . import __version__, configure_utf8_stdio, get_omni_home
from .harness_engine import OmniHarnessEngine, _SKIP_DIRS, _atomic_write_text

PROTOCOL_VERSION = "2024-11-05"

_STRUCTURAL_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("class", re.compile(r"^\s*(?:export\s+)?(?:default\s+)?(?:abstract\s+)?class\s+([A-Za-z_][A-Za-z0-9_]*)")),
    ("interface", re.compile(r"^\s*(?:export\s+)?interface\s+([A-Za-z_][A-Za-z0-9_]*)")),
    ("type", re.compile(r"^\s*(?:export\s+)?type\s+([A-Za-z_][A-Za-z0-9_]*)\s*=")),
    ("enum", re.compile(r"^\s*(?:export\s+)?(?:pub(?:\([^)]*\))?\s+)?enum\s+([A-Za-z_][A-Za-z0-9_]*)")),
    ("struct", re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?struct\s+([A-Za-z_][A-Za-z0-9_]*)")),
    ("trait", re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?trait\s+([A-Za-z_][A-Za-z0-9_]*)")),
    (
        "function",
        re.compile(
            r"^\s*(?:export\s+)?(?:default\s+)?(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?"
            r"(?:function|fn|func|def)\s+(?:\([^)]*\)\s+)?([A-Za-z_][A-Za-z0-9_]*)"
        ),
    ),
)

_CODE_EXTENSIONS = {
    ".py",
    ".ts",
    ".tsx",
    ".js",
    ".jsx",
    ".mjs",
    ".cjs",
    ".rs",
    ".go",
    ".java",
    ".c",
    ".h",
    ".cpp",
    ".hpp",
    ".cs",
    ".rb",
    ".php",
}


def _utc_now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _is_binary_bytes(sample: bytes) -> bool:
    return b"\x00" in sample[:4096]


def _parse_command_argv(command: Optional[Union[str, Sequence[str]]]) -> List[str]:
    if command is None:
        return ["cmd.exe"] if os.name == "nt" else ["/bin/sh"]
    if isinstance(command, str):
        cleaned = command.strip()
        if not cleaned:
            return ["cmd.exe"] if os.name == "nt" else ["/bin/sh"]
        parts = shlex.split(cleaned, posix=(os.name != "nt"))
        if os.name == "nt":
            parts = [p[1:-1] if len(p) >= 2 and p[0] == p[-1] and p[0] in ('"', "'") else p for p in parts]
        return parts or (["cmd.exe"] if os.name == "nt" else ["/bin/sh"])
    return [str(part) for part in command]


def _terminate_process_cleanly(proc: subprocess.Popen[bytes], *, force: bool = False, timeout: float = 3.0) -> Optional[int]:
    """Terminate/kill a subprocess and close all standard streams to prevent Windows handle locks."""
    if proc.stdin is not None:
        try:
            proc.stdin.close()
        except Exception:
            pass

    if proc.poll() is None:
        try:
            if force:
                proc.kill()
            else:
                proc.terminate()
        except Exception:
            pass
        try:
            proc.wait(timeout=max(0.2, float(timeout)))
        except subprocess.TimeoutExpired:
            try:
                proc.kill()
            except Exception:
                pass
            try:
                proc.wait(timeout=2.0)
            except Exception:
                pass

    for stream in (proc.stdout, proc.stderr):
        if stream is not None:
            try:
                stream.close()
            except Exception:
                pass

    return proc.poll()


class _PtySession:
    """Single stateful subprocess shell session backed by a daemon reader thread and ring buffer."""

    def __init__(
        self,
        session_id: str,
        proc: subprocess.Popen[bytes],
        command: List[str],
        cwd: Path,
        max_buffer_chars: int = 200_000,
    ) -> None:
        self.session_id = session_id
        self.proc = proc
        self.command = list(command)
        self.cwd = cwd
        self.created_at = _utc_now_iso()
        self.max_buffer_chars = max(4096, int(max_buffer_chars))

        self._cond = threading.Condition()
        self._buffer: str = ""
        self._base_offset: int = 0
        self._total_chars: int = 0
        self._read_cursor: int = 0
        self._eof: bool = False
        self._closed: bool = False

        self._reader = threading.Thread(
            target=self._read_loop,
            name=f"omni-pty-{session_id}",
            daemon=True,
        )
        self._reader.start()

    def _read_loop(self) -> None:
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        stream = self.proc.stdout
        try:
            while stream is not None:
                chunk = stream.read(4096)
                if not chunk:
                    break
                text = decoder.decode(chunk, final=False)
                if text:
                    self._append_output(text)
            tail = decoder.decode(b"", final=True)
            if tail:
                self._append_output(tail)
        except Exception:
            pass
        finally:
            with self._cond:
                self._eof = True
                self._cond.notify_all()

    def _append_output(self, text: str) -> None:
        with self._cond:
            self._buffer += text
            self._total_chars += len(text)
            if len(self._buffer) > self.max_buffer_chars:
                drop = len(self._buffer) - self.max_buffer_chars
                self._buffer = self._buffer[drop:]
                self._base_offset += drop
                if self._read_cursor < self._base_offset:
                    self._read_cursor = self._base_offset
            self._cond.notify_all()

    def is_running(self) -> bool:
        return self.proc.poll() is None

    def send(self, data: str, *, append_newline: bool = True, wait_ms: int = 100) -> Dict[str, Any]:
        if not self.is_running():
            return {
                "ok": False,
                "session_id": self.session_id,
                "error": f"Shell session '{self.session_id}' has already exited (code={self.proc.returncode}).",
                "running": False,
                "exit_code": self.proc.returncode,
            }
        payload_text = str(data or "")
        if append_newline and not payload_text.endswith(("\n", "\r")):
            payload_text += "\r\n" if os.name == "nt" else "\n"
        raw = payload_text.encode("utf-8", errors="replace")

        with self._cond:
            before_total = self._total_chars

        try:
            assert self.proc.stdin is not None
            self.proc.stdin.write(raw)
            self.proc.stdin.flush()
        except Exception as exc:
            return {
                "ok": False,
                "session_id": self.session_id,
                "error": f"Failed writing to session '{self.session_id}': {exc}",
                "running": self.is_running(),
                "exit_code": self.proc.poll(),
            }

        wait_s = max(0.0, min(10.0, float(wait_ms) / 1000.0))
        if wait_s > 0:
            deadline = time.monotonic() + wait_s
            with self._cond:
                while self._total_chars == before_total and not self._eof:
                    rem = deadline - time.monotonic()
                    if rem <= 0:
                        break
                    self._cond.wait(timeout=rem)

        return {
            "ok": True,
            "session_id": self.session_id,
            "bytes_sent": len(raw),
            "running": self.is_running(),
            "exit_code": self.proc.poll(),
        }

    def read(self, *, max_chars: int = 32_000, wait_ms: int = 200, from_start: bool = False) -> Dict[str, Any]:
        cap = max(1, int(max_chars))
        wait_s = max(0.0, min(10.0, float(wait_ms) / 1000.0))
        deadline = time.monotonic() + wait_s

        with self._cond:
            if not from_start and wait_s > 0 and not self._eof:
                # Wait for initial unread output up to deadline
                while self._read_cursor >= self._total_chars and not self._eof:
                    rem = deadline - time.monotonic()
                    if rem <= 0:
                        break
                    self._cond.wait(timeout=rem)
                # Briefly coalesce follow-up chunks (e.g. prompt + command output) until quiet or deadline
                settle_s = min(0.08, wait_s)
                while not self._eof and (self._total_chars - self._read_cursor) < cap:
                    rem = deadline - time.monotonic()
                    if rem <= 0:
                        break
                    prev_total = self._total_chars
                    self._cond.wait(timeout=min(settle_s, rem))
                    if self._total_chars == prev_total:
                        break

            start_abs = self._base_offset if from_start else max(self._base_offset, self._read_cursor)
            rel = max(0, start_abs - self._base_offset)
            available = self._buffer[rel:]
            truncated = len(available) > cap
            chunk = available[:cap]
            if not from_start:
                self._read_cursor = start_abs + len(chunk)
            unread_remaining = max(0, self._total_chars - self._read_cursor)

        return {
            "ok": True,
            "session_id": self.session_id,
            "output": chunk,
            "chars_read": len(chunk),
            "truncated": truncated,
            "unread_remaining": unread_remaining,
            "running": self.is_running(),
            "exit_code": self.proc.poll(),
        }

    def status(self) -> Dict[str, Any]:
        with self._cond:
            buffered_chars = len(self._buffer)
            unread_chars = max(0, self._total_chars - self._read_cursor)
            total_chars = self._total_chars
            eof = self._eof
        return {
            "ok": True,
            "session_id": self.session_id,
            "pid": self.proc.pid,
            "command": list(self.command),
            "cwd": str(self.cwd),
            "created_at": self.created_at,
            "running": self.is_running(),
            "exit_code": self.proc.poll(),
            "eof": eof,
            "buffered_chars": buffered_chars,
            "unread_chars": unread_chars,
            "total_chars": total_chars,
        }

    def stop(self, *, force: bool = False, timeout: float = 3.0) -> Dict[str, Any]:
        exit_code = _terminate_process_cleanly(self.proc, force=force, timeout=timeout)
        self._reader.join(timeout=2.0)
        self._closed = True
        return {
            "ok": True,
            "session_id": self.session_id,
            "stopped": True,
            "running": self.is_running(),
            "exit_code": exit_code,
        }


class PtyManager:
    """Cross-platform manager for stateful interactive subprocess shell sessions."""

    def __init__(self, workspace: Optional[Union[str, Path]] = None, max_buffer_chars: int = 200_000) -> None:
        self.workspace = Path(workspace).expanduser().resolve() if workspace else Path.cwd().resolve()
        self.max_buffer_chars = max(4096, int(max_buffer_chars))
        self._lock = threading.RLock()
        self._sessions: Dict[str, _PtySession] = {}

    def _resolve_cwd(self, cwd: Optional[Union[str, Path]]) -> Path:
        if cwd is None or not str(cwd).strip():
            return self.workspace
        p = Path(cwd).expanduser()
        if not p.is_absolute():
            p = self.workspace / p
        return p.resolve()

    def shell_start(
        self,
        command: Optional[Union[str, Sequence[str]]] = None,
        *,
        cwd: Optional[Union[str, Path]] = None,
        env: Optional[Dict[str, str]] = None,
        session_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        argv = _parse_command_argv(command)
        work_dir = self._resolve_cwd(cwd)
        if not work_dir.is_dir():
            return {"ok": False, "error": f"Working directory does not exist: {work_dir}"}

        child_env = os.environ.copy()
        if isinstance(env, dict):
            for k, v in env.items():
                child_env[str(k)] = str(v)

        sid = (session_id or "").strip() or f"pty-{uuid.uuid4().hex[:10]}"
        with self._lock:
            if sid in self._sessions and self._sessions[sid].is_running():
                return {"ok": False, "error": f"Session '{sid}' is already running."}

        try:
            proc = subprocess.Popen(
                argv,
                cwd=str(work_dir),
                env=child_env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                bufsize=0,
            )
        except Exception as exc:
            return {"ok": False, "error": f"Failed to start shell session: {exc}"}

        sess = _PtySession(sid, proc, argv, work_dir, max_buffer_chars=self.max_buffer_chars)
        with self._lock:
            self._sessions[sid] = sess

        return {
            "ok": True,
            "session_id": sid,
            "pid": proc.pid,
            "command": argv,
            "cwd": str(work_dir),
            "running": sess.is_running(),
            "created_at": sess.created_at,
        }

    def shell_send(
        self,
        session_id: str,
        data: str = "",
        *,
        append_newline: bool = True,
        wait_ms: int = 100,
    ) -> Dict[str, Any]:
        with self._lock:
            sess = self._sessions.get(str(session_id or "").strip())
        if sess is None:
            return {"ok": False, "error": f"Unknown shell session '{session_id}'."}
        return sess.send(data, append_newline=append_newline, wait_ms=wait_ms)

    def shell_read(
        self,
        session_id: str,
        *,
        max_chars: int = 32_000,
        wait_ms: int = 200,
        from_start: bool = False,
    ) -> Dict[str, Any]:
        with self._lock:
            sess = self._sessions.get(str(session_id or "").strip())
        if sess is None:
            return {"ok": False, "error": f"Unknown shell session '{session_id}'."}
        return sess.read(max_chars=max_chars, wait_ms=wait_ms, from_start=from_start)

    def shell_status(self, session_id: Optional[str] = None) -> Dict[str, Any]:
        with self._lock:
            if session_id is not None and str(session_id).strip():
                sess = self._sessions.get(str(session_id).strip())
                if sess is None:
                    return {"ok": False, "error": f"Unknown shell session '{session_id}'."}
                return sess.status()
            items = [s.status() for s in self._sessions.values()]
        return {"ok": True, "count": len(items), "sessions": items}

    def shell_stop(self, session_id: str, *, force: bool = False, timeout: float = 3.0) -> Dict[str, Any]:
        sid = str(session_id or "").strip()
        with self._lock:
            sess = self._sessions.get(sid)
        if sess is None:
            return {"ok": False, "error": f"Unknown shell session '{session_id}'."}
        res = sess.stop(force=force, timeout=timeout)
        with self._lock:
            self._sessions.pop(sid, None)
        return res

    def close_all(self) -> Dict[str, Any]:
        with self._lock:
            items = list(self._sessions.items())
            self._sessions.clear()
        stopped: List[str] = []
        for sid, sess in items:
            try:
                sess.stop(force=True, timeout=2.0)
            except Exception:
                pass
            stopped.append(sid)
        return {"ok": True, "stopped_count": len(stopped), "stopped": stopped}


class _RunningJob:
    def __init__(
        self,
        job_id: str,
        proc: subprocess.Popen[bytes],
        receipt_path: Path,
        output_path: Path,
        receipt: Dict[str, Any],
        timeout: Optional[float],
    ) -> None:
        self.job_id = job_id
        self.proc = proc
        self.receipt_path = receipt_path
        self.output_path = output_path
        self.receipt = receipt
        self.timeout = timeout
        self.cancelled = False
        self.lock = threading.RLock()
        self.thread = threading.Thread(target=self._watch, name=f"omni-job-{job_id}", daemon=True)
        self.thread.start()

    def _persist_receipt(self) -> None:
        _atomic_write_text(self.receipt_path, json.dumps(self.receipt, indent=2, ensure_ascii=False) + "\n")

    def _watch(self) -> None:
        start_mono = time.monotonic()
        timed_out = False
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        captured_chunks: List[str] = []
        total_bytes = 0

        self.output_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with self.output_path.open("w", encoding="utf-8", newline="\n") as log_handle:
                stream = self.proc.stdout
                while stream is not None:
                    if self.timeout is not None and (time.monotonic() - start_mono) > self.timeout:
                        timed_out = True
                        _terminate_process_cleanly(self.proc, force=True, timeout=2.0)
                        break
                    chunk = stream.read(4096)
                    if not chunk:
                        break
                    total_bytes += len(chunk)
                    text = decoder.decode(chunk, final=False)
                    if text:
                        log_handle.write(text)
                        log_handle.flush()
                        captured_chunks.append(text)
                tail = decoder.decode(b"", final=True)
                if tail:
                    log_handle.write(tail)
                    log_handle.flush()
                    captured_chunks.append(tail)
        except Exception as exc:
            with self.lock:
                self.receipt["error"] = str(exc)

        exit_code = _terminate_process_cleanly(self.proc, force=False, timeout=2.0)
        elapsed_s = round(time.monotonic() - start_mono, 3)
        full_output = "".join(captured_chunks)
        tail_preview = full_output[-2000:] if full_output else ""

        with self.lock:
            if self.cancelled:
                status = "cancelled"
            elif timed_out:
                status = "timed_out"
            elif exit_code == 0:
                status = "completed"
            else:
                status = "failed"
            self.receipt.update(
                {
                    "status": status,
                    "exit_code": exit_code,
                    "finished_at": _utc_now_iso(),
                    "duration_s": elapsed_s,
                    "output_bytes": total_bytes,
                    "output_tail": tail_preview,
                }
            )
            try:
                self._persist_receipt()
            except Exception:
                pass


class JobManager:
    """Async background job runner with persistent JSON receipts under ``$OMNI_HOME/state/jobs``."""

    def __init__(
        self,
        omni_home: Optional[Union[str, Path]] = None,
        workspace: Optional[Union[str, Path]] = None,
    ) -> None:
        self.omni_home = Path(omni_home).expanduser().resolve() if omni_home else get_omni_home().resolve()
        self.workspace = Path(workspace).expanduser().resolve() if workspace else Path.cwd().resolve()
        self.jobs_dir = self.omni_home / "state" / "jobs"
        self._lock = threading.RLock()
        self._jobs: Dict[str, _RunningJob] = {}

    def _resolve_cwd(self, cwd: Optional[Union[str, Path]]) -> Path:
        if cwd is None or not str(cwd).strip():
            return self.workspace
        p = Path(cwd).expanduser()
        if not p.is_absolute():
            p = self.workspace / p
        return p.resolve()

    def _load_receipt_from_disk(self, job_id: str) -> Optional[Dict[str, Any]]:
        path = self.jobs_dir / f"{job_id}.json"
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
            return data if isinstance(data, dict) else None
        except Exception:
            return None

    def job_start(
        self,
        command: Union[str, Sequence[str]],
        *,
        cwd: Optional[Union[str, Path]] = None,
        env: Optional[Dict[str, str]] = None,
        timeout: Optional[float] = None,
        label: str = "",
    ) -> Dict[str, Any]:
        if isinstance(command, str) and not command.strip():
            return {"ok": False, "error": "Command is required."}
        if isinstance(command, (list, tuple)) and not command:
            return {"ok": False, "error": "Command is required."}

        work_dir = self._resolve_cwd(cwd)
        if not work_dir.is_dir():
            return {"ok": False, "error": f"Working directory does not exist: {work_dir}"}

        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        job_id = f"job-{uuid.uuid4().hex[:12]}"
        receipt_path = self.jobs_dir / f"{job_id}.json"
        output_path = self.jobs_dir / f"{job_id}.output.txt"

        child_env = os.environ.copy()
        if isinstance(env, dict):
            for k, v in env.items():
                child_env[str(k)] = str(v)

        is_shell = isinstance(command, str)
        try:
            proc = subprocess.Popen(
                command if is_shell else [str(x) for x in command],
                shell=is_shell,  # nosec B602 - intentional job-runner shell execution for string commands
                cwd=str(work_dir),
                env=child_env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                bufsize=0,
            )
        except Exception as exc:
            return {"ok": False, "error": f"Failed to start job: {exc}"}

        receipt: Dict[str, Any] = {
            "job_id": job_id,
            "label": str(label or ""),
            "command": command if isinstance(command, str) else [str(x) for x in command],
            "cwd": str(work_dir),
            "pid": proc.pid,
            "status": "running",
            "exit_code": None,
            "created_at": _utc_now_iso(),
            "finished_at": None,
            "duration_s": None,
            "timeout": float(timeout) if timeout is not None else None,
            "receipt_path": str(receipt_path),
            "output_path": str(output_path),
            "output_bytes": 0,
            "output_tail": "",
        }
        _atomic_write_text(receipt_path, json.dumps(receipt, indent=2, ensure_ascii=False) + "\n")

        runner = _RunningJob(
            job_id=job_id,
            proc=proc,
            receipt_path=receipt_path,
            output_path=output_path,
            receipt=receipt,
            timeout=float(timeout) if timeout is not None else None,
        )
        with self._lock:
            self._jobs[job_id] = runner

        return {"ok": True, **receipt}

    def job_status(self, job_id: Optional[str] = None, *, limit: int = 50) -> Dict[str, Any]:
        if job_id is not None and str(job_id).strip():
            jid = str(job_id).strip()
            with self._lock:
                runner = self._jobs.get(jid)
            if runner is not None:
                with runner.lock:
                    snap = dict(runner.receipt)
                return {"ok": True, **snap}
            disk = self._load_receipt_from_disk(jid)
            if disk is not None:
                return {"ok": True, **disk}
            return {"ok": False, "error": f"Job '{jid}' not found."}

        combined: Dict[str, Dict[str, Any]] = {}
        if self.jobs_dir.is_dir():
            for path in sorted(self.jobs_dir.glob("*.json")):
                data = self._load_receipt_from_disk(path.stem)
                if data and data.get("job_id"):
                    combined[str(data["job_id"])] = data
        with self._lock:
            for jid, runner in self._jobs.items():
                with runner.lock:
                    combined[jid] = dict(runner.receipt)

        ordered = sorted(combined.values(), key=lambda x: str(x.get("created_at", "")), reverse=True)
        cap = max(1, int(limit))
        return {"ok": True, "count": len(ordered), "jobs": ordered[:cap]}

    def job_logs(self, job_id: str, *, tail_lines: int = 200, max_chars: int = 32_000) -> Dict[str, Any]:
        jid = str(job_id or "").strip()
        status = self.job_status(jid)
        if not status.get("ok"):
            return status

        output_path = Path(str(status.get("output_path") or (self.jobs_dir / f"{jid}.output.txt")))
        if output_path.is_file():
            raw = output_path.read_text(encoding="utf-8", errors="replace")
        else:
            raw = str(status.get("output_tail", ""))

        lines = raw.splitlines()
        total_lines = len(lines)
        tcap = max(1, int(tail_lines))
        sliced = "\n".join(lines[-tcap:])
        ccap = max(1, int(max_chars))
        truncated = len(lines) > tcap or len(sliced) > ccap
        if len(sliced) > ccap:
            sliced = sliced[-ccap:]

        return {
            "ok": True,
            "job_id": jid,
            "status": status.get("status"),
            "exit_code": status.get("exit_code"),
            "total_lines": total_lines,
            "truncated": truncated,
            "output": sliced,
            "output_path": str(output_path),
        }

    def job_cancel(self, job_id: str, *, force: bool = False) -> Dict[str, Any]:
        jid = str(job_id or "").strip()
        with self._lock:
            runner = self._jobs.get(jid)
        if runner is None:
            disk = self._load_receipt_from_disk(jid)
            if disk is not None:
                return {"ok": True, "job_id": jid, "cancelled": False, "status": disk.get("status"), "note": "Job already finished."}
            return {"ok": False, "error": f"Job '{jid}' not found."}

        with runner.lock:
            runner.cancelled = True
        _terminate_process_cleanly(runner.proc, force=force, timeout=2.0)
        runner.thread.join(timeout=3.0)
        with runner.lock:
            snap = dict(runner.receipt)
        return {"ok": True, "cancelled": True, **snap}

    def job_receipt(self, job_id: str) -> Dict[str, Any]:
        jid = str(job_id or "").strip()
        receipt_path = self.jobs_dir / f"{jid}.json"
        if not receipt_path.is_file():
            return {"ok": False, "error": f"Receipt for job '{jid}' not found at {receipt_path}"}
        data = self._load_receipt_from_disk(jid)
        if data is None:
            return {"ok": False, "error": f"Corrupt receipt JSON at {receipt_path}"}
        return {"ok": True, "receipt_path": str(receipt_path), "receipt": data}

    def close_all(self) -> Dict[str, Any]:
        with self._lock:
            runners = list(self._jobs.values())
            self._jobs.clear()
        closed: List[str] = []
        for runner in runners:
            try:
                if runner.proc.poll() is None:
                    with runner.lock:
                        runner.cancelled = True
                    _terminate_process_cleanly(runner.proc, force=True, timeout=2.0)
                runner.thread.join(timeout=3.0)
                closed.append(runner.job_id)
            except Exception:
                pass
        return {"ok": True, "closed_count": len(closed), "closed": closed}


class CodeIntel:
    """Pure Python AST + structural regex code intelligence scanner."""

    def __init__(self, workspace: Optional[Union[str, Path]] = None) -> None:
        self.workspace = Path(workspace).expanduser().resolve() if workspace else Path.cwd().resolve()

    def _resolve(self, path: Optional[Union[str, Path]]) -> Path:
        if path is None or not str(path).strip():
            return self.workspace
        p = Path(path).expanduser()
        if not p.is_absolute():
            p = self.workspace / p
        return p.resolve()

    def _iter_files(self, target: Path, *, glob_pattern: Optional[str] = None) -> List[Path]:
        if target.is_file():
            return [target]
        if not target.is_dir():
            return []
        files: List[Path] = []
        for dirpath, dirnames, filenames in os.walk(target):
            dirnames[:] = sorted(d for d in dirnames if d not in _SKIP_DIRS)
            for fname in sorted(filenames):
                if glob_pattern and not fnmatch.fnmatch(fname, glob_pattern):
                    continue
                files.append(Path(dirpath) / fname)
        return files

    @staticmethod
    def _extract_python_symbols(fpath: Path, rel: str) -> List[Dict[str, Any]]:
        try:
            source = fpath.read_text(encoding="utf-8", errors="replace")
            tree = ast.parse(source)
        except Exception:
            return []

        symbols: List[Dict[str, Any]] = []

        def _visit(node: ast.AST, parent: str = "") -> None:
            for child in ast.iter_child_nodes(node):
                if isinstance(child, ast.ClassDef):
                    symbols.append(
                        {
                            "name": child.name,
                            "qualname": f"{parent}.{child.name}" if parent else child.name,
                            "kind": "class",
                            "file": rel,
                            "line": getattr(child, "lineno", 1),
                            "end_line": getattr(child, "end_lineno", getattr(child, "lineno", 1)),
                            "doc": (ast.get_docstring(child) or "").splitlines()[0][:120]
                            if ast.get_docstring(child)
                            else "",
                        }
                    )
                    _visit(child, parent=f"{parent}.{child.name}" if parent else child.name)
                elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    args_names = [a.arg for a in child.args.args]
                    sig = f"({', '.join(args_names)})"
                    kind = "method" if parent else ("async_function" if isinstance(child, ast.AsyncFunctionDef) else "function")
                    symbols.append(
                        {
                            "name": child.name,
                            "qualname": f"{parent}.{child.name}" if parent else child.name,
                            "kind": kind,
                            "signature": sig,
                            "file": rel,
                            "line": getattr(child, "lineno", 1),
                            "end_line": getattr(child, "end_lineno", getattr(child, "lineno", 1)),
                            "doc": (ast.get_docstring(child) or "").splitlines()[0][:120]
                            if ast.get_docstring(child)
                            else "",
                        }
                    )

        _visit(tree)
        return symbols

    @staticmethod
    def _extract_regex_symbols(fpath: Path, rel: str) -> List[Dict[str, Any]]:
        try:
            lines = fpath.read_text(encoding="utf-8", errors="replace").splitlines()
        except Exception:
            return []
        symbols: List[Dict[str, Any]] = []
        for idx, line in enumerate(lines, start=1):
            for kind, pat in _STRUCTURAL_PATTERNS:
                m = pat.match(line)
                if m:
                    sname = m.group(1)
                    symbols.append(
                        {
                            "name": sname,
                            "qualname": sname,
                            "kind": kind,
                            "file": rel,
                            "line": idx,
                            "end_line": idx,
                            "doc": "",
                        }
                    )
                    break
        return symbols

    def code_symbols(
        self,
        path: Optional[Union[str, Path]] = None,
        *,
        query: str = "",
        limit: int = 100,
    ) -> Dict[str, Any]:
        target = self._resolve(path)
        if not target.exists():
            return {"ok": False, "error": f"Path not found: {target}"}

        q = (query or "").strip().lower()
        cap = max(1, int(limit))
        base = target.parent if target.is_file() else target
        results: List[Dict[str, Any]] = []

        for fpath in self._iter_files(target):
            ext = fpath.suffix.lower()
            if ext not in _CODE_EXTENSIONS:
                continue
            try:
                rel = fpath.relative_to(base).as_posix()
            except ValueError:
                rel = fpath.name
            extracted = (
                self._extract_python_symbols(fpath, rel)
                if ext == ".py"
                else self._extract_regex_symbols(fpath, rel)
            )
            for sym in extracted:
                if q and q not in sym["name"].lower() and q not in sym.get("qualname", "").lower():
                    continue
                results.append(sym)
                if len(results) >= cap:
                    return {"ok": True, "root": str(target), "query": query, "count": len(results), "symbols": results}

        return {"ok": True, "root": str(target), "query": query, "count": len(results), "symbols": results}

    def code_definition(
        self,
        symbol: str,
        *,
        path: Optional[Union[str, Path]] = None,
        limit: int = 20,
    ) -> Dict[str, Any]:
        sym_name = str(symbol or "").strip()
        if not sym_name:
            return {"ok": False, "error": "Symbol name is required."}

        all_syms = self.code_symbols(path=path, query=sym_name, limit=max(100, int(limit) * 5))
        if not all_syms.get("ok"):
            return all_syms

        exact = [s for s in all_syms["symbols"] if s["name"] == sym_name or s.get("qualname") == sym_name]
        if not exact:
            exact = [s for s in all_syms["symbols"] if s["name"].lower() == sym_name.lower()]

        target = self._resolve(path)
        base = target.parent if target.is_file() else target
        cap = max(1, int(limit))
        defs: List[Dict[str, Any]] = []
        for item in exact[:cap]:
            entry = dict(item)
            fpath = base / item["file"]
            if fpath.is_file():
                try:
                    lines = fpath.read_text(encoding="utf-8", errors="replace").splitlines()
                    lno = max(1, int(item["line"]))
                    entry["preview"] = "\n".join(lines[lno - 1 : min(len(lines), lno + 5)])
                except Exception:
                    entry["preview"] = ""
            defs.append(entry)

        return {"ok": True, "symbol": sym_name, "count": len(defs), "definitions": defs}

    def code_references(
        self,
        symbol: str,
        *,
        path: Optional[Union[str, Path]] = None,
        limit: int = 100,
    ) -> Dict[str, Any]:
        sym_name = str(symbol or "").strip()
        if not sym_name:
            return {"ok": False, "error": "Symbol name is required."}

        target = self._resolve(path)
        if not target.exists():
            return {"ok": False, "error": f"Path not found: {target}"}

        pattern = re.compile(rf"\b{re.escape(sym_name)}\b")
        base = target.parent if target.is_file() else target
        cap = max(1, int(limit))
        refs: List[Dict[str, Any]] = []

        for fpath in self._iter_files(target):
            try:
                raw = fpath.read_bytes()
            except OSError:
                continue
            if _is_binary_bytes(raw) or len(raw) > 2 * 1024 * 1024:
                continue
            text = raw.decode("utf-8", errors="replace")
            try:
                rel = fpath.relative_to(base).as_posix()
            except ValueError:
                rel = fpath.name
            for lno, line in enumerate(text.splitlines(), start=1):
                for match in pattern.finditer(line):
                    refs.append(
                        {
                            "file": rel,
                            "line": lno,
                            "column": match.start() + 1,
                            "text": line.strip()[:240],
                        }
                    )
                    if len(refs) >= cap:
                        return {
                            "ok": True,
                            "symbol": sym_name,
                            "root": str(target),
                            "count": len(refs),
                            "truncated": True,
                            "references": refs,
                        }

        return {
            "ok": True,
            "symbol": sym_name,
            "root": str(target),
            "count": len(refs),
            "truncated": False,
            "references": refs,
        }

    def code_search(
        self,
        query: str,
        *,
        path: Optional[Union[str, Path]] = None,
        regex: bool = False,
        case_sensitive: bool = False,
        glob: Optional[str] = None,
        limit: int = 100,
    ) -> Dict[str, Any]:
        q = str(query or "")
        if not q:
            return {"ok": False, "error": "Search query is required."}

        target = self._resolve(path)
        if not target.exists():
            return {"ok": False, "error": f"Path not found: {target}"}

        flags = 0 if case_sensitive else re.IGNORECASE
        try:
            pattern = re.compile(q if regex else re.escape(q), flags)
        except re.error as exc:
            return {"ok": False, "error": f"Invalid regex: {exc}"}

        base = target.parent if target.is_file() else target
        cap = max(1, int(limit))
        matches: List[Dict[str, Any]] = []

        for fpath in self._iter_files(target, glob_pattern=glob):
            try:
                raw = fpath.read_bytes()
            except OSError:
                continue
            if _is_binary_bytes(raw) or len(raw) > 2 * 1024 * 1024:
                continue
            text = raw.decode("utf-8", errors="replace")
            try:
                rel = fpath.relative_to(base).as_posix()
            except ValueError:
                rel = fpath.name
            for lno, line in enumerate(text.splitlines(), start=1):
                m = pattern.search(line)
                if m:
                    matches.append(
                        {
                            "file": rel,
                            "line": lno,
                            "column": m.start() + 1,
                            "match": m.group(0)[:120],
                            "text": line.strip()[:240],
                        }
                    )
                    if len(matches) >= cap:
                        return {
                            "ok": True,
                            "query": q,
                            "root": str(target),
                            "count": len(matches),
                            "truncated": True,
                            "matches": matches,
                        }

        return {
            "ok": True,
            "query": q,
            "root": str(target),
            "count": len(matches),
            "truncated": False,
            "matches": matches,
        }


def _inspect_asar_stdlib(path: Path, max_entries: int = 200) -> Dict[str, Any]:
    """Pure stdlib Electron ``.asar`` header inspector fallback."""
    with path.open("rb") as handle:
        prefix = handle.read(16)
        if len(prefix) < 16:
            return {"ok": False, "error": "File too small to be a valid .asar archive."}
        size_pickle, header_size, header_payload_size, json_str_len = struct.unpack("<IIII", prefix)
        if size_pickle != 4 or json_str_len > 64 * 1024 * 1024 or header_size < json_str_len:
            return {"ok": False, "error": "Invalid .asar pickle header."}
        raw_json = handle.read(json_str_len)
        header = json.loads(raw_json.decode("utf-8", errors="replace"))

    entries: List[Dict[str, Any]] = []
    total_count = 0

    def _walk(node: Dict[str, Any], prefix_path: str = "") -> None:
        nonlocal total_count
        files = node.get("files")
        if not isinstance(files, dict):
            return
        for name in sorted(files):
            child = files[name]
            rel = f"{prefix_path}/{name}" if prefix_path else name
            if isinstance(child, dict) and "files" in child:
                total_count += 1
                if len(entries) < max_entries:
                    entries.append({"name": rel, "is_dir": True, "size": 0})
                _walk(child, rel)
            elif isinstance(child, dict):
                total_count += 1
                if len(entries) < max_entries:
                    entries.append(
                        {
                            "name": rel,
                            "is_dir": False,
                            "size": int(child.get("size", 0) or 0),
                            "offset": str(child.get("offset", "")),
                        }
                    )

    _walk(header if isinstance(header, dict) else {})
    return {
        "ok": True,
        "path": str(path),
        "format": "asar",
        "header_size": header_size,
        "header_payload_size": header_payload_size,
        "total_entries": total_count,
        "truncated": total_count > len(entries),
        "entries": entries,
    }


class ArtifactTools:
    """Archive (ZIP/TAR/ASAR) and tabular CSV/TSV inspection tools."""

    def __init__(self, workspace: Optional[Union[str, Path]] = None) -> None:
        self.workspace = Path(workspace).expanduser().resolve() if workspace else Path.cwd().resolve()

    def _resolve(self, path: Union[str, Path]) -> Path:
        p = Path(path).expanduser()
        if not p.is_absolute():
            p = self.workspace / p
        return p.resolve()

    def artifact_inspect_archive(self, path: Union[str, Path], *, max_entries: int = 200) -> Dict[str, Any]:
        target = self._resolve(path)
        if not target.is_file():
            return {"ok": False, "error": f"Archive file not found: {target}"}

        cap = max(1, int(max_entries))
        suffix = target.suffix.lower()

        if suffix == ".asar":
            try:
                from . import decoupled  # lazy import

                if hasattr(decoupled, "inspect_asar"):
                    res = decoupled.inspect_asar(str(target), list_only=True)
                    if isinstance(res, dict) and res.get("ok"):
                        raw_entries = res.get("entries") or res.get("files") or []
                        return {
                            "ok": True,
                            "path": str(target),
                            "format": "asar",
                            "total_entries": int(res.get("total_files") or res.get("file_count") or len(raw_entries)),
                            "truncated": len(raw_entries) > cap,
                            "entries": list(raw_entries)[:cap],
                        }
            except Exception:
                pass
            return _inspect_asar_stdlib(target, max_entries=cap)

        if zipfile.is_zipfile(target):
            entries: List[Dict[str, Any]] = []
            total_uncompressed = 0
            with zipfile.ZipFile(target, "r") as zf:
                infos = zf.infolist()
                for info in infos:
                    total_uncompressed += info.file_size
                for info in infos[:cap]:
                    entries.append(
                        {
                            "name": info.filename,
                            "size": info.file_size,
                            "compressed_size": info.compress_size,
                            "is_dir": info.is_dir(),
                        }
                    )
            return {
                "ok": True,
                "path": str(target),
                "format": "zip",
                "total_entries": len(infos),
                "total_uncompressed_bytes": total_uncompressed,
                "truncated": len(infos) > cap,
                "entries": entries,
            }

        if tarfile.is_tarfile(target):
            entries = []
            total_size = 0
            with tarfile.open(target, "r:*") as tf:
                members = tf.getmembers()
                for m in members:
                    total_size += m.size
                for m in members[:cap]:
                    entries.append(
                        {
                            "name": m.name,
                            "size": m.size,
                            "is_dir": m.isdir(),
                            "is_file": m.isfile(),
                        }
                    )
            return {
                "ok": True,
                "path": str(target),
                "format": "tar",
                "total_entries": len(members),
                "total_uncompressed_bytes": total_size,
                "truncated": len(members) > cap,
                "entries": entries,
            }

        return {"ok": False, "error": f"Unsupported or unrecognized archive format: {target.name}"}

    def artifact_read_csv(
        self,
        path: Union[str, Path],
        *,
        max_rows: int = 50,
        delimiter: Optional[str] = None,
        encoding: str = "utf-8",
    ) -> Dict[str, Any]:
        target = self._resolve(path)
        if not target.is_file():
            return {"ok": False, "error": f"CSV file not found: {target}"}

        cap = max(1, int(max_rows))
        text = target.read_text(encoding=encoding, errors="replace")
        if not text.strip():
            return {
                "ok": True,
                "path": str(target),
                "delimiter": delimiter or ",",
                "headers": [],
                "total_rows": 0,
                "returned_rows": 0,
                "truncated": False,
                "rows": [],
            }

        delim = delimiter
        if not delim:
            if target.suffix.lower() == ".tsv":
                delim = "\t"
            else:
                sample = text[:4096]
                try:
                    dialect = csv.Sniffer().sniff(sample, delimiters=",\t;|")
                    delim = dialect.delimiter
                except Exception:
                    delim = ","

        reader = csv.reader(io.StringIO(text), delimiter=delim)
        all_rows = list(reader)
        if not all_rows:
            return {
                "ok": True,
                "path": str(target),
                "delimiter": delim,
                "headers": [],
                "total_rows": 0,
                "returned_rows": 0,
                "truncated": False,
                "rows": [],
            }

        headers = [h.strip() for h in all_rows[0]]
        data_rows = all_rows[1:]
        records: List[Dict[str, str]] = []
        for row in data_rows[:cap]:
            rec: Dict[str, str] = {}
            for idx, col in enumerate(headers):
                key = col or f"col_{idx}"
                rec[key] = row[idx] if idx < len(row) else ""
            records.append(rec)

        return {
            "ok": True,
            "path": str(target),
            "delimiter": delim,
            "headers": headers,
            "total_rows": len(data_rows),
            "returned_rows": len(records),
            "truncated": len(data_rows) > cap,
            "rows": records,
        }


TOOL_DEFINITIONS: List[Dict[str, Any]] = [
    {
        "name": "fs_read",
        "description": "Read a UTF-8 text file along with its SHA-256 digest for CAS writes.",
        "inputSchema": {
            "type": "object",
            "properties": {"path": {"type": "string"}},
            "required": ["path"],
        },
    },
    {
        "name": "fs_read_range",
        "description": "Read a 1-indexed line slice of a UTF-8 text file with its full-file SHA-256 digest.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "start_line": {"type": "integer", "default": 1},
                "end_line": {"type": "integer"},
            },
            "required": ["path"],
        },
    },
    {
        "name": "fs_list",
        "description": "List files and directories under a path with optional recursion and glob filter.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "default": "."},
                "recursive": {"type": "boolean", "default": False},
                "glob": {"type": "string"},
                "max_entries": {"type": "integer", "default": 200},
            },
        },
    },
    {
        "name": "fs_stat",
        "description": "Return filesystem stat metadata (type, size, mtime, and optional SHA-256) for a path.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "include_sha256": {"type": "boolean", "default": True},
            },
            "required": ["path"],
        },
    },
    {
        "name": "fs_search",
        "description": "Search filenames by glob pattern and/or file contents across the workspace.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "default": "."},
                "glob": {"type": "string"},
                "query": {"type": "string"},
                "limit": {"type": "integer", "default": 100},
            },
        },
    },
    {
        "name": "fs_write_cas",
        "description": "Atomically write a text file with optional SHA-256 compare-and-swap (CAS) check.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "content": {"type": "string"},
                "expected_sha256": {"type": "string"},
            },
            "required": ["path", "content"],
        },
    },
    {
        "name": "fs_patch",
        "description": "Atomically replace exact text inside a file with optional SHA-256 CAS verification.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "target": {"type": "string"},
                "replacement": {"type": "string"},
                "expected_sha256": {"type": "string"},
                "replace_all": {"type": "boolean", "default": False},
            },
            "required": ["path", "target", "replacement"],
        },
    },
    {
        "name": "exec_command",
        "description": "Execute a shell command synchronously with lossless auto-compression and optional OS elevation.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "command": {"type": "string"},
                "cwd": {"type": "string"},
                "timeout": {"type": "integer", "default": 60},
                "compress_output": {"type": "boolean", "default": True},
                "max_lines": {"type": "integer", "default": 120},
                "label": {"type": "string", "default": ""},
                "elevate": {"type": "boolean", "default": False},
                "shell": {"type": "string", "default": "powershell"},
            },
            "required": ["command"],
        },
    },
    {
        "name": "shell_start",
        "description": "Start a stateful interactive cross-platform subprocess shell session.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "command": {"type": "string"},
                "cwd": {"type": "string"},
                "env": {"type": "object"},
                "session_id": {"type": "string"},
            },
        },
    },
    {
        "name": "shell_send",
        "description": "Send input text to an active stateful shell session.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "session_id": {"type": "string"},
                "data": {"type": "string"},
                "append_newline": {"type": "boolean", "default": True},
                "wait_ms": {"type": "integer", "default": 100},
            },
            "required": ["session_id", "data"],
        },
    },
    {
        "name": "shell_read",
        "description": "Read unread buffered output from a stateful shell session.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "session_id": {"type": "string"},
                "max_chars": {"type": "integer", "default": 32000},
                "wait_ms": {"type": "integer", "default": 200},
                "from_start": {"type": "boolean", "default": False},
            },
            "required": ["session_id"],
        },
    },
    {
        "name": "shell_status",
        "description": "Return status of one stateful shell session or list all active sessions.",
        "inputSchema": {
            "type": "object",
            "properties": {"session_id": {"type": "string"}},
        },
    },
    {
        "name": "shell_stop",
        "description": "Terminate a stateful shell session and release all OS handles.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "session_id": {"type": "string"},
                "force": {"type": "boolean", "default": False},
                "timeout": {"type": "number", "default": 3.0},
            },
            "required": ["session_id"],
        },
    },
    {
        "name": "job_start",
        "description": "Start an asynchronous background job with persistent JSON receipt tracking.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "command": {"type": "string"},
                "cwd": {"type": "string"},
                "env": {"type": "object"},
                "timeout": {"type": "number"},
                "label": {"type": "string", "default": ""},
            },
            "required": ["command"],
        },
    },
    {
        "name": "job_status",
        "description": "Query status of a background job or list recent background jobs.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "job_id": {"type": "string"},
                "limit": {"type": "integer", "default": 50},
            },
        },
    },
    {
        "name": "job_logs",
        "description": "Read tail logs captured from a background job.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "job_id": {"type": "string"},
                "tail_lines": {"type": "integer", "default": 200},
                "max_chars": {"type": "integer", "default": 32000},
            },
            "required": ["job_id"],
        },
    },
    {
        "name": "job_cancel",
        "description": "Cancel a running background job and persist its cancelled receipt.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "job_id": {"type": "string"},
                "force": {"type": "boolean", "default": False},
            },
            "required": ["job_id"],
        },
    },
    {
        "name": "job_receipt",
        "description": "Read the persisted JSON receipt for a background job from disk.",
        "inputSchema": {
            "type": "object",
            "properties": {"job_id": {"type": "string"}},
            "required": ["job_id"],
        },
    },
    {
        "name": "code_symbols",
        "description": "Extract Python AST and structural regex code symbols across files or workspace.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "query": {"type": "string", "default": ""},
                "limit": {"type": "integer", "default": 100},
            },
        },
    },
    {
        "name": "code_definition",
        "description": "Locate definitions of a named code symbol with source preview.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "symbol": {"type": "string"},
                "path": {"type": "string"},
                "limit": {"type": "integer", "default": 20},
            },
            "required": ["symbol"],
        },
    },
    {
        "name": "code_references",
        "description": "Find word-bounded references to a code symbol across the workspace.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "symbol": {"type": "string"},
                "path": {"type": "string"},
                "limit": {"type": "integer", "default": 100},
            },
            "required": ["symbol"],
        },
    },
    {
        "name": "code_search",
        "description": "Search text or regex patterns across source files in the workspace.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "path": {"type": "string"},
                "regex": {"type": "boolean", "default": False},
                "case_sensitive": {"type": "boolean", "default": False},
                "glob": {"type": "string"},
                "limit": {"type": "integer", "default": 100},
            },
            "required": ["query"],
        },
    },
    {
        "name": "artifact_inspect_archive",
        "description": "Inspect contents of ZIP, TAR, or Electron .asar archives without extracting.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "max_entries": {"type": "integer", "default": 200},
            },
            "required": ["path"],
        },
    },
    {
        "name": "artifact_read_csv",
        "description": "Parse and preview tabular CSV/TSV files into structured row records.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "max_rows": {"type": "integer", "default": 50},
                "delimiter": {"type": "string"},
                "encoding": {"type": "string", "default": "utf-8"},
            },
            "required": ["path"],
        },
    },
]


class OmniCommanderServer:
    """24-tool Omni Commander dispatcher supporting stdio JSON-RPC 2.0 MCP and OpenAPI 3.1.0 HTTP."""

    def __init__(
        self,
        workspace: Optional[Union[str, Path]] = None,
        omni_home: Optional[Union[str, Path]] = None,
    ) -> None:
        self.engine = OmniHarnessEngine(workspace=workspace, omni_home=omni_home)
        self.workspace = self.engine.workspace
        self.omni_home = self.engine.omni_home
        self.pty = PtyManager(workspace=self.workspace)
        self.jobs = JobManager(omni_home=self.omni_home, workspace=self.workspace)
        self.code = CodeIntel(workspace=self.workspace)
        self.artifacts = ArtifactTools(workspace=self.workspace)

    def __enter__(self) -> "OmniCommanderServer":
        return self

    def __exit__(self, _exc_type: Any, _exc: Any, _tb: Any) -> None:
        self.close()

    def close(self) -> None:
        self.pty.close_all()
        self.jobs.close_all()

    def _fs_list(
        self,
        path: str = ".",
        *,
        recursive: bool = False,
        glob: Optional[str] = None,
        max_entries: int = 200,
    ) -> Dict[str, Any]:
        target = self.engine._resolve_path(path or ".")
        if not target.exists():
            return {"ok": False, "error": f"Path not found: {target}"}
        if not target.is_dir():
            return {"ok": False, "error": f"Not a directory: {target}"}

        cap = max(1, int(max_entries))
        entries: List[Dict[str, Any]] = []
        truncated = False

        if recursive:
            for dirpath, dirnames, filenames in os.walk(target):
                dirnames[:] = sorted(d for d in dirnames if d not in _SKIP_DIRS)
                for name in sorted(filenames):
                    if glob and not fnmatch.fnmatch(name, glob):
                        continue
                    fpath = Path(dirpath) / name
                    try:
                        st = fpath.stat()
                        size = st.st_size
                    except OSError:
                        size = 0
                    entries.append(
                        {
                            "name": fpath.relative_to(target).as_posix(),
                            "type": "file",
                            "size": size,
                        }
                    )
                    if len(entries) >= cap:
                        truncated = True
                        break
                if truncated:
                    break
        else:
            for child in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
                if glob and not fnmatch.fnmatch(child.name, glob):
                    continue
                try:
                    st = child.stat()
                    size = st.st_size if child.is_file() else 0
                except OSError:
                    size = 0
                entries.append(
                    {
                        "name": child.name,
                        "type": "dir" if child.is_dir() else "file",
                        "size": size,
                    }
                )
                if len(entries) >= cap:
                    truncated = True
                    break

        return {
            "ok": True,
            "path": str(target),
            "count": len(entries),
            "truncated": truncated,
            "entries": entries,
        }

    def _fs_stat(self, path: str, *, include_sha256: bool = True) -> Dict[str, Any]:
        target = self.engine._resolve_path(path)
        if not target.exists():
            return {"ok": True, "path": str(target), "exists": False}
        st = target.stat()
        mtime = _dt.datetime.fromtimestamp(st.st_mtime, tz=_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
        digest: Optional[str] = None
        if include_sha256 and target.is_file() and st.st_size <= 10 * 1024 * 1024:
            try:
                digest = hashlib.sha256(target.read_bytes()).hexdigest()
            except OSError:
                digest = None
        return {
            "ok": True,
            "path": str(target),
            "exists": True,
            "is_file": target.is_file(),
            "is_dir": target.is_dir(),
            "size": st.st_size,
            "mtime": mtime,
            "sha256": digest,
        }

    def _fs_search(
        self,
        *,
        path: str = ".",
        glob: Optional[str] = None,
        query: Optional[str] = None,
        limit: int = 100,
    ) -> Dict[str, Any]:
        if query:
            return self.code.code_search(query, path=path, glob=glob, limit=limit)
        target = self.engine._resolve_path(path or ".")
        if not target.exists():
            return {"ok": False, "error": f"Path not found: {target}"}
        cap = max(1, int(limit))
        files: List[str] = []
        truncated = False
        for dirpath, dirnames, filenames in os.walk(target):
            dirnames[:] = sorted(d for d in dirnames if d not in _SKIP_DIRS)
            for fname in sorted(filenames):
                if glob and not fnmatch.fnmatch(fname, glob):
                    continue
                files.append((Path(dirpath) / fname).relative_to(target).as_posix())
                if len(files) >= cap:
                    truncated = True
                    break
            if truncated:
                break
        return {"ok": True, "root": str(target), "glob": glob or "*", "count": len(files), "truncated": truncated, "files": files}

    def call_tool(self, name: str, arguments: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        args = dict(arguments or {})

        if name == "fs_read":
            return self.engine.read_file(str(args.get("path", "")))
        if name == "fs_read_range":
            return self.engine.read_file(
                str(args.get("path", "")),
                start_line=args.get("start_line", 1),
                end_line=args.get("end_line"),
            )
        if name == "fs_list":
            return self._fs_list(
                str(args.get("path", ".")),
                recursive=bool(args.get("recursive", False)),
                glob=args.get("glob"),
                max_entries=int(args.get("max_entries", 200)),
            )
        if name == "fs_stat":
            return self._fs_stat(
                str(args.get("path", "")),
                include_sha256=bool(args.get("include_sha256", True)),
            )
        if name == "fs_search":
            return self._fs_search(
                path=str(args.get("path", ".")),
                glob=args.get("glob"),
                query=args.get("query"),
                limit=int(args.get("limit", 100)),
            )
        if name == "fs_write_cas":
            return self.engine.write_file(
                str(args.get("path", "")),
                str(args.get("content", "")),
                expected_sha256=args.get("expected_sha256"),
            )
        if name == "fs_patch":
            return self.engine.patch_file(
                str(args.get("path", "")),
                str(args.get("target", "")),
                str(args.get("replacement", "")),
                expected_sha256=args.get("expected_sha256"),
                replace_all=bool(args.get("replace_all", False)),
            )
        if name == "exec_command":
            return self.engine.execute_command_sync(
                str(args.get("command", "")),
                cwd=args.get("cwd"),
                timeout=int(args.get("timeout", 60)),
                compress_output=bool(args.get("compress_output", True)),
                max_lines=int(args.get("max_lines", 120)),
                label=str(args.get("label", "")),
                elevate=bool(args.get("elevate", False)),
                shell=str(args.get("shell", "powershell")),  # nosec B604
            )
        if name == "shell_start":
            return self.pty.shell_start(
                command=args.get("command"),
                cwd=args.get("cwd"),
                env=args.get("env"),
                session_id=args.get("session_id"),
            )
        if name == "shell_send":
            return self.pty.shell_send(
                str(args.get("session_id", "")),
                str(args.get("data", "")),
                append_newline=bool(args.get("append_newline", True)),
                wait_ms=int(args.get("wait_ms", 100)),
            )
        if name == "shell_read":
            return self.pty.shell_read(
                str(args.get("session_id", "")),
                max_chars=int(args.get("max_chars", 32_000)),
                wait_ms=int(args.get("wait_ms", 200)),
                from_start=bool(args.get("from_start", False)),
            )
        if name == "shell_status":
            return self.pty.shell_status(session_id=args.get("session_id"))
        if name == "shell_stop":
            return self.pty.shell_stop(
                str(args.get("session_id", "")),
                force=bool(args.get("force", False)),
                timeout=float(args.get("timeout", 3.0)),
            )
        if name == "job_start":
            return self.jobs.job_start(
                args.get("command", ""),
                cwd=args.get("cwd"),
                env=args.get("env"),
                timeout=args.get("timeout"),
                label=str(args.get("label", "")),
            )
        if name == "job_status":
            return self.jobs.job_status(
                job_id=args.get("job_id"),
                limit=int(args.get("limit", 50)),
            )
        if name == "job_logs":
            return self.jobs.job_logs(
                str(args.get("job_id", "")),
                tail_lines=int(args.get("tail_lines", 200)),
                max_chars=int(args.get("max_chars", 32_000)),
            )
        if name == "job_cancel":
            return self.jobs.job_cancel(
                str(args.get("job_id", "")),
                force=bool(args.get("force", False)),
            )
        if name == "job_receipt":
            return self.jobs.job_receipt(str(args.get("job_id", "")))
        if name == "code_symbols":
            return self.code.code_symbols(
                path=args.get("path"),
                query=str(args.get("query", "")),
                limit=int(args.get("limit", 100)),
            )
        if name == "code_definition":
            return self.code.code_definition(
                str(args.get("symbol", "")),
                path=args.get("path"),
                limit=int(args.get("limit", 20)),
            )
        if name == "code_references":
            return self.code.code_references(
                str(args.get("symbol", "")),
                path=args.get("path"),
                limit=int(args.get("limit", 100)),
            )
        if name == "code_search":
            return self.code.code_search(
                str(args.get("query", "")),
                path=args.get("path"),
                regex=bool(args.get("regex", False)),
                case_sensitive=bool(args.get("case_sensitive", False)),
                glob=args.get("glob"),
                limit=int(args.get("limit", 100)),
            )
        if name == "artifact_inspect_archive":
            return self.artifacts.artifact_inspect_archive(
                str(args.get("path", "")),
                max_entries=int(args.get("max_entries", 200)),
            )
        if name == "artifact_read_csv":
            return self.artifacts.artifact_read_csv(
                str(args.get("path", "")),
                max_rows=int(args.get("max_rows", 50)),
                delimiter=args.get("delimiter"),
                encoding=str(args.get("encoding", "utf-8")),
            )

        return {"ok": False, "error": f"Unknown tool '{name}'"}

    def build_openapi_spec(self, server_url: str = "http://127.0.0.1:8766") -> Dict[str, Any]:
        """Build a valid OpenAPI 3.1.0 schema compatible with ChatGPT Custom GPT Actions."""
        base_url = (server_url or "http://127.0.0.1:8766").rstrip("/")
        paths: Dict[str, Any] = {
            "/health": {
                "get": {
                    "operationId": "healthCheck",
                    "summary": "Check Omni Commander server health and tool count.",
                    "responses": {
                        "200": {
                            "description": "Server healthy",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/ToolResult"}
                                }
                            },
                        }
                    },
                }
            },
            "/tools": {
                "get": {
                    "operationId": "listTools",
                    "summary": "List all 24 Omni Commander tools and their JSON schemas.",
                    "responses": {
                        "200": {
                            "description": "Tool catalog",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/ToolResult"}
                                }
                            },
                        }
                    },
                }
            },
        }
        for tool in TOOL_DEFINITIONS:
            tname = tool["name"]
            paths[f"/call/{tname}"] = {
                "post": {
                    "operationId": tname,
                    "summary": tool["description"],
                    "requestBody": {
                        "required": False,
                        "content": {
                            "application/json": {
                                "schema": tool["inputSchema"],
                            }
                        },
                    },
                    "responses": {
                        "200": {
                            "description": f"Result of {tname}",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/ToolResult"}
                                }
                            },
                        }
                    },
                }
            }

        return {
            "openapi": "3.1.0",
            "info": {
                "title": "Omni Commander API",
                "version": __version__,
                "description": (
                    "Cross-platform 24-tool local developer commander exposing atomic CAS files, "
                    "stateful PTY shell sessions, async jobs, code intelligence, and artifact inspection."
                ),
            },
            "servers": [{"url": base_url}],
            "components": {
                "securitySchemes": {
                    "bearerAuth": {
                        "type": "http",
                        "scheme": "bearer",
                    }
                },
                "schemas": {
                    "ToolResult": {
                        "type": "object",
                        "properties": {
                            "ok": {"type": "boolean"},
                            "error": {"type": "string"},
                        },
                        "additionalProperties": True,
                    }
                },
            },
            "paths": paths,
        }

    def handle_jsonrpc(self, message: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        req_id = message.get("id")
        method = str(message.get("method", ""))
        params = message.get("params") if isinstance(message.get("params"), dict) else {}

        if method.startswith("notifications/") or (req_id is None and method == "initialized"):
            return None

        try:
            if method == "initialize":
                result: Dict[str, Any] = {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "omni-commander", "version": __version__},
                }
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": TOOL_DEFINITIONS}
            elif method == "resources/list":
                result = {"resources": []}
            elif method == "prompts/list":
                result = {"prompts": []}
            elif method == "tools/call":
                p_dict: Dict[str, Any] = params if isinstance(params, dict) else {}
                tname = str(p_dict.get("name", ""))
                _raw_targs = p_dict.get("arguments")
                targs: Dict[str, Any] = _raw_targs if isinstance(_raw_targs, dict) else {}
                payload = self.call_tool(tname, targs)
                result = {
                    "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}],
                    "isError": not bool(payload.get("ok", True)),
                }
            else:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"Method not found: {method}"},
                }
            return {"jsonrpc": "2.0", "id": req_id, "result": result}
        except Exception as exc:
            return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32000, "message": str(exc)}}

    @staticmethod
    def _emit(writer: BinaryIO, payload: Dict[str, Any], use_cl: bool) -> None:
        encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        if use_cl:
            writer.write(f"Content-Length: {len(encoded)}\r\n\r\n".encode("ascii") + encoded)
        else:
            writer.write(encoded + b"\n")
        writer.flush()

    def serve_stdio(
        self,
        in_stream: Optional[BinaryIO] = None,
        out_stream: Optional[BinaryIO] = None,
    ) -> int:
        reader = in_stream or sys.stdin.buffer
        writer = out_stream or sys.stdout.buffer
        try:
            while True:
                line = reader.readline()
                if not line:
                    break
                stripped = line.strip()
                if not stripped:
                    continue
                use_cl = False
                if stripped.lower().startswith(b"content-length:"):
                    use_cl = True
                    length = int(stripped.split(b":", 1)[1].strip())
                    while True:
                        hdr = reader.readline()
                        if not hdr or hdr in (b"\r\n", b"\n"):
                            break
                    raw_body = reader.read(length)
                else:
                    raw_body = stripped
                try:
                    msg = json.loads(raw_body.decode("utf-8", errors="replace"))
                except json.JSONDecodeError:
                    err = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
                    self._emit(writer, err, use_cl)
                    continue
                if not isinstance(msg, dict):
                    continue
                resp = self.handle_jsonrpc(msg)
                if resp is not None:
                    self._emit(writer, resp, use_cl)
            return 0
        finally:
            self.close()

    def create_http_server(
        self,
        host: str = "127.0.0.1",
        port: int = 8766,
        auth_token: Optional[str] = None,
        allow_http_elevation: bool = False,
    ) -> ThreadingHTTPServer:
        return create_http_server(
            self,
            host=host,
            port=port,
            auth_token=auth_token,
            allow_http_elevation=allow_http_elevation,
        )


def create_http_server(
    server: OmniCommanderServer,
    host: str = "127.0.0.1",
    port: int = 8766,
    auth_token: Optional[str] = None,
    allow_http_elevation: bool = False,
) -> ThreadingHTTPServer:
    """Create a stdlib ``ThreadingHTTPServer`` serving ``/health``, ``/openapi.json``, ``/tools``, and ``POST /call/<tool>``."""
    effective_token = (
        auth_token.strip()
        if isinstance(auth_token, str) and auth_token.strip()
        else os.environ.get("OMNI_COMMANDER_TOKEN", "").strip() or None
    )
    known_tools = {t["name"] for t in TOOL_DEFINITIONS}

    class _Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def _send_json(self, code: int, payload: Dict[str, Any]) -> None:
            body = json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _check_auth(self) -> bool:
            if not effective_token:
                return True
            hdr = self.headers.get("Authorization", "").strip()
            if not hdr.lower().startswith("bearer "):
                self._send_json(401, {"ok": False, "error": "Unauthorized: Bearer token required"})
                return False
            supplied = hdr[7:].strip()
            if not hmac.compare_digest(supplied, effective_token):
                self._send_json(401, {"ok": False, "error": "Unauthorized: invalid Bearer token"})
                return False
            return True

        def _server_url(self) -> str:
            host_hdr = self.headers.get("Host", "").strip()
            if host_hdr:
                return f"http://{host_hdr}"
            addr = self.server.server_address
            bound_host = addr[0] if isinstance(addr, tuple) else str(addr)
            bound_port = addr[1] if isinstance(addr, tuple) and len(addr) > 1 else 0
            return f"http://{bound_host}:{bound_port}"

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path == "/health":
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "status": "healthy",
                        "version": __version__,
                        "tool_count": len(TOOL_DEFINITIONS),
                        "workspace": str(server.workspace),
                        "auth_enabled": bool(effective_token),
                    },
                )
            elif parsed.path == "/openapi.json":
                self._send_json(200, server.build_openapi_spec(server_url=self._server_url()))
            elif parsed.path == "/tools":
                if not self._check_auth():
                    return
                self._send_json(200, {"ok": True, "count": len(TOOL_DEFINITIONS), "tools": TOOL_DEFINITIONS})
            else:
                self._send_json(404, {"ok": False, "error": "Not found"})

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            prefix = "/call/"
            if not parsed.path.startswith(prefix):
                self._send_json(404, {"ok": False, "error": "Not found"})
                return
            if not self._check_auth():
                return

            tool_name = parsed.path[len(prefix) :].strip("/")
            if tool_name not in known_tools:
                self._send_json(404, {"ok": False, "error": f"Unknown tool '{tool_name}'"})
                return

            length = int(self.headers.get("Content-Length", "0") or "0")
            raw = self.rfile.read(length) if length > 0 else b"{}"
            try:
                body = json.loads(raw.decode("utf-8", errors="replace")) if raw.strip() else {}
            except json.JSONDecodeError:
                self._send_json(400, {"ok": False, "error": "Invalid JSON request body"})
                return
            if not isinstance(body, dict):
                self._send_json(400, {"ok": False, "error": "Request body must be a JSON object"})
                return

            if tool_name == "exec_command" and bool(body.get("elevate", False)):
                if not (allow_http_elevation and effective_token):
                    self._send_json(
                        403,
                        {
                            "ok": False,
                            "blocked": True,
                            "error": (
                                "Elevated exec_command over HTTP is disabled by default. "
                                "Configure a Bearer auth token and allow_http_elevation=True explicitly."
                            ),
                        },
                    )
                    return

            result = server.call_tool(tool_name, body)
            self._send_json(200, result)

    return ThreadingHTTPServer((host, int(port)), _Handler)


def main(argv: Optional[Sequence[str]] = None) -> int:
    configure_utf8_stdio()
    parser = argparse.ArgumentParser(
        prog="omni-commander",
        description="Omni Commander 24-tool MCP stdio and OpenAPI 3.1.0 HTTP server.",
    )
    parser.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--workspace", default=None)
    parser.add_argument("--omni-home", default=None, dest="omni_home")
    parser.add_argument("--token", default=None, help="Optional Bearer token for HTTP endpoints (or set OMNI_COMMANDER_TOKEN)")
    parser.add_argument("--list-tools", action="store_true", dest="list_tools", help="List all 24 tools and exit")
    parser.add_argument("--openapi", action="store_true", help="Print OpenAPI 3.1.0 JSON schema and exit")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Emit machine-readable JSON output")
    args = parser.parse_args(argv)

    server = OmniCommanderServer(workspace=args.workspace, omni_home=args.omni_home)

    if args.list_tools:
        try:
            if args.as_json:
                print(json.dumps({"ok": True, "count": len(TOOL_DEFINITIONS), "tools": TOOL_DEFINITIONS}, indent=2))
            else:
                print(f"Omni Commander tools ({len(TOOL_DEFINITIONS)}):")
                for tool in TOOL_DEFINITIONS:
                    print(f"  - {tool['name']}: {tool['description']}")
            return 0
        finally:
            server.close()

    if args.openapi:
        try:
            spec = server.build_openapi_spec(server_url=f"http://{args.host}:{args.port}")
            print(json.dumps(spec, indent=2, ensure_ascii=False))
            return 0
        finally:
            server.close()

    if args.transport == "stdio":
        return server.serve_stdio()

    httpd = create_http_server(server, host=args.host, port=args.port, auth_token=args.token)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
        server.close()
    return 0


__all__ = [
    "PROTOCOL_VERSION",
    "TOOL_DEFINITIONS",
    "PtyManager",
    "JobManager",
    "CodeIntel",
    "ArtifactTools",
    "OmniCommanderServer",
    "create_http_server",
    "main",
]

if __name__ == "__main__":
    raise SystemExit(main())
