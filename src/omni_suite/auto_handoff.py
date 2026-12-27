"""Universal Omni Auto-Handoff Engine (Antigravity + Multi-Surface Continuation).

Pure Python >=3.10 standard library implementation providing zero-copy-paste
context continuation when a conversation crosses its configured token ceiling:
- Bounded <=64 KB tail extraction of live transcript context (tokens, model,
  recent goal, active file hints) with strict secret & home-path redaction.
- Native Antigravity ``ConversationService/CreateConversation`` HTTP+JSON
  continuation (preserving ``projectId``, tags, model policy, and optional
  parent archival) emitting clickable ``conversation://<new-id>`` links.
- Multi-surface continuation backends for Claude Code, Codex, Gemini CLI,
  OpenCode, and Cursor supporting ``auto_spawn``, ``spawn_terminal``,
  ``clipboard_and_file``, ``file_only``, ``warn_only``, and ``off``.
- Anti-loop defense-in-depth: atomic per-conversation idempotency locks,
  global spawn cooldowns, and ``max_chain_depth`` enforcement.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from . import config as omni_config
from . import get_omni_home, handoff

_DEPTH_TAG_RE = re.compile(r"omni-handoff-depth:(\d+)")
_DEPTH_TEXT_RE = re.compile(r"\bomni-handoff-depth[:=](\d+)\b")
_SAFE_ID_RE = re.compile(r"[^A-Za-z0-9._-]+")
_FILE_HINT_RE = re.compile(r"(?:[A-Za-z0-9_.-]+/)+[A-Za-z0-9_.-]+\.[A-Za-z0-9]{1,8}")


def _utc_now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _safe_conv_key(conversation_id: str) -> str:
    cleaned = _SAFE_ID_RE.sub("_", str(conversation_id or "default").strip())
    return cleaned[:96] or "default"


def _atomic_write_json(path: Path, data: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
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


def _state_dir(omni_home: Optional[Union[str, Path]] = None) -> Path:
    base = Path(omni_home).expanduser() if omni_home is not None else get_omni_home()
    return base / "state" / "handoffs"


def _locks_dir(omni_home: Optional[Union[str, Path]] = None) -> Path:
    return _state_dir(omni_home) / "locks"


def _ledger_path(omni_home: Optional[Union[str, Path]] = None) -> Path:
    return _state_dir(omni_home) / "ledger.json"


def _load_ledger(omni_home: Optional[Union[str, Path]] = None) -> Dict[str, Any]:
    path = _ledger_path(omni_home)
    default_ledger: Dict[str, Any] = {
        "schema_version": 1,
        "last_spawn_epoch": 0.0,
        "children": {},
        "history": [],
    }
    if not path.is_file():
        return default_ledger
    try:
        loaded = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        if isinstance(loaded, dict):
            default_ledger.update(loaded)
            if not isinstance(default_ledger.get("children"), dict):
                default_ledger["children"] = {}
            if not isinstance(default_ledger.get("history"), list):
                default_ledger["history"] = []
    except Exception:
        pass
    return default_ledger


def _save_ledger(ledger: Dict[str, Any], omni_home: Optional[Union[str, Path]] = None) -> None:
    history = ledger.get("history")
    if isinstance(history, list) and len(history) > 200:
        ledger["history"] = history[-200:]
    _atomic_write_json(_ledger_path(omni_home), ledger)


def _extract_tokens_from_record(obj: Dict[str, Any]) -> int:
    def _to_int(val: Any) -> int:
        try:
            return max(0, int(val))
        except Exception:
            return 0

    inp = _to_int(obj.get("input_tokens"))
    cache_read = _to_int(obj.get("cache_read_tokens") or obj.get("cache_read_input_tokens"))
    if inp > 0 or cache_read > 0:
        return inp + cache_read
    for k in ("prompt_tokens", "context_tokens", "active_tokens"):
        v = _to_int(obj.get(k))
        if v > 0:
            return v
    usage = obj.get("usage")
    if isinstance(usage, dict):
        u_inp = _to_int(usage.get("input_tokens"))
        u_cache = _to_int(usage.get("cache_read_tokens") or usage.get("cache_read_input_tokens"))
        if u_inp > 0 or u_cache > 0:
            return u_inp + u_cache
        for k in ("prompt_tokens", "total_tokens"):
            v = _to_int(usage.get(k))
            if v > 0:
                return v
    return 0


def extract_transcript_context(
    transcript_path: Optional[Union[str, Path]],
    *,
    max_bytes: int = 65_536,
    redact: bool = True,
) -> Dict[str, Any]:
    """Bounded <=64 KB tail scan extracting tokens, model, recent goal, files, and depth hint."""
    result: Dict[str, Any] = {
        "exists": False,
        "active_tokens": 0,
        "model": None,
        "last_user_request": "",
        "recent_files": [],
        "chain_depth_hint": 0,
        "lines_parsed": 0,
    }
    if not transcript_path:
        return result
    path = Path(transcript_path).expanduser()
    if not path.is_file():
        return result

    result["exists"] = True
    cap = max(4_096, min(int(max_bytes), 262_144))
    try:
        size = path.stat().st_size
        with path.open("rb") as fh:
            if size > cap:
                fh.seek(size - cap)
            raw = fh.read(cap)
    except OSError:
        return result

    text = raw.decode("utf-8", errors="replace")
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]

    latest_tokens = 0
    latest_model: Optional[str] = None
    last_user = ""
    recent_files: List[str] = []
    depth_hint = 0
    parsed = 0

    for ln in lines:
        m_depth = _DEPTH_TEXT_RE.search(ln)
        if m_depth:
            try:
                depth_hint = max(depth_hint, int(m_depth.group(1)))
            except ValueError:
                pass
        if not ln.startswith("{"):
            continue
        try:
            obj = json.loads(ln)
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict):
            continue
        parsed += 1

        tok = _extract_tokens_from_record(obj)
        if tok > 0:
            latest_tokens = tok
            mod = str(obj.get("model") or "").strip()
            if mod:
                latest_model = mod

        src = str(obj.get("source") or obj.get("role") or "").upper()
        typ = str(obj.get("type") or "").upper()
        content = obj.get("content")
        if isinstance(content, str) and content.strip():
            if "USER" in src or typ == "USER_INPUT":
                cleaned = re.sub(r"</?(?:USER_REQUEST|ADDITIONAL_METADATA)>", " ", content)
                cleaned = " ".join(cleaned.split())
                if cleaned:
                    last_user = cleaned[:400]
            for fh_match in _FILE_HINT_RE.findall(content):
                if fh_match not in recent_files and len(recent_files) < 6:
                    recent_files.append(fh_match)

        tool_calls = obj.get("tool_calls")
        if isinstance(tool_calls, list):
            for tc in tool_calls:
                if not isinstance(tc, dict):
                    continue
                targs = tc.get("args")
                if isinstance(targs, dict):
                    for pk in ("Path", "path", "TargetFile", "file_path"):
                        pv = targs.get(pk)
                        if isinstance(pv, str) and pv.strip():
                            p_norm = pv.strip().replace("\\", "/")
                            short = "/".join(p_norm.split("/")[-3:])
                            if short not in recent_files and len(recent_files) < 6:
                                recent_files.append(short)

    if redact and last_user:
        last_user = handoff.redact_sensitive_text(last_user)
    if redact and recent_files:
        recent_files = [handoff.redact_sensitive_text(f) for f in recent_files]

    # Backwards chunk-stepping fallback when a single oversized JSONL line (>max_bytes) hides token usage
    if latest_tokens == 0 and path.stat().st_size > cap:
        try:
            from . import rescue as _rescue

            back = _rescue.scan_transcript_backwards_for_usage(path, initial_chunk_bytes=cap)
            if int(back.get("active_tokens", 0)) > 0:
                latest_tokens = int(back["active_tokens"])
                if not latest_model and back.get("model"):
                    latest_model = str(back["model"])
        except Exception:
            pass

    result["active_tokens"] = latest_tokens
    result["model"] = latest_model
    result["last_user_request"] = last_user
    result["recent_files"] = recent_files
    result["chain_depth_hint"] = depth_hint
    result["lines_parsed"] = parsed
    return result


def _validate_loopback_address(ls_address: str) -> str:
    raw = str(ls_address or "").strip()
    if not raw:
        raise ValueError("ANTIGRAVITY_LS_ADDRESS is not set.")
    url = raw if raw.startswith(("http://", "https://")) else f"http://{raw}"
    parsed = urllib.parse.urlparse(url)
    host = (parsed.hostname or "").lower()
    allow_remote = os.environ.get("OMNI_ALLOW_REMOTE_LS", "").strip().lower() in ("1", "true", "yes")
    if not allow_remote and host not in ("localhost", "127.0.0.1", "::1"):
        raise ValueError(f"Refusing non-loopback ConversationService host '{host}' (set OMNI_ALLOW_REMOTE_LS=1 to override).")
    return url.rstrip("/")


def call_antigravity_service(
    method: str,
    body: Dict[str, Any],
    *,
    ls_address: Optional[str] = None,
    csrf_token: Optional[str] = None,
    timeout_sec: float = 8.0,
) -> Dict[str, Any]:
    """Call a local Antigravity ``ConversationService`` Connect HTTP+JSON RPC."""
    addr = ls_address if ls_address is not None else os.environ.get("ANTIGRAVITY_LS_ADDRESS", "")
    token = csrf_token if csrf_token is not None else os.environ.get("ANTIGRAVITY_CSRF_TOKEN", "")
    base_url = _validate_loopback_address(addr)
    if not str(token).strip():
        raise ValueError("ANTIGRAVITY_CSRF_TOKEN is not set.")

    endpoint = f"{base_url}/product.v1.ConversationService/{method}"
    payload_bytes = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        endpoint,
        data=payload_bytes,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Connect-Protocol-Version": "1",
            "x-antigravity-csrf-token": str(token).strip(),
        },
    )
    if not endpoint.startswith(("http://", "https://")):
        raise ValueError(f"Unsupported endpoint scheme: {endpoint}")
    try:
        with urllib.request.urlopen(req, timeout=float(timeout_sec)) as resp:  # nosec B310 - scheme validated as http/https above
            raw = resp.read().decode("utf-8", errors="replace")
            parsed = json.loads(raw) if raw.strip() else {}
            if not isinstance(parsed, dict):
                return {"ok": True, "raw": parsed}
            return {"ok": True, **parsed}
    except urllib.error.HTTPError as exc:
        err_body = ""
        try:
            err_body = exc.read().decode("utf-8", errors="replace")[:400]
        except Exception:
            pass
        raise RuntimeError(f"ConversationService/{method} HTTP {exc.code}: {err_body or exc.reason}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"ConversationService/{method} connection failed: {exc.reason}") from exc


def get_antigravity_conversation(
    conversation_id: str,
    *,
    ls_address: Optional[str] = None,
    csrf_token: Optional[str] = None,
    timeout_sec: float = 5.0,
) -> Optional[Dict[str, Any]]:
    """Fetch conversation metadata/annotations via GetConversation (returns None on error)."""
    if not conversation_id:
        return None
    try:
        res = call_antigravity_service(
            "GetConversation",
            {"conversationId": conversation_id},
            ls_address=ls_address,
            csrf_token=csrf_token,
            timeout_sec=timeout_sec,
        )
        return res
    except Exception:
        return None


def _resolve_antigravity_model(
    model_policy: str,
    custom_model: str,
    transcript_model: Optional[str],
) -> str:
    policy = str(model_policy or "inherit").strip().lower()
    if policy in ("flash", "flash_lite", "pro"):
        return policy
    if policy == "custom" and str(custom_model or "").strip():
        return str(custom_model).strip()
    if policy == "inherit" and transcript_model and str(transcript_model).strip():
        return str(transcript_model).strip()
    return "flash"


def create_antigravity_conversation(
    *,
    prompt_text: str,
    title: Optional[str] = None,
    project_id: Optional[str] = None,
    model: str = "flash",
    tags: Optional[Sequence[str]] = None,
    ls_address: Optional[str] = None,
    csrf_token: Optional[str] = None,
    timeout_sec: float = 8.0,
) -> Dict[str, Any]:
    """Create and launch a new Antigravity conversation with an initial prompt."""
    body: Dict[str, Any] = {
        "model": model or "flash",
        "prompt": [{"text": prompt_text}],
    }
    if project_id and str(project_id).strip():
        body["projectId"] = str(project_id).strip()
    if title and str(title).strip():
        body["title"] = str(title).strip()[:120]
    if tags:
        clean_tags = [str(t).strip() for t in tags if str(t).strip()]
        if clean_tags:
            body["tags"] = clean_tags

    res = call_antigravity_service(
        "CreateConversation",
        body,
        ls_address=ls_address,
        csrf_token=csrf_token,
        timeout_sec=timeout_sec,
    )
    raw_conv = res.get("conversation")
    conv: Dict[str, Any] = raw_conv if isinstance(raw_conv, dict) else res
    new_id = str(conv.get("id") or res.get("id") or "").strip()
    if not new_id:
        raise RuntimeError("ConversationService/CreateConversation response did not include a conversation id.")
    raw_state = conv.get("state")
    state: Dict[str, Any] = raw_state if isinstance(raw_state, dict) else {}
    raw_meta = conv.get("metadata")
    meta_dict: Dict[str, Any] = raw_meta if isinstance(raw_meta, dict) else {}
    return {
        "ok": True,
        "conversation_id": new_id,
        "conversation_link": f"conversation://{new_id}",
        "title": title or state.get("summary") or "",
        "run_state": state.get("runState") or "RUN_STATE_RUNNING",
        "project_id": meta_dict.get("projectId") if meta_dict else project_id,
        "raw": conv,
    }


def archive_antigravity_conversation(
    conversation_id: str,
    *,
    ls_address: Optional[str] = None,
    csrf_token: Optional[str] = None,
    timeout_sec: float = 5.0,
) -> Dict[str, Any]:
    """Archive a parent Antigravity conversation cleanly via UpdateConversation."""
    res = call_antigravity_service(
        "UpdateConversation",
        {"conversationId": conversation_id, "annotations": {"archived": True}},
        ls_address=ls_address,
        csrf_token=csrf_token,
        timeout_sec=timeout_sec,
    )
    return {"ok": True, "archived": True, "conversation_id": conversation_id, "response": res}


def copy_to_clipboard(text: str) -> Dict[str, Any]:
    """Best-effort OS clipboard copy (Windows clip, macOS pbcopy, Linux wl-copy/xclip/xsel)."""
    if not text:
        return {"copied": False, "method": None, "reason": "empty_text"}
    candidates: List[List[str]] = []
    if sys.platform == "win32":
        candidates.append(["clip.exe"])
    elif sys.platform == "darwin":
        candidates.append(["pbcopy"])
    else:
        candidates.extend([["wl-copy"], ["xclip", "-selection", "clipboard"], ["xsel", "--clipboard", "--input"]])

    for cmd in candidates:
        exe = shutil.which(cmd[0])
        if not exe:
            continue
        try:
            proc = subprocess.run(
                [exe, *cmd[1:]],
                input=text.encode("utf-8", errors="replace"),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=3.0,
                check=False,
            )
            if proc.returncode == 0:
                return {"copied": True, "method": cmd[0]}
        except Exception:
            continue
    return {"copied": False, "method": None, "reason": "no_clipboard_utility"}


def _build_surface_continuation_command(
    surface: str,
    prompt_text: str,
    workspace: Optional[str] = None,
) -> Tuple[str, List[str]]:
    """Build surface-native CLI continuation command."""
    s = str(surface or "").strip().lower()
    if s == "claude-code":
        return "claude", ["claude", prompt_text]
    if s == "codex":
        return "codex", ["codex", prompt_text]
    if s == "gemini-cli":
        return "gemini", ["gemini", "-i", prompt_text]
    if s == "opencode":
        return "opencode", ["opencode", "--prompt", prompt_text]
    if s == "cursor":
        target = workspace or str(Path.cwd())
        return "cursor", ["cursor", target]
    return "agy", ["agy", "-p", prompt_text]


def _spawn_detached_surface(
    surface: str,
    prompt_text: str,
    *,
    workspace: Optional[str] = None,
    new_terminal: bool = False,
) -> Dict[str, Any]:
    bin_name, cmd = _build_surface_continuation_command(surface, prompt_text, workspace=workspace)
    resolved = shutil.which(bin_name)
    if not resolved:
        return {
            "spawned": False,
            "binary": bin_name,
            "command": cmd,
            "error": f"Executable '{bin_name}' not found on PATH.",
        }
    full_cmd = [resolved, *cmd[1:]]
    popen_kwargs: Dict[str, Any] = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "cwd": workspace if (workspace and Path(workspace).is_dir()) else None,
    }
    if sys.platform == "win32":
        flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        if new_terminal:
            flags |= getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
        else:
            flags |= getattr(subprocess, "DETACHED_PROCESS", 0)
        popen_kwargs["creationflags"] = flags
    else:
        popen_kwargs["start_new_session"] = True

    proc = subprocess.Popen(full_cmd, **popen_kwargs)
    return {
        "spawned": True,
        "pid": proc.pid,
        "binary": resolved,
        "command": full_cmd,
    }


def _resolve_chain_depth(
    conversation_id: str,
    ledger: Dict[str, Any],
    transcript_depth_hint: int,
    parent_tags: Sequence[str],
    explicit_depth: Optional[int],
) -> int:
    if explicit_depth is not None:
        return max(0, int(explicit_depth))
    depth = max(0, int(transcript_depth_hint))
    child_meta = ledger.get("children", {}).get(conversation_id)
    if isinstance(child_meta, dict):
        try:
            depth = max(depth, int(child_meta.get("depth", 0)))
        except (TypeError, ValueError):
            pass
    for tag in parent_tags:
        m = _DEPTH_TAG_RE.search(str(tag))
        if m:
            try:
                depth = max(depth, int(m.group(1)))
            except ValueError:
                pass
    return depth


def _compose_continuation_prompt(
    *,
    parent_conversation_id: str,
    handoff_path: str,
    handoff_markdown: str,
    next_depth: int,
    max_chain_depth: int,
    surface: str,
) -> str:
    return (
        f"Auto-spawned Omni Phase Handoff continuation (surface={surface}, "
        f"parent={parent_conversation_id or 'unknown'}, omni-handoff-depth:{next_depth}/{max_chain_depth}).\n\n"
        f"Handoff file: `{handoff_path}`\n\n"
        f"{handoff_markdown.strip()}\n\n"
        "Continue directly from Section 6 (Next Step). Do not re-read [settled] files unless editing them."
    )


def _is_swarm_worker_transcript(transcript_path: Optional[Union[str, Path]]) -> bool:
    if str(os.environ.get("OMNI_FORCE_SWARM_HANDOFF", "")).strip().lower() in ("1", "true", "yes"):
        return False
    for env_key in ("ANTIGRAVITY_SWARM_WORKER", "OMNI_SWARM_WORKER", "SWARM_WORKER_NAME", "AGY_SWARM_WORKER"):
        val = str(os.environ.get(env_key, "")).strip().lower()
        if val and val not in ("0", "false", "no", "coordinator"):
            return True
    if transcript_path is not None and str(transcript_path).strip():
        p = Path(transcript_path).expanduser()
        if p.is_file():
            try:
                with p.open("rb") as fh:
                    head = fh.read(8192).decode("utf-8", errors="ignore")
                if "<swarm_worker>" in head or "Your assignment (recorded on the board as #" in head:
                    return True
            except Exception:
                pass
    return False


def execute_auto_handoff(
    *,
    surface: str = "antigravity",
    conversation_id: Optional[str] = None,
    transcript_path: Optional[Union[str, Path]] = None,
    handoff_file: Optional[Union[str, Path]] = None,
    goal: Optional[str] = None,
    next_step: Optional[str] = None,
    completed_phase: Optional[str] = None,
    workspace: Optional[str] = None,
    output_dir: Optional[Union[str, Path]] = None,
    title: Optional[str] = None,
    mode_override: Optional[str] = None,
    active_tokens: Optional[int] = None,
    chain_depth: Optional[int] = None,
    max_chain_depth_override: Optional[int] = None,
    reset_chain_depth: bool = False,
    suppress_swarm_worker: bool = True,
    force: bool = False,
    dry_run: bool = False,
    config_path: Optional[Union[str, Path]] = None,
    omni_home: Optional[Union[str, Path]] = None,
    ls_address: Optional[str] = None,
    csrf_token: Optional[str] = None,
    project_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Execute configurable Omni Auto-Handoff with idempotency locks, cooldowns, and chain-depth guards."""
    cfg = omni_config.load_config(config_path=config_path, omni_home=omni_home, apply_env=True)
    opts = omni_config.resolve_surface_handoff_options(surface, config=cfg)
    canon_surface = opts["resolved_surface"]

    effective_mode = str(mode_override or opts.get("mode") or "auto_spawn").strip().lower()
    if effective_mode not in omni_config.SUPPORTED_HANDOFF_MODES:
        raise ValueError(
            f"Unsupported handoff mode '{effective_mode}'. Allowed: {', '.join(omni_config.SUPPORTED_HANDOFF_MODES)}"
        )

    enabled = bool(opts.get("enabled", True))
    if (not enabled and not force) or effective_mode == "off":
        return {
            "ok": True,
            "status": "disabled",
            "surface": canon_surface,
            "mode": effective_mode,
            "enabled": enabled,
            "spawned": False,
            "message": "Omni Auto-Handoff is disabled in configuration.",
        }

    if suppress_swarm_worker and not force and _is_swarm_worker_transcript(transcript_path):
        return {
            "ok": True,
            "status": "skipped_swarm_worker",
            "skipped_reason": "swarm_worker_subconversation",
            "surface": canon_surface,
            "mode": effective_mode,
            "conversation_id": str(conversation_id or "swarm-worker"),
            "spawned": False,
            "message": "Auto-handoff suppressed for ephemeral swarm worker sub-conversation (pass --force to override).",
        }

    conv_id = str(
        conversation_id
        or os.environ.get("ANTIGRAVITY_CONVERSATION_ID")
        or "manual-session"
    ).strip()

    # Extract transcript metadata if provided
    tail_bytes = int(cfg.get("watchdog", {}).get("tail_bytes", 65_536))
    redact = bool(opts.get("redact_handoff", True))
    tx_ctx = extract_transcript_context(transcript_path, max_bytes=tail_bytes, redact=redact)
    tokens_val = int(active_tokens) if active_tokens is not None else int(tx_ctx.get("active_tokens", 0))
    handoff_threshold = int(opts.get("handoff_tokens", 180_000))
    warn_threshold = int(opts.get("warn_tokens", 150_000))
    max_words = min(handoff.HARD_WORD_CAP, max(100, int(opts.get("max_handoff_words", 500))))
    cooldown_sec = int(opts.get("cooldown_sec", 300))
    env_max_depth = os.environ.get("OMNI_MAX_CHAIN_DEPTH", "").strip()
    if max_chain_depth_override is not None:
        max_chain_depth = max(1, int(max_chain_depth_override))
    elif env_max_depth.isdigit():
        max_chain_depth = max(1, int(env_max_depth))
    else:
        max_chain_depth = int(opts.get("max_chain_depth", 5))
    http_timeout = float(opts.get("http_timeout_sec", 8.0))

    if effective_mode == "warn_only":
        return {
            "ok": True,
            "status": "warn_only",
            "surface": canon_surface,
            "mode": effective_mode,
            "conversation_id": conv_id,
            "active_tokens": tokens_val,
            "spawned": False,
            "message": (
                f"[Omni Context Watchdog] Active context ~{tokens_val:,} tokens "
                f"(warn={warn_threshold:,}, handoff={handoff_threshold:,}). "
                "Mode is warn_only; generate a <=500-word Phase Handoff manually when ready."
            ),
        }

    # Anti-loop guard 1: Per-conversation idempotency lock (with stale 'spawning' crash recovery)
    locks_dir = _locks_dir(omni_home)
    lock_file = locks_dir / f"{_safe_conv_key(conv_id)}.json"
    stale_spawn_sec = max(60.0, http_timeout * 3.0)
    if not force and not dry_run and lock_file.is_file():
        prev: Dict[str, Any] = {}
        try:
            prev = json.loads(lock_file.read_text(encoding="utf-8", errors="replace"))
        except Exception:
            prev = {}
        is_stale_spawning = False
        if prev.get("status") == "spawning":
            try:
                started_epoch = float(prev.get("started_epoch") or lock_file.stat().st_mtime)
                if (time.time() - started_epoch) >= stale_spawn_sec:
                    is_stale_spawning = True
            except OSError:
                is_stale_spawning = True

        if is_stale_spawning:
            # Before reclaiming a crashed 'spawning' lock on Antigravity, check if a child was already created
            adopted_child_id: Optional[str] = None
            if (
                canon_surface == "antigravity"
                and (ls_address or os.environ.get("ANTIGRAVITY_LS_ADDRESS"))
                and (csrf_token or os.environ.get("ANTIGRAVITY_CSRF_TOKEN"))
            ):
                try:
                    listed = call_antigravity_service(
                        "ListConversations",
                        {"pageSize": 5, "tags": [f"omni-parent:{conv_id[:12]}"]},
                        ls_address=ls_address,
                        csrf_token=csrf_token,
                        timeout_sec=min(http_timeout, 4.0),
                    )
                    convs = listed.get("conversations")
                    if isinstance(convs, list) and convs and isinstance(convs[0], dict):
                        cid = str(convs[0].get("id") or "").strip()
                        if cid:
                            adopted_child_id = cid
                except Exception:
                    adopted_child_id = None
            if adopted_child_id:
                adopted_receipt = {
                    **prev,
                    "status": "spawned",
                    "spawned": True,
                    "new_conversation_id": adopted_child_id,
                    "conversation_link": f"conversation://{adopted_child_id}",
                    "recovered_from_stale_lock": True,
                }
                _atomic_write_json(lock_file, adopted_receipt)
                return {
                    "ok": True,
                    "status": "skipped_already_handed_off",
                    "skipped_reason": "recovered_existing_child",
                    "surface": canon_surface,
                    "mode": effective_mode,
                    "conversation_id": conv_id,
                    "spawned": False,
                    "new_conversation_id": adopted_child_id,
                    "conversation_link": f"conversation://{adopted_child_id}",
                    "lock_file": str(lock_file),
                    "message": f"Recovered existing continuation conversation://{adopted_child_id} for '{conv_id}'.",
                }
            # No child exists and lock is stale -> safely reclaim crashed lock
            try:
                lock_file.unlink(missing_ok=True)
            except OSError:
                pass
        else:
            return {
                "ok": True,
                "status": "skipped_already_handed_off",
                "skipped_reason": "idempotency_lock",
                "surface": canon_surface,
                "mode": effective_mode,
                "conversation_id": conv_id,
                "spawned": False,
                "new_conversation_id": prev.get("new_conversation_id"),
                "conversation_link": prev.get("conversation_link"),
                "handoff_path": prev.get("handoff_path"),
                "lock_file": str(lock_file),
                "message": f"Conversation '{conv_id}' already handed off (lock active; pass --force to override).",
            }

    # Anti-loop guard 2: Serialized global cooldown check & atomic reservation across concurrent parents
    ledger = _load_ledger(omni_home)
    cooldown_reserved = False
    prev_spawn_epoch = 0.0
    if not force and not dry_run and effective_mode in ("auto_spawn", "spawn_terminal") and cooldown_sec > 0:
        cd_lock = _state_dir(omni_home) / ".cooldown.lock"
        cd_lock.parent.mkdir(parents=True, exist_ok=True)
        acquired_cd = False
        deadline = time.time() + 2.0
        while time.time() < deadline:
            try:
                cd_fd = os.open(str(cd_lock), os.O_WRONLY | os.O_CREAT | os.O_EXCL)
                os.close(cd_fd)
                acquired_cd = True
                break
            except FileExistsError:
                try:
                    if (time.time() - cd_lock.stat().st_mtime) > 30.0:
                        cd_lock.unlink(missing_ok=True)
                        continue
                except OSError:
                    pass
                time.sleep(0.02)
        try:
            ledger = _load_ledger(omni_home)
            now_epoch = time.time()
            last_spawn = float(ledger.get("last_spawn_epoch", 0.0) or 0.0)
            if last_spawn > 0 and (now_epoch - last_spawn) < cooldown_sec:
                remaining = int(round(cooldown_sec - (now_epoch - last_spawn)))
                return {
                    "ok": True,
                    "status": "skipped_cooldown",
                    "skipped_reason": "cooldown",
                    "surface": canon_surface,
                    "mode": effective_mode,
                    "conversation_id": conv_id,
                    "spawned": False,
                    "retry_after_sec": max(1, remaining),
                    "message": f"Auto-handoff cooldown active ({remaining}s remaining; pass --force to override).",
                }
            # Reserve cooldown slot immediately under lock so concurrent parents cannot both spawn
            prev_spawn_epoch = last_spawn
            ledger["last_spawn_epoch"] = now_epoch
            _save_ledger(ledger, omni_home=omni_home)
            cooldown_reserved = True
        finally:
            if acquired_cd:
                try:
                    cd_lock.unlink(missing_ok=True)
                except OSError:
                    pass

    # Retrieve parent tags from Antigravity if available & requested
    parent_tags: List[str] = []
    if (
        canon_surface == "antigravity"
        and bool(opts.get("preserve_tags", True))
        and not dry_run
        and (ls_address or os.environ.get("ANTIGRAVITY_LS_ADDRESS"))
        and (csrf_token or os.environ.get("ANTIGRAVITY_CSRF_TOKEN"))
    ):
        parent_info = get_antigravity_conversation(
            conv_id,
            ls_address=ls_address,
            csrf_token=csrf_token,
            timeout_sec=min(http_timeout, 4.0),
        )
        if isinstance(parent_info, dict):
            raw_meta = parent_info.get("metadata")
            raw_ann = parent_info.get("annotations")
            meta: Dict[str, Any] = raw_meta if isinstance(raw_meta, dict) else {}
            ann: Dict[str, Any] = raw_ann if isinstance(raw_ann, dict) else {}
            for src_tags in (meta.get("tags"), ann.get("tags")):
                if isinstance(src_tags, list):
                    for t in src_tags:
                        ts = str(t).strip()
                        if ts and ts not in parent_tags:
                            parent_tags.append(ts)

    # Anti-loop guard 3: Chain-depth cap (with clean override/reset support)
    current_depth = (
        0
        if reset_chain_depth
        else _resolve_chain_depth(
            conv_id,
            ledger,
            int(tx_ctx.get("chain_depth_hint", 0)),
            parent_tags,
            chain_depth,
        )
    )
    next_depth = current_depth + 1
    if force and next_depth > max_chain_depth:
        max_chain_depth = max(max_chain_depth, next_depth)
    degraded_for_depth = False
    if next_depth > max_chain_depth and not force and effective_mode in ("auto_spawn", "spawn_terminal"):
        degraded_for_depth = True
        effective_mode = "file_only"

    # Build or load Phase Handoff packet (<= max_words, strictly redacted)
    handoff_markdown = ""
    handoff_path_str = ""
    word_count = 0
    closing_paste_block = ""

    if handoff_file is not None and str(handoff_file).strip():
        hf = Path(handoff_file).expanduser().resolve()
        if not hf.is_file():
            raise FileNotFoundError(f"Handoff file not found: {hf}")
        raw_md = hf.read_text(encoding="utf-8", errors="replace")
        handoff_markdown = handoff.redact_sensitive_text(raw_md) if redact else raw_md
        handoff_path_str = str(hf)
        word_count = len(handoff_markdown.split())
        closing_paste_block = f"Continue from Phase Handoff: `{handoff_path_str}`"
    else:
        # Merge full-history streaming rescue + live Mission Ledger when enabled so original mission & pivots are NEVER lost!
        rescue_info: Optional[Dict[str, Any]] = None
        _raw_r_cfg = cfg.get("rescue")
        r_cfg: Dict[str, Any] = _raw_r_cfg if isinstance(_raw_r_cfg, dict) else {}
        if (
            transcript_path
            and Path(transcript_path).expanduser().is_file()
            and bool(r_cfg.get("enabled", True))
            and bool(r_cfg.get("stream_full_history", True))
        ):
            try:
                from . import rescue as _rescue

                rescue_info = _rescue.rescue_transcript(
                    transcript_path,
                    conversation_id=conv_id,
                    surface=canon_surface,
                    workspace=workspace,
                    output_dir=output_dir,
                    config_path=config_path,
                    omni_home=omni_home,
                    dry_run=dry_run,
                    spawn=False,
                )
            except Exception:
                rescue_info = None

        if rescue_info and rescue_info.get("ok") and not goal and not next_step:
            handoff_path_str = str(rescue_info["handoff_path"])
            word_count = int(rescue_info["handoff_word_count"])
            if not dry_run and Path(handoff_path_str).is_file():
                handoff_markdown = Path(handoff_path_str).read_text(encoding="utf-8", errors="replace")
            else:
                handoff_markdown = (
                    f"# Phase Handoff\n\n## 1. Goal & Scope\n{rescue_info['original_mission']}\n\n"
                    f"## 6. Next Step\n{rescue_info['latest_directive']}\n"
                )
            closing_paste_block = f"Continue from rescued Phase Handoff: `{handoff_path_str}`"
            if rescue_info.get("dossier_md_path"):
                closing_paste_block += f" (Full Forensic Dossier: `{rescue_info['dossier_md_path']}`)"
        else:
            orig_mission = ""
            try:
                from . import rescue as _rescue

                ml = _rescue.load_mission_ledger(conv_id, omni_home=omni_home)
                orig_mission = str(ml.get("original_mission") or "").strip()
            except Exception:
                orig_mission = ""
            eff_goal = (
                str(goal).strip()
                if goal and str(goal).strip()
                else (
                    (f"Original mission: {orig_mission[:160]} | Latest: {tx_ctx.get('last_user_request', '')[:160]}" if orig_mission and tx_ctx.get("last_user_request") and orig_mission != tx_ctx.get("last_user_request") else "")
                    or orig_mission
                    or tx_ctx.get("last_user_request")
                    or f"Continue active work from conversation {conv_id}"
                )
            )
            eff_completed = (
                str(completed_phase).strip()
                if completed_phase and str(completed_phase).strip()
                else f"Reached ~{tokens_val:,} active tokens on {canon_surface}; auto-staged immutable Phase Handoff."
            )
            eff_next = (
                str(next_step).strip()
                if next_step and str(next_step).strip()
                else "Resume the active objective cleanly from the file map and verify all checks."
            )
            file_map = [f"{p} [next]" for p in (tx_ctx.get("recent_files") or [])[:5]]
            target_out_dir = (
                Path(output_dir).expanduser()
                if output_dir is not None
                else (_state_dir(omni_home) / "packets")
            )
            if not dry_run:
                target_out_dir.mkdir(parents=True, exist_ok=True)
            h_res = handoff.generate_phase_handoff(
                goal=eff_goal,
                workspace=workspace,
                completed_phase=eff_completed,
                settled=[f"Parent conversation {conv_id} handed off cleanly at ~{tokens_val:,} tokens (depth {next_depth}/{max_chain_depth})."],
                file_map=file_map or None,
                checks=[f"Auto-handoff trigger: tokens={tokens_val:,} >= {handoff_threshold:,} (surface={canon_surface})."],
                next_step=eff_next,
                tokens_used=tokens_val if tokens_val > 0 else None,
                output_dir=target_out_dir,
                dry_run=dry_run,
                max_words=max_words,
            )
            handoff_markdown = str(h_res["markdown"])
            handoff_path_str = str(h_res["handoff_path"])
            word_count = int(h_res["word_count"])
            closing_paste_block = str(h_res["closing_paste_block"])

    continuation_prompt = _compose_continuation_prompt(
        parent_conversation_id=conv_id,
        handoff_path=handoff_path_str,
        handoff_markdown=handoff_markdown,
        next_depth=next_depth,
        max_chain_depth=max_chain_depth,
        surface=canon_surface,
    )

    # Atomic lock reservation before spawn (prevents concurrent PreInvocation double-spawn)
    lock_acquired = False
    if not dry_run and effective_mode in ("auto_spawn", "spawn_terminal"):
        locks_dir.mkdir(parents=True, exist_ok=True)
        try:
            flags = os.O_WRONLY | os.O_CREAT | (os.O_TRUNC if force else os.O_EXCL)
            fd = os.open(str(lock_file), flags)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(
                    json.dumps(
                        {
                            "conversation_id": conv_id,
                            "status": "spawning",
                            "surface": canon_surface,
                            "started_at": _utc_now_iso(),
                            "started_epoch": time.time(),
                        },
                        indent=2,
                    )
                    + "\n"
                )
            lock_acquired = True
        except FileExistsError:
            if cooldown_reserved:
                try:
                    ledger = _load_ledger(omni_home)
                    ledger["last_spawn_epoch"] = prev_spawn_epoch
                    _save_ledger(ledger, omni_home=omni_home)
                except Exception:
                    pass
            return {
                "ok": True,
                "status": "skipped_already_handed_off",
                "skipped_reason": "idempotency_lock_race",
                "surface": canon_surface,
                "mode": effective_mode,
                "conversation_id": conv_id,
                "spawned": False,
                "handoff_path": handoff_path_str,
                "lock_file": str(lock_file),
                "message": f"Concurrent auto-handoff lock already held for '{conv_id}'.",
            }

    spawned = False
    new_conversation_id: Optional[str] = None
    conversation_link: Optional[str] = None
    archived_old = False
    fallback_reason: Optional[str] = None
    spawn_details: Dict[str, Any] = {}
    clipboard_res: Dict[str, Any] = {"copied": False, "method": None}

    if effective_mode == "auto_spawn" and canon_surface == "antigravity":
        eff_model = _resolve_antigravity_model(
            str(opts.get("model_policy", "inherit")),
            str(opts.get("custom_model", "")),
            tx_ctx.get("model"),
        )
        eff_project = (
            str(project_id or os.environ.get("ANTIGRAVITY_PROJECT_ID", "")).strip()
            if bool(opts.get("inherit_project", True))
            else ""
        )
        preserved = [t for t in parent_tags if not t.startswith(("omni-handoff-depth:", "omni-parent:"))]
        tags_out = list(
            dict.fromkeys(
                [*preserved, "omni-auto-handoff", f"omni-handoff-depth:{next_depth}", f"omni-parent:{conv_id[:12]}"]
            )
        )
        eff_title = title or f"Auto-Handoff #{next_depth}: {(goal or tx_ctx.get('last_user_request') or conv_id)[:64]}"
        if dry_run:
            spawn_details = {
                "backend": "antigravity_conversation_service",
                "model": eff_model,
                "projectId": eff_project or None,
                "title": eff_title,
                "tags": tags_out,
                "archive_old": bool(opts.get("archive_old", False)),
            }
        else:
            try:
                created = create_antigravity_conversation(
                    prompt_text=continuation_prompt,
                    title=eff_title,
                    project_id=eff_project or None,
                    model=eff_model,
                    tags=tags_out,
                    ls_address=ls_address,
                    csrf_token=csrf_token,
                    timeout_sec=http_timeout,
                )
                spawned = True
                new_conversation_id = created["conversation_id"]
                conversation_link = created["conversation_link"]
                spawn_details = {
                    "backend": "antigravity_conversation_service",
                    "model": eff_model,
                    "projectId": created.get("project_id"),
                    "run_state": created.get("run_state"),
                    "tags": tags_out,
                }
                if bool(opts.get("archive_old", False)) and conv_id and conv_id != "manual-session":
                    try:
                        archive_antigravity_conversation(
                            conv_id,
                            ls_address=ls_address,
                            csrf_token=csrf_token,
                            timeout_sec=min(http_timeout, 5.0),
                        )
                        archived_old = True
                    except Exception:
                        archived_old = False
            except Exception as exc:
                fallback_reason = str(exc)
                if bool(opts.get("clipboard_fallback", True)):
                    clipboard_res = copy_to_clipboard(closing_paste_block)
    elif effective_mode in ("auto_spawn", "spawn_terminal"):
        bin_name, cmd_preview = _build_surface_continuation_command(canon_surface, continuation_prompt, workspace=workspace)
        if dry_run:
            spawn_details = {
                "backend": f"{canon_surface}_cli",
                "binary": bin_name,
                "command_preview": cmd_preview[:1] + ["<continuation_prompt>"],
                "new_terminal": effective_mode == "spawn_terminal",
            }
        else:
            sp_res = _spawn_detached_surface(
                canon_surface,
                continuation_prompt,
                workspace=workspace,
                new_terminal=(effective_mode == "spawn_terminal"),
            )
            spawn_details = sp_res
            if sp_res.get("spawned"):
                spawned = True
            else:
                fallback_reason = str(sp_res.get("error") or "spawn_failed")
                if bool(opts.get("clipboard_fallback", True)):
                    clipboard_res = copy_to_clipboard(closing_paste_block)
    elif effective_mode == "clipboard_and_file":
        if not dry_run:
            clipboard_res = copy_to_clipboard(closing_paste_block)

    if degraded_for_depth:
        status = "degraded_max_chain_depth"
    elif dry_run:
        status = "dry_run"
    elif spawned:
        status = "spawned"
    elif fallback_reason:
        status = "fallback_clipboard_and_file" if clipboard_res.get("copied") else "fallback_file_only"
    elif effective_mode == "clipboard_and_file":
        status = "clipboard_and_file"
    else:
        status = "file_only"

    receipt: Dict[str, Any] = {
        "ok": True,
        "status": status,
        "surface": canon_surface,
        "mode": effective_mode,
        "dry_run": bool(dry_run),
        "conversation_id": conv_id,
        "active_tokens": tokens_val,
        "handoff_tokens": handoff_threshold,
        "chain_depth": next_depth,
        "max_chain_depth": max_chain_depth,
        "handoff_path": handoff_path_str,
        "word_count": word_count,
        "max_words": max_words,
        "spawned": spawned,
        "new_conversation_id": new_conversation_id,
        "conversation_link": conversation_link,
        "archived_old": archived_old,
        "clipboard": clipboard_res,
        "fallback_reason": fallback_reason,
        "spawn_details": spawn_details,
        "timestamp": _utc_now_iso(),
    }

    if not dry_run:
        if lock_acquired or spawned or fallback_reason or degraded_for_depth:
            _atomic_write_json(lock_file, receipt)
        ledger = _load_ledger(omni_home)
        if spawned:
            ledger["last_spawn_epoch"] = time.time()
            if new_conversation_id:
                ledger.setdefault("children", {})[new_conversation_id] = {
                    "parent_id": conv_id,
                    "depth": next_depth,
                    "surface": canon_surface,
                    "handoff_path": handoff_path_str,
                    "timestamp": receipt["timestamp"],
                }
        elif cooldown_reserved:
            # Release reserved cooldown slot if spawn did not actually happen (e.g. degraded/fallback)
            ledger["last_spawn_epoch"] = prev_spawn_epoch
        ledger.setdefault("history", []).append(
            {
                "timestamp": receipt["timestamp"],
                "surface": canon_surface,
                "status": status,
                "parent_id": conv_id,
                "new_conversation_id": new_conversation_id,
                "chain_depth": next_depth,
                "active_tokens": tokens_val,
                "handoff_path": handoff_path_str,
            }
        )
        _save_ledger(ledger, omni_home=omni_home)

    if spawned and conversation_link:
        link_txt = f" ({conversation_link})" if bool(opts.get("inject_clickable_link", True)) else ""
        receipt["message"] = (
            f"[Omni Auto-Handoff] Active context crossed ~{tokens_val:,} tokens. "
            f"Staged <=500-word Phase Handoff at {handoff_path_str} and spawned fresh continuation{link_txt} "
            f"(depth {next_depth}/{max_chain_depth}). Stop work in this thread and direct the user to {conversation_link}."
        )
    elif degraded_for_depth:
        receipt["message"] = (
            f"[Omni Auto-Handoff] Max chain depth ({max_chain_depth}) reached at depth {next_depth}; "
            f"staged Phase Handoff at {handoff_path_str} without auto-spawning to prevent loops."
        )
    elif fallback_reason:
        receipt["message"] = (
            f"[Omni Auto-Handoff] Staged Phase Handoff at {handoff_path_str} "
            f"(auto-spawn fallback: {fallback_reason}). Run `omni-handoff auto-continue --handoff-file \"{handoff_path_str}\" --force` "
            "or open a fresh session with the staged packet."
        )
    else:
        receipt["message"] = (
            f"[Omni Auto-Handoff] Status={status} (surface={canon_surface}, depth={next_depth}/{max_chain_depth}, "
            f"handoff={handoff_path_str})."
        )

    return receipt


def list_handoff_history(
    *,
    limit: int = 25,
    omni_home: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Return recent auto-handoff receipts, active locks, and cooldown state."""
    ledger = _load_ledger(omni_home)
    locks_dir = _locks_dir(omni_home)
    active_locks: List[str] = []
    if locks_dir.is_dir():
        active_locks = sorted(p.stem for p in locks_dir.glob("*.json"))
    hist = list(ledger.get("history") or [])
    cap = max(1, int(limit))
    return {
        "ok": True,
        "count": len(hist),
        "last_spawn_epoch": ledger.get("last_spawn_epoch", 0.0),
        "active_locks_count": len(active_locks),
        "active_locks": active_locks,
        "history": hist[-cap:],
        "ledger_path": str(_ledger_path(omni_home)),
    }


def clear_handoff_lock(
    conversation_id: Optional[str] = None,
    *,
    clear_all: bool = False,
    reset_cooldown: bool = False,
    omni_home: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Clear per-conversation idempotency lock(s) and optionally reset spawn cooldown."""
    locks_dir = _locks_dir(omni_home)
    removed: List[str] = []
    if clear_all and locks_dir.is_dir():
        for lf in sorted(locks_dir.glob("*.json")):
            try:
                lf.unlink()
                removed.append(lf.stem)
            except OSError:
                pass
    elif conversation_id:
        lf = locks_dir / f"{_safe_conv_key(conversation_id)}.json"
        if lf.is_file():
            lf.unlink()
            removed.append(lf.stem)

    if reset_cooldown:
        ledger = _load_ledger(omni_home)
        ledger["last_spawn_epoch"] = 0.0
        _save_ledger(ledger, omni_home=omni_home)

    return {
        "ok": True,
        "removed_locks": removed,
        "removed_count": len(removed),
        "cooldown_reset": bool(reset_cooldown),
    }


__all__ = [
    "extract_transcript_context",
    "call_antigravity_service",
    "get_antigravity_conversation",
    "create_antigravity_conversation",
    "archive_antigravity_conversation",
    "copy_to_clipboard",
    "execute_auto_handoff",
    "list_handoff_history",
    "clear_handoff_lock",
]
