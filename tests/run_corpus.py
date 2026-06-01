"""Run the paper corpus through extraction, dry-run publish, and validation.

Phase 1 deliberately avoids translation by default. It reuses the existing
extractor CLI, publisher dry-run CLI, and validator API, then writes a stable
baseline_metrics.json per paper.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import traceback
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from validator.validator import FAIL, WARN, validate  # noqa: E402


@dataclass
class StageError(Exception):
    stage: str
    command: list[str]
    returncode: int
    stdout: str
    stderr: str


def rel(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def run_command(
    command: list[str],
    *,
    stage: str,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    completed = subprocess.run(
        command,
        cwd=ROOT,
        env=env,
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
    )
    if completed.returncode != 0:
        raise StageError(
            stage=stage,
            command=command,
            returncode=completed.returncode,
            stdout=completed.stdout,
            stderr=completed.stderr,
        )
    return completed


def raw_pdf_text(pdf_path: Path) -> str:
    import fitz

    doc = fitz.open(pdf_path)
    try:
        return "\n".join(page.get_text() for page in doc)
    finally:
        doc.close()


def count_by_level(findings: list[Any], level: str) -> dict[str, int]:
    return dict(sorted(Counter(f.code for f in findings if f.level == level).items()))


def coverage_from_findings(findings: list[Any]) -> dict[str, Any] | None:
    for finding in findings:
        if not str(finding.code).startswith("coverage_"):
            continue
        match = re.search(r"token coverage\s+(\d+(?:\.\d+)?)%", finding.message)
        return {
            "code": finding.code,
            "level": finding.level,
            "percent": float(match.group(1)) if match else None,
            "message": finding.message,
        }
    return None


def summarise_findings(findings: list[Any]) -> list[dict[str, str]]:
    return [
        {"level": f.level, "code": f.code, "message": f.message}
        for f in findings
    ]


def dry_run_env() -> dict[str, str]:
    env = os.environ.copy()
    # The publisher requires these even for dry-run. Use deterministic dummy
    # values so the corpus runner never depends on real Notion secrets.
    env.setdefault("NOTION_API_KEY", "dry_run_not_used")
    env.setdefault("NOTION_PARENT_PAGE_ID", "00000000000000000000000000000000")
    return env


def powershell_command() -> str:
    return os.environ.get("PAPER_AGENT_POWERSHELL") or "powershell"


def run_translation(args: argparse.Namespace, paper_id: str, ir_path: Path, output_dir: Path) -> Path:
    translated_path = output_dir / "translated.json"
    log_path = output_dir / "translation.log"
    command = [
        powershell_command(),
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(ROOT / "tools" / "Invoke-GeminiTranslateIrChunks.ps1"),
        "-IrPath",
        str(ir_path),
        "-OutputPath",
        str(translated_path),
        "-BatchSize",
        str(args.batch_size),
        "-Model",
        args.model,
        "-LogPath",
        str(log_path),
    ]
    print(f"  translate {paper_id}: BatchSize={args.batch_size}")
    run_command(command, stage="translate")
    return translated_path


def run_one(entry: dict[str, Any], args: argparse.Namespace) -> dict[str, Any]:
    paper_id = entry["id"]
    paper_dir = ROOT / "tests" / "papers" / paper_id
    pdf_path = paper_dir / "source.pdf"
    backend_suffix = "" if args.backend == "pymupdf" else f"_{args.backend}"
    metrics_path = paper_dir / f"baseline_metrics{backend_suffix}.json"
    output_dir = paper_dir / ("output" if args.backend == "pymupdf" else f"output_{args.backend}")
    assets_dir = output_dir / ("assets" if args.backend == "pymupdf" else "docling_assets")
    ir_path = output_dir / "ir.json"
    blocks_path = output_dir / "blocks.json"
    result_path = output_dir / "result.json"

    if not pdf_path.exists():
        return {
            "id": paper_id,
            "backend": args.backend,
            "layout": entry.get("layout", ""),
            "status": "missing_source",
            "source_pdf": rel(pdf_path),
            "note": entry.get("note", ""),
        }

    if args.clean and output_dir.exists():
        shutil.rmtree(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    print(f"== {paper_id} ==")
    try:
        print(f"  extract ({args.backend})")
        if args.backend == "pymupdf":
            extract_cmd = [
                sys.executable,
                str(ROOT / "tools" / "extract_pdf_layout_ir.py"),
                str(pdf_path),
                "--output",
                str(ir_path),
                "--output-dir",
                str(assets_dir),
            ]
            extract_result = run_command(extract_cmd, stage="extract")
            extract_summary = {}
            if extract_result.stdout.strip():
                try:
                    extract_summary = json.loads(extract_result.stdout.strip().splitlines()[-1])
                except json.JSONDecodeError:
                    extract_summary = {"stdout": extract_result.stdout.strip()}
        else:
            from extractor_backends.docling_backend import extract as docling_extract

            ir = docling_extract(str(pdf_path), str(output_dir))
            write_json(ir_path, ir)
            extract_summary = ir.get("source", {}).get("docling", {})

        publish_input = ir_path
        if args.translate:
            publish_input = run_translation(args, paper_id, ir_path, output_dir)

        publish_cmd = [
            sys.executable,
            str(ROOT / "tools" / "publish_notion_layout.py"),
            "--translated-json",
            str(publish_input),
            "--blocks-output",
            str(blocks_path),
            "--result-output",
            str(result_path),
            "--dry-run",
        ]
        print("  dry-run publish")
        publish_result = run_command(publish_cmd, stage="dry_run_publish", env=dry_run_env())
        publish_summary = {}
        if publish_result.stdout.strip():
            try:
                publish_summary = json.loads(publish_result.stdout.strip().splitlines()[-1])
            except json.JSONDecodeError:
                publish_summary = {"stdout": publish_result.stdout.strip()}

        ir = load_json(ir_path)
        blocks = load_json(blocks_path)
        raw = raw_pdf_text(pdf_path)
        findings = validate(blocks, ir=ir, raw_pdf_text=raw)
        fail_by_code = count_by_level(findings, FAIL)
        warn_by_code = count_by_level(findings, WARN)
        passed = not fail_by_code

        block_count = blocks.get("block_count")
        if block_count is None:
            children = blocks.get("children") if isinstance(blocks, dict) else None
            block_count = len(children) if isinstance(children, list) else 0

        metrics = {
            "id": paper_id,
            "backend": args.backend,
            "layout": entry.get("layout", ""),
            "status": "passed" if passed else "failed",
            "passed": passed,
            "source_pdf": rel(pdf_path),
            "fail_by_code": fail_by_code,
            "warn_by_code": warn_by_code,
            "blocks": block_count,
            "coverage": coverage_from_findings(findings),
            "extract": extract_summary,
            "dry_run": publish_summary,
            "outputs": {
                "ir": rel(ir_path),
                "assets": rel(assets_dir),
                "blocks": rel(blocks_path),
                "result": rel(result_path),
            },
            "findings": summarise_findings(findings),
        }
        write_json(metrics_path, metrics)
        return metrics

    except StageError as exc:
        metrics = {
            "id": paper_id,
            "backend": args.backend,
            "layout": entry.get("layout", ""),
            "status": "error",
            "passed": False,
            "source_pdf": rel(pdf_path),
            "fail_by_code": {"stage_error": 1},
            "warn_by_code": {},
            "blocks": 0,
            "coverage": None,
            "error": {
                "stage": exc.stage,
                "returncode": exc.returncode,
                "command": exc.command,
                "stdout_tail": exc.stdout[-2000:],
                "stderr_tail": exc.stderr[-2000:],
            },
        }
        write_json(metrics_path, metrics)
        return metrics
    except Exception as exc:
        metrics = {
            "id": paper_id,
            "backend": args.backend,
            "layout": entry.get("layout", ""),
            "status": "error",
            "passed": False,
            "source_pdf": rel(pdf_path),
            "fail_by_code": {"stage_error": 1},
            "warn_by_code": {},
            "blocks": 0,
            "coverage": None,
            "error": {
                "stage": "extract" if not ir_path.exists() else "run_one",
                "type": type(exc).__name__,
                "message": str(exc),
                "traceback_tail": traceback.format_exc()[-2000:],
            },
        }
        write_json(metrics_path, metrics)
        return metrics


def print_summary(results: list[dict[str, Any]]) -> None:
    print("\nCorpus summary")
    print("id                 layout                         status          blocks  coverage  FAIL  WARN")
    print("-" * 96)
    for r in results:
        if r.get("status") == "missing_source":
            print(f"{r['id']:<18} {r.get('layout',''):<30} {'missing_pdf':<15} {'-':>6}  {'-':>8}  {'-':>4}  {'-':>4}")
            continue
        coverage = r.get("coverage") or {}
        percent = coverage.get("percent")
        coverage_text = f"{percent:.0f}%" if isinstance(percent, (int, float)) else "-"
        fail_count = sum((r.get("fail_by_code") or {}).values())
        warn_count = sum((r.get("warn_by_code") or {}).values())
        print(
            f"{r['id']:<18} {r.get('layout',''):<30} {r.get('status',''):<15} "
            f"{str(r.get('blocks','-')):>6}  {coverage_text:>8}  {fail_count:>4}  {warn_count:>4}"
        )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run all corpus PDFs through extraction, dry-run publish, and validator.")
    parser.add_argument("--manifest", default=str(ROOT / "tests" / "papers" / "manifest.json"))
    parser.add_argument("--paper", action="append", help="Run only this paper id. May be passed multiple times.")
    parser.add_argument("--backend", choices=["pymupdf", "docling"], default="pymupdf", help="Extraction backend to benchmark.")
    parser.add_argument("--translate", action="store_true", help="Also translate before dry-run. Off by default for Phase 1.")
    parser.add_argument("--batch-size", type=int, default=5, help="Gemini translation batch size when --translate is used.")
    parser.add_argument("--model", default="gemini-3-flash-preview", help="Gemini model when --translate is used.")
    parser.add_argument("--clean", action="store_true", help="Remove each paper's generated output directory before running.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    manifest_path = Path(args.manifest)
    if not manifest_path.is_absolute():
        manifest_path = ROOT / manifest_path
    manifest = load_json(manifest_path)
    selected = set(args.paper or [])
    entries = [e for e in manifest if not selected or e.get("id") in selected]

    if selected:
        known = {e.get("id") for e in manifest}
        unknown = sorted(selected - known)
        if unknown:
            print(f"Unknown paper id(s): {', '.join(unknown)}", file=sys.stderr)
            return 2

    results = [run_one(entry, args) for entry in entries]
    print_summary(results)

    runnable = [r for r in results if r.get("status") != "missing_source"]
    if not runnable:
        print("\nNo tests/papers/<id>/source.pdf files found; drop PDFs into the corpus and rerun.", file=sys.stderr)
        return 2
    if any(not r.get("passed") for r in runnable):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
