"""Clean-room automation, stuck-loop detection, atomic event-view condenser,
scoped SQLite KV store, deterministic critic gate, ACP JSON-RPC registry, and
universal extension manifest validator for Omni Suite (``omni-auto``).

Pure Python >=3.10 standard library only (zero third-party runtime dependencies).
All SQLite state lives under ``get_omni_home() / "automation" / "automation.sqlite3"``
and every connection is explicitly closed in ``try/finally`` for safe Windows cleanup.
"""

from __future__ import annotations

import argparse
import calendar
import copy
import datetime as _dt
import fnmatch
import hashlib
import json
import re
import secrets
import shutil
import sqlite3
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple, Union

from . import configure_utf8_stdio, get_omni_home

# =============================================================================
# Constants & Registries
# =============================================================================

DEFAULT_STUCK_THRESHOLDS: Dict[str, int] = {
    "repeating_action_observation": 4,
    "repeating_action_error": 3,
    "agent_monologue": 3,
    "alternating_cycle": 4,
    "context_window_loop": 2,
}

TRIGGER_TYPES: Tuple[str, ...] = ("cron", "webhook", "event", "manual")
ACTIVE_RUN_STATUSES: Tuple[str, ...] = ("PENDING", "RUNNING")
TERMINAL_RUN_STATUSES: Tuple[str, ...] = ("COMPLETED", "FAILED", "CANCELLED", "SKIPPED")

_CONTEXT_LIMIT_RE = re.compile(
    r"(?i)(?:context[_\s-]*(?:window|length|limit)|token[_\s-]*limit|"
    r"max(?:imum)?[_\s-]*(?:context|tokens?)|too\s+many\s+tokens|"
    r"prompt\s+is\s+too\s+long|context_length_exceeded|context_window_exceeded)"
)

_CRON_MACROS: Dict[str, str] = {
    "@yearly": "0 0 1 1 *",
    "@annually": "0 0 1 1 *",
    "@monthly": "0 0 1 * *",
    "@weekly": "0 0 * * 0",
    "@daily": "0 0 * * *",
    "@midnight": "0 0 * * *",
    "@hourly": "0 * * * *",
}

_SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$")
_SKILL_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,63}$")
_FRONTMATTER_KEY_RE = re.compile(r"^([A-Za-z0-9_-]+)\s*:\s*(.*)$")

ACP_AGENT_REGISTRY: Dict[str, Dict[str, Any]] = {
    "claude-code": {
        "id": "claude-code",
        "name": "Claude Code",
        "binaries": ("claude", "claude-code"),
        "transport": "stdio-jsonrpc-2.0",
        "protocol": "acp-jsonrpc-2.0",
        "capabilities": ("code_edit", "shell", "mcp", "hooks"),
    },
    "codex": {
        "id": "codex",
        "name": "OpenAI Codex CLI",
        "binaries": ("codex",),
        "transport": "stdio-jsonrpc-2.0",
        "protocol": "acp-jsonrpc-2.0",
        "capabilities": ("code_edit", "shell", "mcp", "patch_v4a"),
    },
    "gemini-cli": {
        "id": "gemini-cli",
        "name": "Gemini CLI",
        "binaries": ("gemini",),
        "transport": "stdio-jsonrpc-2.0",
        "protocol": "acp-jsonrpc-2.0",
        "capabilities": ("code_edit", "shell", "mcp", "hooks"),
    },
    "antigravity": {
        "id": "antigravity",
        "name": "Antigravity CLI",
        "binaries": ("agy",),
        "transport": "stdio-jsonrpc-2.0",
        "protocol": "acp-jsonrpc-2.0",
        "capabilities": ("code_edit", "shell", "mcp", "skills"),
    },
    "opencode": {
        "id": "opencode",
        "name": "OpenCode",
        "binaries": ("opencode",),
        "transport": "stdio-jsonrpc-2.0",
        "protocol": "acp-jsonrpc-2.0",
        "capabilities": ("code_edit", "shell", "mcp", "acp"),
    },
    "openhands": {
        "id": "openhands",
        "name": "OpenHands / Agent Canvas",
        "binaries": ("openhands", "agent-canvas"),
        "transport": "stdio-jsonrpc-2.0",
        "protocol": "acp-jsonrpc-2.0",
        "capabilities": ("code_edit", "shell", "acp", "condenser", "automation"),
    },
    "pi": {
        "id": "pi",
        "name": "Pi Coding Agent",
        "binaries": ("pi",),
        "transport": "stdio-jsonrpc-2.0",
        "protocol": "acp-jsonrpc-2.0",
        "capabilities": ("code_edit", "shell", "acp"),
    },
    "hermes": {
        "id": "hermes",
        "name": "Hermes Agent",
        "binaries": ("hermes",),
        "transport": "stdio-jsonrpc-2.0",
        "protocol": "acp-jsonrpc-2.0",
        "capabilities": ("code_edit", "shell", "mcp", "skills"),
    },
}


def _utc_now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _stable_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)


def _resolve_omni_home(omni_home: Optional[Union[str, Path]] = None) -> Path:
    if omni_home is not None and str(omni_home).strip():
        return Path(omni_home).expanduser().resolve()
    return get_omni_home().resolve()


def _automation_db_path(omni_home: Optional[Union[str, Path]] = None) -> Path:
    return _resolve_omni_home(omni_home) / "automation" / "automation.sqlite3"


# =============================================================================
# 1. 5-Pattern Stuck Detector
# =============================================================================


def _event_type(ev: Dict[str, Any]) -> str:
    return str(ev.get("type") or ev.get("kind") or ev.get("event_type") or "").strip().lower()


def _event_role(ev: Dict[str, Any]) -> str:
    return str(ev.get("role") or ev.get("source") or ev.get("sender") or "").strip().lower()


def _event_text_blob(ev: Dict[str, Any]) -> str:
    parts: List[str] = []
    for key in ("error", "message", "content", "observation", "result", "output", "text", "detail"):
        val = ev.get(key)
        if val is not None and val != "":
            parts.append(val if isinstance(val, str) else _stable_json(val))
    return "\n".join(parts)


def _is_error_event(ev: Dict[str, Any]) -> bool:
    etype = _event_type(ev)
    if etype in ("error", "tool_error", "action_error", "context_error", "exception"):
        return True
    if ev.get("is_error") is True:
        return True
    status = str(ev.get("status") or "").strip().lower()
    if status in ("error", "failed", "failure"):
        return True
    err_val = ev.get("error")
    if isinstance(err_val, str) and err_val.strip():
        return True
    if isinstance(err_val, (dict, list)) and bool(err_val):
        return True
    exit_code = ev.get("exit_code")
    if isinstance(exit_code, int) and not isinstance(exit_code, bool) and exit_code != 0:
        return True
    return False


def _is_context_limit_event(ev: Dict[str, Any]) -> bool:
    etype = _event_type(ev)
    if "context" in etype and ("limit" in etype or "overflow" in etype or "error" in etype or "window" in etype):
        return True
    text = _event_text_blob(ev)
    if not text:
        return False
    if _CONTEXT_LIMIT_RE.search(text):
        # Accept explicit error events or messages directly reporting token/context exhaustion
        if _is_error_event(ev) or etype in ("warning", "system", "observation", "tool_result", ""):
            return True
    return False


def _is_assistant_monologue_event(ev: Dict[str, Any]) -> bool:
    if _is_error_event(ev):
        return False
    etype = _event_type(ev)
    role = _event_role(ev)
    # Any tool call, action, observation, or user turn breaks a monologue
    if etype in ("action", "tool_call", "observation", "tool_result", "tool_output", "user", "user_message"):
        return False
    if role in ("user", "human", "tool", "system"):
        return False
    if ev.get("tool_calls") or ev.get("action") or ev.get("tool") or ev.get("command") or ev.get("observation"):
        return False
    if role in ("assistant", "agent", "model") or etype in ("assistant", "assistant_message", "agent", "agent_message", "monologue"):
        return True
    return False


def _is_action_only_event(ev: Dict[str, Any]) -> bool:
    etype = _event_type(ev)
    if etype in ("action", "tool_call"):
        return True
    has_action = any(ev.get(k) not in (None, "") for k in ("action", "tool", "command", "name"))
    has_obs = any(ev.get(k) not in (None, "") for k in ("observation", "result", "output", "error"))
    return has_action and not has_obs and _event_role(ev) not in ("user", "human", "tool")


def _is_observation_only_event(ev: Dict[str, Any]) -> bool:
    etype = _event_type(ev)
    if etype in ("observation", "tool_result", "tool_output", "error", "tool_error"):
        return True
    return _event_role(ev) == "tool"


def _action_signature(ev: Dict[str, Any]) -> str:
    payload: Dict[str, Any] = {}
    for k in ("action", "tool", "name", "command", "args", "arguments", "input", "params"):
        if k in ev and ev[k] is not None:
            payload[k] = ev[k]
    if not payload and ev.get("type") in ("action", "tool_call") and ev.get("content") is not None:
        payload["content"] = ev["content"]
    return _stable_json(payload) if payload else ""


def _observation_signature(ev: Dict[str, Any]) -> str:
    payload: Dict[str, Any] = {}
    for k in ("observation", "result", "output", "error", "exit_code", "status"):
        if k in ev and ev[k] is not None:
            payload[k] = ev[k]
    if not payload and _is_observation_only_event(ev) and ev.get("content") is not None:
        payload["content"] = ev["content"]
    return _stable_json(payload) if payload else ""


def _unit_generic_signature(ev: Dict[str, Any]) -> str:
    ignored = {"id", "event_id", "timestamp", "ts", "created_at", "call_id", "tool_call_id", "batch_id"}
    cleaned = {k: v for k, v in ev.items() if k not in ignored}
    return _stable_json(cleaned)


def _build_semantic_units(events: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Group adjacent action + observation/error pairs into semantic units while keeping raw indices."""
    units: List[Dict[str, Any]] = []
    idx = 0
    total = len(events)
    while idx < total:
        ev = events[idx] if isinstance(events[idx], dict) else {"value": events[idx]}
        if _is_action_only_event(ev) and idx + 1 < total:
            nxt = events[idx + 1] if isinstance(events[idx + 1], dict) else {"value": events[idx + 1]}
            if _is_observation_only_event(nxt):
                act_sig = _action_signature(ev) or _unit_generic_signature(ev)
                obs_sig = _observation_signature(nxt) or _unit_generic_signature(nxt)
                is_err = _is_error_event(nxt)
                units.append(
                    {
                        "indices": [idx, idx + 1],
                        "has_action": True,
                        "has_obs": True,
                        "is_error": is_err,
                        "action_sig": act_sig,
                        "obs_sig": obs_sig,
                        "unit_sig": f"PAIR|{act_sig}|{obs_sig}",
                    }
                )
                idx += 2
                continue

        act_sig = _action_signature(ev)
        obs_sig = _observation_signature(ev)
        is_err = _is_error_event(ev)
        has_action = bool(act_sig)
        has_obs = bool(obs_sig)
        if has_action and has_obs:
            unit_sig = f"PAIR|{act_sig}|{obs_sig}"
        elif has_action:
            unit_sig = f"ACT|{act_sig}"
        elif has_obs:
            unit_sig = f"OBS|{obs_sig}"
        else:
            unit_sig = f"EV|{_unit_generic_signature(ev)}"
        units.append(
            {
                "indices": [idx],
                "has_action": has_action,
                "has_obs": has_obs,
                "is_error": is_err,
                "action_sig": act_sig,
                "obs_sig": obs_sig,
                "unit_sig": unit_sig,
            }
        )
        idx += 1
    return units


def detect_stuck_loop(
    events: Sequence[Dict[str, Any]],
    thresholds: Optional[Dict[str, int]] = None,
) -> Dict[str, Any]:
    """Detect 5 stuck-agent loop patterns over an ordered event sequence.

    Patterns:
    1. ``context_window_loop`` (default >= 2 context/token-limit error events)
    2. ``repeating_action_error`` (default >= 3 identical action+error repeats)
    3. ``repeating_action_observation`` (default >= 4 identical action+observation repeats)
    4. ``alternating_cycle`` (default >= 4 alternating A-B-A-B events/units)
    5. ``agent_monologue`` (default >= 3 consecutive assistant messages without progress)
    """
    ev_list = [e if isinstance(e, dict) else {"content": str(e)} for e in (events or ())]
    cfg = dict(DEFAULT_STUCK_THRESHOLDS)
    if isinstance(thresholds, dict):
        for k, v in thresholds.items():
            if k in cfg:
                try:
                    cfg[k] = max(2, int(v))
                except (TypeError, ValueError):
                    pass

    total = len(ev_list)
    if total == 0:
        return {
            "ok": True,
            "stuck": False,
            "pattern": None,
            "severity": "none",
            "evidence_indices": [],
            "recommended_action": "continue",
            "events_scanned": 0,
        }

    # Pattern 1: context_window_loop (>=2 context/token-limit error events)
    ctx_indices = [i for i, ev in enumerate(ev_list) if _is_context_limit_event(ev)]
    if len(ctx_indices) >= cfg["context_window_loop"]:
        return {
            "ok": True,
            "stuck": True,
            "pattern": "context_window_loop",
            "severity": "critical",
            "evidence_indices": ctx_indices[-cfg["context_window_loop"] :],
            "recommended_action": "Condense event view and compact conversation context before retrying.",
            "events_scanned": total,
        }

    units = _build_semantic_units(ev_list)

    # Pattern 2: repeating_action_error (>=3 consecutive identical error units)
    err_thr = cfg["repeating_action_error"]
    run_err_sig: Optional[str] = None
    run_err_units: List[Dict[str, Any]] = []
    for unit in units:
        if unit["is_error"]:
            sig = f"{unit['action_sig']}|{unit['obs_sig']}" if (unit["action_sig"] or unit["obs_sig"]) else unit["unit_sig"]
            if sig == run_err_sig:
                run_err_units.append(unit)
            else:
                run_err_sig = sig
                run_err_units = [unit]
            if len(run_err_units) >= err_thr:
                ev_idx = [i for u in run_err_units[-err_thr:] for i in u["indices"]]
                return {
                    "ok": True,
                    "stuck": True,
                    "pattern": "repeating_action_error",
                    "severity": "high",
                    "evidence_indices": ev_idx,
                    "recommended_action": "Abort repeated failing action, inspect root cause, and try an alternative approach.",
                    "events_scanned": total,
                }
        else:
            run_err_sig = None
            run_err_units = []

    # Pattern 3: repeating_action_observation (>=4 consecutive identical action+observation units)
    ao_thr = cfg["repeating_action_observation"]
    run_ao_sig: Optional[str] = None
    run_ao_units: List[Dict[str, Any]] = []
    for unit in units:
        if unit["has_action"] or unit["has_obs"]:
            sig = unit["unit_sig"]
            if sig == run_ao_sig:
                run_ao_units.append(unit)
            else:
                run_ao_sig = sig
                run_ao_units = [unit]
            if len(run_ao_units) >= ao_thr:
                ev_idx = [i for u in run_ao_units[-ao_thr:] for i in u["indices"]]
                return {
                    "ok": True,
                    "stuck": True,
                    "pattern": "repeating_action_observation",
                    "severity": "high",
                    "evidence_indices": ev_idx,
                    "recommended_action": "Break identical action-observation loop by changing parameters or escalating to user.",
                    "events_scanned": total,
                }
        else:
            run_ao_sig = None
            run_ao_units = []

    # Pattern 4: alternating_cycle (A-B-A-B >= 4 semantic units with A != B)
    alt_thr = max(4, cfg["alternating_cycle"])
    if len(units) >= alt_thr:
        for start in range(len(units) - alt_thr + 1):
            sig_a = units[start]["unit_sig"]
            sig_b = units[start + 1]["unit_sig"]
            if sig_a == sig_b:
                continue
            end = start + 2
            while end < len(units):
                expected = sig_a if (end - start) % 2 == 0 else sig_b
                if units[end]["unit_sig"] != expected:
                    break
                end += 1
            if end - start >= alt_thr:
                ev_idx = [i for u in units[start:end] for i in u["indices"]]
                return {
                    "ok": True,
                    "stuck": True,
                    "pattern": "alternating_cycle",
                    "severity": "high",
                    "evidence_indices": ev_idx,
                    "recommended_action": "Stop alternating A-B-A-B oscillation and formulate a fresh verification plan.",
                    "events_scanned": total,
                }

    # Pattern 5: agent_monologue (>=3 consecutive assistant messages without user/tool progress)
    mono_thr = cfg["agent_monologue"]
    mono_indices: List[int] = []
    for idx, ev in enumerate(ev_list):
        if _is_assistant_monologue_event(ev):
            mono_indices.append(idx)
            if len(mono_indices) >= mono_thr:
                return {
                    "ok": True,
                    "stuck": True,
                    "pattern": "agent_monologue",
                    "severity": "medium",
                    "evidence_indices": mono_indices[-mono_thr:],
                    "recommended_action": "Execute a concrete verification tool call or prompt the user for input.",
                    "events_scanned": total,
                }
        else:
            mono_indices = []

    return {
        "ok": True,
        "stuck": False,
        "pattern": None,
        "severity": "none",
        "evidence_indices": [],
        "recommended_action": "continue",
        "events_scanned": total,
    }


# =============================================================================
# 2. Atomic Event-View Condenser
# =============================================================================


class _UnionFind:
    def __init__(self, size: int) -> None:
        self.parent = list(range(size))

    def find(self, x: int) -> int:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra


def _extract_call_id(ev: Dict[str, Any]) -> Optional[str]:
    for key in ("call_id", "tool_call_id"):
        val = ev.get(key)
        if val is not None and str(val).strip():
            return str(val).strip()
    return None


def _extract_batch_id(ev: Dict[str, Any]) -> Optional[str]:
    val = ev.get("batch_id")
    if val is not None and str(val).strip():
        return str(val).strip()
    return None


def _extract_obs_payload_key(ev: Dict[str, Any]) -> Optional[str]:
    etype = _event_type(ev)
    role = _event_role(ev)
    is_obs = etype in ("observation", "tool_result", "tool_output") or role == "tool" or ("observation" in ev)
    if not is_obs:
        return None
    for key in ("observation", "content", "output", "result"):
        if key in ev and ev[key] is not None and ev[key] != "":
            return key
    return None


def condense_event_view(
    events: Sequence[Dict[str, Any]],
    keep_last: int = 8,
    deduplicate_observations: bool = True,
) -> Dict[str, Any]:
    """Atomically condense an event history while preserving 3 structural invariants:

    - ``tool_call_matching``: never splits events sharing ``call_id`` / ``tool_call_id``.
    - ``batch_atomicity``: never splits events sharing ``batch_id``.
    - ``observation_uniqueness``: deduplicates repeated observation payloads into
      compact back-references ``[deduped observation #<id>]``.
    """
    raw_events = [copy.deepcopy(e) if isinstance(e, dict) else {"content": str(e)} for e in (events or ())]
    total = len(raw_events)
    keep_n = max(0, int(keep_last))

    if total == 0:
        return {
            "ok": True,
            "original_count": 0,
            "condensed_count": 0,
            "tokens_saved_est": 0,
            "dropped_indices": [],
            "preserved_invariants": {
                "tool_call_matching": True,
                "batch_atomicity": True,
                "observation_uniqueness": True,
            },
            "events": [],
        }

    uf = _UnionFind(total)
    call_groups: Dict[str, List[int]] = {}
    batch_groups: Dict[str, List[int]] = {}

    for idx, ev in enumerate(raw_events):
        cid = _extract_call_id(ev)
        if cid is not None:
            call_groups.setdefault(cid, []).append(idx)
        bid = _extract_batch_id(ev)
        if bid is not None:
            batch_groups.setdefault(bid, []).append(idx)

    for indices in call_groups.values():
        first = indices[0]
        for other in indices[1:]:
            uf.union(first, other)

    for indices in batch_groups.values():
        first = indices[0]
        for other in indices[1:]:
            uf.union(first, other)

    # Map each DSU root to its member indices
    comp_members: Dict[int, List[int]] = {}
    for idx in range(total):
        comp_members.setdefault(uf.find(idx), []).append(idx)

    kept_set: Set[int] = set()
    if keep_n >= total:
        kept_set = set(range(total))
    elif keep_n > 0:
        for idx in range(total - keep_n, total):
            root = uf.find(idx)
            kept_set.update(comp_members[root])

    kept_indices = sorted(kept_set)
    dropped_indices = [i for i in range(total) if i not in kept_set]

    condensed_events: List[Dict[str, Any]] = []
    seen_obs_hashes: Dict[str, Any] = {}
    for idx in kept_indices:
        ev = copy.deepcopy(raw_events[idx])
        if deduplicate_observations:
            obs_key = _extract_obs_payload_key(ev)
            if obs_key is not None:
                payload_val = ev[obs_key]
                payload_norm = payload_val if isinstance(payload_val, str) else _stable_json(payload_val)
                if payload_norm:
                    digest = hashlib.sha256(payload_norm.encode("utf-8", errors="replace")).hexdigest()
                    if digest in seen_obs_hashes:
                        ref_id = seen_obs_hashes[digest]
                        ev[obs_key] = f"[deduped observation #{ref_id}]"
                        ev["deduplicated_from"] = ref_id
                    else:
                        ref_id = ev.get("id") if ev.get("id") is not None else (ev.get("event_id") or idx)
                        seen_obs_hashes[digest] = ref_id
        condensed_events.append(ev)

    # Verify invariants explicitly
    tool_call_matching_ok = all(
        all(i in kept_set for i in idxs) or all(i not in kept_set for i in idxs)
        for idxs in call_groups.values()
    )
    batch_atomicity_ok = all(
        all(i in kept_set for i in idxs) or all(i not in kept_set for i in idxs)
        for idxs in batch_groups.values()
    )

    if deduplicate_observations:
        obs_seen_after: Set[str] = set()
        observation_uniqueness_ok = True
        for ev in condensed_events:
            obs_key = _extract_obs_payload_key(ev)
            if obs_key is not None:
                val = ev[obs_key]
                if isinstance(val, str) and val.startswith("[deduped observation #"):
                    continue
                norm = val if isinstance(val, str) else _stable_json(val)
                if norm:
                    digest = hashlib.sha256(norm.encode("utf-8", errors="replace")).hexdigest()
                    if digest in obs_seen_after:
                        observation_uniqueness_ok = False
                        break
                    obs_seen_after.add(digest)
    else:
        observation_uniqueness_ok = True

    orig_chars = sum(len(_stable_json(e)) for e in raw_events)
    cond_chars = sum(len(_stable_json(e)) for e in condensed_events)
    tokens_saved_est = max(0, (orig_chars - cond_chars) // 4)

    return {
        "ok": True,
        "original_count": total,
        "condensed_count": len(condensed_events),
        "tokens_saved_est": tokens_saved_est,
        "dropped_indices": dropped_indices,
        "preserved_invariants": {
            "tool_call_matching": tool_call_matching_ok,
            "batch_atomicity": batch_atomicity_ok,
            "observation_uniqueness": observation_uniqueness_ok,
        },
        "events": condensed_events,
    }


# =============================================================================
# 3. Cron Expression Parser & Event Filter Evaluator
# =============================================================================


def _parse_cron_field(
    field_text: str,
    min_val: int,
    max_val: int,
    *,
    allow_sunday_seven: bool = False,
) -> Tuple[Set[int], bool]:
    """Parse one 5-field cron token into ``(matching_values, is_wildcard)``."""
    raw = field_text.strip()
    if not raw:
        raise ValueError("Empty cron field")

    is_wild = raw == "*"
    values: Set[int] = set()
    for part in raw.split(","):
        part = part.strip()
        if not part:
            raise ValueError(f"Empty list item in cron field {field_text!r}")

        step = 1
        if "/" in part:
            pieces = part.split("/")
            if len(pieces) != 2 or not pieces[1].isdigit():
                raise ValueError(f"Invalid step syntax in cron field {part!r}")
            step = int(pieces[1])
            if step <= 0:
                raise ValueError(f"Cron step must be > 0 in {part!r}")
            base = pieces[0]
        else:
            base = part

        if base == "*":
            start, end = min_val, max_val
        elif "-" in base:
            bounds = base.split("-")
            if len(bounds) != 2 or not bounds[0].isdigit() or not bounds[1].isdigit():
                raise ValueError(f"Invalid range syntax in cron field {part!r}")
            start, end = int(bounds[0]), int(bounds[1])
            if start < min_val or end > max_val or start > end:
                raise ValueError(f"Range {start}-{end} out of bounds [{min_val}, {max_val}]")
        else:
            if not base.isdigit():
                raise ValueError(f"Invalid integer token {part!r}")
            num = int(base)
            if num < min_val or num > max_val:
                raise ValueError(f"Value {num} out of bounds [{min_val}, {max_val}]")
            start = num
            end = max_val if "/" in part else num

        for val in range(start, end + 1, step):
            if allow_sunday_seven and val == 7:
                values.add(0)
            else:
                values.add(val)

    if not values:
        raise ValueError(f"Cron field {field_text!r} matched no values")
    return values, is_wild


def _compile_cron(expr: str) -> Dict[str, Any]:
    cleaned = " ".join(str(expr or "").strip().split())
    if not cleaned:
        raise ValueError("Cron expression cannot be empty")
    expanded = _CRON_MACROS.get(cleaned.lower(), cleaned)
    fields = expanded.split()
    if len(fields) != 5:
        raise ValueError(f"Cron expression must have exactly 5 fields (got {len(fields)}): {cleaned!r}")

    minutes, _ = _parse_cron_field(fields[0], 0, 59)
    hours, _ = _parse_cron_field(fields[1], 0, 23)
    doms, dom_wild = _parse_cron_field(fields[2], 1, 31)
    months, _ = _parse_cron_field(fields[3], 1, 12)
    dows, dow_wild = _parse_cron_field(fields[4], 0, 7, allow_sunday_seven=True)
    return {
        "expr": cleaned,
        "minutes": sorted(minutes),
        "hours": sorted(hours),
        "doms": doms,
        "dom_wild": dom_wild,
        "months": sorted(months),
        "dows": dows,
        "dow_wild": dow_wild,
    }


def validate_cron_expression(expr: str) -> Dict[str, Any]:
    """Validate a pure-stdlib 5-field cron expression."""
    cleaned = " ".join(str(expr or "").strip().split())
    try:
        _compile_cron(cleaned)
        return {"ok": True, "valid": True, "expr": cleaned, "error": None}
    except ValueError as exc:
        return {"ok": True, "valid": False, "expr": cleaned, "error": str(exc)}


def _cron_day_matches(spec: Dict[str, Any], dt: _dt.datetime) -> bool:
    cron_dow = (dt.weekday() + 1) % 7  # 0=Sunday .. 6=Saturday
    dom_ok = dt.day in spec["doms"]
    dow_ok = cron_dow in spec["dows"]
    if spec["dom_wild"] and spec["dow_wild"]:
        return True
    if spec["dom_wild"]:
        return dow_ok
    if spec["dow_wild"]:
        return dom_ok
    return dom_ok or dow_ok


def next_cron_run(expr: str, after_utc: Optional[Union[str, _dt.datetime]] = None) -> str:
    """Compute the next matching UTC execution timestamp (ISO-8601 ``Z``) for a 5-field cron."""
    spec = _compile_cron(expr)

    if after_utc is None:
        base = _dt.datetime.now(_dt.timezone.utc)
    elif isinstance(after_utc, _dt.datetime):
        base = after_utc.astimezone(_dt.timezone.utc) if after_utc.tzinfo else after_utc.replace(tzinfo=_dt.timezone.utc)
    else:
        raw = str(after_utc).strip()
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        parsed = _dt.datetime.fromisoformat(raw)
        base = parsed.astimezone(_dt.timezone.utc) if parsed.tzinfo else parsed.replace(tzinfo=_dt.timezone.utc)

    cursor = base.replace(second=0, microsecond=0) + _dt.timedelta(minutes=1)
    max_year = cursor.year + 5
    months_set = set(spec["months"])
    hours_set = set(spec["hours"])
    minutes_set = set(spec["minutes"])

    while cursor.year <= max_year:
        if cursor.month not in months_set:
            if cursor.month == 12:
                cursor = cursor.replace(year=cursor.year + 1, month=1, day=1, hour=0, minute=0)
            else:
                cursor = cursor.replace(month=cursor.month + 1, day=1, hour=0, minute=0)
            continue

        if not _cron_day_matches(spec, cursor):
            days_in_month = calendar.monthrange(cursor.year, cursor.month)[1]
            if cursor.day >= days_in_month:
                if cursor.month == 12:
                    cursor = cursor.replace(year=cursor.year + 1, month=1, day=1, hour=0, minute=0)
                else:
                    cursor = cursor.replace(month=cursor.month + 1, day=1, hour=0, minute=0)
            else:
                cursor = cursor.replace(day=cursor.day + 1, hour=0, minute=0)
            continue

        if cursor.hour not in hours_set:
            next_hours = [h for h in spec["hours"] if h > cursor.hour]
            if next_hours:
                cursor = cursor.replace(hour=next_hours[0], minute=spec["minutes"][0])
            else:
                cursor = (cursor + _dt.timedelta(days=1)).replace(hour=0, minute=0)
            continue

        if cursor.minute not in minutes_set:
            next_mins = [m for m in spec["minutes"] if m > cursor.minute]
            if next_mins:
                cursor = cursor.replace(minute=next_mins[0])
            else:
                cursor = (cursor + _dt.timedelta(hours=1)).replace(minute=0)
            continue

        return cursor.replace(second=0, microsecond=0).isoformat().replace("+00:00", "Z")

    raise ValueError(f"No matching cron execution time within 5 years for {expr!r}")


def _dot_lookup(payload: Any, path: str) -> Tuple[bool, Any]:
    cur = payload
    for seg in str(path).split("."):
        if isinstance(cur, dict) and seg in cur:
            cur = cur[seg]
        elif isinstance(cur, list) and seg.isdigit() and 0 <= int(seg) < len(cur):
            cur = cur[int(seg)]
        else:
            return False, None
    return True, cur


def _single_value_matches(actual: Any, expected: Any) -> bool:
    if isinstance(expected, str):
        if actual is None:
            return False
        act_str = str(actual)
        if any(ch in expected for ch in ("*", "?", "[")):
            return fnmatch.fnmatchcase(act_str, expected)
        return act_str == expected
    return actual == expected


def evaluate_event_filter(
    event_payload: Optional[Dict[str, Any]],
    filter_spec: Optional[Union[Dict[str, Any], str]],
) -> Dict[str, Any]:
    """Evaluate exact, ``fnmatch`` glob, list-membership, and dot-path filters against an event payload."""
    payload = event_payload if isinstance(event_payload, dict) else {}
    if filter_spec is None or filter_spec == "":
        return {"ok": True, "matched": True, "checks": []}

    spec: Any = filter_spec
    if isinstance(spec, str):
        stripped = spec.strip()
        if not stripped:
            return {"ok": True, "matched": True, "checks": []}
        try:
            spec = json.loads(stripped)
        except json.JSONDecodeError:
            return {
                "ok": False,
                "matched": False,
                "checks": [],
                "error": f"Invalid JSON filter specification: {filter_spec!r}",
            }

    if not isinstance(spec, dict):
        return {
            "ok": False,
            "matched": False,
            "checks": [],
            "error": "filter_spec must be a JSON object/dict",
        }

    checks: List[Dict[str, Any]] = []
    for path, expected in spec.items():
        found, actual = _dot_lookup(payload, str(path))
        if not found:
            matched = False
        elif isinstance(expected, (list, tuple, set)):
            exp_list = list(expected)
            if isinstance(actual, list):
                matched = any(
                    _single_value_matches(a_item, e_item)
                    for a_item in actual
                    for e_item in exp_list
                )
            else:
                matched = any(_single_value_matches(actual, e_item) for e_item in exp_list)
        elif isinstance(actual, list):
            matched = any(_single_value_matches(a_item, expected) for a_item in actual)
        else:
            matched = _single_value_matches(actual, expected)

        checks.append(
            {
                "path": str(path),
                "expected": expected,
                "actual": actual,
                "found": found,
                "matched": bool(matched),
            }
        )

    return {
        "ok": True,
        "matched": all(c["matched"] for c in checks),
        "checks": checks,
    }


# =============================================================================
# 4. SQLite WAL Automation Store, Best-Effort Phase Reporting & Scoped KV Store
# =============================================================================


def _connect_db(omni_home: Optional[Union[str, Path]] = None) -> sqlite3.Connection:
    db_path = _automation_db_path(omni_home)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=15.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS automations (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                trigger_type TEXT NOT NULL,
                schedule_or_filter TEXT NOT NULL,
                prompt_template TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1,
                tags_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS runs (
                run_id TEXT PRIMARY KEY,
                automation_id TEXT NOT NULL,
                status TEXT NOT NULL,
                phase_message TEXT NOT NULL DEFAULT '',
                event_payload_json TEXT,
                rendered_prompt TEXT NOT NULL DEFAULT '',
                summary TEXT NOT NULL DEFAULT '',
                critic_json TEXT,
                started_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                finished_at TEXT,
                FOREIGN KEY(automation_id) REFERENCES automations(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS kv_store (
                automation_id TEXT NOT NULL,
                key TEXT NOT NULL,
                value_json TEXT NOT NULL,
                expires_at REAL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (automation_id, key)
            );
            """
        )
        conn.commit()
    except Exception:
        conn.close()
        raise
    return conn


def _deserialize_schedule_or_filter(raw: str, trigger_type: str) -> Any:
    if trigger_type in ("webhook", "event"):
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, (dict, list)):
                return parsed
        except json.JSONDecodeError:
            pass
    return raw


def _row_to_automation(row: sqlite3.Row) -> Dict[str, Any]:
    ttype = str(row["trigger_type"])
    raw_sched = str(row["schedule_or_filter"])
    try:
        tags = json.loads(row["tags_json"] or "[]")
    except json.JSONDecodeError:
        tags = []
    rec: Dict[str, Any] = {
        "id": str(row["id"]),
        "automation_id": str(row["id"]),
        "name": str(row["name"]),
        "trigger_type": ttype,
        "schedule_or_filter": _deserialize_schedule_or_filter(raw_sched, ttype),
        "prompt_template": str(row["prompt_template"]),
        "enabled": bool(row["enabled"]),
        "tags": tags if isinstance(tags, list) else [],
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
    }
    if ttype == "cron":
        try:
            rec["next_run_utc"] = next_cron_run(raw_sched)
        except ValueError:
            rec["next_run_utc"] = None
    return rec


def _row_to_run(row: sqlite3.Row) -> Dict[str, Any]:
    event_payload = None
    if row["event_payload_json"]:
        try:
            event_payload = json.loads(row["event_payload_json"])
        except json.JSONDecodeError:
            event_payload = row["event_payload_json"]
    critic_result = None
    if row["critic_json"]:
        try:
            critic_result = json.loads(row["critic_json"])
        except json.JSONDecodeError:
            critic_result = None
    return {
        "run_id": str(row["run_id"]),
        "automation_id": str(row["automation_id"]),
        "status": str(row["status"]),
        "phase_message": str(row["phase_message"] or ""),
        "event_payload": event_payload,
        "rendered_prompt": str(row["rendered_prompt"] or ""),
        "summary": str(row["summary"] or ""),
        "critic_result": critic_result,
        "started_at": str(row["started_at"]),
        "updated_at": str(row["updated_at"]),
        "finished_at": row["finished_at"],
    }


def _render_prompt_template(template: str, event_payload: Optional[Dict[str, Any]]) -> str:
    text = str(template or "")
    if not isinstance(event_payload, dict) or not event_payload:
        return text

    def _replace(match: re.Match[str]) -> str:
        key_path = match.group(1).strip()
        found, val = _dot_lookup(event_payload, key_path)
        if not found:
            return match.group(0)
        return val if isinstance(val, str) else _stable_json(val)

    return re.sub(r"\{([A-Za-z0-9_.-]+)\}", _replace, text)


def automation_create(
    name: str,
    trigger_type: str,
    schedule_or_filter: Any,
    prompt_template: str,
    enabled: bool = True,
    tags: Optional[Sequence[str]] = None,
    *,
    omni_home: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Create and persist an automation rule in SQLite WAL storage."""
    clean_name = str(name or "").strip()
    if not clean_name:
        return {"ok": False, "error": "Automation name cannot be empty"}

    clean_type = str(trigger_type or "").strip().lower()
    if clean_type not in TRIGGER_TYPES:
        return {
            "ok": False,
            "error": f"Invalid trigger_type {trigger_type!r}. Allowed: {', '.join(TRIGGER_TYPES)}",
        }

    next_run_utc: Optional[str] = None
    if clean_type == "cron":
        cron_str = str(schedule_or_filter or "").strip()
        v = validate_cron_expression(cron_str)
        if not v["valid"]:
            return {"ok": False, "error": f"Invalid cron expression: {v['error']}", "valid": False}
        next_run_utc = next_cron_run(cron_str)
        stored_sched = v["expr"]
    elif isinstance(schedule_or_filter, (dict, list)):
        stored_sched = json.dumps(schedule_or_filter, ensure_ascii=False)
    else:
        stored_sched = str(schedule_or_filter or "")

    clean_tags = [str(t).strip() for t in (tags or ()) if str(t).strip()]
    auto_id = f"auto-{secrets.token_hex(6)}"
    now = _utc_now_iso()

    conn = _connect_db(omni_home)
    try:
        conn.execute(
            """
            INSERT INTO automations (
                id, name, trigger_type, schedule_or_filter, prompt_template,
                enabled, tags_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                auto_id,
                clean_name,
                clean_type,
                stored_sched,
                str(prompt_template or ""),
                1 if enabled else 0,
                json.dumps(clean_tags, ensure_ascii=False),
                now,
                now,
            ),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM automations WHERE id = ?", (auto_id,)).fetchone()
        rec = _row_to_automation(row) if row is not None else {}
    finally:
        conn.close()

    if next_run_utc is not None:
        rec["next_run_utc"] = next_run_utc

    return {
        "ok": True,
        "id": auto_id,
        "automation_id": auto_id,
        "automation": rec,
    }


def automation_list(
    enabled_only: bool = False,
    *,
    omni_home: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """List saved automations newest-first."""
    conn = _connect_db(omni_home)
    try:
        if enabled_only:
            rows = conn.execute(
                "SELECT * FROM automations WHERE enabled = 1 ORDER BY created_at DESC, rowid DESC"
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM automations ORDER BY created_at DESC, rowid DESC"
            ).fetchall()
        items = [_row_to_automation(r) for r in rows]
    finally:
        conn.close()

    return {
        "ok": True,
        "enabled_only": bool(enabled_only),
        "count": len(items),
        "automations": items,
    }


def automation_get(
    automation_id: str,
    *,
    omni_home: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Fetch a single automation by ID."""
    clean_id = str(automation_id or "").strip()
    conn = _connect_db(omni_home)
    try:
        row = conn.execute("SELECT * FROM automations WHERE id = ?", (clean_id,)).fetchone()
        if row is None:
            return {"ok": False, "found": False, "error": f"Automation not found: {clean_id}"}
        rec = _row_to_automation(row)
    finally:
        conn.close()

    return {"ok": True, "found": True, "automation": rec}


def automation_trigger(
    automation_id: str,
    event_payload: Optional[Dict[str, Any]] = None,
    dry_run: bool = False,
    *,
    omni_home: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Trigger an automation, evaluating any event/webhook filter and creating a RUNNING run."""
    clean_id = str(automation_id or "").strip()
    payload = event_payload if isinstance(event_payload, dict) else {}

    conn = _connect_db(omni_home)
    try:
        row = conn.execute("SELECT * FROM automations WHERE id = ?", (clean_id,)).fetchone()
        if row is None:
            return {"ok": False, "error": f"Automation not found: {clean_id}"}
        auto = _row_to_automation(row)

        if not auto["enabled"]:
            return {
                "ok": False,
                "error": f"Automation {clean_id!r} is disabled",
                "automation_id": clean_id,
                "enabled": False,
            }

        filter_result: Optional[Dict[str, Any]] = None
        if auto["trigger_type"] in ("webhook", "event"):
            filter_spec = auto["schedule_or_filter"]
            if isinstance(filter_spec, dict) or (isinstance(filter_spec, str) and filter_spec.strip().startswith("{")):
                filter_result = evaluate_event_filter(payload, filter_spec)
                if not filter_result.get("matched", False):
                    if dry_run:
                        return {
                            "ok": True,
                            "dry_run": True,
                            "triggered": False,
                            "matched": False,
                            "status": "SKIPPED",
                            "automation_id": clean_id,
                            "filter_result": filter_result,
                        }
                    skip_run_id = f"run-{secrets.token_hex(6)}"
                    now = _utc_now_iso()
                    conn.execute(
                        """
                        INSERT INTO runs (
                            run_id, automation_id, status, phase_message, event_payload_json,
                            rendered_prompt, summary, critic_json, started_at, updated_at, finished_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            skip_run_id,
                            clean_id,
                            "SKIPPED",
                            "Event filter did not match.",
                            json.dumps(payload, ensure_ascii=False),
                            "",
                            "Skipped because event filter did not match.",
                            None,
                            now,
                            now,
                            now,
                        ),
                    )
                    conn.commit()
                    return {
                        "ok": True,
                        "dry_run": False,
                        "triggered": False,
                        "matched": False,
                        "run_id": skip_run_id,
                        "automation_id": clean_id,
                        "status": "SKIPPED",
                        "filter_result": filter_result,
                    }

        rendered_prompt = _render_prompt_template(auto["prompt_template"], payload)
        if dry_run:
            return {
                "ok": True,
                "dry_run": True,
                "triggered": True,
                "matched": True,
                "status": "DRY_RUN",
                "automation_id": clean_id,
                "rendered_prompt": rendered_prompt,
                "filter_result": filter_result,
            }

        run_id = f"run-{secrets.token_hex(6)}"
        now = _utc_now_iso()
        conn.execute(
            """
            INSERT INTO runs (
                run_id, automation_id, status, phase_message, event_payload_json,
                rendered_prompt, summary, critic_json, started_at, updated_at, finished_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                run_id,
                clean_id,
                "RUNNING",
                "Started",
                json.dumps(payload, ensure_ascii=False),
                rendered_prompt,
                "",
                None,
                now,
                now,
                None,
            ),
        )
        conn.commit()
        return {
            "ok": True,
            "dry_run": False,
            "triggered": True,
            "matched": True,
            "run_id": run_id,
            "automation_id": clean_id,
            "status": "RUNNING",
            "rendered_prompt": rendered_prompt,
            "filter_result": filter_result,
            "started_at": now,
        }
    finally:
        conn.close()


def run_report_phase(
    run_id: str,
    phase_message: str,
    *,
    omni_home: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Best-effort cosmetic phase update while run is PENDING/RUNNING; returns HTTP-like 409 on terminal runs."""
    clean_id = str(run_id or "").strip()
    conn = _connect_db(omni_home)
    try:
        row = conn.execute("SELECT status FROM runs WHERE run_id = ?", (clean_id,)).fetchone()
        if row is None:
            return {
                "ok": False,
                "status_code": 404,
                "error": "run_not_found",
                "run_id": clean_id,
            }

        current_status = str(row["status"]).upper()
        if current_status in TERMINAL_RUN_STATUSES:
            return {
                "ok": False,
                "status_code": 409,
                "error": "terminal_run",
                "run_id": clean_id,
                "status": current_status,
            }

        now = _utc_now_iso()
        msg = str(phase_message or "")
        conn.execute(
            "UPDATE runs SET phase_message = ?, updated_at = ? WHERE run_id = ?",
            (msg, now, clean_id),
        )
        conn.commit()
        return {
            "ok": True,
            "status_code": 200,
            "run_id": clean_id,
            "status": current_status,
            "phase_message": msg,
            "updated_at": now,
        }
    finally:
        conn.close()


def run_finish(
    run_id: str,
    status: str,
    summary: str = "",
    critic_result: Optional[Dict[str, Any]] = None,
    *,
    omni_home: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Transition an automation run to a terminal status (COMPLETED/FAILED/CANCELLED/SKIPPED)."""
    clean_id = str(run_id or "").strip()
    clean_status = str(status or "").strip().upper()
    if clean_status not in TERMINAL_RUN_STATUSES:
        return {
            "ok": False,
            "error": f"Invalid terminal status {status!r}. Allowed: {', '.join(TERMINAL_RUN_STATUSES)}",
        }

    conn = _connect_db(omni_home)
    try:
        row = conn.execute("SELECT status FROM runs WHERE run_id = ?", (clean_id,)).fetchone()
        if row is None:
            return {"ok": False, "status_code": 404, "error": "run_not_found", "run_id": clean_id}

        now = _utc_now_iso()
        critic_json = json.dumps(critic_result, ensure_ascii=False) if critic_result is not None else None
        conn.execute(
            """
            UPDATE runs
            SET status = ?, summary = ?, critic_json = ?, updated_at = ?, finished_at = ?
            WHERE run_id = ?
            """,
            (clean_status, str(summary or ""), critic_json, now, now, clean_id),
        )
        conn.commit()
        return {
            "ok": True,
            "run_id": clean_id,
            "status": clean_status,
            "summary": str(summary or ""),
            "critic_result": critic_result,
            "finished_at": now,
        }
    finally:
        conn.close()


def run_list(
    automation_id: Optional[str] = None,
    limit: int = 20,
    *,
    omni_home: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """List automation runs newest-first."""
    cap = max(1, min(500, int(limit)))
    conn = _connect_db(omni_home)
    try:
        if automation_id is not None and str(automation_id).strip():
            rows = conn.execute(
                "SELECT * FROM runs WHERE automation_id = ? ORDER BY started_at DESC, rowid DESC LIMIT ?",
                (str(automation_id).strip(), cap),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM runs ORDER BY started_at DESC, rowid DESC LIMIT ?",
                (cap,),
            ).fetchall()
        items = [_row_to_run(r) for r in rows]
    finally:
        conn.close()

    return {
        "ok": True,
        "automation_id": automation_id,
        "count": len(items),
        "runs": items,
    }


# -----------------------------------------------------------------------------
# Scoped Per-Automation KV Store (Composite PK: (automation_id, key))
# -----------------------------------------------------------------------------


def kv_set(
    automation_id: str,
    key: str,
    value: Any,
    ttl_seconds: Optional[float] = None,
    *,
    omni_home: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Store a JSON-serializable value scoped to ``(automation_id, key)`` with optional TTL."""
    aid = str(automation_id or "").strip()
    k = str(key or "").strip()
    if not aid or not k:
        return {"ok": False, "error": "Both automation_id and key are required"}

    expires_at: Optional[float] = None
    if ttl_seconds is not None:
        expires_at = time.time() + float(ttl_seconds)

    now = _utc_now_iso()
    encoded = json.dumps(value, ensure_ascii=False)
    conn = _connect_db(omni_home)
    try:
        conn.execute(
            """
            INSERT OR REPLACE INTO kv_store (automation_id, key, value_json, expires_at, updated_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (aid, k, encoded, expires_at, now),
        )
        conn.commit()
    finally:
        conn.close()

    return {
        "ok": True,
        "automation_id": aid,
        "key": k,
        "value": value,
        "ttl_seconds": ttl_seconds,
        "expires_at": expires_at,
        "updated_at": now,
    }


def kv_get(
    automation_id: str,
    key: str,
    *,
    omni_home: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Read a scoped KV entry, automatically expiring and deleting TTL-expired keys."""
    aid = str(automation_id or "").strip()
    k = str(key or "").strip()
    if not aid or not k:
        return {"ok": False, "error": "Both automation_id and key are required"}

    conn = _connect_db(omni_home)
    try:
        row = conn.execute(
            "SELECT value_json, expires_at, updated_at FROM kv_store WHERE automation_id = ? AND key = ?",
            (aid, k),
        ).fetchone()
        if row is None:
            return {
                "ok": True,
                "found": False,
                "expired": False,
                "automation_id": aid,
                "key": k,
                "value": None,
            }

        exp = row["expires_at"]
        if exp is not None and time.time() >= float(exp):
            conn.execute(
                "DELETE FROM kv_store WHERE automation_id = ? AND key = ?",
                (aid, k),
            )
            conn.commit()
            return {
                "ok": True,
                "found": False,
                "expired": True,
                "automation_id": aid,
                "key": k,
                "value": None,
            }

        val = json.loads(row["value_json"])
        return {
            "ok": True,
            "found": True,
            "expired": False,
            "automation_id": aid,
            "key": k,
            "value": val,
            "expires_at": exp,
            "updated_at": str(row["updated_at"]),
        }
    finally:
        conn.close()


def kv_delete(
    automation_id: str,
    key: str,
    *,
    omni_home: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Delete a scoped KV entry."""
    aid = str(automation_id or "").strip()
    k = str(key or "").strip()
    conn = _connect_db(omni_home)
    try:
        cur = conn.execute(
            "DELETE FROM kv_store WHERE automation_id = ? AND key = ?",
            (aid, k),
        )
        conn.commit()
        deleted = cur.rowcount > 0
    finally:
        conn.close()

    return {"ok": True, "automation_id": aid, "key": k, "deleted": deleted}


def kv_list(
    automation_id: str,
    prefix: str = "",
    *,
    omni_home: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """List non-expired keys scoped strictly to ``automation_id`` with optional key prefix."""
    aid = str(automation_id or "").strip()
    pref = str(prefix or "")
    now_epoch = time.time()
    conn = _connect_db(omni_home)
    try:
        conn.execute(
            "DELETE FROM kv_store WHERE automation_id = ? AND expires_at IS NOT NULL AND expires_at <= ?",
            (aid, now_epoch),
        )
        conn.commit()
        rows = conn.execute(
            "SELECT key, value_json, expires_at, updated_at FROM kv_store WHERE automation_id = ? ORDER BY key ASC",
            (aid,),
        ).fetchall()
        items: List[Dict[str, Any]] = []
        for r in rows:
            k = str(r["key"])
            if pref and not k.startswith(pref):
                continue
            items.append(
                {
                    "key": k,
                    "value": json.loads(r["value_json"]),
                    "expires_at": r["expires_at"],
                    "updated_at": str(r["updated_at"]),
                }
            )
    finally:
        conn.close()

    return {
        "ok": True,
        "automation_id": aid,
        "prefix": pref,
        "count": len(items),
        "keys": [item["key"] for item in items],
        "items": items,
    }


def kv_increment(
    automation_id: str,
    key: str,
    delta: Union[int, float] = 1,
    *,
    omni_home: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Atomically increment a numeric counter in the scoped KV store."""
    aid = str(automation_id or "").strip()
    k = str(key or "").strip()
    if not aid or not k:
        return {"ok": False, "error": "Both automation_id and key are required"}

    now_epoch = time.time()
    now_iso = _utc_now_iso()
    conn = _connect_db(omni_home)
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT value_json, expires_at FROM kv_store WHERE automation_id = ? AND key = ?",
            (aid, k),
        ).fetchone()
        expires_at: Optional[float] = None
        current: Union[int, float] = 0
        if row is not None:
            exp = row["expires_at"]
            if exp is None or now_epoch < float(exp):
                parsed = json.loads(row["value_json"])
                if isinstance(parsed, bool) or not isinstance(parsed, (int, float)):
                    conn.rollback()
                    return {"ok": False, "error": f"KV key {k!r} is not numeric"}
                current = parsed
                expires_at = exp

        new_val = current + delta
        conn.execute(
            """
            INSERT OR REPLACE INTO kv_store (automation_id, key, value_json, expires_at, updated_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (aid, k, json.dumps(new_val), expires_at, now_iso),
        )
        conn.commit()
    finally:
        conn.close()

    return {
        "ok": True,
        "automation_id": aid,
        "key": k,
        "delta": delta,
        "value": new_val,
    }


def kv_queue_push(
    automation_id: str,
    key: str,
    item: Any,
    *,
    omni_home: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Push an item to the tail of a FIFO JSON queue in the scoped KV store."""
    aid = str(automation_id or "").strip()
    k = str(key or "").strip()
    if not aid or not k:
        return {"ok": False, "error": "Both automation_id and key are required"}

    now_epoch = time.time()
    now_iso = _utc_now_iso()
    conn = _connect_db(omni_home)
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT value_json, expires_at FROM kv_store WHERE automation_id = ? AND key = ?",
            (aid, k),
        ).fetchone()
        queue: List[Any] = []
        expires_at: Optional[float] = None
        if row is not None:
            exp = row["expires_at"]
            if exp is None or now_epoch < float(exp):
                parsed = json.loads(row["value_json"])
                if not isinstance(parsed, list):
                    conn.rollback()
                    return {"ok": False, "error": f"KV key {k!r} is not a JSON list queue"}
                queue = parsed
                expires_at = exp

        queue.append(item)
        conn.execute(
            """
            INSERT OR REPLACE INTO kv_store (automation_id, key, value_json, expires_at, updated_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (aid, k, json.dumps(queue, ensure_ascii=False), expires_at, now_iso),
        )
        conn.commit()
        q_len = len(queue)
    finally:
        conn.close()

    return {
        "ok": True,
        "automation_id": aid,
        "key": k,
        "item": item,
        "length": q_len,
    }


def kv_queue_pop(
    automation_id: str,
    key: str,
    *,
    omni_home: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Pop the oldest item (FIFO) from a JSON queue in the scoped KV store."""
    aid = str(automation_id or "").strip()
    k = str(key or "").strip()
    if not aid or not k:
        return {"ok": False, "error": "Both automation_id and key are required"}

    now_epoch = time.time()
    now_iso = _utc_now_iso()
    conn = _connect_db(omni_home)
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT value_json, expires_at FROM kv_store WHERE automation_id = ? AND key = ?",
            (aid, k),
        ).fetchone()
        if row is None:
            conn.commit()
            return {"ok": True, "automation_id": aid, "key": k, "empty": True, "item": None, "length": 0}

        exp = row["expires_at"]
        if exp is not None and now_epoch >= float(exp):
            conn.execute("DELETE FROM kv_store WHERE automation_id = ? AND key = ?", (aid, k))
            conn.commit()
            return {"ok": True, "automation_id": aid, "key": k, "empty": True, "item": None, "length": 0}

        parsed = json.loads(row["value_json"])
        if not isinstance(parsed, list):
            conn.rollback()
            return {"ok": False, "error": f"KV key {k!r} is not a JSON list queue"}

        if not parsed:
            conn.commit()
            return {"ok": True, "automation_id": aid, "key": k, "empty": True, "item": None, "length": 0}

        popped = parsed.pop(0)
        conn.execute(
            """
            INSERT OR REPLACE INTO kv_store (automation_id, key, value_json, expires_at, updated_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (aid, k, json.dumps(parsed, ensure_ascii=False), exp, now_iso),
        )
        conn.commit()
        remaining = len(parsed)
    finally:
        conn.close()

    return {
        "ok": True,
        "automation_id": aid,
        "key": k,
        "empty": False,
        "item": popped,
        "length": remaining,
    }


# =============================================================================
# 5. Deterministic Critic & Iterative Refinement Gate
# =============================================================================


def evaluate_critic(
    diff_text: str = "",
    tests_passed: bool = True,
    syntax_errors: int = 0,
    secret_hits: int = 0,
    max_iterations: int = 3,
    iteration: int = 1,
    success_threshold: float = 0.7,
) -> Dict[str, Any]:
    """Score a candidate patch/iteration deterministically and decide whether to retry."""
    score = 1.0
    failures: List[str] = []

    syn_cnt = max(0, int(syntax_errors))
    sec_cnt = max(0, int(secret_hits))
    cur_iter = max(1, int(iteration))
    max_iter = max(1, int(max_iterations))
    thresh = max(0.0, min(1.0, float(success_threshold)))

    if not tests_passed:
        score -= 0.45
        failures.append("tests_failed: Automated test verification did not pass.")

    if syn_cnt > 0:
        score -= min(0.50, 0.35 * syn_cnt)
        failures.append(f"syntax_errors: {syn_cnt} syntax/compile error(s) detected.")

    if sec_cnt > 0:
        score -= min(0.65, 0.50 * sec_cnt)
        failures.append(f"secret_hits: {sec_cnt} potential secret/credential finding(s) detected.")

    diff_str = str(diff_text or "")
    if diff_str:
        added_lines = [
            ln[1:]
            for ln in diff_str.splitlines()
            if ln.startswith("+") and not ln.startswith("+++")
        ]
        added_blob = "\n".join(added_lines) if added_lines else diff_str
        if re.search(r"^(?:<<<<<<<|=======|>>>>>>>)", added_blob, re.MULTILINE):
            score -= 0.25
            failures.append("merge_conflict_markers: Unresolved git conflict markers present in diff.")
        if re.search(r"\b(?:breakpoint\s*\(|pdb\.set_trace\s*\()", added_blob):
            score -= 0.10
            failures.append("debug_artifact: Interactive debugger breakpoint added in diff.")
        if re.search(r"(?i)\bNODE_TLS_REJECT_UNAUTHORIZED\s*=\s*[\"']?0[\"']?", added_blob):
            score -= 0.20
            failures.append("unsafe_tls_disable: TLS certificate verification disabled in diff.")

    score = round(max(0.0, min(1.0, score)), 4)
    passed = score >= thresh
    should_retry = (score < thresh) and (cur_iter < max_iter)

    refinement_prompt = ""
    if should_retry:
        bullet_list = "\n".join(f"- {item}" for item in failures) if failures else "- Score below acceptance threshold."
        refinement_prompt = (
            f"Refinement iteration {cur_iter + 1}/{max_iter} (previous score {score:.2f} < threshold {thresh:.2f}).\n"
            f"Address every failing check before re-submitting:\n{bullet_list}\n"
            f"Re-run compilation, tests, and secret scanning to confirm score >= {thresh:.2f}."
        )

    return {
        "ok": True,
        "score": score,
        "passed": passed,
        "should_retry": should_retry,
        "iteration": cur_iter,
        "max_iterations": max_iter,
        "success_threshold": thresh,
        "failures": failures,
        "refinement_prompt": refinement_prompt,
    }


# =============================================================================
# 6. Agent Client Protocol (ACP) Registry & JSON-RPC 2.0 Envelopes
# =============================================================================


def discover_acp_agents() -> Dict[str, Any]:
    """Probe local PATH for registered ACP-compatible coding agents."""
    agents: List[Dict[str, Any]] = []
    for agent_id, spec in ACP_AGENT_REGISTRY.items():
        resolved_binary: Optional[str] = None
        matched_cmd: Optional[str] = None
        for cmd in spec["binaries"]:
            found = shutil.which(cmd)
            if found:
                resolved_binary = found
                matched_cmd = cmd
                break
        agents.append(
            {
                "id": agent_id,
                "name": spec["name"],
                "binaries": list(spec["binaries"]),
                "matched_command": matched_cmd,
                "resolved_binary": resolved_binary,
                "installed": resolved_binary is not None,
                "transport": spec["transport"],
                "protocol": spec["protocol"],
                "capabilities": list(spec["capabilities"]),
            }
        )

    installed_count = sum(1 for a in agents if a["installed"])
    return {
        "ok": True,
        "protocol": "acp-jsonrpc-2.0",
        "total": len(agents),
        "installed_count": installed_count,
        "agents": agents,
    }


def build_acp_initialize_request(
    client_name: str = "omni-suite",
    client_version: str = "1.7.0",
    *,
    request_id: Union[int, str] = 1,
) -> Dict[str, Any]:
    """Build an ACP JSON-RPC 2.0 ``initialize`` request envelope."""
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "method": "initialize",
        "params": {
            "protocolVersion": 1,
            "clientInfo": {
                "name": str(client_name or "omni-suite"),
                "version": str(client_version or "1.7.0"),
            },
            "clientCapabilities": {
                "fs": {"readTextFile": True, "writeTextFile": True},
                "terminal": True,
            },
        },
    }


def build_acp_prompt_request(
    session_id: str,
    prompt_text: str,
    *,
    request_id: Union[int, str] = 2,
) -> Dict[str, Any]:
    """Build an ACP JSON-RPC 2.0 ``session/prompt`` request envelope."""
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "method": "session/prompt",
        "params": {
            "sessionId": str(session_id),
            "prompt": [{"type": "text", "text": str(prompt_text)}],
        },
    }


# =============================================================================
# 7. Universal Extension Manifest Validator
# =============================================================================


def _parse_markdown_frontmatter(text: str) -> Tuple[Dict[str, Any], List[str]]:
    errors: List[str] = []
    lines = text.lstrip("\ufeff").splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, ["Missing opening YAML frontmatter delimiter '---'"]
    closing_idx: Optional[int] = None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            closing_idx = i
            break
    if closing_idx is None:
        return {}, ["Missing closing YAML frontmatter delimiter '---'"]

    meta: Dict[str, Any] = {}
    for raw in lines[1:closing_idx]:
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        m = _FRONTMATTER_KEY_RE.match(raw)
        if not m:
            continue
        key = m.group(1).strip()
        val = m.group(2).strip()
        if len(val) >= 2 and ((val[0] == '"' and val[-1] == '"') or (val[0] == "'" and val[-1] == "'")):
            val = val[1:-1].strip()
        elif val.startswith("[") and val.endswith("]"):
            inner = val[1:-1].strip()
            meta[key] = [
                item.strip().strip("'\"")
                for item in inner.split(",")
                if item.strip().strip("'\"")
            ]
            continue
        meta[key] = val
    return meta, errors


def _infer_extension_kind(data: Dict[str, Any], source_path: Optional[Path] = None) -> str:
    if source_path is not None and source_path.name.lower() == "skill.md":
        return "skill"
    if "schemaVersion" in data or "entrypoint" in data or "routes" in data:
        return "canvas_app"
    if "trigger" in data or "trigger_type" in data:
        return "automation"
    if "version" in data and "name" in data:
        return "plugin"
    if "name" in data and "description" in data:
        return "skill"
    return "unknown"


def validate_extension_manifest(
    manifest: Union[Path, str, Dict[str, Any]],
    kind: str = "auto",
) -> Dict[str, Any]:
    """Validate skill, plugin, canvas_app, or automation extension manifests."""
    errors: List[str] = []
    warnings: List[str] = []
    req_kind = str(kind or "auto").strip().lower()
    source_path: Optional[Path] = None
    data: Dict[str, Any] = {}

    if isinstance(manifest, dict):
        data = manifest
    elif isinstance(manifest, (Path, str)):
        p = Path(manifest).expanduser()
        if p.is_dir():
            for cand in ("SKILL.md", "plugin.json", "canvas-app.json", "automation.json", "manifest.json"):
                if (p / cand).is_file():
                    p = p / cand
                    break
        if not p.is_file():
            return {
                "ok": True,
                "kind": req_kind,
                "valid": False,
                "errors": [f"Manifest path not found: {manifest}"],
                "warnings": [],
                "summary": {},
            }
        source_path = p
        raw_text = p.read_text(encoding="utf-8", errors="replace")
        if p.suffix.lower() == ".md":
            data, fm_errors = _parse_markdown_frontmatter(raw_text)
            errors.extend(fm_errors)
            if req_kind == "auto":
                req_kind = "skill"
        else:
            try:
                loaded = json.loads(raw_text)
                if not isinstance(loaded, dict):
                    errors.append("Manifest JSON root must be an object")
                else:
                    data = loaded
            except json.JSONDecodeError as exc:
                errors.append(f"Invalid JSON manifest: {exc}")
    else:
        return {
            "ok": True,
            "kind": req_kind,
            "valid": False,
            "errors": ["Manifest must be a dict, Path, or path string"],
            "warnings": [],
            "summary": {},
        }

    detected_kind = _infer_extension_kind(data, source_path) if req_kind == "auto" else req_kind
    summary: Dict[str, Any] = {}

    if detected_kind == "skill":
        name = str(data.get("name") or "").strip()
        desc = str(data.get("description") or "").strip()
        if not name:
            errors.append("Skill manifest missing required frontmatter field 'name'")
        elif not _SKILL_SLUG_RE.match(name):
            warnings.append(f"Skill name {name!r} is not lowercase kebab-case")
        if not desc:
            errors.append("Skill manifest missing required frontmatter field 'description'")
        elif len(desc) > 300:
            warnings.append("Skill description exceeds 300 characters")
        summary = {"name": name, "description": desc, "triggers": data.get("triggers", [])}

    elif detected_kind == "plugin":
        name = str(data.get("name") or "").strip()
        version = str(data.get("version") or "").strip()
        desc = str(data.get("description") or "").strip()
        if not name:
            errors.append("Plugin manifest missing required field 'name'")
        if not version:
            errors.append("Plugin manifest missing required field 'version'")
        elif not _SEMVER_RE.match(version):
            warnings.append(f"Plugin version {version!r} does not follow semver (X.Y.Z)")
        if not desc:
            errors.append("Plugin manifest missing required field 'description'")
        summary = {"name": name, "version": version, "description": desc}

    elif detected_kind == "canvas_app":
        schema_ver = data.get("schemaVersion")
        app_id = str(data.get("id") or "").strip()
        name = str(data.get("name") or "").strip()
        entrypoint = str(data.get("entrypoint") or "").strip()
        routes = data.get("routes")
        if schema_ver != 1:
            errors.append(f"canvas_app manifest requires schemaVersion == 1 (got {schema_ver!r})")
        if not app_id:
            errors.append("canvas_app manifest missing required field 'id'")
        if not name:
            errors.append("canvas_app manifest missing required field 'name'")
        if not entrypoint:
            errors.append("canvas_app manifest missing required field 'entrypoint'")
        if not isinstance(routes, (list, dict)) or len(routes) == 0:
            errors.append("canvas_app manifest requires non-empty 'routes' list or object")
        summary = {
            "schemaVersion": schema_ver,
            "id": app_id,
            "name": name,
            "entrypoint": entrypoint,
            "route_count": len(routes) if isinstance(routes, (list, dict)) else 0,
        }

    elif detected_kind == "automation":
        auto_id = str(data.get("id") or "").strip()
        name = str(data.get("name") or "").strip()
        trigger = data.get("trigger")
        prompt = data.get("prompt")
        setup = data.get("setup")
        if not auto_id:
            errors.append("automation manifest missing required field 'id'")
        if not name:
            errors.append("automation manifest missing required field 'name'")
        if not trigger:
            errors.append("automation manifest missing required field 'trigger'")
        elif isinstance(trigger, dict) and str(trigger.get("type") or "").lower() == "cron":
            cron_expr = str(trigger.get("schedule") or trigger.get("cron") or "").strip()
            if cron_expr:
                v = validate_cron_expression(cron_expr)
                if not v["valid"]:
                    errors.append(f"Invalid cron schedule in automation trigger: {v['error']}")
        if not prompt and not setup:
            errors.append("automation manifest requires 'prompt' or 'setup'")
        summary = {
            "id": auto_id,
            "name": name,
            "has_trigger": bool(trigger),
            "has_prompt": bool(prompt),
            "has_setup": bool(setup),
        }

    else:
        errors.append(
            f"Unsupported or undetectable extension kind {detected_kind!r}. "
            "Supported: skill, plugin, canvas_app, automation"
        )

    return {
        "ok": True,
        "kind": detected_kind,
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "summary": summary,
    }


# =============================================================================
# 8. CLI Entrypoint (`omni-auto`)
# =============================================================================


def _load_json_arg(raw_json: Optional[str], file_path: Optional[str], default: Any = None) -> Any:
    if file_path:
        text = Path(file_path).expanduser().read_text(encoding="utf-8", errors="replace")
        return json.loads(text)
    if raw_json is not None and str(raw_json).strip():
        return json.loads(raw_json)
    return default


def _build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output.")
    common.add_argument("--omni-home", default=None, dest="omni_home", help="Override OMNI_HOME directory.")

    parser = argparse.ArgumentParser(
        prog="omni-auto",
        parents=[common],
        description="Omni Suite v1.7.0 automation, stuck detector, condenser, KV store, critic, ACP & manifest CLI.",
    )
    sub = parser.add_subparsers(dest="command")

    # stuck-check
    p_stuck = sub.add_parser("stuck-check", parents=[common], help="Run 5-pattern stuck loop detector on events.")
    p_stuck.add_argument("--events-json", default=None, dest="events_json")
    p_stuck.add_argument("--events-file", default=None, dest="events_file")
    p_stuck.add_argument("--thresholds-json", default=None, dest="thresholds_json")

    # condense
    p_cond = sub.add_parser("condense", parents=[common], help="Run atomic event-view condenser.")
    p_cond.add_argument("--events-json", default=None, dest="events_json")
    p_cond.add_argument("--events-file", default=None, dest="events_file")
    p_cond.add_argument("--keep-last", type=int, default=8, dest="keep_last")
    p_cond.add_argument("--no-dedup", action="store_true", dest="no_dedup")

    # create
    p_create = sub.add_parser("create", parents=[common], help="Create an automation rule.")
    p_create.add_argument("--name", required=True)
    p_create.add_argument("--trigger-type", choices=list(TRIGGER_TYPES), default="manual", dest="trigger_type")
    p_create.add_argument("--schedule", default="", help="Cron expression or raw filter string.")
    p_create.add_argument("--filter-json", default=None, dest="filter_json", help="JSON event filter spec.")
    p_create.add_argument("--prompt", required=True, dest="prompt_template")
    p_create.add_argument("--disabled", action="store_true")
    p_create.add_argument("--tags", nargs="*", default=[])

    # list
    p_list = sub.add_parser("list", parents=[common], help="List automations.")
    p_list.add_argument("--enabled-only", action="store_true", dest="enabled_only")

    # trigger
    p_trig = sub.add_parser("trigger", parents=[common], help="Trigger an automation.")
    p_trig.add_argument("automation_id")
    p_trig.add_argument("--event-json", default=None, dest="event_json")
    p_trig.add_argument("--dry-run", action="store_true", dest="dry_run")

    # phase
    p_phase = sub.add_parser("phase", parents=[common], help="Report best-effort phase on an active run.")
    p_phase.add_argument("run_id")
    p_phase.add_argument("message")

    # finish
    p_fin = sub.add_parser("finish", parents=[common], help="Finish an automation run.")
    p_fin.add_argument("run_id")
    p_fin.add_argument("--status", choices=list(TERMINAL_RUN_STATUSES), default="COMPLETED")
    p_fin.add_argument("--summary", default="")
    p_fin.add_argument("--critic-json", default=None, dest="critic_json")

    # runs
    p_runs = sub.add_parser("runs", parents=[common], help="List automation runs.")
    p_runs.add_argument("--automation-id", default=None, dest="automation_id")
    p_runs.add_argument("--limit", type=int, default=20)

    # kv
    p_kv = sub.add_parser("kv", parents=[common], help="Scoped per-automation KV store operations.")
    p_kv.add_argument("action", choices=["set", "get", "delete", "list", "increment", "push", "pop"])
    p_kv.add_argument("--automation-id", required=True, dest="automation_id")
    p_kv.add_argument("--key", default="")
    p_kv.add_argument("--value", default=None)
    p_kv.add_argument("--value-json", default=None, dest="value_json")
    p_kv.add_argument("--ttl", type=float, default=None)
    p_kv.add_argument("--prefix", default="")
    p_kv.add_argument("--delta", type=float, default=1.0)

    # critic
    p_crit = sub.add_parser("critic", parents=[common], help="Run deterministic critic refinement gate.")
    p_crit.add_argument("--diff", default="")
    p_crit.add_argument("--diff-file", default=None, dest="diff_file")
    p_crit.add_argument("--tests-failed", action="store_true", dest="tests_failed")
    p_crit.add_argument("--syntax-errors", type=int, default=0, dest="syntax_errors")
    p_crit.add_argument("--secret-hits", type=int, default=0, dest="secret_hits")
    p_crit.add_argument("--iteration", type=int, default=1)
    p_crit.add_argument("--max-iterations", type=int, default=3, dest="max_iterations")
    p_crit.add_argument("--threshold", type=float, default=0.7)

    # acp
    p_acp = sub.add_parser("acp", parents=[common], help="Discover ACP agents or emit JSON-RPC 2.0 envelopes.")
    p_acp.add_argument("--init-envelope", action="store_true", dest="init_envelope")
    p_acp.add_argument("--prompt-envelope", action="store_true", dest="prompt_envelope")
    p_acp.add_argument("--session-id", default="sess-1", dest="session_id")
    p_acp.add_argument("--prompt", default="")

    # validate-ext
    p_val = sub.add_parser("validate-ext", parents=[common], help="Validate an extension manifest.")
    p_val.add_argument("manifest", nargs="?", default=None)
    p_val.add_argument("--manifest-json", default=None, dest="manifest_json")
    p_val.add_argument("--kind", default="auto", choices=["auto", "skill", "plugin", "canvas_app", "automation"])

    return parser


def _emit(result: Dict[str, Any], as_json: bool) -> int:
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
        if args.command == "stuck-check":
            events = _load_json_arg(args.events_json, args.events_file, default=[])
            thresholds = _load_json_arg(args.thresholds_json, None, default=None)
            return _emit(detect_stuck_loop(events, thresholds=thresholds), args.as_json)

        if args.command == "condense":
            events = _load_json_arg(args.events_json, args.events_file, default=[])
            return _emit(
                condense_event_view(
                    events,
                    keep_last=args.keep_last,
                    deduplicate_observations=not args.no_dedup,
                ),
                args.as_json,
            )

        if args.command == "create":
            sched: Any = _load_json_arg(args.filter_json, None, default=None)
            if sched is None:
                sched = args.schedule
            res = automation_create(
                args.name,
                args.trigger_type,
                sched,
                args.prompt_template,
                enabled=not args.disabled,
                tags=args.tags,
                omni_home=args.omni_home,
            )
            return _emit(res, args.as_json)

        if args.command == "list":
            return _emit(automation_list(enabled_only=args.enabled_only, omni_home=args.omni_home), args.as_json)

        if args.command == "trigger":
            ev_payload = _load_json_arg(args.event_json, None, default=None)
            res = automation_trigger(
                args.automation_id,
                event_payload=ev_payload,
                dry_run=args.dry_run,
                omni_home=args.omni_home,
            )
            return _emit(res, args.as_json)

        if args.command == "phase":
            res = run_report_phase(args.run_id, args.message, omni_home=args.omni_home)
            return _emit(res, args.as_json)

        if args.command == "finish":
            critic = _load_json_arg(args.critic_json, None, default=None)
            res = run_finish(
                args.run_id,
                args.status,
                summary=args.summary,
                critic_result=critic,
                omni_home=args.omni_home,
            )
            return _emit(res, args.as_json)

        if args.command == "runs":
            res = run_list(automation_id=args.automation_id, limit=args.limit, omni_home=args.omni_home)
            return _emit(res, args.as_json)

        if args.command == "kv":
            act = args.action
            val = _load_json_arg(args.value_json, None, default=args.value)
            if act == "set":
                res = kv_set(args.automation_id, args.key, val, ttl_seconds=args.ttl, omni_home=args.omni_home)
            elif act == "get":
                res = kv_get(args.automation_id, args.key, omni_home=args.omni_home)
            elif act == "delete":
                res = kv_delete(args.automation_id, args.key, omni_home=args.omni_home)
            elif act == "list":
                res = kv_list(args.automation_id, prefix=args.prefix, omni_home=args.omni_home)
            elif act == "increment":
                delta: Union[int, float] = int(args.delta) if float(args.delta).is_integer() else args.delta
                res = kv_increment(args.automation_id, args.key, delta=delta, omni_home=args.omni_home)
            elif act == "push":
                res = kv_queue_push(args.automation_id, args.key, val, omni_home=args.omni_home)
            else:
                res = kv_queue_pop(args.automation_id, args.key, omni_home=args.omni_home)
            return _emit(res, args.as_json)

        if args.command == "critic":
            diff_text = args.diff
            if args.diff_file:
                diff_text = Path(args.diff_file).expanduser().read_text(encoding="utf-8", errors="replace")
            res = evaluate_critic(
                diff_text=diff_text,
                tests_passed=not args.tests_failed,
                syntax_errors=args.syntax_errors,
                secret_hits=args.secret_hits,
                max_iterations=args.max_iterations,
                iteration=args.iteration,
                success_threshold=args.threshold,
            )
            return _emit(res, args.as_json)

        if args.command == "acp":
            if args.init_envelope:
                return _emit({"ok": True, "envelope": build_acp_initialize_request()}, args.as_json)
            if args.prompt_envelope:
                return _emit(
                    {"ok": True, "envelope": build_acp_prompt_request(args.session_id, args.prompt)},
                    args.as_json,
                )
            return _emit(discover_acp_agents(), args.as_json)

        if args.command == "validate-ext":
            target: Any = _load_json_arg(args.manifest_json, None, default=args.manifest)
            res = validate_extension_manifest(target, kind=args.kind)
            return _emit(res, args.as_json)

    except (ValueError, FileNotFoundError, json.JSONDecodeError, OSError) as exc:
        return _emit({"ok": False, "error": str(exc)}, args.as_json)

    parser.print_help()
    return 0


def dry_run_trigger_contract(
    trigger_type: str,
    *,
    schedule: str = "",
    event_type: str = "",
    payload: Optional[Dict[str, Any]] = None,
    event_filter: Optional[Dict[str, Any]] = None,
    task_template: str = "",
) -> Dict[str, Any]:
    """Validate and dry-run a declarative cron or webhook trigger contract without side effects."""
    ttype = str(trigger_type or "").strip().lower()
    if ttype == "cron":
        cron_check = validate_cron_expression(schedule)
        if not cron_check.get("ok"):
            return {"ok": False, "dry_run": True, "trigger_type": "cron", "error": cron_check.get("error")}
        nxt = next_cron_run(schedule)
        return {
            "ok": True,
            "dry_run": True,
            "trigger_type": "cron",
            "schedule": cron_check.get("expanded") or schedule,
            "next_run_utc": nxt.get("next_run") if isinstance(nxt, dict) else nxt,
            "task_preview": task_template,
        }
    if ttype in ("webhook", "event"):
        ev = dict(payload or {})
        matched = True
        if event_filter:
            fres = evaluate_event_filter(event_filter, ev)
            matched = bool(fres.get("matched", fres)) if isinstance(fres, dict) else bool(fres)
        rendered = task_template
        for k, v in ev.items():
            rendered = rendered.replace("{" + str(k) + "}", str(v))
        return {
            "ok": True,
            "dry_run": True,
            "trigger_type": ttype,
            "event_type": event_type,
            "matched": matched,
            "task_preview": rendered,
        }
    return {"ok": False, "dry_run": True, "error": f"Unsupported trigger_type '{trigger_type}'."}


__all__ = [
    "DEFAULT_STUCK_THRESHOLDS",
    "TRIGGER_TYPES",
    "ACTIVE_RUN_STATUSES",
    "TERMINAL_RUN_STATUSES",
    "ACP_AGENT_REGISTRY",
    "detect_stuck_loop",
    "condense_event_view",
    "validate_cron_expression",
    "next_cron_run",
    "evaluate_event_filter",
    "dry_run_trigger_contract",
    "automation_create",
    "automation_list",
    "automation_get",
    "automation_trigger",
    "run_report_phase",
    "run_finish",
    "run_list",
    "kv_set",
    "kv_get",
    "kv_delete",
    "kv_list",
    "kv_increment",
    "kv_queue_push",
    "kv_queue_pop",
    "evaluate_critic",
    "discover_acp_agents",
    "build_acp_initialize_request",
    "build_acp_prompt_request",
    "validate_extension_manifest",
    "main",
]

if __name__ == "__main__":
    raise SystemExit(main())
