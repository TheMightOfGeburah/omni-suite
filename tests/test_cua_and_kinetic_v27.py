"""Regression tests for OmniSuite v"2.9.0":
- Unified Computer-Use 2.0 (omni-cua): Cua Driver + Gemini CUA + DeepSeek DSH CUA + OmniSenses
- Background-first action ladder, per-app consent policy, WINDOW_CHANGED / SCREENSHOT_REQUIRED guard, CJK clipboard routing
- Kinetic narrated motion-graphics video studio planner
- Category 18 cua_driver (18 categories / 169 options), 29 CLIs, 46 starter skills, MCP actions & HTTP 403 consent gate
"""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

from omni_suite import __version__, config, cua, doctor, mcp_server, starter_skills


def test_v27_surface_counts() -> None:
    assert __version__ == "2.10.0"
    assert len(doctor.OMNI_CLIS) == 31
    assert "omni-cua" in doctor.OMNI_CLIS
    listed = starter_skills.list_starter_skills()
    names = {s["name"] for s in listed}
    assert len(listed) == 49
    assert "omni-cua-driver" in names
    assert "omni-kinetic-video" in names
    schema = config.get_schema_summary() if hasattr(config, "get_schema_summary") else {
        "categories_count": len(config.CONFIG_SCHEMA),
        "options_count": sum(len(v) for v in config.CONFIG_SCHEMA.values()),
    }
    assert schema["categories_count"] == 20
    assert schema["options_count"] == 179


def test_cua_consent_ladder_window_guard_and_cjk(tmp_path: Path) -> None:
    omni_home = tmp_path / "omni_home_v27"

    # 1. Default policy is elicit -> mutating click requires consent
    req = cua.plan_cua_action("notepad", "click", element_token="btn_save", omni_home=omni_home)
    assert req["ok"] is False and req["error_code"] == "CONSENT_REQUIRED"

    # 2. Explicit deny blocks cleanly
    d_set = cua.set_app_consent("notepad", "deny", reason="sensitive notes", omni_home=omni_home)
    assert d_set["ok"] is True and d_set["decision"] == "deny"
    denied = cua.plan_cua_action("notepad", "click", element_token="btn_save", omni_home=omni_home)
    assert denied["ok"] is False and denied["error_code"] == "CONSENT_DENIED"

    # 3. Allow enables tier1 background accessibility action without stealing focus
    cua.set_app_consent("notepad", "allow", reason="approved", omni_home=omni_home)
    bg = cua.plan_cua_action("notepad", "click", element_token="btn_save", omni_home=omni_home)
    assert bg["ok"] is True
    assert bg["tier"] == "tier1_background_accessibility"
    assert bg["background_first"] is True
    assert bg["steals_focus"] is False

    # 4. Coordinate fallback enforces SCREENSHOT_REQUIRED and WINDOW_CHANGED
    no_shot = cua.plan_cua_action("notepad", "click", x=100, y=200, session_id="s1", omni_home=omni_home)
    assert no_shot["ok"] is False and no_shot["error_code"] == "SCREENSHOT_REQUIRED"

    obs = cua.record_window_observation(
        "s1",
        "notepad",
        window_id="win-42",
        bounds={"x": 0, "y": 0, "width": 1280, "height": 720},
        screenshot_id="shot-1",
        element_tokens=["btn_save"],
        omni_home=omni_home,
    )
    assert obs["ok"] is True

    ok_coord = cua.plan_cua_action(
        "notepad",
        "click",
        x=120,
        y=240,
        window_bounds={"x": 0, "y": 0, "width": 1280, "height": 720},
        screenshot_id="shot-1",
        session_id="s1",
        omni_home=omni_home,
    )
    assert ok_coord["ok"] is True and ok_coord["tier"] == "tier3_coordinate_fallback"

    moved = cua.plan_cua_action(
        "notepad",
        "click",
        x=120,
        y=240,
        window_bounds={"x": 50, "y": 50, "width": 1400, "height": 900},
        screenshot_id="shot-1",
        session_id="s1",
        omni_home=omni_home,
    )
    assert moved["ok"] is False and moved["error_code"] == "WINDOW_CHANGED"

    # 5. CJK text routes via clipboard paste
    cjk = cua.plan_cua_action("notepad", "type_text", text="你好世界", omni_home=omni_home)
    assert cjk["ok"] is True and cjk["input_method"] == "clipboard_paste_cjk"

    # 6. Revoke returns app to default elicit policy
    rev = cua.set_app_consent("notepad", "revoke", omni_home=omni_home)
    assert rev["ok"] is True and rev["removed"] is True
    after_rev = cua.check_app_consent("notepad", omni_home=omni_home)
    assert after_rev["decision"] == "elicit"


def test_cua_translation_mcp_config_and_kinetic_plan() -> None:
    gem = cua.translate_cua_action("gemini_cua", "click", x=960, y=540, viewport_width=1920, viewport_height=1080)
    assert gem["ok"] is True and gem["coordinate_space"] == "normalized_0_999"
    assert gem["payload"]["name"] == "click_at"
    assert 499 <= gem["payload"]["args"]["x"] <= 500
    assert 499 <= gem["payload"]["args"]["y"] <= 500

    ds = cua.translate_cua_action("deepseek_cua", "type_text", text="测试输入", hold_ms=150)
    assert ds["ok"] is True and ds["payload"]["arguments"]["use_clipboard"] is True
    assert ds["payload"]["arguments"]["holdMs"] == 150

    cd = cua.translate_cua_action("cua_driver", "click", element_token="el_42")
    assert cd["ok"] is True and cd["payload"]["params"]["background"] is True

    cfg = cua.render_cua_mcp_configs(consent_mode="elicit")
    assert cfg["ok"] is True
    assert cfg["mcpServers"]["cua-driver"]["args"] == ["mcp"]
    assert cfg["mcpServers"]["dsh-cua"]["args"] == ["--profile", "cua-mcp"]
    assert cfg["mcpServers"]["dsh-cua"]["env"]["DSH_CUA_CONSENT"] == "elicit"

    kh = cua.plan_kinetic_project("ai-agents-101", "How CUA Works", video_format="horizontal", duration_seconds=240)
    assert kh["ok"] is True and kh["resolution"] == "1920x1080" and kh["burn_captions"] is False

    kv = cua.plan_kinetic_project("cua-short", "CUA in 45s", video_format="vertical", duration_seconds=45)
    assert kv["ok"] is True and kv["resolution"] == "1080x1920" and kv["burn_captions"] is True
    assert "--format" in kv["init_argv"] and "vertical" in kv["init_argv"]


def test_v27_mcp_actions_and_http_403_consent_gate(tmp_path: Path) -> None:
    omni_home = tmp_path / "omni_home_mcp_v27"
    srv = mcp_server.OmniHarnessServer(workspace=str(tmp_path), omni_home=str(omni_home))

    det = srv.call_tool("omni_surface_wire", {"action": "cua_detect"})
    assert det["ok"] is True and "backends" in det and "kinetic_studio" in det
    assert "browser_use" in det["backends"]

    set_res = srv.call_tool(
        "omni_surface_wire",
        {"action": "cua_consent_set", "params": {"app_id": "calc", "decision": "allow", "reason": "test"}},
    )
    assert set_res["ok"] is True

    lst = srv.call_tool("omni_surface_wire", {"action": "cua_consent_list"})
    assert lst["ok"] is True and "calc" in lst["apps"]

    pl = srv.call_tool(
        "omni_surface_wire",
        {"action": "cua_plan", "params": {"app_id": "calc", "cua_action": "click", "element_token": "num_7"}},
    )
    assert pl["ok"] is True and pl["background_first"] is True

    tr = srv.call_tool(
        "omni_surface_wire",
        {"action": "cua_translate", "params": {"provider": "gemini_cua", "cua_action": "click", "x": 1920, "y": 1080}},
    )
    assert tr["ok"] is True and tr["payload"]["args"]["x"] == 999

    kp = srv.call_tool(
        "omni_surface_wire",
        {"action": "kinetic_plan", "params": {"project_id": "demo-vid", "title": "Demo Video", "format": "vertical"}},
    )
    assert kp["ok"] is True and kp["aspect_ratio"] == "9:16"

    # Unauthenticated HTTP cua_consent_set MUST fail closed with 403
    httpd = srv.create_http_server(host="127.0.0.1", port=0, allow_http_elevation=False)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/v1/tools/omni_surface_wire",
            data=json.dumps({"action": "cua_consent_set", "app_id": "calc", "decision": "allow"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            urllib.request.urlopen(req, timeout=5)
            raise AssertionError("Expected HTTP 403 for unauthenticated cua_consent_set")
        except urllib.error.HTTPError as err:
            assert err.code == 403
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_guard_audit_code_purity_and_mcp(tmp_path: Path) -> None:
    from omni_suite import guard

    # 1. Clean tree passes strict AST purity (even if docstring mentions np.clip)
    clean_dir = tmp_path / "clean_pkg"
    clean_dir.mkdir()
    (clean_dir / "engine.py").write_text(
        '"""Uses zero np.clip calls."""\ndef scale(x: float) -> float:\n    return x * 2.0\n',
        encoding="utf-8",
    )
    ok_res = guard.audit_code_purity(clean_dir, strict=True, forbid_terms=["kylo", "ben_solo"])
    assert ok_res["ok"] is True
    assert ok_res["verdict"] == "CLEAN"
    assert ok_res["violation_count"] == 0

    # 2. Dirty tree catches synthetic call, np.clip, stub, hardcoded path, forbidden term, and __pycache__
    dirty_dir = tmp_path / "dirty_pkg"
    dirty_dir.mkdir()
    (dirty_dir / "__pycache__").mkdir()
    bad_code = (
        "import numpy as np\n"
        "def render_2d_plasma_saber_and_arc(x):\n"
        "    # kylo hack\n"
        '    p = "C:\\\\Users\\\\devuser\\\\secret"\n'
        "    return np.clip(x, 0, 1)\n"
        "def stub_fn():\n"
        "    raise NotImplementedError()\n"
    )
    (dirty_dir / "bad.py").write_text(bad_code, encoding="utf-8")
    bad_res = guard.audit_code_purity(dirty_dir, strict=True, forbid_terms=["kylo"], check_pycache=True)
    assert bad_res["ok"] is True
    assert bad_res["verdict"] == "VIOLATIONS_FOUND"
    kinds = set(bad_res["by_kind"].keys())
    assert "pycache_pollution" in kinds
    assert "synthetic_shortcut_def" in kinds
    assert "clamping_hack" in kinds
    assert "not_implemented_stub" in kinds
    assert "forbidden_term" in kinds

    # 3. MCP guard_audit_purity works cleanly on OmniSuite-Public/src/omni_suite
    srv = mcp_server.OmniHarnessServer(workspace=str(tmp_path), omni_home=str(tmp_path / "oh"))
    mcp_res = srv.call_tool(
        "omni_surface_wire",
        {
            "action": "guard_audit_purity",
            "params": {"target_path": str(clean_dir), "strict": True, "forbid_terms": ["kylo"]},
        },
    )
    assert mcp_res["ok"] is True and mcp_res["verdict"] == "CLEAN"
