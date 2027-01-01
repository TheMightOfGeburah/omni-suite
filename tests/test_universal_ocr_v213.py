"""Tests for omni_suite.universal_ocr, remote HTTP MCP catalog wiring (Composio Connect),
Qualien composite QE gateway integration, and senses_mcp universal vision_ocr modes."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from omni_suite import catalog, mcp_profiles, senses_mcp, universal_ocr


def test_universal_ocr_lists_languages_and_detects_scripts() -> None:
    langs = universal_ocr.list_installed_ocr_languages()
    assert isinstance(langs, list) and len(langs) >= 1
    assert "eng" in langs
    scripts = universal_ocr.detect_scripts("Sonic 超次元生命体 λόγος גְּבוּרָה ألف ليلة")
    assert "latin" in scripts
    assert "japanese" in scripts
    assert "greek" in scripts
    assert "hebrew" in scripts
    assert "arabic" in scripts


def test_universal_ocr_all_directions_and_mcp_dispatch(tmp_path: Path) -> None:
    srv = senses_mcp.OmniSensesServer(omni_home=tmp_path)
    assert len(senses_mcp.TOOL_DEFINITIONS) == 19
    lang_res = srv.call_tool("vision_ocr", {"list_languages": True})
    assert lang_res["ok"] is True and "eng" in lang_res["languages"]

    pil_img = pytest.importorskip("PIL.Image")
    pil_draw = pytest.importorskip("PIL.ImageDraw")

    img_path = tmp_path / "sample_proof.png"
    im = pil_img.new("RGB", (900, 500), color=(255, 255, 255))
    draw = pil_draw.Draw(im)
    draw.text((40, 40), "SONIC MASTER LORE ARCHIVE TOP HEADER", fill=(0, 0, 0))
    draw.text((40, 380), "BOTTOM PROVENANCE CITATION SEGA", fill=(0, 0, 0))
    im.save(img_path)

    res = universal_ocr.inspect_image_all_directions(img_path, lang_profile="auto", deep_regions=True)
    assert res["ok"] is True
    assert res["width"] == 900 and res["height"] == 500
    assert "full" in res["ocr"] and "up_top" in res["ocr"] and "down_bottom" in res["ocr"]
    assert "left_side" in res["ocr"] and "right_side" in res["ocr"] and "center_focus" in res["ocr"]

    uni_res = srv.call_tool("vision_ocr", {"image_path": str(img_path), "mode": "all_directions"})
    assert uni_res["ok"] is True and uni_res["width"] == 900


def test_composio_remote_http_and_qualien_catalog_wiring(tmp_path: Path) -> None:
    # Verify both new entries exist and are discoverable via BM25 search
    comp = catalog.get_catalog_entry("composio-connect")
    qual = catalog.get_catalog_entry("qualien-mcp")
    assert comp["ok"] is True and comp["entry"]["install"]["url"] == "https://connect.composio.dev/mcp"
    assert qual["ok"] is True and qual["entry"]["install"]["args"] == ["-y", "qualien-mcp"]

    cfg_path = tmp_path / "mcp_config.json"
    w_comp = catalog.wire_catalog_entry("composio-connect", target="mcp_config", target_path=cfg_path)
    w_qual = catalog.wire_catalog_entry("qualien-mcp", target="mcp_config", target_path=cfg_path)
    assert w_comp["ok"] is True
    assert w_qual["ok"] is True

    written = json.loads(cfg_path.read_text(encoding="utf-8"))
    assert written["mcpServers"]["composio-connect"]["url"] == "https://connect.composio.dev/mcp"
    assert written["mcpServers"]["composio-connect"]["transport"] == "streamable-http"
    assert written["mcpServers"]["qualien-mcp"]["command"] == "npx"
    assert written["mcpServers"]["qualien-mcp"]["args"] == ["-y", "qualien-mcp"]

    assert "cross-device-remote" in mcp_profiles.DEFAULT_DOMAIN_PACKS
    assert "composio-connect" in mcp_profiles.DEFAULT_DOMAIN_PACKS["cross-device-remote"]["servers"]
    assert "qualien-mcp" in mcp_profiles.DEFAULT_DOMAIN_PACKS["cross-device-remote"]["servers"]


def test_ocr_quality_scoring_and_vision_llm_escalation_fallback(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    # Low-confidence boxes should flag needs_vision_llm_review
    q_low = universal_ocr.assess_ocr_quality(
        boxes=[{"text": "gl1tch", "conf": 42.0}, {"text": "f0nt", "conf": 51.0}, {"text": "ui", "conf": 55.0}],
        text="gl1tch f0nt ui",
        scripts=["latin"],
        lang_used="eng+jpn",
        width=800,
        height=600,
    )
    assert q_low["ocr_tier"] == "tesseract_fast_baseline"
    assert q_low["needs_vision_llm_review"] is True
    assert any("low_mean_confidence" in r for r in q_low["review_reasons"])

    # Clean high-confidence print should pass without review flag
    q_high = universal_ocr.assess_ocr_quality(
        boxes=[{"text": "Official", "conf": 95.0}, {"text": "SEGA", "conf": 94.0}, {"text": "Manual", "conf": 96.0}],
        text="Official SEGA Manual",
        scripts=["latin"],
        lang_used="eng+jpn",
        width=800,
        height=600,
    )
    assert q_high["needs_vision_llm_review"] is False
    assert q_high["review_reasons"] == []

    # Escalation with no API keys returns honest fallback (no PIL needed for escalate_to_vision_llm)
    dummy = tmp_path / "dummy.png"
    dummy.write_bytes(b"\x89PNG\r\n\x1a\n")
    esc = universal_ocr.escalate_to_vision_llm(dummy)
    assert esc["escalated"] is False
    assert esc["verified_by"] == "tesseract_baseline_only"

    if universal_ocr.Image is not None:
        img = tmp_path / "blank.png"
        universal_ocr.Image.new("RGB", (300, 300), color=(15, 15, 15)).save(img)
        res = universal_ocr.inspect_image_all_directions(img, escalate_vision_llm=True)
        assert res["ok"] is True
        assert res["quality"]["needs_vision_llm_review"] is True
        assert res["vision_llm_escalation"]["escalated"] is False
        assert res["vision_llm_escalation"]["verified_by"] == "tesseract_baseline_only"


def test_web_archive_fallback_capture_policies() -> None:
    from omni_suite import web_archive_fallback as waf

    p_x = waf.classify_capture_policy("https://x.com/SonicOfficialJP/status/123")
    assert p_x["policy"] == "manual_or_wayback_only"
    assert p_x["recommend_wayback"] is True

    p_fandom = waf.classify_capture_policy("https://sonic.fandom.com/wiki/Solaris")
    assert p_fandom["policy"] == "wayback_preferred_fallback"
    assert p_fandom["recommend_wayback"] is True

    p_open = waf.classify_capture_policy("https://plato.stanford.edu/entries/possible-worlds/")
    assert p_open["policy"] == "direct_open_web"
    assert p_open["recommend_wayback"] is False


def test_remote_bridge_http_auth_and_jsonrpc() -> None:
    import threading
    import urllib.error
    import urllib.request
    from omni_suite import remote_bridge

    srv = remote_bridge.create_server("127.0.0.1", 0, auth_token="test-secret-token")
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        # 1. Health endpoint works
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=5) as r:
            health = json.loads(r.read().decode("utf-8"))
        assert health["ok"] is True
        assert health["transport"] == "streamable-http"
        assert health["auth_required"] is True

        # 2. Missing Bearer token gets 401
        req_unauth = urllib.request.Request(
            f"http://127.0.0.1:{port}/mcp",
            data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        try:
            urllib.request.urlopen(req_unauth, timeout=5)
            assert False, "Expected HTTP 401 when Authorization header missing"
        except urllib.error.HTTPError as err:
            assert err.code == 401

        # 3. Valid Bearer token dispatches initialize & tools/list cleanly
        req_auth = urllib.request.Request(
            f"http://127.0.0.1:{port}/mcp",
            data=json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": "Bearer test-secret-token"},
        )
        with urllib.request.urlopen(req_auth, timeout=5) as r:
            body = json.loads(r.read().decode("utf-8"))
        names = [tool["name"] for tool in body["result"]["tools"]]
        assert "omni_inspect_media" in names
        assert "omni_web_archive_resolve" in names
    finally:
        srv.shutdown()
        srv.server_close()

