# Cross-Device Deployment, OCR Quality Policy & Web-Capture Guardrails (`v2.13.1`)

## 1. Realistic Cross-Device Architecture (Remote-First on Mobile; Full Local+Remote on Desktop)

Omni-Suite supports every device class transparently without pretending iOS or Android phones can natively run local Node/Python binaries:

| Surface / Capability | Mobile & Tablet (iOS / Android / iPad / Web) | Laptop / Desktop / Remote Linux Devbox |
|---|---|---|
| Static Web Archives, `/watch.html`, `/notations.html`, Universal Multi-Angle Controls | **Native** (zero install, responsive HTML + `<dialog>` controls) | **Native** |
| Google Drive Vault & Direct Downloads | **Native** | **Native** |
| **Composio Connect** (`https://connect.composio.dev/mcp`) | **Native** (Streamable HTTP MCP) | **Native** (Streamable HTTP or `mcp-remote`) |
| **Omni-Suite Remote Bridge** (`python -m omni_suite.remote_bridge`) | **Remote-First over HTTPS** (connect your phone/web AI client to a hosted instance) | **Local or Remote** |
| **`qualien-mcp` (`npx -y qualien-mcp`)** | Via remote Linux host / devbox | **Native Local stdio** |
| **16-Language Tesseract OCR, PyMuPDF, Local Playwright (`omni-senses`)** | Via hosted `Dockerfile.remote` / `omni_suite.remote_bridge` | **Native Local stdio** |

### Hosting `omni-remote-bridge` for Phones & Tablets (1 Command)

```bash
docker build -f Dockerfile.remote -t omni-suite-remote .
docker run -d -p 8765:8765 \
  -e OMNI_REMOTE_BRIDGE_TOKEN="replace-with-strong-random-token" \
  -e GEMINI_API_KEY="optional-for-vision-llm-escalation" \
  omni-suite-remote
```

Put it behind HTTPS (Cloud Run, Fly.io, Cloudflare Tunnel, or Caddy) and point mobile/web MCP clients at `examples/cross_device_mcp_bundle.json`.

---

## 2. Universal OCR Policy: Fast Searchable Baseline + Vision-LLM Escalation

`omni_suite.universal_ocr` combines **PyMuPDF embedded PDF extraction** and **Tesseract across 16+ installed language packs** (`eng`, `jpn`, `jpn_vert`, `grc`, `heb`, `ara`, `lat`, `chi_sim`, `chi_tra`, `kor`, `rus`, `fra`, `deu`, `spa`, `ita`, `ell`).

- **Where it excels:** Clean digital PDFs, printed manuals, books, crisp English/European scans, and standard horizontal Japanese text.
- **Honest limitations:** Tesseract is **not** infallible on stylized game UI fonts, heavy scan noise, curved/angled magazine spreads, handwritten notes, or intricate vertical multi-column manga spreads.
- **How `v2.13.1` handles this automatically:**
  - Every `inspect_image_all_directions()` call computes `quality` (`ocr_tier: "tesseract_fast_baseline"`, `mean_conf`, `min_conf`, `low_conf_ratio`, `needs_vision_llm_review`, `review_reasons`).
  - Scans below confidence thresholds (`mean_conf < 68`, `low_conf_ratio > 0.35`, vertical/non-Latin below `74`, or `< 3` words on large graphic plates) are explicitly flagged `needs_vision_llm_review: true`.
  - Passing `escalate_vision_llm=True` with `GEMINI_API_KEY` or `OPENAI_API_KEY` escalates flagged scans to a Vision-LLM; otherwise, it honestly returns `verified_by: "tesseract_baseline_only"` for human/Vision-LLM verification on load-bearing translations.

---

## 3. External Website Capture Guardrails (`web_archive_fallback.py`)

- **Open academic, encyclopedia, and official sites:** Eligible for polite automated capture.
- **Bot-gated wikis (e.g., Fandom HTTP 403) & login-walled social/chat platforms (`x.com`, `twitter.com`, `discord.com`, `facebook.com`, Cloudflare Turnstile):** Never bypass CAPTCHAs, Turnstile challenges, or login walls. `classify_capture_policy()` and `lookup_wayback_snapshot()` automatically route blocked URLs to official **Wayback Machine** (`archive.org`) snapshots or flag them honestly for manual capture.

---

## 4. Video Catalog & YouTube Publishing Guardrails

- Keep distinct tiers visibly separated (**Direct Proof Clips / Shorts** → **Individual Deep-Dives** → **Branch Compendiums** → **Master Film** → **v5.0 All-Angles Deep-Inspection**).
- Keep bulk full-text unabridged readings hosted in the **Google Drive Vault & Watch Hub** rather than flooding a single YouTube channel with overlapping cuts (avoiding YouTube Repetitious Content suppression and respecting YouTube Data API v3's 10,000-unit/day quota).
- Never automate YouTube Studio/Google account creation with browser scripts or spawn duplicate identically named Brand Accounts.
