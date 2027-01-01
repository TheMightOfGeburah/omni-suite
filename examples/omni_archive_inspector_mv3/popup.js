document.addEventListener("DOMContentLoaded", async () => {
  const el = document.getElementById("live-status");
  try {
    const resp = await fetch("https://sonic-master-lore-archive.pages.dev/notations_index_v5.json");
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const data = await resp.json();
    const s = data.summary || {};
    el.textContent = `Ledger v5.0 Ready: ${s.total_pdfs || 0} PDFs · ${s.total_deep_ocr_scans || 0} OCR Plates · ${s.total_gifs || 0} GIFs`;
  } catch {
    el.textContent = "Inspector ready on sonic-master-lore-archive.pages.dev";
  }
});
