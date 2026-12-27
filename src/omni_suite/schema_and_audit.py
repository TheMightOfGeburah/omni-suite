"""Versioned Entity Schema Codegen/Validator, Deterministic ftest & Evidence Dossiers (``omni-schema``).

SPDX-License-Identifier: Apache-2.0 OR MIT OR BSD-3-Clause OR ISC OR 0BSD
Pure Python >=3.10 standard library only. Zero hardcoded user paths or PII.

Clean-room implementation combining:
1. Versioned JSON / compact-YAML entity schema parsing & payload validation.
2. Multi-language type-safe code generation (Python dataclasses, Go structs,
   TypeScript interfaces + runtime type guards) from one single source of truth.
3. Deterministic function/tool contract testing (``run_ftest_suite``) without
   flaky wall-clock waits or shell execution.
4. SHA-256 verifiable evidence-backed investigation dossier builder
   (``build_investigation_dossier``).
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import re
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple, Union

from . import configure_utf8_stdio

SUPPORTED_CODEGEN_TARGETS: Tuple[str, ...] = ("python", "go", "typescript")
VALID_FIELD_TYPES: Tuple[str, ...] = ("string", "integer", "number", "boolean", "array", "object")
VALID_SEVERITIES: Tuple[str, ...] = ("critical", "high", "medium", "low", "info")

_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _utc_now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _to_pascal(name: str) -> str:
    parts = [p for p in re.split(r"[^A-Za-z0-9]+", str(name or "")) if p]
    return "".join(p[:1].upper() + p[1:] for p in parts) or "Entity"


def _to_snake(name: str) -> str:
    s1 = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", str(name or ""))
    s2 = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", s1)
    s3 = re.sub(r"[^A-Za-z0-9]+", "_", s2).strip("_").lower()
    return s3 or "field"


def _parse_scalar_yaml(val: str) -> Any:
    raw = val.strip()
    if raw == "":
        return ""
    if (raw.startswith('"') and raw.endswith('"')) or (raw.startswith("'") and raw.endswith("'")):
        return raw[1:-1]
    low = raw.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    if low in ("null", "none", "~"):
        return None
    if raw.startswith("[") and raw.endswith("]"):
        inner = raw[1:-1].strip()
        if not inner:
            return []
        return [_parse_scalar_yaml(item) for item in inner.split(",")]
    if re.match(r"^-?\d+$", raw):
        return int(raw)
    if re.match(r"^-?\d+\.\d+$", raw):
        return float(raw)
    return raw


def _parse_compact_yaml_schema(text: str) -> Dict[str, Any]:
    """Minimal deterministic parser for indented YAML entity schemas (stdlib only)."""
    lines: List[Tuple[int, str]] = []
    for raw in text.splitlines():
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        lines.append((indent, stripped))

    def _parse_block(idx: int, base_indent: int) -> Tuple[Any, int]:
        if idx >= len(lines):
            return {}, idx
        if lines[idx][1].startswith("- "):
            arr: List[Any] = []
            while idx < len(lines) and lines[idx][0] == base_indent and lines[idx][1].startswith("- "):
                item_txt = lines[idx][1][2:].strip()
                if ":" in item_txt and not item_txt.startswith(("{", "[")):
                    k, v = item_txt.split(":", 1)
                    obj: Dict[str, Any] = {k.strip(): _parse_scalar_yaml(v) if v.strip() else None}
                    idx += 1
                    if idx < len(lines) and lines[idx][0] > base_indent:
                        sub, idx = _parse_block(idx, lines[idx][0])
                        if isinstance(sub, dict):
                            obj.update(sub)
                    arr.append(obj)
                else:
                    arr.append(_parse_scalar_yaml(item_txt))
                    idx += 1
            return arr, idx

        mapping: Dict[str, Any] = {}
        while idx < len(lines) and lines[idx][0] == base_indent:
            content = lines[idx][1]
            if content.startswith("- ") or ":" not in content:
                break
            k, v = content.split(":", 1)
            key = k.strip().strip("\"'")
            val_str = v.strip()
            idx += 1
            if val_str:
                mapping[key] = _parse_scalar_yaml(val_str)
            elif idx < len(lines) and lines[idx][0] > base_indent:
                child, idx = _parse_block(idx, lines[idx][0])
                mapping[key] = child
            else:
                mapping[key] = {}
        return mapping, idx

    if not lines:
        return {}
    parsed, _ = _parse_block(0, lines[0][0])
    return parsed if isinstance(parsed, dict) else {}


def parse_entity_schema(source: Union[str, Path, Mapping[str, Any]]) -> Dict[str, Any]:
    """Parse and normalize a versioned entity schema from a dict, JSON string, YAML string, or file path."""
    raw_obj: Any
    if isinstance(source, Mapping):
        raw_obj = dict(source)
    else:
        raw_text = ""
        if isinstance(source, Path):
            raw_text = source.read_text(encoding="utf-8", errors="replace")
        else:
            s = str(source or "").strip()
            p = Path(s).expanduser()
            if s and "\n" not in s and len(s) < 260 and p.is_file():
                raw_text = p.read_text(encoding="utf-8", errors="replace")
            else:
                raw_text = s
        if not raw_text.strip():
            return {"ok": False, "error": "Schema source is empty."}
        try:
            raw_obj = json.loads(raw_text)
        except json.JSONDecodeError:
            raw_obj = _parse_compact_yaml_schema(raw_text)

    if not isinstance(raw_obj, dict):
        return {"ok": False, "error": "Schema root must be a JSON/YAML object."}

    version = str(raw_obj.get("schema_version") or raw_obj.get("version") or "1.0.0").strip()
    entities_raw = raw_obj.get("entities")
    if not isinstance(entities_raw, dict) or not entities_raw:
        return {"ok": False, "error": "Schema must define a non-empty 'entities' mapping."}

    normalized_entities: Dict[str, Dict[str, Any]] = {}
    for ename, espec in entities_raw.items():
        clean_ename = _to_pascal(str(ename))
        if not isinstance(espec, dict):
            return {"ok": False, "error": f"Entity '{ename}' specification must be a mapping."}
        fields_raw = espec.get("fields")
        if not isinstance(fields_raw, dict) or not fields_raw:
            return {"ok": False, "error": f"Entity '{ename}' must define a non-empty 'fields' mapping."}
        norm_fields: Dict[str, Dict[str, Any]] = {}
        for fname, fspec in fields_raw.items():
            clean_fname = _to_snake(str(fname))
            if not _IDENT_RE.match(clean_fname):
                return {"ok": False, "error": f"Invalid field identifier '{fname}' in entity '{ename}'."}
            if isinstance(fspec, str):
                fspec = {"type": fspec}
            if not isinstance(fspec, dict):
                return {"ok": False, "error": f"Field '{fname}' in '{ename}' must be a mapping or type string."}
            ftype = str(fspec.get("type") or "string").strip().lower()
            if ftype not in VALID_FIELD_TYPES:
                return {"ok": False, "error": f"Unsupported type '{ftype}' for '{ename}.{fname}'."}
            _raw_enum = fspec.get("enum")
            norm_fields[clean_fname] = {
                "type": ftype,
                "required": bool(fspec.get("required", True)),
                "enum": list(_raw_enum) if isinstance(_raw_enum, list) else [],
                "description": str(fspec.get("description") or "").strip(),
            }
        normalized_entities[clean_ename] = {
            "description": str(espec.get("description") or "").strip(),
            "fields": norm_fields,
        }

    return {
        "ok": True,
        "schema_version": version,
        "entity_count": len(normalized_entities),
        "entities": normalized_entities,
    }


def validate_entity_payload(
    schema: Union[str, Path, Mapping[str, Any]],
    entity_name: str,
    payload: Mapping[str, Any],
) -> Dict[str, Any]:
    """Validate a JSON/dict payload against a named entity in a versioned schema."""
    parsed: Dict[str, Any] = dict(schema) if (isinstance(schema, Mapping) and schema.get("ok") and "entities" in schema) else parse_entity_schema(schema)
    if not parsed.get("ok"):
        return parsed
    ename = _to_pascal(entity_name)
    entities = parsed["entities"]
    if ename not in entities:
        return {"ok": False, "error": f"Unknown entity '{entity_name}'. Available: {', '.join(sorted(entities))}"}
    if not isinstance(payload, Mapping):
        return {"ok": False, "error": "Payload must be a mapping."}

    fields = entities[ename]["fields"]
    errors: List[str] = []
    for fname, fspec in fields.items():
        if fname not in payload or payload[fname] is None:
            if fspec["required"]:
                errors.append(f"Missing required field '{fname}'.")
            continue
        val = payload[fname]
        ft = fspec["type"]
        ok_type = (
            (ft == "string" and isinstance(val, str))
            or (ft == "integer" and isinstance(val, int) and not isinstance(val, bool))
            or (ft == "number" and isinstance(val, (int, float)) and not isinstance(val, bool))
            or (ft == "boolean" and isinstance(val, bool))
            or (ft == "array" and isinstance(val, list))
            or (ft == "object" and isinstance(val, dict))
        )
        if not ok_type:
            errors.append(f"Field '{fname}' expected {ft}, got {type(val).__name__}.")
            continue
        if fspec["enum"] and val not in fspec["enum"]:
            errors.append(f"Field '{fname}' value {val!r} not in allowed enum {fspec['enum']!r}.")

    return {
        "ok": len(errors) == 0,
        "schema_version": parsed["schema_version"],
        "entity": ename,
        "errors": errors,
    }


def generate_schema_code(
    schema: Union[str, Path, Mapping[str, Any]],
    *,
    target: str = "python",
) -> Dict[str, Any]:
    """Generate type-safe Python, Go, or TypeScript models from a versioned entity schema."""
    tgt = str(target or "python").strip().lower()
    if tgt not in SUPPORTED_CODEGEN_TARGETS:
        return {"ok": False, "error": f"Unsupported target '{target}'. Allowed: {', '.join(SUPPORTED_CODEGEN_TARGETS)}"}
    parsed: Dict[str, Any] = dict(schema) if (isinstance(schema, Mapping) and schema.get("ok") and "entities" in schema) else parse_entity_schema(schema)
    if not parsed.get("ok"):
        return parsed

    ver = parsed["schema_version"]
    entities = parsed["entities"]
    lines: List[str] = []

    if tgt == "python":
        py_types = {
            "string": "str",
            "integer": "int",
            "number": "float",
            "boolean": "bool",
            "array": "List[Any]",
            "object": "Dict[str, Any]",
        }
        lines.extend(
            [
                f'"""Generated entity models (schema v{ver})."""',
                "from __future__ import annotations",
                "from dataclasses import dataclass",
                "from typing import Any, Dict, List, Optional",
                "",
            ]
        )
        for ename, espec in entities.items():
            lines.append("@dataclass")
            lines.append(f"class {ename}:")
            if espec["description"]:
                lines.append(f'    """{espec["description"]}"""')
            req_fields = [(fn, fs) for fn, fs in espec["fields"].items() if fs["required"]]
            opt_fields = [(fn, fs) for fn, fs in espec["fields"].items() if not fs["required"]]
            for fn, fs in req_fields:
                lines.append(f"    {fn}: {py_types[fs['type']]}")
            for fn, fs in opt_fields:
                lines.append(f"    {fn}: Optional[{py_types[fs['type']]}] = None")
            lines.append("")
    elif tgt == "go":
        go_types = {
            "string": "string",
            "integer": "int64",
            "number": "float64",
            "boolean": "bool",
            "array": "[]any",
            "object": "map[string]any",
        }
        lines.extend([f"// Generated entity models (schema v{ver}).", "package taxonomy", ""])
        for ename, espec in entities.items():
            if espec["description"]:
                lines.append(f"// {ename}: {espec['description']}")
            lines.append(f"type {ename} struct {{")
            for fn, fs in espec["fields"].items():
                go_field = _to_pascal(fn)
                omit = "" if fs["required"] else ",omitempty"
                lines.append(f'\t{go_field} {go_types[fs["type"]]} `json:"{fn}{omit}"`')
            lines.append("}")
            lines.append("")
    else:
        ts_types = {
            "string": "string",
            "integer": "number",
            "number": "number",
            "boolean": "boolean",
            "array": "unknown[]",
            "object": "Record<string, unknown>",
        }
        lines.extend([f"// Generated entity models (schema v{ver}).", ""])
        for ename, espec in entities.items():
            lines.append(f"export interface {ename} {{")
            for fn, fs in espec["fields"].items():
                opt = "" if fs["required"] else "?"
                if fs["enum"] and fs["type"] == "string":
                    t_expr = " | ".join(json.dumps(v) for v in fs["enum"])
                else:
                    t_expr = ts_types[fs["type"]]
                lines.append(f"  {fn}{opt}: {t_expr};")
            lines.append("}")
            lines.append("")
            req_keys = [fn for fn, fs in espec["fields"].items() if fs["required"]]
            lines.append(f"export function is{ename}(value: unknown): value is {ename} {{")
            lines.append("  if (!value || typeof value !== 'object') return false;")
            lines.append("  const obj = value as Record<string, unknown>;")
            for rk in req_keys:
                lines.append(f"  if (!({json.dumps(rk)} in obj) || obj[{json.dumps(rk)}] === undefined) return false;")
            lines.append("  return true;")
            lines.append("}")
            lines.append("")

    code = "\n".join(lines).rstrip() + "\n"
    return {
        "ok": True,
        "schema_version": ver,
        "target": tgt,
        "entity_count": len(entities),
        "sha256": hashlib.sha256(code.encode("utf-8")).hexdigest()[:16],
        "code": code,
    }


def run_ftest_suite(
    cases: Sequence[Mapping[str, Any]],
    callables: Mapping[str, Callable[..., Any]],
) -> Dict[str, Any]:
    """Execute deterministic function/tool contract tests (``ftest``) with timing and evidence hashes."""
    results: List[Dict[str, Any]] = []
    passed = 0
    for idx, case in enumerate(cases):
        name = str(case.get("name") or f"case_{idx + 1}")
        fn_name = str(case.get("tool") or case.get("fn") or "")
        kwargs = dict(case.get("kwargs") or {})
        expect_ok = case.get("expect_ok", True)
        expect_keys = list(case.get("expect_keys") or [])
        expect_equals = dict(case.get("expect_equals") or {})

        if fn_name not in callables:
            results.append({"name": name, "tool": fn_name, "passed": False, "error": f"Unknown tool '{fn_name}'"})
            continue

        t0 = time.perf_counter()
        try:
            out = callables[fn_name](**kwargs)
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        except Exception as exc:
            results.append({"name": name, "tool": fn_name, "passed": False, "error": f"{type(exc).__name__}: {exc}"})
            continue

        failures: List[str] = []
        if isinstance(out, Mapping):
            if expect_ok is not None and bool(out.get("ok", True)) != bool(expect_ok):
                failures.append(f"Expected ok={expect_ok}, got {out.get('ok')!r}")
            for k in expect_keys:
                if k not in out:
                    failures.append(f"Missing expected key '{k}'")
            for k, v in expect_equals.items():
                if out.get(k) != v:
                    failures.append(f"Expected {k}={v!r}, got {out.get(k)!r}")
        else:
            failures.append(f"Expected mapping output, got {type(out).__name__}")

        ok_case = len(failures) == 0
        if ok_case:
            passed += 1
        digest = hashlib.sha256(json.dumps(out, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:16]
        results.append(
            {
                "name": name,
                "tool": fn_name,
                "passed": ok_case,
                "elapsed_ms": elapsed_ms,
                "evidence_sha256": digest,
                "failures": failures,
            }
        )

    return {
        "ok": passed == len(results),
        "total": len(results),
        "passed": passed,
        "failed": len(results) - passed,
        "results": results,
    }


def build_investigation_dossier(
    title: str,
    findings: Sequence[Mapping[str, Any]],
    *,
    scope: str = "",
    render_markdown: bool = False,
) -> Dict[str, Any]:
    """Compile a cryptographically verifiable, evidence-linked investigation/audit dossier."""
    norm_findings: List[Dict[str, Any]] = []
    severity_counts: Dict[str, int] = {s: 0 for s in VALID_SEVERITIES}

    for idx, raw in enumerate(findings):
        sev = str(raw.get("severity") or "info").strip().lower()
        if sev not in severity_counts:
            sev = "info"
        severity_counts[sev] += 1
        ev_text = str(raw.get("evidence") or raw.get("evidence_ref") or "").strip()
        ev_hash = hashlib.sha256(ev_text.encode("utf-8")).hexdigest()[:16] if ev_text else ""
        norm_findings.append(
            {
                "id": str(raw.get("id") or f"F-{idx + 1:03d}"),
                "title": str(raw.get("title") or "Untitled finding").strip(),
                "severity": sev,
                "status": str(raw.get("status") or "verified").strip().lower(),
                "confidence": str(raw.get("confidence") or "high").strip().lower(),
                "evidence_ref": ev_text,
                "evidence_sha256": ev_hash,
                "reproduction": str(raw.get("reproduction") or "").strip(),
                "recommendation": str(raw.get("recommendation") or "").strip(),
            }
        )

    payload_for_hash = json.dumps({"title": title, "scope": scope, "findings": norm_findings}, sort_keys=True)
    dossier_sha = hashlib.sha256(payload_for_hash.encode("utf-8")).hexdigest()[:16]

    out: Dict[str, Any] = {
        "ok": True,
        "schema": "omni-dossier/1.0",
        "generated_at": _utc_now_iso(),
        "title": str(title or "Investigation Dossier").strip(),
        "scope": str(scope or "").strip(),
        "finding_count": len(norm_findings),
        "severity_counts": severity_counts,
        "dossier_sha256": dossier_sha,
        "findings": norm_findings,
    }
    if render_markdown:
        md = [
            f"# {out['title']}",
            "",
            f"- **Dossier SHA-256**: `{dossier_sha}`",
            f"- **Findings**: {len(norm_findings)} (`critical={severity_counts['critical']}`, `high={severity_counts['high']}`, `medium={severity_counts['medium']}`, `low={severity_counts['low']}`, `info={severity_counts['info']}`)",
        ]
        if out["scope"]:
            md.append(f"- **Scope**: {out['scope']}")
        md.append("")
        md.append("| ID | Severity | Confidence | Title | Evidence SHA-256 |")
        md.append("| --- | --- | --- | --- | --- |")
        for f in norm_findings:
            md.append(f"| {f['id']} | {f['severity']} | {f['confidence']} | {f['title']} | `{f['evidence_sha256']}` |")
        out["markdown"] = "\n".join(md) + "\n"
    return out


DEFAULT_DEMO_SCHEMA: Dict[str, Any] = {
    "schema_version": "1.0.0",
    "entities": {
        "Finding": {
            "description": "Verified technical or security audit finding.",
            "fields": {
                "id": {"type": "string", "required": True},
                "severity": {"type": "string", "required": True, "enum": ["critical", "high", "medium", "low", "info"]},
                "verified": {"type": "boolean", "required": True},
                "evidence_ref": {"type": "string", "required": False},
            },
        }
    },
}


def main(argv: Optional[Sequence[str]] = None) -> int:
    configure_utf8_stdio()
    parser = argparse.ArgumentParser(
        prog="omni-schema",
        description="Versioned entity schema validator, Python/Go/TypeScript codegen, ftest & evidence dossiers.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_cg = sub.add_parser("codegen", help="Generate Python, Go, or TypeScript models from a schema.")
    p_cg.add_argument("--schema", default=None, help="Path to JSON/YAML schema file (uses built-in demo schema if omitted).")
    p_cg.add_argument("--target", default="python", choices=SUPPORTED_CODEGEN_TARGETS)
    p_cg.add_argument("--json", action="store_true", dest="as_json")

    p_val = sub.add_parser("validate", help="Validate a JSON payload against a schema entity.")
    p_val.add_argument("--schema", required=True)
    p_val.add_argument("--entity", required=True)
    p_val.add_argument("--payload", required=True, help="JSON string or file path.")
    p_val.add_argument("--json", action="store_true", dest="as_json")

    p_ft = sub.add_parser("ftest", help="Run built-in deterministic OmniSuite tool-contract self-check.")
    p_ft.add_argument("--json", action="store_true", dest="as_json")

    p_dos = sub.add_parser("dossier", help="Build a verifiable evidence-backed investigation dossier from JSON findings.")
    p_dos.add_argument("--title", required=True)
    p_dos.add_argument("--findings", required=True, help="JSON array string or path to JSON file.")
    p_dos.add_argument("--scope", default="")
    p_dos.add_argument("--markdown", action="store_true")
    p_dos.add_argument("--json", action="store_true", dest="as_json")

    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.command == "codegen":
        src: Any = Path(args.schema) if args.schema else DEFAULT_DEMO_SCHEMA
        res = generate_schema_code(src, target=args.target)
    elif args.command == "validate":
        p = Path(args.payload).expanduser()
        raw_payload = p.read_text(encoding="utf-8", errors="replace") if p.is_file() else args.payload
        try:
            obj = json.loads(raw_payload)
        except json.JSONDecodeError as exc:
            res = {"ok": False, "error": f"Invalid JSON payload: {exc}"}
        else:
            res = validate_entity_payload(Path(args.schema), args.entity, obj)
    elif args.command == "ftest":
        from . import guard

        res = run_ftest_suite(
            [
                {
                    "name": "guard_allows_env_sample",
                    "tool": "evaluate_command",
                    "kwargs": {"command": "cat .env.sample"},
                    "expect_ok": True,
                    "expect_equals": {"allowed": True, "action": "allow"},
                },
                {
                    "name": "guard_blocks_rm_root",
                    "tool": "evaluate_command",
                    "kwargs": {"command": "rm -rf /"},
                    "expect_ok": True,
                    "expect_equals": {"allowed": False, "action": "block"},
                },
                {
                    "name": "schema_codegen_python",
                    "tool": "generate_schema_code",
                    "kwargs": {"schema": DEFAULT_DEMO_SCHEMA, "target": "python"},
                    "expect_ok": True,
                    "expect_keys": ["code", "sha256"],
                },
            ],
            {
                "evaluate_command": guard.evaluate_command,
                "generate_schema_code": generate_schema_code,
            },
        )
    else:
        p = Path(args.findings).expanduser()
        raw_f = p.read_text(encoding="utf-8", errors="replace") if p.is_file() else args.findings
        try:
            f_list = json.loads(raw_f)
        except json.JSONDecodeError as exc:
            res = {"ok": False, "error": f"Invalid findings JSON: {exc}"}
        else:
            res = build_investigation_dossier(args.title, f_list, scope=args.scope, render_markdown=args.markdown)

    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0 if res.get("ok", False) else 1


def generate_polyglot_bundle(
    schema: Union[str, Path, Mapping[str, Any]],
) -> Dict[str, Any]:
    """Generate Python, Go, and TypeScript models simultaneously from one versioned schema."""
    parsed = dict(schema) if (isinstance(schema, Mapping) and schema.get("ok") and "entities" in schema) else parse_entity_schema(schema)
    if not parsed.get("ok"):
        return parsed
    targets: Dict[str, Dict[str, Any]] = {}
    for tgt in SUPPORTED_CODEGEN_TARGETS:
        res = generate_schema_code(parsed, target=tgt)
        if not res.get("ok"):
            return res
        targets[tgt] = {"code": res["code"], "sha256": res["sha256"]}
    return {
        "ok": True,
        "schema_version": parsed["schema_version"],
        "entities": sorted(parsed["entities"]),
        "targets": targets,
    }


def verify_polyglot_roundtrip_parity(
    schema: Union[str, Path, Mapping[str, Any]],
    sample_payloads: Mapping[str, Mapping[str, Any]],
) -> Dict[str, Any]:
    """Verify payload validation and cross-language field parity across Python, Go, and TypeScript outputs."""
    parsed = parse_entity_schema(schema)
    if not parsed.get("ok"):
        return parsed
    bundle = generate_polyglot_bundle(parsed)
    if not bundle.get("ok"):
        return bundle
    ts_code = str(bundle["targets"]["typescript"]["code"])
    go_code = str(bundle["targets"]["go"]["code"])
    py_code = str(bundle["targets"]["python"]["code"])
    errors: List[str] = []
    checked = 0
    for ename, espec in parsed["entities"].items():
        if f"class {ename}:" not in py_code:
            errors.append(f"Python output missing class {ename}")
        if f"export interface {ename}" not in ts_code:
            errors.append(f"TypeScript output missing interface {ename}")
        if f"type {ename} struct" not in go_code:
            errors.append(f"Go output missing struct {ename}")
        for fn in espec["fields"]:
            if f'json:"{fn}' not in go_code:
                errors.append(f"Go output missing JSON tag for {ename}.{fn}")
        if ename in sample_payloads:
            val_res = validate_entity_payload(parsed, ename, sample_payloads[ename])
            if not val_res.get("ok"):
                errors.extend(val_res.get("errors") or [str(val_res.get("error"))])
            checked += 1
    return {
        "ok": len(errors) == 0,
        "schema_version": parsed["schema_version"],
        "checked_entities": checked,
        "errors": errors,
    }


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
