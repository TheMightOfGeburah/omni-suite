"""CLI entrypoints for ``omni-run`` (lossless compressed command runner) and
``omni-tokens`` (telemetry status, history, audit, profiles, isolated bench, reset).
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import mcp_profiles, token_reducer, token_telemetry

_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            if hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def _parse_run_args(argv: Sequence[str]) -> Tuple[Dict[str, Any], List[str], bool]:
    opts: Dict[str, Any] = {
        "max_lines": 120,
        "raw": False,
        "label": "",
        "quiet_footer": False,
    }
    i = 0
    n = len(argv)
    while i < n:
        tok = argv[i]
        if tok == "--":
            return opts, list(argv[i + 1 :]), False
        if tok in ("-h", "--help"):
            return opts, [], True
        if tok == "--raw":
            opts["raw"] = True
            i += 1
            continue
        if tok == "--quiet-footer":
            opts["quiet_footer"] = True
            i += 1
            continue
        if tok == "--max-lines":
            if i + 1 >= n:
                raise ValueError("--max-lines requires an integer value")
            opts["max_lines"] = max(1, int(argv[i + 1]))
            i += 2
            continue
        if tok.startswith("--max-lines="):
            opts["max_lines"] = max(1, int(tok.split("=", 1)[1]))
            i += 1
            continue
        if tok == "--label":
            if i + 1 >= n:
                raise ValueError("--label requires a value")
            opts["label"] = argv[i + 1]
            i += 2
            continue
        if tok.startswith("--label="):
            opts["label"] = tok.split("=", 1)[1]
            i += 1
            continue
        return opts, list(argv[i:]), False
    return opts, [], False


def _exec_target(cmd_args: List[str]) -> subprocess.CompletedProcess[str]:
    exe = shutil.which(cmd_args[0])
    if exe:
        return subprocess.run(
            [exe, *cmd_args[1:]],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    if len(cmd_args) == 1:
        shell_cmd = cmd_args[0]
    else:
        shell_cmd = subprocess.list2cmdline(cmd_args) if sys.platform == "win32" else " ".join(cmd_args)
    return subprocess.run(
        shell_cmd,
        shell=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def main_run(argv: Optional[Sequence[str]] = None) -> int:
    """Entrypoint for ``omni-run``."""
    _configure_stdio()
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    try:
        opts, cmd_args, show_help = _parse_run_args(raw_argv)
    except ValueError as exc:
        sys.stderr.write(f"omni-run error: {exc}\n")
        return 2

    usage = "Usage: omni-run [--max-lines N] [--raw] [--label NAME] [--quiet-footer] [--] <command...>\n"
    if show_help:
        sys.stdout.write(usage)
        return 0
    if not cmd_args:
        sys.stderr.write(usage)
        return 2

    try:
        proc = _exec_target(cmd_args)
    except FileNotFoundError as exc:
        sys.stderr.write(f"omni-run: command not found: {exc}\n")
        return 127
    except Exception as exc:
        sys.stderr.write(f"omni-run: execution error: {exc}\n")
        return 1

    stdout_raw = proc.stdout or ""
    stderr_raw = proc.stderr or ""
    max_lines = int(opts["max_lines"])
    stderr_cap = max(40, max_lines // 2)
    has_ansi = bool(_ANSI_RE.search(stdout_raw) or _ANSI_RE.search(stderr_raw))
    is_short_clean = (
        len(stdout_raw.splitlines()) <= max_lines
        and len(stdout_raw) <= 8192
        and len(stderr_raw.splitlines()) <= stderr_cap
        and len(stderr_raw) <= 8192
        and not has_ansi
    )

    if opts["raw"] or is_short_clean:
        if stdout_raw:
            sys.stdout.write(stdout_raw)
        if stderr_raw:
            sys.stderr.write(stderr_raw)
        return int(proc.returncode)

    label = opts["label"] or Path(cmd_args[0]).name
    raw_bundle = stdout_raw if not stderr_raw else f"{stdout_raw}\n--- STDERR ---\n{stderr_raw}"
    raw_log_path = token_telemetry.save_raw_log(raw_bundle, label=label)

    out_res = token_reducer.compress_cli_output(
        stdout_raw,
        max_lines=max_lines,
        raw_log_path=raw_log_path,
        record=True,
        caller="omni_run",
        label=label,
    )
    if out_res["compressed"]:
        sys.stdout.write(out_res["compressed"])
        if not out_res["compressed"].endswith("\n"):
            sys.stdout.write("\n")

    if stderr_raw:
        if len(stderr_raw.splitlines()) > stderr_cap or bool(_ANSI_RE.search(stderr_raw)):
            err_res = token_reducer.compress_cli_output(
                stderr_raw,
                max_lines=stderr_cap,
                raw_log_path=raw_log_path,
                record=True,
                caller="omni_run_stderr",
                label=label,
            )
            sys.stderr.write(err_res["compressed"])
            if not err_res["compressed"].endswith("\n"):
                sys.stderr.write("\n")
        else:
            sys.stderr.write(stderr_raw)

    if not opts["quiet_footer"]:
        sys.stderr.write(
            f"[omni-run] compressed {out_res['raw_tokens']} -> {out_res['compressed_tokens']} tokens "
            f"({out_res['savings_pct']}% saved) | raw log: {raw_log_path}\n"
        )

    return int(proc.returncode)


def run_isolated_benchmark() -> Dict[str, Any]:
    """Run deterministic compression benchmarks in an isolated temporary directory."""
    with tempfile.TemporaryDirectory(prefix="omni_bench_") as tmp:
        tmp_path = Path(tmp)
        bench_db = tmp_path / "bench_telemetry.sqlite3"
        bench_logs = tmp_path / "bench_logs"

        # 1. Verbose noisy build/test log with ANSI escapes & repeated progress
        log_lines = ["\x1b[32mStarting test suite...\x1b[0m"]
        for i in range(1, 240):
            log_lines.append(f"\x1b[36mDownloading artifact chunk {i}/240 (1024 KB)...\x1b[0m")
        for _ in range(80):
            log_lines.append("compiling module ok")
        log_lines.append("ERROR: AssertionError in test_gateway_handshake: expected 5 tools, got 4")
        log_lines.append("Summary: 119 passed, 1 failed in 3.42s")
        verbose_log = "\n".join(log_lines) + "\n"
        raw_log = token_telemetry.save_raw_log(verbose_log, label="bench", log_dir=bench_logs)
        cli_res = token_reducer.compress_cli_output(
            verbose_log,
            max_lines=60,
            raw_log_path=raw_log,
            record=True,
            caller="omni_bench",
            label="verbose_cli",
            db_path=bench_db,
        )

        # 2. Python AST compression benchmark
        py_blocks = ['"""Sample service module for AST compression benchmark."""\n\nimport json\nfrom pathlib import Path\n\n']
        for i in range(12):
            py_blocks.append(
                f"def process_record_{i}(record: dict, retries: int = 3) -> dict:\n"
                f'    """Validate and transform payload record {i}."""\n'
                f"    acc = []\n"
                f"    for step in range(retries):\n"
                f"        payload = {{'id': {i}, 'step': step, 'raw': json.dumps(record)}}\n"
                f"        acc.append(payload)\n"
                f"    return {{'items': acc, 'count': len(acc)}}\n\n"
            )
        sample_py = "".join(py_blocks)
        ast_res = token_reducer.compress_code_ast(
            sample_py,
            language="python",
            record=True,
            caller="omni_bench",
            label="python_ast",
            db_path=bench_db,
        )

        # 3. Terse prose benchmark
        verbose_prose = (
            "Sure, absolutely! Please note that in order to utilize the gateway at this point in time, "
            "it is important to note that a large number of servers are able to be registered due to the fact that "
            "the lazy loader basically defers spawning. Keep `omni_call_tool` intact.\n"
        ) * 6
        terse_res = token_reducer.caveman_terse(
            verbose_prose,
            level="ultra",
            record=True,
            caller="omni_bench",
            label="terse_prose",
            db_path=bench_db,
        )

        summary = token_telemetry.get_summary(recent_limit=10, include_mcp_profile=False, db_path=bench_db)

    return {
        "ok": True,
        "isolated": True,
        "benchmarks": {
            "cli_log": {
                "raw_tokens": cli_res["raw_tokens"],
                "compressed_tokens": cli_res["compressed_tokens"],
                "savings_pct": cli_res["savings_pct"],
                "preserved_error": "AssertionError" in cli_res["compressed"],
            },
            "python_ast": {
                "raw_tokens": ast_res["raw_tokens"],
                "compressed_tokens": ast_res["compressed_tokens"],
                "savings_pct": ast_res["savings_pct"],
            },
            "terse_prose": {
                "raw_tokens": terse_res["raw_tokens"],
                "compressed_tokens": terse_res["compressed_tokens"],
                "savings_pct": terse_res["savings_pct"],
                "preserved_code_span": "`omni_call_tool`" in terse_res["compressed"],
            },
        },
        "aggregate": {
            "total_raw_tokens": summary["total_raw_tokens"],
            "total_compressed_tokens": summary["total_compressed_tokens"],
            "total_saved_tokens": summary["total_saved_tokens"],
            "overall_savings_pct": summary["overall_savings_pct"],
        },
    }


def main_tokens(argv: Optional[Sequence[str]] = None) -> int:
    """Entrypoint for ``omni-tokens``."""
    _configure_stdio()
    parser = argparse.ArgumentParser(prog="omni-tokens", description="Token telemetry, audits, profiles, and benchmarks")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    sub = parser.add_subparsers(dest="command")

    for name, help_text in (
        ("status", "Show aggregated token savings summary"),
        ("history", "Show recent token compression events"),
        ("audit", "Run zero-secret cross-client MCP config audit"),
        ("profiles", "Show MCP profile status and available profiles"),
        ("bench", "Run isolated token compression benchmarks"),
        ("reset", "Reset local token telemetry (requires --yes)"),
    ):
        sp = sub.add_parser(name, help=help_text)
        sp.add_argument("--json", action="store_true", dest="sub_json")
        if name in ("status", "history"):
            sp.add_argument("--limit", type=int, default=20)
        if name == "reset":
            sp.add_argument("--yes", action="store_true", help="Confirm telemetry reset")
            sp.add_argument("--clear-logs", action="store_true", help="Also remove archived raw CLI logs")

    args = parser.parse_args(argv)
    cmd = args.command or "status"
    as_json = bool(args.json or getattr(args, "sub_json", False))

    if cmd == "status":
        result: Dict[str, Any] = token_telemetry.get_summary(recent_limit=getattr(args, "limit", 5))
    elif cmd == "history":
        summary = token_telemetry.get_summary(recent_limit=getattr(args, "limit", 20), include_mcp_profile=False)
        result = {"ok": True, "count": len(summary["recent"]), "events": summary["recent"]}
    elif cmd == "audit":
        result = {"ok": True, **mcp_profiles.cross_client_mcp_audit()}
    elif cmd == "profiles":
        result = {
            "ok": True,
            "status": mcp_profiles.get_profile_status(),
            "catalog": mcp_profiles.list_profiles(),
        }
    elif cmd == "bench":
        result = run_isolated_benchmark()
    elif cmd == "reset":
        if not getattr(args, "yes", False):
            err = {"ok": False, "error": "Refusing to reset telemetry without --yes"}
            if as_json:
                print(json.dumps(err, indent=2))
            else:
                sys.stderr.write("omni-tokens reset requires --yes to confirm.\n")
            return 2
        result = token_telemetry.reset_telemetry(clear_logs=bool(getattr(args, "clear_logs", False)))
    else:
        parser.print_help()
        return 2

    if as_json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        if cmd == "status":
            print(
                f"Events: {result['total_events']} | Saved: {result['total_saved_tokens']} / "
                f"{result['total_raw_tokens']} tokens ({result['overall_savings_pct']}%)"
            )
        elif cmd == "bench":
            agg = result["aggregate"]
            print(
                f"Isolated Benchmark: {agg['total_raw_tokens']} -> {agg['total_compressed_tokens']} tokens "
                f"({agg['overall_savings_pct']}% saved)"
            )
            for bname, bstats in result["benchmarks"].items():
                print(
                    f"  - {bname}: {bstats['raw_tokens']} -> {bstats['compressed_tokens']} "
                    f"({bstats['savings_pct']}% saved)"
                )
        elif cmd == "history":
            print(f"Recent compression events ({result['count']}):")
            for ev in result["events"]:
                print(
                    f"  [{ev['ts']}] {ev['mode']} ({ev['label']}): "
                    f"{ev['raw_tokens']} -> {ev['compressed_tokens']} ({ev['savings_pct']}%)"
                )
        else:
            print(json.dumps(result, indent=2, ensure_ascii=False))

    return 0


__all__ = ["main_run", "main_tokens", "run_isolated_benchmark"]
