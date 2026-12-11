"""Tests for token_telemetry, token_reducer, context_guard, and run_compressed CLIs."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from omni_suite import context_guard, run_compressed, token_reducer, token_telemetry
from omni_suite.harness_engine import OmniHarnessEngine


def test_telemetry_record_summary_rotation_and_reset(isolated_omni_env: Path) -> None:
    db_path = isolated_omni_env / "state" / "telemetry.sqlite3"
    log_dir = isolated_omni_env / "state" / "cmd_logs"

    # Rotation enforces max_keep
    paths = [
        token_telemetry.save_raw_log(f"log payload {i}", label="rot", log_dir=log_dir, max_keep=3)
        for i in range(6)
    ]
    assert Path(paths[-1]).exists()
    remaining = list(log_dir.glob("*.log"))
    assert len(remaining) <= 3

    ev = token_telemetry.record_savings(
        caller="pytest",
        mode="compress_cli_output",
        raw_chars=4000,
        compressed_chars=400,
        raw_tokens=1000,
        compressed_tokens=100,
        label="unit",
        raw_log_path=paths[-1],
        db_path=db_path,
    )
    assert ev["saved_tokens"] == 900

    summary = token_telemetry.get_summary(include_mcp_profile=False, db_path=db_path)
    assert summary["total_events"] == 1
    assert summary["total_saved_tokens"] == 900

    reset = token_telemetry.reset_telemetry(db_path=db_path, clear_logs=True, log_dir=log_dir)
    assert reset["ok"] is True
    after = token_telemetry.get_summary(include_mcp_profile=False, db_path=db_path)
    assert after["total_events"] == 0


def test_compress_cli_output_lossless_short_and_compressed_verbose() -> None:
    short = "OK: 3 tests passed\n"
    res_short = token_reducer.compress_cli_output(short, record=False)
    assert res_short["output"] == short
    assert res_short["saved_tokens"] == 0

    noisy_lines = [f"\x1b[32mINFO\x1b[0m compiling module item {i % 3}" for i in range(250)]
    noisy_lines.append("ERROR: final failure line")
    noisy = "\n".join(noisy_lines) + "\n"

    res_noisy = token_reducer.compress_cli_output(noisy, max_lines=40, record=True, label="noisy")
    assert res_noisy["saved_tokens"] > 0
    assert res_noisy["compressed_tokens"] < res_noisy["raw_tokens"]
    assert "\x1b[" not in res_noisy["output"]
    assert "ERROR: final failure line" in res_noisy["output"]


def test_compress_code_ast_python_and_polyglot() -> None:
    py_code = '''"""Sample module docstring."""

import os

class Calculator:
    """Performs arithmetic."""

    def add(self, a: int, b: int) -> int:
        """Add two numbers."""
        total = a + b
        for _ in range(10):
            total += 0
        return total

def helper(name: str) -> str:
    msg = f"hello {name}"
    return msg
'''
    res_py = token_reducer.compress_code_ast(py_code, language="python", record=False)
    assert "class Calculator" in res_py["output"]
    assert "def add" in res_py["output"]
    assert "def helper" in res_py["output"]
    assert res_py["compressed_chars"] < len(py_code)

    ts_code = """
export interface Config { host: string; port: number; }
export async function startServer(cfg: Config): Promise<void> {
    const a = 1;
    const b = 2;
    console.log(cfg.host, a + b);
}
"""
    res_ts = token_reducer.compress_code_ast(ts_code, language="typescript", record=False)
    assert "startServer" in res_ts["output"]


def test_caveman_terse_ponytail_and_optimizer_modes(tmp_path: Path) -> None:
    verbose = (
        "Certainly! I would be very happy to help you with that. "
        "Please note that in order to fix the bug, you should basically update the config file."
    )
    terse = token_reducer.caveman_terse(verbose, level="full", record=False)
    assert len(terse["output"]) < len(verbose)

    audit = token_reducer.ponytail_audit(verbose)
    assert audit["ok"] is True
    assert len(audit["findings"]) >= 1

    assert len(token_reducer.OPTIMIZER_MODES) == 16
    assert "compress_cli_delta" in token_reducer.OPTIMIZER_MODES
    assert "profile_probe" in token_reducer.OPTIMIZER_MODES
    engine = OmniHarnessEngine(workspace=tmp_path)
    out = token_reducer.run_token_optimizer(
        engine, "telemetry_summary", {"include_mcp_profile": False}
    )
    assert "total_events" in out


def test_compress_cli_delta_identical_diff_and_error_preservation(
    isolated_omni_env: Path,
) -> None:
    db_path = isolated_omni_env / "state" / "delta_telemetry.sqlite3"
    base_lines = [f"INFO step {i:03d}: building target component_{i % 7}" for i in range(120)]
    prev_run = "\n".join(base_lines) + "\n"

    # 1. Identical run collapses to compact summary with high token savings + telemetry
    ident = token_reducer.compress_cli_delta(
        prev_run,
        prev_run,
        max_lines=40,
        record=True,
        label="ident_run",
        db_path=db_path,
    )
    assert ident["ok"] is True
    assert ident["identical"] is True
    assert ident["saved_tokens"] > 0
    assert ident["savings_pct"] > 80.0
    assert "identical to previous run" in ident["output"]

    # 2. Diff run emits changed/added lines while preserving errors and tracebacks
    prev_with_err = "\n".join(
        base_lines[:60]
        + [
            "Traceback (most recent call last):",
            '  File "app.py", line 42, in run',
            "    assert value == 1",
            "AssertionError: persistent failure",
        ]
        + base_lines[60:]
    ) + "\n"
    cur_with_diff = "\n".join(
        base_lines[:60]
        + [
            "Traceback (most recent call last):",
            '  File "app.py", line 42, in run',
            "    assert value == 1",
            "AssertionError: persistent failure",
        ]
        + base_lines[60:]
        + ["NEW_CHANGE: migrated schema v2", "ERROR: new validation mismatch"]
    ) + "\n"

    diff = token_reducer.compress_cli_delta(
        cur_with_diff,
        prev_with_err,
        max_lines=40,
        record=True,
        label="diff_run",
        db_path=db_path,
    )
    assert diff["ok"] is True
    assert diff["identical"] is False
    assert diff["added_lines"] >= 2
    assert diff["saved_tokens"] > 0
    assert "NEW_CHANGE: migrated schema v2" in diff["output"]
    assert "ERROR: new validation mismatch" in diff["output"]
    assert "Traceback (most recent call last):" in diff["output"]
    assert "AssertionError: persistent failure" in diff["output"]

    # Telemetry recorded both delta runs
    summary = token_telemetry.get_summary(include_mcp_profile=False, db_path=db_path)
    assert summary["total_events"] == 2
    assert summary["total_saved_tokens"] > 0


def test_context_guard_trim_tool_pairs_branches_and_dialect() -> None:
    guard = context_guard.OmniContextGuard(max_tokens=200, safety_margin=0.8, max_branches=2)
    old_ratio = guard.calibration_ratio
    new_ratio = guard.calibrate(100, 140)
    assert new_ratio > old_ratio

    messages = [
        {"role": "system", "content": "You are concise."},
        {"role": "user", "content": "Old context " + ("word " * 80)},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {"name": "read_file", "arguments": '{"path":"a.py"}'},
                }
            ],
        },
        {"role": "tool", "tool_call_id": "call_1", "content": "result " * 40},
        {"role": "user", "content": "Latest question?"},
    ]
    trimmed, stats = guard.trim_messages(messages, max_tokens=160, keep_recent=2)
    assert trimmed[0]["role"] == "system"
    assert trimmed[-1]["content"] == "Latest question?"
    # Ensure no orphaned tool message without its preceding assistant tool_calls
    for idx, msg in enumerate(trimmed):
        if msg.get("role") == "tool":
            assert idx > 0 and trimmed[idx - 1].get("role") == "assistant"
    assert stats["tokens_after"] <= stats["tokens_before"]

    # LRU branch memory enforces max_branches=2
    guard.save_branch("b1", messages[:1])
    guard.save_branch("b2", messages[:2])
    guard.save_branch("b3", messages[:3])
    branch_ids = [b["branch_id"] for b in guard.list_branches()]
    assert len(branch_ids) == 2
    assert "b1" not in branch_ids

    # Dialect translator round-trip
    anth = context_guard.OmniDialectTranslator.openai_to_anthropic(messages)
    assert anth["system"] == "You are concise."
    back = context_guard.OmniDialectTranslator.anthropic_to_openai(
        anth["messages"], system=anth["system"]
    )
    assert back[0]["role"] == "system"
    assert any(m.get("role") == "tool" for m in back)


def test_omni_run_and_omni_tokens_cli(
    isolated_omni_env: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # omni-run preserves zero exit code and short output
    rc = run_compressed.main_run(
        ["--", sys.executable, "-c", "print('PUBLIC_OMNI_RUN_OK')"]
    )
    assert rc == 0
    captured = capsys.readouterr()
    assert "PUBLIC_OMNI_RUN_OK" in captured.out

    # omni-run preserves non-zero exit code
    rc_fail = run_compressed.main_run(["--", sys.executable, "-c", "import sys; sys.exit(7)"])
    assert rc_fail == 7
    capsys.readouterr()

    # omni-tokens bench runs isolated and does not pollute active telemetry DB
    before = token_telemetry.get_summary(include_mcp_profile=False)["total_events"]
    rc_bench = run_compressed.main_tokens(["bench", "--json"])
    assert rc_bench == 0
    bench_out = json.loads(capsys.readouterr().out)
    assert bench_out["ok"] is True
    assert bench_out["isolated"] is True
    assert bench_out["aggregate"]["total_saved_tokens"] > 0
    after = token_telemetry.get_summary(include_mcp_profile=False)["total_events"]
    assert after == before
