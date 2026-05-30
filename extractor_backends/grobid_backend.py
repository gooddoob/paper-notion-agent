"""GROBID backend (HYBRID with PyMuPDF — see README.md).

GROBID  -> logical structure, title, authors, abstract, sections, refs, citations
PyMuPDF -> geometry, raw spans, image blocks, figure/equation crop candidates
align   -> normalized text-shingle match GROBID paragraphs <-> PyMuPDF rects,
           insert crops near the right section; low confidence -> page-order fallback.

Evaluate FIRST in the benchmark: directly targets the Dynamic-Window failures
(lost citations, author markers, broken section structure).
"""

from pathlib import Path


def extract(pdf_path: str, output_dir: str) -> dict:
    raise NotImplementedError("Phase 2: GROBID + PyMuPDF hybrid")
