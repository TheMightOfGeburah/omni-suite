"""Portable Omni Harness Engine: lossless command compression, atomic CAS file edits,
AST/structural symbol search, persistent Markdown+JSONL memory, TODOs, skills, and local
harness detection.
"""

from __future__ import annotations

import ast
import datetime as _dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Union

from . import get_omni_home, token_reducer, token_telemetry

_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv", ".pytest_cache", ".mypy_cache", "dist", "build"}
_SYMBOL_REGEX = re.compile(
    r"^\s*(?:export\s+)?(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?"
    r"(?:function|class|interface|type|enum|fn|struct|trait|impl|func)\s+([A-Za-z_][A-Za-z0-9_]*)"
)


def _utc_now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()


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


def detect_local_harnesses() -> Dict[str, Any]:
    """Detect available AI coding harnesses and core developer runtimes cross-platform via ``shutil.which``."""
    ai_clis = ("claude", "codex", "gemini", "agy", "opencode", "hermes", "cursor", "aider")
    dev_tools = ("python", "python3", "uv", "node", "bun", "pnpm", "npm", "git", "gh", "rg", "fd", "jq", "fzf", "sqlite3")

    harnesses = {name: {"available": bool(shutil.which(name)), "path": shutil.which(name) or ""} for name in ai_clis}
    runtimes = {name: {"available": bool(shutil.which(name)), "path": shutil.which(name) or ""} for name in dev_tools}
    return {
        "ok": True,
        "harnesses": harnesses,
        "runtimes": runtimes,
        "available_harnesses": sorted(k for k, v in harnesses.items() if v["available"]),
        "available_runtimes": sorted(k for k, v in runtimes.items() if v["available"]),
    }


class OmniHarnessEngine:
    """Core cross-platform agent harness operations with CAS safety and persistent state."""

    def __init__(
        self,
        workspace: Optional[Union[str, Path]] = None,
        omni_home: Optional[Union[str, Path]] = None,
    ) -> None:
        self.workspace = Path(workspace).expanduser().resolve() if workspace else Path.cwd().resolve()
        self.omni_home = Path(omni_home).expanduser().resolve() if omni_home else get_omni_home().resolve()
        self.memory_dir = self.omni_home / "memory"
        self.skills_dir = self.omni_home / "skills"
        self.todos_path = self.omni_home / "state" / "todos.json"

    def _resolve_path(self, path: Union[str, Path]) -> Path:
        p = Path(path).expanduser()
        if not p.is_absolute():
            p = self.workspace / p
        return p.resolve()

    def execute_command_sync(
        self,
        command: Union[str, Sequence[str]],
        *,
        cwd: Optional[Union[str, Path]] = None,
        timeout: int = 60,
        compress_output: bool = True,
        max_lines: int = 120,
        label: str = "",
        elevate: bool = False,
        shell: str = "powershell",
    ) -> Dict[str, Any]:
        """Run a command synchronously with lossless auto-compression and optional OS elevation."""
        work_dir = self._resolve_path(cwd) if cwd else self.workspace
        if elevate:
            from . import permissions

            elev_res = permissions.run_elevated(
                command,
                shell=shell,  # nosec B604
                cwd=work_dir,
                timeout=float(timeout),
                omni_home=self.omni_home,
            )
            if not elev_res.get("ok") and "stdout" not in elev_res:
                return {
                    "ok": False,
                    "exit_code": int(elev_res.get("exit_code") or 1),
                    "stdout": "",
                    "stderr": str(elev_res.get("error") or "Elevated execution failed."),
                    "compressed": False,
                    "raw_log_path": "",
                    "elevated": bool(elev_res.get("elevated", False)),
                    "elevation_details": elev_res,
                }
            stdout_raw = str(elev_res.get("stdout") or "")
            stderr_raw = str(elev_res.get("stderr") or "")
            returncode = int(elev_res.get("exit_code") or 0)
            extra_meta: Dict[str, Any] = {
                "elevated": bool(elev_res.get("elevated", True)),
                "elevation_method": elev_res.get("elevation_method"),
            }
        else:
            is_shell = isinstance(command, str)
            try:
                proc = subprocess.run(
                    command,
                    shell=is_shell,  # nosec B602
                    cwd=str(work_dir),
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=max(1, int(timeout)),
                )
            except subprocess.TimeoutExpired as exc:
                return {
                    "ok": False,
                    "exit_code": 124,
                    "stdout": (exc.stdout or "") if isinstance(exc.stdout, str) else "",
                    "stderr": f"Command timed out after {timeout}s",
                    "compressed": False,
                    "raw_log_path": "",
                }
            except FileNotFoundError as exc:
                return {
                    "ok": False,
                    "exit_code": 127,
                    "stdout": "",
                    "stderr": str(exc),
                    "compressed": False,
                    "raw_log_path": "",
                }
            stdout_raw = proc.stdout or ""
            stderr_raw = proc.stderr or ""
            returncode = int(proc.returncode)
            extra_meta = {}

        has_ansi = bool(_ANSI_RE.search(stdout_raw) or _ANSI_RE.search(stderr_raw))
        stderr_cap = max(40, int(max_lines) // 2)
        is_short_clean = (
            len(stdout_raw.splitlines()) <= int(max_lines)
            and len(stdout_raw) <= 8192
            and len(stderr_raw.splitlines()) <= stderr_cap
            and len(stderr_raw) <= 8192
            and not has_ansi
        )

        if (not compress_output) or is_short_clean:
            return {
                "ok": returncode == 0,
                "exit_code": returncode,
                "stdout": stdout_raw,
                "stderr": stderr_raw,
                "compressed": False,
                "raw_log_path": "",
                "savings_pct": 0.0,
                **extra_meta,
            }

        cmd_label = label or (command if isinstance(command, str) else " ".join(command))[:40]
        raw_bundle = stdout_raw if not stderr_raw else f"{stdout_raw}\n--- STDERR ---\n{stderr_raw}"
        raw_log_path = token_telemetry.save_raw_log(raw_bundle, label=cmd_label)

        out_res = token_reducer.compress_cli_output(
            stdout_raw,
            max_lines=max_lines,
            raw_log_path=raw_log_path,
            record=True,
            caller="omni_harness",
            label=cmd_label,
        )
        err_out = stderr_raw
        if stderr_raw and (len(stderr_raw.splitlines()) > stderr_cap or bool(_ANSI_RE.search(stderr_raw))):
            err_res = token_reducer.compress_cli_output(
                stderr_raw,
                max_lines=stderr_cap,
                raw_log_path=raw_log_path,
                record=True,
                caller="omni_harness_stderr",
                label=cmd_label,
            )
            err_out = err_res["compressed"]

        return {
            "ok": returncode == 0,
            "exit_code": returncode,
            "stdout": out_res["compressed"],
            "stderr": err_out,
            "compressed": True,
            "raw_log_path": raw_log_path,
            "raw_tokens": out_res["raw_tokens"],
            "compressed_tokens": out_res["compressed_tokens"],
            "savings_pct": out_res["savings_pct"],
            **extra_meta,
        }

    def read_file(
        self,
        path: Union[str, Path],
        *,
        start_line: Optional[int] = None,
        end_line: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Read a UTF-8 text file along with its full-file SHA-256 digest for CAS writes."""
        target = self._resolve_path(path)
        if not target.is_file():
            return {"ok": False, "error": f"File not found: {target}"}
        full_text = target.read_text(encoding="utf-8", errors="replace")
        digest = _sha256_text(full_text)
        lines = full_text.splitlines(keepends=True)
        total_lines = len(lines)

        if start_line is not None or end_line is not None:
            s = max(1, int(start_line or 1))
            e = min(total_lines, int(end_line or total_lines))
            slice_text = "".join(lines[s - 1 : e])
        else:
            slice_text = full_text

        return {
            "ok": True,
            "path": str(target),
            "sha256": digest,
            "total_lines": total_lines,
            "content": slice_text,
        }

    def write_file(
        self,
        path: Union[str, Path],
        content: str,
        *,
        expected_sha256: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Atomically write a file with optional SHA-256 compare-and-swap (CAS) protection."""
        if not str(path).strip():
            return {"ok": False, "error": "path is required and cannot be empty"}
        target = self._resolve_path(path)
        if target.is_dir():
            return {"ok": False, "error": f"Path is a directory, not a file: {target}"}
        if expected_sha256 is not None:
            if target.is_file():
                current_sha = _sha256_text(target.read_text(encoding="utf-8", errors="replace"))
            else:
                current_sha = ""
            if current_sha != expected_sha256:
                return {
                    "ok": False,
                    "error": "CAS conflict: file SHA-256 does not match expected_sha256",
                    "path": str(target),
                    "expected_sha256": expected_sha256,
                    "actual_sha256": current_sha,
                }

        _atomic_write_text(target, content)
        return {
            "ok": True,
            "path": str(target),
            "sha256": _sha256_text(content),
            "bytes_written": len(content.encode("utf-8")),
        }

    def patch_file(
        self,
        path: Union[str, Path],
        target: str,
        replacement: str,
        *,
        expected_sha256: Optional[str] = None,
        replace_all: bool = False,
    ) -> Dict[str, Any]:
        """Atomically patch exact text in a file with optional SHA-256 CAS verification."""
        file_path = self._resolve_path(path)
        if not file_path.is_file():
            return {"ok": False, "error": f"File not found: {file_path}"}
        original = file_path.read_text(encoding="utf-8", errors="replace")
        old_sha = _sha256_text(original)
        if expected_sha256 is not None and old_sha != expected_sha256:
            return {
                "ok": False,
                "error": "CAS conflict: file SHA-256 does not match expected_sha256",
                "path": str(file_path),
                "expected_sha256": expected_sha256,
                "actual_sha256": old_sha,
            }

        count = original.count(target)
        if count == 0:
            return {"ok": False, "error": "Target text not found in file", "path": str(file_path)}
        if count > 1 and not replace_all:
            return {
                "ok": False,
                "error": f"Target text matched {count} times; pass replace_all=True or widen target",
                "path": str(file_path),
            }

        updated = original.replace(target, replacement) if replace_all else original.replace(target, replacement, 1)
        _atomic_write_text(file_path, updated)
        return {
            "ok": True,
            "path": str(file_path),
            "replacements": count if replace_all else 1,
            "old_sha256": old_sha,
            "sha256": _sha256_text(updated),
        }

    def search_symbols(
        self,
        query: str = "",
        *,
        root: Optional[Union[str, Path]] = None,
        limit: int = 50,
    ) -> Dict[str, Any]:
        """Search Python AST and generic structural symbols across the workspace."""
        base = self._resolve_path(root) if root else self.workspace
        q = (query or "").strip().lower()
        results: List[Dict[str, Any]] = []
        cap = max(1, int(limit))

        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = sorted(d for d in dirnames if d not in _SKIP_DIRS)
            for fname in sorted(filenames):
                fpath = Path(dirpath) / fname
                ext = fpath.suffix.lower()
                if ext == ".py":
                    try:
                        source = fpath.read_text(encoding="utf-8", errors="replace")
                        tree = ast.parse(source)
                    except Exception:
                        continue
                    for node in ast.walk(tree):
                        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                            sname = node.name
                            if q and q not in sname.lower():
                                continue
                            kind = "class" if isinstance(node, ast.ClassDef) else "function"
                            results.append(
                                {
                                    "name": sname,
                                    "kind": kind,
                                    "file": str(fpath.relative_to(base)),
                                    "line": getattr(node, "lineno", 1),
                                }
                            )
                            if len(results) >= cap:
                                return {"ok": True, "root": str(base), "query": query, "results": results}
                elif ext in (".ts", ".tsx", ".js", ".jsx", ".rs", ".go"):
                    try:
                        lines = fpath.read_text(encoding="utf-8", errors="replace").splitlines()
                    except Exception:
                        continue
                    for idx, line in enumerate(lines, start=1):
                        m = _SYMBOL_REGEX.match(line)
                        if not m:
                            continue
                        sname = m.group(1)
                        if q and q not in sname.lower():
                            continue
                        results.append(
                            {
                                "name": sname,
                                "kind": "symbol",
                                "file": str(fpath.relative_to(base)),
                                "line": idx,
                            }
                        )
                        if len(results) >= cap:
                            return {"ok": True, "root": str(base), "query": query, "results": results}

        return {"ok": True, "root": str(base), "query": query, "results": results}

    def memory_remember(
        self,
        key: str,
        content: str,
        *,
        tags: Optional[Sequence[str]] = None,
        source: str = "agent",
    ) -> Dict[str, Any]:
        """Persist a durable memory entry to ``$OMNI_HOME/memory/memory.jsonl`` and ``MEMORY.md``."""
        self.memory_dir.mkdir(parents=True, exist_ok=True)
        entry = {
            "id": uuid.uuid4().hex[:12],
            "ts": _utc_now_iso(),
            "key": str(key).strip() or "note",
            "content": str(content).strip(),
            "tags": [str(t).strip() for t in (tags or ()) if str(t).strip()],
            "source": str(source or "agent"),
        }
        jsonl_path = self.memory_dir / "memory.jsonl"
        with jsonl_path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")

        md_path = self.memory_dir / "MEMORY.md"
        tag_str = f" [{', '.join(entry['tags'])}]" if entry["tags"] else ""
        md_line = f"- **{entry['key']}** ({entry['ts']}){tag_str}: {entry['content']}\n"
        if not md_path.exists():
            _atomic_write_text(md_path, "# Omni Suite Persistent Memory\n\n" + md_line)
        else:
            with md_path.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write(md_line)

        return {"ok": True, "entry": entry, "jsonl_path": str(jsonl_path), "markdown_path": str(md_path)}

    def memory_recall(
        self,
        query: str = "",
        *,
        tags: Optional[Sequence[str]] = None,
        limit: int = 20,
    ) -> Dict[str, Any]:
        """Search persisted memories by keyword and/or tag."""
        jsonl_path = self.memory_dir / "memory.jsonl"
        if not jsonl_path.is_file():
            return {"ok": True, "query": query, "count": 0, "entries": []}

        q_tokens = [t for t in re.split(r"\s+", (query or "").strip().lower()) if t]
        req_tags = {str(t).strip().lower() for t in (tags or ()) if str(t).strip()}
        matches: List[Dict[str, Any]] = []

        for line in jsonl_path.read_text(encoding="utf-8", errors="replace").splitlines():
            if not line.strip():
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            entry_tags = {str(t).lower() for t in entry.get("tags", [])}
            if req_tags and not req_tags.issubset(entry_tags):
                continue
            haystack = f"{entry.get('key', '')} {entry.get('content', '')} {' '.join(entry_tags)}".lower()
            if q_tokens and not all(tok in haystack for tok in q_tokens):
                continue
            matches.append(entry)

        matches.reverse()  # newest first
        cap = max(1, int(limit))
        return {"ok": True, "query": query, "count": len(matches), "entries": matches[:cap]}

    def todo_write(
        self,
        todos: Optional[List[Dict[str, Any]]] = None,
        *,
        action: str = "replace",
    ) -> Dict[str, Any]:
        """Read or atomically update persistent TODO items under ``$OMNI_HOME/state/todos.json``."""
        act = (action or "replace").strip().lower()
        existing: List[Dict[str, Any]] = []
        if self.todos_path.is_file():
            try:
                loaded = json.loads(self.todos_path.read_text(encoding="utf-8", errors="replace"))
                if isinstance(loaded, dict) and isinstance(loaded.get("todos"), list):
                    existing = loaded["todos"]
            except Exception:
                existing = []

        if act == "list" or (todos is None and act != "clear"):
            return {"ok": True, "path": str(self.todos_path), "todos": existing, "count": len(existing)}

        if act == "clear":
            new_todos: List[Dict[str, Any]] = []
        elif act == "append":
            new_todos = list(existing) + list(todos or [])
        else:
            new_todos = list(todos or [])

        normalized: List[Dict[str, Any]] = []
        for idx, item in enumerate(new_todos, start=1):
            if not isinstance(item, dict):
                continue
            normalized.append(
                {
                    "id": str(item.get("id") or f"todo-{idx}"),
                    "title": str(item.get("title") or item.get("content") or "").strip(),
                    "status": str(item.get("status") or "pending").strip().lower(),
                }
            )

        payload = {"updated_at": _utc_now_iso(), "todos": normalized}
        _atomic_write_text(self.todos_path, json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
        return {"ok": True, "path": str(self.todos_path), "todos": normalized, "count": len(normalized)}

    def skill_search(self, query: str = "", *, limit: int = 20) -> Dict[str, Any]:
        """Search on-demand Markdown skills under ``$OMNI_HOME/skills/``."""
        if not self.skills_dir.is_dir():
            return {"ok": True, "skills_dir": str(self.skills_dir), "count": 0, "skills": []}

        tokens = [t for t in re.split(r"\s+", (query or "").strip().lower()) if t]
        found: List[Dict[str, Any]] = []
        for path in sorted(self.skills_dir.rglob("*.md")):
            rel = path.relative_to(self.skills_dir)
            skill_name = path.parent.name if path.name.upper() == "SKILL.MD" else path.stem
            preview = path.read_text(encoding="utf-8", errors="replace")[:500]
            haystack = f"{skill_name} {rel} {preview}".lower()
            if tokens and not all(tok in haystack for tok in tokens):
                continue
            first_line = next((ln.strip("# ").strip() for ln in preview.splitlines() if ln.strip()), skill_name)
            found.append({"name": skill_name, "path": str(path), "summary": first_line[:160]})

        cap = max(1, int(limit))
        return {"ok": True, "skills_dir": str(self.skills_dir), "count": len(found), "skills": found[:cap]}

    def skill_read(self, name: str) -> Dict[str, Any]:
        """Read a skill Markdown document by name from ``$OMNI_HOME/skills/``."""
        target_name = str(name or "").strip()
        if not target_name:
            return {"ok": False, "error": "Skill name is required"}
        candidates = [
            self.skills_dir / target_name / "SKILL.md",
            self.skills_dir / f"{target_name}.md",
            self.skills_dir / target_name,
        ]
        for cand in candidates:
            if cand.is_file():
                return {
                    "ok": True,
                    "name": target_name,
                    "path": str(cand),
                    "content": cand.read_text(encoding="utf-8", errors="replace"),
                }
        return {"ok": False, "error": f"Skill '{target_name}' not found under {self.skills_dir}"}


__all__ = ["OmniHarnessEngine", "detect_local_harnesses"]
