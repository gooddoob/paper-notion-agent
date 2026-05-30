"""Marker backend (Phase 3, evaluate last — model-heavy / slow on CPU).

Strengths: Markdown/JSON conversion, equation / inline-math / image extraction.
"""

from pathlib import Path


def extract(pdf_path: str, output_dir: str) -> dict:
    raise NotImplementedError("Phase 3: Marker")
