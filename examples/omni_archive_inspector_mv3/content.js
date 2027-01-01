// ==UserScript==
// @name         Sonic Master Lore Archive — All-Angles Forensic Scan & Notation Inspector (v5.0.0)
// @namespace    https://sonic-master-lore-archive.pages.dev/
// @version      5.0.0
// @description  Inspect any scan on sonic-master-lore-archive.pages.dev across ALL angles (Full, Top, Bottom, Left, Right, Center, Rotate, Contrast), view 17-language OCR & notations, copy citations, download high-res media, and trigger accessible audio read-aloud. Strictly scoped to sonic-master-lore-archive.pages.dev (zero third-party/YouTube automation).
// @author       The Might Of Geburah
// @match        https://sonic-master-lore-archive.pages.dev/*
// @grant        none
// @run-at       document-idle
// ==/UserScript==

(function () {
  "use strict";
  if (window.__SONIC_OMNI_INSPECTOR_V5__) return;
  window.__SONIC_OMNI_INSPECTOR_V5__ = true;

  let notationsCache = null;

  async function loadNotations() {
    if (notationsCache) return notationsCache;
    try {
      const r = await fetch("/notations_index_v5.json", { cache: "force-cache" });
      if (r.ok) notationsCache = await r.json();
    } catch {
      notationsCache = { scans: [], pdfs: [], gifs: [], websites: [] };
    }
    return notationsCache || { scans: [], pdfs: [], gifs: [], websites: [] };
  }

  function injectStyles() {
    if (document.getElementById("omni-v5-inspector-css")) return;
    const style = document.createElement("style");
    style.id = "omni-v5-inspector-css";
    style.textContent = `
      dialog#omni-v5-dialog:modal {
        overscroll-behavior: contain;
        max-width: 96vw;
        width: 1180px;
        max-height: 94vh;
        background: #0a1020;
        color: #f0f4ff;
        border: 2px solid #38bdf8;
        border-radius: 14px;
        padding: 0;
        box-shadow: 0 24px 80px rgba(0, 0, 0, 0.85);
        font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
      }
      dialog#omni-v5-dialog::backdrop {
        background: rgba(2, 6, 18, 0.84);
        overflow: hidden;
        overscroll-behavior: contain;
      }
      dialog#omni-v5-dialog[open] { display: flex; flex-direction: column; }
      .omni-v5-hdr {
        display: flex; align-items: center; justify-content: space-between; gap: 12px;
        padding: 12px 18px; background: #0f172a; border-bottom: 1px solid #1e293b;
      }
      .omni-v5-hdr h1 { font-size: 16px; margin: 0; color: #38bdf8; }
      .omni-v5-body {
        display: grid; grid-template-columns: 1.55fr 1fr; gap: 14px;
        padding: 14px 18px; overflow: auto; flex: 1;
      }
      @media (max-width: 860px) { .omni-v5-body { grid-template-columns: 1fr; } }
      .omni-v5-stage {
        position: relative; background: #030712; border: 1px solid #1e293b;
        border-radius: 10px; overflow: hidden; min-height: 440px;
        display: flex; align-items: center; justify-content: center;
      }
      .omni-v5-stage img {
        max-width: 100%; max-height: 62vh; transition: transform 0.25s ease, filter 0.2s ease;
        transform-origin: center center; display: block;
      }
      .omni-v5-controls {
        display: flex; flex-wrap: wrap; gap: 6px; padding: 10px 18px;
        background: #0f172a; border-top: 1px solid #1e293b;
      }
      .omni-v5-btn {
        background: #1e293b; color: #e2e8f0; border: 1px solid #334155;
        border-radius: 6px; padding: 6px 10px; font-size: 12px; font-weight: 600;
        cursor: pointer;
      }
      .omni-v5-btn:hover, .omni-v5-btn:focus-visible { background: #0284c7; color: #fff; border-color: #38bdf8; }
      .omni-v5-side {
        display: flex; flex-direction: column; gap: 10px; font-size: 13px; line-height: 1.5;
      }
      .omni-v5-box {
        background: #0f172a; border: 1px solid #1e293b; border-radius: 8px; padding: 10px 12px;
      }
      .omni-v5-box h2 { font-size: 13px; margin: 0 0 6px; color: #facc15; text-transform: uppercase; letter-spacing: 0.04em; }
      .omni-v5-ocr {
        white-space: pre-wrap; max-height: 220px; overflow: auto;
        font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12px; color: #e2e8f0;
      }
      .omni-v5-badge-btn {
        position: fixed; right: 16px; bottom: 16px; z-index: 9999;
        background: #0284c7; color: #fff; border: 2px solid #7dd3fc;
        border-radius: 999px; padding: 10px 16px; font-weight: 700; font-size: 13px;
        box-shadow: 0 8px 24px rgba(0, 0, 0, 0.5); cursor: pointer;
      }
    `;
    document.head.appendChild(style);
  }

  let state = { zoom: 1, tx: 0, ty: 0, rot: 0, flipX: 1, contrast: false, invert: false, region: "full" };
  let activeScan = null;

  function applyTransform(imgEl) {
    imgEl.style.transform = `translate(${state.tx}%, ${state.ty}%) scale(${state.zoom}) rotate(${state.rot}deg) scaleX(${state.flipX})`;
    const filters = [];
    if (state.contrast) filters.push("contrast(1.55) brightness(1.08)");
    if (state.invert) filters.push("invert(1)");
    imgEl.style.filter = filters.join(" ") || "none";
  }

  function ensureDialog() {
    let dlg = document.getElementById("omni-v5-dialog");
    if (dlg) return dlg;
    dlg = document.createElement("dialog");
    dlg.id = "omni-v5-dialog";
    dlg.setAttribute("closedby", "any");
    dlg.setAttribute("aria-labelledby", "omni-v5-title");
    dlg.innerHTML = `
      <div class="omni-v5-hdr">
        <h1 id="omni-v5-title">All-Angles Forensic Scan Inspector (v5.0)</h1>
        <form method="dialog"><button class="omni-v5-btn" value="close" autofocus>Close (Esc)</button></form>
      </div>
      <div class="omni-v5-body">
        <div class="omni-v5-stage"><img id="omni-v5-img" alt="Inspected archive scan"></div>
        <div class="omni-v5-side">
          <div class="omni-v5-box">
            <h2>Source & Provenance</h2>
            <div id="omni-v5-meta"></div>
          </div>
          <div class="omni-v5-box">
            <h2>17-Language OCR (<span id="omni-v5-region-lbl">FULL</span>)</h2>
            <div id="omni-v5-ocr" class="omni-v5-ocr">Loading forensic OCR...</div>
          </div>
          <div class="omni-v5-box">
            <h2>Scholarly Notation & Audio Read-Aloud</h2>
            <div id="omni-v5-notes"></div>
            <div style="margin-top:8px;display:flex;gap:6px;flex-wrap:wrap">
              <button type="button" class="omni-v5-btn" id="omni-v5-speak">Read Aloud (Forward)</button>
              <button type="button" class="omni-v5-btn" id="omni-v5-stop">Stop Audio</button>
              <button type="button" class="omni-v5-btn" id="omni-v5-copy">Copy Citation + OCR</button>
              <a class="omni-v5-btn" id="omni-v5-dl" download style="text-decoration:none">Download Scan</a>
            </div>
          </div>
        </div>
      </div>
      <div class="omni-v5-controls">
        <button type="button" class="omni-v5-btn" data-view="full">IN WHOLE (1x)</button>
        <button type="button" class="omni-v5-btn" data-view="up_top">UP / TOP</button>
        <button type="button" class="omni-v5-btn" data-view="down_bottom">DOWN / BOTTOM</button>
        <button type="button" class="omni-v5-btn" data-view="left_side">LEFT</button>
        <button type="button" class="omni-v5-btn" data-view="right_side">RIGHT</button>
        <button type="button" class="omni-v5-btn" data-view="center_focus">CENTER ZOOM</button>
        <button type="button" class="omni-v5-btn" data-act="rot90">Rotate 90°</button>
        <button type="button" class="omni-v5-btn" data-act="flip">Flip Horizontal</button>
        <button type="button" class="omni-v5-btn" data-act="contrast">High Contrast</button>
        <button type="button" class="omni-v5-btn" data-act="invert">Invert</button>
        <button type="button" class="omni-v5-btn" data-act="reset">Reset</button>
      </div>
    `;
    document.body.appendChild(dlg);

    // Fallback light-dismiss for Safari lacking closedby
    if (!("closedBy" in HTMLDialogElement.prototype)) {
      let pressedOutside = false;
      const outside = (e) => {
        const r = dlg.getBoundingClientRect();
        return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
      };
      dlg.addEventListener("pointerdown", (e) => { pressedOutside = outside(e); });
      dlg.addEventListener("pointerup", (e) => { if (pressedOutside && outside(e)) dlg.close(); });
    }

    dlg.addEventListener("close", () => {
      if (window.speechSynthesis) window.speechSynthesis.cancel();
      dlg.returnValue = "";
    });

    const imgEl = dlg.querySelector("#omni-v5-img");
    const ocrEl = dlg.querySelector("#omni-v5-ocr");
    const regLbl = dlg.querySelector("#omni-v5-region-lbl");

    dlg.querySelectorAll("[data-view]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const v = btn.getAttribute("data-view");
        state.region = v;
        if (v === "full") { state.zoom = 1; state.tx = 0; state.ty = 0; }
        else if (v === "up_top") { state.zoom = 2.0; state.tx = 0; state.ty = 26; }
        else if (v === "down_bottom") { state.zoom = 2.0; state.tx = 0; state.ty = -26; }
        else if (v === "left_side") { state.zoom = 2.0; state.tx = 26; state.ty = 0; }
        else if (v === "right_side") { state.zoom = 2.0; state.tx = -26; state.ty = 0; }
        else if (v === "center_focus") { state.zoom = 2.3; state.tx = 0; state.ty = 0; }
        applyTransform(imgEl);
        regLbl.textContent = v.toUpperCase();
        if (activeScan?.ocr) {
          ocrEl.textContent = activeScan.ocr[v] || activeScan.ocr.full || "(No text detected in this quadrant.)";
        }
      });
    });

    dlg.querySelectorAll("[data-act]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const a = btn.getAttribute("data-act");
        if (a === "rot90") state.rot = (state.rot + 90) % 360;
        if (a === "flip") state.flipX *= -1;
        if (a === "contrast") state.contrast = !state.contrast;
        if (a === "invert") state.invert = !state.invert;
        if (a === "reset") state = { zoom: 1, tx: 0, ty: 0, rot: 0, flipX: 1, contrast: false, invert: false, region: "full" };
        applyTransform(imgEl);
      });
    });

    dlg.querySelector("#omni-v5-speak").addEventListener("click", () => {
      if (!window.speechSynthesis) return;
      window.speechSynthesis.cancel();
      const txt = `${dlg.querySelector("#omni-v5-title").textContent}. ${ocrEl.textContent}. ${dlg.querySelector("#omni-v5-notes").textContent}`;
      const u = new SpeechSynthesisUtterance(txt.slice(0, 2800));
      u.rate = 1.02;
      window.speechSynthesis.speak(u);
    });
    dlg.querySelector("#omni-v5-stop").addEventListener("click", () => {
      if (window.speechSynthesis) window.speechSynthesis.cancel();
    });
    dlg.querySelector("#omni-v5-copy").addEventListener("click", async () => {
      const payload = `SOURCE: ${window.location.href}\nIMAGE: ${imgEl.src}\nOCR (${state.region.toUpperCase()}):\n${ocrEl.textContent}\n`;
      try { await navigator.clipboard.writeText(payload); btnFlash(dlg.querySelector("#omni-v5-copy"), "Copied!"); } catch {}
    });
    return dlg;
  }

  function btnFlash(btn, msg) {
    const old = btn.textContent;
    btn.textContent = msg;
    setTimeout(() => { btn.textContent = old; }, 1400);
  }

  async function openInspectorForImg(imgNode) {
    injectStyles();
    const dlg = ensureDialog();
    state = { zoom: 1, tx: 0, ty: 0, rot: 0, flipX: 1, contrast: false, invert: false, region: "full" };
    const imgEl = dlg.querySelector("#omni-v5-img");
    const ocrEl = dlg.querySelector("#omni-v5-ocr");
    const metaEl = dlg.querySelector("#omni-v5-meta");
    const notesEl = dlg.querySelector("#omni-v5-notes");
    const titleEl = dlg.querySelector("#omni-v5-title");
    const dlEl = dlg.querySelector("#omni-v5-dl");

    const src = imgNode.currentSrc || imgNode.src;
    const alt = imgNode.alt || "Archive Primary Scan";
    imgEl.src = src;
    applyTransform(imgEl);
    titleEl.textContent = `Inspecting: ${alt.slice(0, 85)}`;
    dlEl.href = src;
    metaEl.textContent = `Page: ${document.title} | Dimensions: ${imgNode.naturalWidth}x${imgNode.naturalHeight}px`;
    ocrEl.textContent = "Matching against v5.0 17-Language Forensic OCR Ledger...";
    notesEl.textContent = "Use UP/DOWN/LEFT/RIGHT/CENTER zoom buttons to inspect every detail individually and in whole.";
    dlg.showModal();

    const ledger = await loadNotations();
    const urlPath = new URL(src, window.location.origin).pathname;
    activeScan = (ledger.scans || []).find((s) => s.rel_url && urlPath.endsWith(s.rel_url))
      || (ledger.scans || []).find((s) => s.local_path && src.includes(s.local_path.split("/").pop()));

    if (activeScan) {
      metaEl.textContent = `${activeScan.doc_title || document.title} | ${activeScan.width}x${activeScan.height}px | Scripts: ${(activeScan.scripts_detected || ["latin"]).join(", ")} | OCR Engine: ${activeScan.lang_used || "universal"}`;
      ocrEl.textContent = activeScan.ocr?.full || "(Visual plate — no dense embedded text; inspect context below.)";
      notesEl.textContent = activeScan.context || activeScan.caption || alt;
    } else {
      ocrEl.textContent = "Visual plate on live page. Full 17-language OCR & PDF notations ledger available at /notations.html.";
      notesEl.textContent = alt;
    }
  }

  injectStyles();
  const badge = document.createElement("button");
  badge.type = "button";
  badge.className = "omni-v5-badge-btn";
  badge.textContent = "Omni Scan Inspector (Click any Scan)";
  badge.title = "Click any image on this page to open the All-Angles Forensic Inspector";
  badge.addEventListener("click", () => {
    const firstImg = Array.from(document.querySelectorAll("img")).find((i) => i.naturalWidth >= 180);
    if (firstImg) openInspectorForImg(firstImg);
    else window.location.href = "/notations.html";
  });
  document.body.appendChild(badge);

  document.addEventListener("click", (e) => {
    const img = e.target.closest("img");
    if (!img || img.closest("dialog#omni-v5-dialog")) return;
    if (img.naturalWidth >= 160 && !e.ctrlKey && !e.metaKey) {
      e.preventDefault();
      openInspectorForImg(img);
    }
  });
})();
