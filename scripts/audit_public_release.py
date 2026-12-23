#!/usr/bin/env python3
"""Zero-tolerance public release privacy, secret, and portability auditor.

Scans every tracked/unignored file in the repository for:
- Personal OS usernames (auto-detected locally + optional --forbidden-term)
- Hardcoded OS home directory paths (Windows, macOS, Linux)
- Real email addresses (only @example.com and users.noreply.github.com allowed)
- Credential and API key formats (Google, OpenAI/Anthropic, GitHub, Slack, PEM)
- Forbidden artifact extensions (.env, *.sqlite3, *.db, *.log, *.key, *.pem, *.pfx)
- Oversized binary files (> 2 MB)

Exits 0 on clean pass, 1 if any finding is detected.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable

SKIP_DIR_NAMES = {
    ".git",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".hypothesis",
    ".venv",
    "venv",
    "node_modules",
    "dist",
    "build",
}

GENERIC_SYSTEM_USERS = {
    "",
    "root",
    "runner",
    "runneradmin",
    "ubuntu",
    "github",
    "codespace",
    "vscode",
    "docker",
    "user",
    "users",
    "admin",
    "administrator",
    "nobody",
    "ci",
    "test",
    "tester",
    "you",
    "yourname",
    "developer",
    "dev",
    "guest",
    "default",
    "system",
    "localservice",
    "networkservice",
    "omni",
}

ALLOWED_PLACEHOLDER_HOME_USERS = {
    "user",
    "you",
    "your-user",
    "your_user",
    "username",
    "yourname",
    "example",
    "runner",
}

FORBIDDEN_EXACT_NAMES = {
    ".env",
}

FORBIDDEN_SUFFIXES = {
    ".sqlite3",
    ".sqlite",
    ".db",
    ".log",
    ".key",
    ".pem",
    ".pfx",
    ".p12",
}

MAX_BINARY_BYTES = 2 * 1024 * 1024  # 2 MB

# Construct regexes dynamically so this auditor never contains literal secret prefixes
# or hardcoded OS home path strings in its own source code.
_WIN_USER_PATH_RE = re.compile(
    r"(?i)(?<![A-Za-z0-9_])[A-Z]:" + r"[\\/]" + "Us" + "ers" + r"[\\/][^\s\"'`<>|)}\]]+"
)
_MAC_USER_PATH_RE = re.compile(
    r"(?<![A-Za-z0-9_])/" + "Us" + "ers" + r"/([A-Za-z0-9._-]+)/"
)
_LINUX_USER_PATH_RE = re.compile(
    r"(?<![A-Za-z0-9_])/" + "ho" + "me" + r"/([A-Za-z0-9._-]+)/"
)

_EMAIL_RE = re.compile(
    r"(?<![A-Za-z0-9._%+-])([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})(?![A-Za-z0-9._%+-])"
)

_ALLOWED_EMAIL_DOMAINS = (
    "@example.com",
    "@example.org",
    "@example.net",
    "@users.noreply.github.com",
)

_SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "google_api_key",
        re.compile(r"\b" + "AI" + r"za[0-9A-Za-z_-]{20,}\b"),
    ),
    (
        "sk_secret_key",
        re.compile(r"(?<![A-Za-z0-9_-])" + "sk" + r"-[A-Za-z0-9_-]{20,}\b"),
    ),
    (
        "github_classic_token",
        re.compile(r"\b" + "gh" + r"[pousr]_[A-Za-z0-9_]{20,}\b"),
    ),
    (
        "github_fine_grained_pat",
        re.compile(r"\b" + "github" + r"_pat_[A-Za-z0-9_]{20,}\b"),
    ),
    (
        "slack_token",
        re.compile(r"\b" + "xox" + r"[baprs]-[A-Za-z0-9-]{10,}\b"),
    ),
    (
        "private_key_block",
        re.compile(r"-----" + r"BEGIN [A-Z ]*PRIVATE KEY" + r"-----"),
    ),
]


@dataclass
class Finding:
    rule: str
    path: str
    line: int
    detail: str


def _should_skip_dir(name: str) -> bool:
    if name in SKIP_DIR_NAMES:
        return True
    if name.endswith(".egg-info"):
        return True
    return False


def _iter_repo_files(root: Path) -> Iterable[Path]:
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if not _should_skip_dir(d))
        for filename in sorted(filenames):
            yield Path(dirpath) / filename


def _is_binary_bytes(data: bytes) -> bool:
    if not data:
        return False
    sample = data[:8192]
    return b"\x00" in sample


def _detect_local_usernames(extra_terms: Iterable[str] | None = None) -> list[str]:
    candidates: set[str] = set()
    try:
        candidates.add(getpass.getuser())
    except Exception:
        pass
    for env_key in ("USERNAME", "USER", "LOGNAME"):
        val = os.environ.get(env_key, "").strip()
        if val:
            candidates.add(val)
    try:
        home_name = Path.home().name.strip()
        if home_name:
            candidates.add(home_name)
    except Exception:
        pass

    env_extra = os.environ.get("OMNI_AUDIT_FORBIDDEN_TERMS", "")
    if env_extra:
        for item in env_extra.split(","):
            term = item.strip()
            if term:
                candidates.add(term)

    if extra_terms:
        for item in extra_terms:
            term = item.strip()
            if term:
                candidates.add(term)

    filtered: list[str] = []
    for cand in sorted(candidates):
        if len(cand) >= 3 and cand.lower() not in GENERIC_SYSTEM_USERS:
            filtered.append(cand)
    return filtered


def _redact_snippet(value: str) -> str:
    if len(value) <= 8:
        return "<redacted>"
    return f"{value[:4]}...({len(value)} chars)"


def audit_repository(
    root: Path,
    *,
    extra_forbidden_terms: Iterable[str] | None = None,
    include_local_user: bool = True,
) -> dict[str, object]:
    root = root.resolve()
    findings: list[Finding] = []
    files_scanned = 0

    forbidden_terms: list[str] = []
    if include_local_user:
        forbidden_terms = _detect_local_usernames(extra_forbidden_terms)
    elif extra_forbidden_terms:
        forbidden_terms = sorted(
            {t.strip() for t in extra_forbidden_terms if len(t.strip()) >= 3}
        )

    user_patterns = [
        re.compile(rf"(?i)\b{re.escape(term)}\b") for term in forbidden_terms
    ]

    for file_path in _iter_repo_files(root):
        files_scanned += 1
        rel_path = file_path.relative_to(root).as_posix()
        name_lower = file_path.name.lower()
        suffix_lower = file_path.suffix.lower()

        for pat in user_patterns:
            if pat.search(rel_path):
                findings.append(
                    Finding(
                        rule="personal_username",
                        path=rel_path,
                        line=0,
                        detail="File path contains forbidden personal username token",
                    )
                )
                break

        if name_lower in FORBIDDEN_EXACT_NAMES or (
            name_lower.startswith(".env.") and name_lower != ".env.example"
        ):
            findings.append(
                Finding(
                    rule="forbidden_file",
                    path=rel_path,
                    line=0,
                    detail=f"Forbidden environment file: {file_path.name}",
                )
            )
            continue

        if suffix_lower in FORBIDDEN_SUFFIXES:
            findings.append(
                Finding(
                    rule="forbidden_file",
                    path=rel_path,
                    line=0,
                    detail=f"Forbidden file extension: {suffix_lower}",
                )
            )
            continue

        try:
            size = file_path.stat().st_size
        except OSError as exc:
            findings.append(
                Finding(
                    rule="unreadable_file",
                    path=rel_path,
                    line=0,
                    detail=f"Unable to stat file: {exc}",
                )
            )
            continue

        try:
            raw = file_path.read_bytes()
        except OSError as exc:
            findings.append(
                Finding(
                    rule="unreadable_file",
                    path=rel_path,
                    line=0,
                    detail=f"Unable to read file: {exc}",
                )
            )
            continue

        if _is_binary_bytes(raw):
            if size > MAX_BINARY_BYTES:
                findings.append(
                    Finding(
                        rule="oversized_binary",
                        path=rel_path,
                        line=0,
                        detail=f"Binary exceeds 2 MB limit ({size} bytes)",
                    )
                )
            continue

        if size > MAX_BINARY_BYTES:
            findings.append(
                Finding(
                    rule="oversized_file",
                    path=rel_path,
                    line=0,
                    detail=f"File exceeds 2 MB limit ({size} bytes)",
                )
            )

        text = raw.decode("utf-8", errors="replace")
        for line_no, line in enumerate(text.splitlines(), start=1):
            for pat in user_patterns:
                if pat.search(line):
                    findings.append(
                        Finding(
                            rule="personal_username",
                            path=rel_path,
                            line=line_no,
                            detail="Matched forbidden personal username token",
                        )
                    )
                    break

            if _WIN_USER_PATH_RE.search(line):
                findings.append(
                    Finding(
                        rule="hardcoded_os_path",
                        path=rel_path,
                        line=line_no,
                        detail="Hardcoded Windows user profile path detected",
                    )
                )

            for m in _MAC_USER_PATH_RE.finditer(line):
                user_seg = m.group(1).lower()
                if user_seg not in ALLOWED_PLACEHOLDER_HOME_USERS:
                    findings.append(
                        Finding(
                            rule="hardcoded_os_path",
                            path=rel_path,
                            line=line_no,
                            detail="Hardcoded macOS user home path detected",
                        )
                    )

            for m in _LINUX_USER_PATH_RE.finditer(line):
                user_seg = m.group(1).lower()
                if user_seg not in ALLOWED_PLACEHOLDER_HOME_USERS:
                    findings.append(
                        Finding(
                            rule="hardcoded_os_path",
                            path=rel_path,
                            line=line_no,
                            detail="Hardcoded Linux user home path detected",
                        )
                    )

            for m in _EMAIL_RE.finditer(line):
                addr = m.group(1).lower()
                if not addr.endswith(_ALLOWED_EMAIL_DOMAINS):
                    findings.append(
                        Finding(
                            rule="real_email_address",
                            path=rel_path,
                            line=line_no,
                            detail=f"Non-example email domain detected ({_redact_snippet(addr)})",
                        )
                    )

            for rule_name, pat in _SECRET_PATTERNS:
                m = pat.search(line)
                if m:
                    findings.append(
                        Finding(
                            rule=f"secret_{rule_name}",
                            path=rel_path,
                            line=line_no,
                            detail=f"Potential credential matched rule {rule_name} ({_redact_snippet(m.group(0))})",
                        )
                    )

    return {
        "status": "PASS" if not findings else "FAIL",
        "root": str(root),
        "files_scanned": files_scanned,
        "finding_count": len(findings),
        "findings": [asdict(f) for f in findings],
    }


def main(argv: list[str] | None = None) -> int:
    for _stream in (sys.stdout, sys.stderr):
        if hasattr(_stream, "reconfigure"):
            try:
                _stream.reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError, AttributeError):
                pass
    parser = argparse.ArgumentParser(
        description="Audit repository for PII, secrets, hardcoded paths, and forbidden files."
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="Repository root directory to audit (default: repo root).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Emit machine-readable JSON output.",
    )
    parser.add_argument(
        "--forbidden-term",
        action="append",
        default=[],
        help="Additional case-insensitive word-bounded term to forbid (repeatable).",
    )
    args = parser.parse_args(argv)

    result = audit_repository(args.root, extra_forbidden_terms=args.forbidden_term)

    if args.as_json:
        print(json.dumps(result, indent=2))
    else:
        print(
            f"[audit_public_release] {result['status']}: "
            f"scanned {result['files_scanned']} files, "
            f"{result['finding_count']} findings."
        )
        for item in result["findings"]:
            loc = f"{item['path']}:{item['line']}" if item["line"] else item["path"]
            print(f"  - [{item['rule']}] {loc}: {item['detail']}")

    return 0 if result["finding_count"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
