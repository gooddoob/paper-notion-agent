import argparse
import json
from pathlib import Path

from pypdf import PdfReader, PdfWriter


def main() -> int:
    parser = argparse.ArgumentParser(description="Split a PDF into one-page PDF files.")
    parser.add_argument("pdf")
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--manifest", required=True)
    args = parser.parse_args()

    pdf_path = Path(args.pdf).resolve()
    output_dir = Path(args.output_dir).resolve()
    manifest_path = Path(args.manifest).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)

    reader = PdfReader(str(pdf_path))
    page_files = []
    for index, page in enumerate(reader.pages, start=1):
        writer = PdfWriter()
        writer.add_page(page)
        page_path = output_dir / f"page_{index:04d}.pdf"
        with page_path.open("wb") as f:
            writer.write(f)
        page_files.append(
            {
                "page": index,
                "path": str(page_path).replace("\\", "/"),
                "bytes": page_path.stat().st_size,
            }
        )

    manifest = {
        "source_pdf": str(pdf_path).replace("\\", "/"),
        "page_count": len(page_files),
        "page_files": page_files,
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"pages": len(page_files), "output_dir": str(output_dir)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
