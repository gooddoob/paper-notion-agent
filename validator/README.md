# validator

Blocks Notion publish when the IR / translated JSON / dry-run is broken.
This is the gate that should have stopped the broken "Dynamic Window" page from
going live. **Publish is only allowed after the validator passes.**

Two axes — both required. Defect-absence alone is NOT enough: a backend that
silently drops content scores perfectly on safety while being useless. Coverage
catches that.

## Hard Safety Gates (any failure => block publish)
- no KaTeX-parse-failing inline equation (validated, not just "looks ok")
- no empty citation: `[]`, `[ ]`, `[□]`
- no tofu / replacement / private-use glyphs anywhere
- no broken inline-math delimiters
- no missing `image_path` for figure/equation blocks
- IR / translated JSON matches schema
- Notion dry-run produces valid blocks

## Completeness Gates (catch "doesn't crash but drops content")
- normalized-token coverage: extracted alnum/token length ÷ raw-PDF token length
  - compare on NORMALIZED tokens (strip header/footer, page numbers, broken spaces)
  - flag BOTH too-low (missing content) AND too-high 130–180% (duplicated /
    repeated header-footer / scrambled reading order)
  - cross-check denominator against GROBID body text when available (cleaner)
- per-page text coverage
- figure count vs PDF image/crop-candidate count
- equation_image count vs equation-like region count
- paragraph count/page within sane band (too-low or too-high => fail)
- "sentence-per-paragraph" fragmentation score

## Calibration
Thresholds are WARN vs FAIL and must be tuned on the test corpus
(tests/papers/). Reading-order correctness can't be fully checked by proxy —
keep 1–2 human-eyeballed golden snapshots as anchors.
"""
