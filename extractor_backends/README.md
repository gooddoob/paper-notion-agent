# extractor_backends

Adapter layer for PDF → `paper_layout_ir.json`.

## Contract (the whole point of this folder)

**Every backend MUST emit the same `paper_layout_ir.json` schema**, regardless of
how it parses the PDF. The rest of the pipeline (translator, validator, publisher)
only sees the IR — it never knows which backend produced it. This is what lets us
swap/benchmark backends without touching downstream code.

A backend is a module exposing:

```python
def extract(pdf_path: str, output_dir: str) -> dict:
    """Return a dict matching the paper_layout_ir schema and write image/equation
    crops under output_dir. Raise on unrecoverable failure (do NOT emit partial IR
    silently — the validator's coverage gate is what decides 'good enough')."""
```

## Backends (benchmark order = ROI order)

| Backend | Strength | Status |
|---|---|---|
| `pymupdf_fallback.py` | geometry, raw spans, image/equation crop. Wraps the original `tools/extract_pdf_layout_ir.py`. Always available, no service. | v1 (works on MDPI/DMD) |
| `grobid_backend.py` | logical structure, title, authors, abstract, sections, **references, citations**. TEI XML. NO image/equation crops → hybrid with PyMuPDF. | Phase 2 plumbing done; alignment pending (Claude) |
| `docling_backend.py` | reading order, layout, tables, formulas. | TODO (Phase 3) |
| `marker_backend.py` | Markdown/JSON, equation/inline-math/image extraction. Model-heavy. | TODO (Phase 3, last) |

## GROBID is a hybrid, not a drop-in

GROBID does NOT produce figure/equation crops. The GROBID backend must:
1. GROBID → logical structure (sections, refs, citations, authors)
2. PyMuPDF → page geometry, raw spans, image blocks, crop candidates
3. **align** GROBID paragraphs to PyMuPDF rects (normalized text-shingle matching),
   then insert figure/equation crops near the right logical section.
4. on low alignment confidence → fall back to page-order insertion (never insert
   into the wrong section), and/or compare with Docling/Marker.
