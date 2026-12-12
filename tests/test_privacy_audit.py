"""Tests for scripts/audit_public_release.py (zero-tolerance privacy, secret, and portability gate)."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
AUDIT_SCRIPT = REPO_ROOT / "scripts" / "audit_public_release.py"


def _load_audit_module():
    spec = importlib.util.spec_from_file_location("audit_public_release", AUDIT_SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_public_repo_passes_audit_zero_findings() -> None:
    proc = subprocess.run(
        [sys.executable, str(AUDIT_SCRIPT), "--root", str(REPO_ROOT), "--json"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert proc.returncode == 0, f"Audit failed:\n{proc.stdout}\n{proc.stderr}"
    payload = json.loads(proc.stdout)
    assert payload["status"] == "PASS"
    assert payload["finding_count"] == 0
    assert payload["files_scanned"] >= 10


def test_audit_blocks_hardcoded_os_paths(tmp_path: Path) -> None:
    mod = _load_audit_module()
    # Build synthetic test strings dynamically so this test file itself stays 100% clean.
    win_sample = "path = 'C:" + "\\Us" + "ers\\alice\\Documents\\repo'"
    mac_sample = "path = '/Us" + "ers/alice/workspace/repo'"
    lin_sample = "path = '/ho" + "me/bob/workspace/repo'"
    (tmp_path / "paths.txt").write_text(
        "\n".join([win_sample, mac_sample, lin_sample]) + "\n", encoding="utf-8"
    )

    result = mod.audit_repository(tmp_path, include_local_user=False)
    assert result["status"] == "FAIL"
    rules = [f["rule"] for f in result["findings"]]
    assert rules.count("hardcoded_os_path") == 3


def test_audit_blocks_forbidden_username(tmp_path: Path) -> None:
    mod = _load_audit_module()
    (tmp_path / "notes.md").write_text(
        "Configured locally by SamplePersonName for debugging.\n", encoding="utf-8"
    )
    result = mod.audit_repository(
        tmp_path,
        extra_forbidden_terms=["samplepersonname"],
        include_local_user=False,
    )
    assert result["status"] == "FAIL"
    assert any(f["rule"] == "personal_username" for f in result["findings"])


def test_audit_email_policy_allows_example_and_blocks_real(tmp_path: Path) -> None:
    mod = _load_audit_module()
    (tmp_path / "good.md").write_text(
        "Contact maintainers@example.com or 12345+dev@users.noreply.github.com\n",
        encoding="utf-8",
    )
    clean = mod.audit_repository(tmp_path, include_local_user=False)
    assert clean["finding_count"] == 0

    bad_email = "alice" + "@" + "realcompany-domain.io"
    (tmp_path / "bad.md").write_text(
        f"Private contact: {bad_email}\n", encoding="utf-8"
    )
    bad = mod.audit_repository(tmp_path, include_local_user=False)
    assert bad["status"] == "FAIL"
    assert any(f["rule"] == "real_email_address" for f in bad["findings"])


@pytest.mark.parametrize(
    ("label", "token_value", "expected_rule"),
    [
        ("google", "AI" + "za" + "0123456789abcdefghijklmno", "secret_google_api_key"),
        ("sk", "sk" + "-" + "AbCdEfGhIjKlMnOpQrStUvWx", "secret_sk_secret_key"),
        ("gh_classic", "gh" + "p_" + "AbCdEfGhIjKlMnOpQrStUvWx", "secret_github_classic_token"),
        ("gh_pat", "github" + "_pat_" + "AbCdEfGhIjKlMnOpQrStUvWx", "secret_github_fine_grained_pat"),
        ("slack", "xox" + "b-" + "1234567890-abcdef1234", "secret_slack_token"),
        ("pem", "-----" + "BEGIN RSA PRIVATE KEY" + "-----", "secret_private_key_block"),
    ],
)
def test_audit_blocks_secret_formats(
    tmp_path: Path, label: str, token_value: str, expected_rule: str
) -> None:
    mod = _load_audit_module()
    (tmp_path / f"{label}.txt").write_text(
        f"DUMMY_PLACEHOLDER_TOKEN = '{token_value}'\n", encoding="utf-8"
    )
    result = mod.audit_repository(tmp_path, include_local_user=False)
    assert result["status"] == "FAIL"
    assert any(f["rule"] == expected_rule for f in result["findings"])


def test_audit_blocks_forbidden_files_and_oversized_binary(tmp_path: Path) -> None:
    mod = _load_audit_module()
    (tmp_path / ".env").write_text("KEY=DUMMY_PLACEHOLDER_TOKEN\n", encoding="utf-8")
    (tmp_path / "state.sqlite3").write_bytes(b"SQLite format 3\x00")
    (tmp_path / "app.log").write_text("log line\n", encoding="utf-8")
    (tmp_path / "tls.pem").write_text("placeholder\n", encoding="utf-8")
    (tmp_path / "huge.bin").write_bytes(b"\x00" * (2 * 1024 * 1024 + 64))

    result = mod.audit_repository(tmp_path, include_local_user=False)
    assert result["status"] == "FAIL"
    by_path = {f["path"]: f["rule"] for f in result["findings"]}
    assert by_path[".env"] == "forbidden_file"
    assert by_path["state.sqlite3"] == "forbidden_file"
    assert by_path["app.log"] == "forbidden_file"
    assert by_path["tls.pem"] == "forbidden_file"
    assert by_path["huge.bin"] == "oversized_binary"
