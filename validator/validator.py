"""Validator skeleton (Phase 0).

Each check returns a Finding(level=FAIL|WARN, code, message). publish is allowed
only if there are zero FAIL findings. Implement the checks listed in README.md.
"""

from dataclasses import dataclass
from typing import List

FAIL = "FAIL"
WARN = "WARN"


@dataclass
class Finding:
    level: str
    code: str
    message: str


# --- Hard Safety Gates ---------------------------------------------------------

def check_katex_parses(ir_or_blocks) -> List[Finding]:
    """Every inline equation must pass a real KaTeX parse (shell out to node katex,
    or strict structural rejection of bare ^/_ , trailing ^/_, ^_). TODO."""
    raise NotImplementedError


def check_no_empty_citations(ir) -> List[Finding]:
    """Reject [], [ ], [□]. TODO."""
    raise NotImplementedError


def check_no_tofu_glyphs(ir) -> List[Finding]:
    """Reject replacement / private-use / control glyphs anywhere. TODO."""
    raise NotImplementedError


def check_image_paths_exist(ir) -> List[Finding]:
    raise NotImplementedError


# --- Completeness Gates --------------------------------------------------------

def check_token_coverage(ir, raw_pdf_text, grobid_body=None) -> List[Finding]:
    """normalized extracted tokens / normalized raw tokens. Flag too-low AND
    too-high (130-180% => repeated header/footer or scrambled order). TODO."""
    raise NotImplementedError


def check_fragmentation(ir) -> List[Finding]:
    """sentence-per-paragraph score; avg paragraph length; paragraphs/page band."""
    raise NotImplementedError


def validate(ir, *, raw_pdf_text=None, grobid_body=None) -> List[Finding]:
    """Run all gates. Caller blocks publish if any Finding.level == FAIL."""
    raise NotImplementedError


def has_blocking_failure(findings: List[Finding]) -> bool:
    return any(f.level == FAIL for f in findings)
