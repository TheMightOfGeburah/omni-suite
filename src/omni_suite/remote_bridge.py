"""Remote Streamable HTTP MCP Bridge for Cross-Device AI Clients (Mobile, Tablet, Web & Desktop).

Part of TheMightOfGeburah/omni-suite (v2.13.1+).

Why this exists (honest cross-device architecture):
  - Mobile/tablet AI clients (iOS, Android, iPad, Chromebook, web chat) cannot execute local
    stdio binaries (`npx qualien-mcp`, local Tesseract 16-language OCR, PyMuPDF, or headless
    Playwright browsers) directly on-device.
  - Hosting this lightweight HTTP JSON-RPC MCP gateway on a single remote Linux devbox, VPS,
    Docker container, or Cloud Run instance lets ANY mobile/tablet/web AI client invoke
    Omni-Suite's OCR, PDF inspection, and Wayback archival tools over HTTPS alongside
    remote MCPs like Composio Connect (`https://connect.composio.dev/mcp`).

Run locally or in Docker:
    OMNI_REMOTE_BRIDGE_TOKEN="<strong-random-token>" \\
    python -m omni_suite.remote_bridge --host 0.0.0.0 --port 8765
"""
from __future__ import annotations

import argparse
import hmac
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from omni_suite.universal_ocr import (
    inspect_any_media,
    list_installed_ocr_languages,
)
from omni_suite.web_archive_fallback import (
    classify_capture_policy,
    lookup_wayback_snapshot,
)

SERVER_INFO = {
    "name": "omni-suite-remote-bridge",
    "version": "2.13.1",
}

TOOLS: list[dict[str, Any]] = [
    {
        "name": "omni_list_ocr_languages",
        "description": "List all Tesseract language packs installed on the remote Omni-Suite host.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "omni_inspect_media",
        "description": (
            "Run 16-language Tesseract baseline OCR (with confidence scoring & needs_vision_llm_review flag) "
            "or PyMuPDF front-to-back inspection on a host-accessible image/PDF/text path."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Path to image, PDF, or text file on the remote host."},
                "lang_profile": {"type": "string", "default": "auto"},
            },
            "required": ["path"],
        },
    },
    {
        "name": "omni_web_archive_resolve",
        "description": (
            "Classify a URL's automated capture policy (open web vs. login-walled/bot-gated) "
            "and optionally look up an official Wayback Machine archival snapshot without bypassing bot checks."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {"type": "string"},
                "lookup_wayback": {"type": "boolean", "default": True},
            },
            "required": ["url"],
        },
    },
]


def dispatch_jsonrpc(payload: dict[str, Any]) -> dict[str, Any]:
    req_id = payload.get("id")
    method = payload.get("method", "")
    params = payload.get("params") or {}

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2025-03-26",
                "serverInfo": SERVER_INFO,
                "capabilities": {"tools": {}},
            },
        }
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}}
    if method == "tools/call":
        name = params.get("name", "")
        args = params.get("arguments") or {}
        if name == "omni_list_ocr_languages":
            out = {"languages": list_installed_ocr_languages()}
        elif name == "omni_inspect_media":
            out = inspect_any_media(args.get("path", ""), lang_profile=args.get("lang_profile", "auto"))
        elif name == "omni_web_archive_resolve":
            url = args.get("url", "")
            out = lookup_wayback_snapshot(url) if args.get("lookup_wayback", True) else classify_capture_policy(url)
        else:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"Unknown tool: {name}"},
            }
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}]},
        }
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Unsupported method: {method}"},
    }


def make_handler(auth_token: str | None = None):
    class OmniRemoteMCPHandler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            return

        def _send_json(self, code: int, obj: dict[str, Any]) -> None:
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _authorized(self) -> bool:
            if not auth_token:
                return True
            hdr = self.headers.get("Authorization", "")
            expected = f"Bearer {auth_token}"
            return hmac.compare_digest(hdr, expected)

        def do_GET(self) -> None:
            if self.path in ("/", "/health"):
                self._send_json(200, {
                    "ok": True,
                    "server": SERVER_INFO,
                    "transport": "streamable-http",
                    "auth_required": bool(auth_token),
                    "ocr_languages_count": len(list_installed_ocr_languages()),
                    "tools": [t["name"] for t in TOOLS],
                })
                return
            self._send_json(404, {"ok": False, "error": "Not found"})

        def do_POST(self) -> None:
            if self.path not in ("/mcp", "/"):
                self._send_json(404, {"ok": False, "error": "Use POST /mcp"})
                return
            if not self._authorized():
                self._send_json(401, {"ok": False, "error": "Unauthorized: invalid or missing Bearer token"})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(min(length, 2_000_000))
                payload = json.loads(raw.decode("utf-8"))
            except Exception as e:
                self._send_json(400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(e)}})
                return
            self._send_json(200, dispatch_jsonrpc(payload))

    return OmniRemoteMCPHandler


def create_server(host: str = "127.0.0.1", port: int = 8765, auth_token: str | None = None) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), make_handler(auth_token))


def main() -> int:
    ap = argparse.ArgumentParser(description="Omni-Suite Remote Streamable HTTP MCP Bridge")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    args = ap.parse_args()
    token = os.environ.get("OMNI_REMOTE_BRIDGE_TOKEN", "").strip() or None
    srv = create_server(args.host, args.port, auth_token=token)
    print(f"Omni-Suite Remote MCP Bridge v2.13.1 listening on http://{args.host}:{args.port}/mcp (auth={'on' if token else 'off'})", flush=True)
    srv.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
