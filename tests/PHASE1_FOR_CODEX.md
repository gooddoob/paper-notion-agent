# Phase 1 — test corpus harness (Codex task)

Goal: prove the pipeline generalizes beyond 1 paper. Build a harness that runs
every paper in `tests/papers/manifest.json` through the pipeline and records
validator metrics, so backend changes (Phase 2+) can be scored on safety +
completeness across diverse layouts.

## Build: `tests/run_corpus.py`
For each entry in `manifest.json` that has `tests/papers/<id>/source.pdf`:
1. extract:  `python tools/extract_pdf_layout_ir.py <pdf> --output tests/papers/<id>/output/ir.json --output-dir tests/papers/<id>/output/assets`
2. (optional, costs quota) translate via `tools/Invoke-GeminiTranslateIrChunks.ps1` (BatchSize 5). For Phase 1 metrics, translation is NOT required — validate the IR + a publish dry-run.
3. dry-run:  `python tools/publish_notion_layout.py --translated-json <ir-or-translated> --blocks-output tests/papers/<id>/output/blocks.json --result-output .../result.json --dry-run`
4. validate: call `validator.validator.validate(blocks, ir=ir, raw_pdf_text=<fitz text of pdf>)`
5. write `tests/papers/<id>/baseline_metrics.json`:
   `{ "id", "fail_by_code": {...}, "warn_by_code": {...}, "blocks", "coverage", "passed": bool }`
6. print a summary table across all papers; exit nonzero if any FAIL.

## Contract / reuse (do NOT reimplement)
- validator API: `from validator.validator import validate, FAIL, WARN` (already done)
- live-page check, if needed: `tests/validate_live_page.py <page_id>`
- existing CLIs are documented in `RUN_PROMPT.md`

## Populate the corpus (needs the user to drop PDFs)
manifest already lists: mdpi_dmd (good), dynamic_window (bad), + TODO ieee /
arxiv / scanned. Put each PDF at `tests/papers/<id>/source.pdf`.
PDFs and `output/` are git-ignored (large) — commit only `baseline_metrics.json`
and a fetch note.

## Definition of done
`python tests/run_corpus.py` runs all papers, writes baseline_metrics.json each,
prints a safety+completeness table. This becomes the scoreboard for Phase 2
(GROBID) backend selection.

## Review gate (Claude)
Anything that touches publish (or changes what counts as a FAIL) → Claude reviews
before merge to redesign/phase0.
