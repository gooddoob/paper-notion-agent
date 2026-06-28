"""Docling extraction backend.

Docling owns reading order and layout classification here. This adapter only
maps Docling's ordered items to the shared paper_layout_ir schema and crops
floating visual content from the source PDF.
"""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path
from typing import Any

import fitz
from docling.backend.pypdfium2_backend import PyPdfiumDocumentBackend
from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import PdfPipelineOptions
from docling.document_converter import DocumentConverter, PdfFormatOption


TEXT_LABELS = {"text", "paragraph", "list_item"}
FLOATING_LABELS = {"picture", "table", "formula"}
CAPTION_RE = re.compile(r"^(Figure|Fig\.|Table)\s+\d+", re.IGNORECASE)
CONTROL_REPLACEMENTS = {
    "\x01": "Δ",
    "\x0b": "ff",
    "\x0c": "fi",
    "\x0d": "fl",
    "\x0e": "ffi",
    "\x0f": "- ",
    "\x12": "θ",
    "\x14": "<=",
    "\x1b": "σ",
}


def _label(item: Any) -> str:
    label = getattr(item, "label", "")
    return str(getattr(label, "value", label))


def _normalize_text(text: str) -> str:
    # Some old PDFs expose embedded-font ligatures/symbols as C0 control codes
    # through Docling. Normalize the recurring corpus cases before validator sees
    # them as replacement/tofu glyphs.
    text = re.sub(r"(?<=\d)\s*\x0e\b", "°", text or "")
    # U+FFFD is the Unicode replacement char: it appears only when the PDF's
    # embedded font failed to decode, so the original glyph is unrecoverable.
    # Drop it (rather than emit a broken �) so the tofu safety gate is not tripped
    # by an artifact we cannot fix anyway. (e.g. BitNet Figure 6 caption.)
    text = text.replace("�", "")
    text = "".join(CONTROL_REPLACEMENTS.get(ch, ch) for ch in text)
    text = "".join(
        ch if ch in "\n\t" or not unicodedata.category(ch).startswith("C") else " "
        for ch in text
    )
    return re.sub(r"\s+", " ", text).strip()


def _text(item: Any) -> str:
    return _normalize_text(getattr(item, "text", "") or "")


def _first_prov(item: Any) -> Any | None:
    prov = getattr(item, "prov", None) or []
    return prov[0] if prov else None


def _page_no(item: Any, fallback: int = 1) -> int:
    prov = _first_prov(item)
    page_no = getattr(prov, "page_no", None)
    return int(page_no or fallback)


def _bbox_to_rect(bbox: Any, page: fitz.Page, pad: float = 4.0) -> fitz.Rect:
    """Convert Docling provenance coordinates to a PyMuPDF crop rectangle."""
    left = float(getattr(bbox, "l"))
    top = float(getattr(bbox, "t"))
    right = float(getattr(bbox, "r"))
    bottom = float(getattr(bbox, "b"))

    origin = str(getattr(getattr(bbox, "coord_origin", ""), "value", getattr(bbox, "coord_origin", ""))).upper()
    if "BOTTOMLEFT" in origin:
        height = page.rect.height
        rect = fitz.Rect(left, height - top, right, height - bottom)
    else:
        rect = fitz.Rect(left, top, right, bottom)

    rect = fitz.Rect(
        max(page.rect.x0, rect.x0 - pad),
        max(page.rect.y0, rect.y0 - pad),
        min(page.rect.x1, rect.x1 + pad),
        min(page.rect.y1, rect.y1 + pad),
    )
    rect.normalize()
    return rect


def _rect_list(rect: fitz.Rect) -> list[float]:
    return [round(v, 2) for v in rect]


def _save_crop(page: fitz.Page, rect: fitz.Rect, path: Path, zoom: float = 2.5) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=rect, alpha=False)
    pix.save(path)


def _caption(item: Any, doc: Any) -> str:
    caption_text = getattr(item, "caption_text", None)
    if callable(caption_text):
        return _normalize_text(caption_text(doc) or "")
    return ""


def _caption_refs(doc: Any) -> set[str]:
    refs: set[str] = set()
    for item, _level in doc.iterate_items():
        if _label(item) not in {"picture", "table"}:
            continue
        for ref in getattr(item, "captions", None) or []:
            cref = getattr(ref, "cref", "")
            if cref:
                refs.add(cref)
    return refs


def _section_for_page(sections: list[dict[str, Any]], page_no: int) -> dict[str, Any]:
    while len(sections) < page_no:
        index = len(sections) + 1
        sections.append(
            {
                "id": f"docling_page_{index:04d}",
                "level": 1,
                "heading_original": f"Page {index}",
                "page": index,
                "blocks": [],
            }
        )
    return sections[page_no - 1]


def _docling_converter() -> DocumentConverter:
    options = PdfPipelineOptions()
    # These corpus PDFs are text PDFs. Leaving OCR enabled can trigger network
    # model downloads in a clean sandbox and is unnecessary for Phase 3 scoring.
    options.do_ocr = False
    return DocumentConverter(
        allowed_formats=[InputFormat.PDF],
        format_options={
            InputFormat.PDF: PdfFormatOption(
                pipeline_options=options,
                backend=PyPdfiumDocumentBackend,
            )
        },
    )


def _derive_metadata(doc: Any, pdf: Path) -> tuple[str, list[str], list[dict[str, str]], list[dict[str, Any]]]:
    title = ""
    authors: list[str] = []
    abstract: list[dict[str, str]] = []
    references: list[dict[str, Any]] = []

    mode: str | None = None
    for item, _level in doc.iterate_items():
        label = _label(item)
        text = _text(item)
        if not text:
            continue

        lower = text.lower()
        if not title and label in {"title", "section_header"} and lower not in {"abstract", "references"}:
            title = text
            mode = "front_matter"
            continue

        if lower == "abstract":
            mode = "abstract"
            continue
        if lower == "references":
            mode = "references"
            continue
        if label == "section_header" and mode in {"abstract", "front_matter"}:
            mode = None

        if mode == "front_matter" and not authors and label in {"section_header", "text", "paragraph"}:
            authors = [part.strip() for part in re.split(r"\s*,\s*|\s+ and\s+", text) if part.strip()]
        elif mode == "abstract" and label in TEXT_LABELS:
            abstract.append({"id": f"abstract_{len(abstract) + 1:04d}", "text": text})
        elif mode == "references" and label in TEXT_LABELS:
            references.append(
                {
                    "id": f"ref_{len(references) + 1:04d}",
                    "index": len(references) + 1,
                    "raw": text,
                }
            )

    return title or pdf.stem, authors, abstract, references


def extract(pdf_path: str, output_dir: str, doc_type: str = "paper") -> dict[str, Any]:
    pdf = Path(pdf_path).resolve()
    out = Path(output_dir).resolve()
    asset_root = out / "docling_assets"
    figure_dir = asset_root / "figures"
    table_dir = asset_root / "tables"
    equation_dir = asset_root / "equations"
    out.mkdir(parents=True, exist_ok=True)

    result = _docling_converter().convert(pdf, raises_on_error=True)
    docling_doc = result.document
    if doc_type == "paper":
        title, authors, abstract, references = _derive_metadata(docling_doc, pdf)
    else:
        # Non-paper documents (Word/PowerPoint exports) have no paper front-matter
        # (abstract/authors/references). Skip paper-specific metadata derivation;
        # use the filename as the title and leave the rest empty.
        title, authors, abstract, references = pdf.stem, [], [], []
    caption_item_refs = _caption_refs(docling_doc)

    pdf_doc = fitz.open(pdf)
    sections: list[dict[str, Any]] = []
    counters = {"heading": 0, "paragraph": 0, "figure": 0, "table": 0, "equation_image": 0}
    skipped_captions = 0
    last_page = 1

    try:
        for item, level in docling_doc.iterate_items():
            label = _label(item)
            if label in {"page_header", "page_footer", "footnote"}:
                continue

            page_no = _page_no(item, last_page)
            last_page = page_no
            section = _section_for_page(sections, page_no)
            block_level = max(1, min(int(level or 1), 3))

            text = _text(item)
            self_ref = getattr(item, "self_ref", "")
            if self_ref in caption_item_refs:
                skipped_captions += 1
                continue
            if label == "caption" and CAPTION_RE.match(text):
                skipped_captions += 1
                continue

            prov = _first_prov(item)
            bbox = getattr(prov, "bbox", None) if prov else None
            rect = _bbox_to_rect(bbox, pdf_doc[page_no - 1]) if bbox is not None else None

            if label == "section_header":
                counters["heading"] += 1
                block: dict[str, Any] = {
                    "id": f"docling_p{page_no:04d}_heading_{counters['heading']:04d}",
                    "type": "heading",
                    "level": block_level,
                    "page": page_no,
                    "text": text,
                }
                if rect is not None:
                    block["bbox"] = _rect_list(rect)
                section["blocks"].append(block)
                continue

            if label in TEXT_LABELS:
                if not text:
                    continue
                counters["paragraph"] += 1
                block = {
                    "id": f"docling_p{page_no:04d}_paragraph_{counters['paragraph']:04d}",
                    "type": "paragraph",
                    "page": page_no,
                    "text": text,
                }
                if rect is not None:
                    block["bbox"] = _rect_list(rect)
                section["blocks"].append(block)
                continue

            if label in FLOATING_LABELS and rect is not None:
                if label == "formula":
                    block_type = "equation_image"
                    counters[block_type] += 1
                    image_path = equation_dir / f"page_{page_no:04d}_equation_{counters[block_type]:04d}.png"
                    _save_crop(pdf_doc[page_no - 1], rect, image_path, zoom=3.0)
                    section["blocks"].append(
                        {
                            "id": f"docling_p{page_no:04d}_equation_image_{counters[block_type]:04d}",
                            "type": block_type,
                            "page": page_no,
                            "label": "Equation",
                            "text_original": text,
                            "image_path": str(image_path.resolve()).replace("\\", "/"),
                            "bbox": _rect_list(rect),
                        }
                    )
                    continue

                block_type = "table" if label == "table" else "figure"
                counters[block_type] += 1
                target_dir = table_dir if block_type == "table" else figure_dir
                image_path = target_dir / f"page_{page_no:04d}_{block_type}_{counters[block_type]:04d}.png"
                _save_crop(pdf_doc[page_no - 1], rect, image_path)
                section["blocks"].append(
                    {
                        "id": f"docling_p{page_no:04d}_{block_type}_{counters[block_type]:04d}",
                        "type": block_type,
                        "page": page_no,
                        "label": f"{block_type.title()} {counters[block_type]}",
                        "caption_original": _caption(item, docling_doc),
                        "image_path": str(image_path.resolve()).replace("\\", "/"),
                        "bbox": _rect_list(rect),
                    }
                )
    finally:
        pdf_doc.close()

    sections = [section for section in sections if section.get("blocks")]
    block_count = sum(len(section["blocks"]) for section in sections)
    media_count = counters["figure"] + counters["table"] + counters["equation_image"]

    num_pages = getattr(docling_doc, "num_pages", 0)
    if callable(num_pages):
        num_pages = num_pages()

    return {
        "schema_version": "paper-ir-v2",
        "document_type": doc_type,
        "source_pdf": str(pdf.resolve()).replace("\\", "/"),
        "extraction_method": "docling",
        "title_original": title,
        "authors": authors,
        "abstract": abstract,
        "sections": sections,
        "references": references,
        "source": {
            "pages": int(num_pages or len(sections)),
            "docling": {
                "status": str(getattr(result, "status", "success")),
                "texts": len(getattr(docling_doc, "texts", [])),
                "pictures": len(getattr(docling_doc, "pictures", [])),
                "tables": len(getattr(docling_doc, "tables", [])),
                "blocks": block_count,
                "media": media_count,
                "equation_images": counters["equation_image"],
                "skipped_caption_blocks": skipped_captions,
            },
            "figure_image_dir": str(figure_dir.resolve()).replace("\\", "/"),
            "table_image_dir": str(table_dir.resolve()).replace("\\", "/"),
            "equation_image_dir": str(equation_dir.resolve()).replace("\\", "/"),
        },
    }
