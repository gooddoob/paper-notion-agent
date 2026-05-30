# Docling backend (Codex task) — now the primary backend

GROBID is parked (needs Docker/Java, neither installed). Docling is pip-only and
gives reading order + layout itself, so the GROBID-style alignment problem mostly
disappears — Docling already orders text/figures/tables. Your job is mapping
Docling's ordered output to our shared IR, not inventing alignment.

## Implement `extractor_backends/docling_backend.py`
Expose the adapter contract (same as every backend):
```python
def extract(pdf_path: str, output_dir: str) -> dict:  # returns paper_layout_ir schema
```

Docling usage (recent API):
```python
from docling.document_converter import DocumentConverter
doc = DocumentConverter().convert(pdf_path).document
# doc has ordered body items with labels + provenance (page, bbox):
#   section_header -> heading,  text/paragraph -> paragraph,
#   picture -> figure,  table -> table,  formula -> equation
```

Map to IR (`sections[].blocks[]`), preserving Docling's reading order:
- `heading`   -> `{type:"heading", level, text}`
- paragraph   -> `{type:"paragraph", text}`
- picture/table -> `{type:"figure"|"table", image_path, caption_original, bbox, page}`
- formula     -> **crop image by default** (policy): `{type:"equation_image", image_path, bbox, page}`.
  Do NOT emit raw LaTeX as an inline equation here — the publisher's KaTeX gate /
  conservative inline policy owns that. When in doubt, crop.
- title/authors/abstract/references -> same top-level fields as grobid_backend.

Crops: save figure/formula images under `output_dir/docling_assets/` and set
`image_path`. If Docling's image export is unavailable, crop the bbox from the PDF
with PyMuPDF (reuse the approach in `tools/extract_pdf_layout_ir.py:save_crop`).

## Wire into the benchmark
Add `--backend {pymupdf,docling}` to `tests/run_corpus.py` (default `pymupdf` =
current `tools/extract_pdf_layout_ir.py`). For `docling`, call
`extractor_backends.docling_backend.extract`. Everything downstream (dry-run
publish, validator) stays identical.

## Definition of done
1. `pip install docling` works in this env (Python 3.13) — if it fails, report the
   exact error; do not silently fall back.
2. `python tests/run_corpus.py --backend docling --paper dynamic_window` runs.
3. Compare to the pymupdf baseline: **does `empty_citation` (was 30) and
   `fragmentation` drop?** That number is the verdict on whether Docling beats the
   DMD-tuned extractor on the hard layout. Save metrics so Claude can review.

## Boundaries
- Reuse validator API + existing CLIs. **Do not touch** `tools/publish_notion_layout.py`,
  the KaTeX gate, or `validator/` without Claude review.
- Work on `redesign/phase0`. Never commit `.env` or large PDFs/outputs (already gitignored).
