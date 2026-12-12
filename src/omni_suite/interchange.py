"""Compact LLM-native structured interchange and AST symbol-map utilities (``omni_suite.interchange``).

Provides zero-dependency pure Python >=3.10 standard library encoders, decoders,
and renderers for compact agent-to-agent and tool interchange formats:

- ``INTERCHANGE_FORMATS``: ``("json", "yaml", "markdown", "toon", "symbols")``.
- ``encode_toon`` & ``decode_toon``: Token-Oriented Object Notation (TOON) supporting
  tabular uniform lists of dicts (``items[N]{col1,col2}:`` with comma/quote escaping),
  nested dicts, lists, and typed scalars (``null``, ``true``, ``false``, int, float, str).
- ``format_symbol_map`` & ``parse_symbol_map``: canonical ``path :: symbol :: Lstart-Lend``
  (plus optional ``:: note``) coordinate maps.
- ``extract_python_symbol_map``: stdlib ``ast.parse`` extractor for top-level functions,
  classes, and class methods with exact 1-based line ranges.
- ``render_yaml_compact``, ``render_markdown_table``, and ``render_interchange``.
"""

from __future__ import annotations

import ast
import json
import math
import re
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple, Union

INTERCHANGE_FORMATS: Tuple[str, ...] = ("json", "yaml", "markdown", "toon", "symbols")

_SCALAR_TYPES = (type(None), bool, int, float, str)
_INT_RE = re.compile(r"^-?(?:0|[1-9][0-9]*)$")
_FLOAT_RE = re.compile(r"^-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?$")
_TOON_ARRAY_HEADER_RE = re.compile(
    r"^(?P<key>(?:\"(?:\\.|[^\"\\])*\"|[^\[\{:\r\n]+)?)\[(?P<count>\d+)\](?:\{(?P<cols>[^\}\r\n]+)\})?:(?P<rest>.*)$"
)
_SYMBOL_RANGE_RE = re.compile(r"^L(\d+)(?:-L?(\d+))?$")
_YAML_RESERVED = frozenset(
    {"null", "true", "false", "yes", "no", "on", "off", "~", "y", "n", ".nan", ".inf", "-.inf"}
)


def _is_scalar(value: Any) -> bool:
    return isinstance(value, _SCALAR_TYPES)


def _is_uniform_dict_list(value: Any) -> bool:
    if not isinstance(value, (list, tuple)) or not value:
        return False
    first = value[0]
    if not isinstance(first, Mapping) or not first:
        return False
    cols = tuple(str(k) for k in first.keys())
    col_set = set(cols)
    for row in value:
        if not isinstance(row, Mapping):
            return False
        if len(row) != len(cols) or set(str(k) for k in row.keys()) != col_set:
            return False
        if not all(_is_scalar(v) for v in row.values()):
            return False
    return True


def _is_scalar_list(value: Any) -> bool:
    return isinstance(value, (list, tuple)) and all(_is_scalar(v) for v in value)


def _needs_toon_quotes(text: str, *, for_key: bool = False) -> bool:
    if text == "":
        return True
    if text[0].isspace() or text[-1].isspace():
        return True
    lowered = text.lower()
    if not for_key and (
        lowered in ("null", "true", "false")
        or bool(_INT_RE.match(text))
        or bool(_FLOAT_RE.match(text))
    ):
        return True
    special = set(',:\n\r\t"\\[]{}') if for_key else set(',:\n\r\t"\\')
    if any(ch in special for ch in text):
        return True
    if text.startswith(("- ", "[", "{", "#")):
        return True
    return False


def _toon_quote(text: str) -> str:
    return json.dumps(text, ensure_ascii=False)


def _encode_toon_scalar(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return "null"
        return repr(value)
    text = str(value)
    if _needs_toon_quotes(text, for_key=False):
        return _toon_quote(text)
    return text


def _encode_toon_key(key: Any) -> str:
    text = str(key)
    if _needs_toon_quotes(text, for_key=True):
        return _toon_quote(text)
    return text


def _decode_toon_scalar(token: str) -> Any:
    raw = token.strip()
    if not raw:
        return ""
    if raw[0] == '"' and len(raw) >= 2 and raw[-1] == '"':
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return raw[1:-1]
    if raw == "null":
        return None
    if raw == "true":
        return True
    if raw == "false":
        return False
    if _INT_RE.match(raw):
        return int(raw)
    if _FLOAT_RE.match(raw):
        return float(raw)
    return raw


def _decode_toon_key(raw: str) -> str:
    s = raw.strip()
    if len(s) >= 2 and s[0] == '"' and s[-1] == '"':
        try:
            decoded = json.loads(s)
            if isinstance(decoded, str):
                return decoded
        except json.JSONDecodeError:
            pass
    return s


def _split_toon_csv(line: str) -> List[str]:
    """Split a comma-separated TOON row while respecting double-quoted escapes."""
    fields: List[str] = []
    buf: List[str] = []
    in_quotes = False
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        if in_quotes:
            if ch == "\\" and i + 1 < n:
                buf.append(ch)
                buf.append(line[i + 1])
                i += 2
                continue
            if ch == '"':
                in_quotes = False
                buf.append(ch)
                i += 1
                continue
            buf.append(ch)
            i += 1
            continue
        if ch == '"':
            in_quotes = True
            buf.append(ch)
            i += 1
            continue
        if ch == ",":
            fields.append("".join(buf).strip())
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    fields.append("".join(buf).strip())
    return fields


def _find_unquoted_colon(line: str) -> int:
    in_quotes = False
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        if in_quotes:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == '"':
                in_quotes = False
            i += 1
            continue
        if ch == '"':
            in_quotes = True
            i += 1
            continue
        if ch == ":":
            return i
        i += 1
    return -1


def _encode_toon_lines(value: Any, indent: int = 0) -> List[str]:
    pad = " " * indent
    if _is_scalar(value):
        return [f"{pad}{_encode_toon_scalar(value)}"]

    if isinstance(value, Mapping):
        if not value:
            return [f"{pad}{{}}"]
        lines: List[str] = []
        for k, v in value.items():
            ek = _encode_toon_key(k)
            if _is_scalar(v):
                lines.append(f"{pad}{ek}: {_encode_toon_scalar(v)}")
            elif isinstance(v, Mapping):
                if not v:
                    lines.append(f"{pad}{ek}: {{}}")
                else:
                    lines.append(f"{pad}{ek}:")
                    lines.extend(_encode_toon_lines(v, indent + 2))
            elif isinstance(v, (list, tuple)):
                if len(v) == 0:
                    lines.append(f"{pad}{ek}[0]:")
                elif _is_uniform_dict_list(v):
                    cols = [str(c) for c in v[0].keys()]
                    col_header = ",".join(_encode_toon_key(c) for c in cols)
                    lines.append(f"{pad}{ek}[{len(v)}]{{{col_header}}}:")
                    row_pad = " " * (indent + 2)
                    for row in v:
                        encoded_row = ",".join(_encode_toon_scalar(row[c]) for c in cols)
                        lines.append(f"{row_pad}{encoded_row}")
                elif _is_scalar_list(v):
                    joined = ",".join(_encode_toon_scalar(item) for item in v)
                    lines.append(f"{pad}{ek}[{len(v)}]: {joined}")
                else:
                    lines.append(f"{pad}{ek}[{len(v)}]:")
                    lines.extend(_encode_toon_list_items(v, indent + 2))
            else:
                lines.append(f"{pad}{ek}: {_encode_toon_scalar(str(v))}")
        return lines

    if isinstance(value, (list, tuple)):
        if len(value) == 0:
            return [f"{pad}[0]:"]
        if _is_uniform_dict_list(value):
            cols = [str(c) for c in value[0].keys()]
            col_header = ",".join(_encode_toon_key(c) for c in cols)
            lines = [f"{pad}[{len(value)}]{{{col_header}}}:"]
            row_pad = " " * (indent + 2)
            for row in value:
                encoded_row = ",".join(_encode_toon_scalar(row[c]) for c in cols)
                lines.append(f"{row_pad}{encoded_row}")
            return lines
        if _is_scalar_list(value):
            joined = ",".join(_encode_toon_scalar(item) for item in value)
            return [f"{pad}[{len(value)}]: {joined}"]
        lines = [f"{pad}[{len(value)}]:"]
        lines.extend(_encode_toon_list_items(value, indent + 2))
        return lines

    return [f"{pad}{_encode_toon_scalar(str(value))}"]


def _encode_toon_list_items(items: Sequence[Any], indent: int) -> List[str]:
    pad = " " * indent
    lines: List[str] = []
    for item in items:
        if _is_scalar(item):
            lines.append(f"{pad}- {_encode_toon_scalar(item)}")
        elif isinstance(item, Mapping):
            if not item:
                lines.append(f"{pad}- {{}}")
            else:
                sub_lines = _encode_toon_lines(item, indent + 2)
                first_body = sub_lines[0][indent + 2 :]
                lines.append(f"{pad}- {first_body}")
                lines.extend(sub_lines[1:])
        elif isinstance(item, (list, tuple)):
            sub_lines = _encode_toon_lines(item, indent + 2)
            first_body = sub_lines[0][indent + 2 :]
            lines.append(f"{pad}- {first_body}")
            lines.extend(sub_lines[1:])
        else:
            lines.append(f"{pad}- {_encode_toon_scalar(str(item))}")
    return lines


def encode_toon(data: Any) -> str:
    """Encode a Python object into compact Token-Oriented Object Notation (TOON)."""
    return "\n".join(_encode_toon_lines(data, indent=0))


def _prepare_toon_lines(text: str) -> List[Tuple[int, str]]:
    prepared: List[Tuple[int, str]] = []
    for raw_line in text.splitlines():
        if not raw_line.strip():
            continue
        stripped = raw_line.lstrip(" ")
        indent = len(raw_line) - len(stripped)
        prepared.append((indent, stripped))
    return prepared


def _parse_toon_array_header(
    line: str,
    lines: List[Tuple[int, str]],
    idx: int,
    base_indent: int,
) -> Tuple[Optional[str], Any, int]:
    match = _TOON_ARRAY_HEADER_RE.match(line)
    if not match:
        raise ValueError(f"Invalid TOON array header: {line!r}")

    raw_key = (match.group("key") or "").strip()
    key = _decode_toon_key(raw_key) if raw_key else None
    count = int(match.group("count"))
    cols_raw = match.group("cols")
    rest = (match.group("rest") or "").strip()

    if cols_raw is not None:
        cols = [_decode_toon_key(c) for c in _split_toon_csv(cols_raw)]
        rows: List[Dict[str, Any]] = []
        cursor = idx + 1
        while cursor < len(lines) and lines[cursor][0] > base_indent:
            _row_indent, row_text = lines[cursor]
            cells = [_decode_toon_scalar(c) for c in _split_toon_csv(row_text)]
            row_dict: Dict[str, Any] = {}
            for col_idx, col_name in enumerate(cols):
                row_dict[col_name] = cells[col_idx] if col_idx < len(cells) else None
            rows.append(row_dict)
            cursor += 1
        return key, rows, cursor

    if count == 0 and not rest:
        cursor = idx + 1
        if cursor < len(lines) and lines[cursor][0] > base_indent:
            # Consume unexpected indented children cleanly if present
            _child, cursor = _parse_toon_block(lines, cursor, lines[cursor][0])
        return key, [], cursor

    if rest:
        items = [_decode_toon_scalar(tok) for tok in _split_toon_csv(rest)]
        return key, items, idx + 1

    cursor = idx + 1
    if cursor < len(lines) and lines[cursor][0] > base_indent:
        child_indent = lines[cursor][0]
        arr, cursor = _parse_toon_list(lines, cursor, child_indent)
        return key, arr, cursor
    return key, [], cursor


def _parse_toon_list(
    lines: List[Tuple[int, str]],
    start_idx: int,
    base_indent: int,
) -> Tuple[List[Any], int]:
    result: List[Any] = []
    idx = start_idx
    while idx < len(lines):
        indent, content = lines[idx]
        if indent < base_indent:
            break
        if indent > base_indent:
            break
        if not (content == "-" or content.startswith("- ")):
            break
        body = content[2:].strip() if content.startswith("- ") else ""
        if not body:
            if idx + 1 < len(lines) and lines[idx + 1][0] > base_indent:
                child, idx = _parse_toon_block(lines, idx + 1, lines[idx + 1][0])
                result.append(child)
            else:
                result.append(None)
                idx += 1
            continue

        if body == "{}":
            result.append({})
            idx += 1
            continue

        # Nested array header directly on the `- ` line (e.g. `- [2]{a,b}:` or `- [2]: x,y`)
        arr_match = _TOON_ARRAY_HEADER_RE.match(body)
        if arr_match and not (arr_match.group("key") or "").strip():
            _k, val, idx = _parse_toon_array_header(body, lines, idx, base_indent)
            result.append(val)
            continue

        # Object item starting on `- key: value` (possibly with sibling keys indented at base_indent + 2)
        colon_pos = _find_unquoted_colon(body)
        if colon_pos != -1:
            synthetic: List[Tuple[int, str]] = [(base_indent + 2, body)]
            cursor = idx + 1
            while cursor < len(lines) and lines[cursor][0] > base_indent:
                synthetic.append(lines[cursor])
                cursor += 1
            obj, _consumed = _parse_toon_dict(synthetic, 0, base_indent + 2)
            result.append(obj)
            idx = cursor
            continue

        result.append(_decode_toon_scalar(body))
        idx += 1

    return result, idx


def _parse_toon_dict(
    lines: List[Tuple[int, str]],
    start_idx: int,
    base_indent: int,
) -> Tuple[Dict[str, Any], int]:
    obj: Dict[str, Any] = {}
    idx = start_idx
    while idx < len(lines):
        indent, content = lines[idx]
        if indent < base_indent:
            break
        if indent > base_indent:
            break
        if content.startswith("- ") or content == "-":
            break

        arr_match = _TOON_ARRAY_HEADER_RE.match(content)
        if arr_match and (arr_match.group("key") or "").strip():
            key, val, idx = _parse_toon_array_header(content, lines, idx, base_indent)
            if key is not None:
                obj[key] = val
            continue

        colon_pos = _find_unquoted_colon(content)
        if colon_pos == -1:
            break

        raw_key = content[:colon_pos].strip()
        key = _decode_toon_key(raw_key)
        rest = content[colon_pos + 1 :].strip()

        if rest == "{}":
            obj[key] = {}
            idx += 1
        elif rest == "[]":
            obj[key] = []
            idx += 1
        elif rest:
            obj[key] = _decode_toon_scalar(rest)
            idx += 1
        else:
            if idx + 1 < len(lines) and lines[idx + 1][0] > base_indent:
                child_val, idx = _parse_toon_block(lines, idx + 1, lines[idx + 1][0])
                obj[key] = child_val
            else:
                obj[key] = None
                idx += 1

    return obj, idx


def _parse_toon_block(
    lines: List[Tuple[int, str]],
    start_idx: int,
    base_indent: int,
) -> Tuple[Any, int]:
    if start_idx >= len(lines):
        return None, start_idx
    _indent, content = lines[start_idx]

    if content == "{}":
        return {}, start_idx + 1
    if content == "[]":
        return [], start_idx + 1
    if content == "-" or content.startswith("- "):
        return _parse_toon_list(lines, start_idx, base_indent)

    arr_match = _TOON_ARRAY_HEADER_RE.match(content)
    if arr_match and not (arr_match.group("key") or "").strip():
        _k, val, next_idx = _parse_toon_array_header(content, lines, start_idx, base_indent)
        return val, next_idx

    if (arr_match and (arr_match.group("key") or "").strip()) or _find_unquoted_colon(content) != -1:
        return _parse_toon_dict(lines, start_idx, base_indent)

    return _decode_toon_scalar(content), start_idx + 1


def decode_toon(text: str) -> Any:
    """Decode a Token-Oriented Object Notation (TOON) string back into Python objects."""
    if not isinstance(text, str):
        raise TypeError(f"decode_toon expects str, got {type(text).__name__}")
    lines = _prepare_toon_lines(text)
    if not lines:
        return None
    value, _idx = _parse_toon_block(lines, 0, lines[0][0])
    return value


def format_symbol_map(entries: Sequence[Mapping[str, Any]]) -> str:
    """Render canonical ``path :: symbol :: Lstart-Lend`` (plus optional ``:: note``) lines."""
    out_lines: List[str] = []
    for entry in entries:
        if not isinstance(entry, Mapping):
            continue
        raw_path = entry.get("path") or entry.get("file") or entry.get("file_path") or "<unknown>"
        path_str = str(raw_path).replace("\\", "/").strip() or "<unknown>"
        symbol = str(entry.get("symbol") or entry.get("name") or entry.get("qualname") or "<module>").strip()
        start_raw = entry.get("start_line", entry.get("start", entry.get("lineno", entry.get("line_start", 1))))
        start_line = max(1, int(start_raw)) if start_raw is not None else 1
        end_raw = entry.get("end_line", entry.get("end", entry.get("end_lineno", entry.get("line_end", start_line))))
        end_line = max(start_line, int(end_raw)) if end_raw is not None else start_line
        line = f"{path_str} :: {symbol} :: L{start_line}-L{end_line}"
        note = str(entry.get("note") or "").strip()
        if note:
            line = f"{line} :: {note}"
        out_lines.append(line)
    return "\n".join(out_lines)


def parse_symbol_map(text: str) -> List[Dict[str, Any]]:
    """Parse canonical ``path :: symbol :: Lstart-Lend [:: note]`` coordinate lines."""
    entries: List[Dict[str, Any]] = []
    for raw_line in str(text or "").splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        parts = [p.strip() for p in stripped.split(" :: ", 3)]
        if len(parts) < 3:
            continue
        path_str, symbol, range_tok = parts[0], parts[1], parts[2]
        note = parts[3] if len(parts) >= 4 else ""
        m = _SYMBOL_RANGE_RE.match(range_tok)
        if not m:
            continue
        start_line = int(m.group(1))
        end_line = int(m.group(2)) if m.group(2) is not None else start_line
        entry: Dict[str, Any] = {
            "path": path_str,
            "symbol": symbol,
            "start_line": start_line,
            "end_line": end_line,
            "range": f"L{start_line}-L{end_line}",
            "note": note,
        }
        entries.append(entry)
    return entries


def extract_python_symbol_map(
    file_path: Union[str, Path],
    *,
    rel_to: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Extract top-level functions, classes, and class methods via stdlib ``ast.parse``."""
    raw_path = Path(file_path).expanduser()
    resolved = raw_path.resolve()
    if not resolved.is_file():
        raise FileNotFoundError(f"Python file not found: {file_path}")

    if rel_to is not None:
        base = Path(rel_to).expanduser().resolve()
        try:
            display_path = resolved.relative_to(base).as_posix()
        except ValueError:
            display_path = raw_path.as_posix()
    else:
        display_path = raw_path.as_posix()

    source = resolved.read_text(encoding="utf-8", errors="replace")
    tree = ast.parse(source, filename=display_path)

    symbols: List[Dict[str, Any]] = []

    def _collect_class_members(class_node: ast.ClassDef, prefix: str) -> None:
        for child in class_node.body:
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                start = int(getattr(child, "lineno", 1))
                end = int(getattr(child, "end_lineno", start) or start)
                kind = "async_method" if isinstance(child, ast.AsyncFunctionDef) else "method"
                symbols.append(
                    {
                        "path": display_path,
                        "symbol": f"{prefix}.{child.name}",
                        "kind": kind,
                        "start_line": start,
                        "end_line": max(start, end),
                        "range": f"L{start}-L{max(start, end)}",
                        "note": "",
                    }
                )
            elif isinstance(child, ast.ClassDef):
                start = int(getattr(child, "lineno", 1))
                end = int(getattr(child, "end_lineno", start) or start)
                nested_name = f"{prefix}.{child.name}"
                symbols.append(
                    {
                        "path": display_path,
                        "symbol": nested_name,
                        "kind": "class",
                        "start_line": start,
                        "end_line": max(start, end),
                        "range": f"L{start}-L{max(start, end)}",
                        "note": "",
                    }
                )
                _collect_class_members(child, nested_name)

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            start = int(getattr(node, "lineno", 1))
            end = int(getattr(node, "end_lineno", start) or start)
            kind = "async_function" if isinstance(node, ast.AsyncFunctionDef) else "function"
            symbols.append(
                {
                    "path": display_path,
                    "symbol": node.name,
                    "kind": kind,
                    "start_line": start,
                    "end_line": max(start, end),
                    "range": f"L{start}-L{max(start, end)}",
                    "note": "",
                }
            )
        elif isinstance(node, ast.ClassDef):
            start = int(getattr(node, "lineno", 1))
            end = int(getattr(node, "end_lineno", start) or start)
            symbols.append(
                {
                    "path": display_path,
                    "symbol": node.name,
                    "kind": "class",
                    "start_line": start,
                    "end_line": max(start, end),
                    "range": f"L{start}-L{max(start, end)}",
                    "note": "",
                }
            )
            _collect_class_members(node, node.name)

    formatted = format_symbol_map(symbols)
    lines = formatted.splitlines() if formatted else []
    return {
        "ok": True,
        "path": display_path,
        "count": len(symbols),
        "symbols": symbols,
        "lines": lines,
        "symbol_map": formatted,
    }


def _format_yaml_scalar(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return "null"
        return repr(value)
    text = str(value)
    if text == "":
        return '""'
    if (
        text[0].isspace()
        or text[-1].isspace()
        or text.lower() in _YAML_RESERVED
        or bool(_INT_RE.match(text))
        or bool(_FLOAT_RE.match(text))
        or any(ch in text for ch in (":", "#", "\n", "\r", "\t", '"', "'", "{", "}", "[", "]", ","))
        or text.startswith(("-", "?", "!", "&", "*", "%", "@", "`", "|", ">"))
    ):
        return json.dumps(text, ensure_ascii=False)
    return text


def _render_yaml_lines(data: Any, indent: int = 0) -> List[str]:
    pad = " " * indent
    if _is_scalar(data):
        return [f"{pad}{_format_yaml_scalar(data)}"]
    if isinstance(data, Mapping):
        if not data:
            return [f"{pad}{{}}"]
        lines: List[str] = []
        for k, v in data.items():
            key_str = _format_yaml_scalar(str(k))
            if _is_scalar(v):
                lines.append(f"{pad}{key_str}: {_format_yaml_scalar(v)}")
            elif isinstance(v, Mapping) and not v:
                lines.append(f"{pad}{key_str}: {{}}")
            elif isinstance(v, (list, tuple)) and not v:
                lines.append(f"{pad}{key_str}: []")
            else:
                lines.append(f"{pad}{key_str}:")
                lines.extend(_render_yaml_lines(v, indent + 2))
        return lines
    if isinstance(data, (list, tuple)):
        if not data:
            return [f"{pad}[]"]
        lines = []
        for item in data:
            if _is_scalar(item):
                lines.append(f"{pad}- {_format_yaml_scalar(item)}")
            elif isinstance(item, Mapping) and not item:
                lines.append(f"{pad}- {{}}")
            elif isinstance(item, (list, tuple)) and not item:
                lines.append(f"{pad}- []")
            else:
                sub = _render_yaml_lines(item, indent + 2)
                lines.append(f"{pad}- {sub[0][indent + 2 :]}")
                lines.extend(sub[1:])
        return lines
    return [f"{pad}{_format_yaml_scalar(str(data))}"]


def render_yaml_compact(data: Any) -> str:
    """Render Python data into compact, readable YAML using stdlib only."""
    return "\n".join(_render_yaml_lines(data, indent=0))


def _escape_md_cell(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, (dict, list, tuple)):
        text = json.dumps(value, ensure_ascii=False)
    else:
        text = str(value)
    return text.replace("|", "\\|").replace("\r\n", " ").replace("\n", " ").replace("\r", " ")


def render_markdown_table(rows: Sequence[Mapping[str, Any]]) -> str:
    """Render a sequence of mappings as a GitHub Flavored Markdown table."""
    dict_rows = [r for r in rows if isinstance(r, Mapping)]
    if not dict_rows:
        return ""
    columns: List[str] = []
    seen: set[str] = set()
    for row in dict_rows:
        for k in row.keys():
            ks = str(k)
            if ks not in seen:
                seen.add(ks)
                columns.append(ks)
    if not columns:
        return ""
    header = "| " + " | ".join(_escape_md_cell(c) for c in columns) + " |"
    sep = "| " + " | ".join("---" for _ in columns) + " |"
    body = [
        "| " + " | ".join(_escape_md_cell(row.get(c)) for c in columns) + " |"
        for row in dict_rows
    ]
    return "\n".join([header, sep, *body])


def _render_markdown_interchange(data: Any) -> str:
    if isinstance(data, (list, tuple)) and data and all(isinstance(r, Mapping) for r in data):
        return render_markdown_table(data)
    if isinstance(data, Mapping):
        if not data:
            return "| Key | Value |\n| --- | --- |"
        scalar_rows: List[Dict[str, Any]] = []
        sections: List[str] = []
        for k, v in data.items():
            if isinstance(v, (list, tuple)) and v and all(isinstance(r, Mapping) for r in v):
                sections.append(f"### {k}\n\n{render_markdown_table(v)}")
            elif isinstance(v, Mapping) and v and all(isinstance(sub_v, Mapping) for sub_v in v.values()):
                rows = [{"key": sk, **dict(sv)} for sk, sv in v.items()]
                sections.append(f"### {k}\n\n{render_markdown_table(rows)}")
            else:
                scalar_rows.append({"key": str(k), "value": v})
        parts: List[str] = []
        if scalar_rows:
            parts.append(render_markdown_table(scalar_rows))
        parts.extend(sections)
        return "\n\n".join(parts)
    return _escape_md_cell(data)


def _render_symbols_interchange(data: Any) -> str:
    if isinstance(data, str):
        return data
    if isinstance(data, Mapping):
        if isinstance(data.get("symbol_map"), str):
            return data["symbol_map"]
        if isinstance(data.get("symbols"), (list, tuple)):
            return format_symbol_map(data["symbols"])
        fallback_entries: List[Dict[str, Any]] = []
        for idx, (k, v) in enumerate(data.items(), start=1):
            note = v if _is_scalar(v) else json.dumps(v, ensure_ascii=False)[:120]
            fallback_entries.append(
                {
                    "path": "payload",
                    "symbol": str(k),
                    "start_line": idx,
                    "end_line": idx,
                    "note": str(note),
                }
            )
        return format_symbol_map(fallback_entries)
    if isinstance(data, (list, tuple)):
        if data and all(isinstance(item, Mapping) for item in data):
            if any("symbol" in item or "start_line" in item for item in data):
                return format_symbol_map(data)
        fallback_entries = [
            {
                "path": "payload",
                "symbol": f"item_{idx}",
                "start_line": idx,
                "end_line": idx,
                "note": str(item if _is_scalar(item) else json.dumps(item, ensure_ascii=False)[:120]),
            }
            for idx, item in enumerate(data, start=1)
        ]
        return format_symbol_map(fallback_entries)
    return format_symbol_map([{"path": "payload", "symbol": "value", "start_line": 1, "end_line": 1, "note": str(data)}])


def render_interchange(data: Any, fmt: str = "toon") -> str:
    """Render data into one of the 5 supported ``INTERCHANGE_FORMATS``."""
    clean_fmt = str(fmt or "toon").strip().lower()
    if clean_fmt not in INTERCHANGE_FORMATS:
        raise ValueError(
            f"Unsupported interchange format {fmt!r}. Allowed: {', '.join(INTERCHANGE_FORMATS)}"
        )
    if clean_fmt == "json":
        return json.dumps(data, indent=2, ensure_ascii=False)
    if clean_fmt == "yaml":
        return render_yaml_compact(data)
    if clean_fmt == "markdown":
        return _render_markdown_interchange(data)
    if clean_fmt == "toon":
        return encode_toon(data)
    return _render_symbols_interchange(data)


__all__ = [
    "INTERCHANGE_FORMATS",
    "encode_toon",
    "decode_toon",
    "format_symbol_map",
    "parse_symbol_map",
    "extract_python_symbol_map",
    "render_yaml_compact",
    "render_markdown_table",
    "render_interchange",
]
