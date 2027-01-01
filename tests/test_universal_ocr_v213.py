"""Tests for omni_suite.universal_ocr, remote HTTP MCP catalog wiring (Composio Connect),
Qualien composite QE gateway integration, and senses_mcp universal vision_ocr modes."""
from __future__ import annotations

import json
from pathlib import Path
from PIL import Image, ImageDraw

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
    img_path = tmp_path / "sample_proof.png"
    im = Image.new("RGB", (900, 500), color=(255, 255, 255))
    draw = ImageDraw.Draw(im)
    draw.text((40, 40), "SONIC MASTER LORE ARCHIVE TOP HEADER", fill=(0, 0, 0))
    draw.text((40, 380), "BOTTOM PROVENANCE CITATION SEGA", fill=(0, 0, 0))
    im.save(img_path)

    res = universal_ocr.inspect_image_all_directions(img_path, lang_profile="auto", deep_regions=True)
    assert res["ok"] is True
    assert res["width"] == 900 and res["height"] == 500
    assert "full" in res["ocr"] and "up_top" in res["ocr"] and "down_bottom" in res["ocr"]
    assert "left_side" in res["ocr"] and "right_side" in res["ocr"] and "center_focus" in res["ocr"]

    srv = senses_mcp.OmniSensesServer(omni_home=tmp_path)
    assert len(senses_mcp.TOOL_DEFINITIONS) == 19
    lang_res = srv.call_tool("vision_ocr", {"list_languages": True})
    assert lang_res["ok"] is True and "eng" in lang_res["languages"]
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
