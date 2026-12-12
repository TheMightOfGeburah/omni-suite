---
name: omni-office-docs
description: Inspect, transform, and generate structured reports across Docs, Sheets, Slides, CSV, PDF, and Excel files using artifact_read_csv and portable document workflows.
category: creative
license: MIT
---

# Omni Office & Document Workflows

Handle spreadsheets, slide decks, PDFs, and structured reports deterministically without corrupting formatting, formulas, or sensitive business data.

## Tabular Data & Spreadsheets

1. **Structured Inspection (`artifact_read_csv`)**: Preview column headers, row counts, data types, and sample slices before loading large CSV or spreadsheet exports into model context.
2. **Formula & Formatting Integrity**: Preserve existing spreadsheet formulas, cell types, and locale formats when updating sheets; recalculate and verify totals after edits.
3. **Deterministic Exports**: Prefer clean UTF-8 CSV, JSON, or Markdown tables as intermediate formats so diffs can be reviewed and audited before converting to `.xlsx` or `.pdf`.

## Documents, PDFs & Presentations

- Extract text and tables programmatically when analyzing PDFs or slide decks, citing page or slide numbers for every quantitative claim.
- Keep executive reports concise and scannable: lead with a brief summary, followed by verified tables, key decisions, and explicit assumptions.
- Validate rendered layouts (margins, table wrapping, chart legibility) before delivering final documents.

## Data & Privacy Hygiene

- Redact personal contact information, financial account numbers, and internal tokens before sharing reports outside authorized channels.
- Store generated temporary extracts outside version-controlled source trees or clean them up once summarized.
