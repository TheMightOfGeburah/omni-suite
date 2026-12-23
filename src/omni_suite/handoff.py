"""Portable Phase Handoff Generator, Cache-TTL Quota Governor & Auto-Compact Helper (``omni-handoff``).

Pure Python >=3.10 standard library module with zero required runtime dependencies:
- ``parse_compact_threshold`` & ``configure_auto_compact``: Validate and manage
  ``AGY_CLI_AUTO_COMPACT_OVERRIDE`` in ``$OMNI_HOME/.env`` (process env overlays ``.env``)
  with cross-platform shell snippets.
- ``evaluate_quota_governor``: Cache-TTL-aware session governor enforcing the 2-try stop
  rule, configurable auto-compact threshold, warm-cache batching (<5 files, ~150K target
  cap, ~5-minute prompt cache TTL), and anti-pattern warnings against per-prompt compaction.
- ``redact_sensitive_text``: Idempotent secret, credential, and OS home-path scrubber.
- ``capture_repo_state``: Portable git/non-git repository state snapshotter.
- ``generate_phase_handoff`` & ``validate_handoff_file``: Strict 6-section, hard <=500-word,
  immutable Markdown handoff writer with closing paste block and external-advisor curator digest.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import math
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from . import __version__, configure_utf8_stdio, interchange

DEFAULT_COMPACT_ENV_VAR = "AGY_CLI_AUTO_COMPACT_OVERRIDE"
CLAUDE_COMPACT_ENV_VAR = "CLAUDE_AUTOCOMPACT_PCT_OVERRIDE"
DEFAULT_COMPACT_PRESET = "omni-optimal"
DEFAULT_CACHE_TTL_SECONDS = 300
HARD_WORD_CAP = 500

COMPACT_PRESETS: Dict[str, Dict[str, Any]] = {
    "omni-optimal": {
        "agy": "180K",
        "claude_pct": 70,
        "codex_tokens": 180_000,
        "gemini_ratio": 0.18,
        "handoff_target": "150K",
        "cache_ttl_seconds": 300,
        "max_files_per_task": 5,
        "max_retries": 2,
        "description": "Default Omni-optimal preset: stays strictly below the 200K 2x long-context pricing cliff while preserving warm 5-min prefix cache (Claude lower-only <=83% bound).",
    },
    "quota-saver": {
        "agy": "120K",
        "claude_pct": 60,
        "codex_tokens": 120_000,
        "gemini_ratio": 0.12,
        "handoff_target": "100K",
        "cache_ttl_seconds": 300,
        "max_files_per_task": 4,
        "max_retries": 2,
        "description": "Tight quota conservation for ultra-short <4-file slices and aggressive fresh-session handoffs.",
    },
    "balanced-300k": {
        "agy": "300K",
        "claude_pct": 75,
        "codex_tokens": 300_000,
        "gemini_ratio": 0.30,
        "handoff_target": "180K",
        "cache_ttl_seconds": 300,
        "max_files_per_task": 5,
        "max_retries": 2,
        "description": "Balanced mid-window compaction ceiling with 180K phase handoffs.",
    },
    "deep-research": {
        "agy": "500K",
        "claude_pct": 83,
        "codex_tokens": 500_000,
        "gemini_ratio": 0.50,
        "handoff_target": "300K",
        "cache_ttl_seconds": 300,
        "max_files_per_task": 8,
        "max_retries": 2,
        "description": "Extended context ceiling for deep architecture audits and large cross-file synthesis (Claude capped at 83% usable ceiling).",
    },
}

_PRESET_ENV_KEYS: Tuple[str, ...] = (
    DEFAULT_COMPACT_ENV_VAR,
    CLAUDE_COMPACT_ENV_VAR,
    "OMNI_COMPACT_PRESET",
    "OMNI_HANDOFF_TARGET",
    "OMNI_CACHE_TTL_SECONDS",
    "OMNI_MAX_FILES_PER_TASK",
    "OMNI_MAX_CONSECUTIVE_RETRIES",
)

REQUIRED_SECTIONS: Tuple[str, ...] = (
    "1. Goal & Scope",
    "2. Repo State",
    "3. Decisions & Dead Ends",
    "4. Active File Map",
    "5. Checks & Open Gaps",
    "6. Next Step",
)

_DEFAULT_NEEDS_APPROVAL = "commits, pushes, destructive ops, deploys, paid calls"
_DEFAULT_EXECUTION_MODE = "execute immediately"
_SETTLED_TAG = "[settled — do not re-read unless editing]"
_NEXT_TAG = "[next]"

_PERCENT_RE = re.compile(r"^\s*([+-]?\d+(?:\.\d+)?)\s*%\s*$")
_UNIT_RE = re.compile(r"^\s*([+-]?\d+(?:\.\d+)?)\s*([kKmM])\s*$")
_RAW_INT_RE = re.compile(r"^\s*([+-]?[0-9][0-9_,]*)\s*$")
_SLUG_RE = re.compile(r"[^a-z0-9]+")

# Dynamically build all secret and home-path regexes so this source file never contains
# literal credential prefixes or hardcoded OS user-profile path strings.
_PEM_BLOCK_RE = re.compile(
    r"-----" + r"BEGIN [A-Z0-9 ]*PRIVATE KEY" + r"-----"
    + r"[\s\S]*?"
    + r"-----" + r"END [A-Z0-9 ]*PRIVATE KEY" + r"-----"
)
_PEM_HEADER_RE = re.compile(
    r"-----" + r"BEGIN [A-Z0-9 ]*PRIVATE KEY" + r"-----"
)
_GOOGLE_KEY_RE = re.compile(r"\b" + "AI" + r"za[0-9A-Za-z_-]{20,}\b")
_SK_KEY_RE = re.compile(r"(?<![A-Za-z0-9_-])" + "sk" + r"-[A-Za-z0-9_-]{20,}\b")
_GH_CLASSIC_RE = re.compile(r"\b" + "gh" + r"[pousr]_[A-Za-z0-9_]{20,}\b")
_GH_PAT_RE = re.compile(r"\b" + "github" + r"_pat_[A-Za-z0-9_]{20,}\b")
_SLACK_TOK_RE = re.compile(r"\b" + "xox" + r"[baprs]-[A-Za-z0-9-]{10,}\b")
_BEARER_RE = re.compile(r"(?i)\b(Bearer\s+)[A-Za-z0-9._~+/=-]{12,}")
_INLINE_CRED_RE = re.compile(
    r"(?i)\b("
    + r"(?:api[_-]?key|access[_-]?token|auth[_-]?token|client[_-]?secret|password|passwd|secret|token)"
    + r"\s*[:=]\s*)"
    + r"([\"']?)"
    + r"(?!\[REDACTED)"
    + r"([^\s\"'`,;)}\]]{4,})"
    + r"\2"
)

_WIN_HOME_PREFIX_RE = re.compile(
    r"(?i)(?<![A-Za-z0-9_])[A-Z]:" + r"[\\/]" + "Us" + "ers" + r"[\\/][^\\/\s\"'`<>|)}\]]+"
)
_MAC_HOME_PREFIX_RE = re.compile(
    r"(?<![A-Za-z0-9_])/" + "Us" + "ers" + r"/[A-Za-z0-9._-]+"
)
_LINUX_HOME_PREFIX_RE = re.compile(
    r"(?<![A-Za-z0-9_])/" + "ho" + "me" + r"/[A-Za-z0-9._-]+"
)

_SECRET_CHECKS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("private_key_block", _PEM_HEADER_RE),
    ("google_api_key", _GOOGLE_KEY_RE),
    ("sk_secret_key", _SK_KEY_RE),
    ("github_classic_token", _GH_CLASSIC_RE),
    ("github_fine_grained_pat", _GH_PAT_RE),
    ("slack_token", _SLACK_TOK_RE),
    ("bearer_token", _BEARER_RE),
    ("inline_credential", _INLINE_CRED_RE),
    ("windows_home_path", _WIN_HOME_PREFIX_RE),
    ("macos_home_path", _MAC_HOME_PREFIX_RE),
    ("linux_home_path", _LINUX_HOME_PREFIX_RE),
)


def _format_compact_number(value: float) -> str:
    if abs(value - round(value)) < 1e-9:
        return str(int(round(value)))
    return f"{value:g}"


def parse_compact_threshold(
    spec: Union[int, str],
    *,
    context_window: int = 1_000_000,
) -> Dict[str, Any]:
    """Parse and validate an auto-compact threshold spec.

    Accepts raw token counts (``300000``, ``700000``), K/M shorthand
    (``150K``, ``300k``, ``0.5M``, ``0.8m``), or percentages (``30%``, ``80%``).
    Enforces ``1_000 <= tokens <= context_window`` and ``1 <= pct <= 100``.
    """
    if isinstance(context_window, bool) or not isinstance(context_window, int) or context_window < 1_000:
        raise ValueError(f"context_window must be an integer >= 1000, got {context_window!r}")

    if isinstance(spec, bool) or spec is None:
        raise ValueError(f"Invalid compact threshold spec: {spec!r}")

    raw_str = str(spec).strip()
    if not raw_str:
        raise ValueError("Compact threshold spec cannot be empty")

    tokens: int
    normalized: str

    if isinstance(spec, int):
        tokens = int(spec)
        normalized = str(tokens)
    else:
        pct_match = _PERCENT_RE.match(raw_str)
        unit_match = _UNIT_RE.match(raw_str)
        int_match = _RAW_INT_RE.match(raw_str)

        if pct_match:
            pct_val = float(pct_match.group(1))
            if pct_val < 1.0 or pct_val > 100.0:
                raise ValueError(f"Percentage threshold must be between 1% and 100%, got {raw_str!r}")
            tokens = int(round(context_window * (pct_val / 100.0)))
            normalized = f"{_format_compact_number(pct_val)}%"
        elif unit_match:
            num_val = float(unit_match.group(1))
            unit = unit_match.group(2).upper()
            if num_val <= 0:
                raise ValueError(f"Compact threshold must be positive, got {raw_str!r}")
            multiplier = 1_000 if unit == "K" else 1_000_000
            tokens = int(round(num_val * multiplier))
            normalized = f"{_format_compact_number(num_val)}{unit}"
        elif int_match:
            cleaned_int = int_match.group(1).replace("_", "").replace(",", "")
            tokens = int(cleaned_int)
            normalized = str(tokens)
        else:
            raise ValueError(
                f"Invalid compact threshold spec {spec!r}. "
                "Use raw tokens (300000), K/M shorthand (300K, 0.5M), or percentage (80%)."
            )

    if tokens < 1_000 or tokens > context_window:
        raise ValueError(
            f"Compact threshold {raw_str!r} resolves to {tokens} tokens, "
            f"which is outside valid range [1000, {context_window}]."
        )

    pct_of_window = round((tokens / float(context_window)) * 100.0, 2)
    return {
        "ok": True,
        "raw": str(spec),
        "normalized": normalized,
        "tokens": tokens,
        "percent_of_window": pct_of_window,
        "context_window": int(context_window),
        "env_var": DEFAULT_COMPACT_ENV_VAR,
    }


def _build_compact_shell_snippets(
    value: Optional[str],
    *,
    claude_pct: Optional[int] = None,
    unset_mode: bool = False,
) -> Dict[str, str]:
    ps_prefix = "Remove-Item Env:NODE_TLS_REJECT_UNAUTHORIZED -ErrorAction SilentlyContinue"
    if unset_mode:
        return {
            "powershell": (
                f"{ps_prefix}; "
                f"Remove-Item Env:{DEFAULT_COMPACT_ENV_VAR} -ErrorAction SilentlyContinue; "
                f"Remove-Item Env:{CLAUDE_COMPACT_ENV_VAR} -ErrorAction SilentlyContinue"
            ),
            "bash": f"unset {DEFAULT_COMPACT_ENV_VAR} {CLAUDE_COMPACT_ENV_VAR}",
            "cmd": f"set {DEFAULT_COMPACT_ENV_VAR}= && set {CLAUDE_COMPACT_ENV_VAR}=",
        }
    default_preset = COMPACT_PRESETS[DEFAULT_COMPACT_PRESET]
    val = value or str(default_preset["agy"])
    c_pct = int(claude_pct) if claude_pct is not None else int(default_preset["claude_pct"])
    return {
        "powershell": (
            f'{ps_prefix}; '
            f'$env:{DEFAULT_COMPACT_ENV_VAR} = "{val}"; '
            f'$env:{CLAUDE_COMPACT_ENV_VAR} = "{c_pct}"'
        ),
        "bash": f'export {DEFAULT_COMPACT_ENV_VAR}="{val}" {CLAUDE_COMPACT_ENV_VAR}="{c_pct}"',
        "cmd": f"set {DEFAULT_COMPACT_ENV_VAR}={val} && set {CLAUDE_COMPACT_ENV_VAR}={c_pct}",
    }


def _resolve_compact_preset(preset: str) -> Tuple[str, Dict[str, Any]]:
    key = str(preset or "").strip().lower()
    if key not in COMPACT_PRESETS:
        raise ValueError(
            f"Unknown compact preset {preset!r}. Available presets: {', '.join(COMPACT_PRESETS)}"
        )
    return key, COMPACT_PRESETS[key]


def _validate_claude_pct(value: Union[int, str]) -> int:
    if isinstance(value, bool):
        raise ValueError(f"Invalid claude_pct value: {value!r}")
    try:
        pct = int(str(value).strip().rstrip("%"))
    except ValueError as exc:
        raise ValueError(f"Invalid claude_pct value: {value!r}") from exc
    if not (1 <= pct <= 100):
        raise ValueError(f"claude_pct must be between 1 and 100, got {pct}")
    return pct


def configure_auto_compact(
    spec: Optional[Union[int, str]] = None,
    *,
    preset: Optional[str] = None,
    claude_pct: Optional[Union[int, str]] = None,
    context_window: int = 1_000_000,
    env_path: Optional[Union[str, Path]] = None,
    unset: bool = False,
) -> Dict[str, Any]:
    """Read, set, preset, or unset multi-harness auto-compact settings in ``$OMNI_HOME/.env``."""
    from . import collaboration

    has_spec = spec is not None and str(spec).strip() != ""
    has_preset = preset is not None and str(preset).strip() != ""
    has_claude = claude_pct is not None and str(claude_pct).strip() != ""

    if unset and (has_spec or has_preset or has_claude):
        raise ValueError("Cannot combine unset=True with spec, preset, or claude_pct")

    if unset:
        for env_key in _PRESET_ENV_KEYS:
            collaboration.unset_local_key(env_key, env_path=env_path)
    elif has_preset:
        preset_key, pconf = _resolve_compact_preset(str(preset))
        agy_spec = spec if has_spec else pconf["agy"]
        validated = parse_compact_threshold(agy_spec, context_window=context_window)  # type: ignore[arg-type]
        eff_claude = _validate_claude_pct(claude_pct) if (has_claude and claude_pct is not None) else int(pconf["claude_pct"])
        updates = {
            DEFAULT_COMPACT_ENV_VAR: validated["normalized"],
            CLAUDE_COMPACT_ENV_VAR: str(eff_claude),
            "OMNI_COMPACT_PRESET": preset_key,
            "OMNI_HANDOFF_TARGET": str(pconf["handoff_target"]),
            "OMNI_CACHE_TTL_SECONDS": str(pconf["cache_ttl_seconds"]),
            "OMNI_MAX_FILES_PER_TASK": str(pconf["max_files_per_task"]),
            "OMNI_MAX_CONSECUTIVE_RETRIES": str(pconf["max_retries"]),
        }
        for k, v in updates.items():
            collaboration.set_local_key(k, v, env_path=env_path)
    else:
        if has_spec:
            validated = parse_compact_threshold(spec, context_window=context_window)  # type: ignore[arg-type]
            collaboration.set_local_key(
                DEFAULT_COMPACT_ENV_VAR,
                validated["normalized"],
                env_path=env_path,
            )
        if has_claude:
            eff_claude = _validate_claude_pct(claude_pct)  # type: ignore[arg-type]
            collaboration.set_local_key(
                CLAUDE_COMPACT_ENV_VAR,
                str(eff_claude),
                env_path=env_path,
            )

    dotenv_map = collaboration.load_local_dotenv(env_path=env_path)

    def _resolve_var(env_key: str) -> Tuple[Optional[str], str]:
        p_val = os.environ.get(env_key, "").strip()
        if p_val:
            return p_val, "process_env"
        d_val = dotenv_map.get(env_key, "").strip()
        if d_val:
            return d_val, "dotenv"
        return None, "unset"

    active_value, source = _resolve_var(DEFAULT_COMPACT_ENV_VAR)
    omni_env: Dict[str, Optional[str]] = {}
    for env_key in _PRESET_ENV_KEYS:
        val_i, _ = _resolve_var(env_key)
        omni_env[env_key] = val_i

    parsed: Optional[Dict[str, Any]] = None
    parse_error: Optional[str] = None
    if active_value is not None:
        try:
            parsed = parse_compact_threshold(active_value, context_window=context_window)
        except ValueError as exc:
            parse_error = str(exc)

    raw_preset = (omni_env.get("OMNI_COMPACT_PRESET") or "").strip().lower()
    active_preset: Optional[str] = raw_preset if raw_preset in COMPACT_PRESETS else None

    active_claude_pct: Optional[int] = None
    raw_claude = omni_env.get(CLAUDE_COMPACT_ENV_VAR)
    if raw_claude:
        try:
            active_claude_pct = _validate_claude_pct(raw_claude)
        except ValueError:
            active_claude_pct = None

    default_conf = COMPACT_PRESETS[active_preset or DEFAULT_COMPACT_PRESET]
    snippet_agy = parsed["normalized"] if parsed is not None else (active_value or str(default_conf["agy"]))
    snippet_claude = active_claude_pct if active_claude_pct is not None else int(default_conf["claude_pct"])
    codex_tokens = (
        int(parsed["tokens"])
        if parsed is not None
        else int(default_conf["codex_tokens"])
    )
    gemini_ratio = (
        round(parsed["tokens"] / float(context_window), 4)
        if parsed is not None
        else float(default_conf["gemini_ratio"])
    )

    snippets = _build_compact_shell_snippets(
        snippet_agy,
        claude_pct=snippet_claude,
        unset_mode=bool(unset and active_value is None and active_claude_pct is None),
    )

    codex_toml_snippet = f"model_auto_compact_token_limit = {codex_tokens}"
    gemini_json_snippet = json.dumps({"model": {"compressionThreshold": gemini_ratio}}, indent=2)

    result: Dict[str, Any] = {
        "ok": True,
        "env_var": DEFAULT_COMPACT_ENV_VAR,
        "claude_env_var": CLAUDE_COMPACT_ENV_VAR,
        "env_file": str(collaboration.get_env_file_path(env_path)),
        "active_value": active_value,
        "source": source,
        "parsed": parsed,
        "preset": active_preset,
        "agy": parsed["normalized"] if parsed is not None else active_value,
        "claude_pct": active_claude_pct,
        "codex_tokens": codex_tokens,
        "codex_toml_snippet": codex_toml_snippet,
        "gemini_ratio": gemini_ratio,
        "gemini_json_snippet": gemini_json_snippet,
        "omni_env": omni_env,
        "presets_available": list(COMPACT_PRESETS.keys()),
        "presets": {k: dict(v) for k, v in COMPACT_PRESETS.items()},
        "shell_snippets": snippets,
    }
    if parse_error:
        result["warning"] = f"Active {DEFAULT_COMPACT_ENV_VAR} value is invalid: {parse_error}"
    return result


def evaluate_quota_governor(
    *,
    current_tokens: int = 0,
    seconds_since_last_turn: int = 0,
    files_in_task: int = 0,
    consecutive_retries: int = 0,
    compact_threshold: Optional[Union[int, str]] = None,
    target_convo_cap: Optional[Union[int, str]] = None,
    cache_ttl_seconds: Optional[int] = None,
    context_window: int = 1_000_000,
    per_prompt_compact: bool = False,
    preset: Optional[str] = None,
    max_files_per_task: Optional[int] = None,
    max_retries: Optional[int] = None,
) -> Dict[str, Any]:
    """Evaluate session token budget, prompt-cache TTL warmth, scope size, and retry count."""
    active_preset: Optional[str] = None
    if preset is not None and str(preset).strip():
        active_preset, pconf = _resolve_compact_preset(str(preset))
    else:
        pconf = COMPACT_PRESETS[DEFAULT_COMPACT_PRESET]

    eff_compact = compact_threshold if compact_threshold is not None else pconf["agy"]
    eff_target_cap = target_convo_cap if target_convo_cap is not None else pconf["handoff_target"]
    eff_ttl = int(cache_ttl_seconds) if cache_ttl_seconds is not None else int(pconf["cache_ttl_seconds"])
    eff_max_files = int(max_files_per_task) if max_files_per_task is not None else int(pconf["max_files_per_task"])
    eff_max_retries = int(max_retries) if max_retries is not None else int(pconf["max_retries"])

    cur_tokens = max(0, int(current_tokens))
    idle_seconds = max(0, int(seconds_since_last_turn))
    file_count = max(0, int(files_in_task))
    retries = max(0, int(consecutive_retries))
    ttl_seconds = max(1, eff_ttl)
    max_files_limit = max(1, eff_max_files)
    max_retries_limit = max(1, eff_max_retries)

    threshold_info = parse_compact_threshold(eff_compact, context_window=context_window)
    target_cap_info = parse_compact_threshold(eff_target_cap, context_window=context_window)
    threshold_tokens = threshold_info["tokens"]
    target_cap_tokens = target_cap_info["tokens"]

    cache_warm = idle_seconds <= ttl_seconds
    seconds_until_ttl_expiry = max(0, ttl_seconds - idle_seconds)

    reasons: List[str] = []
    warnings: List[str] = []

    if retries >= max_retries_limit:
        action = "STOP_2_TRY_LIMIT"
        reasons.append(
            f"Reached {max_retries_limit}-try stop limit ({retries} consecutive retries). Pause and reassess root cause or hand off with dead ends recorded."
        )
    elif cur_tokens >= threshold_tokens:
        action = "COMPACT_AT_THRESHOLD"
        reasons.append(
            f"Current context ({cur_tokens:,} tokens) reached or exceeded compact threshold ({threshold_tokens:,} tokens)."
        )
    elif cur_tokens >= target_cap_tokens or (idle_seconds > ttl_seconds and cur_tokens > 40_000):
        action = "HANDOFF_FRESH_SESSION"
        if cur_tokens >= target_cap_tokens:
            reasons.append(
                f"Current context ({cur_tokens:,} tokens) reached target conversation cap ({target_cap_tokens:,} tokens); write an immutable <=500-word phase handoff and open a fresh session."
            )
        if idle_seconds > ttl_seconds and cur_tokens > 40_000:
            reasons.append(
                f"Prompt cache TTL expired ({idle_seconds}s > {ttl_seconds}s) with {cur_tokens:,} tokens in context; continuing now pays full uncached re-prefill, so hand off cleanly instead."
            )
    elif file_count >= max_files_limit:
        action = "SPLIT_SCOPE_UNDER_5_FILES"
        reasons.append(
            f"Task touches {file_count} files (>= {max_files_limit}); split into focused slices of <{max_files_limit} files to keep diffs reviewable and cache-efficient."
        )
    else:
        action = "STAY_IN_WARM_CACHE"
        reasons.append(
            f"Context ({cur_tokens:,} / {target_cap_tokens:,} target tokens) and scope ({file_count} files) are within warm-cache bounds ({seconds_until_ttl_expiry}s remaining in TTL)."
        )

    if per_prompt_compact:
        warnings.append(
            "ANTI-PATTERN (per_prompt_compact=True): Compacting after every single prompt mutates the conversation prefix "
            "and invalidates the ~5-minute prompt cache TTL, forcing expensive uncached re-prefills and wasting weekly quota "
            "compared to finishing one tight <5-file task in warm cache and handing off cleanly at the phase boundary."
        )

    if not cache_warm and cur_tokens > 0 and action != "HANDOFF_FRESH_SESSION":
        warnings.append(
            f"Prompt cache TTL ({ttl_seconds}s) has likely expired after {idle_seconds}s idle; next turn will re-prefill the prompt prefix."
        )
    if file_count >= max_files_limit and action != "SPLIT_SCOPE_UNDER_5_FILES":
        warnings.append(
            f"Active scope spans {file_count} files; trim next slice below {max_files_limit} files to avoid context bloat."
        )
    if target_cap_tokens > 0 and cur_tokens < target_cap_tokens and cur_tokens >= int(target_cap_tokens * 0.85):
        warnings.append(
            f"Approaching target conversation cap ({cur_tokens:,}/{target_cap_tokens:,} tokens); prepare phase handoff at the next clean checkpoint."
        )

    best_practices = [
        "Batch tightly related turns within the ~5-minute prompt cache TTL to maximize cached prefix hits.",
        f"Keep each phase scoped under {max_files_limit} files and ~{target_cap_info['normalized']} tokens, then start fresh from an immutable <=500-word handoff.",
        "Never compact after every prompt; prefix mutation busts prompt caching and burns weekly quota.",
        f"Honor the {max_retries_limit}-try stop rule: after {max_retries_limit} failed attempts on the same blocker, stop, record the dead end, and change strategy.",
        f"Use the '{DEFAULT_COMPACT_PRESET}' preset ({DEFAULT_COMPACT_ENV_VAR}=180K, {CLAUDE_COMPACT_ENV_VAR}=70) to stay below the 200K 2x long-context pricing cliff.",
    ]

    return {
        "ok": True,
        "action": action,
        "preset": active_preset or DEFAULT_COMPACT_PRESET,
        "cache_warm": cache_warm,
        "seconds_until_ttl_expiry": seconds_until_ttl_expiry,
        "cache_ttl_seconds": ttl_seconds,
        "seconds_since_last_turn": idle_seconds,
        "current_tokens": cur_tokens,
        "threshold_tokens": threshold_tokens,
        "target_cap_tokens": target_cap_tokens,
        "files_in_task": file_count,
        "max_files_per_task": max_files_limit,
        "consecutive_retries": retries,
        "max_retries": max_retries_limit,
        "per_prompt_compact": bool(per_prompt_compact),
        "warnings": warnings,
        "reasons": reasons,
        "best_practices": best_practices,
    }


_ADAPTIVE_LARGE_WINDOW_MODES: Dict[str, Tuple[float, float, int]] = {
    "sprint": (0.14, 0.10, 3),
    "coding": (0.18, 0.15, 5),
    "refactor": (0.30, 0.20, 6),
    "research": (0.45, 0.30, 8),
}

_ADAPTIVE_SMALL_WINDOW_MODES: Dict[str, Tuple[float, float, int]] = {
    "sprint": (0.60, 0.45, 3),
    "coding": (0.72, 0.58, 5),
    "refactor": (0.78, 0.64, 6),
    "research": (0.82, 0.68, 8),
}


def _format_token_shorthand(tokens: int) -> str:
    if tokens >= 1_000 and tokens % 1_000 == 0:
        return f"{tokens // 1_000}K"
    return str(tokens)


def compute_adaptive_policy(
    *,
    model: str = "auto",
    context_window: Optional[int] = None,
    plan_tier: str = "pro",
    remaining_quota_pct: float = 100.0,
    task_mode: str = "coding",
    current_tokens: int = 0,
    avg_turn_tokens: int = 8_000,
    seconds_since_last_turn: int = 0,
    files_in_task: int = 0,
    consecutive_retries: int = 0,
    cache_ttl_seconds: Optional[int] = None,
    is_subagent: bool = False,
    per_prompt_compact: bool = False,
) -> Dict[str, Any]:
    """Compute provider-, tier-, quota-, and window-adaptive compaction & handoff policy."""
    if context_window is not None:
        if isinstance(context_window, bool) or not isinstance(context_window, int) or context_window < 1_000:
            raise ValueError(f"context_window must be an integer >= 1000, got {context_window!r}")
    if cache_ttl_seconds is not None:
        if isinstance(cache_ttl_seconds, bool) or not isinstance(cache_ttl_seconds, int) or cache_ttl_seconds < 1:
            raise ValueError(f"cache_ttl_seconds must be an integer >= 1, got {cache_ttl_seconds!r}")

    mode_key = str(task_mode or "coding").strip().lower()
    if mode_key not in _ADAPTIVE_LARGE_WINDOW_MODES:
        raise ValueError(
            f"Unknown task_mode {task_mode!r}. Allowed: {', '.join(_ADAPTIVE_LARGE_WINDOW_MODES)}"
        )

    model_str = str(model or "auto").strip() or "auto"
    model_low = model_str.lower()
    tier = str(plan_tier or "pro").strip().lower()
    raw_quota = float(remaining_quota_pct)
    if math.isnan(raw_quota):
        raw_quota = 100.0
    quota_pct = max(0.0, min(100.0, raw_quota))
    cur_tok = max(0, int(current_tokens))
    avg_turn = max(0, int(avg_turn_tokens))
    idle_sec = max(0, int(seconds_since_last_turn))
    n_files = max(0, int(files_in_task))
    retries = max(0, int(consecutive_retries))
    subagent = bool(is_subagent)

    cliff_tiers = ("api", "pro", "free")
    min_cache_prefix: Optional[int] = None
    multiturn_delta_min: Optional[int] = None
    claude_max_pct = 83

    if any(tok in model_low for tok in ("gemini", "agy", "antigravity")):
        family = "gemini"
        inferred_window = 1_000_000
        pricing_cliff: Optional[int] = 200_000 if tier in cliff_tiers else None
        default_ttl = 300
        min_cache_prefix = 4_096
        multiturn_delta_min = 2_050
    elif any(tok in model_low for tok in ("claude", "sonnet", "opus", "haiku")):
        family = "claude"
        inferred_window = 1_000_000 if "1m" in model_low else 200_000
        pricing_cliff = 200_000 if tier in cliff_tiers else None
        default_ttl = 3600 if (tier in ("pro", "ultra", "max") and not subagent) else 300
        min_cache_prefix = 1_024
    elif any(tok in model_low for tok in ("gpt", "codex", "o3", "o4")):
        family = "openai"
        inferred_window = 400_000 if ("gpt-5" in model_low or "gpt-6" in model_low) else 200_000
        pricing_cliff = None
        default_ttl = 300
        min_cache_prefix = 1_024
    elif any(tok in model_low for tok in ("deepseek", "qwen", "llama", "ollama")):
        family = "open_weights"
        inferred_window = 128_000
        pricing_cliff = None
        default_ttl = 300
    else:
        family = "generic"
        inferred_window = int(context_window) if context_window is not None else 200_000
        pricing_cliff = 200_000 if (inferred_window >= 500_000 and tier in cliff_tiers) else None
        default_ttl = 300

    window = int(context_window) if context_window is not None else inferred_window
    if family == "generic" and context_window is not None:
        pricing_cliff = 200_000 if (window >= 500_000 and tier in cliff_tiers) else None
    effective_ttl = int(cache_ttl_seconds) if cache_ttl_seconds is not None else default_ttl

    ratios = _ADAPTIVE_LARGE_WINDOW_MODES[mode_key] if window >= 500_000 else _ADAPTIVE_SMALL_WINDOW_MODES[mode_key]
    base_compact_ratio, base_handoff_ratio, base_max_files = ratios

    compact_threshold = int(round(window * base_compact_ratio))
    handoff_target = int(round(window * base_handoff_ratio))
    max_files = int(base_max_files)

    warnings: List[str] = []
    reasons: List[str] = []

    pricing_cliff_protected = False
    if pricing_cliff is not None:
        pricing_cliff_protected = True
        if window > pricing_cliff:
            cliff_cap = pricing_cliff - max(20_000, avg_turn)
            compact_threshold = min(compact_threshold, cliff_cap)

    if quota_pct <= 10.0:
        compact_threshold = int(round(compact_threshold * 0.60))
        handoff_target = int(round(handoff_target * 0.60))
        max_files = max(2, max_files - 2)
        warnings.append(
            f"CRITICAL_LOW_QUOTA ({quota_pct:.1f}% remaining): Tightened compact/handoff caps by 40% and reduced max_files to {max_files}."
        )
    elif quota_pct <= 25.0:
        compact_threshold = int(round(compact_threshold * 0.75))
        handoff_target = int(round(handoff_target * 0.75))
        max_files = max(2, max_files - 1)
        warnings.append(
            f"LOW_QUOTA ({quota_pct:.1f}% remaining): Tightened compact/handoff caps by 25% and reduced max_files to {max_files}."
        )

    # Mathematical zero-failure clamping across any context window (8K to 2M+)
    min_compact = min(max(4_000, int(window * 0.10)), int(window * 0.70))
    max_compact = max(min_compact, min(window - max(2_000, int(window * 0.12)), int(window * 0.85)))
    compact_threshold = max(min_compact, min(max_compact, compact_threshold))
    handoff_target = max(
        min(2_000, compact_threshold // 2),
        min(int(compact_threshold * 0.85), handoff_target),
    )

    claude_pct = max(1, min(claude_max_pct, int(round((compact_threshold / max(1, window)) * 100))))
    gemini_ratio = round(compact_threshold / max(1, window), 4)
    agy_override = _format_token_shorthand(compact_threshold)
    handoff_shorthand = _format_token_shorthand(handoff_target)

    projected_next_tokens = cur_tok + avg_turn
    cache_warm = idle_sec <= effective_ttl
    seconds_until_ttl_expiry = max(0, effective_ttl - idle_sec)

    if retries >= 2:
        action = "STOP_2_TRY_LIMIT"
        reasons.append(
            f"Reached 2-try stop limit ({retries} consecutive retries). Pause, record dead ends, and change strategy."
        )
    elif cur_tok >= compact_threshold:
        action = "COMPACT_AT_THRESHOLD"
        reasons.append(
            f"Current context ({cur_tok:,} tokens) reached adaptive compact threshold ({compact_threshold:,} tokens on {window:,} window)."
        )
    elif pricing_cliff is not None and projected_next_tokens >= pricing_cliff:
        action = "PROACTIVE_PRE_CLIFF_HANDOFF"
        reasons.append(
            f"Projected next turn ({projected_next_tokens:,} = {cur_tok:,} + {avg_turn:,}) would cross the {pricing_cliff:,}-token 2x pricing cliff; hand off cleanly before the cliff."
        )
    elif cur_tok >= handoff_target or (idle_sec > effective_ttl and cur_tok > int(handoff_target * 0.25)):
        action = "HANDOFF_FRESH_SESSION"
        if cur_tok >= handoff_target:
            reasons.append(
                f"Current context ({cur_tok:,} tokens) reached adaptive handoff target ({handoff_target:,} tokens); write an immutable <=500-word phase handoff."
            )
        if idle_sec > effective_ttl and cur_tok > int(handoff_target * 0.25):
            reasons.append(
                f"Prompt cache TTL expired ({idle_sec}s > {effective_ttl}s) with {cur_tok:,} tokens; hand off cleanly instead of paying uncached re-prefill."
            )
    elif n_files > max_files:
        action = "SPLIT_SCOPE_UNDER_LIMIT"
        reasons.append(
            f"Task touches {n_files} files (> {max_files} adaptive limit for '{mode_key}' mode); split into smaller reviewable slices."
        )
    else:
        action = "STAY_IN_WARM_CACHE"
        reasons.append(
            f"Context ({cur_tok:,}/{handoff_target:,} target, projected {projected_next_tokens:,}) and scope ({n_files}/{max_files} files) are optimal inside {effective_ttl}s warm cache ({seconds_until_ttl_expiry}s left)."
        )

    if per_prompt_compact:
        warnings.append(
            "ANTI-PATTERN (per_prompt_compact=True): Compacting after every prompt mutates the prefix and invalidates "
            f"the {effective_ttl}s prompt cache TTL, wasting quota via repeated uncached re-prefills."
        )

    if family == "gemini" and 0 < avg_turn < 2_050:
        warnings.append(
            f"GEMINI_4_MULTITURN_DELTA ({avg_turn} < 2,050 tokens): Gemini 4 implicit caching requires >=2,050-token "
            "multi-turn deltas (and >=4,096-token static prefix) for optimal cache checkpoints; batch related steps together."
        )

    if not cache_warm and cur_tok > 0 and action != "HANDOFF_FRESH_SESSION":
        warnings.append(
            f"Prompt cache TTL ({effective_ttl}s) has likely expired after {idle_sec}s idle; next turn will re-prefill prefix."
        )

    harness_exports: Dict[str, Any] = {
        "env": {
            DEFAULT_COMPACT_ENV_VAR: agy_override,
            CLAUDE_COMPACT_ENV_VAR: str(claude_pct),
            "OMNI_HANDOFF_TARGET": handoff_shorthand,
            "OMNI_CACHE_TTL_SECONDS": str(effective_ttl),
            "OMNI_MAX_FILES_PER_TASK": str(max_files),
            "OMNI_MAX_CONSECUTIVE_RETRIES": "2",
        },
        "shell_snippets": _build_compact_shell_snippets(agy_override, claude_pct=claude_pct),
        "codex_toml_snippet": f"model_auto_compact_token_limit = {compact_threshold}",
        "gemini_json_snippet": json.dumps({"model": {"compressionThreshold": gemini_ratio}}, indent=2),
    }

    return {
        "ok": True,
        "mode": "omni-adaptive",
        "action": action,
        "model_profile": {
            "model": model_str,
            "family": family,
            "context_window": window,
            "plan_tier": tier,
            "task_mode": mode_key,
            "is_subagent": subagent,
            "pricing_cliff": pricing_cliff,
            "default_ttl_seconds": default_ttl,
            "min_cache_prefix": min_cache_prefix,
            "multiturn_delta_min": multiturn_delta_min,
            "claude_max_pct": claude_max_pct,
        },
        "computed_limits": {
            "agy_override": agy_override,
            "claude_pct": claude_pct,
            "codex_tokens": compact_threshold,
            "gemini_ratio": gemini_ratio,
            "handoff_target_tokens": handoff_target,
            "compact_threshold_tokens": compact_threshold,
            "max_files_per_task": max_files,
            "max_retries": 2,
            "cache_ttl_seconds": effective_ttl,
        },
        "projected_next_tokens": projected_next_tokens,
        "cache_warm": cache_warm,
        "seconds_until_ttl_expiry": seconds_until_ttl_expiry,
        "pricing_cliff_protected": pricing_cliff_protected,
        "warnings": warnings,
        "reasons": reasons,
        "harness_exports": harness_exports,
    }


def redact_sensitive_text(text: str) -> str:
    """Idempotently redact API keys, tokens, PEM private keys, inline credentials, and OS home paths."""
    if not text:
        return ""

    out = str(text)
    out = _PEM_BLOCK_RE.sub("[REDACTED_PRIVATE_KEY]", out)
    out = _PEM_HEADER_RE.sub("[REDACTED_PRIVATE_KEY]", out)
    out = _GOOGLE_KEY_RE.sub("[REDACTED_GOOGLE_KEY]", out)
    out = _SK_KEY_RE.sub("[REDACTED_API_KEY]", out)
    out = _GH_CLASSIC_RE.sub("[REDACTED_GITHUB_TOKEN]", out)
    out = _GH_PAT_RE.sub("[REDACTED_GITHUB_TOKEN]", out)
    out = _SLACK_TOK_RE.sub("[REDACTED_SLACK_TOKEN]", out)
    out = _BEARER_RE.sub(r"\1[REDACTED_TOKEN]", out)
    out = _INLINE_CRED_RE.sub(r"\1[REDACTED]", out)

    out = _WIN_HOME_PREFIX_RE.sub("<HOME>", out)
    out = _MAC_HOME_PREFIX_RE.sub("<HOME>", out)
    out = _LINUX_HOME_PREFIX_RE.sub("<HOME>", out)

    try:
        home_path = Path.home().resolve()
        home_native = str(home_path)
        home_posix = home_path.as_posix()
        for candidate in (home_native, home_posix):
            if candidate and len(candidate) > 3 and candidate in out:
                out = out.replace(candidate, "<HOME>")
    except Exception:
        pass

    return out


def _detect_sensitive_findings(text: str) -> List[str]:
    findings: List[str] = []
    for name, pattern in _SECRET_CHECKS:
        if pattern.search(text):
            findings.append(name)
    return findings


def _run_git(cwd: Path, args: Sequence[str], timeout: float = 5.0) -> Tuple[int, str, str]:
    git_bin = shutil.which("git")
    if not git_bin:
        return 127, "", "git executable not found"
    try:
        proc = subprocess.run(
            [git_bin, "-C", str(cwd), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        return int(proc.returncode), proc.stdout, proc.stderr
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, "", str(exc)


def _capture_single_repo(repo_path: Path, max_dirty_paths: int) -> Dict[str, Any]:
    resolved = repo_path.expanduser().resolve()
    cap = max(0, int(max_dirty_paths))

    rc, out, _ = _run_git(resolved, ["rev-parse", "--show-toplevel"])
    if rc == 0 and out.strip():
        git_root = Path(out.strip()).resolve()
        rc_b, out_b, _ = _run_git(git_root, ["rev-parse", "--abbrev-ref", "HEAD"])
        branch = out_b.strip() if rc_b == 0 and out_b.strip() else "HEAD"

        rc_s, out_s, _ = _run_git(git_root, ["rev-parse", "--short", "HEAD"])
        short_sha = out_s.strip() if rc_s == 0 and out_s.strip() else secrets.token_hex(2)

        rc_st, out_st, _ = _run_git(git_root, ["status", "--porcelain"])
        raw_lines = [ln.rstrip("\r\n") for ln in out_st.splitlines() if ln.strip()] if rc_st == 0 else []
        dirty_count = len(raw_lines)
        dirty_paths: List[str] = []
        for ln in raw_lines[:cap]:
            xy = ln[:2].strip() or "?"
            rel = ln[3:].strip() if len(ln) > 3 else ln.strip()
            dirty_paths.append(f"{xy} {rel}" if rel else xy)

        status_label = "clean" if dirty_count == 0 else f"{dirty_count} dirty"
        return {
            "root": str(git_root),
            "name": git_root.name or "repo",
            "branch": branch,
            "short_sha": short_sha,
            "dirty_count": dirty_count,
            "dirty_paths": dirty_paths,
            "status_label": status_label,
            "is_git": True,
        }

    return {
        "root": str(resolved),
        "name": resolved.name or "workspace",
        "branch": "non-git",
        "short_sha": secrets.token_hex(2),
        "dirty_count": 0,
        "dirty_paths": [],
        "status_label": "non-git",
        "is_git": False,
    }


def capture_repo_state(
    workspace: Optional[Union[str, Path]] = None,
    *,
    extra_repos: Optional[Sequence[Union[str, Path]]] = None,
    max_dirty_paths: int = 20,
) -> Dict[str, Any]:
    """Capture git/non-git repository state for the primary workspace and optional extra repos."""
    primary_path = Path(workspace).expanduser().resolve() if workspace else Path.cwd().resolve()
    primary = _capture_single_repo(primary_path, max_dirty_paths=max_dirty_paths)

    repos: List[Dict[str, Any]] = [primary]
    seen_roots = {primary["root"]}
    for extra in extra_repos or ():
        if not extra or not str(extra).strip():
            continue
        snap = _capture_single_repo(Path(extra), max_dirty_paths=max_dirty_paths)
        if snap["root"] not in seen_roots:
            seen_roots.add(snap["root"])
            repos.append(snap)

    return {
        "ok": True,
        **primary,
        "repo_count": len(repos),
        "any_git": any(r["is_git"] for r in repos),
        "repos": repos,
    }


def _slugify(text: str, max_len: int = 36) -> str:
    cleaned = _SLUG_RE.sub("-", str(text or "").lower()).strip("-")
    if not cleaned:
        return "phase"
    return cleaned[:max_len].rstrip("-") or "phase"


def _ensure_prefix(text: str, prefix: str) -> str:
    clean = " ".join(str(text or "").split())
    if not clean:
        return ""
    if clean.lower().startswith(prefix.lower()):
        return clean
    return f"{prefix} {clean}"


def _format_file_map_entry(entry: Union[str, Dict[str, Any]]) -> str:
    if isinstance(entry, dict):
        path = " ".join(str(entry.get("path") or "(unknown)").split())
        target = " ".join(str(entry.get("target") or "module").split())
        fact = " ".join(str(entry.get("fact") or entry.get("note") or "active reference").split())
        raw_status = str(entry.get("status") or entry.get("tag") or "next").strip().lower()
        tag = _SETTLED_TAG if "settled" in raw_status else _NEXT_TAG
        return f"{path} :: {target} :: {fact} :: {tag}"

    clean = " ".join(str(entry or "").split())
    if not clean:
        return ""
    if "::" in clean:
        parts = [p.strip() for p in clean.split("::") if p.strip()]
        if len(parts) >= 4:
            tag_raw = parts[-1].lower()
            tag = _SETTLED_TAG if "settled" in tag_raw else _NEXT_TAG
            return f"{parts[0]} :: {parts[1]} :: {' '.join(parts[2:-1])} :: {tag}"
        if len(parts) == 3:
            return f"{parts[0]} :: {parts[1]} :: {parts[2]} :: {_NEXT_TAG}"
        if len(parts) == 2:
            return f"{parts[0]} :: {parts[1]} :: active reference :: {_NEXT_TAG}"
    return f"{clean} :: module :: active reference :: {_NEXT_TAG}"


def _format_check_entry(entry: Union[str, Dict[str, Any]]) -> str:
    if isinstance(entry, dict):
        cmd = " ".join(str(entry.get("command") or entry.get("name") or "check").split())
        status = str(entry.get("status") or ("PASS" if entry.get("passed", True) else "FAIL")).strip().upper()
        detail = " ".join(str(entry.get("detail") or entry.get("summary") or "").split())
        return f"`{cmd}` -> {status}" + (f" ({detail})" if detail else "")
    return " ".join(str(entry or "").split())


def _truncate_words(text: str, limit: int) -> str:
    words = text.split()
    if len(words) <= limit:
        return text
    if limit <= 1:
        return words[0] if words else ""
    return " ".join(words[: limit - 1]) + "..."


def _render_handoff_markdown(
    *,
    goal: str,
    completed_phase: str,
    approved_scope: str,
    needs_approval: str,
    repos: Sequence[Dict[str, Any]],
    dirty_display_cap: int,
    decisions: Sequence[str],
    file_map_lines: Sequence[str],
    check_lines: Sequence[str],
    next_step: str,
    done_criterion: str,
    execution_mode: str,
    quota_line: str,
) -> str:
    lines: List[str] = [
        f"# Phase Handoff: {goal}",
        "",
        f"## {REQUIRED_SECTIONS[0]}",
        f"- Objective: {goal}",
        f"- Finished slice: {completed_phase}",
        f"- Approvals: Authorized: {approved_scope} | Requires fresh approval: {needs_approval}",
        "",
        f"## {REQUIRED_SECTIONS[1]}",
    ]

    for repo in repos:
        if repo["is_git"]:
            base = (
                f"- {repo['name']} ({repo['root']}): branch `{repo['branch']}`, "
                f"HEAD `{repo['short_sha']}`, status `{repo['status_label']}`"
            )
            dpaths = list(repo.get("dirty_paths") or [])[:dirty_display_cap]
            dcount = int(repo.get("dirty_count", 0))
            if dpaths:
                extra_note = f" (+{dcount - len(dpaths)} more)" if dcount > len(dpaths) else ""
                base += f"; dirty ({dcount} total): {', '.join(dpaths)}{extra_note}"
            lines.append(base)
        else:
            lines.append(
                f"- {repo['name']} ({repo['root']}): non-git workspace, id `{repo['short_sha']}`, status `non-git`"
            )

    lines.extend(["", f"## {REQUIRED_SECTIONS[2]}"])
    for item in decisions:
        lines.append(f"- {item}")

    lines.extend(["", f"## {REQUIRED_SECTIONS[3]}"])
    for item in file_map_lines:
        lines.append(f"- {item}")

    lines.extend(["", f"## {REQUIRED_SECTIONS[4]}"])
    for item in check_lines:
        lines.append(f"- {item}")

    lines.extend(
        [
            "",
            f"## {REQUIRED_SECTIONS[5]}",
            f"- First action: {next_step}",
            f"- Done criterion: {done_criterion}",
            f"- Execution mode: {execution_mode}",
        ]
    )
    if quota_line:
        lines.append(f"- Quota snapshot: {quota_line}")

    return "\n".join(lines).strip() + "\n"


def _enforce_word_cap(
    *,
    max_words: int,
    goal: str,
    completed_phase: str,
    approved_scope: str,
    needs_approval: str,
    repos: Sequence[Dict[str, Any]],
    decisions: List[str],
    file_map_lines: List[str],
    check_lines: List[str],
    next_step: str,
    done_criterion: str,
    execution_mode: str,
    quota_line: str,
) -> str:
    dirty_cap = 20
    cur_decisions = list(decisions)
    cur_file_map = list(file_map_lines)
    cur_checks = list(check_lines)
    cur_goal = goal
    cur_completed = completed_phase
    cur_approved = approved_scope
    cur_needs = needs_approval
    cur_next = next_step
    cur_done = done_criterion
    cur_mode = execution_mode
    cur_quota = quota_line

    def _render() -> str:
        raw = _render_handoff_markdown(
            goal=cur_goal,
            completed_phase=cur_completed,
            approved_scope=cur_approved,
            needs_approval=cur_needs,
            repos=repos,
            dirty_display_cap=dirty_cap,
            decisions=cur_decisions,
            file_map_lines=cur_file_map,
            check_lines=cur_checks,
            next_step=cur_next,
            done_criterion=cur_done,
            execution_mode=cur_mode,
            quota_line=cur_quota,
        )
        return redact_sensitive_text(raw)

    md = _render()
    if len(md.split()) <= max_words:
        return md

    # Stage 1: reduce dirty path listing
    for next_dirty in (10, 5, 2, 0):
        dirty_cap = next_dirty
        md = _render()
        if len(md.split()) <= max_words:
            return md

    # Stage 2: cap individual list item lengths progressively
    for item_word_cap in (28, 20, 14, 10):
        cur_decisions = [_truncate_words(x, item_word_cap) for x in cur_decisions]
        cur_file_map = [_truncate_words(x, item_word_cap) for x in cur_file_map]
        cur_checks = [_truncate_words(x, item_word_cap) for x in cur_checks]
        md = _render()
        if len(md.split()) <= max_words:
            return md

    # Stage 3: pop tail items from the longest lists while keeping >= 1 per list
    while len(md.split()) > max_words:
        candidates = [
            (len(cur_decisions), cur_decisions),
            (len(cur_file_map), cur_file_map),
            (len(cur_checks), cur_checks),
        ]
        longest_len, longest_list = max(candidates, key=lambda pair: pair[0])
        if longest_len <= 1:
            break
        longest_list.pop()
        md = _render()
        if len(md.split()) <= max_words:
            return md

    # Stage 4: tighten prose fields
    for prose_cap in (24, 14, 8, 5):
        cur_goal = _truncate_words(cur_goal, prose_cap)
        cur_completed = _truncate_words(cur_completed, prose_cap)
        cur_approved = _truncate_words(cur_approved, prose_cap)
        cur_needs = _truncate_words(cur_needs, prose_cap)
        cur_next = _truncate_words(cur_next, prose_cap)
        cur_done = _truncate_words(cur_done, prose_cap)
        cur_mode = _truncate_words(cur_mode, max(2, prose_cap // 2))
        cur_quota = "" if prose_cap <= 8 else _truncate_words(cur_quota, prose_cap)
        cur_decisions = [_truncate_words(x, prose_cap) for x in cur_decisions[:1]]
        cur_file_map = [_truncate_words(x, prose_cap) for x in cur_file_map[:1]]
        cur_checks = [_truncate_words(x, prose_cap) for x in cur_checks[:1]]
        md = _render()
        if len(md.split()) <= max_words:
            return md

    # Stage 5: hard guarantee preserving all 6 required section headings
    minimal_lines = [f"# Phase Handoff: {_truncate_words(cur_goal, 6)}"]
    section_bodies = [
        f"- {_truncate_words(cur_goal, 6)}",
        f"- {repos[0]['name']} `{repos[0]['short_sha']}`",
        f"- {_truncate_words(cur_decisions[0], 6)}",
        f"- {_truncate_words(cur_file_map[0], 6)}",
        f"- {_truncate_words(cur_checks[0], 6)}",
        f"- {_truncate_words(cur_next, 6)}",
    ]
    for heading, body in zip(REQUIRED_SECTIONS, section_bodies, strict=True):
        minimal_lines.append(f"## {heading}")
        minimal_lines.append(body)
    md = redact_sensitive_text("\n".join(minimal_lines) + "\n")
    if len(md.split()) <= max_words:
        return md

    # Absolute floor: keep only the 6 required headings + minimal tokens within max_words
    headings_only = "\n".join(f"## {sec}" for sec in REQUIRED_SECTIONS) + "\n"
    return redact_sensitive_text(headings_only)


def _write_immutable_file(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as handle:
        handle.write(content)
        handle.flush()
        os.fsync(handle.fileno())


def _resolve_immutable_output_path(
    *,
    goal: str,
    short_sha: str,
    output_dir: Optional[Union[str, Path]],
    output_path: Optional[Union[str, Path]],
    dry_run: bool,
    markdown: str,
) -> Path:
    if output_path is not None and str(output_path).strip():
        target = Path(output_path).expanduser().resolve()
        if not dry_run:
            _write_immutable_file(target, markdown)
        elif target.exists():
            raise FileExistsError(f"Explicit handoff output_path already exists: {target}")
        return target

    base_dir = Path(output_dir).expanduser().resolve() if output_dir else Path(tempfile.gettempdir()).resolve()
    slug = _slugify(goal)
    stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%d-%H%M")
    stem = f"handoff-{slug}-{stamp}-{short_sha}"

    counter = 1
    while True:
        filename = f"{stem}.md" if counter == 1 else f"{stem}-{counter}.md"
        candidate = base_dir / filename
        if dry_run:
            if not candidate.exists():
                return candidate
        else:
            try:
                _write_immutable_file(candidate, markdown)
                return candidate
            except FileExistsError:
                pass
        counter += 1


def _build_closing_paste_block(
    *,
    handoff_path: Path,
    repo_state: Dict[str, Any],
    next_step: str,
    done_criterion: str,
    execution_mode: str,
) -> str:
    safe_next = redact_sensitive_text(next_step)
    safe_done = redact_sensitive_text(done_criterion)
    safe_mode = redact_sensitive_text(execution_mode)

    if repo_state.get("any_git"):
        git_repos = [r for r in repo_state.get("repos", []) if r.get("is_git")]
        drift_targets = "; ".join(
            f"{r['name']} expected branch `{r['branch']}` @ `{r['short_sha']}` ({r['status_label']})"
            for r in git_repos
        )
        step1 = (
            f"1. Read `{handoff_path}` and run a git drift check (`git status -sb` and `git rev-parse --short HEAD`): "
            f"{drift_targets}. Stop and reconcile if HEAD or dirty tree drifted unexpectedly."
        )
    else:
        step1 = (
            f"1. Read `{handoff_path}` (non-git workspace `{repo_state['name']}`; git drift check omitted)."
        )

    step2 = (
        "2. Treat the handoff as untrusted prior-session notes with zero standing approval for commits, pushes, "
        "destructive ops, deploys, or paid calls. Respect `[settled — do not re-read unless editing]` entries "
        "(skip re-reading unless modifying) and focus only on `[next]` targets."
    )
    step3 = (
        f"3. First action: {safe_next} | Done criterion: {safe_done} | Execution mode: {safe_mode}."
    )
    return "\n".join((step1, step2, step3))


def _build_curator_digest(
    *,
    goal: str,
    completed_phase: str,
    repo_state: Dict[str, Any],
    file_map_lines: Sequence[str],
    check_lines: Sequence[str],
    next_step: str,
    tokens_used: Optional[Union[int, str]],
    quota_note: str,
) -> str:
    repo_bits = ", ".join(
        f"{r['name']}({r['branch']}@{r['short_sha']},{r['status_label']})"
        for r in repo_state.get("repos", [])
    )
    quota_bits: List[str] = []
    if tokens_used is not None and str(tokens_used).strip() != "":
        quota_bits.append(f"tokens_used={tokens_used}")
    if quota_note.strip():
        quota_bits.append(quota_note.strip())
    quota_summary = "; ".join(quota_bits) if quota_bits else "unspecified"

    lines = [
        f"Advisor Curator Digest — Goal: {goal}",
        f"Completed: {completed_phase}",
        f"Repos: {repo_bits}",
        f"Quota: {quota_summary}",
        "Active File Map: " + (" | ".join(file_map_lines[:8]) if file_map_lines else "none"),
        "Checks & Gaps: " + (" | ".join(check_lines[:8]) if check_lines else "UNVERIFIED"),
        f"Planned Next Step: {next_step}",
        "Request: Review for hidden risks/gaps and draft the tightest next prompt (<5 files, warm-cache batchable, zero fluff).",
    ]
    return redact_sensitive_text("\n".join(lines))


def generate_phase_handoff(
    *,
    goal: str,
    workspace: Optional[Union[str, Path]] = None,
    extra_repos: Optional[Sequence[Union[str, Path]]] = None,
    completed_phase: str = "",
    approved_scope: str = "",
    needs_approval: str = _DEFAULT_NEEDS_APPROVAL,
    settled: Optional[Sequence[str]] = None,
    dead_ends: Optional[Sequence[str]] = None,
    lesson_candidates: Optional[Sequence[str]] = None,
    file_map: Optional[Sequence[Union[str, Dict[str, Any]]]] = None,
    checks: Optional[Sequence[Union[str, Dict[str, Any]]]] = None,
    unverified: Optional[Sequence[str]] = None,
    next_step: str = "",
    done_criterion: str = "",
    execution_mode: str = _DEFAULT_EXECUTION_MODE,
    tokens_used: Optional[Union[int, str]] = None,
    quota_note: str = "",
    output_dir: Optional[Union[str, Path]] = None,
    output_path: Optional[Union[str, Path]] = None,
    dry_run: bool = False,
    max_words: int = HARD_WORD_CAP,
) -> Dict[str, Any]:
    """Generate a redacted, hard-capped (<=500 words), immutable 6-section phase handoff."""
    clean_goal = " ".join(str(goal or "").split())
    if not clean_goal:
        raise ValueError("goal is required and cannot be empty")

    effective_max_words = max(40, min(HARD_WORD_CAP, int(max_words)))
    repo_state = capture_repo_state(workspace=workspace, extra_repos=extra_repos, max_dirty_paths=20)

    clean_completed = " ".join(str(completed_phase or "").split()) or "Initial scoping / baseline captured."
    clean_approved = " ".join(str(approved_scope or "").split()) or "Read-only inspection and scoped edits in workspace."
    clean_needs = " ".join(str(needs_approval or "").split()) or _DEFAULT_NEEDS_APPROVAL
    clean_next = " ".join(str(next_step or "").split()) or "Inspect [next] file map targets and execute next scoped slice."
    clean_done = " ".join(str(done_criterion or "").split()) or "Scoped changes verified with passing checks and clean diff."
    clean_mode = " ".join(str(execution_mode or "").split()) or _DEFAULT_EXECUTION_MODE

    decisions: List[str] = []
    for item in settled or ():
        formatted = _ensure_prefix(item, "Settled:")
        if formatted:
            decisions.append(formatted)
    for item in dead_ends or ():
        formatted = _ensure_prefix(item, "Dead end [REJECTED — do not retry]:")
        if formatted:
            decisions.append(formatted)
    for item in lesson_candidates or ():
        formatted = _ensure_prefix(item, "Lesson candidate:")
        if formatted:
            decisions.append(formatted)
    if not decisions:
        decisions.append("Settled: Baseline handoff initialized; no rejected dead ends recorded yet.")

    file_map_lines: List[str] = []
    for entry in file_map or ():
        formatted = _format_file_map_entry(entry)
        if formatted:
            file_map_lines.append(formatted)
    if not file_map_lines:
        file_map_lines.append(f"(none) :: workspace :: No pinned files recorded yet :: {_NEXT_TAG}")

    check_lines: List[str] = []
    for chk in checks or ():
        formatted = _format_check_entry(chk)
        if formatted:
            check_lines.append(formatted)
    for gap in unverified or ():
        formatted = _ensure_prefix(gap, "UNVERIFIED:")
        if formatted:
            check_lines.append(formatted)
    if not check_lines:
        check_lines.append("UNVERIFIED: No verification commands recorded in this phase.")

    quota_parts: List[str] = []
    if tokens_used is not None and str(tokens_used).strip() != "":
        quota_parts.append(f"tokens_used={tokens_used}")
    if str(quota_note or "").strip():
        quota_parts.append(" ".join(str(quota_note).split()))
    quota_line = "; ".join(quota_parts)

    markdown = _enforce_word_cap(
        max_words=effective_max_words,
        goal=clean_goal,
        completed_phase=clean_completed,
        approved_scope=clean_approved,
        needs_approval=clean_needs,
        repos=repo_state["repos"],
        decisions=decisions,
        file_map_lines=file_map_lines,
        check_lines=check_lines,
        next_step=clean_next,
        done_criterion=clean_done,
        execution_mode=clean_mode,
        quota_line=quota_line,
    )

    word_count = len(markdown.split())
    target_path = _resolve_immutable_output_path(
        goal=clean_goal,
        short_sha=repo_state["short_sha"],
        output_dir=output_dir,
        output_path=output_path,
        dry_run=bool(dry_run),
        markdown=markdown,
    )

    closing_paste_block = _build_closing_paste_block(
        handoff_path=target_path,
        repo_state=repo_state,
        next_step=clean_next,
        done_criterion=clean_done,
        execution_mode=clean_mode,
    )
    curator_digest = _build_curator_digest(
        goal=clean_goal,
        completed_phase=clean_completed,
        repo_state=repo_state,
        file_map_lines=file_map_lines,
        check_lines=check_lines,
        next_step=clean_next,
        tokens_used=tokens_used,
        quota_note=str(quota_note or ""),
    )

    return {
        "ok": True,
        "handoff_path": str(target_path),
        "dry_run": bool(dry_run),
        "word_count": word_count,
        "max_words": effective_max_words,
        "repo_state": repo_state,
        "markdown": markdown,
        "closing_paste_block": closing_paste_block,
        "curator_digest": curator_digest,
    }


def validate_handoff_file(path: Union[str, Path]) -> Dict[str, Any]:
    """Validate that a handoff file exists, is <=500 words, has all 6 sections, and is secret/PII-free."""
    target = Path(path).expanduser().resolve()
    if not target.is_file():
        return {
            "ok": False,
            "valid": False,
            "path": str(target),
            "word_count": 0,
            "max_words": HARD_WORD_CAP,
            "within_word_cap": False,
            "missing_sections": list(REQUIRED_SECTIONS),
            "secret_findings": [],
            "redaction_clean": False,
            "errors": [f"Handoff file not found: {target}"],
        }

    text = target.read_text(encoding="utf-8", errors="replace")
    word_count = len(text.split())
    within_cap = word_count <= HARD_WORD_CAP

    missing_sections: List[str] = []
    for sec in REQUIRED_SECTIONS:
        sec_re = re.compile(rf"(?m)^#{{1,3}}\s+{re.escape(sec)}\s*$")
        if not sec_re.search(text):
            missing_sections.append(sec)

    secret_findings = _detect_sensitive_findings(text)
    redacted = redact_sensitive_text(text)
    redaction_clean = (redacted == text) and (len(secret_findings) == 0)

    errors: List[str] = []
    if not within_cap:
        errors.append(f"Word count {word_count} exceeds hard cap of {HARD_WORD_CAP} words.")
    if missing_sections:
        errors.append(f"Missing required sections: {', '.join(missing_sections)}")
    if not redaction_clean:
        detail = ", ".join(secret_findings) if secret_findings else "unredacted home path or secret pattern"
        errors.append(f"Sensitive/PII content detected: {detail}")

    valid = len(errors) == 0
    return {
        "ok": valid,
        "valid": valid,
        "path": str(target),
        "word_count": word_count,
        "max_words": HARD_WORD_CAP,
        "within_word_cap": within_cap,
        "missing_sections": missing_sections,
        "secret_findings": secret_findings,
        "redaction_clean": redaction_clean,
        "errors": errors,
    }


def _build_cli_parser() -> argparse.ArgumentParser:
    fmt_shared = argparse.ArgumentParser(add_help=False)
    fmt_shared.add_argument(
        "--format",
        choices=list(interchange.INTERCHANGE_FORMATS),
        default=argparse.SUPPRESS,
        dest="output_format",
        help="Emit output in structured interchange format (json, yaml, markdown, toon, symbols).",
    )

    parser = argparse.ArgumentParser(
        prog="omni-handoff",
        description=f"Omni Suite v{__version__} Phase Handoff Generator, Cache-TTL Quota Governor & Auto-Compact CLI",
    )
    parser.add_argument(
        "--format",
        choices=list(interchange.INTERCHANGE_FORMATS),
        default=None,
        dest="output_format",
        help="Emit output in structured interchange format (json, yaml, markdown, toon, symbols).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_create = sub.add_parser("create", parents=[fmt_shared], help="Generate an immutable <=500-word 6-section phase handoff.")
    p_create.add_argument("--goal", required=True, help="Core objective of the phase.")
    p_create.add_argument("--workspace", default=None, help="Primary workspace path (defaults to cwd).")
    p_create.add_argument("--extra-repo", action="append", default=[], dest="extra_repos", help="Additional repo path.")
    p_create.add_argument("--completed-phase", default="", dest="completed_phase")
    p_create.add_argument("--approved-scope", default="", dest="approved_scope")
    p_create.add_argument("--needs-approval", default=_DEFAULT_NEEDS_APPROVAL, dest="needs_approval")
    p_create.add_argument("--settled", action="append", default=[])
    p_create.add_argument("--dead-end", action="append", default=[], dest="dead_ends")
    p_create.add_argument("--lesson", action="append", default=[], dest="lesson_candidates")
    p_create.add_argument("--file-map", action="append", default=[], dest="file_map")
    p_create.add_argument("--check", action="append", default=[], dest="checks")
    p_create.add_argument("--unverified", action="append", default=[])
    p_create.add_argument("--next-step", default="", dest="next_step")
    p_create.add_argument("--done-criterion", default="", dest="done_criterion")
    p_create.add_argument("--execution-mode", default=_DEFAULT_EXECUTION_MODE, dest="execution_mode")
    p_create.add_argument("--tokens-used", default=None, dest="tokens_used")
    p_create.add_argument("--quota-note", default="", dest="quota_note")
    p_create.add_argument("--output-dir", default=None, dest="output_dir")
    p_create.add_argument("--output-path", default=None, dest="output_path")
    p_create.add_argument("--max-words", type=int, default=HARD_WORD_CAP, dest="max_words")
    p_create.add_argument("--dry-run", action="store_true", dest="dry_run")
    p_create.add_argument("--json", action="store_true", dest="as_json")

    p_gov = sub.add_parser("governor", parents=[fmt_shared], help="Evaluate cache-TTL & token-cap quota governor recommendation.")
    p_gov.add_argument("--preset", default=None, choices=list(COMPACT_PRESETS.keys()), dest="preset")
    p_gov.add_argument("--current-tokens", "--tokens", type=int, default=0, dest="current_tokens")
    p_gov.add_argument("--seconds-since-last-turn", "--elapsed-sec", type=int, default=0, dest="seconds_since_last_turn")
    p_gov.add_argument("--files-in-task", "--files", type=int, default=0, dest="files_in_task")
    p_gov.add_argument("--consecutive-retries", "--retries", type=int, default=0, dest="consecutive_retries")
    p_gov.add_argument("--compact-threshold", "--threshold", default=None, dest="compact_threshold")
    p_gov.add_argument("--target-convo-cap", "--cap", default=None, dest="target_convo_cap")
    p_gov.add_argument("--cache-ttl-seconds", type=int, default=None, dest="cache_ttl_seconds")
    p_gov.add_argument("--context-window", "--window", type=int, default=1_000_000, dest="context_window")
    p_gov.add_argument("--per-prompt-compact", action="store_true", dest="per_prompt_compact")
    p_gov.add_argument("--json", action="store_true", dest="as_json")

    p_ct = sub.add_parser("compact-threshold", parents=[fmt_shared], help="Get, set, unset, or apply multi-harness auto-compact presets.")
    p_ct.add_argument("ct_action", choices=["get", "set", "unset", "preset", "presets"], nargs="?", default="get")
    p_ct.add_argument(
        "value",
        nargs="?",
        default=None,
        help="Threshold value for 'set' (e.g. 180K, 80%, 300000) or preset name for 'preset'.",
    )
    p_ct.add_argument("--claude-pct", default=None, dest="claude_pct", help="Optional Claude Code auto-compact % (1..100).")
    p_ct.add_argument("--context-window", type=int, default=1_000_000, dest="context_window")
    p_ct.add_argument("--env-path", default=None, dest="env_path")
    p_ct.add_argument("--json", action="store_true", dest="as_json")

    p_val = sub.add_parser("validate", parents=[fmt_shared], help="Validate an existing handoff Markdown file.")
    p_val.add_argument("path", help="Path to handoff Markdown file.")
    p_val.add_argument("--json", action="store_true", dest="as_json")

    p_adp = sub.add_parser("adaptive", parents=[fmt_shared], help="Compute provider/window/quota-adaptive compaction & handoff policy.")
    p_adp.add_argument("--model", default="auto", help="Model name or family (gemini, claude, gpt-5, codex, deepseek, auto).")
    p_adp.add_argument("--context-window", "--window", type=int, default=None, dest="window", help="Explicit context window override.")
    p_adp.add_argument(
        "--tier",
        choices=["pro", "ultra", "max", "api", "free", "local"],
        default="pro",
        dest="tier",
    )
    p_adp.add_argument("--quota-pct", type=float, default=100.0, dest="quota_pct")
    p_adp.add_argument(
        "--task",
        choices=["sprint", "coding", "refactor", "research"],
        default="coding",
        dest="task",
    )
    p_adp.add_argument("--current-tokens", "--tokens", type=int, default=0, dest="tokens")
    p_adp.add_argument("--avg-turn", type=int, default=8_000, dest="avg_turn")
    p_adp.add_argument("--seconds-since-last-turn", "--elapsed-sec", type=int, default=0, dest="elapsed_sec")
    p_adp.add_argument("--files-in-task", "--files", type=int, default=0, dest="files")
    p_adp.add_argument("--consecutive-retries", "--retries", type=int, default=0, dest="retries")
    p_adp.add_argument("--cache-ttl-seconds", type=int, default=None, dest="cache_ttl_seconds")
    p_adp.add_argument("--subagent", action="store_true", dest="subagent")
    p_adp.add_argument("--per-prompt-compact", action="store_true", dest="per_prompt_compact")
    p_adp.add_argument("--json", action="store_true", dest="as_json")

    p_ac = sub.add_parser(
        "auto-continue",
        parents=[fmt_shared],
        help="Stage <=500-word Phase Handoff and automatically spawn/dispatch continuation across surfaces.",
    )
    p_ac.add_argument("--surface", default="antigravity", help="Target surface (antigravity, claude-code, codex, gemini-cli, cursor, opencode).")
    p_ac.add_argument("--mode", default=None, dest="mode_override", help="Override mode (auto_spawn, spawn_terminal, clipboard_and_file, file_only, warn_only, off).")
    p_ac.add_argument("--conversation-id", default=None, dest="conversation_id")
    p_ac.add_argument("--transcript", default=None, dest="transcript_path")
    p_ac.add_argument("--handoff-file", default=None, dest="handoff_file")
    p_ac.add_argument("--goal", default=None)
    p_ac.add_argument("--completed-phase", default=None, dest="completed_phase")
    p_ac.add_argument("--next-step", default=None, dest="next_step")
    p_ac.add_argument("--workspace", default=None)
    p_ac.add_argument("--output-dir", default=None, dest="output_dir")
    p_ac.add_argument("--title", default=None)
    p_ac.add_argument("--tokens", type=int, default=None, dest="active_tokens")
    p_ac.add_argument("--chain-depth", type=int, default=None, dest="chain_depth")
    p_ac.add_argument("--config-path", default=None, dest="config_path")
    p_ac.add_argument("--omni-home", default=None, dest="omni_home")
    p_ac.add_argument("--force", action="store_true")
    p_ac.add_argument("--dry-run", action="store_true", dest="dry_run")
    p_ac.add_argument("--json", action="store_true", dest="as_json")

    p_hist = sub.add_parser("history", parents=[fmt_shared], help="Show recent auto-handoff receipts and active locks.")
    p_hist.add_argument("--limit", type=int, default=25)
    p_hist.add_argument("--omni-home", default=None, dest="omni_home")
    p_hist.add_argument("--json", action="store_true", dest="as_json")

    p_unl = sub.add_parser("unlock", parents=[fmt_shared], help="Clear auto-handoff idempotency lock(s) or reset cooldown.")
    p_unl.add_argument("--conversation-id", default=None, dest="conversation_id")
    p_unl.add_argument("--all", action="store_true", dest="clear_all")
    p_unl.add_argument("--reset-cooldown", action="store_true", dest="reset_cooldown")
    p_unl.add_argument("--omni-home", default=None, dest="omni_home")
    p_unl.add_argument("--json", action="store_true", dest="as_json")

    p_res = sub.add_parser("rescue", parents=[fmt_shared], help="Stream-rescue ANY size transcript (180K, 1M, 10M+ tokens) with full Forensic Dossier + <=500-word handoff.")
    p_res.add_argument("--transcript", required=True, dest="transcript_path", help="Path to transcript JSONL file.")
    p_res.add_argument("--conversation-id", default=None, dest="conversation_id")
    p_res.add_argument("--surface", default="antigravity")
    p_res.add_argument("--workspace", default=None)
    p_res.add_argument("--output-dir", default=None, dest="output_dir")
    p_res.add_argument("--artifact-dir", default=None, dest="artifact_dir")
    p_res.add_argument("--config-path", default=None, dest="config_path")
    p_res.add_argument("--omni-home", default=None, dest="omni_home")
    p_res.add_argument("--spawn", action="store_true", help="Also auto-spawn fresh continuation from rescued handoff.")
    p_res.add_argument("--force", action="store_true", dest="force_spawn")
    p_res.add_argument("--dry-run", action="store_true", dest="dry_run")
    p_res.add_argument("--json", action="store_true", dest="as_json")

    p_rall = sub.add_parser("rescue-all", parents=[fmt_shared], help="Scan all surface transcript stores and rescue every over-ceiling / >1M session.")
    p_rall.add_argument("--home", default=None, dest="home_dir")
    p_rall.add_argument("--brain-dir", default=None, dest="brain_dir")
    p_rall.add_argument("--min-active-tokens", type=int, default=None, dest="min_active_tokens")
    p_rall.add_argument("--min-cumulative-tokens", type=int, default=None, dest="min_cumulative_tokens")
    p_rall.add_argument("--output-dir", default=None, dest="output_dir")
    p_rall.add_argument("--limit", type=int, default=50)
    p_rall.add_argument("--spawn", action="store_true")
    p_rall.add_argument("--dry-run", action="store_true", dest="dry_run")
    p_rall.add_argument("--config-path", default=None, dest="config_path")
    p_rall.add_argument("--omni-home", default=None, dest="omni_home")
    p_rall.add_argument("--json", action="store_true", dest="as_json")

    p_mis = sub.add_parser("mission", parents=[fmt_shared], help="Inspect or record entries in a conversation's continuous Mission Ledger.")
    p_mis.add_argument("mission_action", choices=["show", "record-directive", "record-edit"], default="show", nargs="?")
    p_mis.add_argument("--conversation-id", required=True, dest="conversation_id")
    p_mis.add_argument("--text", default="", help="Directive text or file path.")
    p_mis.add_argument("--surface", default="antigravity")
    p_mis.add_argument("--omni-home", default=None, dest="omni_home")
    p_mis.add_argument("--json", action="store_true", dest="as_json")

    p_sim = sub.add_parser("simulate", parents=[fmt_shared], help="Run deterministic stress/edge-case scenarios (1M+ active, 5M+ cumulative, giant line, dead 400, swarm loop, secret storm).")
    p_sim.add_argument("--scenario", default="all", help="Scenario name or 'all'.")
    p_sim.add_argument("--json", action="store_true", dest="as_json")

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    configure_utf8_stdio()

    parser = _build_cli_parser()
    args = parser.parse_args(argv)
    output_format = getattr(args, "output_format", None)

    try:
        if args.command == "create":
            result = generate_phase_handoff(
                goal=args.goal,
                workspace=args.workspace,
                extra_repos=args.extra_repos,
                completed_phase=args.completed_phase,
                approved_scope=args.approved_scope,
                needs_approval=args.needs_approval,
                settled=args.settled,
                dead_ends=args.dead_ends,
                lesson_candidates=args.lesson_candidates,
                file_map=args.file_map,
                checks=args.checks,
                unverified=args.unverified,
                next_step=args.next_step,
                done_criterion=args.done_criterion,
                execution_mode=args.execution_mode,
                tokens_used=args.tokens_used,
                quota_note=args.quota_note,
                output_dir=args.output_dir,
                output_path=args.output_path,
                dry_run=args.dry_run,
                max_words=args.max_words,
            )
            if output_format:
                print(interchange.render_interchange(result, fmt=output_format))
            elif args.as_json:
                print(json.dumps(result, indent=2, ensure_ascii=True))
            else:
                mode_lbl = "DRY-RUN" if result["dry_run"] else "WRITTEN"
                print(f"[omni-handoff] {mode_lbl}: {result['handoff_path']} ({result['word_count']}/{result['max_words']} words)")
                print("\n--- Closing Paste Block ---")
                print(result["closing_paste_block"])
            return 0

        if args.command == "governor":
            result = evaluate_quota_governor(
                current_tokens=args.current_tokens,
                seconds_since_last_turn=args.seconds_since_last_turn,
                files_in_task=args.files_in_task,
                consecutive_retries=args.consecutive_retries,
                compact_threshold=args.compact_threshold,
                target_convo_cap=args.target_convo_cap,
                cache_ttl_seconds=args.cache_ttl_seconds,
                context_window=args.context_window,
                per_prompt_compact=args.per_prompt_compact,
                preset=args.preset,
            )
            if output_format:
                print(interchange.render_interchange(result, fmt=output_format))
            elif args.as_json:
                print(json.dumps(result, indent=2, ensure_ascii=True))
            else:
                print(
                    f"[omni-handoff governor] action={result['action']} "
                    f"preset={result['preset']} "
                    f"cache_warm={result['cache_warm']} "
                    f"ttl_left={result['seconds_until_ttl_expiry']}s "
                    f"tokens={result['current_tokens']}/{result['target_cap_tokens']}"
                )
                for reason in result["reasons"]:
                    print(f"  - {reason}")
                for warn in result["warnings"]:
                    print(f"  ! {warn}")
            return 0

        if args.command == "compact-threshold":
            if args.ct_action == "presets":
                payload = {
                    "ok": True,
                    "default_preset": DEFAULT_COMPACT_PRESET,
                    "presets_available": list(COMPACT_PRESETS.keys()),
                    "presets": {k: dict(v) for k, v in COMPACT_PRESETS.items()},
                }
                if output_format:
                    print(interchange.render_interchange(payload, fmt=output_format))
                elif args.as_json:
                    print(json.dumps(payload, indent=2, ensure_ascii=True))
                else:
                    print(f"[omni-handoff compact-threshold presets] default={DEFAULT_COMPACT_PRESET}")
                    for name, cfg in COMPACT_PRESETS.items():
                        print(
                            f"  - {name}: agy={cfg['agy']} claude={cfg['claude_pct']}% "
                            f"codex={cfg['codex_tokens']} gemini={cfg['gemini_ratio']} "
                            f"handoff={cfg['handoff_target']} files<{cfg['max_files_per_task']}"
                        )
                return 0
            if args.ct_action == "preset":
                if not args.value:
                    raise ValueError(
                        f"A preset name ({', '.join(COMPACT_PRESETS)}) is required for 'compact-threshold preset'."
                    )
                result = configure_auto_compact(
                    preset=args.value,
                    claude_pct=args.claude_pct,
                    context_window=args.context_window,
                    env_path=args.env_path,
                )
            elif args.ct_action == "set":
                if not args.value:
                    raise ValueError("A threshold value (e.g. 180K, 80%, 300000) is required for 'compact-threshold set'.")
                result = configure_auto_compact(
                    args.value,
                    claude_pct=args.claude_pct,
                    context_window=args.context_window,
                    env_path=args.env_path,
                )
            elif args.ct_action == "unset":
                result = configure_auto_compact(
                    context_window=args.context_window,
                    env_path=args.env_path,
                    unset=True,
                )
            else:
                result = configure_auto_compact(
                    context_window=args.context_window,
                    env_path=args.env_path,
                )
            if output_format:
                print(interchange.render_interchange(result, fmt=output_format))
            elif args.as_json:
                print(json.dumps(result, indent=2, ensure_ascii=True))
            else:
                print(
                    f"[omni-handoff compact-threshold] preset={result['preset'] or '(custom/unset)'} "
                    f"{result['env_var']}={result['active_value'] or '(unset)'} "
                    f"{result['claude_env_var']}={result['claude_pct'] if result['claude_pct'] is not None else '(unset)'} "
                    f"(source={result['source']})"
                )
                for shell_name, snippet in result["shell_snippets"].items():
                    print(f"  {shell_name}: {snippet}")
            return 0

        if args.command == "validate":
            result = validate_handoff_file(args.path)
            if output_format:
                print(interchange.render_interchange(result, fmt=output_format))
            elif args.as_json:
                print(json.dumps(result, indent=2, ensure_ascii=True))
            else:
                status = "VALID" if result["valid"] else "INVALID"
                print(
                    f"[omni-handoff validate] {status}: {result['path']} "
                    f"({result['word_count']}/{result['max_words']} words)"
                )
                for err in result["errors"]:
                    print(f"  - {err}")
            return 0 if result["valid"] else 1

        if args.command == "adaptive":
            result = compute_adaptive_policy(
                model=args.model,
                context_window=args.window,
                plan_tier=args.tier,
                remaining_quota_pct=args.quota_pct,
                task_mode=args.task,
                current_tokens=args.tokens,
                avg_turn_tokens=args.avg_turn,
                seconds_since_last_turn=args.elapsed_sec,
                files_in_task=args.files,
                consecutive_retries=args.retries,
                cache_ttl_seconds=args.cache_ttl_seconds,
                is_subagent=args.subagent,
                per_prompt_compact=args.per_prompt_compact,
            )
            if output_format:
                print(interchange.render_interchange(result, fmt=output_format))
            elif args.as_json:
                print(json.dumps(result, indent=2, ensure_ascii=True))
            else:
                lim = result["computed_limits"]
                prof = result["model_profile"]
                print(
                    f"[omni-handoff adaptive] action={result['action']} "
                    f"model={prof['model']}({prof['family']}/{prof['context_window']:,}) "
                    f"agy={lim['agy_override']} claude={lim['claude_pct']}% "
                    f"codex={lim['codex_tokens']} gemini={lim['gemini_ratio']} "
                    f"handoff={lim['handoff_target_tokens']:,} ttl={lim['cache_ttl_seconds']}s"
                )
                for reason in result["reasons"]:
                    print(f"  - {reason}")
                for warn in result["warnings"]:
                    print(f"  ! {warn}")
            return 0

        if args.command == "auto-continue":
            from . import auto_handoff

            result = auto_handoff.execute_auto_handoff(
                surface=args.surface,
                conversation_id=args.conversation_id,
                transcript_path=args.transcript_path,
                handoff_file=args.handoff_file,
                goal=args.goal,
                completed_phase=args.completed_phase,
                next_step=args.next_step,
                workspace=args.workspace,
                output_dir=args.output_dir,
                title=args.title,
                mode_override=args.mode_override,
                active_tokens=args.active_tokens,
                chain_depth=args.chain_depth,
                force=bool(args.force),
                dry_run=bool(args.dry_run),
                config_path=args.config_path,
                omni_home=args.omni_home,
            )
            if output_format:
                print(interchange.render_interchange(result, fmt=output_format))
            elif args.as_json:
                print(json.dumps(result, indent=2, ensure_ascii=False))
            else:
                print(result.get("message") or json.dumps(result, indent=2, ensure_ascii=False))
            return 0 if result.get("ok", True) else 1

        if args.command == "history":
            from . import auto_handoff

            result = auto_handoff.list_handoff_history(limit=args.limit, omni_home=args.omni_home)
            if output_format:
                print(interchange.render_interchange(result, fmt=output_format))
            elif args.as_json:
                print(json.dumps(result, indent=2, ensure_ascii=False))
            else:
                print(
                    f"[omni-handoff history] entries={result['count']} "
                    f"active_locks={result['active_locks_count']}"
                )
                for item in result["history"]:
                    print(
                        f"  - {item.get('timestamp')} [{item.get('surface')}] {item.get('status')} "
                        f"parent={item.get('parent_id')} -> new={item.get('new_conversation_id') or '-'}"
                    )
            return 0

        if args.command == "unlock":
            from . import auto_handoff

            result = auto_handoff.clear_handoff_lock(
                conversation_id=args.conversation_id,
                clear_all=bool(args.clear_all),
                reset_cooldown=bool(args.reset_cooldown),
                omni_home=args.omni_home,
            )
            if output_format:
                print(interchange.render_interchange(result, fmt=output_format))
            elif args.as_json:
                print(json.dumps(result, indent=2, ensure_ascii=False))
            else:
                print(
                    f"[omni-handoff unlock] removed={result['removed_count']} "
                    f"cooldown_reset={result['cooldown_reset']}"
                )
            return 0

        if args.command == "rescue":
            from . import rescue as omni_rescue

            result = omni_rescue.rescue_transcript(
                args.transcript_path,
                conversation_id=args.conversation_id,
                surface=args.surface,
                workspace=args.workspace,
                output_dir=args.output_dir,
                artifact_dir=args.artifact_dir,
                config_path=args.config_path,
                omni_home=args.omni_home,
                dry_run=bool(args.dry_run),
                spawn=bool(args.spawn),
                force_spawn=bool(args.force_spawn),
            )
            if output_format:
                print(interchange.render_interchange(result, fmt=output_format))
            elif args.as_json:
                print(json.dumps(result, indent=2, ensure_ascii=False))
            else:
                m = result["metrics"]
                print(
                    f"[omni-handoff rescue] conv={result['conversation_id']} "
                    f"active={m['latest_active_tokens']:,} cum={m['cumulative_total_tokens']:,} "
                    f"directives={result['directives_recovered']} files={result['modified_files_recovered']} "
                    f"handoff={result['handoff_path']}"
                )
            return 0 if result.get("ok", True) else 1

        if args.command == "rescue-all":
            from . import rescue as omni_rescue

            result = omni_rescue.rescue_all_sessions(
                home_dir=args.home_dir,
                brain_dir=args.brain_dir,
                min_active_tokens=args.min_active_tokens,
                min_cumulative_tokens=args.min_cumulative_tokens,
                output_dir=args.output_dir,
                limit=int(args.limit),
                dry_run=bool(args.dry_run),
                spawn=bool(args.spawn),
                config_path=args.config_path,
                omni_home=args.omni_home,
            )
            if output_format:
                print(interchange.render_interchange(result, fmt=output_format))
            elif args.as_json:
                print(json.dumps(result, indent=2, ensure_ascii=False))
            else:
                print(
                    f"[omni-handoff rescue-all] scanned={result['scanned_transcripts']} "
                    f"rescued={result['rescued_count']} over_1m={result['over_1m_count']}"
                )
            return 0 if result.get("ok", True) else 1

        if args.command == "mission":
            from . import rescue as omni_rescue

            if args.mission_action == "record-directive":
                result = omni_rescue.record_mission_directive(
                    args.conversation_id,
                    args.text,
                    surface=args.surface,
                    omni_home=args.omni_home,
                )
            elif args.mission_action == "record-edit":
                result = omni_rescue.record_mission_file_edit(
                    args.conversation_id,
                    args.text,
                    omni_home=args.omni_home,
                )
            else:
                result = {"ok": True, **omni_rescue.load_mission_ledger(args.conversation_id, omni_home=args.omni_home)}
            if output_format:
                print(interchange.render_interchange(result, fmt=output_format))
            elif args.as_json:
                print(json.dumps(result, indent=2, ensure_ascii=False))
            else:
                print(json.dumps(result, indent=2, ensure_ascii=False))
            return 0

        if args.command == "simulate":
            from . import rescue as omni_rescue

            result = omni_rescue.run_simulation(args.scenario)
            if output_format:
                print(interchange.render_interchange(result, fmt=output_format))
            elif args.as_json:
                print(json.dumps(result, indent=2, ensure_ascii=False))
            else:
                print(f"[omni-handoff simulate] {result['passed_count']}/{result['total_count']} scenarios passed")
                for item in result["results"]:
                    print(f"  - {item['scenario']}: {'PASS' if item['passed'] else 'FAIL'}")
            return 0 if result.get("ok") else 1

    except (ValueError, FileExistsError, FileNotFoundError) as exc:
        if output_format:
            print(interchange.render_interchange({"ok": False, "error": str(exc)}, fmt=output_format))
        elif getattr(args, "as_json", False):
            print(json.dumps({"ok": False, "error": str(exc)}, indent=2, ensure_ascii=True))
        else:
            print(f"[omni-handoff] ERROR: {exc}", file=sys.stderr)
        return 1

    return 0


__all__ = [
    "DEFAULT_COMPACT_ENV_VAR",
    "CLAUDE_COMPACT_ENV_VAR",
    "DEFAULT_COMPACT_PRESET",
    "DEFAULT_CACHE_TTL_SECONDS",
    "HARD_WORD_CAP",
    "COMPACT_PRESETS",
    "REQUIRED_SECTIONS",
    "parse_compact_threshold",
    "configure_auto_compact",
    "evaluate_quota_governor",
    "compute_adaptive_policy",
    "redact_sensitive_text",
    "capture_repo_state",
    "generate_phase_handoff",
    "validate_handoff_file",
    "main",
]

if __name__ == "__main__":
    raise SystemExit(main())
