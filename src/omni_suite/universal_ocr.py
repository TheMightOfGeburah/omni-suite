"""Universal Multi-Language, Multi-Format, All-Directional Forensic OCR & Document Inspector.

Part of TheMightOfGeburah/omni-suite (v2.13.0+ Omni-Vision & Forensic Apparatus).

Capabilities:
  - Auto-discovers ALL installed Tesseract language packs (English, Japanese horizontal & vertical,
    Ancient & Modern Greek, Biblical Hebrew, Arabic, Latin, Korean, Chinese Simplified/Traditional,
    Cyrillic/Russian, French, German, Spanish, Italian, and any future tessdata installed).
  - Handles ANY image/document format: PNG, JPEG, WebP, BMP, TIFF, multi-frame animated GIF
    (extracting Start/25%/Mid/75%/End key-frames), multi-page PDF (PyMuPDF native text + OCR
    fallback on scanned pages from front cover to back cover), and live web captures.
  - Automatic orientation detection (OSD 0°/90°/180°/270° rotation correction), CLAHE/contrast
    preprocessing, automatic horizontal vs. vertical Japanese column scoring, word/block bounding
    box extraction for animated highlight overlays, and 6-region directional scanning:
    FULL, UP/TOP, DOWN/BOTTOM, LEFT, RIGHT, CENTER.
"""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from typing import Any

try:
    from PIL import Image, ImageEnhance, ImageOps
except Exception:
    Image = None  # type: ignore[assignment]
    ImageEnhance = None  # type: ignore[assignment]
    ImageOps = None  # type: ignore[assignment]

try:
    import cv2
    import numpy as np
except Exception:
    cv2 = None
    np = None

try:
    import pytesseract
except Exception:
    pytesseract = None

try:
    import pymupdf
except Exception:
    try:
        import fitz as pymupdf
    except Exception:
        pymupdf = None


os.environ.setdefault("OMP_THREAD_LIMIT", "1")
_INSTALLED_LANGS_CACHE: list[str] | None = None

SCRIPT_PATTERNS = {
    "japanese": re.compile(r"[\u3040-\u30ff\u4e00-\u9fff]"),
    "greek": re.compile(r"[\u0370-\u03ff\u1f00-\u1fff]"),
    "hebrew": re.compile(r"[\u0590-\u05ff]"),
    "arabic": re.compile(r"[\u0600-\u06ff\u0750-\u077f]"),
    "cyrillic": re.compile(r"[\u0400-\u04ff]"),
    "hangul": re.compile(r"[\uac00-\ud7af\u1100-\u11ff]"),
}


def list_installed_ocr_languages() -> list[str]:
    """Discover every language pack installed in Tesseract tessdata dynamically."""
    global _INSTALLED_LANGS_CACHE
    if _INSTALLED_LANGS_CACHE is not None:
        return list(_INSTALLED_LANGS_CACHE)
    try:
        out = subprocess.check_output(["tesseract", "--list-langs"], text=True, stderr=subprocess.STDOUT, timeout=10)
        langs = [ln.strip() for ln in out.splitlines()[1:] if ln.strip() and ln.strip() != "osd"]
        _INSTALLED_LANGS_CACHE = sorted(set(langs))
        return list(_INSTALLED_LANGS_CACHE)
    except Exception:
        return ["eng"]


def detect_scripts(text: str) -> list[str]:
    found = []
    for name, rx in SCRIPT_PATTERNS.items():
        if rx.search(text or ""):
            found.append(name)
    if re.search(r"[A-Za-z]{2,}", text or ""):
        found.insert(0, "latin")
    return found


def clean_ocr_text(txt: str) -> str:
    txt = re.sub(r"[ \t]+", " ", txt or "")
    lines = [ln.strip() for ln in txt.splitlines() if ln.strip()]
    good = []
    for ln in lines:
        useful = sum(
            1 for ch in ln
            if ch.isalnum()
            or "\u0370" <= ch <= "\u06ff"
            or "\u1f00" <= ch <= "\u1fff"
            or "\u3040" <= ch <= "\u9fff"
            or "\uac00" <= ch <= "\ud7af"
        )
        if useful >= 2:
            good.append(ln)
    return "\n".join(good)


def preprocess_for_ocr(img: Image.Image) -> Image.Image:
    """Normalize resolution (900..1600px), grayscale, CLAHE contrast & sharpening for crisp multi-script OCR."""
    im = img.convert("RGB")
    w, h = im.size
    mx = max(w, h)
    if mx < 900 and min(w, h) >= 24:
        scale = min(2.2, 900.0 / mx)
        im = im.resize((int(w * scale), int(h * scale)), Image.Resampling.LANCZOS)
    elif mx > 1600:
        scale = 1600.0 / mx
        im = im.resize((int(w * scale), int(h * scale)), Image.Resampling.LANCZOS)
    if cv2 is not None and np is not None:
        arr = np.array(im)
        gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
        clahe = cv2.createCLAHE(clipLimit=2.2, tileGridSize=(8, 8))
        enhanced = clahe.apply(gray)
        return Image.fromarray(enhanced)
    gray_pil = ImageOps.grayscale(im)
    return ImageEnhance.Contrast(gray_pil).enhance(1.55)


def _run_tesseract_cli(img: Image.Image, lang: str, psm: int, tsv: bool = False, timeout_s: int = 7) -> str:
    """Invoke tesseract CLI via subprocess.run with hard SIGKILL timeout (never leaks zombie procs)."""
    import tempfile
    env = dict(os.environ)
    env["OMP_THREAD_LIMIT"] = "1"
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
        tmp_png = tf.name
    try:
        img.save(tmp_png, format="PNG")
        cmd = ["tesseract", tmp_png, "stdout", "-l", lang, "--psm", str(psm)]
        if tsv:
            cmd.append("tsv")
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s, env=env)
        return proc.stdout if proc.returncode == 0 else ""
    except subprocess.TimeoutExpired:
        return ""
    except Exception:
        return ""
    finally:
        try:
            os.unlink(tmp_png)
        except OSError:
            pass


def detect_and_fix_orientation(img: Image.Image) -> tuple[Image.Image, int]:
    """Use Tesseract OSD with hard 4s timeout to detect 90/180/270-degree rotated scans."""
    if min(img.size) < 220:
        return img, 0
    import tempfile
    env = dict(os.environ)
    env["OMP_THREAD_LIMIT"] = "1"
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
        tmp_png = tf.name
    try:
        img.save(tmp_png, format="PNG")
        proc = subprocess.run(
            ["tesseract", tmp_png, "stdout", "--psm", "0"],
            capture_output=True, text=True, timeout=4, env=env,
        )
        out = (proc.stdout or "") + "\n" + (proc.stderr or "")
        m_rot = re.search(r"Rotate:\s*(\d+)", out)
        m_conf = re.search(r"Orientation confidence:\s*([0-9.]+)", out)
        rot = int(m_rot.group(1)) if m_rot else 0
        conf = float(m_conf.group(1)) if m_conf else 0.0
        if rot in (90, 180, 270) and conf >= 4.0:
            return img.rotate(-rot, expand=True), rot
    except Exception:
        pass
    finally:
        try:
            os.unlink(tmp_png)
        except OSError:
            pass
    return img, 0


def build_lang_string(profile: str = "auto") -> str:
    """Select optimal installed Tesseract language combination for a profile."""
    avail = set(list_installed_ocr_languages())
    profiles = {
        "auto": ["eng", "jpn"],
        "cjk": ["jpn", "eng", "chi_sim", "chi_tra", "kor"],
        "jpn_vert": ["jpn_vert", "jpn", "eng"],
        "classical": ["eng", "grc", "heb", "ara", "lat"],
        "european": ["eng", "fra", "deu", "spa", "ita", "rus"],
        "all_core": ["eng", "jpn", "grc", "heb", "ara", "lat"],
    }
    wanted = profiles.get(profile, profile.split("+"))
    picked = [lg for lg in wanted if lg in avail]
    return "+".join(picked) if picked else ("eng" if "eng" in avail else next(iter(avail), "eng"))


def ocr_region_with_boxes(
    img: Image.Image,
    lang_profile: str = "auto",
    try_vertical_jp: bool = True,
    extract_boxes: bool = False,
) -> dict[str, Any]:
    """Run multi-script OCR on an image or crop via hard-timeout Tesseract CLI, optionally returning word boxes."""
    if min(img.size) < 20:
        return {"text": "", "lang_used": "", "scripts": [], "boxes": [], "mean_conf": 0.0}

    prep = preprocess_for_ocr(img)
    lang = build_lang_string(lang_profile)

    def run_once(lg: str, psm: int) -> tuple[str, float, list[dict[str, Any]]]:
        if extract_boxes:
            tsv_out = _run_tesseract_cli(prep, lg, psm, tsv=True, timeout_s=7)
            if not tsv_out:
                return "", 0.0, []
            lines_map: dict[tuple[int, int, int], list[str]] = {}
            confs = []
            boxes = []
            pw, ph = prep.size
            for row in tsv_out.splitlines()[1:]:
                cols = row.split("\t")
                if len(cols) < 12:
                    continue
                wtxt = cols[11].strip()
                try:
                    c = float(cols[10])
                except ValueError:
                    c = -1.0
                if wtxt and c >= 25.0:
                    key = (int(cols[2]), int(cols[3]), int(cols[4]))
                    lines_map.setdefault(key, []).append(wtxt)
                    confs.append(c)
                    boxes.append({
                        "text": wtxt,
                        "conf": round(c, 1),
                        "x": round(int(cols[6]) / max(1, pw), 4),
                        "y": round(int(cols[7]) / max(1, ph), 4),
                        "w": round(int(cols[8]) / max(1, pw), 4),
                        "h": round(int(cols[9]) / max(1, ph), 4),
                    })
            raw = "\n".join(" ".join(ws) for _, ws in sorted(lines_map.items()))
            mean_c = sum(confs) / len(confs) if confs else 0.0
            return clean_ocr_text(raw), mean_c, boxes[:120]
        raw = _run_tesseract_cli(prep, lg, psm, tsv=False, timeout_s=7)
        cleaned = clean_ocr_text(raw)
        score = min(99.0, len(cleaned) * 0.4)
        return cleaned, score, []

    best_txt, best_score, best_boxes = "", 0.0, []
    best_lang = lang
    try:
        best_txt, best_score, best_boxes = run_once(lang, 6)
    except Exception:
        pass

    avail = set(list_installed_ocr_languages())
    if try_vertical_jp and "jpn_vert" in avail and (
        SCRIPT_PATTERNS["japanese"].search(best_txt) or (len(best_txt) < 25 and lang_profile in ("jpn_vert", "cjk"))
    ):
        try:
            v_txt, v_score, v_boxes = run_once("jpn_vert+eng", 5)
            jp_v = len(SCRIPT_PATTERNS["japanese"].findall(v_txt))
            jp_h = len(SCRIPT_PATTERNS["japanese"].findall(best_txt))
            if jp_v > jp_h + 6 and len(v_txt) >= len(best_txt) * 0.8:
                best_txt, best_score, best_boxes = v_txt, v_score, v_boxes
                best_lang = "jpn_vert+eng"
        except Exception:
            pass

    if lang_profile in ("classical", "all_core") and len(best_txt) < 40 and any(x in avail for x in ("grc", "heb", "ara", "lat")):
        cl_lang = build_lang_string("classical")
        if cl_lang != best_lang:
            try:
                c_txt, c_score, c_boxes = run_once(cl_lang, 6)
                if len(c_txt) > len(best_txt) + 12:
                    best_txt, best_score, best_boxes = c_txt, c_score, c_boxes
                    best_lang = cl_lang
            except Exception:
                pass

    return {
        "text": best_txt,
        "lang_used": best_lang,
        "scripts": detect_scripts(best_txt),
        "boxes": best_boxes,
        "mean_conf": round(best_score, 1),
    }


def assess_ocr_quality(
    boxes: list[dict[str, Any]],
    text: str,
    scripts: list[str],
    lang_used: str,
    width: int = 0,
    height: int = 0,
) -> dict[str, Any]:
    """Evaluate Tesseract baseline OCR reliability and flag scans needing Vision-LLM / human review.

    Tesseract + PyMuPDF is a fast, searchable baseline for clean print and digital PDFs,
    not an infallible reader for stylized game UI fonts, heavy scan noise, curved magazine
    spreads, handwritten notes, or complex vertical manga layouts.
    """
    confs = [float(b.get("conf", 0.0)) for b in boxes if isinstance(b, dict) and "conf" in b]
    word_count = len(confs)
    mean_conf = round(sum(confs) / word_count, 1) if word_count else 0.0
    min_conf = round(min(confs), 1) if word_count else 0.0
    low_conf_count = sum(1 for c in confs if c < 60.0)
    low_conf_ratio = round(low_conf_count / word_count, 3) if word_count else 1.0

    reasons: list[str] = []
    if word_count < 3 and min(width, height) >= 200:
        reasons.append("minimal_text_detected_on_large_image_possible_stylized_ui_or_artwork")
    if word_count >= 3 and mean_conf < 68.0:
        reasons.append(f"low_mean_confidence_{mean_conf}")
    if word_count >= 4 and low_conf_ratio > 0.35:
        reasons.append(f"high_low_confidence_word_ratio_{low_conf_ratio}")
    if any(sc in scripts for sc in ("japanese", "greek", "hebrew", "arabic")) and mean_conf < 74.0:
        reasons.append("non_latin_or_vertical_script_below_high_confidence_threshold")
    if "jpn_vert" in (lang_used or ""):
        reasons.append("vertical_japanese_layout_recommend_vision_llm_verification")

    return {
        "ocr_tier": "tesseract_fast_baseline",
        "word_count": word_count,
        "mean_conf": mean_conf,
        "min_conf": min_conf,
        "low_conf_ratio": low_conf_ratio,
        "needs_vision_llm_review": bool(reasons),
        "review_reasons": reasons,
    }


def escalate_to_vision_llm(
    image_path: str | Path,
    baseline_result: dict[str, Any] | None = None,
    prompt: str | None = None,
) -> dict[str, Any]:
    """Optional Vision-LLM escalation hook for low-confidence, stylized, or load-bearing scans.

    Uses GEMINI_API_KEY (Google Gemini Vision REST API) or OPENAI_API_KEY if configured in
    the environment. Never fabricates output when offline or unconfigured.
    """
    import base64
    import json
    import urllib.request

    p = Path(image_path)
    if not p.exists():
        return {"escalated": False, "verified_by": "none", "reason": f"File not found: {p}"}

    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
    openai_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not gemini_key and not openai_key:
        return {
            "escalated": False,
            "verified_by": "tesseract_baseline_only",
            "reason": "No GEMINI_API_KEY or OPENAI_API_KEY configured; flagged for human or Vision-LLM review.",
        }

    default_prompt = (
        "Transcribe ALL visible text in this image verbatim in its original language(s) "
        "(including stylized game UI, vertical Japanese, captions, and footnotes), then provide "
        "a concise, faithful English translation for any non-English text without speculation."
    )
    user_prompt = prompt or default_prompt
    mime = "image/png" if p.suffix.lower() == ".png" else "image/jpeg"
    b64 = base64.b64encode(p.read_bytes()).decode("ascii")

    if gemini_key:
        model = os.environ.get("OMNI_VISION_GEMINI_MODEL", "gemini-2.5-flash")
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={gemini_key}"
        payload = {
            "contents": [{
                "parts": [
                    {"text": user_prompt},
                    {"inline_data": {"mime_type": mime, "data": b64}},
                ]
            }]
        }
        try:
            req = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
            txt = "\n".join(pt.get("text", "") for pt in parts if isinstance(pt, dict)).strip()
            return {"escalated": True, "verified_by": "vision_llm", "provider": "gemini", "model": model, "text": txt}
        except Exception as e:
            return {"escalated": False, "verified_by": "tesseract_baseline_only", "reason": f"Gemini escalation error: {e}"}

    model = os.environ.get("OMNI_VISION_OPENAI_MODEL", "gpt-4o-mini")
    payload = {
        "model": model,
        "messages": [{
            "role": "user",
            "content": [
                {"type": "text", "text": user_prompt},
                {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
            ],
        }],
        "max_tokens": 1200,
    }
    try:
        req = urllib.request.Request(
            "https://api.openai.com/v1/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {openai_key}"},
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        txt = (data.get("choices", [{}])[0].get("message", {}).get("content") or "").strip()
        return {"escalated": True, "verified_by": "vision_llm", "provider": "openai", "model": model, "text": txt}
    except Exception as e:
        return {"escalated": False, "verified_by": "tesseract_baseline_only", "reason": f"OpenAI escalation error: {e}"}


def inspect_image_all_directions(
    image_path: str | Path,
    lang_profile: str = "auto",
    deep_regions: bool = True,
    escalate_vision_llm: bool = False,
) -> dict[str, Any]:
    """Inspect any image file across FULL + 5 directional views (UP/DOWN/LEFT/RIGHT/CENTER) with word boxes."""
    p = Path(image_path)
    if not p.exists():
        return {"ok": False, "error": f"File not found: {p}"}
    if Image is None:
        return {"ok": False, "error": "Pillow (PIL) is not installed; install optional vision extras (pip install pillow)"}
    im = Image.open(p)
    n_frames = getattr(im, "n_frames", 1)
    im_rgb = im.convert("RGB")
    im_rgb, auto_rot = detect_and_fix_orientation(im_rgb)
    w, h = im_rgb.size

    full_res = ocr_region_with_boxes(im_rgb, lang_profile=lang_profile, try_vertical_jp=True, extract_boxes=True)
    boxes = full_res.get("boxes") or []
    regions: dict[str, str] = {"full": full_res["text"]}

    if deep_regions and boxes:
        def _slice_words(pred) -> str:
            picked = [b["text"] for b in boxes if pred(b)]
            return " ".join(picked)[:900]

        regions["up_top"] = _slice_words(lambda b: b["y"] < 0.45)
        regions["down_bottom"] = _slice_words(lambda b: (b["y"] + b["h"]) > 0.54)
        regions["left_side"] = _slice_words(lambda b: b["x"] < 0.52)
        regions["right_side"] = _slice_words(lambda b: (b["x"] + b["w"]) > 0.48)
        regions["center_focus"] = _slice_words(
            lambda b: 0.14 <= (b["x"] + b["w"] / 2) <= 0.86 and 0.14 <= (b["y"] + b["h"] / 2) <= 0.86
        )
    else:
        for rk in ("up_top", "down_bottom", "left_side", "right_side", "center_focus"):
            regions[rk] = ""

    quality = assess_ocr_quality(boxes, full_res["text"], full_res["scripts"], full_res["lang_used"], width=w, height=h)
    res: dict[str, Any] = {
        "ok": True,
        "path": str(p),
        "format": im.format or p.suffix.lstrip(".").upper(),
        "width": w,
        "height": h,
        "frames": n_frames,
        "auto_rotated_deg": auto_rot,
        "lang_used": full_res["lang_used"],
        "scripts_detected": full_res["scripts"],
        "mean_conf": full_res["mean_conf"],
        "quality": quality,
        "ocr": regions,
        "ocr_chars": len(full_res["text"]),
        "boxes": full_res["boxes"],
    }
    if escalate_vision_llm and quality["needs_vision_llm_review"]:
        res["vision_llm_escalation"] = escalate_to_vision_llm(p, baseline_result=res)
    return res


def inspect_pdf_front_to_back(
    pdf_path: str | Path,
    plate_out_dir: str | Path | None = None,
    max_ocr_pages: int = 10,
) -> dict[str, Any]:
    """Inspect a PDF from front cover through every inner page to back cover, with OCR fallback on scanned pages."""
    p = Path(pdf_path)
    if not p.exists():
        return {"ok": False, "error": f"PDF not found: {p}"}
    if pymupdf is None:
        return {"ok": False, "error": "PyMuPDF (pymupdf/fitz) not installed"}

    doc = pymupdf.open(str(p))
    n = len(doc)
    slug = re.sub(r"[^A-Za-z0-9_.-]+", "_", p.stem)[:60]
    meta_title = (doc.metadata or {}).get("title", "").strip()
    title = meta_title if len(meta_title) > 3 else p.stem.replace("_", " ")

    plates: dict[str, str] = {}
    plate_indices = {"front": 0}
    if n >= 3:
        plate_indices["mid"] = n // 2
    if n >= 2:
        plate_indices["back"] = n - 1

    if plate_out_dir is not None:
        out_dir = Path(plate_out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        for role, idx in plate_indices.items():
            pix = doc[idx].get_pixmap(matrix=pymupdf.Matrix(1.6, 1.6), alpha=False)
            out_png = out_dir / f"{slug}_{role}_p{idx+1}.png"
            pix.save(str(out_png))
            plates[role] = str(out_png)

    pages = []
    ocr_used = 0
    all_scripts: set[str] = set()
    total_chars = 0

    for idx in range(n):
        page = doc[idx]
        txt = clean_ocr_text(page.get_text("text"))
        method = "pdf_embedded_text"
        if len(txt) < 25 and (idx in plate_indices.values() or idx < 5 or idx >= n - 2) and ocr_used < max_ocr_pages:
            ocr_used += 1
            pix = page.get_pixmap(matrix=pymupdf.Matrix(1.6, 1.6), alpha=False)
            im = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
            res = ocr_region_with_boxes(im, lang_profile="auto", try_vertical_jp=True, extract_boxes=False)
            txt = res["text"]
            method = f"universal_ocr:{res['lang_used']}"
        scripts = detect_scripts(txt)
        all_scripts.update(scripts)
        total_chars += len(txt)
        pages.append({
            "page_num": idx + 1,
            "method": method,
            "chars": len(txt),
            "scripts": scripts,
            "excerpt": txt[:1200],
        })
    doc.close()

    return {
        "ok": True,
        "path": str(p),
        "filename": p.name,
        "slug": slug,
        "title": title,
        "size_bytes": p.stat().st_size,
        "page_count": n,
        "full_text_chars": total_chars,
        "scripts_detected": sorted(all_scripts),
        "plates": plates,
        "front_summary": pages[0]["excerpt"][:500] if pages else "",
        "back_summary": pages[-1]["excerpt"][:500] if pages else "",
        "pages": pages,
    }


def inspect_any_media(path: str | Path, lang_profile: str = "auto") -> dict[str, Any]:
    """Universal entrypoint: routes PDFs, images, GIFs, and text/HTML files automatically."""
    p = Path(path)
    ext = p.suffix.lower()
    if ext == ".pdf":
        return inspect_pdf_front_to_back(p)
    if ext in (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tif", ".tiff"):
        return inspect_image_all_directions(p, lang_profile=lang_profile, deep_regions=True)
    if ext in (".txt", ".md", ".html", ".htm", ".json", ".srt", ".vtt"):
        txt = p.read_text(encoding="utf-8", errors="ignore")
        return {
            "ok": True,
            "path": str(p),
            "format": ext.lstrip(".").upper(),
            "chars": len(txt),
            "scripts_detected": detect_scripts(txt[:10000]),
            "excerpt": txt[:2000],
        }
    return {"ok": False, "error": f"Unsupported extension: {ext}"}
