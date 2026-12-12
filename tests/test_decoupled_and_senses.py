"""Tests for omni_suite.decoupled, omni_suite.sensory, and omni_suite.senses_mcp."""

from __future__ import annotations

import hashlib
import io
import json
import socket
import struct
import sys
from pathlib import Path
from typing import Dict

import pytest

from omni_suite import decoupled, senses_mcp, sensory


def _build_synthetic_asar(path: Path, files: Dict[str, bytes]) -> Path:
    """Create a valid Electron .asar binary archive from {relative_path: content_bytes}."""
    root_files: Dict[str, object] = {}
    payload_parts: list[bytes] = []
    offset = 0

    for rel_path, data in sorted(files.items()):
        parts = [p for p in rel_path.replace("\\", "/").split("/") if p]
        cursor = root_files
        for folder in parts[:-1]:
            node = cursor.setdefault(folder, {"files": {}})
            assert isinstance(node, dict)
            cursor = node["files"]  # type: ignore[assignment]
        cursor[parts[-1]] = {"size": len(data), "offset": str(offset)}
        payload_parts.append(data)
        offset += len(data)

    json_bytes = json.dumps({"files": root_files}, separators=(",", ":")).encode("utf-8")
    pad = (4 - (len(json_bytes) % 4)) % 4
    padded_json = json_bytes + (b"\x00" * pad)
    payload_size = 4 + len(padded_json)
    header_size = 4 + payload_size
    prefix = struct.pack("<IIII", 4, header_size, payload_size, len(json_bytes))

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(prefix + padded_json + b"".join(payload_parts))
    return path


def test_codex_apply_patch_add_update_move_delete_dry_run_and_traversal_guards(
    tmp_path: Path,
) -> None:
    ws = tmp_path / "workspace"
    ws.mkdir()

    # 1. Dry-run Add leaves filesystem untouched while computing SHA-256
    add_patch = "\n".join(
        [
            "*** Begin Patch",
            "*** Add File: src/app.py",
            "+def greet(name):",
            "+    return f'hello {name}'",
            "*** Add File: scratch.txt",
            "+temporary note",
            "*** End Patch",
        ]
    )
    dry_res = decoupled.codex_apply_patch(ws, add_patch, dry_run=True)
    assert dry_res["ok"] is True
    assert dry_res["dry_run"] is True
    assert dry_res["applied"] is False
    assert dry_res["operation_count"] == 2
    assert not (ws / "src" / "app.py").exists()

    # 2. Apply Add and verify SHA-256 matches actual file bytes
    add_res = decoupled.codex_apply_patch(ws, add_patch, dry_run=False)
    assert add_res["ok"] is True
    assert add_res["applied"] is True
    app_file = ws / "src" / "app.py"
    assert app_file.is_file()
    expected_sha = hashlib.sha256(app_file.read_bytes()).hexdigest()
    assert add_res["operations"][0]["sha256"] == expected_sha
    assert add_res["operations"][0]["relative_path"] == "src/app.py"

    # 3. Update + Move + Delete in a single patch envelope
    update_move_delete_patch = "\n".join(
        [
            "*** Begin Patch",
            "*** Update File: src/app.py",
            "*** Move to: src/greeter.py",
            "@@",
            " def greet(name):",
            "-    return f'hello {name}'",
            "+    return f'hi {name}!'",
            "*** Delete File: scratch.txt",
            "*** End Patch",
        ]
    )
    upd_res = decoupled.codex_apply_patch(ws, update_move_delete_patch, dry_run=False)
    assert upd_res["ok"] is True
    assert upd_res["operation_count"] == 2
    move_op = upd_res["operations"][0]
    del_op = upd_res["operations"][1]

    assert move_op["op"] == "move_update"
    assert move_op["old_sha256"] == expected_sha
    assert move_op["moved_from"] == "src/app.py"
    assert move_op["relative_path"] == "src/greeter.py"
    assert not app_file.exists()
    moved_file = ws / "src" / "greeter.py"
    assert moved_file.is_file()
    assert "hi {name}!" in moved_file.read_text(encoding="utf-8")
    assert move_op["sha256"] == hashlib.sha256(moved_file.read_bytes()).hexdigest()

    assert del_op["op"] == "delete"
    assert del_op["old_sha256"]
    assert not (ws / "scratch.txt").exists()

    # 4. Reject '..' path traversal
    dotdot_patch = "\n".join(
        [
            "*** Begin Patch",
            "*** Add File: ../escaped.txt",
            "+nope",
            "*** End Patch",
        ]
    )
    with pytest.raises(ValueError, match="traversal|escapes"):
        decoupled.codex_apply_patch(ws, dotdot_patch)

    # 5. Reject absolute paths (POSIX and Windows drive forms)
    abs_unix_patch = "\n".join(
        [
            "*** Begin Patch",
            "*** Add File: /etc/evil_patch.txt",
            "+nope",
            "*** End Patch",
        ]
    )
    with pytest.raises(ValueError, match="Absolute path"):
        decoupled.codex_apply_patch(ws, abs_unix_patch)

    abs_win_patch = "\n".join(
        [
            "*** Begin Patch",
            "*** Add File: D:\\temp\\evil_patch.txt",
            "+nope",
            "*** End Patch",
        ]
    )
    with pytest.raises(ValueError, match="Absolute path"):
        decoupled.codex_apply_patch(ws, abs_win_patch)


def test_scale_coordinates_and_lcu_computer_use_graceful(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scaled_list = decoupled.scale_coordinates(500, 250, [1000, 1000], [1920, 1080])
    assert scaled_list == {"x": 960, "y": 270}

    scaled_dict = decoupled.scale_coordinates(
        250, 500, {"width": 1000, "height": 1000}, {"width": 2000, "height": 1000}
    )
    assert scaled_dict == {"x": 500, "y": 500}

    sens = sensory.SensoryEngine(omni_home=tmp_path / "omni_home")

    doc = decoupled.lcu_computer_use("doctor", sensory=sens)
    assert doc["ok"] is True
    assert doc["engine"] == "omni_lcu_computer_use"
    assert "vision_capabilities" in doc
    assert "optional_deps" in doc

    sc = decoupled.lcu_computer_use(
        "scale_coordinates",
        {"x": 100, "y": 200, "from_size": [1000, 1000], "to_size": [2000, 1000]},
        sensory=sens,
    )
    assert sc["ok"] is True
    assert sc["x"] == 200
    assert sc["y"] == 200

    # Safe dry-run motor actions never touch OS input
    click_dry = decoupled.lcu_computer_use(
        "click", {"x": 10, "y": 20, "dry_run": True}, sensory=sens
    )
    assert click_dry["ok"] is True
    assert click_dry["dry_run"] is True
    assert click_dry["executed"] is False

    # Simulate missing Pillow so screenshot_som returns clean structured hint
    real_has_module = decoupled._has_module
    monkeypatch.setattr(
        decoupled,
        "_has_module",
        lambda name: False if name == "PIL" else real_has_module(name),
    )
    som_missing = decoupled.lcu_computer_use("screenshot_som", sensory=sens)
    assert som_missing["ok"] is False
    assert som_missing["available"] is False
    assert "Pillow" in som_missing["hint"]


def test_distill_dom_html_and_browser_harness_action() -> None:
    sample_html = """<!doctype html>
    <html>
      <head>
        <title>Omni Demo Console</title>
        <style>body { background: #000; color: #fff; font-size: 14px; } .huge { padding: 99px; }</style>
        <script>const secretVar = "SHOULD_BE_STRIPPED"; console.log(secretVar.repeat(50));</script>
      </head>
      <body>
        <svg viewBox="0 0 100 100"><path d="M0 0 L100 100 Z" />SVG_NOISE_TEXT</svg>
        <noscript>NOSCRIPT_NOISE_TEXT</noscript>
        <main>
          <h1>Welcome to Omni</h1>
          <p>Compact agent control panel.</p>
          <input id="q" name="search" type="text" placeholder="Search tools" />
          <button id="go">Run Check</button>
          <a href="https://example.com/docs">Read Docs</a>
        </main>
      </body>
    </html>
    """
    distilled = decoupled.distill_dom_html(sample_html)
    assert distilled["ok"] is True
    assert distilled["title"] == "Omni Demo Console"
    assert "SHOULD_BE_STRIPPED" not in distilled["distilled_text"]
    assert "SVG_NOISE_TEXT" not in distilled["distilled_text"]
    assert "NOSCRIPT_NOISE_TEXT" not in distilled["distilled_text"]
    assert "background: #000" not in distilled["distilled_text"]
    assert "Welcome to Omni" in distilled["distilled_text"]
    assert distilled["interactive_element_count"] == 3
    tags = [el["tag"] for el in distilled["interactive_elements"]]
    assert tags == ["input", "button", "a"]
    assert [el["idx"] for el in distilled["interactive_elements"]] == [0, 1, 2]
    assert distilled["original_chars"] > distilled["distilled_chars"]
    assert distilled["reduction_pct"] > 0.0

    # browser_harness_action: status & distill_dom
    st = decoupled.browser_harness_action("status")
    assert st["ok"] is True
    assert "playwright_available" in st
    assert "cdp_ports" in st

    via_action = decoupled.browser_harness_action("distill_dom", {"html": sample_html})
    assert via_action["ok"] is True
    assert via_action["title"] == "Omni Demo Console"

    # Reject file:// scheme in fetch_distilled
    with pytest.raises(ValueError, match="Unsupported URL scheme"):
        decoupled.browser_harness_action("fetch_distilled", {"url": "file:///etc/hosts"})


def test_long_horizon_loop_lifecycle_and_both_compaction_modes(
    tmp_path: Path, isolated_omni_env: Path
) -> None:
    ws = tmp_path / "lh_ws"
    ws.mkdir()

    planned = decoupled.long_horizon_loop(
        ws,
        action="plan",
        params={
            "run_id": "lh-v13-demo",
            "objective": "Verify decoupled harness lifecycle",
            "steps": ["Draft code", "Run unit tests"],
            "verify_criteria": ["pytest passes"],
        },
        omni_home=isolated_omni_env,
    )
    assert planned["ok"] is True
    assert planned["run_id"] == "lh-v13-demo"
    assert planned["phase"] == "plan"
    assert len(planned["steps"]) == 2

    # Record several act entries so compaction can trim them
    for idx in range(8):
        acted = decoupled.long_horizon_loop(
            ws,
            action="act",
            params={
                "run_id": "lh-v13-demo",
                "step_id": 1 if idx == 0 else None,
                "action_summary": f"Performed iteration {idx}",
                "result": f"Detailed trace output for step {idx} " + ("payload " * 60),
            },
            omni_home=isolated_omni_env,
        )
        assert acted["ok"] is True
        assert acted["phase"] == "act"

    # Verify with real cross-platform sys.executable command
    verified = decoupled.long_horizon_loop(
        ws,
        action="verify",
        params={
            "run_id": "lh-v13-demo",
            "criterion": "python_ok",
            "command": [sys.executable, "-c", "print('OK')"],
        },
        omni_home=isolated_omni_env,
    )
    assert verified["ok"] is True
    assert verified["phase"] == "verify"
    assert verified["verifications"][-1]["passed"] is True
    assert verified["verifications"][-1]["exit_code"] == 0
    assert "OK" in verified["verifications"][-1]["evidence"]

    # Compact with keep_recent
    compacted_keep = decoupled.long_horizon_loop(
        ws,
        action="compact",
        params={"run_id": "lh-v13-demo", "keep_recent": 4},
        omni_home=isolated_omni_env,
    )
    assert compacted_keep["ok"] is True
    assert compacted_keep["trajectory"][0] == {"compacted_entries": 4}
    assert len(compacted_keep["trajectory"]) == 5

    # Compact with context_cap
    compacted_cap = decoupled.long_horizon_loop(
        ws,
        action="compact",
        params={"run_id": "lh-v13-demo", "context_cap": 256},
        omni_home=isolated_omni_env,
    )
    assert compacted_cap["ok"] is True
    assert len(compacted_cap["trajectory"]) <= 5

    # Status (single run & summary) + list
    st = decoupled.long_horizon_loop(
        ws, action="status", params={"run_id": "lh-v13-demo"}, omni_home=isolated_omni_env
    )
    assert st["ok"] is True
    assert st["run_id"] == "lh-v13-demo"
    assert st["estimated_tokens"] > 0

    listed = decoupled.long_horizon_loop(ws, action="list", omni_home=isolated_omni_env)
    assert listed["ok"] is True
    assert "lh-v13-demo" in listed["runs"]


def test_inspect_asar_and_rea_deconstruct_magic_bundles_and_playbooks(tmp_path: Path) -> None:
    asar_path = _build_synthetic_asar(
        tmp_path / "app.asar",
        {
            "package.json": b'{"name":"demo-app","main":"src/main.js"}\n',
            "src/main.js": b"console.log('hello');\n",
            "src/preload.js": b"window.bridge = {};\n",
        },
    )

    inspected = decoupled.inspect_asar(asar_path, list_only=False)
    assert inspected["ok"] is True
    assert inspected["kind"] == "electron_asar"
    assert inspected["file_count"] == 3
    assert inspected["directory_count"] == 1
    assert inspected["payload_executed"] is False
    entry_paths = [e["path"] for e in inspected["entries"]]
    assert set(entry_paths) == {"package.json", "src/main.js", "src/preload.js"}
    assert all("offset" in e for e in inspected["entries"])

    # Deconstruct ASAR and verify validated REA bundle + embedded asar_inspection
    rea_asar = decoupled.rea_deconstruct(str(asar_path))
    assert rea_asar["ok"] is True
    assert rea_asar["schema_version"] == "1.0"
    assert rea_asar["validated"] is True
    assert rea_asar["bundle"]["payload_executed"] is False
    assert rea_asar["bundle"]["target"]["magic_format"] == "ASAR"
    assert rea_asar["asar_inspection"]["file_count"] == 3

    # Magic byte detection for PE, ELF, ZIP, SQLite
    magic_samples = {
        "sample.exe": (b"MZ\x90\x00\x03\x00\x00\x00" + b"\x00" * 32, "PE/MZ"),
        "sample.elf": (b"\x7fELF\x02\x01\x01\x00" + b"\x00" * 32, "ELF"),
        "sample.zip": (b"PK\x03\x04\x14\x00\x00\x00" + b"\x00" * 32, "ZIP/VSIX/JAR"),
        "sample.db": (b"SQLite format 3\x00" + b"\x00" * 32, "SQLite"),
    }
    for fname, (raw_bytes, expected_fmt) in magic_samples.items():
        fp = tmp_path / fname
        fp.write_bytes(raw_bytes)
        res = decoupled.rea_deconstruct(str(fp))
        assert res["ok"] is True
        assert res["validated"] is True
        assert res["bundle"]["target"]["magic_format"] == expected_fmt
        assert res["bundle"]["target"]["sha256"] == hashlib.sha256(raw_bytes).hexdigest()

    # Playbooks & wall classifier
    pbs = decoupled.rea_deconstruct(action="list_playbooks")
    assert pbs["ok"] is True
    assert pbs["count"] >= 5

    pb = decoupled.rea_deconstruct(action="get_playbook", query="asar-electron-audit")
    assert pb["ok"] is True
    assert pb["playbook"]["id"] == "asar-electron-audit"

    wall = decoupled.rea_deconstruct(
        action="classify_wall", symptom="register spill mismatch in prologue stack frame"
    )
    assert wall["ok"] is True
    assert wall["wall_type"] == "regalloc_or_stack_frame_mismatch"
    assert wall["recommended_playbook"] == "matching-decomp-wall-breaker"


def test_pixelworld_peap_plan_assess_complete_status_and_list(
    isolated_omni_env: Path,
) -> None:
    planned = decoupled.pixelworld_peap(
        "plan",
        {
            "run_id": "peap-demo",
            "objective": "Polish sprite silhouette",
            "criteria": ["clean outline", "balanced palette"],
            "target_score": 0.9,
            "max_iterations": 4,
        },
        omni_home=isolated_omni_env,
    )
    assert planned["ok"] is True
    assert planned["phase"] == "plan"
    assert planned["converged"] is False

    iter1 = decoupled.pixelworld_peap(
        "assess",
        {"run_id": "peap-demo", "score": 0.72, "notes": "Needs cleaner outline"},
        omni_home=isolated_omni_env,
    )
    assert iter1["ok"] is True
    assert iter1["converged"] is False
    assert iter1["phase"] == "polish"

    iter2 = decoupled.pixelworld_peap(
        "assess",
        {"run_id": "peap-demo", "score": 0.95, "notes": "Crisp silhouette"},
        omni_home=isolated_omni_env,
    )
    assert iter2["ok"] is True
    assert iter2["converged"] is True
    assert iter2["phase"] == "converged"
    assert iter2["best_score"] == 0.95

    done = decoupled.pixelworld_peap(
        "complete",
        {"run_id": "peap-demo", "summary": "Converged in 2 iterations"},
        omni_home=isolated_omni_env,
    )
    assert done["ok"] is True
    assert done["phase"] == "complete"
    assert done["status"] == "completed"

    st = decoupled.pixelworld_peap("status", {"run_id": "peap-demo"}, omni_home=isolated_omni_env)
    assert st["ok"] is True
    assert len(st["iterations"]) == 2

    listed = decoupled.pixelworld_peap("list", omni_home=isolated_omni_env)
    assert listed["ok"] is True
    assert "peap-demo" in listed["runs"]


def test_sensory_engine_and_universal_adapter_headless_core(
    tmp_path: Path, isolated_omni_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sens = sensory.SensoryEngine(omni_home=isolated_omni_env)
    adapter = sensory.UniversalAdapter(omni_home=isolated_omni_env)

    # Vision capabilities
    caps = sens.vision_capabilities()
    assert caps["ok"] is True
    assert "capture_backends" in caps
    assert "ocr_backends" in caps

    # Proprioception telemetry (works both with and without psutil)
    telem = sens.proprioception_telemetry(top_n_processes=3)
    assert telem["ok"] is True
    assert "platform" in telem
    assert "cpu" in telem
    assert "disks" in telem

    # Magnetoreception network against a local ephemeral TCP listener (zero external network calls)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as srv_sock:
        srv_sock.bind(("127.0.0.1", 0))
        srv_sock.listen(1)
        ephemeral_port = srv_sock.getsockname()[1]
        net = sens.magnetoreception_network(
            probe_hosts=["127.0.0.1"], ports=[ephemeral_port], timeout_s=0.5
        )
    assert net["ok"] is True
    assert net["probes"][f"127.0.0.1:{ephemeral_port}"]["reachable"] is True

    # Filesystem watch snapshot: initial + add/modify/delete diff
    watch_dir = tmp_path / "watched"
    watch_dir.mkdir()
    (watch_dir / "keep.txt").write_text("v1\n", encoding="utf-8")
    (watch_dir / "remove_me.txt").write_text("bye\n", encoding="utf-8")

    snap1 = sens.filesystem_watch_snapshot(watch_dir, snapshot_name="ci_snap")
    assert snap1["ok"] is True
    assert snap1["compared"] is False
    assert snap1["files_tracked"] == 2

    (watch_dir / "keep.txt").write_text("v2-modified\n", encoding="utf-8")
    (watch_dir / "remove_me.txt").unlink()
    (watch_dir / "added.txt").write_text("new\n", encoding="utf-8")

    snap2 = sens.filesystem_watch_snapshot(watch_dir, snapshot_name="ci_snap")
    assert snap2["ok"] is True
    assert snap2["compared"] is True
    assert snap2["added"] == ["added.txt"]
    assert snap2["modified"] == ["keep.txt"]
    assert snap2["deleted"] == ["remove_me.txt"]

    # Motor mouse & keyboard dry_run=True (never moves real cursor or types)
    m_dry = sens.motor_mouse(action="click", x=120, y=240, dry_run=True)
    assert m_dry["ok"] is True
    assert m_dry["dry_run"] is True
    assert m_dry["executed"] is False

    k_dry = sens.motor_keyboard(action="type", text="hello world", dry_run=True)
    assert k_dry["ok"] is True
    assert k_dry["dry_run"] is True
    assert k_dry["executed"] is False
    assert k_dry["chars"] == 11

    # UniversalAdapter: env discover, auth status (zero secret leakage), portable registry
    env_info = adapter.universal_env_discover()
    assert env_info["ok"] is True
    assert env_info["python_executable"] == sys.executable

    dummy_secret = "DUMMY_SENSES_AUTH_SECRET_991122"
    monkeypatch.setenv("OPENAI_API_KEY", dummy_secret)
    auth = adapter.universal_auth_status(env_path=isolated_omni_env / ".env")
    assert auth["ok"] is True
    assert auth["provider_count"] == 10
    assert dummy_secret not in json.dumps(auth)

    reg = adapter.universal_portable_registry(output_path=tmp_path / "portable_registry.json")
    assert reg["ok"] is True
    assert reg["server_count"] == 5
    assert set(reg["server_names"]) == {
        "omni-gateway",
        "omni-harness",
        "omni-senses",
        "omni-commander",
        "omni-bridge",
    }
    assert (tmp_path / "portable_registry.json").is_file()


def test_senses_mcp_stdio_handshake_19_tools_and_cli(
    isolated_omni_env: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert len(senses_mcp.TOOL_DEFINITIONS) == 19

    server = senses_mcp.OmniSensesServer(omni_home=isolated_omni_env)
    requests = "\n".join(
        [
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}),
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {"name": "proprioception_telemetry", "arguments": {"top_n_processes": 3}},
                }
            ),
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {"name": "universal_env_discover", "arguments": {}},
                }
            ),
        ]
    ) + "\n"
    out_stream = io.BytesIO()
    rc = server.serve_stdio(in_stream=io.BytesIO(requests.encode("utf-8")), out_stream=out_stream)
    assert rc == 0

    lines = [ln for ln in out_stream.getvalue().decode("utf-8").splitlines() if ln.strip()]
    assert len(lines) == 4
    r_init, r_list, r_telem, r_env = [json.loads(ln) for ln in lines]

    assert r_init["result"]["protocolVersion"] == "2024-11-05"
    assert r_init["result"]["serverInfo"]["name"] == "omni-senses"
    assert len(r_list["result"]["tools"]) == 19

    telem_payload = json.loads(r_telem["result"]["content"][0]["text"])
    assert telem_payload["ok"] is True
    assert "cpu" in telem_payload

    env_payload = json.loads(r_env["result"]["content"][0]["text"])
    assert env_payload["ok"] is True
    assert env_payload["python_executable"] == sys.executable

    # CLI flags
    assert senses_mcp.main(["--list-tools", "--json"]) == 0
    cli_list = json.loads(capsys.readouterr().out)
    assert cli_list["tool_count"] == 19

    assert senses_mcp.main(["--doctor", "--json"]) == 0
    cli_doc = json.loads(capsys.readouterr().out)
    assert cli_doc["ok"] is True
    assert cli_doc["tool_count"] == 19


def test_optional_pillow_numpy_vision_diff_and_psutil_telemetry(
    tmp_path: Path, isolated_omni_env: Path
) -> None:
    Image = pytest.importorskip("PIL.Image")
    pytest.importorskip("numpy")
    pytest.importorskip("psutil")

    img_a = tmp_path / "a.png"
    img_b = tmp_path / "b.png"
    Image.new("RGB", (16, 16), color=(10, 20, 30)).save(img_a, format="PNG")
    Image.new("RGB", (16, 16), color=(200, 20, 30)).save(img_b, format="PNG")

    sens = sensory.SensoryEngine(omni_home=isolated_omni_env)
    same = sens.vision_diff(img_a, img_a)
    assert same["ok"] is True
    assert same["identical"] is True

    diff = sens.vision_diff(img_a, img_b, save_diff_path=tmp_path / "diff.png")
    assert diff["ok"] is True
    assert diff["identical"] is False
    assert diff["changed_pixel_ratio"] == 1.0
    assert (tmp_path / "diff.png").is_file()

    telem = sens.proprioception_telemetry(top_n_processes=3)
    assert telem["ok"] is True
    assert telem["psutil_available"] is True
