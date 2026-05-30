"""PyMuPDF fallback backend.

Wraps the original tools/extract_pdf_layout_ir.py. This is the always-available
baseline (no external service / model). It is overfit to MDPI/DMD-style layouts;
the GROBID/Docling/Marker backends exist to generalize beyond it.

TODO (Phase 2+): import build_ir from tools.extract_pdf_layout_ir and adapt its
output to the shared IR schema rather than re-implementing.
"""

from pathlib import Path


def extract(pdf_path: str, output_dir: str) -> dict:
    # TODO: delegate to tools/extract_pdf_layout_ir.py:build_ir and normalize.
    raise NotImplementedError("Wire to tools/extract_pdf_layout_ir.py:build_ir")
