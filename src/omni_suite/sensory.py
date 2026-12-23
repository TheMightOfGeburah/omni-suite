"""Portable Multi-Sensory Computer-Use Engine and Universal Adapter for Omni Suite.

Pure Python >=3.10 standard library core with zero required runtime dependencies.
All optional libraries (Pillow, NumPy, psutil, mss, pytesseract, OpenCV,
sounddevice, pyaudiowpatch, pyautogui, pyperclip, playwright) are imported lazily
inside methods with structured ``{"ok": False, "available": False, "hint": ...}``
fallbacks so headless Linux, macOS, and Windows environments always behave cleanly.
"""

from __future__ import annotations

import base64
import datetime as _dt
import hashlib
import importlib.util
import json
import math
import os
import platform
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import uuid
import wave
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from . import __version__, collaboration, get_omni_home

IS_WINDOWS = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"
IS_LINUX = sys.platform.startswith("linux")

_SKIP_FS_DIRS = {
    ".git",
    "__pycache__",
    "node_modules",
    ".venv",
    "venv",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
}

_NOTE_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")


def _utc_now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _has_module(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except Exception:
        return False


def _unavailable(
    feature: str,
    hint: str,
    *,
    dependency: Optional[str] = None,
    extra: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    payload: Dict[str, Any] = {
        "ok": False,
        "available": False,
        "feature": feature,
        "hint": hint,
    }
    if dependency:
        payload["dependency"] = dependency
    if extra:
        payload.update(extra)
    return payload


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _sanitize_name(raw_name: str, default: str = "default") -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.\-]", "_", str(raw_name or "").strip()).strip(".")
    if not cleaned or cleaned in (".", ".."):
        return default
    return cleaned


def _freq_to_note(freq_hz: float) -> Optional[str]:
    if freq_hz <= 15.0 or not math.isfinite(freq_hz):
        return None
    midi = round(69 + 12 * math.log2(freq_hz / 440.0))
    if midi < 0 or midi > 127:
        return None
    octave = (midi // 12) - 1
    return f"{_NOTE_NAMES[midi % 12]}{octave}"


def _is_headless_env() -> bool:
    if IS_LINUX:
        return not bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
    return False


class SensoryEngine:
    """Cross-platform computer-use sensory and motor engine with zero required deps."""

    def __init__(self, omni_home: Optional[Union[str, Path]] = None) -> None:
        self.omni_home = (
            Path(omni_home).expanduser().resolve() if omni_home is not None else get_omni_home().resolve()
        )
        self.artifact_dir = self.omni_home / "state" / "sensory"
        self.snapshots_dir = self.omni_home / "state" / "fs_snapshots"

    # =========================================================================
    # 1. VISION / SIGHT
    # =========================================================================

    def vision_capabilities(self) -> Dict[str, Any]:
        """Inspect available vision, OCR, UI tree, and optional dependency backends."""
        has_pil = _has_module("PIL")
        has_mss = _has_module("mss")
        has_numpy = _has_module("numpy")
        has_pytesseract = _has_module("pytesseract")
        has_cv2 = _has_module("cv2")
        has_psutil = _has_module("psutil")
        has_pyautogui = _has_module("pyautogui")
        has_pyperclip = _has_module("pyperclip")
        has_playwright = _has_module("playwright")
        tesseract_bin = shutil.which("tesseract") or ""
        headless = _is_headless_env()

        capture_backends: List[str] = []
        if has_mss and has_pil:
            capture_backends.append("mss")
        if has_pil and (IS_WINDOWS or IS_MAC or not headless):
            capture_backends.append("pil_imagegrab")
        if IS_MAC and shutil.which("screencapture"):
            capture_backends.append("macos_screencapture")
        if IS_LINUX and not headless:
            for tool in ("grim", "scrot", "import"):
                if shutil.which(tool):
                    capture_backends.append(tool)

        ocr_backends: List[str] = []
        if IS_WINDOWS:
            ocr_backends.append("windows_media_ocr")
        if tesseract_bin:
            ocr_backends.append("pytesseract" if (has_pytesseract and has_pil) else "tesseract_cli")
        if IS_WINDOWS:
            ocr_backends.append("win32_ui_tree")

        return {
            "ok": True,
            "available": True,
            "platform": sys.platform,
            "os_name": platform.system(),
            "headless": headless,
            "optional_deps": {
                "pillow": has_pil,
                "mss": has_mss,
                "numpy": has_numpy,
                "pytesseract": has_pytesseract,
                "opencv": has_cv2,
                "psutil": has_psutil,
                "pyautogui": has_pyautogui,
                "pyperclip": has_pyperclip,
                "playwright": has_playwright,
            },
            "capture_available": bool(capture_backends) and not headless,
            "capture_backends": capture_backends,
            "ocr_available": bool(ocr_backends),
            "ocr_backends": ocr_backends,
            "tesseract_binary": tesseract_bin or None,
            "ui_tree_available": IS_WINDOWS,
            "webcam_available": has_cv2,
        }

    @staticmethod
    def _compute_pil_telemetry(img: Any) -> Dict[str, Any]:
        from PIL import Image, ImageStat

        rgb = img.convert("RGB")
        stat = ImageStat.Stat(rgb)
        mean_r, mean_g, mean_b = [round(float(v), 2) for v in stat.mean]
        std_r, std_g, std_b = [round(float(v), 2) for v in stat.stddev]
        brightness = round(0.299 * mean_r + 0.587 * mean_g + 0.114 * mean_b, 2)
        contrast = round((std_r + std_g + std_b) / 3.0, 2)

        # Pure-Pillow 64-bit perceptual difference hash (dHash)
        small = rgb.resize((9, 8), Image.Resampling.BILINEAR).convert("L")
        pixels = list(small.get_flattened_data() if hasattr(small, "get_flattened_data") else small.getdata())
        dhash_val = 0
        for row in range(8):
            offset = row * 9
            for col in range(8):
                dhash_val = (dhash_val << 1) | (1 if pixels[offset + col + 1] > pixels[offset + col] else 0)
        return {
            "width": int(rgb.width),
            "height": int(rgb.height),
            "mean_rgb": [mean_r, mean_g, mean_b],
            "brightness_0_255": brightness,
            "contrast_stddev": contrast,
            "perceptual_dhash": f"{dhash_val:016x}",
        }

    def vision_capture(
        self,
        monitor: int = 1,
        region: Optional[Union[Sequence[int], Dict[str, Any]]] = None,
        window_title: Optional[str] = None,
        return_base64: bool = False,
        output_path: Optional[Union[str, Path]] = None,
        *,
        max_width: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Capture a screenshot of a monitor, region, or window by title."""
        if _is_headless_env():
            return _unavailable(
                "vision_capture",
                "Headless display environment detected (no DISPLAY/WAYLAND_DISPLAY); screen capture is unavailable.",
                extra={"captured": False},
            )

        target_box: Optional[Tuple[int, int, int, int]] = None
        matched_window: Optional[Dict[str, Any]] = None

        if window_title:
            win_res = self.motor_window(action="list", title=window_title)
            wins = win_res.get("windows", []) if isinstance(win_res, dict) else []
            if not wins:
                return {
                    "ok": False,
                    "available": bool(win_res.get("available", True)),
                    "captured": False,
                    "error": f"No visible window matching '{window_title}'",
                }
            matched_window = wins[0]
            bounds = matched_window.get("bounds") or {}
            if bounds.get("width", 0) > 0 and bounds.get("height", 0) > 0:
                target_box = (
                    int(bounds["x"]),
                    int(bounds["y"]),
                    int(bounds["x"] + bounds["width"]),
                    int(bounds["y"] + bounds["height"]),
                )

        if isinstance(region, dict):
            raw_x = region.get("x")
            raw_y = region.get("y")
            raw_w = region.get("width") if region.get("width") is not None else region.get("w")
            raw_h = region.get("height") if region.get("height") is not None else region.get("h")
            rx = int(0 if raw_x is None else raw_x)
            ry = int(0 if raw_y is None else raw_y)
            rw = max(1, int(100 if raw_w is None else raw_w))
            rh = max(1, int(100 if raw_h is None else raw_h))
            target_box = (rx, ry, rx + rw, ry + rh)
        elif isinstance(region, (list, tuple)) and len(region) == 4:
            rx, ry, rw, rh = [int(v) for v in region]
            target_box = (rx, ry, rx + max(1, rw), ry + max(1, rh))

        if output_path:
            out_path = Path(output_path).expanduser().resolve()
            out_path.parent.mkdir(parents=True, exist_ok=True)
        else:
            self.artifact_dir.mkdir(parents=True, exist_ok=True)
            out_path = self.artifact_dir / f"vision_capture_{uuid.uuid4().hex[:8]}.png"

        try:
            from PIL import Image, ImageGrab
        except Exception:
            # Native CLI fallback when Pillow is absent
            if IS_MAC and shutil.which("screencapture"):
                cmd = ["screencapture", "-x", str(out_path)]
                proc = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=10,
                )
                if proc.returncode == 0 and out_path.is_file():
                    raw_bytes = out_path.read_bytes()
                    res: Dict[str, Any] = {
                        "ok": True,
                        "available": True,
                        "captured": True,
                        "capture_mode": "macos_screencapture",
                        "path": str(out_path),
                        "size_bytes": len(raw_bytes),
                        "sha256": hashlib.sha256(raw_bytes).hexdigest(),
                        "timestamp_utc": _utc_now_iso(),
                    }
                    if return_base64:
                        b64 = base64.b64encode(raw_bytes).decode("ascii")
                        res["base64"] = b64
                        res["base64_png"] = b64
                    return res
            return _unavailable(
                "vision_capture",
                "Install Pillow (`pip install pillow`) and optionally `mss` for cross-platform screen capture.",
                dependency="PIL",
                extra={"captured": False},
            )

        img = None
        capture_mode = "unknown"
        monitors_meta: List[Dict[str, Any]] = []
        mon_idx = int(monitor) if monitor is not None else 1

        try:
            import mss

            sct_cls = getattr(mss, "MSS", mss.mss)
            with sct_cls() as sct:
                monitors_meta = [dict(m) for m in sct.monitors]
                if target_box:
                    x1, y1, x2, y2 = target_box
                    raw = sct.grab({"left": x1, "top": y1, "width": max(1, x2 - x1), "height": max(1, y2 - y1)})
                else:
                    idx = mon_idx if 0 <= mon_idx < len(sct.monitors) else 0
                    raw = sct.grab(sct.monitors[idx])
                img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
                capture_mode = "mss"
        except Exception:
            img = None

        if img is None:
            try:
                img = ImageGrab.grab(bbox=target_box, all_screens=(mon_idx == 0))
                capture_mode = "pil_imagegrab"
            except Exception as exc:
                return _unavailable(
                    "vision_capture",
                    f"Screen capture failed ({exc}). Ensure a desktop session is active or install `mss`.",
                    extra={"captured": False, "error": str(exc)},
                )

        if max_width is not None and int(max_width) > 0 and img.width > int(max_width):
            tw = int(max_width)
            th = max(1, int(round(img.height * (tw / float(img.width)))))
            img = img.resize((tw, th), Image.Resampling.LANCZOS)

        img.save(out_path, format="PNG")
        raw_bytes = out_path.read_bytes()
        telemetry = self._compute_pil_telemetry(img)

        result: Dict[str, Any] = {
            "ok": True,
            "available": True,
            "captured": True,
            "capture_mode": capture_mode,
            "path": str(out_path),
            "width": int(img.width),
            "height": int(img.height),
            "size_bytes": len(raw_bytes),
            "sha256": hashlib.sha256(raw_bytes).hexdigest(),
            "perceptual_dhash": telemetry["perceptual_dhash"],
            "monitor": mon_idx,
            "monitors_detected": max(1, len(monitors_meta) - 1) if len(monitors_meta) > 1 else 1,
            "window": matched_window,
            "region": list(target_box) if target_box else None,
            "telemetry": telemetry,
            "timestamp_utc": _utc_now_iso(),
        }
        if return_base64:
            b64 = base64.b64encode(raw_bytes).decode("ascii")
            result["base64"] = b64
            result["base64_png"] = b64
        return result

    def vision_ocr(
        self,
        image_path: Optional[Union[str, Path]] = None,
        monitor: int = 1,
        *,
        window_title: Optional[str] = None,
        region: Optional[Union[Sequence[int], Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Extract visible text from an existing image or live screen capture."""
        if image_path:
            target_path = Path(image_path).expanduser().resolve()
            if not target_path.is_file():
                return {"ok": False, "available": True, "error": f"Image file not found: {image_path}"}
        else:
            cap = self.vision_capture(monitor=monitor, window_title=window_title, region=region)
            if not cap.get("ok") or not cap.get("captured"):
                return _unavailable(
                    "vision_ocr",
                    cap.get("hint") or "Provide image_path or run in a GUI session with Pillow/mss installed.",
                    extra={"error": cap.get("error", "Capture unavailable")},
                )
            target_path = Path(cap["path"])

        # 1. Try pytesseract + Pillow
        if _has_module("pytesseract") and _has_module("PIL"):
            try:
                import pytesseract
                from PIL import Image

                with Image.open(target_path) as im:
                    text = pytesseract.image_to_string(im)
                lines = [{"text": ln.strip()} for ln in text.splitlines() if ln.strip()]
                return {
                    "ok": True,
                    "available": True,
                    "backend": "pytesseract",
                    "image_path": str(target_path),
                    "line_count": len(lines),
                    "text": text.strip(),
                    "lines": lines,
                }
            except Exception:
                pass

        # 2. Try tesseract CLI directly (zero Python deps)
        tesseract_bin = shutil.which("tesseract")
        if tesseract_bin:
            try:
                proc = subprocess.run(
                    [tesseract_bin, str(target_path), "stdout"],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=15,
                )
                if proc.returncode == 0:
                    text = (proc.stdout or "").strip()
                    lines = [{"text": ln.strip()} for ln in text.splitlines() if ln.strip()]
                    return {
                        "ok": True,
                        "available": True,
                        "backend": "tesseract_cli",
                        "image_path": str(target_path),
                        "line_count": len(lines),
                        "text": text,
                        "lines": lines,
                    }
            except Exception:
                pass

        # 3. Windows native WinRT OCR
        if IS_WINDOWS and shutil.which("powershell.exe"):
            escaped_path = str(target_path).replace("'", "''")
            ps_script = (
                "$ErrorActionPreference='Stop';"
                "Add-Type -AssemblyName System.Runtime.WindowsRuntime;"
                "$null=[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime];"
                "$null=[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime];"
                "$null=[Windows.Graphics.Imaging.BitmapDecoder,Windows.Foundation,ContentType=WindowsRuntime];"
                "$m=([System.WindowsRuntimeSystemExtensions].GetMethods()|Where-Object{"
                "$_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and "
                "$_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'})[0];"
                "function Aw($t,$r){$nt=$m.MakeGenericMethod($r).Invoke($null,@($t));$nt.Wait(-1)|Out-Null;$nt.Result}"
                f"$f=Aw ([Windows.Storage.StorageFile]::GetFileFromPathAsync('{escaped_path}')) ([Windows.Storage.StorageFile]);"
                "$s=Aw ($f.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream]);"
                "$d=Aw ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($s)) ([Windows.Graphics.Imaging.BitmapDecoder]);"
                "$b=Aw ($d.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap]);"
                "$e=[Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages();"
                "$o=Aw ($e.RecognizeAsync($b)) ([Windows.Media.Ocr.OcrResult]);"
                "$ls=@($o.Lines|ForEach-Object{@{text=$_.Text}});"
                "$s.Dispose();"
                "@{text=$o.Text;lines=$ls}|ConvertTo-Json -Depth 4 -Compress"
            )
            try:
                proc = subprocess.run(
                    ["powershell.exe", "-NoProfile", "-Command", ps_script],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=15,
                )
                if proc.returncode == 0 and proc.stdout.strip():
                    parsed = json.loads(proc.stdout.strip())
                    raw_lines = parsed.get("lines") or []
                    if isinstance(raw_lines, dict):
                        raw_lines = [raw_lines]
                    return {
                        "ok": True,
                        "available": True,
                        "backend": "windows_media_ocr",
                        "image_path": str(target_path),
                        "line_count": len(raw_lines),
                        "text": str(parsed.get("text") or ""),
                        "lines": raw_lines,
                    }
            except Exception:
                pass

        return _unavailable(
            "vision_ocr",
            "Install `tesseract` CLI (and optionally `pytesseract` + `pillow`) or run on Windows with WinRT OCR.",
            dependency="tesseract",
            extra={"image_path": str(target_path)},
        )

    def vision_ui_tree(
        self,
        window_title: Optional[str] = None,
        max_depth: int = 4,
        *,
        max_elements: int = 150,
    ) -> Dict[str, Any]:
        """Inspect native OS accessibility / Win32 window control hierarchy."""
        if not IS_WINDOWS:
            return _unavailable(
                "vision_ui_tree",
                "Native UI tree inspection uses Win32 on Windows; on macOS/Linux install platform accessibility bindings.",
                extra={"platform": sys.platform, "elements": []},
            )

        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        limit = max(1, int(max_elements))
        hwnd = int(user32.GetForegroundWindow())

        if window_title:
            wins = self.motor_window(action="list", title=window_title).get("windows", [])
            if not wins:
                return {
                    "ok": False,
                    "available": True,
                    "matched": False,
                    "error": f"No visible window matching '{window_title}'",
                    "element_count": 0,
                    "elements": [],
                }
            hwnd = int(wins[0]["hwnd"])

        def _win_info(h: int) -> Dict[str, Any]:
            length = user32.GetWindowTextLengthW(h)
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(h, buf, length + 1)
            cls_buf = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(h, cls_buf, 256)
            rect = wintypes.RECT()
            user32.GetWindowRect(h, ctypes.byref(rect))
            return {
                "hwnd": int(h),
                "title": buf.value.strip(),
                "class_name": cls_buf.value.strip(),
                "visible": bool(user32.IsWindowVisible(h)),
                "enabled": bool(user32.IsWindowEnabled(h)),
                "bounds": {
                    "x": int(rect.left),
                    "y": int(rect.top),
                    "w": max(0, int(rect.right - rect.left)),
                    "h": max(0, int(rect.bottom - rect.top)),
                },
            }

        root_info = _win_info(hwnd)
        elements: List[Dict[str, Any]] = [{**root_info, "depth": 0}]

        if int(max_depth) >= 1 and len(elements) < limit and hwnd:
            enum_proc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

            def _child_cb(ch_hwnd: int, _lparam: int) -> bool:
                if len(elements) >= limit:
                    return False
                info = _win_info(int(ch_hwnd))
                if info["visible"] and (info["title"] or info["bounds"]["w"] > 0):
                    elements.append({**info, "depth": 1})
                return True

            user32.EnumChildWindows(hwnd, enum_proc(_child_cb), 0)

        return {
            "ok": True,
            "available": True,
            "platform": sys.platform,
            "root_window": root_info,
            "element_count": len(elements),
            "elements": elements,
        }

    def vision_diff(
        self,
        image_a: Union[str, Path],
        image_b: Optional[Union[str, Path]] = None,
        *,
        threshold: float = 15.0,
        save_diff_path: Optional[Union[str, Path]] = None,
    ) -> Dict[str, Any]:
        """Compare two images (or image_a against a fresh screen capture) for visual changes."""
        if not image_a:
            return {"ok": False, "available": True, "error": "image_a is required"}
        path_a = Path(image_a).expanduser().resolve()
        if not path_a.is_file():
            return {"ok": False, "available": True, "error": f"Image A not found: {image_a}"}

        if image_b:
            path_b = Path(image_b).expanduser().resolve()
            if not path_b.is_file():
                return {"ok": False, "available": True, "error": f"Image B not found: {image_b}"}
        else:
            cap = self.vision_capture()
            if not cap.get("ok") or not cap.get("captured"):
                return _unavailable(
                    "vision_diff",
                    "Provide both image_a and image_b, or run in a GUI session with Pillow installed.",
                    extra={"error": cap.get("error", "Capture unavailable")},
                )
            path_b = Path(cap["path"])

        try:
            from PIL import Image, ImageChops
        except Exception:
            sha_a = hashlib.sha256(path_a.read_bytes()).hexdigest()
            sha_b = hashlib.sha256(path_b.read_bytes()).hexdigest()
            return _unavailable(
                "vision_diff",
                "Install Pillow (`pip install pillow`) and optionally `numpy` for pixel-level image diffing.",
                dependency="PIL",
                extra={"identical_bytes": sha_a == sha_b, "image_a": str(path_a), "image_b": str(path_b)},
            )

        with Image.open(path_a) as ia, Image.open(path_b) as ib:
            img_a = ia.convert("RGB")
            img_b = ib.convert("RGB")
            if img_a.size != img_b.size:
                img_b = img_b.resize(img_a.size, Image.Resampling.BILINEAR)

            thresh_val = max(0.0, min(255.0, float(threshold)))
            diff_img = ImageChops.difference(img_a, img_b)
            bbox = diff_img.getbbox()

            if _has_module("numpy"):
                import numpy as np

                arr_a = np.asarray(img_a, dtype=np.float32)
                arr_b = np.asarray(img_b, dtype=np.float32)
                diff_arr = np.abs(arr_a - arr_b)
                mse = float(np.mean(diff_arr ** 2))
                changed_ratio = round(float(np.mean(np.max(diff_arr, axis=2) > thresh_val)), 6)
            else:
                raw_diff_data: Any = diff_img.get_flattened_data() if hasattr(diff_img, "get_flattened_data") else diff_img.getdata()
                diff_pixels = list(raw_diff_data)
                total_px = max(1, len(diff_pixels))
                sq_sum = 0.0
                changed = 0
                for r, g, b in diff_pixels:
                    sq_sum += (r * r + g * g + b * b) / 3.0
                    if max(r, g, b) > thresh_val:
                        changed += 1
                mse = sq_sum / total_px
                changed_ratio = round(changed / total_px, 6)

            psnr = 99.0 if mse <= 1e-10 else round(10.0 * math.log10((255.0 ** 2) / mse), 2)
            diff_out: Optional[str] = None
            if save_diff_path:
                out_p = Path(save_diff_path).expanduser().resolve()
                out_p.parent.mkdir(parents=True, exist_ok=True)
                diff_img.save(out_p, format="PNG")
                diff_out = str(out_p)

        return {
            "ok": True,
            "available": True,
            "identical": changed_ratio == 0.0 and mse == 0.0,
            "mse": round(mse, 4),
            "psnr_db": psnr,
            "threshold": thresh_val,
            "changed_pixel_ratio": changed_ratio,
            "changed_bounding_box": list(bbox) if bbox else None,
            "diff_image_path": diff_out,
            "image_a": str(path_a),
            "image_b": str(path_b),
        }

    def vision_webcam(
        self,
        device_index: int = 0,
        *,
        return_base64: bool = False,
        output_path: Optional[Union[str, Path]] = None,
    ) -> Dict[str, Any]:
        """Capture a single frame from a local webcam via optional OpenCV."""
        try:
            import cv2
        except Exception:
            return _unavailable(
                "vision_webcam",
                "Install OpenCV (`pip install opencv-python`) to capture frames from a webcam.",
                dependency="cv2",
                extra={"captured": False, "device_index": int(device_index)},
            )

        backend_flag = getattr(cv2, "CAP_DSHOW", 0) if IS_WINDOWS else getattr(cv2, "CAP_ANY", 0)
        cap = cv2.VideoCapture(int(device_index), backend_flag)
        try:
            if not cap.isOpened():
                return {
                    "ok": False,
                    "available": True,
                    "captured": False,
                    "hardware_present": False,
                    "device_index": int(device_index),
                    "hint": "No webcam device could be opened at this index.",
                }
            ok_frame, frame = cap.read()
            if not ok_frame or frame is None:
                return {
                    "ok": False,
                    "available": True,
                    "captured": False,
                    "hardware_present": True,
                    "device_index": int(device_index),
                    "error": "Failed to read frame from webcam",
                }

            if output_path:
                out_path = Path(output_path).expanduser().resolve()
                out_path.parent.mkdir(parents=True, exist_ok=True)
            else:
                self.artifact_dir.mkdir(parents=True, exist_ok=True)
                out_path = self.artifact_dir / f"webcam_{uuid.uuid4().hex[:8]}.png"

            cv2.imwrite(str(out_path), frame)
            raw_bytes = out_path.read_bytes()
            h, w = frame.shape[:2]
            res: Dict[str, Any] = {
                "ok": True,
                "available": True,
                "captured": True,
                "hardware_present": True,
                "device_index": int(device_index),
                "path": str(out_path),
                "width": int(w),
                "height": int(h),
                "size_bytes": len(raw_bytes),
                "sha256": hashlib.sha256(raw_bytes).hexdigest(),
            }
            if return_base64:
                b64 = base64.b64encode(raw_bytes).decode("ascii")
                res["base64"] = b64
                res["base64_png"] = b64
            return res
        finally:
            cap.release()

    # =========================================================================
    # 2. HEARING / AUDIO
    # =========================================================================

    def audio_devices(self) -> Dict[str, Any]:
        """Enumerate system audio input, output, and loopback devices via optional audio backends."""
        devices: List[Dict[str, Any]] = []
        default_loopback: Optional[Dict[str, Any]] = None
        backend = "none"

        try:
            import pyaudiowpatch as pyaudio

            pa = pyaudio.PyAudio()
            try:
                backend = "pyaudiowpatch"
                for idx in range(pa.get_device_count()):
                    info = pa.get_device_info_by_index(idx)
                    devices.append(
                        {
                            "index": idx,
                            "name": info.get("name"),
                            "max_input_channels": int(info.get("maxInputChannels", 0)),
                            "max_output_channels": int(info.get("maxOutputChannels", 0)),
                            "default_sample_rate": int(info.get("defaultSampleRate", 44100)),
                            "is_loopback": bool(info.get("isLoopbackDevice", False)),
                        }
                    )
                try:
                    lb = pa.get_default_wasapi_loopback()
                    default_loopback = {
                        "index": lb.get("index"),
                        "name": lb.get("name"),
                        "channels": int(lb.get("maxInputChannels", 2)),
                        "sample_rate": int(lb.get("defaultSampleRate", 48000)),
                    }
                except Exception:
                    pass
            finally:
                pa.terminate()
        except Exception:
            devices = []

        if not devices:
            try:
                import sounddevice as sd

                backend = "sounddevice"
                for idx, dev in enumerate(sd.query_devices()):
                    devices.append(
                        {
                            "index": idx,
                            "name": dev.get("name"),
                            "max_input_channels": int(dev.get("max_input_channels", 0)),
                            "max_output_channels": int(dev.get("max_output_channels", 0)),
                            "default_sample_rate": int(dev.get("default_samplerate", 44100)),
                            "is_loopback": "loopback" in str(dev.get("name", "")).lower(),
                        }
                    )
            except Exception:
                return _unavailable(
                    "audio_devices",
                    "Install `sounddevice` (or `pyaudiowpatch` on Windows for WASAPI loopback) to enumerate audio devices.",
                    dependency="sounddevice",
                    extra={"backend": "unavailable", "devices": []},
                )

        return {
            "ok": True,
            "available": True,
            "backend": backend,
            "device_count": len(devices),
            "default_wasapi_loopback": default_loopback,
            "input_devices": [d for d in devices if d["max_input_channels"] > 0 and not d["is_loopback"]],
            "output_devices": [d for d in devices if d["max_output_channels"] > 0],
            "loopback_devices": [d for d in devices if d["is_loopback"]],
            "devices": devices,
        }

    @staticmethod
    def _analyze_pcm_stdlib(samples: Sequence[float], sample_rate: int) -> Dict[str, Any]:
        n = len(samples)
        if n == 0:
            return {"rms": 0.0, "dbfs": -120.0, "peak": 0.0, "is_silent": True, "dominant_freq_hz": 0.0, "musical_note": None}
        sq_sum = 0.0
        peak = 0.0
        for s in samples:
            a = abs(s)
            if a > peak:
                peak = a
            sq_sum += s * s
        rms = math.sqrt(sq_sum / n)
        dbfs = round(20.0 * math.log10(max(rms, 1e-6)), 2)
        is_silent = rms < 1e-4

        dom_freq = 0.0
        if not is_silent and _has_module("numpy"):
            import numpy as np

            arr = np.asarray(samples, dtype=np.float32)
            win = np.hanning(arr.size)
            spec = np.abs(np.fft.rfft(arr * win))
            freqs = np.fft.rfftfreq(arr.size, d=1.0 / max(1, sample_rate))
            if spec.size > 1:
                spec[0] = 0.0
                dom_freq = round(float(freqs[int(np.argmax(spec))]), 2)

        return {
            "rms": round(rms, 6),
            "dbfs": dbfs,
            "peak": round(peak, 6),
            "is_silent": is_silent,
            "dominant_freq_hz": dom_freq,
            "musical_note": _freq_to_note(dom_freq) if dom_freq > 0 else None,
        }

    def audio_listen(
        self,
        duration_s: float = 1.0,
        loopback: bool = True,
        *,
        device_index: Optional[int] = None,
        wav_input_path: Optional[Union[str, Path]] = None,
    ) -> Dict[str, Any]:
        """Listen to system loopback / microphone audio or analyze an existing WAV file."""
        dur = max(0.1, min(float(duration_s), 15.0))

        if wav_input_path:
            wp = Path(wav_input_path).expanduser().resolve()
            if not wp.is_file():
                return {"ok": False, "available": True, "error": f"WAV file not found: {wav_input_path}"}
            with wave.open(str(wp), "rb") as wf:
                sr = wf.getframerate()
                ch = max(1, wf.getnchannels())
                sw = wf.getsampwidth()
                raw = wf.readframes(wf.getnframes())
            samples: List[float] = []
            if sw == 2 and len(raw) >= 2:
                total = len(raw) // 2
                vals = struct.unpack(f"<{total}h", raw[: total * 2])
                if ch > 1:
                    samples = [sum(vals[i : i + ch]) / (ch * 32768.0) for i in range(0, len(vals) - ch + 1, ch)]
                else:
                    samples = [v / 32768.0 for v in vals]
            elif sw == 1 and raw:
                vals_u8 = [(b - 128.0) / 128.0 for b in raw]
                samples = vals_u8[::ch] if ch > 1 else vals_u8
            telemetry = self._analyze_pcm_stdlib(samples, sr)
            return {
                "ok": True,
                "available": True,
                "captured": True,
                "backend": "wav_stdlib",
                "sample_rate_hz": sr,
                "channels": ch,
                "duration_s": round(len(samples) / max(1, sr), 3),
                "wav_path": str(wp),
                "telemetry": telemetry,
            }

        # Live capture via optional pyaudiowpatch or sounddevice
        try:
            import pyaudiowpatch as pyaudio

            pa = pyaudio.PyAudio()
            try:
                if device_index is not None:
                    dev_info = pa.get_device_info_by_index(int(device_index))
                elif loopback:
                    dev_info = pa.get_default_wasapi_loopback()
                else:
                    dev_info = pa.get_default_input_device_info()

                sr = int(dev_info.get("defaultSampleRate", 48000))
                ch = max(1, int(dev_info.get("maxInputChannels", 2)))
                chunk = 1024
                stream = pa.open(
                    format=pyaudio.paInt16,
                    channels=ch,
                    rate=sr,
                    input=True,
                    input_device_index=int(dev_info["index"]),
                    frames_per_buffer=chunk,
                )
                frames: List[bytes] = []
                n_chunks = max(1, int(sr / chunk * dur))
                t0 = time.monotonic()
                for _ in range(n_chunks):
                    if time.monotonic() - t0 > dur + 0.5:
                        break
                    if stream.get_read_available() > 0 or not loopback:
                        frames.append(stream.read(chunk, exception_on_overflow=False))
                    else:
                        time.sleep(0.02)
                stream.stop_stream()
                stream.close()
                raw = b"".join(frames)
                total = len(raw) // 2
                vals = struct.unpack(f"<{total}h", raw[: total * 2]) if total else ()
                mono = (
                    [sum(vals[i : i + ch]) / (ch * 32768.0) for i in range(0, len(vals) - ch + 1, ch)]
                    if ch > 1 and vals
                    else [v / 32768.0 for v in vals]
                )
                return {
                    "ok": True,
                    "available": True,
                    "captured": True,
                    "backend": "pyaudiowpatch",
                    "loopback": bool(loopback),
                    "device_name": str(dev_info.get("name", "Audio Device")),
                    "sample_rate_hz": sr,
                    "duration_s": round(len(mono) / max(1, sr), 3),
                    "telemetry": self._analyze_pcm_stdlib(mono, sr),
                }
            finally:
                pa.terminate()
        except Exception:
            pass

        try:
            import sounddevice as sd

            sr = 44100
            rec = sd.rec(int(dur * sr), samplerate=sr, channels=1, dtype="float32", device=device_index)
            sd.wait()
            mono_list = [float(x) for x in rec.flatten()]
            return {
                "ok": True,
                "available": True,
                "captured": True,
                "backend": "sounddevice",
                "loopback": bool(loopback),
                "sample_rate_hz": sr,
                "duration_s": round(len(mono_list) / sr, 3),
                "telemetry": self._analyze_pcm_stdlib(mono_list, sr),
            }
        except Exception:
            return _unavailable(
                "audio_listen",
                "Install `sounddevice` (or `pyaudiowpatch` on Windows for WASAPI loopback) to capture live audio, or pass `wav_input_path`.",
                dependency="sounddevice",
                extra={"captured": False, "duration_s": dur, "loopback": bool(loopback)},
            )

    # =========================================================================
    # 3. TOUCH / MOTOR CONTROL (ALL SUPPORT dry_run=True)
    # =========================================================================

    def motor_mouse(
        self,
        action: str = "status",
        x: Optional[int] = None,
        y: Optional[int] = None,
        button: str = "left",
        clicks: int = 1,
        dx: int = 0,
        dy: int = 0,
        dry_run: bool = False,
    ) -> Dict[str, Any]:
        """Inspect cursor position or perform move, click, drag, or scroll (honors dry_run)."""
        act = str(action or "status").strip().lower()
        valid_actions = {"status", "move", "click", "left_click", "right_click", "middle_click", "double_click", "drag", "scroll"}
        if act not in valid_actions:
            return {"ok": False, "error": f"Unsupported mouse action '{action}'. Allowed: {sorted(valid_actions)}"}

        if dry_run:
            return {
                "ok": True,
                "available": True,
                "dry_run": True,
                "executed": False,
                "action": act,
                "x": x,
                "y": y,
                "button": button,
                "clicks": int(clicks),
                "dx": int(dx),
                "dy": int(dy),
            }

        if act == "status" and IS_WINDOWS:
            try:
                import ctypes
                from ctypes import wintypes

                pt = wintypes.POINT()
                if ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)):
                    return {"ok": True, "available": True, "action": "status", "x": int(pt.x), "y": int(pt.y)}
            except Exception:
                pass

        if _is_headless_env():
            return _unavailable(
                "motor_mouse",
                "Headless environment detected; pass `dry_run=True` for safe simulation or run with an active display.",
                extra={"action": act},
            )

        try:
            import pyautogui
        except Exception:
            return _unavailable(
                "motor_mouse",
                "Install `pyautogui` (`pip install pyautogui`) for live mouse control, or pass `dry_run=True`.",
                dependency="pyautogui",
                extra={"action": act},
            )

        _pg: Any = pyautogui
        _pg.FAILSAFE = False
        cur_x, cur_y = pyautogui.position()
        if act == "status":
            return {"ok": True, "available": True, "action": "status", "x": int(cur_x), "y": int(cur_y)}

        tx = int(cur_x if x is None else x)
        ty = int(cur_y if y is None else y)
        if act == "move":
            pyautogui.moveTo(tx, ty)
        elif act in ("click", "left_click", "right_click", "middle_click", "double_click"):
            btn = "right" if act == "right_click" else ("middle" if act == "middle_click" else button)
            cnt = 2 if act == "double_click" else max(1, int(clicks))
            pyautogui.click(x=tx, y=ty, clicks=cnt, button=btn)
        elif act == "drag":
            pyautogui.dragTo(tx, ty, duration=0.1, button=button)
        elif act == "scroll":
            if dy:
                pyautogui.scroll(int(dy), x=tx, y=ty)
            if dx:
                pyautogui.hscroll(int(dx), x=tx, y=ty)

        nx, ny = pyautogui.position()
        return {
            "ok": True,
            "available": True,
            "dry_run": False,
            "executed": True,
            "action": act,
            "previous": {"x": int(cur_x), "y": int(cur_y)},
            "current": {"x": int(nx), "y": int(ny)},
            "button": button,
        }

    def motor_keyboard(
        self,
        action: str = "type",
        text: str = "",
        keys: Optional[Union[str, Sequence[str]]] = None,
        dry_run: bool = False,
    ) -> Dict[str, Any]:
        """Type text, press keys, or trigger hotkeys (honors dry_run)."""
        act = str(action or "type").strip().lower()
        valid_actions = {"type", "press", "hotkey", "hold", "key_down", "key_up"}
        if act not in valid_actions:
            return {"ok": False, "error": f"Unsupported keyboard action '{action}'. Allowed: {sorted(valid_actions)}"}

        if isinstance(keys, str):
            key_list = [k.strip() for k in keys.split("+") if k.strip()] if act == "hotkey" else [keys]
        elif keys is not None:
            key_list = [str(k) for k in keys if str(k)]
        elif text and act != "type":
            key_list = [k.strip() for k in text.split("+") if k.strip()] if act == "hotkey" else [text]
        else:
            key_list = []

        if dry_run:
            return {
                "ok": True,
                "available": True,
                "dry_run": True,
                "executed": False,
                "action": act,
                "text": str(text),
                "chars": len(str(text)),
                "keys": key_list,
            }

        if _is_headless_env():
            return _unavailable(
                "motor_keyboard",
                "Headless environment detected; pass `dry_run=True` for safe simulation or run with an active display.",
                extra={"action": act},
            )

        try:
            import pyautogui
        except Exception:
            return _unavailable(
                "motor_keyboard",
                "Install `pyautogui` (`pip install pyautogui`) for live keyboard control, or pass `dry_run=True`.",
                dependency="pyautogui",
                extra={"action": act},
            )

        _pg: Any = pyautogui
        _pg.FAILSAFE = False
        if act == "type":
            pyautogui.write(str(text), interval=0.01)
            return {"ok": True, "available": True, "dry_run": False, "executed": True, "action": "type", "chars": len(str(text))}
        if act == "press":
            for k in key_list:
                pyautogui.press(k)
            return {"ok": True, "available": True, "dry_run": False, "executed": True, "action": "press", "keys": key_list}
        if act == "hotkey":
            if key_list:
                pyautogui.hotkey(*key_list)
            return {"ok": True, "available": True, "dry_run": False, "executed": True, "action": "hotkey", "keys": key_list}
        if act == "key_down":
            for k in key_list:
                pyautogui.keyDown(k)
            return {"ok": True, "available": True, "dry_run": False, "executed": True, "action": "key_down", "keys": key_list}
        if act == "key_up":
            for k in reversed(key_list):
                pyautogui.keyUp(k)
            return {"ok": True, "available": True, "dry_run": False, "executed": True, "action": "key_up", "keys": key_list}
        # hold
        for k in key_list:
            pyautogui.keyDown(k)
        time.sleep(0.08)
        for k in reversed(key_list):
            pyautogui.keyUp(k)
        return {"ok": True, "available": True, "dry_run": False, "executed": True, "action": "hold", "keys": key_list}

    def motor_window(
        self,
        action: str = "list",
        title: Optional[str] = None,
        x: Optional[int] = None,
        y: Optional[int] = None,
        width: Optional[int] = None,
        height: Optional[int] = None,
        *,
        dry_run: bool = False,
        title_query: Optional[str] = None,
    ) -> Dict[str, Any]:
        """List, inspect active, focus, resize, minimize, maximize, restore, or close desktop windows."""
        act = str(action or "list").strip().lower()
        valid_actions = {"list", "active", "focus", "minimize", "maximize", "restore", "move_resize", "close"}
        if act not in valid_actions:
            return {"ok": False, "error": f"Unsupported window action '{action}'. Allowed: {sorted(valid_actions)}"}

        query = title if title is not None else title_query
        if dry_run and act not in ("list", "active"):
            return {
                "ok": True,
                "available": True,
                "dry_run": True,
                "executed": False,
                "action": act,
                "title": query,
                "x": x,
                "y": y,
                "width": width,
                "height": height,
            }

        if not IS_WINDOWS:
            return _unavailable(
                "motor_window",
                "Native window control uses Win32 on Windows; on macOS/Linux install wmctrl/xdotool or use dry_run=True.",
                extra={"platform": sys.platform, "action": act, "windows": []},
            )

        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        psutil_mod = None
        if _has_module("psutil"):
            try:
                import psutil as _ps

                psutil_mod = _ps
            except Exception:
                psutil_mod = None

        windows: List[Dict[str, Any]] = []
        fg_hwnd = int(user32.GetForegroundWindow())
        enum_proc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

        def _cb(h: int, _lparam: int) -> bool:
            if user32.IsWindowVisible(h):
                length = user32.GetWindowTextLengthW(h)
                if length > 0:
                    buf = ctypes.create_unicode_buffer(length + 1)
                    user32.GetWindowTextW(h, buf, length + 1)
                    wtitle = buf.value.strip()
                    if wtitle:
                        pid = wintypes.DWORD()
                        user32.GetWindowThreadProcessId(h, ctypes.byref(pid))
                        rect = wintypes.RECT()
                        user32.GetWindowRect(h, ctypes.byref(rect))
                        proc_name = ""
                        if psutil_mod is not None:
                            try:
                                proc_name = psutil_mod.Process(int(pid.value)).name()
                            except Exception:
                                proc_name = ""
                        windows.append(
                            {
                                "hwnd": int(h),
                                "title": wtitle,
                                "pid": int(pid.value),
                                "process_name": proc_name,
                                "is_focused": int(h) == fg_hwnd,
                                "bounds": {
                                    "x": int(rect.left),
                                    "y": int(rect.top),
                                    "width": max(0, int(rect.right - rect.left)),
                                    "height": max(0, int(rect.bottom - rect.top)),
                                },
                            }
                        )
            return True

        user32.EnumWindows(enum_proc(_cb), 0)

        if query:
            q = str(query).lower()
            windows = [w for w in windows if q in w["title"].lower() or q in w["process_name"].lower()]

        if act == "list":
            return {"ok": True, "available": True, "action": "list", "count": len(windows), "windows": windows}
        if act == "active":
            active = next((w for w in windows if w["is_focused"]), None)
            return {"ok": True, "available": True, "action": "active", "window": active}

        if not windows:
            return {"ok": False, "available": True, "action": act, "error": f"Target window not found for '{query}'"}

        target = windows[0]
        th = int(target["hwnd"])
        if act == "focus":
            user32.ShowWindow(th, 9)
            user32.SetForegroundWindow(th)
        elif act == "minimize":
            user32.ShowWindow(th, 6)
        elif act == "maximize":
            user32.ShowWindow(th, 3)
        elif act == "restore":
            user32.ShowWindow(th, 9)
        elif act == "move_resize":
            b = target["bounds"]
            user32.MoveWindow(
                th,
                int(b["x"] if x is None else x),
                int(b["y"] if y is None else y),
                int(b["width"] if width is None else width),
                int(b["height"] if height is None else height),
                True,
            )
        elif act == "close":
            user32.PostMessageW(th, 0x0010, 0, 0)

        return {"ok": True, "available": True, "dry_run": False, "executed": True, "action": act, "window": target}

    def motor_clipboard(
        self,
        action: str = "read",
        text: Optional[str] = None,
        *,
        dry_run: bool = False,
    ) -> Dict[str, Any]:
        """Read or write system clipboard text with cross-platform optional fallbacks."""
        act = str(action or "read").strip().lower()
        if act not in ("read", "get", "write", "set"):
            return {"ok": False, "error": f"Unsupported clipboard action '{action}'. Use read/get or write/set."}

        is_write = act in ("write", "set")
        val = str(text or "")
        if dry_run and is_write:
            return {"ok": True, "available": True, "dry_run": True, "executed": False, "action": act, "length": len(val)}

        # 1. Optional pyperclip
        try:
            import pyperclip

            if is_write:
                pyperclip.copy(val)
                return {"ok": True, "available": True, "backend": "pyperclip", "action": act, "length": len(val)}
            content = str(pyperclip.paste() or "")
            return {"ok": True, "available": True, "backend": "pyperclip", "action": act, "text": content, "length": len(content)}
        except Exception:
            pass

        # 2. Native OS CLI fallbacks
        if IS_MAC and shutil.which("pbcopy") and shutil.which("pbpaste"):
            if is_write:
                subprocess.run(
                    ["pbcopy"],
                    input=val,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    check=True,
                    timeout=5,
                )
                return {"ok": True, "available": True, "backend": "pbcopy", "action": act, "length": len(val)}
            out = subprocess.run(
                ["pbpaste"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=True,
                timeout=5,
            ).stdout
            return {"ok": True, "available": True, "backend": "pbpaste", "action": act, "text": out, "length": len(out)}

        if IS_WINDOWS and shutil.which("powershell.exe"):
            try:
                if is_write:
                    subprocess.run(
                        ["powershell.exe", "-NoProfile", "-Command", "Set-Clipboard -Value ([Console]::In.ReadToEnd())"],
                        input=val,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        check=True,
                        timeout=5,
                    )
                    return {"ok": True, "available": True, "backend": "powershell", "action": act, "length": len(val)}
                proc = subprocess.run(
                    ["powershell.exe", "-NoProfile", "-Command", "Get-Clipboard -Raw"],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=5,
                )
                if proc.returncode == 0:
                    out = proc.stdout or ""
                    return {"ok": True, "available": True, "backend": "powershell", "action": act, "text": out, "length": len(out)}
            except Exception:
                pass

        if IS_LINUX and not _is_headless_env():
            for read_cmd, write_cmd in (
                (["wl-paste", "-n"], ["wl-copy"]),
                (["xclip", "-selection", "clipboard", "-o"], ["xclip", "-selection", "clipboard"]),
                (["xsel", "--clipboard", "--output"], ["xsel", "--clipboard", "--input"]),
            ):
                if shutil.which(read_cmd[0]) and shutil.which(write_cmd[0]):
                    try:
                        if is_write:
                            subprocess.run(
                                write_cmd,
                                input=val,
                                text=True,
                                encoding="utf-8",
                                errors="replace",
                                check=True,
                                timeout=5,
                            )
                            return {"ok": True, "available": True, "backend": write_cmd[0], "action": act, "length": len(val)}
                        out = subprocess.run(
                            read_cmd,
                            capture_output=True,
                            text=True,
                            encoding="utf-8",
                            errors="replace",
                            check=True,
                            timeout=5,
                        ).stdout
                        return {"ok": True, "available": True, "backend": read_cmd[0], "action": act, "text": out, "length": len(out)}
                    except Exception:
                        continue

        return _unavailable(
            "motor_clipboard",
            "Install `pyperclip` (`pip install pyperclip`) or OS clipboard tools (`xclip`/`xsel`/`wl-clipboard`/`pbcopy`).",
            dependency="pyperclip",
            extra={"action": act},
        )

    # =========================================================================
    # 4. PROPRIOCEPTION / NETWORK / FILESYSTEM (100% HEADLESS STDLIB CORE)
    # =========================================================================

    def proprioception_telemetry(self, top_n_processes: int = 10) -> Dict[str, Any]:
        """Return CPU, memory, disk, and OS telemetry (uses psutil if present, else pure stdlib)."""
        plat_info: Dict[str, Any] = {
            "system": platform.system(),
            "release": platform.release(),
            "version": platform.version(),
            "machine": platform.machine(),
            "processor": platform.processor(),
            "python_version": platform.python_version(),
        }

        if _has_module("psutil"):
            try:
                import psutil

                vm = psutil.virtual_memory()
                sw = psutil.swap_memory()
                per_cpu = psutil.cpu_percent(interval=0.05, percpu=True)
                cpu_freq = psutil.cpu_freq()

                disks: List[Dict[str, Any]] = []
                for part in psutil.disk_partitions(all=False):
                    try:
                        usage = psutil.disk_usage(part.mountpoint)
                        disks.append(
                            {
                                "device": part.device,
                                "mountpoint": part.mountpoint,
                                "fstype": part.fstype,
                                "total_gb": round(usage.total / (1024 ** 3), 2),
                                "used_gb": round(usage.used / (1024 ** 3), 2),
                                "free_gb": round(usage.free / (1024 ** 3), 2),
                                "percent": usage.percent,
                            }
                        )
                    except Exception:
                        continue

                battery = None
                try:
                    bat = psutil.sensors_battery()
                    if bat is not None:
                        battery = {
                            "percent": round(float(bat.percent), 1),
                            "power_plugged": bool(bat.power_plugged),
                        }
                except Exception:
                    battery = None

                procs: List[Dict[str, Any]] = []
                for proc in psutil.process_iter(["pid", "name", "memory_info"]):
                    try:
                        info = proc.info
                        rss_mb = round((info["memory_info"].rss if info.get("memory_info") else 0) / (1024 ** 2), 1)
                        procs.append({"pid": info["pid"], "name": info.get("name") or "", "rss_mb": rss_mb})
                    except Exception:
                        continue
                procs.sort(key=lambda item: item["rss_mb"], reverse=True)

                plat_info["boot_time_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(psutil.boot_time()))
                return {
                    "ok": True,
                    "available": True,
                    "psutil_available": True,
                    "timestamp_utc": _utc_now_iso(),
                    "platform": plat_info,
                    "cpu": {
                        "physical_cores": psutil.cpu_count(logical=False),
                        "logical_cores": psutil.cpu_count(logical=True),
                        "total_percent": round(sum(per_cpu) / max(1, len(per_cpu)), 1),
                        "per_core_percent": per_cpu,
                        "current_freq_mhz": round(cpu_freq.current, 1) if cpu_freq else None,
                    },
                    "memory": {
                        "total_gb": round(vm.total / (1024 ** 3), 2),
                        "available_gb": round(vm.available / (1024 ** 3), 2),
                        "used_gb": round(vm.used / (1024 ** 3), 2),
                        "percent": vm.percent,
                        "swap_total_gb": round(sw.total / (1024 ** 3), 2),
                        "swap_used_gb": round(sw.used / (1024 ** 3), 2),
                    },
                    "disks": disks,
                    "battery": battery,
                    "top_processes_by_memory": procs[: max(1, min(50, int(top_n_processes)))],
                    "total_running_processes": len(procs),
                }
            except Exception:
                pass

        # Pure stdlib fallback
        cwd_usage = shutil.disk_usage(Path.cwd())
        load_avg = None
        if hasattr(os, "getloadavg"):
            try:
                load_avg = [round(v, 3) for v in os.getloadavg()]
            except OSError:
                load_avg = None

        mem_info: Dict[str, Any] = {"backend": "stdlib_minimal"}
        proc_meminfo = Path("/proc/meminfo")
        if proc_meminfo.is_file():
            try:
                vals: Dict[str, int] = {}
                for line in proc_meminfo.read_text(encoding="utf-8", errors="replace").splitlines():
                    if ":" in line:
                        k, rest = line.split(":", 1)
                        parts = rest.strip().split()
                        if parts and parts[0].isdigit():
                            vals[k.strip()] = int(parts[0]) * 1024
                if "MemTotal" in vals:
                    total = vals["MemTotal"]
                    avail = vals.get("MemAvailable", vals.get("MemFree", 0))
                    used = max(0, total - avail)
                    mem_info = {
                        "backend": "proc_meminfo",
                        "total_gb": round(total / (1024 ** 3), 2),
                        "available_gb": round(avail / (1024 ** 3), 2),
                        "used_gb": round(used / (1024 ** 3), 2),
                        "percent": round((used / max(1, total)) * 100.0, 1),
                    }
            except Exception:
                pass

        return {
            "ok": True,
            "available": True,
            "psutil_available": False,
            "timestamp_utc": _utc_now_iso(),
            "platform": plat_info,
            "cpu": {
                "logical_cores": os.cpu_count() or 1,
                "load_average": load_avg,
            },
            "memory": mem_info,
            "disks": [
                {
                    "mountpoint": str(Path.cwd()),
                    "total_gb": round(cwd_usage.total / (1024 ** 3), 2),
                    "used_gb": round(cwd_usage.used / (1024 ** 3), 2),
                    "free_gb": round(cwd_usage.free / (1024 ** 3), 2),
                    "percent": round((cwd_usage.used / max(1, cwd_usage.total)) * 100.0, 1),
                }
            ],
            "current_pid": os.getpid(),
            "hint": "Install optional `psutil` for per-process, GPU, and detailed memory telemetry.",
        }

    def magnetoreception_network(
        self,
        probe_hosts: Optional[Sequence[str]] = None,
        ports: Optional[Sequence[int]] = None,
        *,
        timeout_s: float = 0.5,
    ) -> Dict[str, Any]:
        """Inspect host network identity, optional psutil interfaces/sockets, and TCP port probes."""
        interfaces: Dict[str, Any] = {}
        listening_ports: List[Dict[str, Any]] = []
        psutil_ok = False

        if _has_module("psutil"):
            try:
                import psutil

                psutil_ok = True
                stats = psutil.net_if_stats()
                for nic, addrs in psutil.net_if_addrs().items():
                    st = stats.get(nic)
                    interfaces[nic] = {
                        "is_up": bool(st.isup) if st else False,
                        "speed_mbps": int(st.speed) if st else 0,
                        "addresses": [
                            {"family": getattr(a.family, "name", str(a.family)), "address": a.address}
                            for a in addrs
                        ],
                    }
                try:
                    for conn in psutil.net_connections(kind="inet"):
                        if conn.status == "LISTEN" and conn.laddr:
                            listening_ports.append(
                                {
                                    "laddr": f"{conn.laddr.ip}:{conn.laddr.port}",
                                    "port": int(conn.laddr.port),
                                    "pid": conn.pid,
                                }
                            )
                            if len(listening_ports) >= 50:
                                break
                except Exception:
                    pass
            except Exception:
                psutil_ok = False

        targets: List[Tuple[str, int, str]] = []
        if probe_hosts:
            for raw in probe_hosts:
                s = str(raw).strip()
                if not s:
                    continue
                if ":" in s and not s.startswith("["):
                    host, _, pstr = s.rpartition(":")
                    port = int(pstr) if pstr.isdigit() else 80
                    targets.append((host, port, s))
                else:
                    if ports:
                        for p in ports:
                            targets.append((s, int(p), f"{s}:{int(p)}"))
                    else:
                        targets.append((s, 80, f"{s}:80"))
        elif ports:
            for p in ports:
                targets.append(("127.0.0.1", int(p), f"127.0.0.1:{int(p)}"))
        else:
            for default_port in (8765, 8766, 9222, 11434):
                targets.append(("127.0.0.1", default_port, f"127.0.0.1:{default_port}"))

        probes: Dict[str, Any] = {}
        eff_timeout = max(0.05, min(float(timeout_s), 5.0))
        for host, port, label in targets:
            t0 = time.monotonic()
            try:
                with socket.create_connection((host, port), timeout=eff_timeout):
                    probes[label] = {
                        "reachable": True,
                        "host": host,
                        "port": port,
                        "latency_ms": round((time.monotonic() - t0) * 1000.0, 2),
                    }
            except Exception as exc:
                probes[label] = {
                    "reachable": False,
                    "host": host,
                    "port": port,
                    "latency_ms": round((time.monotonic() - t0) * 1000.0, 2),
                    "error": str(exc),
                }

        return {
            "ok": True,
            "available": True,
            "psutil_available": psutil_ok,
            "hostname": socket.gethostname(),
            "interfaces": interfaces,
            "listening_ports": listening_ports,
            "probes": probes,
        }

    def filesystem_watch_snapshot(
        self,
        path: Union[str, Path],
        snapshot_name: str = "default",
        compare: bool = True,
        *,
        max_files: int = 2000,
        glob_pattern: str = "*",
    ) -> Dict[str, Any]:
        """Take a stateful directory snapshot under ``$OMNI_HOME/state/fs_snapshots/`` and compute diffs."""
        root = Path(path).expanduser().resolve()
        if not root.is_dir():
            return {"ok": False, "available": True, "error": f"Directory not found: {path}"}

        cap = max(1, int(max_files))
        files_map: Dict[str, Dict[str, Any]] = {}
        count = 0

        for entry in sorted(root.rglob(glob_pattern)):
            if count >= cap:
                break
            if any(part in _SKIP_FS_DIRS for part in entry.relative_to(root).parts):
                continue
            if not entry.is_file() or entry.is_symlink():
                continue
            try:
                st = entry.stat()
                rel = entry.relative_to(root).as_posix()
                rec: Dict[str, Any] = {
                    "size": int(st.st_size),
                    "mtime_ns": int(st.st_mtime_ns),
                }
                if st.st_size <= 512 * 1024:
                    rec["sha256"] = hashlib.sha256(entry.read_bytes()).hexdigest()
                files_map[rel] = rec
                count += 1
            except OSError:
                continue

        safe_name = _sanitize_name(snapshot_name, default="default")
        snap_file = self.snapshots_dir / f"{safe_name}.json"

        added: List[str] = []
        modified: List[str] = []
        deleted: List[str] = []
        has_previous = False
        unchanged_count = len(files_map)

        if compare and snap_file.is_file():
            try:
                prev_payload = json.loads(snap_file.read_text(encoding="utf-8", errors="replace"))
                prev_files = prev_payload.get("files") if isinstance(prev_payload, dict) else None
                if isinstance(prev_files, dict):
                    has_previous = True
                    added = sorted(k for k in files_map if k not in prev_files)
                    deleted = sorted(k for k in prev_files if k not in files_map)
                    for k, cur_meta in files_map.items():
                        if k not in prev_files:
                            continue
                        prev_meta = prev_files[k]
                        cur_sha = cur_meta.get("sha256")
                        prev_sha = prev_meta.get("sha256")
                        if cur_sha is not None and prev_sha is not None:
                            changed = cur_sha != prev_sha
                        else:
                            changed = (
                                cur_meta.get("size") != prev_meta.get("size")
                                or cur_meta.get("mtime_ns") != prev_meta.get("mtime_ns")
                            )
                        if changed:
                            modified.append(k)
                    modified.sort()
                    unchanged_count = len(files_map) - len(added) - len(modified)
            except Exception:
                has_previous = False

        payload = {
            "snapshot_name": safe_name,
            "directory": str(root),
            "updated_at": _utc_now_iso(),
            "files": files_map,
        }
        _atomic_write_text(snap_file, json.dumps(payload, indent=2, ensure_ascii=False) + "\n")

        diff_obj: Optional[Dict[str, Any]] = (
            {
                "added": added,
                "modified": modified,
                "deleted": deleted,
                "unchanged_count": unchanged_count,
            }
            if has_previous
            else None
        )

        return {
            "ok": True,
            "available": True,
            "snapshot_name": safe_name,
            "snapshot_path": str(snap_file),
            "directory": str(root),
            "files_tracked": len(files_map),
            "compared": has_previous,
            "added": added,
            "modified": modified,
            "deleted": deleted,
            "unchanged_count": unchanged_count,
            "diff": diff_obj,
        }


class UniversalAdapter:
    """Cross-platform host discovery, masked provider status, completion router, and portable MCP registry."""

    def __init__(self, omni_home: Optional[Union[str, Path]] = None) -> None:
        self.omni_home = (
            Path(omni_home).expanduser().resolve() if omni_home is not None else get_omni_home().resolve()
        )

    def _default_env_path(self, env_path: Optional[Union[str, Path]] = None) -> Path:
        if env_path is not None and str(env_path).strip():
            return Path(env_path).expanduser()
        env_override = os.environ.get("OMNI_ENV_FILE", "").strip()
        if env_override:
            return Path(env_override).expanduser()
        return self.omni_home / ".env"

    def universal_env_discover(self) -> Dict[str, Any]:
        """Auto-discover OS platform, Python runtime, display state, and available dev/AI CLIs on PATH."""
        runtime_names = (
            "python",
            "python3",
            "uv",
            "uvx",
            "node",
            "npm",
            "npx",
            "git",
            "gh",
            "rg",
            "jq",
            "ffmpeg",
            "tesseract",
            "sqlite3",
        )
        cli_names = ("codex", "claude", "gemini", "agy", "opencode", "hermes", "ollama", "cursor", "aider")

        runtimes = {name: shutil.which(name) for name in runtime_names}
        ai_clis = {name: shutil.which(name) for name in cli_names}
        binaries = {k: v for k, v in {**runtimes, **ai_clis}.items() if v}

        return {
            "ok": True,
            "available": True,
            "version": __version__,
            "platform": sys.platform,
            "os_name": platform.system(),
            "os_release": platform.release(),
            "arch": platform.machine(),
            "python_executable": sys.executable,
            "python_version": platform.python_version(),
            "headless": _is_headless_env(),
            "omni_home": str(self.omni_home),
            "binaries": binaries,
            "available_runtimes": sorted(k for k, v in runtimes.items() if v),
            "available_ai_clis": sorted(k for k, v in ai_clis.items() if v),
            "missing_ai_clis": sorted(k for k, v in ai_clis.items() if not v),
        }

    def universal_auth_status(self, env_path: Optional[Union[str, Path]] = None) -> Dict[str, Any]:
        """Return strictly masked provider auth readiness (wraps ``collaboration.list_providers``; ZERO raw keys)."""
        target_env = self._default_env_path(env_path)
        provider_summary = collaboration.list_providers(env_path=target_env)
        peers = collaboration.detect_peers()

        home = Path.home()
        cli_sessions = {
            "codex": {
                "cli_available": bool(peers.get("codex", {}).get("available")),
                "config_present": (home / ".codex" / "auth.json").is_file() or (home / ".codex" / "config.toml").is_file(),
            },
            "claude": {
                "cli_available": bool(peers.get("claude", {}).get("available")),
                "config_present": (home / ".claude" / ".credentials.json").is_file() or (home / ".claude.json").is_file(),
            },
            "gemini": {
                "cli_available": bool(peers.get("gemini", {}).get("available")),
                "config_present": (home / ".gemini" / "oauth_creds.json").is_file(),
            },
            "agy": {
                "cli_available": bool(peers.get("agy", {}).get("available")),
                "config_present": (home / ".gemini" / "antigravity").is_dir(),
            },
            "opencode": {
                "cli_available": bool(peers.get("opencode", {}).get("available")),
                "config_present": (home / ".local" / "share" / "opencode" / "auth.json").is_file(),
            },
            "hermes": {
                "cli_available": bool(peers.get("hermes", {}).get("available")),
                "config_present": (home / ".hermes").is_dir(),
            },
        }

        return {
            "ok": True,
            "available": True,
            "env_file": provider_summary["env_file"],
            "env_file_exists": provider_summary["env_file_exists"],
            "active_provider": provider_summary["active_provider"],
            "provider_count": provider_summary["provider_count"],
            "configured_count": provider_summary["configured_count"],
            "configured_providers": provider_summary["configured_providers"],
            "providers": provider_summary["providers"],
            "cli_sessions": cli_sessions,
        }

    def universal_complete(
        self,
        prompt: str,
        *,
        provider: str = "auto",
        model: Optional[str] = None,
        system: Optional[str] = None,
        dry_run: bool = False,
        env_path: Optional[Union[str, Path]] = None,
        timeout: int = 30,
        max_tokens: int = 1024,
    ) -> Dict[str, Any]:
        """Route a prompt through Omni Suite's 10-provider ``RouterClient`` (supports dry_run)."""
        text = str(prompt or "").strip()
        if not text:
            return {"ok": False, "error": "prompt must be non-empty"}

        target_env = self._default_env_path(env_path)
        client = collaboration.RouterClient(provider=provider, env_path=target_env)
        messages: List[Dict[str, Any]] = []
        if system and str(system).strip():
            messages.append({"role": "system", "content": str(system).strip()})
        messages.append({"role": "user", "content": text})

        return client.chat_completion(
            messages,
            model=model,
            timeout=int(timeout),
            max_tokens=int(max_tokens),
            dry_run=bool(dry_run),
        )

    def universal_portable_registry(
        self,
        output_path: Optional[Union[str, Path]] = None,
    ) -> Dict[str, Any]:
        """Generate a portable, cross-platform MCP registry including the 5 built-in Omni Suite servers."""
        py_cmd = "python3" if not IS_WINDOWS and shutil.which("python3") else "python"

        def _entry_cmd(cli_name: str, module_args: List[str]) -> Tuple[str, List[str]]:
            if shutil.which(cli_name):
                return cli_name, []
            return py_cmd, module_args

        gw_cmd, gw_args = _entry_cmd("omni-gateway", ["-m", "omni_suite.meta_gateway"])
        hr_cmd, hr_args = _entry_cmd("omni-harness", ["-m", "omni_suite.mcp_server", "--transport", "stdio"])
        sn_cmd, sn_args = _entry_cmd("omni-senses", ["-m", "omni_suite.senses_mcp", "--stdio"])
        cm_cmd, cm_args = _entry_cmd("omni-commander", ["-m", "omni_suite.commander"])
        br_cmd, br_args = _entry_cmd("omni-bridge", ["-m", "omni_suite.peer_bridge"])

        servers: Dict[str, Dict[str, Any]] = {
            "omni-gateway": {
                "kind": "stdio",
                "command": gw_cmd,
                "args": gw_args,
                "env": {"OMNI_HOME": "${OMNI_HOME}"},
                "capabilities": ["mcp-gateway", "lazy-tool-discovery", "token-reduction"],
                "priority": 100,
                "enabled": True,
            },
            "omni-harness": {
                "kind": "stdio",
                "command": hr_cmd,
                "args": hr_args,
                "env": {"OMNI_HOME": "${OMNI_HOME}"},
                "capabilities": ["shell-compression", "cas-file-edits", "memory", "skills", "context-guard"],
                "priority": 98,
                "enabled": True,
            },
            "omni-senses": {
                "kind": "stdio",
                "command": sn_cmd,
                "args": sn_args,
                "env": {"OMNI_HOME": "${OMNI_HOME}"},
                "capabilities": [
                    "vision",
                    "audio",
                    "motor",
                    "proprioception",
                    "network",
                    "filesystem-watch",
                    "lcu-computer-use",
                    "universal-adapter",
                ],
                "priority": 96,
                "enabled": True,
            },
            "omni-commander": {
                "kind": "stdio",
                "command": cm_cmd,
                "args": cm_args,
                "env": {"OMNI_HOME": "${OMNI_HOME}"},
                "capabilities": ["decoupled-harnesses", "v4a-patch", "long-horizon", "dom-distill", "rea-static"],
                "priority": 94,
                "enabled": True,
            },
            "omni-bridge": {
                "kind": "stdio",
                "command": br_cmd,
                "args": br_args,
                "env": {"OMNI_HOME": "${OMNI_HOME}"},
                "capabilities": ["cross-agent-bridge", "peer-review", "collaboration-queue", "multi-provider"],
                "priority": 92,
                "enabled": True,
            },
        }

        registry: Dict[str, Any] = {
            "version": 2,
            "generated_by": f"omni-suite/{__version__}",
            "platform": sys.platform,
            "servers": servers,
        }

        result: Dict[str, Any] = {
            "ok": True,
            "available": True,
            "server_count": len(servers),
            "server_names": list(servers.keys()),
            "registry": registry,
        }
        if output_path is not None and str(output_path).strip():
            out_p = Path(output_path).expanduser().resolve()
            _atomic_write_text(out_p, json.dumps(registry, indent=2, ensure_ascii=False) + "\n")
            result["written_to"] = str(out_p)
        return result


__all__ = ["SensoryEngine", "UniversalAdapter"]
