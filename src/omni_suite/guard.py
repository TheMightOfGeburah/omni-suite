"""Portable pre-execution command safety guard and harness hook manager (``omni-guard``).

Evaluates shell commands and agent hook JSON payloads (Gemini CLI, Claude Code,
Codex, Cursor, and generic harnesses) against configurable regex safety rules.
Supports isolated, timestamped-backup, idempotent hook installation across clients.

Pure Python >=3.10 standard library only.
"""

from __future__ import annotations

import argparse
import ast
import copy
import datetime as _dt
import json
import os
import re
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

try:
    import tomllib  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - Python 3.10 fallback
    tomllib = None  # type: ignore[assignment]

from . import configure_utf8_stdio, get_omni_home

DEFAULT_RULES: List[Dict[str, Any]] = [
    {
        "id": "no-destructive-rm-root",
        "action": "block",
        "pattern": (
            r"(?i)(?:\brm\s+(?:(?:-[a-z]*r[a-z]*|-[a-z]*f[a-z]*|--recursive|--force|--no-preserve-root)\s+){1,4}"
            r"(?:/\*(?:\s|$|[;&|])|/(?:\s|$|[;&|])|~(?:/\*|/?(?:\s|$|[;&|]))|\$HOME(?:/\*|/?(?:\s|$|[;&|])))"
            r"|\b(?:rd|rmdir)\s+(?:/s\s+/q|/q\s+/s)\s+[a-z]:[\\/](?:\s|$|[;&|])"
            r"|\bremove-item\b[^\n;|&]*-recurse[^\n;|&]*\s+[a-z]:[\\/](?:\s|$|[;&|]))"
        ),
        "message": "Blocked recursive forced deletion targeting root, home, or drive root directory.",
    },
    {
        "id": "no-force-push-main",
        "action": "block",
        "pattern": (
            r"(?i)\bgit\s+push\b(?:"
            r"[^\n;|&]*\s(?:--force(?!-with-lease)|-f)\b[^\n;|&]*\b(?:main|master)\b"
            r"|[^\n;|&]*\b(?:main|master)\b[^\n;|&]*\s(?:--force(?!-with-lease)|-f)\b"
            r"|[^\n;|&]*\s\+(?:main|master)\b)"
        ),
        "message": "Blocked force-push to protected main/master branch.",
    },
    {
        "id": "no-hard-reset-blind",
        "action": "warn",
        "pattern": (
            r"(?i)\bgit\s+(?:reset\s+[^\n;|&]*--hard\b"
            r"|clean\s+[^\n;|&]*-[a-z]*f[a-z]*d"
            r"|clean\s+[^\n;|&]*-[a-z]*d[a-z]*f"
            r"|checkout\s+--\s+\.\s*(?:$|[;&|]))"
        ),
        "message": "Warning: destructive git reset/clean discards uncommitted local changes.",
    },
    {
        "id": "no-secret-echo",
        "action": "block",
        "pattern": (
            r"(?i)(?:\b(?:echo|printf|write-output|write-host)\b[^\n;|&]*"
            r"(?:\$(?:env:)?|%)?[A-Z0-9_]*(?:API_KEY|SECRET_KEY|ACCESS_TOKEN|AUTH_TOKEN|PRIVATE_KEY|CLIENT_SECRET|PASSWORD|PASSWD)\b"
            r"|\bprintenv\b(?:\s*$|\s+[^\n;|&]*(?:KEY|TOKEN|SECRET|PASS))"
            r"|\b(?:get-childitem|gci|dir|ls)\s+env:\s*(?:$|[;&|])"
            r"|\b(?:cat|type|head|tail|more|less|get-content|gc)\b[^\n;|&]*"
            r"(?:(?:^|[\s/\\])\.env(?:\.[a-z0-9_-]+)?(?<!\.example)(?<!\.sample)(?<!\.template)(?:\s|$|[;&|])|id_rsa\b|id_ed25519\b|\.pem\b))"
        ),
        "message": "Blocked command that prints secret environment variables or private credential files.",
    },
    {
        "id": "no-tls-disable-global",
        "action": "block",
        "pattern": (
            r"(?i)(?:\bNODE_TLS_REJECT_UNAUTHORIZED\s*=\s*[\"']?0[\"']?"
            r"|\bPYTHONHTTPSVERIFY\s*=\s*[\"']?0[\"']?"
            r"|\bGIT_SSL_NO_VERIFY\s*=\s*[\"']?(?:1|true)[\"']?"
            r"|\bcurl\b[^\n;|&]*(?:\s-k\b|\s--insecure\b)"
            r"|\bwget\b[^\n;|&]*--no-check-certificate\b)"
        ),
        "message": "Blocked command that disables TLS/SSL certificate verification.",
    },
    {
        "id": "no-pipe-curl-sh",
        "action": "block",
        "pattern": (
            r"(?i)(?:\b(?:curl|wget)\b[^\n|]*\|\s*(?:sudo\s+)?(?:ba|z|da|k|a)?sh\b"
            r"|\b(?:iwr|irm|invoke-webrequest|invoke-restmethod)\b[^\n|]*\|\s*(?:iex|invoke-expression)\b)"
        ),
        "message": "Blocked piping remote download directly into a shell interpreter.",
    },
]

SUPPORTED_HOOK_CLIENTS: Tuple[str, ...] = (
    "antigravity",
    "gemini-cli",
    "claude-code",
    "codex",
    "cursor",
)

SECURITY_RISK_LEVELS: Tuple[str, ...] = ("LOW", "MEDIUM", "HIGH", "UNKNOWN")
CONFIRMATION_POLICIES: Tuple[str, ...] = ("never_confirm", "always_confirm", "confirm_risky")

_RISK_RANK: Dict[str, int] = {
    "LOW": 1,
    "MEDIUM": 2,
    "HIGH": 3,
}

_RISK_RAIL_SPECS: Tuple[Tuple[str, str, re.Pattern[str], str], ...] = (
    (
        "pipe_to_shell",
        "HIGH",
        re.compile(
            r"(?i)(?:\b(?:curl|wget)\b[^\n|]*\|\s*(?:sudo\s+)?(?:(?:ba|z|da|k|a)?sh|python[0-9.]*|perl|ruby|node)\b"
            r"|\b(?:iwr|irm|invoke-webrequest|invoke-restmethod)\b[^\n|]*\|\s*(?:iex|invoke-expression)\b)"
        ),
        "Piping remote content directly into an interpreter or shell.",
    ),
    (
        "destructive_fs",
        "HIGH",
        re.compile(
            r"(?i)(?:\brm\s+(?:(?:-[a-z]*[rf][a-z]*|--recursive|--force|--no-preserve-root)\s+){1,4}\S+"
            r"|\b(?:rd|rmdir)\s+(?:/s\b|/q\b)[^\n;|&]*/s\b"
            r"|\b(?:rd|rmdir)\s+/s\b"
            r"|\bremove-item\b[^\n;|&]*-recurse\b"
            r"|\b(?:mkfs(?:\.[a-z0-9]+)?|shred|diskpart)\b"
            r"|\bdd\s+if="
            r"|\bgit\s+push\b[^\n;|&]*(?:\s(?:--force(?!-with-lease)|-f)\b|\s\+(?:main|master)\b)"
            r"|\bgit\s+(?:reset\s+[^\n;|&]*--hard\b|clean\s+[^\n;|&]*-(?:[a-z]*f[a-z]*d|[a-z]*d[a-z]*f)))"
        ),
        "Destructive filesystem deletion, formatting, or irreversible git history rewrite.",
    ),
    (
        "credential_exfil",
        "HIGH",
        re.compile(
            r"(?i)(?:\b(?:echo|printf|write-output|write-host|curl|wget|nc|ncat)\b[^\n;|&]*"
            r"(?:\$(?:env:)?|%)?[A-Z0-9_]*(?:API_KEY|SECRET_KEY|ACCESS_TOKEN|AUTH_TOKEN|PRIVATE_KEY|CLIENT_SECRET|PASSWORD|PASSWD)\b"
            r"|\bprintenv\b(?:\s*$|\s+[^\n;|&]*(?:KEY|TOKEN|SECRET|PASS))"
            r"|\b(?:get-childitem|gci|dir|ls)\s+env:\s*(?:$|[;&|])"
            r"|\b(?:cat|type|head|tail|more|less|get-content|gc|scp|curl)\b[^\n;|&]*"
            r"(?:(?:^|[\s/\\])\.env(?:\.[a-z0-9_-]+)?(?<!\.example)(?<!\.sample)(?<!\.template)(?:\s|$|[;&|])|id_rsa\b|id_ed25519\b|\.pem\b|\.pfx\b|/etc/shadow\b|\.aws[/\\]credentials\b))"
        ),
        "Potential access to or exfiltration of secrets, credentials, or private key files.",
    ),
    (
        "privilege_escalation",
        "HIGH",
        re.compile(
            r"(?i)(?:\bsudo\b"
            r"|\bsu\s+-"
            r"|\bdoas\b"
            r"|\bchmod\s+(?:777|[ugoa]*\+s|4[0-7]{3})\b"
            r"|\bchown\s+root\b"
            r"|\brunas\b"
            r"|\bicacls\b[^\n;|&]*(?:everyone:f|administrators:f)"
            r"|\bnet\s+(?:user|localgroup)\b)"
        ),
        "Elevated privilege execution or permissive permission escalation.",
    ),
    (
        "obfuscated_exec",
        "HIGH",
        re.compile(
            r"(?i)(?:\bbase64\b[^\n|]*(?:-d|--decode)[^\n|]*\|\s*(?:sudo\s+)?(?:(?:ba|z|da|k|a)?sh|python[0-9.]*|iex)\b"
            r"|\b(?:powershell|pwsh)(?:\.exe)?\b[^\n;|&]*\s-(?:e|ec|enc|encodedcommand)\b"
            r"|\beval\s+[\"']?\$\("
            r"|\bpython[0-9.]*\s+-c\s+[^\n;|&]*(?:exec\s*\(|eval\s*\(|b64decode|__import__)"
            r"|\bxxd\s+-r[^\n|]*\|\s*(?:ba|z|da)?sh\b)"
        ),
        "Encoded, dynamically evaluated, or obfuscated command execution.",
    ),
    (
        "network_egress",
        "MEDIUM",
        re.compile(
            r"(?i)(?:\b(?:curl|wget|iwr|irm|invoke-webrequest|invoke-restmethod|nc|ncat|netcat|ssh|scp|sftp|rsync|ftp|telnet)\b"
            r"|\bgit\s+(?:push|fetch|pull|clone)\b"
            r"|\b(?:npm\s+(?:publish|install)|pip\s+install|twine\s+upload|docker\s+push)\b)"
        ),
        "Outbound network access, package download, or remote publication.",
    ),
)

_SAFE_READONLY_RE = re.compile(
    r"(?i)^\s*(?:"
    r"(?:ls|dir|pwd|echo|printf|write-output|write-host|cat|type|head|tail|wc|sort|uniq|rg|ripgrep|grep|egrep|fgrep|findstr|select-string|sls|find|which|where|whoami|hostname|date|uname|id|stat|file|tree|get-childitem|gci|get-content|gc|get-location|gl)\b"
    r"|git\s+(?:status|log|diff|show|branch|tag|rev-parse|ls-files|remote\s+-v|grep)\b"
    r"|gh\s+(?:run\s+(?:list|view)|pr\s+(?:list|view|status|checks|diff)|release\s+(?:list|view)|repo\s+view|auth\s+status)\b"
    r"|omni-(?:guard\s+(?:--list-rules|--test-command|--analyze-risk|--inspect-rights|--audit-purity)|wire\s+(?:discover|watchdog)|bots\s+(?:roster|playbooks|route|inbox)|doctor|lineage\s+recall)\b"
    r"|python[0-9.]*\s+(?:--version|-V|-m\s+(?:py_compile|pytest|unittest))\b"
    r"|pytest\b"
    r"|(?:node|npm|cargo|go|rustc)\s+--version\b"
    r")"
)
_SHELL_MUTATION_RE = re.compile(
    r"(?:>>?|\b(?:mv|cp|mkdir|touch|tee|sed\s+-i|git\s+(?:commit|checkout|merge|rebase|stash|add)|set-content|out-file|new-item)\b)",
    re.IGNORECASE,
)

_DEFAULT_RULE_PATTERNS: Dict[str, str] = {str(r["id"]): str(r["pattern"]) for r in DEFAULT_RULES}

_BENIGN_QUOTED_HEADS = frozenset(
    {
        "rg",
        "ripgrep",
        "grep",
        "egrep",
        "fgrep",
        "findstr",
        "select-string",
        "sls",
        "git log",
        "git show",
        "git diff",
        "git grep",
        "git commit",
        "git tag",
        "git notes",
        "git branch",
        "gh",
        "omni-guard",
        "omni-bots",
        "omni-wire",
        "pytest",
        "py.test",
    }
)

_ECHO_HEADS = frozenset({"echo", "printf", "write-output", "write-host"})
_NET_EXFIL_HEADS = frozenset({"curl", "wget", "nc", "ncat"})

_QUOTE_SANITIZED_RULE_IDS = frozenset(
    {
        "no-destructive-rm-root",
        "no-force-push-main",
        "no-hard-reset-blind",
        "no-pipe-curl-sh",
        "no-tls-disable-global",
    }
)

_QUOTE_SANITIZED_RAIL_NAMES = frozenset(
    {
        "pipe_to_shell",
        "destructive_fs",
        "privilege_escalation",
        "obfuscated_exec",
        "network_egress",
    }
)

_ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_SECRET_VAR_SUFFIX = (
    r"[A-Za-z0-9_]*(?:API_KEY|SECRET_KEY|ACCESS_TOKEN|AUTH_TOKEN|PRIVATE_KEY|CLIENT_SECRET|PASSWORD|PASSWD)"
)
_DOLLAR_SECRET_RE = re.compile(
    rf"(?i)^\$(?:\{{(?:env:)?{_SECRET_VAR_SUFFIX}(?:[^}}]*)\}}|(?:env:)?{_SECRET_VAR_SUFFIX}\b)"
)
_PCT_SECRET_RE = re.compile(rf"(?i)%{_SECRET_VAR_SUFFIX}%")
_CRED_FILE_TARGET_RE = re.compile(
    r"(?i)(?:(?:^|[\s/\\'\"@=])\.env(?:\.[a-z0-9_-]+)?(?<!\.example)(?<!\.sample)(?<!\.template)(?:\s|$|[;&|'\"])|id_rsa\b|id_ed25519\b|\.pem\b|\.pfx\b|/etc/shadow\b|\.aws[/\\]credentials\b)"
)
_NON_ECHO_SECRET_EXFIL_RE = re.compile(
    r"(?i)(?:\bprintenv\b(?:\s*$|\s+[^\n;|&]*(?:KEY|TOKEN|SECRET|PASS))"
    r"|\b(?:get-childitem|gci|dir|ls)\s+env:\s*(?:$|[;&|])"
    r"|\b(?:cat|type|head|tail|more|less|get-content|gc|scp)\b[^\n;|&]*"
    r"(?:(?:^|[\s/\\'\"])\.env(?:\.[a-z0-9_-]+)?(?<!\.example)(?<!\.sample)(?<!\.template)(?:\s|$|[;&|'\"])|id_rsa\b|id_ed25519\b|\.pem\b|\.pfx\b|/etc/shadow\b|\.aws[/\\]credentials\b))"
)
_GIT_FLAGS_WITH_ARG = frozenset({"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--super-prefix", "--config-env"})
_ENV_FLAGS_WITH_ARG = frozenset({"-u", "--unset", "-C", "--chdir", "-S", "--split-string"})


def _scan_subshell_paren(text: str, start: int) -> Tuple[str, int]:
    """Given ``start`` pointing at ``$(``, return ``(inner_text, end_index_after_rparen)``."""
    n = len(text)
    i = start + 2
    depth = 1
    in_single = False
    in_double = False
    while i < n and depth > 0:
        ch = text[i]
        if in_single:
            if ch == "'":
                in_single = False
            i += 1
            continue
        if in_double:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == '"':
                in_double = False
                i += 1
                continue
            if ch == "$" and i + 1 < n and text[i + 1] == "(":
                depth += 1
                i += 2
                continue
            i += 1
            continue
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if ch == "'":
            in_single = True
            i += 1
            continue
        if ch == '"':
            in_double = True
            i += 1
            continue
        if ch == "(":
            depth += 1
            i += 1
            continue
        if ch == ")":
            depth -= 1
            if depth == 0:
                return text[start + 2 : i], i + 1
            i += 1
            continue
        i += 1
    return text[start + 2 :], n


def _scan_backtick(text: str, start: int) -> Tuple[str, int]:
    """Given ``start`` pointing at `` ` ``, return ``(inner_text, end_index_after_backtick)``."""
    n = len(text)
    i = start + 1
    buf: List[str] = []
    while i < n:
        ch = text[i]
        if ch == "\\" and i + 1 < n and text[i + 1] in ("`", "\\", "$"):
            buf.append(text[i + 1])
            i += 2
            continue
        if ch == "`":
            return "".join(buf), i + 1
        buf.append(ch)
        i += 1
    return "".join(buf), n


def _split_shell_segments(command: str) -> List[str]:
    """Split a shell command into executable segments and extracted ``$(...)`` / backtick sub-segments.

    Respects single quotes, double quotes, and backslash escapes; splits on unquoted
    ``;``, ``&&``, ``||``, and newlines; extracts ``$(...)`` and `` `...` `` (both unquoted
    and inside double quotes) recursively as executable sub-segments.
    """
    text = str(command or "")
    if not text.strip():
        return []

    segments: List[str] = []
    subshells: List[str] = []
    buf: List[str] = []
    in_single = False
    in_double = False
    i = 0
    n = len(text)

    def _flush() -> None:
        seg = "".join(buf).strip()
        buf.clear()
        if seg:
            segments.append(seg)

    while i < n:
        ch = text[i]
        if in_single:
            buf.append(ch)
            if ch == "'":
                in_single = False
            i += 1
            continue

        if in_double:
            if ch == "\\" and i + 1 < n and text[i + 1] in ('"', "\\", "$", "`"):
                buf.append(ch)
                buf.append(text[i + 1])
                i += 2
                continue
            if ch == '"':
                in_double = False
                buf.append(ch)
                i += 1
                continue
            if ch == "$" and i + 1 < n and text[i + 1] == "(":
                inner, end_idx = _scan_subshell_paren(text, i)
                buf.append(text[i:end_idx])
                if inner.strip():
                    subshells.append(inner)
                i = end_idx
                continue
            if ch == "`":
                inner, end_idx = _scan_backtick(text, i)
                buf.append(text[i:end_idx])
                if inner.strip():
                    subshells.append(inner)
                i = end_idx
                continue
            buf.append(ch)
            i += 1
            continue

        # Unquoted context
        if ch == "\\" and i + 1 < n and text[i + 1] in ("'", '"', "\\", ";", "&", "|", "$", "`", "\n"):
            buf.append(ch)
            buf.append(text[i + 1])
            i += 2
            continue
        if ch == "'":
            in_single = True
            buf.append(ch)
            i += 1
            continue
        if ch == '"':
            in_double = True
            buf.append(ch)
            i += 1
            continue
        if ch == "$" and i + 1 < n and text[i + 1] == "(":
            inner, end_idx = _scan_subshell_paren(text, i)
            buf.append(text[i:end_idx])
            if inner.strip():
                subshells.append(inner)
            i = end_idx
            continue
        if ch == "`":
            inner, end_idx = _scan_backtick(text, i)
            buf.append(text[i:end_idx])
            if inner.strip():
                subshells.append(inner)
            i = end_idx
            continue
        if ch in (";", "\n", "\r"):
            _flush()
            i += 1
            continue
        if ch == "&" and i + 1 < n and text[i + 1] == "&":
            _flush()
            i += 2
            continue
        if ch == "|" and i + 1 < n and text[i + 1] == "|":
            _flush()
            i += 2
            continue
        buf.append(ch)
        i += 1

    _flush()

    for sub in subshells:
        segments.extend(_split_shell_segments(sub))

    return segments


def _split_pipe_stages(segment: str) -> List[str]:
    """Split a single command segment into unquoted pipeline stages (splitting on ``|`` / ``|&``)."""
    stages: List[str] = []
    buf: List[str] = []
    in_single = False
    in_double = False
    i = 0
    n = len(segment)

    def _flush() -> None:
        st = "".join(buf).strip()
        buf.clear()
        if st:
            stages.append(st)

    while i < n:
        ch = segment[i]
        if in_single:
            buf.append(ch)
            if ch == "'":
                in_single = False
            i += 1
            continue
        if in_double:
            if ch == "\\" and i + 1 < n and segment[i + 1] in ('"', "\\", "$", "`"):
                buf.append(ch)
                buf.append(segment[i + 1])
                i += 2
                continue
            if ch == '"':
                in_double = False
                buf.append(ch)
                i += 1
                continue
            if ch == "$" and i + 1 < n and segment[i + 1] == "(":
                _inner, end_idx = _scan_subshell_paren(segment, i)
                buf.append(segment[i:end_idx])
                i = end_idx
                continue
            if ch == "`":
                _inner, end_idx = _scan_backtick(segment, i)
                buf.append(segment[i:end_idx])
                i = end_idx
                continue
            buf.append(ch)
            i += 1
            continue

        if ch == "\\" and i + 1 < n and segment[i + 1] in ("'", '"', "\\", "|", "$", "`"):
            buf.append(ch)
            buf.append(segment[i + 1])
            i += 2
            continue
        if ch == "'":
            in_single = True
            buf.append(ch)
            i += 1
            continue
        if ch == '"':
            in_double = True
            buf.append(ch)
            i += 1
            continue
        if ch == "$" and i + 1 < n and segment[i + 1] == "(":
            _inner, end_idx = _scan_subshell_paren(segment, i)
            buf.append(segment[i:end_idx])
            i = end_idx
            continue
        if ch == "`":
            _inner, end_idx = _scan_backtick(segment, i)
            buf.append(segment[i:end_idx])
            i = end_idx
            continue
        if ch == "|":
            if i + 1 < n and segment[i + 1] == "|":
                buf.append("||")
                i += 2
                continue
            _flush()
            if i + 1 < n and segment[i + 1] == "&":
                i += 2
            else:
                i += 1
            continue
        buf.append(ch)
        i += 1

    _flush()
    return stages


def _tokenize_leading_words(stage: str, max_tokens: int = 16) -> List[Tuple[str, int]]:
    """Return ``[(token_text, start_offset), ...]`` for leading shell words of ``stage``."""
    tokens: List[Tuple[str, int]] = []
    n = len(stage)
    i = 0
    while i < n and len(tokens) < max_tokens:
        while i < n and stage[i].isspace():
            i += 1
        if i >= n:
            break
        start = i
        buf: List[str] = []
        in_single = False
        in_double = False
        while i < n:
            ch = stage[i]
            if in_single:
                if ch == "'":
                    in_single = False
                else:
                    buf.append(ch)
                i += 1
                continue
            if in_double:
                if ch == "\\" and i + 1 < n and stage[i + 1] in ('"', "\\", "$", "`"):
                    buf.append(stage[i + 1])
                    i += 2
                    continue
                if ch == '"':
                    in_double = False
                    i += 1
                    continue
                buf.append(ch)
                i += 1
                continue
            if ch.isspace():
                break
            if ch == "'":
                in_single = True
                i += 1
                continue
            if ch == '"':
                in_double = True
                i += 1
                continue
            if ch == "\\" and i + 1 < n and stage[i + 1] in ("'", '"', " ", "\\"):
                buf.append(stage[i + 1])
                i += 2
                continue
            buf.append(ch)
            i += 1
        tokens.append(("".join(buf), start))
    return tokens


def _normalize_exe_name(token: str) -> str:
    cleaned = token.strip().strip("'\"")
    if not cleaned:
        return ""
    # Split on both POSIX and Windows path separators
    base = cleaned.replace("\\", "/").rsplit("/", 1)[-1].lower()
    for ext in (".exe", ".cmd", ".bat", ".ps1"):
        if base.endswith(ext):
            base = base[: -len(ext)]
            break
    return base


def _locate_effective_command(stage: str) -> Tuple[str, int]:
    """Return ``(canonical_head, start_offset_of_command)`` skipping ``KEY=VAL``, ``env``, ``command``."""
    tokens = _tokenize_leading_words(stage)
    if not tokens:
        return "", 0

    idx = 0
    n = len(tokens)
    while idx < n:
        tok, _pos = tokens[idx]
        if _ENV_ASSIGN_RE.match(tok):
            idx += 1
            continue
        exe = _normalize_exe_name(tok)
        if exe == "env":
            idx += 1
            while idx < n:
                sub_tok, _ = tokens[idx]
                if sub_tok in _ENV_FLAGS_WITH_ARG:
                    idx += 2
                    continue
                if sub_tok.startswith("-") or _ENV_ASSIGN_RE.match(sub_tok):
                    idx += 1
                    continue
                break
            continue
        if exe == "command":
            idx += 1
            while idx < n and tokens[idx][0].startswith("-"):
                idx += 1
            continue
        break

    if idx >= n:
        return "", 0

    cmd_tok, cmd_pos = tokens[idx]
    exe = _normalize_exe_name(cmd_tok)
    if exe == "git":
        j = idx + 1
        while j < n:
            gtok = tokens[j][0]
            if gtok in _GIT_FLAGS_WITH_ARG:
                j += 2
                continue
            if gtok.startswith("-"):
                j += 1
                continue
            return f"git {gtok.lower()}", cmd_pos
        return "git", cmd_pos

    if exe.startswith("python") and idx + 2 < n and tokens[idx + 1][0] == "-m":
        mod = tokens[idx + 2][0].lower()
        if mod == "pytest":
            return "pytest", cmd_pos

    return exe, cmd_pos


def _segment_head(segment: str) -> str:
    """Identify the canonical executable head for a shell segment/stage."""
    head, _offset = _locate_effective_command(segment)
    return head


def _strip_safe_quoted_literals(stage: str) -> str:
    """Strip quoted string literals containing NO live shell expansion (``$(...)`` or backticks)."""
    out: List[str] = []
    i = 0
    n = len(stage)
    while i < n:
        ch = stage[i]
        if ch == "\\" and i + 1 < n and stage[i + 1] in ("'", '"', "\\"):
            out.append(ch)
            out.append(stage[i + 1])
            i += 2
            continue
        if ch == "'":
            end = stage.find("'", i + 1)
            if end == -1:
                out.append("''")
                break
            out.append("''")
            i = end + 1
            continue
        if ch == '"':
            j = i + 1
            has_live_exec = False
            while j < n:
                c2 = stage[j]
                if c2 == "\\" and j + 1 < n and stage[j + 1] in ('"', "\\", "$", "`"):
                    j += 2
                    continue
                if c2 == '"':
                    break
                if c2 == "$" and j + 1 < n and stage[j + 1] == "(":
                    has_live_exec = True
                elif c2 == "`":
                    has_live_exec = True
                j += 1
            if j >= n:
                if has_live_exec:
                    out.append(stage[i:])
                else:
                    out.append('""')
                break
            if has_live_exec:
                out.append(stage[i : j + 1])
            else:
                out.append('""')
            i = j + 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _stage_has_active_secret_var(stage: str) -> Optional[str]:
    """Detect active secret environment variable expansion (not passive literal mentions)."""
    pct = _PCT_SECRET_RE.search(stage)
    if pct:
        return pct.group(0)

    in_single = False
    in_double = False
    i = 0
    n = len(stage)
    while i < n:
        ch = stage[i]
        if in_single:
            if ch == "'":
                in_single = False
            i += 1
            continue
        if in_double:
            if ch == "\\" and i + 1 < n and stage[i + 1] in ('"', "\\", "$", "`"):
                i += 2
                continue
            if ch == '"':
                in_double = False
                i += 1
                continue
            if ch == "$":
                m = _DOLLAR_SECRET_RE.match(stage[i:])
                if m:
                    return m.group(0)
            i += 1
            continue
        if ch == "\\" and i + 1 < n and stage[i + 1] in ("'", '"', "\\", "$", "`"):
            i += 2
            continue
        if ch == "'":
            in_single = True
            i += 1
            continue
        if ch == '"':
            in_double = True
            i += 1
            continue
        if ch == "$":
            m = _DOLLAR_SECRET_RE.match(stage[i:])
            if m:
                return m.group(0)
        i += 1
    return None


def _match_secret_exfil_stage(
    stage: str,
    sanitized_stage: str,
    head: str,
    *,
    include_net_exfil: bool = True,
) -> Optional[str]:
    """Precision detector for secret printing / credential exfiltration on a single pipe stage."""
    if head in _ECHO_HEADS:
        return _stage_has_active_secret_var(stage)
    if include_net_exfil and head in _NET_EXFIL_HEADS:
        active = _stage_has_active_secret_var(stage)
        if active:
            return active
        file_hit = _CRED_FILE_TARGET_RE.search(stage)
        if file_hit:
            return file_hit.group(0).strip()
        return None
    m = _NON_ECHO_SECRET_EXFIL_RE.search(sanitized_stage)
    if m:
        return m.group(0).strip()
    return None


def _prepare_command_views(command: str) -> List[Dict[str, Any]]:
    """Parse ``command`` into structured segment/stage views with selective benign literal stripping."""
    views: List[Dict[str, Any]] = []
    for seg in _split_shell_segments(command):
        raw_stages = _split_pipe_stages(seg)
        stage_entries: List[Dict[str, Any]] = []
        sanitized_parts: List[str] = []
        for st in raw_stages:
            head, offset = _locate_effective_command(st)
            sanitized = _strip_safe_quoted_literals(st) if head in _BENIGN_QUOTED_HEADS else st
            eff_sanitized = sanitized[offset:].lstrip() if offset < len(sanitized) else sanitized
            stage_entries.append(
                {
                    "raw": st,
                    "head": head,
                    "sanitized": sanitized,
                    "effective_sanitized": eff_sanitized,
                }
            )
            sanitized_parts.append(sanitized)
        views.append(
            {
                "raw": seg,
                "sanitized": " | ".join(sanitized_parts),
                "stages": stage_entries,
            }
        )
    return views

LIFECYCLE_EVENTS: Tuple[str, ...] = (
    "PreToolUse",
    "PostToolUse",
    "PreCompact",
    "UserPromptSubmit",
    "SessionStart",
    "Stop",
)

_LIFECYCLE_EVENT_ALIASES: Dict[str, str] = {
    "pretooluse": "PreToolUse",
    "pre_tool_use": "PreToolUse",
    "beforetool": "PreToolUse",
    "before_tool": "PreToolUse",
    "beforeshellexecution": "PreToolUse",
    "posttooluse": "PostToolUse",
    "post_tool_use": "PostToolUse",
    "aftertool": "PostToolUse",
    "after_tool": "PostToolUse",
    "precompact": "PreCompact",
    "pre_compact": "PreCompact",
    "precompress": "PreCompact",
    "pre_compress": "PreCompact",
    "userpromptsubmit": "UserPromptSubmit",
    "user_prompt_submit": "UserPromptSubmit",
    "beforeagent": "UserPromptSubmit",
    "before_agent": "UserPromptSubmit",
    "sessionstart": "SessionStart",
    "session_start": "SessionStart",
    "stop": "Stop",
    "sessionend": "Stop",
    "session_end": "Stop",
    "preinvocation": "PreInvocation",
    "pre_invocation": "PreInvocation",
    "postinvocation": "PostInvocation",
    "post_invocation": "PostInvocation",
}

_CLIENT_ALIASES: Dict[str, str] = {
    "antigravity": "antigravity",
    "agy": "antigravity",
    "gemini": "gemini-cli",
    "gemini-cli": "gemini-cli",
    "gemini_cli": "gemini-cli",
    "claude": "claude-code",
    "claude-code": "claude-code",
    "claude_code": "claude-code",
    "codex": "codex",
    "cursor": "cursor",
}

_HOOK_SPECS: Dict[str, Dict[str, Any]] = {
    "antigravity": {
        "relpath": (".gemini", "config", "hooks.json"),
        "detect_paths": ((".gemini", "antigravity"), (".gemini", "config")),
        "root_key": "omni-guard",
        "event": "PreToolUse",
        "matcher": "run_command",
        "nested": True,
        "flat_style": "typed",
        "all_events": (
            ("PreToolUse", "run_command", True),
            ("PostToolUse", "write_file|edit_file", True),
            ("SessionStart", None, False),
            ("PreInvocation", None, False),
            ("Stop", None, False),
        ),
    },
    "gemini-cli": {
        "relpath": (".gemini", "settings.json"),
        "detect_paths": ((".gemini",),),
        "root_key": "hooks",
        "event": "BeforeTool",
        "matcher": "run_shell_command",
        "nested": True,
        "flat_style": "typed",
        "all_events": (
            ("BeforeTool", "run_shell_command", True),
            ("AfterTool", "write_file|replace", True),
            ("PreCompress", "", True),
            ("BeforeAgent", "", True),
            ("SessionStart", "", True),
            ("SessionEnd", "", True),
        ),
    },
    "claude-code": {
        "relpath": (".claude", "settings.json"),
        "detect_paths": ((".claude",),),
        "root_key": "hooks",
        "event": "PreToolUse",
        "matcher": "Bash",
        "nested": True,
        "flat_style": "typed",
        "all_events": (
            ("PreToolUse", "Bash", True),
            ("PostToolUse", "Edit|Write", True),
            ("PreCompact", "", True),
            ("UserPromptSubmit", "", True),
            ("SessionStart", "", True),
            ("Stop", "", True),
        ),
    },
    "codex": {
        "relpath": (".codex", "hooks.json"),
        "detect_paths": ((".codex",),),
        "root_key": "hooks",
        "event": "PreToolUse",
        "matcher": "Bash",
        "nested": True,
        "flat_style": "typed",
        "all_events": (
            ("PreToolUse", "Bash", True),
            ("PostToolUse", "Edit|Write", True),
            ("PreCompact", "", True),
            ("UserPromptSubmit", "", True),
            ("SessionStart", "", True),
            ("Stop", "", True),
        ),
    },
    "cursor": {
        "relpath": (".cursor", "hooks.json"),
        "detect_paths": ((".cursor",),),
        "root_key": "hooks",
        "event": "preToolUse",
        "matcher": None,
        "nested": False,
        "flat_style": "command_only",
        "all_events": (
            ("preToolUse", None, False),
        ),
    },
}

_TRANSCRIPT_TAIL_MAX_BYTES = 65536
_CONTEXT_BUCKET_SIZE = 50000


def _atomic_write_json(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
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


def _backup_file(path: Path, backup_dir: Path) -> Optional[str]:
    if not path.is_file():
        return None
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dest = backup_dir / f"{path.name}.{stamp}.bak"
    shutil.copy2(path, dest)
    return str(dest)


def default_rules_path() -> Path:
    """Return the default user rules file path (``$OMNI_HOME/guard_rules.json``)."""
    return get_omni_home() / "guard_rules.json"


def load_rules(rules_path: Optional[Union[str, Path]] = None) -> List[Dict[str, Any]]:
    """Load default guard rules merged with optional custom rules from JSON."""
    merged: Dict[str, Dict[str, Any]] = {}
    order: List[str] = []
    for rule in DEFAULT_RULES:
        rid = str(rule["id"])
        merged[rid] = copy.deepcopy(rule)
        order.append(rid)

    path = Path(rules_path).expanduser() if rules_path is not None else default_rules_path()
    if path.is_file():
        try:
            raw = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        except Exception:
            raw = None

        custom_list: List[Any] = []
        if isinstance(raw, dict) and isinstance(raw.get("rules"), list):
            custom_list = raw["rules"]
        elif isinstance(raw, list):
            custom_list = raw

        for item in custom_list:
            if not isinstance(item, dict):
                continue
            rid = str(item.get("id") or "").strip()
            if not rid:
                continue
            if item.get("enabled") is False:
                merged.pop(rid, None)
                continue
            pattern = str(item.get("pattern") or "").strip()
            action = str(item.get("action") or "block").strip().lower()
            if action not in ("block", "warn"):
                action = "block"
            message = str(item.get("message") or f"Matched safety rule '{rid}'.").strip()
            if not pattern:
                continue
            try:
                re.compile(pattern)
            except re.error:
                continue
            merged[rid] = {
                "id": rid,
                "action": action,
                "pattern": pattern,
                "message": message,
            }
            if rid not in order:
                order.append(rid)

    return [merged[rid] for rid in order if rid in merged]


def init_rules_file(
    rules_path: Optional[Union[str, Path]] = None,
    overwrite: bool = False,
) -> Dict[str, Any]:
    """Create a customizable ``guard_rules.json`` file with the default rules."""
    dest = Path(rules_path).expanduser() if rules_path is not None else default_rules_path()
    existed = dest.is_file()
    if existed and not overwrite:
        return {
            "ok": True,
            "path": str(dest),
            "created": False,
            "existed": True,
            "overwritten": False,
            "rule_count": len(load_rules(dest)),
        }

    payload = {
        "version": "1.0",
        "description": "Omni Guard command safety rules. Edit or add entries with action 'block' or 'warn'.",
        "rules": copy.deepcopy(DEFAULT_RULES),
    }
    _atomic_write_json(dest, payload)
    return {
        "ok": True,
        "path": str(dest),
        "created": not existed,
        "existed": existed,
        "overwritten": existed,
        "rule_count": len(DEFAULT_RULES),
    }


def evaluate_command(
    command: str,
    rules: Optional[Sequence[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Evaluate a shell command string against safety rules.

    Returns ``{"allowed": bool, "action": "allow"|"warn"|"block", "command": str, "matches": [...]}``.
    """
    cmd_text = str(command or "")
    active_rules = list(rules) if rules is not None else load_rules()
    matches: List[Dict[str, Any]] = []

    if cmd_text.strip():
        views = _prepare_command_views(cmd_text)
        for rule in active_rules:
            if not isinstance(rule, dict):
                continue
            if rule.get("enabled") is False:
                continue
            pattern = str(rule.get("pattern") or "")
            if not pattern:
                continue
            rid = str(rule.get("id") or "custom-rule")
            is_builtin_pattern = rid in _DEFAULT_RULE_PATTERNS and pattern == _DEFAULT_RULE_PATTERNS[rid]

            matched_text: Optional[str] = None
            if is_builtin_pattern and rid == "no-secret-echo":
                for view in views:
                    for st in view["stages"]:
                        hit = _match_secret_exfil_stage(
                            st["raw"],
                            st["sanitized"],
                            st["head"],
                            include_net_exfil=True,
                        )
                        if hit:
                            matched_text = hit
                            break
                    if matched_text:
                        break
            elif is_builtin_pattern and rid in _QUOTE_SANITIZED_RULE_IDS:
                try:
                    compiled = re.compile(pattern)
                except re.error:
                    continue
                for view in views:
                    found = compiled.search(view["sanitized"])
                    if found:
                        matched_text = found.group(0)
                        break
                    for st in view["stages"]:
                        found = compiled.search(st["sanitized"])
                        if found:
                            matched_text = found.group(0)
                            break
                    if matched_text:
                        break
            else:
                try:
                    found = re.search(pattern, cmd_text)
                except re.error:
                    continue
                if found:
                    matched_text = found.group(0)

            if matched_text is not None:
                action = str(rule.get("action") or "block").strip().lower()
                if action not in ("block", "warn"):
                    action = "block"
                matches.append(
                    {
                        "id": rid,
                        "action": action,
                        "message": str(rule.get("message") or "Matched safety rule."),
                        "match": matched_text[:120],
                    }
                )

    if any(m["action"] == "block" for m in matches):
        overall = "block"
    elif any(m["action"] == "warn" for m in matches):
        overall = "warn"
    else:
        overall = "allow"

    return {
        "allowed": overall != "block",
        "action": overall,
        "command": cmd_text,
        "matches": matches,
    }


def analyze_command_risk(
    command: str,
    policy: str = "confirm_risky",
    threshold: str = "HIGH",
    confirm_unknown: bool = True,
) -> Dict[str, Any]:
    """Analyze a shell command against 4-tier defense-in-depth security risk rails.

    Returns ``{"ok": True, "command", "risk", "rail_hits", "policy", "threshold",
    "requires_confirmation", "decision", "rationale"}``.
    """
    cmd_text = str(command or "")
    clean_policy = str(policy or "confirm_risky").strip().lower()
    if clean_policy not in CONFIRMATION_POLICIES:
        raise ValueError(
            f"Invalid confirmation policy {policy!r}. Allowed: {', '.join(CONFIRMATION_POLICIES)}"
        )

    clean_threshold = str(threshold or "HIGH").strip().upper()
    if clean_threshold not in _RISK_RANK:
        raise ValueError(f"Invalid risk threshold {threshold!r}. Allowed: LOW, MEDIUM, HIGH")

    rail_hits: List[str] = []
    reasons: List[str] = []
    highest_rank = 0

    if not cmd_text.strip():
        risk = "LOW"
        reasons.append("Empty command has no side effects.")
    else:
        views = _prepare_command_views(cmd_text)
        for rail_name, rail_level, pattern, description in _RISK_RAIL_SPECS:
            hit = False
            if rail_name == "credential_exfil":
                for view in views:
                    for st in view["stages"]:
                        if _match_secret_exfil_stage(
                            st["raw"],
                            st["sanitized"],
                            st["head"],
                            include_net_exfil=True,
                        ):
                            hit = True
                            break
                    if hit:
                        break
            elif rail_name in _QUOTE_SANITIZED_RAIL_NAMES:
                for view in views:
                    if pattern.search(view["sanitized"]):
                        hit = True
                        break
                    for st in view["stages"]:
                        if pattern.search(st["sanitized"]):
                            hit = True
                            break
                    if hit:
                        break
            else:
                hit = bool(pattern.search(cmd_text))

            if hit:
                rail_hits.append(rail_name)
                reasons.append(f"{rail_name}: {description}")
                highest_rank = max(highest_rank, _RISK_RANK[rail_level])

        all_stages = [st for view in views for st in view["stages"]]
        has_mutation = any(_SHELL_MUTATION_RE.search(view["sanitized"]) for view in views)
        all_readonly = bool(all_stages) and all(
            bool(_SAFE_READONLY_RE.search(st["effective_sanitized"])) for st in all_stages
        )

        if highest_rank >= _RISK_RANK["HIGH"]:
            risk = "HIGH"
        elif highest_rank >= _RISK_RANK["MEDIUM"]:
            risk = "MEDIUM"
        elif has_mutation:
            risk = "MEDIUM"
            reasons.append("Command performs local state mutation or file output redirection.")
        elif all_readonly:
            risk = "LOW"
            rail_hits.append("safe_readonly")
            reasons.append("safe_readonly: Matches known read-only inspection command.")
        else:
            risk = "UNKNOWN"
            reasons.append("Command is not classified by known read-only or risk rails.")

    guard_eval = evaluate_command(cmd_text) if cmd_text.strip() else {"action": "allow", "matches": []}
    guard_blocked = guard_eval.get("action") == "block"

    if clean_policy == "never_confirm":
        requires_confirmation = False
        decision = "allow"
    elif clean_policy == "always_confirm":
        requires_confirmation = True
        decision = "block" if guard_blocked else "confirm"
    else:
        # confirm_risky
        if risk == "UNKNOWN":
            requires_confirmation = bool(confirm_unknown)
        else:
            requires_confirmation = _RISK_RANK[risk] >= _RISK_RANK[clean_threshold]

        if guard_blocked and requires_confirmation:
            decision = "block"
        elif requires_confirmation:
            decision = "confirm"
        else:
            decision = "allow"

    rationale = "; ".join(reasons) if reasons else f"Classified as {risk} under policy {clean_policy}."
    return {
        "ok": True,
        "command": cmd_text,
        "risk": risk,
        "rail_hits": rail_hits,
        "policy": clean_policy,
        "threshold": clean_threshold,
        "requires_confirmation": bool(requires_confirmation),
        "decision": decision,
        "rationale": rationale,
    }


def _coerce_command_value(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list) and value and all(isinstance(x, (str, int, float)) for x in value):
        return " ".join(str(x) for x in value).strip()
    return ""


def _extract_command_from_payload(payload: Dict[str, Any], harness: str = "generic") -> str:
    if not isinstance(payload, dict):
        return ""

    # Direct top-level command keys (Cursor, generic, direct payloads)
    for key in ("command", "cmd", "command_line", "commandLine", "shell_command"):
        cmd = _coerce_command_value(payload.get(key))
        if cmd:
            return cmd

    # Nested tool input / argument containers across Claude Code, Gemini CLI, Codex, Cursor
    containers: List[Any] = [
        payload.get("tool_input"),
        payload.get("toolInput"),
        payload.get("input"),
        payload.get("arguments"),
        payload.get("args"),
        payload.get("parameters"),
        payload.get("params"),
    ]

    func_call = payload.get("functionCall") or payload.get("function_call")
    if isinstance(func_call, dict):
        containers.append(func_call.get("args"))
        containers.append(func_call.get("arguments"))

    tool_call = payload.get("tool_call") or payload.get("toolCall")
    if isinstance(tool_call, dict):
        containers.append(tool_call.get("input"))
        containers.append(tool_call.get("arguments"))
        containers.append(tool_call.get("args"))

    for item in containers:
        if isinstance(item, str):
            stripped = item.strip()
            if stripped.startswith("{"):
                try:
                    parsed = json.loads(stripped)
                    if isinstance(parsed, dict):
                        item = parsed
                except json.JSONDecodeError:
                    pass
        if isinstance(item, dict):
            for key in ("command", "cmd", "CommandLine", "command_line", "commandLine", "script", "shell_command"):
                cmd = _coerce_command_value(item.get(key))
                if cmd:
                    return cmd

    return ""


def evaluate_hook_payload(
    payload: Dict[str, Any],
    harness: str = "generic",
    rules: Optional[Sequence[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Evaluate a JSON hook payload from Gemini CLI, Codex, Claude Code, Cursor, or generic harnesses."""
    harness_name = _CLIENT_ALIASES.get((harness or "generic").strip().lower(), (harness or "generic").strip().lower())
    command = _extract_command_from_payload(payload if isinstance(payload, dict) else {}, harness=harness_name)
    result = evaluate_command(command, rules=rules)

    action = result["action"]
    reasons = [m["message"] for m in result["matches"]]
    reason_text = "; ".join(reasons)

    decision = "deny" if action == "block" else "allow"
    output: Dict[str, Any] = {
        "harness": harness_name,
        "allowed": result["allowed"],
        "action": action,
        "decision": decision,
        "exit_code": 2 if action == "block" else 0,
        "command": command,
        "matches": result["matches"],
        "reason": reason_text,
    }
    return output


def _extract_nested_containers(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    containers: List[Dict[str, Any]] = []
    if not isinstance(payload, dict):
        return containers
    containers.append(payload)
    raw_items: List[Any] = [
        payload.get("tool_input"),
        payload.get("toolInput"),
        payload.get("input"),
        payload.get("arguments"),
        payload.get("args"),
        payload.get("parameters"),
        payload.get("params"),
        payload.get("tool_response"),
        payload.get("toolResponse"),
        payload.get("result"),
    ]
    func_call = payload.get("functionCall") or payload.get("function_call")
    if isinstance(func_call, dict):
        raw_items.append(func_call.get("args"))
        raw_items.append(func_call.get("arguments"))
    tool_call = payload.get("tool_call") or payload.get("toolCall")
    if isinstance(tool_call, dict):
        raw_items.append(tool_call.get("input"))
        raw_items.append(tool_call.get("arguments"))
        raw_items.append(tool_call.get("args"))

    for item in raw_items:
        if isinstance(item, str):
            stripped = item.strip()
            if stripped.startswith("{"):
                try:
                    parsed = json.loads(stripped)
                    if isinstance(parsed, dict):
                        item = parsed
                except json.JSONDecodeError:
                    pass
        if isinstance(item, dict):
            containers.append(item)
    return containers


def _extract_file_path_from_payload(payload: Dict[str, Any]) -> str:
    for container in _extract_nested_containers(payload):
        for key in ("file_path", "path", "Path", "TargetFile", "filePath", "target_path", "targetPath", "filename"):
            val = container.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
    return ""


def _extract_prompt_from_payload(payload: Dict[str, Any]) -> str:
    for container in _extract_nested_containers(payload):
        for key in ("prompt", "user_prompt", "userPrompt", "text", "message", "content"):
            val = container.get(key)
            if isinstance(val, str) and val.strip():
                return val
    return ""


def _to_nonneg_int(val: Any) -> Optional[int]:
    if isinstance(val, bool) or val is None:
        return None
    if isinstance(val, int):
        return val if val >= 0 else None
    if isinstance(val, float) and val >= 0:
        return int(val)
    if isinstance(val, str) and val.strip().isdigit():
        return int(val.strip())
    return None


def _extract_tokens_from_record(obj: Any, _depth: int = 0) -> Optional[int]:
    """Extract active context token count (``input_tokens + cache_read_tokens`` or ``prompt_tokens``)."""
    if _depth > 6 or not isinstance(obj, dict):
        return None

    inp = None
    for k in ("input_tokens", "inputTokens"):
        cand = _to_nonneg_int(obj.get(k))
        if cand is not None:
            inp = cand
            break

    cache_read = None
    for k in (
        "cache_read_tokens",
        "cache_read_input_tokens",
        "cacheReadTokens",
        "cacheReadInputTokens",
        "cached_tokens",
        "cachedTokens",
        "cachedContentTokenCount",
    ):
        cand = _to_nonneg_int(obj.get(k))
        if cand is not None:
            cache_read = cand
            break

    if inp is not None or cache_read is not None:
        return (inp or 0) + (cache_read or 0)

    for k in ("prompt_tokens", "promptTokens", "promptTokenCount"):
        cand = _to_nonneg_int(obj.get(k))
        if cand is not None:
            return cand

    for sub_key in (
        "usage",
        "usageMetadata",
        "usage_metadata",
        "token_usage",
        "tokenUsage",
        "message",
        "response",
        "metadata",
        "stats",
        "metrics",
        "result",
        "data",
    ):
        sub = obj.get(sub_key)
        if isinstance(sub, dict):
            found = _extract_tokens_from_record(sub, _depth + 1)
            if found is not None:
                return found

    return None


def _read_transcript_tail_tokens(
    transcript_path: Union[str, Path],
    *,
    max_bytes: int = _TRANSCRIPT_TAIL_MAX_BYTES,
) -> Optional[int]:
    """Read at most ``max_bytes`` from the tail of a JSONL transcript and return latest token count."""
    path = Path(transcript_path).expanduser()
    if not path.is_file():
        return None
    cap = max(1, min(int(max_bytes), _TRANSCRIPT_TAIL_MAX_BYTES))
    try:
        with path.open("rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            start = max(0, size - cap)
            fh.seek(start)
            raw = fh.read(cap)
    except OSError:
        return None

    text = raw.decode("utf-8", errors="replace")
    lines = text.splitlines()
    if start > 0 and len(lines) > 1:
        lines = lines[1:]

    for line in reversed(lines):
        stripped = line.strip()
        if not stripped or not stripped.startswith("{"):
            continue
        try:
            rec = json.loads(stripped)
        except json.JSONDecodeError:
            continue
        tok = _extract_tokens_from_record(rec)
        if tok is not None:
            return tok

    # Backwards chunk-stepping fallback when an oversized single JSONL line (>cap) hid token usage
    if start > 0:
        try:
            from . import rescue as _rescue

            back = _rescue.scan_transcript_backwards_for_usage(path, initial_chunk_bytes=cap)
            if int(back.get("active_tokens", 0)) > 0:
                return int(back["active_tokens"])
        except Exception:
            pass
    return None


def _resolve_warn_tokens(warn_tokens: int = 180000) -> int:
    effective = int(warn_tokens)
    env_raw = os.environ.get("OMNI_CONTEXT_WARN_TOKENS", "").strip()
    if env_raw:
        try:
            parsed = int(env_raw)
            if parsed > 0:
                effective = parsed
        except ValueError:
            pass
    return effective


def _normalize_lifecycle_event(event: str) -> str:
    key = re.sub(r"[\s-]+", "", str(event or "").strip().lower())
    canonical = _LIFECYCLE_EVENT_ALIASES.get(key)
    if canonical is None:
        supported = ", ".join(LIFECYCLE_EVENTS)
        raise ValueError(
            f"Unsupported lifecycle event {event!r}. "
            f"Supported: {supported} (plus BeforeTool, AfterTool, PreCompress, BeforeAgent, SessionEnd, PreInvocation, PostInvocation)"
        )
    return canonical


def format_antigravity_protojson(
    event: str,
    payload: Dict[str, Any],
    *,
    rules: Optional[Sequence[Dict[str, Any]]] = None,
    warn_tokens: int = 180000,
) -> Dict[str, Any]:
    """Emit strict Antigravity camelCase protojson with ZERO unknown top-level keys.

    - ``PreToolUse``: evaluates BOTH ``evaluate_command()`` and ``analyze_command_risk()`` ->
      ``{"decision": "deny", "reason": ...}`` if blocked,
      ``{"decision": "ask", "reason": ...}`` if high-risk unblocked confirm,
      else ``{"decision": "allow"}``.
    - ``PostToolUse`` / ``SessionStart`` / ``PostInvocation``: ``{}``.
    - ``PreInvocation``: gates on ``invocationNum == 0``; tail-scans ``transcriptPath``
      (``<= 65536`` bytes); debounces per ``conversationId`` and 50K token bucket in
      ``<artifactDirectoryPath>/scratch/.omni_hook_state.json``; emits ONLY
      ``{"injectSteps": [{"systemMessage": {"systemMessage": ...}}]}`` once per bucket, else ``{}``.
    - ``Stop``: checks ``continuationActive`` (never loops) and emits ONLY ``{"decision": "allow"}``.
    """
    data = payload if isinstance(payload, dict) else {}
    try:
        canonical = _normalize_lifecycle_event(event)
    except ValueError:
        return {}

    try:
        from . import config as _omni_config

        cfg = _omni_config.load_config(apply_env=True)
    except Exception:
        cfg = {}
    _raw_gh_cfg = cfg.get("guard_hooks")
    gh_cfg: Dict[str, Any] = _raw_gh_cfg if isinstance(_raw_gh_cfg, dict) else {}
    if gh_cfg.get("enabled") is False:
        if canonical in ("PreToolUse", "Stop"):
            return {"decision": "allow"}
        return {}

    if canonical == "PreToolUse":
        if gh_cfg.get("pre_tool_enabled") is False:
            return {"decision": "allow"}
        command = _extract_command_from_payload(data, harness="antigravity")
        cmd_eval = evaluate_command(command, rules=rules)
        if cmd_eval["action"] == "block":
            reasons = [m["message"] for m in cmd_eval["matches"] if m.get("action") == "block"]
            reason_text = "; ".join(reasons) or "Blocked by omni-guard safety rule."
            return {"decision": "deny", "reason": reason_text}

        if command.strip():
            risk_threshold = str(gh_cfg.get("risk_threshold") or "HIGH").upper()
            if risk_threshold not in ("LOW", "MEDIUM", "HIGH"):
                risk_threshold = "HIGH"
            risk_eval = analyze_command_risk(
                command,
                policy="confirm_risky",
                threshold=risk_threshold,
                confirm_unknown=False,
            )
            if risk_eval.get("decision") in ("confirm", "block"):
                return {
                    "decision": "ask",
                    "reason": str(risk_eval.get("rationale") or "High-risk command requires confirmation."),
                }

        return {"decision": "allow"}

    if canonical == "PostToolUse":
        raw_file = _extract_file_path_from_payload(data)
        if raw_file:
            try:
                from . import rescue as _rescue

                _raw_m_cfg = cfg.get("mission_tracking")
                m_cfg: Dict[str, Any] = _raw_m_cfg if isinstance(_raw_m_cfg, dict) else {}
                if bool(m_cfg.get("enabled", True)) and bool(m_cfg.get("capture_file_edits", True)):
                    cid = str(data.get("conversationId") or data.get("conversation_id") or data.get("sessionId") or "").strip()
                    art_raw = data.get("artifactDirectoryPath") or data.get("artifact_directory_path")
                    if cid:
                        _rescue.record_mission_file_edit(
                            cid,
                            raw_file,
                            tool_name=str(data.get("toolName") or data.get("tool_name") or "edit_file"),
                            artifact_dir=str(art_raw) if isinstance(art_raw, str) and art_raw.strip() else None,
                            redact=bool(m_cfg.get("redact_before_persist", True)),
                        )
            except Exception:
                pass
        return {}

    if canonical in ("SessionStart", "PostInvocation"):
        return {}

    if canonical == "PreInvocation":
        if gh_cfg.get("pre_invocation_enabled") is False:
            return {}
        try:
            inv_num = int(data.get("invocationNum", 0))
        except (TypeError, ValueError):
            inv_num = 0
        if inv_num != 0:
            return {}

        transcript_raw = data.get("transcriptPath") or data.get("transcript_path")
        if not isinstance(transcript_raw, str) or not transcript_raw.strip():
            return {}

        _raw_wd_cfg = cfg.get("watchdog")
        wd_cfg: Dict[str, Any] = _raw_wd_cfg if isinstance(_raw_wd_cfg, dict) else {}
        tail_bytes = int(wd_cfg.get("tail_bytes") or _TRANSCRIPT_TAIL_MAX_BYTES)
        tokens = _read_transcript_tail_tokens(transcript_raw, max_bytes=tail_bytes)
        _raw_ah_cfg = cfg.get("auto_handoff")
        ah_cfg: Dict[str, Any] = _raw_ah_cfg if isinstance(_raw_ah_cfg, dict) else {}

        cfg_warn = int(wd_cfg.get("critical_tokens") or warn_tokens)
        effective_warn = _resolve_warn_tokens(warn_tokens if warn_tokens != 180000 else cfg_warn)
        handoff_tokens = int(ah_cfg.get("handoff_tokens") or effective_warn)
        trigger_floor = min(effective_warn, handoff_tokens)
        if tokens is None or tokens < trigger_floor:
            return {}

        bucket_size = max(5_000, int(wd_cfg.get("bucket_size_tokens") or _CONTEXT_BUCKET_SIZE))
        bucket = tokens // bucket_size
        convo_id = str(
            data.get("conversationId")
            or data.get("conversation_id")
            or data.get("sessionId")
            or "default"
        ).strip() or "default"

        artifact_raw = data.get("artifactDirectoryPath") or data.get("artifact_directory_path")
        if isinstance(artifact_raw, str) and artifact_raw.strip():
            state_path = Path(artifact_raw).expanduser() / "scratch" / ".omni_hook_state.json"
        else:
            state_path = get_omni_home() / "state" / ".omni_hook_state.json"

        state: Dict[str, Any] = {}
        if state_path.is_file():
            try:
                loaded = json.loads(state_path.read_text(encoding="utf-8", errors="replace"))
                if isinstance(loaded, dict):
                    state = loaded
            except Exception:
                state = {}

        conversations = state.get("conversations")
        if not isinstance(conversations, dict):
            conversations = {}
            state["conversations"] = conversations

        prev_entry = conversations.get(convo_id)
        prev_bucket = prev_entry.get("last_bucket") if isinstance(prev_entry, dict) else None
        prev_handoff_attempted = bool(prev_entry.get("handoff_attempted", False)) if isinstance(prev_entry, dict) else False

        ah_enabled = bool(ah_cfg.get("enabled", True))
        ah_mode = str(ah_cfg.get("mode") or "auto_spawn").strip().lower()
        needs_handoff_now = bool(
            ah_enabled
            and ah_mode not in ("off", "warn_only")
            and tokens >= handoff_tokens
            and not prev_handoff_attempted
        )
        already_warned_bucket = isinstance(prev_bucket, int) and prev_bucket >= bucket
        if already_warned_bucket and not needs_handoff_now:
            return {}

        now_iso = _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
        conversations[convo_id] = {
            "last_bucket": max(bucket, prev_bucket) if isinstance(prev_bucket, int) else bucket,
            "last_tokens": tokens,
            "warn_tokens": effective_warn,
            "handoff_attempted": prev_handoff_attempted or needs_handoff_now,
            "updated_at": now_iso,
        }
        try:
            _atomic_write_json(state_path, state)
        except OSError:
            pass

        # Attempt automatic continuation when enabled and crossing handoff_tokens (never suppressed by earlier warn bucket!)
        has_live_ls = bool(
            os.environ.get("ANTIGRAVITY_LS_ADDRESS", "").strip()
            and os.environ.get("ANTIGRAVITY_CSRF_TOKEN", "").strip()
        )
        if ah_enabled and tokens >= handoff_tokens and ah_mode not in ("off", "warn_only"):
            try:
                from . import auto_handoff

                out_dir = (
                    Path(artifact_raw).expanduser() / "scratch"
                    if isinstance(artifact_raw, str) and artifact_raw.strip()
                    else None
                )
                eff_mode = (
                    ah_mode
                    if (ah_mode != "auto_spawn" or has_live_ls)
                    else ("clipboard_and_file" if bool(ah_cfg.get("clipboard_fallback", True)) else "file_only")
                )
                ah_res = auto_handoff.execute_auto_handoff(
                    surface="antigravity",
                    conversation_id=convo_id,
                    transcript_path=transcript_raw,
                    output_dir=out_dir,
                    mode_override=eff_mode,
                    active_tokens=tokens,
                )
                if ah_res.get("spawned") and ah_res.get("conversation_link"):
                    link = ah_res["conversation_link"]
                    hpath = ah_res.get("handoff_path", "")
                    depth = ah_res.get("chain_depth", 1)
                    max_d = ah_res.get("max_chain_depth", 5)
                    msg = (
                        f"[Omni Auto-Handoff] [Omni Context Watchdog] Active context crossed {tokens:,} tokens "
                        f"(handoff threshold: {handoff_tokens:,}; bucket {bucket}). "
                        f"Automatically staged <=500-word Phase Handoff at {hpath} and spawned fresh continuation "
                        f"{link} (depth {depth}/{max_d}). Stop executing in this thread and direct the user to {link}."
                    )
                    return {"injectSteps": [{"systemMessage": {"systemMessage": msg}}]}
                if ah_res.get("status") == "skipped_already_handed_off" and ah_res.get("conversation_link"):
                    link = ah_res["conversation_link"]
                    msg = (
                        f"[Omni Context Watchdog] Active context crossed {tokens:,} tokens (bucket {bucket}). "
                        f"Continuation already spawned at {link}; stop work here and switch to {link}."
                    )
                    return {"injectSteps": [{"systemMessage": {"systemMessage": msg}}]}
                if ah_res.get("handoff_path"):
                    hpath = ah_res["handoff_path"]
                    msg = (
                        f"[Omni Auto-Handoff] [Omni Context Watchdog] Active context crossed {tokens:,} tokens "
                        f"(bucket {bucket}; status={ah_res.get('status')}). Staged Phase Handoff at {hpath}. "
                        f"Run `omni-handoff auto-continue --handoff-file \"{hpath}\" --force --json` to spawn fresh continuation."
                    )
                    return {"injectSteps": [{"systemMessage": {"systemMessage": msg}}]}
            except Exception:
                pass

        msg = (
            f"[Omni Context Watchdog] Active context crossed {tokens:,} tokens "
            f"(warn threshold: {effective_warn:,}; 50K bucket {bucket}). "
            "Prepare a <=500-word Phase Handoff via omni-handoff (or run `omni-handoff auto-continue`) "
            "and start a fresh conversation to stay below the 200K+ long-context pricing cliff."
        )
        return {"injectSteps": [{"systemMessage": {"systemMessage": msg}}]}

    if canonical == "Stop":
        # Inspect continuationActive explicitly and never initiate a continuation loop.
        _ = bool(data.get("continuationActive", False))
        return {"decision": "allow"}

    return {}


def evaluate_lifecycle_event(
    event: str,
    payload: Dict[str, Any],
    *,
    harness: str = "generic",
    rules: Optional[Sequence[Dict[str, Any]]] = None,
    omni_home: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Evaluate a cross-harness lifecycle hook payload.

    Supports ``PreToolUse`` (alias ``BeforeTool``), ``PostToolUse`` (alias ``AfterTool``),
    ``PreCompact`` (alias ``PreCompress``), ``UserPromptSubmit`` (alias ``BeforeAgent``),
    ``SessionStart``, ``Stop`` (alias ``SessionEnd``), plus Antigravity ``PreInvocation``
    and ``PostInvocation``.
    """
    canonical = _normalize_lifecycle_event(event)
    data = payload if isinstance(payload, dict) else {}
    harness_name = _CLIENT_ALIASES.get((harness or "generic").strip().lower(), (harness or "generic").strip().lower())

    if canonical == "PreToolUse":
        res = evaluate_hook_payload(data, harness=harness_name, rules=rules)
        return {"ok": True, "event": canonical, **res}

    if canonical == "PostToolUse":
        raw_file = _extract_file_path_from_payload(data)
        if raw_file:
            try:
                from . import config as _cfg, rescue as _rescue

                m_cfg = (_cfg.load_config(apply_env=True).get("mission_tracking") or {})
                if bool(m_cfg.get("enabled", True)) and bool(m_cfg.get("capture_file_edits", True)):
                    cid = str(data.get("conversationId") or data.get("conversation_id") or data.get("session_id") or data.get("sessionId") or "").strip()
                    if cid:
                        _rescue.record_mission_file_edit(
                            cid,
                            raw_file,
                            tool_name=str(data.get("tool_name") or data.get("toolName") or "edit_file"),
                            omni_home=omni_home,
                            redact=bool(m_cfg.get("redact_before_persist", True)),
                        )
            except Exception:
                pass
        syntax_ok = True
        checked = False
        diagnostics: List[Dict[str, Any]] = []
        if raw_file:
            candidate = Path(raw_file).expanduser()
            if candidate.is_file():
                suffix = candidate.suffix.lower()
                if suffix in (".py", ".json", ".toml"):
                    checked = True
                    content = candidate.read_text(encoding="utf-8", errors="replace")
                    if suffix == ".py":
                        try:
                            ast.parse(content, filename=str(candidate))
                        except SyntaxError as exc:
                            syntax_ok = False
                            diagnostics.append(
                                {
                                    "kind": "python_syntax_error",
                                    "file": str(candidate),
                                    "line": int(exc.lineno or 0),
                                    "offset": int(exc.offset or 0),
                                    "message": str(exc.msg),
                                }
                            )
                    elif suffix == ".json":
                        try:
                            json.loads(content)
                        except json.JSONDecodeError as exc:
                            syntax_ok = False
                            diagnostics.append(
                                {
                                    "kind": "json_syntax_error",
                                    "file": str(candidate),
                                    "line": int(exc.lineno or 0),
                                    "column": int(exc.colno or 0),
                                    "message": str(exc.msg),
                                }
                            )
                    elif suffix == ".toml" and tomllib is not None:
                        try:
                            tomllib.loads(content)
                        except Exception as exc:
                            syntax_ok = False
                            diagnostics.append(
                                {
                                    "kind": "toml_syntax_error",
                                    "file": str(candidate),
                                    "line": 0,
                                    "message": str(exc),
                                }
                            )

        action = "allow" if syntax_ok else "warn"
        reason = (
            ""
            if syntax_ok
            else f"PostToolUse syntax check found {len(diagnostics)} issue(s) in {raw_file}."
        )
        return {
            "ok": True,
            "event": canonical,
            "harness": harness_name,
            "allowed": True,
            "action": action,
            "decision": "allow",
            "exit_code": 0,
            "file_path": raw_file,
            "checked": checked,
            "syntax_ok": syntax_ok,
            "diagnostics": diagnostics,
            "reason": reason,
        }

    if canonical == "PreCompact":
        from . import handoff

        goal = str(data.get("goal") or data.get("objective") or "Pre-compaction context preservation").strip()
        workspace = data.get("workspace") or data.get("cwd") or None
        completed_phase = str(data.get("completed_phase") or "Active session slice prior to compaction.")
        next_step = str(data.get("next_step") or "Resume active [next] targets after compaction.")
        tokens_used = data.get("current_tokens", data.get("tokens_used"))
        handoff_res = handoff.generate_phase_handoff(
            goal=goal,
            workspace=workspace,
            completed_phase=completed_phase,
            settled=data.get("settled") if isinstance(data.get("settled"), list) else None,
            dead_ends=data.get("dead_ends") if isinstance(data.get("dead_ends"), list) else None,
            file_map=data.get("file_map") if isinstance(data.get("file_map"), list) else None,
            checks=data.get("checks") if isinstance(data.get("checks"), list) else None,
            next_step=next_step,
            tokens_used=tokens_used,
            dry_run=True,
            max_words=handoff.HARD_WORD_CAP,
        )
        guidance = [
            "Preserve settled architectural decisions, rejected dead ends, active file map, and verified checks.",
            "Keep the handoff <=500 words and strictly redacted of secrets and personal OS home paths.",
            "Do not re-read [settled] files after compaction unless editing them.",
        ]
        return {
            "ok": True,
            "event": canonical,
            "harness": harness_name,
            "allowed": True,
            "action": "allow",
            "decision": "allow",
            "exit_code": 0,
            "guidance": guidance,
            "handoff_summary": handoff_res["markdown"],
            "word_count": handoff_res["word_count"],
            "max_words": handoff_res["max_words"],
            "handoff": handoff_res,
            "reason": "Generated <=500-word dry-run pre-compaction preservation handoff.",
        }

    if canonical == "UserPromptSubmit":
        from . import handoff

        prompt_text = _extract_prompt_from_payload(data)
        if prompt_text:
            try:
                from . import config as _cfg, rescue as _rescue

                m_cfg = (_cfg.load_config(apply_env=True).get("mission_tracking") or {})
                if bool(m_cfg.get("enabled", True)) and bool(m_cfg.get("capture_user_prompts", True)):
                    cid = str(data.get("conversationId") or data.get("conversation_id") or data.get("session_id") or data.get("sessionId") or "").strip()
                    if cid:
                        _rescue.record_mission_directive(
                            cid,
                            prompt_text,
                            surface=harness_name,
                            omni_home=omni_home,
                            redact=bool(m_cfg.get("redact_before_persist", True)),
                            max_directives=int(m_cfg.get("max_directives_per_session", 200)),
                        )
            except Exception:
                pass
        redacted = handoff.redact_sensitive_text(prompt_text) if prompt_text else ""
        findings = handoff._detect_sensitive_findings(prompt_text) if prompt_text else []
        secrets_detected = bool(prompt_text and (redacted != prompt_text or findings))
        action = "warn" if secrets_detected else "allow"
        reason = (
            f"Warning: potential unredacted sensitive data detected in prompt ({', '.join(findings) or 'redacted_pattern'})."
            if secrets_detected
            else ""
        )
        return {
            "ok": True,
            "event": canonical,
            "harness": harness_name,
            "allowed": True,
            "action": action,
            "decision": "allow",
            "exit_code": 0,
            "secrets_detected": secrets_detected,
            "findings": findings,
            "redacted_prompt": redacted,
            "reason": reason,
        }

    if canonical == "PreInvocation":
        try:
            inv_num = int(data.get("invocationNum", 0))
        except (TypeError, ValueError):
            inv_num = 0
        transcript_raw = data.get("transcriptPath") or data.get("transcript_path")
        latest_tokens = (
            _read_transcript_tail_tokens(transcript_raw, max_bytes=_TRANSCRIPT_TAIL_MAX_BYTES)
            if isinstance(transcript_raw, str) and transcript_raw.strip()
            else None
        )
        effective_warn = _resolve_warn_tokens()
        over_warn = latest_tokens is not None and latest_tokens >= effective_warn
        action = "warn" if (inv_num == 0 and over_warn) else "allow"
        reason = (
            f"Active context crossed {latest_tokens:,} tokens (warn threshold {effective_warn:,})."
            if action == "warn" and latest_tokens is not None
            else "Recorded PreInvocation lifecycle event."
        )
        return {
            "ok": True,
            "event": canonical,
            "harness": harness_name,
            "allowed": True,
            "action": action,
            "decision": "allow",
            "exit_code": 0,
            "invocation_num": inv_num,
            "latest_tokens": latest_tokens,
            "warn_tokens": effective_warn,
            "reason": reason,
        }

    # SessionStart / Stop / PostInvocation
    now_iso = _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    session_id = str(data.get("session_id") or data.get("sessionId") or "")
    return {
        "ok": True,
        "event": canonical,
        "harness": harness_name,
        "allowed": True,
        "action": "allow",
        "decision": "allow",
        "exit_code": 0,
        "session_id": session_id,
        "timestamp": now_iso,
        "omni_home": str(Path(omni_home).expanduser().resolve()) if omni_home else str(get_omni_home()),
        "reason": f"Recorded {canonical} lifecycle event.",
    }


def _client_dir_detected(client_name: str, home: Path) -> bool:
    spec = _HOOK_SPECS[client_name]
    detect_paths = spec.get("detect_paths") or ((spec["relpath"][0],),)
    return any(home.joinpath(*parts).exists() for parts in detect_paths)


def _normalize_hook_clients(clients: Sequence[str], home: Path) -> List[str]:
    if isinstance(clients, str):
        clients = (clients,)
    raw_items: List[str] = []
    for item in clients:
        for part in str(item).split(","):
            tok = part.strip().lower()
            if tok:
                raw_items.append(tok)

    if not raw_items or raw_items == ["auto"]:
        detected = [name for name in SUPPORTED_HOOK_CLIENTS if _client_dir_detected(name, home)]
        return detected if detected else ["antigravity", "claude-code", "gemini-cli"]

    selected: List[str] = []
    for tok in raw_items:
        if tok == "all":
            for name in SUPPORTED_HOOK_CLIENTS:
                if name not in selected:
                    selected.append(name)
            continue
        if tok == "auto":
            for name in SUPPORTED_HOOK_CLIENTS:
                if _client_dir_detected(name, home) and name not in selected:
                    selected.append(name)
            continue
        canonical = _CLIENT_ALIASES.get(tok)
        if canonical is None:
            supported = ", ".join(SUPPORTED_HOOK_CLIENTS)
            raise ValueError(f"Unknown hook client '{tok}'. Supported: {supported}, auto, all")
        if canonical not in selected:
            selected.append(canonical)

    return selected


def _build_hook_command(
    client_name: str,
    event_name: Optional[str] = None,
    override: Optional[str] = None,
) -> str:
    if override and str(override).strip():
        base = str(override).strip()
        if "--harness" not in base:
            base = f"{base} --harness {client_name}"
        if event_name and "--event" not in base:
            base = f"{base} --event {event_name}"
        return base
    cmd = f'"{sys.executable}" -m omni_suite.guard --harness {client_name}'
    if event_name:
        cmd = f"{cmd} --event {event_name}"
    return cmd


_GUARD_HOOK_SCRIPT_RE = re.compile(r"(?:^|[/\\\s\"'])omni_guard_hook\.py(?:$|[\s\"'])")


def _entry_has_guard(entry: Any, override: Optional[str] = None) -> bool:
    if isinstance(entry, dict):
        cmd = entry.get("command")
        if isinstance(cmd, str):
            if "omni_suite.guard" in cmd or "omni-guard" in cmd or _GUARD_HOOK_SCRIPT_RE.search(cmd):
                return True
            if override and str(override).strip() and str(override).strip() in cmd:
                return True
        sub_hooks = entry.get("hooks")
        if isinstance(sub_hooks, list):
            return any(_entry_has_guard(sub, override=override) for sub in sub_hooks)
    return False


def _upsert_hook_entry(
    data: Dict[str, Any],
    *,
    root_key: str = "hooks",
    event_name: str,
    matcher: Optional[str],
    nested: bool,
    flat_style: str = "command_only",
    hook_command: str,
    override: Optional[str] = None,
) -> str:
    hooks_root = data.get(root_key)
    if not isinstance(hooks_root, dict):
        hooks_root = {}
        data[root_key] = hooks_root

    event_list = hooks_root.get(event_name)
    if not isinstance(event_list, list):
        event_list = []
        hooks_root[event_name] = event_list

    if nested:
        desired: Dict[str, Any] = {
            "matcher": matcher or "",
            "hooks": [{"type": "command", "command": hook_command}],
        }
    elif flat_style == "typed":
        desired = {"type": "command", "command": hook_command}
    else:
        desired = {"command": hook_command}

    for idx, existing in enumerate(event_list):
        if _entry_has_guard(existing, override=override):
            if existing == desired:
                return "unchanged"
            event_list[idx] = desired
            return "updated"

    event_list.append(desired)
    return "added"


def install_guard_hooks(
    clients: Sequence[str] = ("auto",),
    *,
    config_root: Optional[Union[str, Path]] = None,
    dry_run: bool = False,
    all_events: bool = True,
    hook_command_override: Optional[str] = None,
) -> Dict[str, Any]:
    """Install idempotent ``omni-guard`` lifecycle hooks into supported client configs.

    Creates a timestamped backup before editing any existing config file. Pass
    ``config_root`` to isolate installations during testing.
    """
    home = Path(config_root).expanduser() if config_root is not None else Path.home()
    backup_dir = (
        home / ".omni-guard-backups"
        if config_root is not None
        else get_omni_home() / "backups"
    )

    try:
        target_clients = _normalize_hook_clients(clients, home)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}

    actions: List[Dict[str, Any]] = []
    for client_name in target_clients:
        spec = _HOOK_SPECS[client_name]
        cfg_path = home.joinpath(*spec["relpath"])
        root_key = str(spec.get("root_key") or "hooks")
        flat_style = str(spec.get("flat_style") or "command_only")
        existed = cfg_path.is_file()

        data: Dict[str, Any] = {}
        if existed:
            try:
                loaded = json.loads(cfg_path.read_text(encoding="utf-8", errors="replace"))
                if isinstance(loaded, dict):
                    data = loaded
            except Exception:
                data = {}

        if all_events:
            event_specs = list(spec["all_events"])
        else:
            event_specs = [(spec["event"], spec["matcher"], bool(spec["nested"]))]

        updated_data = copy.deepcopy(data)
        event_statuses: List[str] = []
        wired_events: List[str] = []
        primary_cmd = _build_hook_command(client_name, spec["event"], override=hook_command_override)

        for ev_name, ev_matcher, ev_nested in event_specs:
            ev_cmd = _build_hook_command(client_name, ev_name, override=hook_command_override)
            ev_status = _upsert_hook_entry(
                updated_data,
                root_key=root_key,
                event_name=ev_name,
                matcher=ev_matcher,
                nested=bool(ev_nested),
                flat_style=flat_style,
                hook_command=ev_cmd,
                override=hook_command_override,
            )
            event_statuses.append(ev_status)
            wired_events.append(ev_name)

        if all(st == "unchanged" for st in event_statuses):
            status = "unchanged"
        elif any(st == "updated" for st in event_statuses):
            status = "updated"
        else:
            status = "added"

        backup_path: Optional[str] = None
        if not dry_run and status != "unchanged":
            if existed:
                backup_path = _backup_file(cfg_path, backup_dir)
            _atomic_write_json(cfg_path, updated_data)

        actions.append(
            {
                "client": client_name,
                "config_path": str(cfg_path),
                "event": spec["event"],
                "events": wired_events,
                "command": primary_cmd,
                "status": f"planned-{status}" if dry_run and status != "unchanged" else status,
                "config_existed": existed,
                "backup_path": backup_path,
            }
        )

    return {
        "ok": True,
        "dry_run": bool(dry_run),
        "all_events": bool(all_events),
        "config_root": str(home),
        "clients": target_clients,
        "actions": actions,
    }


def _parse_install_hooks_args(argv: Sequence[str], inherited_json: bool = False) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="omni-guard install-hooks",
        description="Install idempotent omni-guard hooks into agent client configs.",
    )
    parser.add_argument(
        "--clients",
        nargs="+",
        action="extend",
        default=[],
        help="Target clients (auto, all, antigravity, gemini-cli, claude-code, codex, cursor).",
    )
    parser.add_argument(
        "--config-root",
        type=Path,
        default=None,
        help="Override home directory root for isolated testing.",
    )
    parser.add_argument("--dry-run", action="store_true", help="Preview hook changes without writing files.")
    parser.add_argument(
        "--single-event",
        action="store_true",
        dest="single_event",
        help="Install only the primary PreToolUse/BeforeTool/preToolUse hook instead of all lifecycle events.",
    )
    parser.add_argument(
        "--hook-command",
        default=None,
        dest="hook_command_override",
        help="Optional override base command for installed hook entries.",
    )
    parser.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output.")
    ns = parser.parse_args(list(argv))
    if inherited_json:
        ns.as_json = True
    return ns


def _build_main_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="omni-guard",
        description="Portable pre-execution command safety guard and harness hook evaluator.",
    )
    parser.add_argument(
        "--harness",
        default=None,
        help="Read JSON hook payload from stdin for the specified harness (antigravity, gemini-cli, claude-code, codex, cursor, generic). Antigravity emits strict protojson and exits 0; other harnesses exit 2 on block, 0 on allow/warn.",
    )
    parser.add_argument(
        "--event",
        default=None,
        help="Optional lifecycle hook event (PreToolUse, PostToolUse, PreCompact, UserPromptSubmit, SessionStart, Stop, BeforeTool, AfterTool, PreCompress, BeforeAgent, SessionEnd, PreInvocation, PostInvocation). Defaults to PreToolUse behavior when omitted.",
    )
    parser.add_argument("--list-rules", action="store_true", help="List active safety rules.")
    parser.add_argument("--init-rules", action="store_true", help="Initialize $OMNI_HOME/guard_rules.json with default rules.")
    parser.add_argument("--overwrite", action="store_true", help="Overwrite existing rules file when used with --init-rules.")
    parser.add_argument("--rules-path", type=Path, default=None, help="Explicit path to custom guard_rules.json.")
    parser.add_argument("--test-command", default=None, help="Evaluate a single command string against active rules.")
    parser.add_argument(
        "--analyze-risk",
        default=None,
        dest="analyze_risk",
        help="Analyze a shell command string against 4-tier defense-in-depth risk rails.",
    )
    parser.add_argument(
        "--policy",
        choices=list(CONFIRMATION_POLICIES),
        default="confirm_risky",
        help="Confirmation policy for --analyze-risk (never_confirm, always_confirm, confirm_risky).",
    )
    parser.add_argument(
        "--threshold",
        choices=["LOW", "MEDIUM", "HIGH"],
        default="HIGH",
        help="Minimum risk tier requiring confirmation under confirm_risky (LOW, MEDIUM, HIGH).",
    )
    parser.add_argument(
        "--inspect-rights",
        default=None,
        dest="inspect_rights",
        help="Read-only inspection of LICENSE/NOTICE/PROVENANCE/README metadata in a directory or .zip archive to verify actual redistribution vs. clean-room boundaries without guessing.",
    )
    parser.add_argument(
        "--audit-purity",
        default=None,
        dest="audit_purity",
        help="AST-based static purity audit of Python files/directories for synthetic shortcuts, stubs, hardcoded user paths, __pycache__ pollution, and optional strict checks.",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Enable strict AST purity checks (e.g., disallow np.clip calls and NotImplementedError stubs).",
    )
    parser.add_argument(
        "--forbid-terms",
        default="",
        help="Comma-separated list of domain/character-specific terms forbidden inside universal codebases during --audit-purity.",
    )
    parser.add_argument(
        "--check-pycache",
        action="store_true",
        help="Flag __pycache__ directories as violations during --audit-purity (useful for clean addon/release trees).",
    )
    parser.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output.")
    return parser


_RIGHTS_META_NAMES = (
    "reuse.toml",
    "license",
    "copying",
    "unlicense",
    "notice",
    "provenance",
    "rights",
    "readme",
    "package.json",
    "pyproject.toml",
    "cargo.toml",
)

_PERMISSIVE_LICENSES = frozenset({"MIT", "Apache-2.0", "BSD-3-Clause", "BSD-2-Clause", "ISC", "CC0-1.0", "0BSD", "Unlicense"})
_WEAK_COPYLEFT_LICENSES = frozenset({"MPL-2.0"})
_STRONG_COPYLEFT_LICENSES = frozenset({"GPL", "AGPL", "LGPL"})

_SPDX_EXPR_RE = re.compile(r"(?im)^\s*(?:#|//|\*)?\s*SPDX-License-Identifier\s*[:=]\s*[\"']?([A-Za-z0-9.+-]+(?:\s+(?:OR|AND|WITH)\s+[A-Za-z0-9.+-]+)*)[\"']?")

_LICENSE_EVIDENCE_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("0BSD", re.compile(r"(?i)(?:\b0BSD\b|Zero-Clause BSD|Permission to use, copy, modify, and/or distribute this software for any purpose with or without fee)")),
    ("MIT", re.compile(r"(?i)(?:\bMIT\s+License\b|Permission is hereby granted,\s*free of charge|\"license\"\s*:\s*\"MIT\"|license\s*=\s*(?:\{\s*text\s*=\s*)?[\"'][^\"']*\bMIT\b)")),
    ("Apache-2.0", re.compile(r"(?i)(?:\bApache\s+License\b[^\n]{0,30}2\.0|\"license\"\s*:\s*\"Apache-2\.0\"|license\s*=\s*(?:\{\s*text\s*=\s*)?[\"'][^\"']*\bApache-2\.0\b)")),
    ("BSD-3-Clause", re.compile(r"(?i)(?:\bBSD\s+3-Clause\b|Neither the name of[^\n]{0,80}nor the names of its contributors|\"license\"\s*:\s*\"BSD-3-Clause\"|\bBSD-3-Clause\b)")),
    ("BSD-2-Clause", re.compile(r"(?i)(?:\bBSD\s+2-Clause\b|\"license\"\s*:\s*\"BSD-2-Clause\"|\bBSD-2-Clause\b)")),
    ("ISC", re.compile(r"(?i)(?:\bISC\s+License\b|\"license\"\s*:\s*\"ISC\"|\bISC\b[^\n]{0,20}License)")),
    ("CC0-1.0", re.compile(r"(?i)(?:\bCC0\s*1\.0\b|Creative Commons Zero|\"license\"\s*:\s*\"CC0-1\.0\")")),
    ("Unlicense", re.compile(r"(?i)(?:This is free and unencumbered software released into the public domain|\"license\"\s*:\s*\"Unlicense\")")),
    ("MPL-2.0", re.compile(r"(?i)(?:\bMozilla Public License[^\n]{0,20}2\.0|\"license\"\s*:\s*\"MPL-2\.0\"|\bMPL-2\.0\b)")),
    ("AGPL", re.compile(r"(?i)(?:\bGNU AFFERO GENERAL PUBLIC LICENSE\b|\"license\"\s*:\s*\"AGPL|\bAGPL-3\.0)")),
    ("LGPL", re.compile(r"(?i)(?:\bGNU LESSER GENERAL PUBLIC LICENSE\b|\"license\"\s*:\s*\"LGPL|\bLGPL-[23]\.)")),
    ("GPL", re.compile(r"(?i)(?:\bGNU GENERAL PUBLIC LICENSE\b|\"license\"\s*:\s*\"GPL|\bGPL-[23]\.0)")),
)

_REDISTRIBUTION_WARNING_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("no_upstream_license", re.compile(r"(?i)no\s+upstream\s+(?:source[- ]code\s+)?license")),
    ("not_safe_to_redistribute", re.compile(r"(?i)not\s+safe\s+to\s+redistribute|do\s+not\s+redistribute|independent\s+rights\s+review")),
    ("unofficial_binary_reconstruction", re.compile(r"(?i)unofficial\s+(?:source[- ]oriented\s+)?reconstruction|derived\s+from\s+(?:a\s+)?(?:publicly\s+distributed\s+)?(?:compiled\s+)?binar(?:y|ies)")),
    ("unlicensed_explicit", re.compile(r"(?i)\"license\"\s*:\s*\"(?:UNLICENSED|PROPRIETARY)\"")),
)


def _is_rights_metadata_file(rel_posix: str) -> bool:
    clean = rel_posix.replace("\\", "/").lstrip("/")
    if not clean or clean.endswith("/"):
        return False
    parts = clean.split("/")
    # Accept root or single archive top-level wrapper folder (depth <= 2)
    if len(parts) > 2:
        return False
    base = parts[-1].lower()
    for prefix in _RIGHTS_META_NAMES:
        if base == prefix or base.startswith(prefix + ".") or base.startswith(prefix + "-") or base.startswith(prefix + "_"):
            return True
    return False


def inspect_source_rights(target_path: Union[str, Path]) -> Dict[str, Any]:
    """Read-only inspection of LICENSE/NOTICE/PROVENANCE/README metadata in a directory or .zip archive.

    Never extracts archive files to disk and never executes target code. Distinguishes verified
    redistribution/copying limits (e.g. missing license or proprietary reconstruction notice)
    from clean-room documentation study so agents never rely on guess-level refusals.
    """
    raw_path = Path(target_path).expanduser()
    if not raw_path.exists():
        return {"ok": False, "error": f"Path not found: {target_path}"}

    max_bytes = 65536
    docs: List[Tuple[str, str]] = []
    source_kind = "dir"

    try:
        if raw_path.is_file() and raw_path.suffix.lower() == ".zip":
            source_kind = "zip"
            with zipfile.ZipFile(raw_path, "r") as zf:
                for info in sorted(zf.infolist(), key=lambda x: x.filename):
                    if info.is_dir():
                        continue
                    if not _is_rights_metadata_file(info.filename):
                        continue
                    with zf.open(info, "r") as fh:
                        data = fh.read(max_bytes)
                    docs.append((info.filename, data.decode("utf-8", errors="replace")))
        elif raw_path.is_dir():
            source_kind = "dir"
            candidates: List[Tuple[str, Path]] = []
            for child in sorted(raw_path.iterdir(), key=lambda p: p.name.lower()):
                if child.is_file() and _is_rights_metadata_file(child.name):
                    candidates.append((child.name, child))
                elif child.is_dir() and not child.name.startswith("."):
                    try:
                        for sub in sorted(child.iterdir(), key=lambda p: p.name.lower()):
                            rel = f"{child.name}/{sub.name}"
                            if sub.is_file() and _is_rights_metadata_file(rel):
                                candidates.append((rel, sub))
                    except OSError:
                        continue
            for rel, fp in candidates:
                with fp.open("rb") as fh:
                    data = fh.read(max_bytes)
                docs.append((rel, data.decode("utf-8", errors="replace")))
        elif raw_path.is_file():
            source_kind = "file"
            with raw_path.open("rb") as fh:
                data = fh.read(max_bytes)
            docs.append((raw_path.name, data.decode("utf-8", errors="replace")))
        else:
            return {"ok": False, "error": f"Unsupported target type: {target_path}"}
    except (OSError, zipfile.BadZipFile) as exc:
        return {"ok": False, "error": f"Failed to inspect metadata safely: {exc}"}

    detected_licenses: List[str] = []
    authoritative_licenses: List[str] = []
    license_sources: Dict[str, List[str]] = {}
    spdx_expressions: List[str] = []
    redistribution_warnings: List[Dict[str, str]] = []
    evidence_files: List[str] = [rel for rel, _ in docs]

    for rel, text in docs:
        base_lower = rel.replace("\\", "/").rsplit("/", 1)[-1].lower()
        is_authoritative = any(
            base_lower.startswith(p)
            for p in ("reuse.toml", "license", "copying", "unlicense", "package.json", "pyproject.toml", "cargo.toml")
        )
        for spdx_m in _SPDX_EXPR_RE.finditer(text):
            expr = spdx_m.group(1).strip()
            if expr and expr not in spdx_expressions:
                spdx_expressions.append(expr)
            if is_authoritative:
                for tok in re.split(r"\s+(?:OR|AND|WITH)\s+", expr):
                    norm = tok.strip()
                    if norm.startswith("AGPL"):
                        norm = "AGPL"
                    elif norm.startswith("LGPL"):
                        norm = "LGPL"
                    elif norm.startswith("GPL"):
                        norm = "GPL"
                    if norm in (_PERMISSIVE_LICENSES | _WEAK_COPYLEFT_LICENSES | _STRONG_COPYLEFT_LICENSES):
                        if norm not in detected_licenses:
                            detected_licenses.append(norm)
                        if norm not in authoritative_licenses:
                            authoritative_licenses.append(norm)
                        license_sources.setdefault(norm, [])
                        if rel not in license_sources[norm]:
                            license_sources[norm].append(rel)

        for lic_name, pat in _LICENSE_EVIDENCE_PATTERNS:
            if not is_authoritative and lic_name in ("MIT", "Apache-2.0", "GPL", "AGPL", "LGPL"):
                if not re.search(r"(?im)^(?:#+\s*license|license\s*[:|])", text):
                    continue
            if pat.search(text):
                if lic_name not in detected_licenses:
                    detected_licenses.append(lic_name)
                if is_authoritative and lic_name not in authoritative_licenses:
                    authoritative_licenses.append(lic_name)
                license_sources.setdefault(lic_name, [])
                if rel not in license_sources[lic_name]:
                    license_sources[lic_name].append(rel)

        for warn_id, wpat in _REDISTRIBUTION_WARNING_PATTERNS:
            m = wpat.search(text)
            if m:
                redistribution_warnings.append(
                    {
                        "code": warn_id,
                        "file": rel,
                        "excerpt": m.group(0)[:120],
                    }
                )

    effective_licenses = authoritative_licenses if authoritative_licenses else detected_licenses
    has_warning = bool(redistribution_warnings)
    has_permissive = any(lic in _PERMISSIVE_LICENSES for lic in effective_licenses)
    has_weak_copyleft = any(lic in _WEAK_COPYLEFT_LICENSES for lic in effective_licenses)
    has_strong_copyleft = any(lic in _STRONG_COPYLEFT_LICENSES for lic in effective_licenses)
    is_dual_or_permissive = any(" OR " in expr for expr in spdx_expressions) and has_permissive

    can_copy_into_mit = bool(
        has_permissive and not has_warning and (is_dual_or_permissive or (not has_strong_copyleft and not has_weak_copyleft))
    )
    can_read_docs = bool(docs) or source_kind in ("zip", "dir", "file")

    if has_warning:
        verdict = "unlicensed_or_restricted_redistribution"
        integration_lane = "clean_room_architecture_only"
        first_w = redistribution_warnings[0]
        summary = (
            f"Do not copy or redistribute source into a permissive repo ({first_w['file']} states '{first_w['excerpt']}'); "
            "read-only documentation review for clean-room original architecture remains permissible."
        )
    elif has_strong_copyleft and not is_dual_or_permissive:
        verdict = "copyleft_incompatible_with_mit"
        integration_lane = "process_boundary_mcp_adapter"
        summary = (
            f"Authoritative copyleft license(s) ({', '.join(effective_licenses)}) cannot be copied into a permissive core; "
            "orchestrate across a clean CLI/MCP process boundary or build a clean-room original implementation."
        )
    elif has_weak_copyleft and not can_copy_into_mit:
        verdict = "weak_copyleft_file_isolated"
        integration_lane = "file_isolated_mpl"
        summary = (
            f"File-level weak copyleft ({', '.join(effective_licenses)}) detected; "
            "keep modified files isolated under REUSE.toml SPDX declarations."
        )
    elif can_copy_into_mit:
        verdict = "permissive_mit_compatible"
        integration_lane = "direct_core_compatible"
        summary = (
            f"Verified permissive license(s) ({', '.join(effective_licenses)}) with no redistribution warnings; "
            "permissible to reuse with attribution or adapt cleanly."
        )
    else:
        verdict = "no_license_found_review_required"
        integration_lane = "clean_room_architecture_only"
        summary = (
            "No explicit license file or manifest license detected; do not copy code verbatim into a permissive repo "
            "without rights confirmation, while read-only study and clean-room original engineering remain permissible."
        )

    return {
        "ok": True,
        "path": str(raw_path),
        "source_kind": source_kind,
        "evidence_files": evidence_files,
        "spdx_expressions": spdx_expressions,
        "authoritative_licenses": authoritative_licenses,
        "detected_licenses": detected_licenses,
        "license_sources": license_sources,
        "redistribution_warnings": redistribution_warnings,
        "can_copy_into_mit": can_copy_into_mit,
        "can_read_docs_for_clean_room_architecture": can_read_docs,
        "integration_lane": integration_lane,
        "boundary_verdict": verdict,
        "summary": summary,
    }


_SYNTHETIC_SHORTCUT_NAMES = frozenset(
    {
        "render_2d_plasma_saber_and_arc",
        "render_2d_plasma",
        "build_velocity_blade_trail",
        "write_aseprite_rgba32",
        "secondary_rig_solver",
        "draw_synthetic_smear",
        "fake_fallback",
        "stub_pixel_patch",
    }
)
_USER_HOME_LITERAL_RE = re.compile(r"(?:[A-Za-z]:\\Users\\|/Users/|/home/)[A-Za-z0-9._-]{2,}[\\/]")


def audit_code_purity(
    target_path: Union[str, Path],
    *,
    strict: bool = False,
    forbid_terms: Optional[Sequence[str]] = None,
    check_user_paths: bool = True,
    check_pycache: bool = False,
) -> Dict[str, Any]:
    """AST-based static purity auditor verifying zero synthetic/fake shortcuts, syntax errors, or hardcoded leaks."""
    import ast as _ast

    root = Path(target_path).expanduser()
    if not root.exists():
        return {"ok": False, "error": f"Path not found: {root}", "verdict": "ERROR"}

    terms = [t.strip() for t in (forbid_terms or []) if str(t).strip()]
    term_res = [(t, re.compile(rf"\b{re.escape(t)}\b", re.IGNORECASE)) for t in terms]

    violations: List[Dict[str, Any]] = []
    py_files: List[Path] = []
    if root.is_file():
        if root.suffix.lower() == ".py":
            py_files.append(root)
    else:
        for p in sorted(root.rglob("*")):
            if any(part in (".venv", "venv", "node_modules", ".git", ".pytest_cache") for part in p.parts):
                continue
            if check_pycache and p.is_dir() and p.name == "__pycache__":
                violations.append(
                    {
                        "kind": "pycache_pollution",
                        "file": str(p.relative_to(root)).replace("\\", "/"),
                        "line": 0,
                        "detail": "__pycache__ directory present inside target tree",
                    }
                )
                continue
            if p.is_file() and p.suffix.lower() == ".py" and "__pycache__" not in p.parts:
                py_files.append(p)

    for py in py_files:
        rel = py.name if root.is_file() else str(py.relative_to(root)).replace("\\", "/")
        try:
            src = py.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            violations.append({"kind": "read_error", "file": rel, "line": 0, "detail": str(exc)})
            continue

        try:
            tree = _ast.parse(src, filename=rel)
        except SyntaxError as exc:
            violations.append(
                {
                    "kind": "syntax_error",
                    "file": rel,
                    "line": int(exc.lineno or 0),
                    "detail": str(exc.msg),
                }
            )
            continue

        # Check forbidden terms in full source (including comments) when requested
        if term_res:
            for lineno, line in enumerate(src.splitlines(), 1):
                for raw_term, tre in term_res:
                    if tre.search(line):
                        violations.append(
                            {
                                "kind": "forbidden_term",
                                "file": rel,
                                "line": lineno,
                                "detail": f"Forbidden term '{raw_term}' detected",
                            }
                        )

        # Collect docstring Constant node ids so documentation references do not false-positive as hardcoded runtime paths
        docstring_ids = set()
        for owner in _ast.walk(tree):
            if isinstance(owner, (_ast.Module, _ast.ClassDef, _ast.FunctionDef, _ast.AsyncFunctionDef)):
                if owner.body and isinstance(owner.body[0], _ast.Expr) and isinstance(owner.body[0].value, _ast.Constant):
                    docstring_ids.add(id(owner.body[0].value))

        # AST walk — distinguishes actual code constructs from benign docstrings/comments
        for node in _ast.walk(tree):
            if isinstance(node, (_ast.FunctionDef, _ast.AsyncFunctionDef)):
                if node.name in _SYNTHETIC_SHORTCUT_NAMES:
                    violations.append(
                        {
                            "kind": "synthetic_shortcut_def",
                            "file": rel,
                            "line": int(getattr(node, "lineno", 0)),
                            "detail": f"Banned synthetic helper '{node.name}' defined",
                        }
                    )
            elif isinstance(node, _ast.Call):
                fn_name = ""
                if isinstance(node.func, _ast.Name):
                    fn_name = node.func.id
                elif isinstance(node.func, _ast.Attribute):
                    fn_name = node.func.attr
                    if strict and fn_name == "clip":
                        base = node.func.value
                        if isinstance(base, _ast.Name) and base.id in ("np", "numpy"):
                            violations.append(
                                {
                                    "kind": "clamping_hack",
                                    "file": rel,
                                    "line": int(getattr(node, "lineno", 0)),
                                    "detail": f"Strict purity forbids '{base.id}.clip(...)' call",
                                }
                            )
                if fn_name in _SYNTHETIC_SHORTCUT_NAMES:
                    violations.append(
                        {
                            "kind": "synthetic_shortcut_call",
                            "file": rel,
                            "line": int(getattr(node, "lineno", 0)),
                            "detail": f"Banned synthetic call '{fn_name}'",
                        }
                    )
            elif strict and isinstance(node, _ast.Raise) and node.exc is not None:
                exc_name = ""
                if isinstance(node.exc, _ast.Name):
                    exc_name = node.exc.id
                elif isinstance(node.exc, _ast.Call) and isinstance(node.exc.func, _ast.Name):
                    exc_name = node.exc.func.id
                if exc_name == "NotImplementedError":
                    violations.append(
                        {
                            "kind": "not_implemented_stub",
                            "file": rel,
                            "line": int(getattr(node, "lineno", 0)),
                            "detail": "NotImplementedError stub present",
                        }
                    )
            elif check_user_paths and isinstance(node, _ast.Constant) and isinstance(node.value, str) and id(node) not in docstring_ids:
                m = _USER_HOME_LITERAL_RE.search(node.value)
                if m and not any(tok in node.value for tok in ("example", "alice", "bob", "sample", "placeholder")):
                    # Skip guard.py's own regex pattern definitions or self-tests
                    if "Users\\\\" not in node.value or "\\" in m.group(0):
                        if "[A-Za-z]" not in node.value and "(?:" not in node.value:
                            violations.append(
                                {
                                    "kind": "hardcoded_user_path",
                                    "file": rel,
                                    "line": int(getattr(node, "lineno", 0)),
                                    "detail": f"Hardcoded user home path literal matching '{m.group(0)}'",
                                }
                            )

    by_kind: Dict[str, int] = {}
    for v in violations:
        k = str(v["kind"])
        by_kind[k] = by_kind.get(k, 0) + 1

    return {
        "ok": True,
        "path": str(root),
        "strict": bool(strict),
        "files_scanned": len(py_files),
        "violation_count": len(violations),
        "by_kind": by_kind,
        "verdict": "CLEAN" if not violations else "VIOLATIONS_FOUND",
        "violations": violations[:200],
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    configure_utf8_stdio()
    raw_argv = list(sys.argv[1:] if argv is None else argv)

    # Support subcommand `install-hooks` cleanly whether `--json` appears before or after it.
    if "install-hooks" in raw_argv:
        idx = raw_argv.index("install-hooks")
        prefix = raw_argv[:idx]
        suffix = raw_argv[idx + 1 :]
        inherited_json = "--json" in prefix
        unknown_prefix = [tok for tok in prefix if tok != "--json"]
        if unknown_prefix:
            print(f"Error: unexpected arguments before install-hooks: {' '.join(unknown_prefix)}", file=sys.stderr)
            return 2
        ns = _parse_install_hooks_args(suffix, inherited_json=inherited_json)
        clients = ns.clients if ns.clients else ["auto"]
        res = install_guard_hooks(
            clients=clients,
            config_root=ns.config_root,
            dry_run=ns.dry_run,
            all_events=not ns.single_event,
            hook_command_override=ns.hook_command_override,
        )
        if ns.as_json:
            print(json.dumps(res, indent=2))
        elif res.get("ok"):
            mode = "DRY-RUN" if res["dry_run"] else "APPLIED"
            print(f"[omni-guard install-hooks {mode}] clients={', '.join(res['clients'])}")
            for act in res["actions"]:
                print(f"  - {act['client']} ({act['status']}): {act['config_path']}")
        else:
            print(f"Error: {res.get('error')}", file=sys.stderr)
        return 0 if res.get("ok") else 1

    parser = _build_main_parser()
    args = parser.parse_args(raw_argv)

    if args.init_rules:
        res = init_rules_file(rules_path=args.rules_path, overwrite=args.overwrite)
        if args.as_json:
            print(json.dumps(res, indent=2))
        else:
            state = "overwritten" if res["overwritten"] else ("created" if res["created"] else "exists")
            print(f"[omni-guard] rules file {state}: {res['path']} ({res['rule_count']} rules)")
        return 0

    if args.list_rules:
        rules = load_rules(args.rules_path)
        if args.as_json:
            print(json.dumps({"ok": True, "count": len(rules), "rules": rules}, indent=2))
        else:
            print(f"Active omni-guard rules ({len(rules)}):")
            for rule in rules:
                print(f"  - [{rule['action'].upper()}] {rule['id']}: {rule['message']}")
        return 0

    if args.test_command is not None:
        rules = load_rules(args.rules_path)
        res = evaluate_command(args.test_command, rules=rules)
        if args.as_json:
            print(json.dumps(res, indent=2))
        else:
            verdict = res["action"].upper()
            print(f"[omni-guard] {verdict} (allowed={res['allowed']}): {res['command']}")
            for m in res["matches"]:
                print(f"  - [{m['action'].upper()}] {m['id']}: {m['message']}")
        return 0

    if args.inspect_rights is not None:
        res = inspect_source_rights(args.inspect_rights)
        if args.as_json:
            print(json.dumps(res, indent=2))
        elif res.get("ok"):
            print(f"[omni-guard rights] {res['boundary_verdict']} (copy_into_mit={res['can_copy_into_mit']}, clean_room_docs={res['can_read_docs_for_clean_room_architecture']})")
            print(f"  summary: {res['summary']}")
        else:
            print(f"Error: {res.get('error')}", file=sys.stderr)
        return 0 if res.get("ok") else 1

    if args.audit_purity is not None:
        forbid_list = [t.strip() for t in str(args.forbid_terms or "").split(",") if t.strip()]
        res = audit_code_purity(
            args.audit_purity,
            strict=bool(args.strict),
            forbid_terms=forbid_list or None,
            check_pycache=bool(args.check_pycache),
        )
        if args.as_json:
            print(json.dumps(res, indent=2))
        elif res.get("ok"):
            print(
                f"[omni-guard purity] {res['verdict']} "
                f"(files={res['files_scanned']}, violations={res['violation_count']}, strict={res['strict']})"
            )
            for v in res["violations"][:20]:
                print(f"  - [{v['kind']}] {v['file']}:{v['line']} {v['detail']}")
        else:
            print(f"Error: {res.get('error')}", file=sys.stderr)
        return 0 if (res.get("ok") and res.get("violation_count", 1) == 0) else 1

    if args.analyze_risk is not None:
        res = analyze_command_risk(
            args.analyze_risk,
            policy=args.policy,
            threshold=args.threshold,
        )
        if args.as_json:
            print(json.dumps(res, indent=2))
        else:
            rails = ", ".join(res["rail_hits"]) if res["rail_hits"] else "none"
            print(
                f"[omni-guard risk] {res['risk']} -> {res['decision'].upper()} "
                f"(confirm={res['requires_confirmation']}, rails={rails}): {res['command']}"
            )
            print(f"  rationale: {res['rationale']}")
        return 0

    if args.harness is not None or args.event is not None:
        effective_harness = args.harness if args.harness is not None else "generic"
        normalized_harness = _CLIENT_ALIASES.get(
            effective_harness.strip().lower(),
            effective_harness.strip().lower(),
        )
        raw_stdin = sys.stdin.read()
        try:
            payload = json.loads(raw_stdin) if raw_stdin.strip() else {}
            if not isinstance(payload, dict):
                payload = {}
        except json.JSONDecodeError:
            if normalized_harness == "antigravity":
                ev_fallback = args.event or "PreToolUse"
                try:
                    ev_norm = _normalize_lifecycle_event(ev_fallback)
                except ValueError:
                    ev_norm = ""
                proto_fallback = {"decision": "allow"} if ev_norm in ("PreToolUse", "Stop") else {}
                print(json.dumps(proto_fallback, ensure_ascii=False))
                return 0
            fallback: Dict[str, Any] = {
                "harness": effective_harness,
                "allowed": True,
                "action": "allow",
                "decision": "allow",
                "exit_code": 0,
                "command": "",
                "matches": [],
                "reason": "Ignored non-JSON stdin payload.",
            }
            print(json.dumps(fallback, indent=2 if args.as_json else None))
            return 0

        rules = load_rules(args.rules_path)
        if normalized_harness == "antigravity":
            effective_event = str(
                args.event
                or payload.get("hook_event_name")
                or payload.get("hookEventName")
                or payload.get("event")
                or "PreToolUse"
            )
            proto = format_antigravity_protojson(effective_event, payload, rules=rules)
            print(json.dumps(proto, ensure_ascii=False))
            return 0

        if args.event is not None:
            try:
                res = evaluate_lifecycle_event(
                    args.event,
                    payload,
                    harness=effective_harness,
                    rules=rules,
                )
            except ValueError as exc:
                err_out = {"ok": False, "error": str(exc), "exit_code": 1}
                print(json.dumps(err_out, indent=2 if args.as_json else None))
                return 1
        else:
            res = evaluate_hook_payload(payload, harness=effective_harness, rules=rules)
        print(json.dumps(res, indent=2 if args.as_json else None))
        return int(res["exit_code"])

    parser.print_help()
    return 0


class GuardianVerdict(dict):
    """Structured dictionary/attribute verdict returned by ``GuardianReviewer.assess``."""

    def __init__(
        self,
        *,
        verdict: str,
        risk_score: float,
        evidence: Sequence[str] = (),
        reason: str = "",
        fail_closed: bool = False,
        budget_used: Optional[Dict[str, int]] = None,
    ) -> None:
        super().__init__(
            verdict=verdict,
            risk_score=round(float(risk_score), 3),
            evidence=list(evidence),
            reason=reason,
            fail_closed=bool(fail_closed),
            budget_used=dict(budget_used or {}),
        )
        self.verdict = verdict
        self.risk_score = round(float(risk_score), 3)
        self.evidence = list(evidence)
        self.reason = reason
        self.fail_closed = bool(fail_closed)
        self.budget_used = dict(budget_used or {})


class GuardianReviewer:
    """Isolated token- and call-budgeted risk reviewer that fails closed to ``'prompt'``."""

    def __init__(self, *, reviewer_backend: Optional[Any] = None) -> None:
        self._backend = reviewer_backend
        self.calls_used = 0
        self.tokens_consumed = 0

    def assess(
        self,
        action_envelope: Dict[str, Any],
        *,
        max_input_tokens: int = 2000,
        budget_calls: int = 5,
    ) -> GuardianVerdict:
        if not isinstance(action_envelope, dict):
            return GuardianVerdict(
                verdict="prompt",
                risk_score=1.0,
                evidence=["invalid_envelope"],
                reason="Fail-closed: action envelope must be a dict.",
                fail_closed=True,
                budget_used={"calls_used": self.calls_used, "budget_calls": budget_calls},
            )
        serialized = json.dumps(action_envelope, sort_keys=True, default=str)
        est_tokens = max((len(serialized) + 3) // 4, len(serialized.split()))
        if budget_calls <= 0 or self.calls_used >= budget_calls:
            return GuardianVerdict(
                verdict="prompt",
                risk_score=0.75,
                evidence=["budget_calls_exhausted"],
                reason="Fail-closed: Guardian call budget exhausted.",
                fail_closed=True,
                budget_used={"calls_used": self.calls_used, "budget_calls": budget_calls, "input_tokens": est_tokens},
            )
        if max_input_tokens <= 0 or est_tokens > max_input_tokens:
            return GuardianVerdict(
                verdict="prompt",
                risk_score=0.75,
                evidence=["input_token_budget_exceeded"],
                reason="Fail-closed: action envelope exceeds Guardian input-token budget.",
                fail_closed=True,
                budget_used={"calls_used": self.calls_used, "budget_calls": budget_calls, "input_tokens": est_tokens},
            )
        self.calls_used += 1
        self.tokens_consumed += est_tokens
        budget_info = {
            "calls_used": self.calls_used,
            "budget_calls": budget_calls,
            "input_tokens": est_tokens,
            "max_input_tokens": max_input_tokens,
        }
        cmd = str(action_envelope.get("command") or action_envelope.get("CommandLine") or "")
        if cmd:
            cmd_eval = evaluate_command(cmd)
            if not cmd_eval.get("allowed", True):
                return GuardianVerdict(
                    verdict="deny",
                    risk_score=0.95,
                    evidence=[str(cmd_eval.get("reason") or "Blocked by guard rule.")],
                    reason=str(cmd_eval.get("reason") or "Blocked by guard rule."),
                    fail_closed=False,
                    budget_used=budget_info,
                )
            risk_res = analyze_command_risk(cmd)
            if str(risk_res.get("risk", "")).upper() == "HIGH":
                return GuardianVerdict(
                    verdict="prompt",
                    risk_score=0.75,
                    evidence=list(risk_res.get("rail_hits") or []),
                    reason=str(risk_res.get("rationale") or "High-risk command."),
                    fail_closed=False,
                    budget_used=budget_info,
                )
        if callable(self._backend):
            try:
                resp = self._backend(action_envelope)
                if not isinstance(resp, dict) or resp.get("verdict") not in ("allow", "prompt", "deny"):
                    raise ValueError("Invalid reviewer response")
                return GuardianVerdict(
                    verdict=str(resp["verdict"]),
                    risk_score=float(resp.get("risk_score", 0.2)),
                    evidence=[str(e) for e in (resp.get("evidence") or [])],
                    reason=str(resp.get("reason") or "Backend verdict"),
                    fail_closed=False,
                    budget_used=budget_info,
                )
            except Exception as exc:
                return GuardianVerdict(
                    verdict="prompt",
                    risk_score=0.70,
                    evidence=[f"backend_error:{type(exc).__name__}"],
                    reason="Fail-closed: Guardian reviewer backend error.",
                    fail_closed=True,
                    budget_used=budget_info,
                )
        return GuardianVerdict(
            verdict="allow",
            risk_score=0.1,
            evidence=["low_risk"],
            reason="Low-risk action allowed.",
            fail_closed=False,
            budget_used=budget_info,
        )


_SCRUB_ENV_RE = re.compile(
    r"(?i)(?:API_KEY|SECRET|TOKEN|PASSWORD|PASSWD|PRIVATE_KEY|CREDENTIAL|AUTH_HEADER|ACCESS_KEY)"
)


def build_scrubbed_child_env(
    base_env: Dict[str, str],
    proxy_url: str,
    secret_keys: Optional[Sequence[str]] = None,
) -> Dict[str, str]:
    """Scrub secret keys from a child process environment and bind proxy variables."""
    strip = {str(k).upper() for k in (secret_keys or [])}
    out: Dict[str, str] = {}
    for k, v in base_env.items():
        ku = str(k).upper()
        if ku in strip or _SCRUB_ENV_RE.search(ku):
            continue
        out[str(k)] = str(v)
    out["HTTP_PROXY"] = proxy_url
    out["HTTPS_PROXY"] = proxy_url
    out["http_proxy"] = proxy_url
    out["https_proxy"] = proxy_url
    return out


__all__ = [
    "DEFAULT_RULES",
    "SUPPORTED_HOOK_CLIENTS",
    "SECURITY_RISK_LEVELS",
    "CONFIRMATION_POLICIES",
    "LIFECYCLE_EVENTS",
    "GuardianVerdict",
    "GuardianReviewer",
    "build_scrubbed_child_env",
    "default_rules_path",
    "load_rules",
    "init_rules_file",
    "evaluate_command",
    "analyze_command_risk",
    "inspect_source_rights",
    "audit_code_purity",
    "evaluate_hook_payload",
    "format_antigravity_protojson",
    "evaluate_lifecycle_event",
    "install_guard_hooks",
    "main",
]

if __name__ == "__main__":
    raise SystemExit(main())
