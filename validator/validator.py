"""Phase 0 validator.

Runs over a Notion-blocks JSON (the thing about to be published) and reports
Findings. Publish is allowed only if there are zero FAIL findings.

Two axes (see README.md):
  Hard Safety Gates  -> broken content that must never go live
  Completeness Gates -> "didn't crash but dropped/duplicated content"

Usage:
    python validator/validator.py --blocks output/notion_layout_blocks.json [--pdf paper.pdf]
exit code 0 = pass, 1 = at least one FAIL.
"""

import argparse
import io
import json
import re
import sys
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

FAIL = "FAIL"
WARN = "WARN"

# replacement char, white/black squares, etc. (tofu)
TOFU_CHARS = {"�", "□", "■", "⬜", "⬛"}
EMPTY_CITATION_RE = re.compile(r"\[\s*[\]□�⬜]*\s*\]")
# a bracket pair whose interior has no alphanumeric content
BRACKET_RE = re.compile(r"\[([^\[\]]*)\]")


@dataclass
class Finding:
    level: str
    code: str
    message: str

    def __str__(self):
        return f"[{self.level}] {self.code}: {self.message}"


# --- block walking -------------------------------------------------------------

def _children(obj):
    if isinstance(obj, dict):
        if isinstance(obj.get("children"), list):
            return obj["children"]
        if isinstance(obj.get("results"), list):
            return obj["results"]
    return obj if isinstance(obj, list) else []


def iter_blocks(blocks):
    """Yield every block dict, recursing into nested children / columns."""
    for b in _children({"children": blocks} if isinstance(blocks, list) else blocks):
        if not isinstance(b, dict):
            continue
        yield b
        t = b.get("type")
        payload = b.get(t, {}) if t else {}
        if isinstance(payload, dict) and isinstance(payload.get("children"), list):
            yield from iter_blocks(payload["children"])


def collect(blocks):
    """Return (paragraph_texts, equation_expressions, image_count)."""
    texts, equations, images = [], [], 0
    for b in iter_blocks(blocks):
        t = b.get("type")
        payload = b.get(t, {}) if t else {}
        if t == "image":
            images += 1
        if t == "equation" and isinstance(payload, dict):
            equations.append(payload.get("expression", ""))
        rt = payload.get("rich_text") if isinstance(payload, dict) else None
        if isinstance(rt, list):
            buf = []
            for x in rt:
                if x.get("type") == "equation":
                    equations.append(x.get("equation", {}).get("expression", ""))
                    buf.append(" ")
                else:
                    buf.append(x.get("plain_text") or x.get("text", {}).get("content", ""))
            txt = "".join(buf).strip()
            if txt:
                texts.append(txt)
    return texts, equations, images


# --- KaTeX structural sanity (catches the real failure modes we saw) -----------

def katex_error(expr: str) -> Optional[str]:
    """Return an error string if expr is structurally invalid LaTeX, else None.
    Not a full parser; targets exactly the patterns that render red in Notion
    (bare/trailing ^ or _, ^_, leading sub/superscript, unbalanced braces)."""
    s = (expr or "").strip()
    if not s:
        return "empty expression"
    if s.count("{") != s.count("}"):
        return "unbalanced braces"
    if s[0] in "^_":
        return f"leading '{s[0]}' with no base"
    n = len(s)
    for i, ch in enumerate(s):
        if ch in "^_":
            # next non-space char must be a valid argument start
            j = i + 1
            while j < n and s[j] == " ":
                j += 1
            if j >= n:
                return f"'{ch}' at end with no group"
            nxt = s[j]
            if nxt in "^_}":
                return f"'{ch}' followed by '{nxt}' (Expected group after '{ch}')"
    if re.search(r"\\$", s):
        return "trailing backslash"
    return None


# --- Hard Safety Gates ---------------------------------------------------------

def check_katex(equations) -> List[Finding]:
    out = []
    for e in equations:
        err = katex_error(e)
        if err:
            out.append(Finding(FAIL, "katex_parse", f"{err}: {e!r}"))
    return out


def check_empty_citations(texts) -> List[Finding]:
    out = []
    for t in texts:
        for m in BRACKET_RE.finditer(t):
            inner = m.group(1)
            if not re.search(r"[0-9A-Za-z]", inner):  # no real content inside [ ]
                out.append(Finding(FAIL, "empty_citation", f"empty citation {m.group(0)!r} in: …{t[max(0,m.start()-25):m.end()+10]}…"))
    return out


def check_tofu(texts) -> List[Finding]:
    out = []
    for t in texts:
        bad = {c for c in t if c in TOFU_CHARS or (0xE000 <= ord(c) <= 0xF8FF)
               or (unicodedata.category(c).startswith("C") and c not in "\n\t")}
        if bad:
            out.append(Finding(FAIL, "tofu_glyph", f"missing/replacement glyph {[hex(ord(c)) for c in bad]} in: …{t[:40]}…"))
    return out


def check_images_present(blocks, ir=None) -> List[Finding]:
    out = []
    if ir:
        for sec in ir.get("sections", []):
            for b in sec.get("blocks", []):
                if b.get("type") in ("figure", "table", "equation_image"):
                    p = b.get("image_path")
                    if not p or not Path(p).exists():
                        out.append(Finding(FAIL, "missing_image", f"{b.get('id')}: image_path missing/not found"))
    return out


# --- Completeness Gates --------------------------------------------------------

_WORD_RE = re.compile(r"[0-9A-Za-z가-힣]+")

def _norm_tokens(text):
    return _WORD_RE.findall(text or "")


def check_fragmentation(texts, profile="paper") -> List[Finding]:
    out = []
    if not texts:
        return [Finding(FAIL, "no_text", "no paragraph text at all")]
    # The short-paragraph / sentence-per-block thresholds assume paper-style
    # flowing prose. Slides and documents legitimately have short text, so apply
    # them only for the paper profile. (The no_text check above stays universal
    # so an empty document is never published, regardless of profile.)
    if profile != "paper":
        return out
    lengths = [len(t) for t in texts]
    avg = sum(lengths) / len(lengths)
    short = sum(1 for L in lengths if L < 40)
    short_ratio = short / len(lengths)
    if avg < 80:
        out.append(Finding(FAIL, "fragmentation", f"avg paragraph length {avg:.0f} chars (too short — likely sentence-per-block)"))
    if short_ratio > 0.5:
        out.append(Finding(FAIL, "fragmentation", f"{short_ratio:.0%} of paragraphs are <40 chars (fragmented)"))
    return out


def check_coverage(ir, raw_pdf_text) -> List[Finding]:
    """Run on the ENGLISH IR vs raw PDF (pre-translation; counts comparable only then).

    Uses DE-SPACED CHARACTER count, not tokens. Old PDFs split words ("rob ot",
    "v elo cit y"), so a cleaner extractor that fixes the spacing would score
    artificially low on token coverage even when it kept the content. Comparing
    whitespace-stripped characters neutralizes that artifact.
    Flags too-low (content dropped) and too-high (duplicated header/footer / scrambled)."""
    if not ir or raw_pdf_text is None:
        return [Finding(WARN, "coverage_skipped", "no IR or raw PDF text provided")]

    def despaced_len(t):
        return len(re.sub(r"\s+", "", t or ""))

    extracted = sum(
        despaced_len(b.get("text", ""))
        for sec in ir.get("sections", [])
        for b in sec.get("blocks", [])
    )
    raw = despaced_len(raw_pdf_text)
    if not raw:
        return [Finding(WARN, "coverage_skipped", "raw PDF text empty")]
    ratio = extracted / raw
    if ratio < 0.6:
        return [Finding(FAIL, "coverage_low", f"char coverage {ratio:.0%} (<60% — content dropped)")]
    if ratio > 1.3:
        return [Finding(FAIL, "coverage_high", f"char coverage {ratio:.0%} (>130% — duplicated/scrambled)")]
    return [Finding(WARN, "coverage_ok", f"char coverage {ratio:.0%}")]


# --- orchestration -------------------------------------------------------------

def validate(blocks, *, ir=None, raw_pdf_text=None, profile="paper") -> List[Finding]:
    texts, equations, images = collect(blocks)
    findings = []
    # Universal safety gates: real "broken content", run for every profile.
    findings += check_katex(equations)
    findings += check_empty_citations(texts)
    findings += check_tofu(texts)
    findings += check_images_present(blocks, ir=ir)
    # Paper-shape gates: assume paper-style prose density. fragmentation honors
    # the profile internally; coverage only runs for the paper profile.
    findings += check_fragmentation(texts, profile=profile)
    if profile == "paper" and (ir is not None or raw_pdf_text is not None):
        findings += check_coverage(ir, raw_pdf_text)
    return findings


def has_blocking_failure(findings) -> bool:
    return any(f.level == FAIL for f in findings)


def _main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--blocks", required=True)
    ap.add_argument("--ir")
    ap.add_argument("--pdf")
    ap.add_argument("--profile", default="paper", choices=["paper", "document", "slides"])
    args = ap.parse_args()
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

    blocks = json.loads(Path(args.blocks).read_text(encoding="utf-8"))
    ir = json.loads(Path(args.ir).read_text(encoding="utf-8")) if args.ir else None
    raw = None
    if args.pdf and Path(args.pdf).exists():
        import fitz
        doc = fitz.open(args.pdf)
        raw = "\n".join(p.get_text() for p in doc)

    findings = validate(blocks, ir=ir, raw_pdf_text=raw, profile=args.profile)
    fails = [f for f in findings if f.level == FAIL]
    warns = [f for f in findings if f.level == WARN]

    print(f"=== validator: {args.blocks} ===")
    print(f"FAIL={len(fails)}  WARN={len(warns)}\n")
    for f in fails[:30]:
        print(" ", f)
    if len(fails) > 30:
        print(f"  … +{len(fails)-30} more FAIL")
    for f in warns[:10]:
        print(" ", f)
    print()
    if has_blocking_failure(findings):
        print(">>> PUBLISH BLOCKED")
        sys.exit(1)
    print(">>> publish allowed")
    sys.exit(0)


if __name__ == "__main__":
    _main()
