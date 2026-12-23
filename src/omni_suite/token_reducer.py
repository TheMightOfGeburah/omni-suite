"""Token reduction utilities: CLI log compression, delta/diff-aware CLI compression,
AST/structural code compression, terse prose, prompt bloat auditing, and unified
16-mode ``run_token_optimizer`` dispatcher.
"""

from __future__ import annotations

import ast
import difflib
import re
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from . import token_telemetry

_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07]*\x07|\x1b[@-Z\\-_]")
_IMPORTANT_LINE_RE = re.compile(
    r"(?i)\b(error|exception|traceback|failed|failure|fatal|panic|assert(?:ionerror)?|warn(?:ing)?|passed|skipped|summary|exit code)\b"
)
_ERROR_CRITICAL_RE = re.compile(
    r"(?i)\b(error|exception|traceback|failed|failure|fatal|panic|assert(?:ionerror)?)\b"
)
_TRACEBACK_START_RE = re.compile(r"(?i)^\s*traceback\s*\(most recent call last\)\s*:")
_NOISE_LINE_RE = re.compile(
    r"(?i)^\s*(downloading|fetching|unpacking|resolving deltas|receiving objects|compressing objects|"
    r"progress:|building wheel|copying\s+\S+\s*->|creating\s+build/|byte-compiling|\[\s*\d+%\s*\])\b"
)
_REPEAT_NORM_RE = re.compile(r"\b\d+(?:\.\d+)?\b")

_EXT_TO_LANG = {
    ".py": "python",
    ".pyi": "python",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".rs": "rust",
    ".go": "go",
}

_FILLER_PATTERNS: Tuple[Tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)\b(?:sure|certainly|absolutely|of course|happy to help)[,!.\s]+"), ""),
    (re.compile(r"(?i)\b(?:please note that|it is important to note that|in order to|as a matter of fact)\b"), "to"),
    (re.compile(r"(?i)\b(?:at this point in time|at the present time)\b"), "now"),
    (re.compile(r"(?i)\b(?:due to the fact that|owing to the fact that)\b"), "because"),
    (re.compile(r"(?i)\b(?:in the event that)\b"), "if"),
    (re.compile(r"(?i)\b(?:for the purpose of)\b"), "for"),
    (re.compile(r"(?i)\b(?:a large number of|a significant number of)\b"), "many"),
    (re.compile(r"(?i)\b(?:is able to|are able to)\b"), "can"),
    (re.compile(r"(?i)\b(?:utilize|utilizes|utilized|utilizing)\b"), "use"),
    (re.compile(r"(?i)\b(?:basically|essentially|actually|honestly|literally|simply put)\b[,]?\s*"), ""),
)

_ULTRA_STOPWORDS_RE = re.compile(r"(?i)\b(?:the|a|an|very|really|just|quite|rather|somewhat|that|which)\b\s+")
_FENCE_SPLIT_RE = re.compile(r"(```[\s\S]*?```|`[^`\n]+`)")

OPTIMIZER_MODES: Tuple[str, ...] = (
    "compress_cli_output",
    "compress_cli_delta",
    "compress_code_ast",
    "caveman_terse",
    "ponytail_audit",
    "exec_compressed",
    "context_guard_estimate",
    "telemetry_summary",
    "telemetry_reset",
    "profile_list",
    "profile_status",
    "profile_estimate",
    "profile_search",
    "profile_apply",
    "profile_probe",
    "cross_client_audit",
)


def estimate_tokens(text: str) -> int:
    """Fast deterministic token count approximation (~4 UTF-8 characters per token)."""
    if not text:
        return 0
    return max(1, (len(text) + 3) // 4)


def strip_ansi(text: str) -> str:
    """Strip ANSI escape codes and collapse carriage-return spinner overwrites."""
    if not text:
        return ""
    cleaned = _ANSI_RE.sub("", text)
    cleaned = cleaned.replace("\r\n", "\n")
    out_lines: List[str] = []
    for line in cleaned.split("\n"):
        if "\r" in line:
            parts = [p for p in line.split("\r") if p]
            out_lines.append(parts[-1] if parts else "")
        else:
            out_lines.append(line)
    return "\n".join(out_lines)


def _collapse_repeated_lines(lines: Sequence[str]) -> List[str]:
    collapsed: List[str] = []
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        stripped = line.rstrip()
        j = i + 1
        while j < n and lines[j].rstrip() == stripped:
            j += 1
        count = j - i
        if count >= 3:
            collapsed.append(stripped)
            collapsed.append(f"  ... [repeated {count - 1} more times]")
            i = j
            continue

        # Also collapse long stretches of noisy progress lines differing only in numbers
        if _NOISE_LINE_RE.match(stripped):
            norm = _REPEAT_NORM_RE.sub("#", stripped)
            k = i + 1
            while k < n and _REPEAT_NORM_RE.sub("#", lines[k].rstrip()) == norm:
                k += 1
            if k - i >= 3:
                collapsed.append(stripped)
                collapsed.append(f"  ... [{k - i - 2} similar progress lines omitted]")
                collapsed.append(lines[k - 1].rstrip())
                i = k
                continue

        collapsed.append(stripped)
        i += 1
    return collapsed


def compress_cli_output(
    text: str,
    max_lines: int = 120,
    *,
    raw_log_path: str = "",
    record: bool = True,
    caller: str = "omni_token_reducer",
    label: str = "",
    db_path: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Compress verbose CLI output while preserving errors, diagnostics, head, and tail."""
    raw = text or ""
    raw_lines = raw.splitlines()
    cleaned = strip_ansi(raw)
    lines = _collapse_repeated_lines(cleaned.splitlines())

    # Collapse consecutive blank lines
    dedup_blank: List[str] = []
    prev_blank = False
    for line in lines:
        is_blank = not line.strip()
        if is_blank and prev_blank:
            continue
        dedup_blank.append(line)
        prev_blank = is_blank
    lines = dedup_blank

    budget = max(8, int(max_lines))
    if len(lines) > budget:
        head_count = max(4, int(budget * 0.35))
        tail_count = max(4, int(budget * 0.40))
        mid_budget = max(0, budget - head_count - tail_count - 1)

        head = lines[:head_count]
        middle = lines[head_count : len(lines) - tail_count]
        tail = lines[len(lines) - tail_count :]

        important_mid: List[str] = []
        if mid_budget > 0:
            for item in middle:
                if _IMPORTANT_LINE_RE.search(item):
                    important_mid.append(item)
                    if len(important_mid) >= mid_budget:
                        break

        omitted = len(middle) - len(important_mid)
        marker = f"... [{omitted} lines omitted"
        if raw_log_path:
            marker += f"; full raw output saved at {raw_log_path}"
        marker += "] ..."

        result_lines = head + ([marker] if omitted > 0 else []) + important_mid + tail
    else:
        result_lines = lines

    compressed = "\n".join(result_lines)
    if raw.endswith("\n") and compressed and not compressed.endswith("\n"):
        compressed += "\n"

    raw_chars = len(raw)
    comp_chars = len(compressed)
    raw_tokens = estimate_tokens(raw)
    comp_tokens = estimate_tokens(compressed)
    saved_tokens = max(0, raw_tokens - comp_tokens)
    savings_pct = round((saved_tokens / raw_tokens) * 100.0, 2) if raw_tokens > 0 else 0.0

    if record and raw_tokens > 0:
        token_telemetry.record_savings(
            caller=caller,
            mode="compress_cli_output",
            raw_chars=raw_chars,
            compressed_chars=comp_chars,
            raw_tokens=raw_tokens,
            compressed_tokens=comp_tokens,
            label=label,
            raw_log_path=raw_log_path,
            db_path=db_path,
        )

    return {
        "ok": True,
        "compressed": compressed,
        "output": compressed,
        "raw_chars": raw_chars,
        "compressed_chars": comp_chars,
        "raw_tokens": raw_tokens,
        "compressed_tokens": comp_tokens,
        "saved_tokens": saved_tokens,
        "savings_pct": savings_pct,
        "lines_before": len(raw_lines),
        "lines_after": len(compressed.splitlines()),
        "raw_log_path": raw_log_path,
    }


def _extract_error_and_traceback_lines(lines: Sequence[str]) -> List[str]:
    """Extract critical error lines and full Python/CLI traceback blocks from output lines."""
    extracted: List[str] = []
    seen: set[str] = set()
    i = 0
    n = len(lines)

    def _add(ln: str) -> None:
        stripped = ln.rstrip()
        if stripped and stripped not in seen:
            seen.add(stripped)
            extracted.append(stripped)

    while i < n:
        line = lines[i].rstrip()
        if _TRACEBACK_START_RE.match(line):
            _add(line)
            i += 1
            while i < n:
                nxt = lines[i].rstrip()
                if not nxt.strip():
                    break
                _add(nxt)
                # Exception summary line is typically unindented right after indented frames
                if not nxt.startswith((" ", "\t")):
                    i += 1
                    break
                i += 1
            continue
        if _ERROR_CRITICAL_RE.search(line):
            _add(line)
        i += 1
    return extracted


def compress_cli_delta(
    current_text: str,
    previous_text: str,
    max_lines: int = 120,
    *,
    record: bool = True,
    caller: str = "omni_token_reducer",
    label: str = "",
    db_path: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Compress repeated CLI output relative to a previous run.

    - Identical runs collapse to a compact 1-line summary (plus up to 3 critical error lines if present).
    - Differing runs emit only changed/added lines while guaranteeing preservation of errors and tracebacks.
    """
    raw_cur = current_text or ""
    raw_prev = previous_text or ""
    cur_clean = strip_ansi(raw_cur)
    prev_clean = strip_ansi(raw_prev)
    cur_lines = cur_clean.splitlines()
    prev_lines = prev_clean.splitlines()

    budget = max(8, int(max_lines))
    preserved_errors = _extract_error_and_traceback_lines(cur_lines)

    identical = cur_clean == prev_clean
    unchanged_lines = 0
    added_lines = 0
    removed_lines = 0

    if identical:
        unchanged_lines = len(cur_lines)
        out_lines = [f"[delta: identical to previous run ({len(cur_lines)} lines unchanged)]"]
        if preserved_errors:
            out_lines.extend(preserved_errors[-3:])
    else:
        matcher = difflib.SequenceMatcher(None, prev_lines, cur_lines)
        diff_body: List[str] = []
        shown_raw_lines: set[str] = set()

        for tag, i1, i2, j1, j2 in matcher.get_opcodes():
            if tag == "equal":
                unchanged_lines += j2 - j1
            elif tag == "insert":
                added_lines += j2 - j1
                for ln in _collapse_repeated_lines(cur_lines[j1:j2]):
                    diff_body.append(f"+ {ln}")
                    shown_raw_lines.add(ln.rstrip())
            elif tag == "replace":
                removed_lines += i2 - i1
                added_lines += j2 - j1
                removed_slice = prev_lines[i1:i2]
                if len(removed_slice) <= 4:
                    for ln in removed_slice:
                        diff_body.append(f"- {ln.rstrip()}")
                else:
                    diff_body.append(f"- {removed_slice[0].rstrip()}")
                    diff_body.append(f"  ... [{len(removed_slice) - 1} replaced lines omitted]")
                for ln in _collapse_repeated_lines(cur_lines[j1:j2]):
                    diff_body.append(f"+ {ln}")
                    shown_raw_lines.add(ln.rstrip())
            elif tag == "delete":
                removed_lines += i2 - i1
                removed_slice = prev_lines[i1:i2]
                if len(removed_slice) <= 3:
                    for ln in removed_slice:
                        diff_body.append(f"- {ln.rstrip()}")
                else:
                    diff_body.append(f"  ... [{len(removed_slice)} lines removed]")

        header = f"[delta: +{added_lines} -{removed_lines} lines ({unchanged_lines} unchanged)]"
        missing_errors = [ln for ln in preserved_errors if ln not in shown_raw_lines]

        error_section: List[str] = []
        if missing_errors:
            error_cap = max(4, int(budget * 0.4))
            error_section = ["[preserved errors/tracebacks]"] + missing_errors[:error_cap]

        diff_budget = max(4, budget - 1 - len(error_section))
        if len(diff_body) > diff_budget:
            head_n = max(2, int(diff_budget * 0.45))
            tail_n = max(2, diff_budget - head_n - 1)
            omitted = len(diff_body) - head_n - tail_n
            # Keep any critical error lines from the omitted middle slice
            mid_errors = [
                ln for ln in diff_body[head_n : len(diff_body) - tail_n] if _ERROR_CRITICAL_RE.search(ln)
            ][: max(0, min(6, omitted))]
            marker = f"... [{max(0, omitted - len(mid_errors))} diff lines omitted] ..."
            trimmed_diff = diff_body[:head_n] + [marker] + mid_errors + diff_body[len(diff_body) - tail_n :]
        else:
            trimmed_diff = diff_body

        out_lines = [header] + trimmed_diff + error_section

    compressed = "\n".join(out_lines)
    if raw_cur.endswith("\n") and compressed and not compressed.endswith("\n"):
        compressed += "\n"

    raw_chars = len(raw_cur)
    comp_chars = len(compressed)
    raw_tokens = estimate_tokens(raw_cur)
    comp_tokens = estimate_tokens(compressed)
    saved_tokens = max(0, raw_tokens - comp_tokens)
    savings_pct = round((saved_tokens / raw_tokens) * 100.0, 2) if raw_tokens > 0 else 0.0

    if record and raw_tokens > 0:
        token_telemetry.record_savings(
            caller=caller,
            mode="compress_cli_delta",
            raw_chars=raw_chars,
            compressed_chars=comp_chars,
            raw_tokens=raw_tokens,
            compressed_tokens=comp_tokens,
            label=label,
            db_path=db_path,
        )

    return {
        "ok": True,
        "identical": identical,
        "compressed": compressed,
        "output": compressed,
        "raw_chars": raw_chars,
        "compressed_chars": comp_chars,
        "raw_tokens": raw_tokens,
        "compressed_tokens": comp_tokens,
        "saved_tokens": saved_tokens,
        "savings_pct": savings_pct,
        "lines_before": len(cur_lines),
        "lines_after": len(compressed.splitlines()),
        "unchanged_lines": unchanged_lines,
        "added_lines": added_lines,
        "removed_lines": removed_lines,
        "preserved_error_lines": len(preserved_errors),
    }


def _detect_language(code: str, language: str, file_path: Optional[str]) -> str:
    if language and language.lower() != "auto":
        return language.lower()
    if file_path:
        ext = Path(file_path).suffix.lower()
        if ext in _EXT_TO_LANG:
            return _EXT_TO_LANG[ext]
    sample = code[:1500]
    if re.search(r"(?m)^\s*(?:def |class |from \S+ import )", sample):
        return "python"
    if re.search(r"(?m)^\s*package\s+\w+", sample) and "func " in sample:
        return "go"
    if re.search(r"(?m)^\s*(?:pub\s+)?(?:fn|struct|enum|trait|impl)\s+", sample):
        return "rust"
    if re.search(r"(?m)^\s*(?:export\s+)?(?:interface|type|function|class)\s+", sample):
        return "typescript"
    return "generic"


def _format_py_func(
    node: Union[ast.FunctionDef, ast.AsyncFunctionDef],
    indent: str,
    include_docstrings: bool,
    max_docstring_chars: int,
) -> List[str]:
    lines: List[str] = []
    for dec in node.decorator_list:
        lines.append(f"{indent}@{ast.unparse(dec)}")
    prefix = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
    args_str = ast.unparse(node.args)
    ret_str = f" -> {ast.unparse(node.returns)}" if node.returns is not None else ""
    doc = ast.get_docstring(node) if include_docstrings else None
    if doc:
        first = " ".join(doc.strip().splitlines()[0].split())[:max_docstring_chars]
        lines.append(f"{indent}{prefix} {node.name}({args_str}){ret_str}:")
        lines.append(f'{indent}    """{first}"""')
        lines.append(f"{indent}    ...")
    else:
        lines.append(f"{indent}{prefix} {node.name}({args_str}){ret_str}: ...")
    return lines


def _compress_python_ast(code: str, include_docstrings: bool, max_docstring_chars: int) -> Optional[str]:
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return None

    out: List[str] = []
    mod_doc = ast.get_docstring(tree) if include_docstrings else None
    if mod_doc:
        first = " ".join(mod_doc.strip().splitlines()[0].split())[:max_docstring_chars]
        out.append(f'"""{first}"""')

    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            out.append(ast.unparse(node))
        elif isinstance(node, ast.Assign):
            targets = ", ".join(ast.unparse(t) for t in node.targets)
            val = ast.unparse(node.value)
            if len(val) > 80:
                val = val[:77] + "..."
            out.append(f"{targets} = {val}")
        elif isinstance(node, ast.AnnAssign):
            target = ast.unparse(node.target)
            ann = ast.unparse(node.annotation)
            if node.value is not None:
                val = ast.unparse(node.value)
                if len(val) > 60:
                    val = val[:57] + "..."
                out.append(f"{target}: {ann} = {val}")
            else:
                out.append(f"{target}: {ann}")
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out.extend(_format_py_func(node, "", include_docstrings, max_docstring_chars))
        elif isinstance(node, ast.ClassDef):
            for dec in node.decorator_list:
                out.append(f"@{ast.unparse(dec)}")
            bases = ", ".join(ast.unparse(b) for b in node.bases)
            header = f"class {node.name}({bases}):" if bases else f"class {node.name}:"
            out.append(header)
            cls_doc = ast.get_docstring(node) if include_docstrings else None
            if cls_doc:
                first = " ".join(cls_doc.strip().splitlines()[0].split())[:max_docstring_chars]
                out.append(f'    """{first}"""')
            member_count = 0
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    out.extend(_format_py_func(item, "    ", include_docstrings, max_docstring_chars))
                    member_count += 1
                elif isinstance(item, ast.AnnAssign):
                    out.append(f"    {ast.unparse(item.target)}: {ast.unparse(item.annotation)}")
                    member_count += 1
            if member_count == 0 and not cls_doc:
                out.append("    ...")
    return "\n".join(out) + ("\n" if out else "")


def _compress_structural_regex(code: str, lang: str) -> str:
    patterns = {
        "typescript": re.compile(
            r"^\s*(?:import\s+|export\s+|(?:async\s+)?function\s+|class\s+|interface\s+|type\s+\w+\s*=|enum\s+|"
            r"(?:public|private|protected|readonly|static)\s+\w+)"
        ),
        "javascript": re.compile(
            r"^\s*(?:import\s+|export\s+|(?:async\s+)?function\s+|class\s+|const\s+\w+\s*=\s*(?:async\s*)?\()"
        ),
        "rust": re.compile(
            r"^\s*(?:use\s+|mod\s+|(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?(?:fn|struct|enum|trait|impl|type|const|static)\s+)"
        ),
        "go": re.compile(r"^\s*(?:package\s+|import\s+|type\s+\w+\s+(?:struct|interface)|func\s+)"),
    }
    pat = patterns.get(lang)
    kept: List[str] = []
    for raw_line in code.splitlines():
        line = raw_line.rstrip()
        if not line.strip():
            continue
        if pat is not None:
            if pat.match(line):
                kept.append(line.rstrip("{").rstrip() + (" { ... }" if line.rstrip().endswith("{") else ""))
        else:
            # Generic fallback: keep non-indented definitions and short header lines
            if not raw_line.startswith((" ", "\t")) and len(line) <= 160:
                kept.append(line)
    if not kept:
        kept = [ln.rstrip() for ln in code.splitlines()[:40] if ln.strip()]
    return "\n".join(kept) + ("\n" if kept else "")


def compress_code_ast(
    code: str,
    language: str = "auto",
    file_path: Optional[str] = None,
    *,
    include_docstrings: bool = True,
    max_docstring_chars: int = 120,
    record: bool = True,
    caller: str = "omni_token_reducer",
    label: str = "",
    db_path: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Extract structural signatures from source code using Python AST or language-aware parsers."""
    src = code or ""
    if not src and file_path:
        p = Path(file_path)
        if p.is_file():
            src = p.read_text(encoding="utf-8", errors="replace")

    lang = _detect_language(src, language, file_path)
    compressed: Optional[str] = None
    if lang == "python":
        compressed = _compress_python_ast(src, include_docstrings, max_docstring_chars)
    if compressed is None:
        compressed = _compress_structural_regex(src, lang)

    raw_chars = len(src)
    comp_chars = len(compressed)
    raw_tokens = estimate_tokens(src)
    comp_tokens = estimate_tokens(compressed)
    saved_tokens = max(0, raw_tokens - comp_tokens)
    savings_pct = round((saved_tokens / raw_tokens) * 100.0, 2) if raw_tokens > 0 else 0.0

    if record and raw_tokens > 0:
        token_telemetry.record_savings(
            caller=caller,
            mode="compress_code_ast",
            raw_chars=raw_chars,
            compressed_chars=comp_chars,
            raw_tokens=raw_tokens,
            compressed_tokens=comp_tokens,
            label=label or (Path(file_path).name if file_path else lang),
            db_path=db_path,
        )

    return {
        "ok": True,
        "language": lang,
        "compressed": compressed,
        "output": compressed,
        "raw_chars": raw_chars,
        "compressed_chars": comp_chars,
        "raw_tokens": raw_tokens,
        "compressed_tokens": comp_tokens,
        "saved_tokens": saved_tokens,
        "savings_pct": savings_pct,
    }


def caveman_terse(
    text: str,
    level: str = "full",
    *,
    record: bool = True,
    caller: str = "omni_token_reducer",
    label: str = "",
    db_path: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Compress verbose prose into concise technical phrasing while preserving code spans verbatim."""
    raw = text or ""
    mode_level = (level or "full").lower()
    segments = _FENCE_SPLIT_RE.split(raw)
    out_segments: List[str] = []

    for idx, seg in enumerate(segments):
        # Odd indices are fenced or inline code blocks -> preserve verbatim
        if idx % 2 == 1:
            out_segments.append(seg)
            continue
        prose = seg
        for pattern, repl in _FILLER_PATTERNS:
            prose = pattern.sub(repl, prose)
        if mode_level == "ultra":
            prose = _ULTRA_STOPWORDS_RE.sub("", prose)
        prose = re.sub(r"[ \t]{2,}", " ", prose)
        prose = re.sub(r"\n{3,}", "\n\n", prose)
        prose = re.sub(r"\s+([,.;:!?])", r"\1", prose)
        out_segments.append(prose)

    compressed = "".join(out_segments).strip()
    raw_chars = len(raw)
    comp_chars = len(compressed)
    raw_tokens = estimate_tokens(raw)
    comp_tokens = estimate_tokens(compressed)
    saved_tokens = max(0, raw_tokens - comp_tokens)
    savings_pct = round((saved_tokens / raw_tokens) * 100.0, 2) if raw_tokens > 0 else 0.0

    if record and raw_tokens > 0:
        token_telemetry.record_savings(
            caller=caller,
            mode="caveman_terse",
            raw_chars=raw_chars,
            compressed_chars=comp_chars,
            raw_tokens=raw_tokens,
            compressed_tokens=comp_tokens,
            label=label or mode_level,
            db_path=db_path,
        )

    return {
        "ok": True,
        "level": mode_level,
        "compressed": compressed,
        "output": compressed,
        "raw_chars": raw_chars,
        "compressed_chars": comp_chars,
        "raw_tokens": raw_tokens,
        "compressed_tokens": comp_tokens,
        "saved_tokens": saved_tokens,
        "savings_pct": savings_pct,
    }


def ponytail_audit(text: str, *, record: bool = False) -> Dict[str, Any]:
    """Audit text or prompt payloads for token bloat and suggest targeted reductions."""
    raw = text or ""
    tokens = estimate_tokens(raw)
    lines = raw.splitlines()
    findings: List[Dict[str, Any]] = []
    score = 0

    if _ANSI_RE.search(raw):
        findings.append({"kind": "ansi_escapes", "severity": "medium", "advice": "Strip ANSI escape sequences."})
        score += 20

    blank_runs = len(re.findall(r"\n{3,}", raw))
    if blank_runs > 0:
        findings.append(
            {"kind": "excess_blank_lines", "count": blank_runs, "severity": "low", "advice": "Collapse blank line runs."}
        )
        score += min(15, blank_runs * 3)

    filler_hits = sum(len(pat.findall(raw)) for pat, _ in _FILLER_PATTERNS)
    if filler_hits >= 2:
        findings.append(
            {"kind": "filler_prose", "count": filler_hits, "severity": "medium", "advice": "Apply caveman_terse compression."}
        )
        score += min(25, filler_hits * 5)

    non_empty = [ln.strip() for ln in lines if ln.strip()]
    dup_lines = len(non_empty) - len(set(non_empty))
    if non_empty and dup_lines > max(5, int(len(non_empty) * 0.2)):
        findings.append(
            {
                "kind": "duplicate_lines",
                "count": dup_lines,
                "severity": "high",
                "advice": "Run compress_cli_output to collapse repeated lines.",
            }
        )
        score += 30

    code_blocks = re.findall(r"```[\s\S]*?```", raw)
    large_blocks = [b for b in code_blocks if len(b.splitlines()) > 60]
    if large_blocks:
        findings.append(
            {
                "kind": "large_code_blocks",
                "count": len(large_blocks),
                "severity": "medium",
                "advice": "Replace full code dumps with compress_code_ast skeletons.",
            }
        )
        score += min(25, len(large_blocks) * 10)

    bloat_score = min(100, score)
    return {
        "ok": True,
        "estimated_tokens": tokens,
        "chars": len(raw),
        "lines": len(lines),
        "bloat_score": bloat_score,
        "findings": findings,
        "recommended_modes": [
            m
            for m, cond in (
                ("compress_cli_output", any(f["kind"] in ("ansi_escapes", "duplicate_lines") for f in findings)),
                ("compress_code_ast", any(f["kind"] == "large_code_blocks" for f in findings)),
                ("caveman_terse", any(f["kind"] == "filler_prose" for f in findings)),
            )
            if cond
        ],
    }


def run_token_optimizer(
    harness: Any,
    mode: str,
    arguments: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Unified 16-mode token optimization and MCP profile control dispatcher."""
    args = dict(arguments or {})
    m = (mode or "").strip().lower()

    if m == "compress_cli_output":
        return compress_cli_output(
            str(args.get("text", "")),
            max_lines=int(args.get("max_lines", 120)),
            raw_log_path=str(args.get("raw_log_path", "")),
            record=bool(args.get("record", True)),
            caller=str(args.get("caller", "omni_token_optimizer")),
            label=str(args.get("label", "")),
            db_path=args.get("db_path"),
        )

    if m == "compress_cli_delta":
        return compress_cli_delta(
            str(args.get("current_text", args.get("text", ""))),
            str(args.get("previous_text", "")),
            max_lines=int(args.get("max_lines", 120)),
            record=bool(args.get("record", True)),
            caller=str(args.get("caller", "omni_token_optimizer")),
            label=str(args.get("label", "")),
            db_path=args.get("db_path"),
        )

    if m == "compress_code_ast":
        return compress_code_ast(
            str(args.get("code", "")),
            language=str(args.get("language", "auto")),
            file_path=args.get("file_path"),
            include_docstrings=bool(args.get("include_docstrings", True)),
            max_docstring_chars=int(args.get("max_docstring_chars", 120)),
            record=bool(args.get("record", True)),
            caller=str(args.get("caller", "omni_token_optimizer")),
            label=str(args.get("label", "")),
            db_path=args.get("db_path"),
        )

    if m == "caveman_terse":
        return caveman_terse(
            str(args.get("text", "")),
            level=str(args.get("level", "full")),
            record=bool(args.get("record", True)),
            caller=str(args.get("caller", "omni_token_optimizer")),
            label=str(args.get("label", "")),
            db_path=args.get("db_path"),
        )

    if m == "ponytail_audit":
        return ponytail_audit(str(args.get("text", "")))

    if m == "exec_compressed":
        command = str(args.get("command", "")).strip()
        if not command:
            return {"ok": False, "error": "exec_compressed requires 'command'"}
        max_lines = int(args.get("max_lines", 120))
        if harness is not None and hasattr(harness, "execute_command_sync"):
            return harness.execute_command_sync(
                command,
                cwd=args.get("cwd"),
                timeout=int(args.get("timeout", 60)),
                compress_output=True,
                max_lines=max_lines,
            )
        proc = subprocess.run(
            command,
            shell=True,  # nosec B602
            cwd=args.get("cwd"),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=int(args.get("timeout", 60)),
        )
        combined = (proc.stdout or "") + (("\n" + proc.stderr) if proc.stderr else "")
        raw_log = token_telemetry.save_raw_log(combined, label="exec_compressed")
        res = compress_cli_output(
            combined,
            max_lines=max_lines,
            raw_log_path=raw_log,
            caller="exec_compressed",
            label=command[:40],
            db_path=args.get("db_path"),
        )
        res["exit_code"] = proc.returncode
        return res

    if m == "context_guard_estimate":
        from .context_guard import OmniContextGuard

        guard = OmniContextGuard(
            max_tokens=int(args.get("max_tokens", 128_000)),
            safety_margin=float(args.get("safety_margin", 0.85)),
        )
        messages = args.get("messages") or []
        est = guard.estimate_messages(messages)
        if args.get("trim", False):
            trimmed, trim_stats = guard.trim_messages(messages, keep_recent=int(args.get("keep_recent", 4)))
            return {"ok": True, "estimate": est, "trimmed_messages": trimmed, "trim_stats": trim_stats}
        return {"ok": True, **est}

    if m == "telemetry_summary":
        return {
            "ok": True,
            **token_telemetry.get_summary(
                recent_limit=int(args.get("recent_limit", 20)),
                include_mcp_profile=bool(args.get("include_mcp_profile", True)),
                db_path=args.get("db_path"),
            ),
        }

    if m == "telemetry_reset":
        return token_telemetry.reset_telemetry(
            db_path=args.get("db_path"),
            clear_logs=bool(args.get("clear_logs", False)),
        )

    # MCP profile modes
    from . import mcp_profiles

    if m == "profile_list":
        return {"ok": True, **mcp_profiles.list_profiles(config_path=args.get("config_path"))}

    if m == "profile_status":
        return {"ok": True, **mcp_profiles.get_profile_status(config_path=args.get("config_path"))}

    if m == "profile_estimate":
        return {
            "ok": True,
            **mcp_profiles.estimate_profile(
                str(args.get("profile", "core-coding")),
                packs=args.get("packs"),
                compact_gateway=args.get("compact_gateway"),
                config_path=args.get("config_path"),
            ),
        }

    if m == "profile_search":
        return {
            "ok": True,
            **mcp_profiles.search_cached_tools(
                str(args.get("query", "")),
                limit=int(args.get("limit", 15)),
                cache_dir=args.get("cache_dir"),
            ),
        }

    if m == "profile_apply":
        return mcp_profiles.apply_profile(
            str(args.get("profile", "core-coding")),
            packs=args.get("packs"),
            compact_gateway=args.get("compact_gateway"),
            dry_run=bool(args.get("dry_run", False)),
            config_path=args.get("config_path"),
        )

    if m == "profile_probe":
        return mcp_profiles.probe_mcp_fleet(
            servers=args.get("servers"),
            enabled_only=bool(args.get("enabled_only", True)),
            timeout_s=float(args.get("timeout_s", 10.0)),
            config_path=args.get("config_path"),
        )

    if m == "cross_client_audit":
        return {"ok": True, **mcp_profiles.cross_client_mcp_audit(home_dir=args.get("home_dir"))}

    return {
        "ok": False,
        "error": f"Unknown mode '{mode}'. Supported modes: {', '.join(OPTIMIZER_MODES)}",
    }


__all__ = [
    "OPTIMIZER_MODES",
    "estimate_tokens",
    "strip_ansi",
    "compress_cli_output",
    "compress_cli_delta",
    "compress_code_ast",
    "caveman_terse",
    "ponytail_audit",
    "run_token_optimizer",
]
