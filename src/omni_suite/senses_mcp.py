"""Portable Multi-Sensory & Universal Adapter MCP Server (``omni-senses``).

Exposes 19 cross-platform sensory, motor, telemetry, universal-adapter, and LCU
computer-use tools over stdio JSON-RPC 2.0 MCP (``PROTOCOL_VERSION = "2024-11-05"``)
using pure Python >=3.10 standard library core with lazy optional dependency fallbacks.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, BinaryIO, Dict, List, Optional, Sequence, Union

from . import __version__, configure_utf8_stdio, get_omni_home
from .decoupled import lcu_computer_use
from .sensory import SensoryEngine, UniversalAdapter
from .universal_ocr import (
    inspect_any_media,
    inspect_image_all_directions,
    inspect_pdf_front_to_back,
    list_installed_ocr_languages,
)

PROTOCOL_VERSION = "2024-11-05"

TOOL_DEFINITIONS: List[Dict[str, Any]] = [
    {
        "name": "vision_capture",
        "description": "Capture screen, monitor, region, or window screenshot with SHA-256 and perceptual dHash.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "monitor": {"type": "integer", "default": 1},
                "region": {"type": ["object", "array"]},
                "window_title": {"type": "string"},
                "return_base64": {"type": "boolean", "default": False},
                "output_path": {"type": "string"},
                "max_width": {"type": "integer"},
            },
        },
    },
    {
        "name": "vision_ocr",
        "description": "Extract visible text from any image, PDF, GIF, or live screen across 17+ languages (EN, JP horizontal/vertical, Greek, Hebrew, Arabic, Latin, CJK, Cyrillic, EU) with OSD rotation correction and 6-direction forensic region scanning.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "image_path": {"type": "string"},
                "monitor": {"type": "integer", "default": 1},
                "window_title": {"type": "string"},
                "region": {"type": ["object", "array"]},
                "mode": {
                    "type": "string",
                    "enum": ["standard", "universal", "all_directions", "pdf_front_to_back"],
                    "default": "standard",
                },
                "lang_profile": {"type": "string", "default": "auto"},
                "list_languages": {"type": "boolean", "default": False},
            },
        },
    },
    {
        "name": "vision_ui_tree",
        "description": "Inspect the OS accessibility / Win32 control hierarchy of the foreground or named window.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "window_title": {"type": "string"},
                "max_depth": {"type": "integer", "default": 4},
                "max_elements": {"type": "integer", "default": 150},
            },
        },
    },
    {
        "name": "vision_diff",
        "description": "Compare two images (or an image against live screen) and compute MSE, PSNR, changed ratio, and bbox.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "image_a": {"type": "string"},
                "image_b": {"type": "string"},
                "threshold": {"type": "number", "default": 15.0},
                "save_diff_path": {"type": "string"},
            },
            "required": ["image_a"],
        },
    },
    {
        "name": "vision_webcam",
        "description": "Capture a frame from a local webcam via optional OpenCV.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "device_index": {"type": "integer", "default": 0},
                "return_base64": {"type": "boolean", "default": False},
                "output_path": {"type": "string"},
            },
        },
    },
    {
        "name": "audio_devices",
        "description": "List available audio input, output, and loopback devices.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "audio_listen",
        "description": "Listen to loopback/microphone audio or analyze a WAV file for RMS, dBFS, and spectral telemetry.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "duration_s": {"type": "number", "default": 1.0},
                "loopback": {"type": "boolean", "default": True},
                "device_index": {"type": "integer"},
                "wav_input_path": {"type": "string"},
            },
        },
    },
    {
        "name": "motor_mouse",
        "description": "Inspect cursor position or perform mouse move, click, drag, or scroll (supports dry_run).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "default": "status"},
                "x": {"type": "integer"},
                "y": {"type": "integer"},
                "button": {"type": "string", "default": "left"},
                "clicks": {"type": "integer", "default": 1},
                "dx": {"type": "integer", "default": 0},
                "dy": {"type": "integer", "default": 0},
                "dry_run": {"type": "boolean", "default": False},
            },
        },
    },
    {
        "name": "motor_keyboard",
        "description": "Type text, press keys, or invoke hotkeys (supports dry_run).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "default": "type"},
                "text": {"type": "string", "default": ""},
                "keys": {"type": ["array", "string"]},
                "dry_run": {"type": "boolean", "default": False},
            },
        },
    },
    {
        "name": "motor_window",
        "description": "List, inspect active, focus, resize, minimize, maximize, restore, or close desktop windows.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "default": "list"},
                "title": {"type": "string"},
                "x": {"type": "integer"},
                "y": {"type": "integer"},
                "width": {"type": "integer"},
                "height": {"type": "integer"},
                "dry_run": {"type": "boolean", "default": False},
            },
        },
    },
    {
        "name": "motor_clipboard",
        "description": "Read or write the system clipboard text (supports dry_run for writes).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "default": "read"},
                "text": {"type": "string"},
                "dry_run": {"type": "boolean", "default": False},
            },
        },
    },
    {
        "name": "proprioception_telemetry",
        "description": "Report CPU, memory, disk, OS platform, and optional process telemetry (headless stdlib core).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "top_n_processes": {"type": "integer", "default": 10},
            },
        },
    },
    {
        "name": "magnetoreception_network",
        "description": "Inspect network interfaces, listening ports (when psutil available), and TCP port latency probes.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "probe_hosts": {"type": "array", "items": {"type": "string"}},
                "ports": {"type": "array", "items": {"type": "integer"}},
                "timeout_s": {"type": "number", "default": 0.5},
            },
        },
    },
    {
        "name": "filesystem_watch_snapshot",
        "description": "Take a stateful directory snapshot under $OMNI_HOME/state/fs_snapshots/ and report added/modified/deleted files.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "snapshot_name": {"type": "string", "default": "default"},
                "compare": {"type": "boolean", "default": True},
                "max_files": {"type": "integer", "default": 2000},
            },
            "required": ["path"],
        },
    },
    {
        "name": "universal_env_discover",
        "description": "Discover OS platform, Python runtime, display state, and installed AI/dev CLIs on PATH.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "universal_auth_status",
        "description": "Inspect masked auth/provider readiness across Omni Suite's 10 providers and local CLI sessions (zero raw keys).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "env_path": {"type": "string"},
            },
        },
    },
    {
        "name": "universal_complete",
        "description": "Route a prompt through Omni Suite's multi-provider router (supports dry_run).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string"},
                "provider": {"type": "string", "default": "auto"},
                "model": {"type": "string"},
                "system": {"type": "string"},
                "dry_run": {"type": "boolean", "default": False},
                "env_path": {"type": "string"},
                "timeout": {"type": "integer", "default": 30},
                "max_tokens": {"type": "integer", "default": 1024},
            },
            "required": ["prompt"],
        },
    },
    {
        "name": "universal_portable_registry",
        "description": "Generate a portable cross-platform MCP registry covering the 5 built-in Omni Suite MCP servers.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "output_path": {"type": "string"},
            },
        },
    },
    {
        "name": "lcu_computer_use",
        "description": "Portable LCU computer-use dispatcher: doctor, scale_coordinates, screenshot_som, screenshot, ocr, ui_tree, click, type, hotkey, window_list, clipboard.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "default": "doctor"},
                "params": {"type": "object", "default": {}},
            },
        },
    },
]


class OmniSensesServer:
    """In-process dispatcher and stdio JSON-RPC 2.0 MCP server for ``omni-senses``."""

    def __init__(self, omni_home: Optional[Union[str, Path]] = None) -> None:
        self.omni_home = (
            Path(omni_home).expanduser().resolve() if omni_home is not None else get_omni_home().resolve()
        )
        self.sensory = SensoryEngine(omni_home=self.omni_home)
        self.adapter = UniversalAdapter(omni_home=self.omni_home)

    def call_tool(self, name: str, arguments: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        args = dict(arguments or {})

        if name == "vision_capture":
            return self.sensory.vision_capture(
                monitor=int(args.get("monitor", 1)),
                region=args.get("region"),
                window_title=args.get("window_title"),
                return_base64=bool(args.get("return_base64", args.get("include_base64", False))),
                output_path=args.get("output_path", args.get("save_path")),
                max_width=args.get("max_width"),
            )
        if name == "vision_ocr":
            if bool(args.get("list_languages", False)):
                return {"ok": True, "languages": list_installed_ocr_languages()}
            mode = str(args.get("mode", "standard")).strip().lower()
            img_path = args.get("image_path")
            lang_prof = str(args.get("lang_profile", "auto"))
            if img_path and mode == "pdf_front_to_back":
                return inspect_pdf_front_to_back(str(img_path))
            if img_path and mode == "all_directions":
                return inspect_image_all_directions(str(img_path), lang_profile=lang_prof, deep_regions=True)
            if img_path and mode == "universal":
                return inspect_any_media(str(img_path), lang_profile=lang_prof)
            return self.sensory.vision_ocr(
                image_path=img_path,
                monitor=int(args.get("monitor", 1)),
                window_title=args.get("window_title"),
                region=args.get("region"),
            )
        if name == "vision_ui_tree":
            return self.sensory.vision_ui_tree(
                window_title=args.get("window_title"),
                max_depth=int(args.get("max_depth", 4)),
                max_elements=int(args.get("max_elements", args.get("max_nodes", 150))),
            )
        if name == "vision_diff":
            return self.sensory.vision_diff(
                image_a=str(args.get("image_a") or args.get("image_a_path") or ""),
                image_b=args.get("image_b", args.get("image_b_path")),
                threshold=float(args.get("threshold", 15.0)),
                save_diff_path=args.get("save_diff_path"),
            )
        if name == "vision_webcam":
            idx = args.get("device_index", args.get("camera_index", 0))
            return self.sensory.vision_webcam(
                device_index=int(idx if idx is not None else 0),
                return_base64=bool(args.get("return_base64", args.get("include_base64", False))),
                output_path=args.get("output_path", args.get("save_path")),
            )
        if name == "audio_devices":
            return self.sensory.audio_devices()
        if name == "audio_listen":
            dur = args.get("duration_s", args.get("duration_sec", 1.0))
            loopback = args.get("loopback")
            if loopback is None:
                loopback = str(args.get("source", "loopback")).strip().lower() != "mic"
            return self.sensory.audio_listen(
                duration_s=float(dur if dur is not None else 1.0),
                loopback=bool(loopback),
                device_index=args.get("device_index"),
                wav_input_path=args.get("wav_input_path"),
            )
        if name == "motor_mouse":
            dy_val = args.get("dy", args.get("scroll_amount", 0))
            return self.sensory.motor_mouse(
                action=str(args.get("action", "status")),
                x=args.get("x"),
                y=args.get("y"),
                button=str(args.get("button", "left")),
                clicks=int(args.get("clicks", 1)),
                dx=int(args.get("dx", 0)),
                dy=int(dy_val if dy_val is not None else 0),
                dry_run=bool(args.get("dry_run", False)),
            )
        if name == "motor_keyboard":
            return self.sensory.motor_keyboard(
                action=str(args.get("action", "type")),
                text=str(args.get("text") or ""),
                keys=args.get("keys"),
                dry_run=bool(args.get("dry_run", False)),
            )
        if name == "motor_window":
            return self.sensory.motor_window(
                action=str(args.get("action", "list")),
                title=args.get("title", args.get("title_query")),
                x=args.get("x"),
                y=args.get("y"),
                width=args.get("width"),
                height=args.get("height"),
                dry_run=bool(args.get("dry_run", False)),
            )
        if name == "motor_clipboard":
            return self.sensory.motor_clipboard(
                action=str(args.get("action", "read")),
                text=args.get("text"),
                dry_run=bool(args.get("dry_run", False)),
            )
        if name == "proprioception_telemetry":
            return self.sensory.proprioception_telemetry(
                top_n_processes=int(args.get("top_n_processes", 10)),
            )
        if name == "magnetoreception_network":
            return self.sensory.magnetoreception_network(
                probe_hosts=args.get("probe_hosts", args.get("check_hosts")),
                ports=args.get("ports"),
                timeout_s=float(args.get("timeout_s", 0.5)),
            )
        if name == "filesystem_watch_snapshot":
            target_dir = args.get("path", args.get("directory"))
            if not target_dir:
                return {"ok": False, "error": "'path' is required for filesystem_watch_snapshot"}
            return self.sensory.filesystem_watch_snapshot(
                path=str(target_dir),
                snapshot_name=str(args.get("snapshot_name", args.get("snapshot_id", "default"))),
                compare=bool(args.get("compare", True)),
                max_files=int(args.get("max_files", 2000)),
            )
        if name == "universal_env_discover":
            return self.adapter.universal_env_discover()
        if name == "universal_auth_status":
            return self.adapter.universal_auth_status(env_path=args.get("env_path"))
        if name == "universal_complete":
            return self.adapter.universal_complete(
                prompt=str(args.get("prompt") or ""),
                provider=str(args.get("provider", args.get("preferred_provider", "auto"))),
                model=args.get("model"),
                system=args.get("system", args.get("system_prompt")),
                dry_run=bool(args.get("dry_run", False)),
                env_path=args.get("env_path"),
                timeout=int(args.get("timeout", args.get("timeout_sec", 30))),
                max_tokens=int(args.get("max_tokens", 1024)),
            )
        if name == "universal_portable_registry":
            return self.adapter.universal_portable_registry(
                output_path=args.get("output_path", args.get("write_to_path")),
            )
        if name == "lcu_computer_use":
            action = str(args.get("action", "doctor"))
            params = args.get("params")
            if not isinstance(params, dict):
                params = {k: v for k, v in args.items() if k != "action"}
            return lcu_computer_use(action=action, params=params, sensory=self.sensory)

        return {"ok": False, "error": f"Unknown tool '{name}'"}

    def doctor(self) -> Dict[str, Any]:
        """Return diagnostic readiness for ``omni-senses``."""
        return {
            "ok": True,
            "server": "omni-senses",
            "version": __version__,
            "protocol_version": PROTOCOL_VERSION,
            "omni_home": str(self.omni_home),
            "tool_count": len(TOOL_DEFINITIONS),
            "lcu": lcu_computer_use("doctor", sensory=self.sensory),
            "environment": self.adapter.universal_env_discover(),
        }

    def handle_jsonrpc(self, message: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        req_id = message.get("id")
        method = str(message.get("method", ""))
        params = message.get("params") if isinstance(message.get("params"), dict) else {}

        if method.startswith("notifications/") or (req_id is None and method == "initialized"):
            return None

        try:
            if method == "initialize":
                result: Dict[str, Any] = {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "omni-senses", "version": __version__},
                }
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": TOOL_DEFINITIONS}
            elif method == "resources/list":
                result = {"resources": []}
            elif method == "prompts/list":
                result = {"prompts": []}
            elif method == "tools/call":
                p_dict: Dict[str, Any] = params if isinstance(params, dict) else {}
                tname = str(p_dict.get("name", ""))
                _raw_targs = p_dict.get("arguments")
                targs: Dict[str, Any] = _raw_targs if isinstance(_raw_targs, dict) else {}
                payload = self.call_tool(tname, targs)
                content: List[Dict[str, Any]] = []
                b64_png = payload.get("base64_png") or payload.get("base64")
                if b64_png and (targs.get("return_base64") or targs.get("include_base64")):
                    summary = {k: v for k, v in payload.items() if k not in ("base64", "base64_png")}
                    content.append({"type": "text", "text": json.dumps(summary, indent=2, ensure_ascii=False)})
                    content.append({"type": "image", "data": str(b64_png), "mimeType": "image/png"})
                else:
                    content.append({"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)})
                result = {
                    "content": content,
                    "isError": not bool(payload.get("ok", True)),
                }
            else:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"Method not found: {method}"},
                }
            return {"jsonrpc": "2.0", "id": req_id, "result": result}
        except Exception as exc:
            return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32000, "message": str(exc)}}

    def serve_stdio(
        self,
        in_stream: Optional[BinaryIO] = None,
        out_stream: Optional[BinaryIO] = None,
    ) -> int:
        reader = in_stream or sys.stdin.buffer
        writer = out_stream or sys.stdout.buffer
        while True:
            line = reader.readline()
            if not line:
                break
            stripped = line.strip()
            if not stripped:
                continue
            use_cl = False
            if stripped.lower().startswith(b"content-length:"):
                use_cl = True
                length = int(stripped.split(b":", 1)[1].strip())
                while True:
                    hdr = reader.readline()
                    if not hdr or hdr in (b"\r\n", b"\n"):
                        break
                raw_body = reader.read(length)
            else:
                raw_body = stripped
            try:
                msg = json.loads(raw_body.decode("utf-8", errors="replace"))
            except json.JSONDecodeError:
                err = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
                self._emit(writer, err, use_cl)
                continue
            if not isinstance(msg, dict):
                continue
            resp = self.handle_jsonrpc(msg)
            if resp is not None:
                self._emit(writer, resp, use_cl)
        return 0

    @staticmethod
    def _emit(writer: BinaryIO, payload: Dict[str, Any], use_cl: bool) -> None:
        encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        if use_cl:
            writer.write(f"Content-Length: {len(encoded)}\r\n\r\n".encode("ascii") + encoded)
        else:
            writer.write(encoded + b"\n")
        writer.flush()


def main(argv: Optional[Sequence[str]] = None) -> int:
    configure_utf8_stdio()
    parser = argparse.ArgumentParser(
        prog="omni-senses",
        description="Omni Suite Multi-Sensory & Universal Adapter MCP Server",
    )
    parser.add_argument("--stdio", action="store_true", help="Run JSON-RPC 2.0 MCP server over stdio (default).")
    parser.add_argument("--list-tools", action="store_true", help="List all registered MCP tools and exit.")
    parser.add_argument("--doctor", action="store_true", help="Run sensory & environment readiness diagnostics and exit.")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output for --list-tools or --doctor.")
    parser.add_argument("--omni-home", default=None, help="Optional OMNI_HOME override path.")
    args = parser.parse_args(argv)

    server = OmniSensesServer(omni_home=args.omni_home)

    if args.list_tools:
        if args.as_json:
            print(json.dumps({"ok": True, "tool_count": len(TOOL_DEFINITIONS), "tools": TOOL_DEFINITIONS}, indent=2))
        else:
            print(f"omni-senses ({len(TOOL_DEFINITIONS)} tools):")
            for tool in TOOL_DEFINITIONS:
                print(f"  - {tool['name']}: {tool['description']}")
        return 0

    if args.doctor:
        report = server.doctor()
        if args.as_json:
            print(json.dumps(report, indent=2, ensure_ascii=False))
        else:
            caps = report["lcu"]["vision_capabilities"]
            print(
                f"omni-senses {report['version']} | OS: {caps['os_name']} ({caps['platform']}) | "
                f"Headless: {caps['headless']} | Tools: {report['tool_count']}"
            )
            print(f"  Capture backends: {', '.join(caps['capture_backends']) or 'none'}")
            print(f"  OCR backends: {', '.join(caps['ocr_backends']) or 'none'}")
        return 0

    return server.serve_stdio()


__all__ = ["PROTOCOL_VERSION", "TOOL_DEFINITIONS", "OmniSensesServer", "main"]

if __name__ == "__main__":
    raise SystemExit(main())
