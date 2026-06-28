"""One-shot pipeline for an arbitrary paper PDF.

    extract (Docling) -> [gate] -> translate (Antigravity/Gemini) -> dry-run -> [GATE] -> publish

The validator GATE is structural, not advisory: this script never live-publishes
unless --publish is passed AND the validator has zero FAIL findings. Default run
stops after the dry-run gate and prints the verdict, so a human (or Claude) can
review before live publishing to Notion.

Run with the project venv:
    .venv\\Scripts\\python.exe run_paper.py "C:\\path\\to\\paper.pdf"
    .venv\\Scripts\\python.exe run_paper.py "...paper.pdf" --publish --page-id <id> --replace
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import subprocess
from collections import Counter

from validator.validator import validate, FAIL, WARN  # noqa: E402

LIVE_LOG_DIR = ROOT / "logs"
PDF_LOG = LIVE_LOG_DIR / "gemini_live.log"
TRANSLATOR_LOG = LIVE_LOG_DIR / "translator_live.log"
NOTION_LOG = LIVE_LOG_DIR / "notion_live.log"


def append_log(path: Path, message: str, *, reset: bool = False) -> None:
    from datetime import datetime

    path.parent.mkdir(parents=True, exist_ok=True)
    if reset:
        path.write_text("", encoding="utf-8")
    if message:
        line = f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {message}\n"
        with path.open("a", encoding="utf-8") as f:
            f.write(line)


def raw_pdf_text(pdf: Path) -> str:
    import fitz
    doc = fitz.open(pdf)
    try:
        return "\n".join(p.get_text() for p in doc)
    finally:
        doc.close()


def run(cmd: list[str], stage: str, live_log: Path | None = None) -> None:
    print(f"  $ {stage}")
    if live_log:
        append_log(live_log, f"START {stage}")
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    r = subprocess.run(cmd, cwd=ROOT, text=True, encoding="utf-8", errors="replace",
                       capture_output=True, env=env)
    if live_log:
        if r.stdout.strip():
            append_log(live_log, r.stdout.strip())
        if r.stderr.strip():
            append_log(live_log, r.stderr.strip())
        append_log(live_log, f"END {stage} exit={r.returncode}")
    if r.returncode != 0:
        print(r.stdout[-1500:]); print(r.stderr[-1500:])
        raise SystemExit(f"[{stage}] failed (exit {r.returncode})")


def gate(label: str, blocks_path: Path, ir: dict, raw: str, profile: str = "paper") -> bool:
    blocks = json.loads(blocks_path.read_text(encoding="utf-8"))
    findings = validate(blocks, ir=ir, raw_pdf_text=raw, profile=profile)
    fails = [f for f in findings if f.level == FAIL]
    warns = [f for f in findings if f.level == WARN]
    print(f"  validator [{label}]: FAIL={dict(Counter(f.code for f in fails)) or 0}  "
          f"WARN={dict(Counter(f.code for f in warns)) or 0}")
    for f in fails[:12]:
        print(f"     - {f}")
    return not fails


def main() -> int:
    ap = argparse.ArgumentParser(description="Extract -> translate -> validate -> (optionally) publish one paper.")
    ap.add_argument("pdf", help="path to the source PDF (any location)")
    ap.add_argument("--out", help="work dir (default: output_adhoc/<pdf stem>)")
    ap.add_argument("--backend", default="docling", choices=["docling", "pymupdf"])
    ap.add_argument("--doc-type", default="paper", choices=["paper", "document", "slides"],
                    help="document profile: paper (default), document (Word->PDF), slides (PPT->PDF)")
    ap.add_argument("--batch-size", type=int, default=5)
    ap.add_argument("--model", default="")
    ap.add_argument("--target-language", default="Korean",
                    help="translation target language (default: Korean)")
    ap.add_argument("--publish", action="store_true", help="LIVE publish (only if the gate passes). Off by default.")
    ap.add_argument("--page-id", help="existing Notion page id to replace")
    ap.add_argument("--replace", action="store_true", help="replace the --page-id page's content")
    args = ap.parse_args()

    pdf = Path(args.pdf).resolve()
    if not pdf.exists():
        raise SystemExit(f"PDF not found: {pdf}")
    out = Path(args.out).resolve() if args.out else ROOT / "output_adhoc" / pdf.stem
    out.mkdir(parents=True, exist_ok=True)
    ir_path = out / "ir.json"
    raw = raw_pdf_text(pdf)
    for log in (PDF_LOG, TRANSLATOR_LOG, NOTION_LOG):
        append_log(log, "", reset=True)

    # 1) EXTRACT
    print(f"[1/5] extract ({args.backend}, doc-type={args.doc_type})")
    append_log(PDF_LOG, f"START extract ({args.backend})")
    append_log(PDF_LOG, f"PDF {pdf}")
    if args.backend == "docling":
        from extractor_backends.docling_backend import extract
        ir = extract(str(pdf), str(out), args.doc_type)
    else:
        from tools.extract_pdf_layout_ir import build_ir
        ir = build_ir(pdf, out / "assets")
    ir_path.write_text(json.dumps(ir, ensure_ascii=False, indent=2), encoding="utf-8")
    section_count = len(ir.get("sections", []))
    block_count = sum(len(s.get("blocks", [])) for s in ir.get("sections", []))
    append_log(PDF_LOG, f"SUCCESS wrote {ir_path}")
    append_log(PDF_LOG, f"sections={section_count} blocks={block_count}")

    # 2) PRE-TRANSLATION GATE (extraction quality, on English IR) — fail fast, save quota
    print("[2/5] extraction-quality gate (English)")
    en_blocks = out / "blocks_en.json"
    run([sys.executable, str(ROOT / "tools" / "publish_notion_layout.py"),
         "--translated-json", str(ir_path), "--blocks-output", str(en_blocks),
         "--result-output", str(out / "result_en.json"), "--dry-run"], "dry-run(en)", NOTION_LOG)
    if not gate("extraction", en_blocks, ir, raw, args.doc_type):
        print("\n>>> STOP: extraction failed the gate. Not translating/publishing.")
        print("    (bad extraction — try a cleaner source PDF, or inspect the findings above.)")
        return 1

    # 3) TRANSLATE
    print("[3/5] translate to %s (Antigravity/Gemini, BatchSize %d)" % (args.target_language, args.batch_size))
    translated = out / "translated.json"
    chunks_dir = out / f"translation_chunks_b{args.batch_size}"
    run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
         str(ROOT / "tools" / "Invoke-GeminiTranslateIrChunks.ps1"),
         "-IrPath", str(ir_path), "-OutputPath", str(translated),
         "-ChunksDir", str(chunks_dir),
         "-BatchSize", str(args.batch_size), "-Model", args.model,
         "-TargetLanguage", args.target_language,
         "-LogPath", str(out / "translate.log"),
         "-MirrorLogPath", str(TRANSLATOR_LOG)], "translate")

    # 4) DRY-RUN + PUBLISH GATE (on translated blocks)
    print("[4/5] publish dry-run + GATE")
    blocks = out / "blocks.json"
    run([sys.executable, str(ROOT / "tools" / "publish_notion_layout.py"),
         "--translated-json", str(translated), "--blocks-output", str(blocks),
         "--result-output", str(out / "result_dry.json"), "--dry-run"], "dry-run", NOTION_LOG)
    if not gate("publish", blocks, ir, raw, args.doc_type):
        print("\n>>> STOP: dry-run failed the gate. NOT publishing to Notion.")
        return 1

    # 5) LIVE PUBLISH (only with --publish AND gate passed)
    if not args.publish:
        print("\n>>> GATE PASSED. Dry-run only (no --publish). Review, then re-run with "
              "--publish [--page-id <id> --replace] to go live.")
        return 0

    print("[5/5] LIVE publish")
    cmd = [sys.executable, str(ROOT / "tools" / "publish_notion_layout.py"),
           "--translated-json", str(translated), "--blocks-output", str(blocks),
           "--result-output", str(out / "result_live.json")]
    if args.page_id:
        cmd += ["--page-id", args.page_id]
        if args.replace:
            cmd += ["--replace"]
    run(cmd, "publish-live", NOTION_LOG)
    res = json.loads((out / "result_live.json").read_text(encoding="utf-8"))
    print(f"\n>>> PUBLISHED: {res.get('url')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
