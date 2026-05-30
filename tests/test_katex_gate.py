"""Smoke test for the KaTeX safety gate.

Proves the gate discriminates: real DMD-page expressions PASS (no false positives),
the Dynamic-Window failure patterns are caught. Run: python tests/test_katex_gate.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from validator.validator import katex_error

# Actual expressions pulled from the live DMD Notion page (must all PASS).
GOOD = [
    r"X \in R^{M \times N}",
    r"x_{i} \in R^{M \times 1}",
    r"X_{l} = QR",
    r"\Phi^{-1} = U^{-1}W^{-1}",
    r"\alpha = [\alpha_{1}, \alpha_{2}, \cdot \cdot \cdot , \alpha_{N-1}]^{T}",
    r"K \in R^{(N-1) \times ( N-1)}",
    r"\widetilde{K} w_{i} = \lambda_{i} w_{i}",
]

# Failure patterns from the Dynamic-Window page (must all be CAUGHT).
BAD = [
    r"^",
    r"_",
    r"^_",
    r"a^",
    r"x^^2",
    r"{a + b",
    r"\Phi^",
]


def main():
    ok = True
    print("GOOD (expect PASS):")
    for e in GOOD:
        err = katex_error(e)
        status = "PASS" if err is None else f"FALSE-POSITIVE -> {err}"
        if err is not None:
            ok = False
        print(f"  [{status}] {e}")
    print("\nBAD (expect CAUGHT):")
    for e in BAD:
        err = katex_error(e)
        status = "caught" if err is not None else "MISSED!"
        if err is None:
            ok = False
        print(f"  [{status}] {e!r} -> {err}")
    print("\nRESULT:", "ALL GOOD" if ok else "*** GATE HAS A HOLE ***")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
