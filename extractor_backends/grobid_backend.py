"""GROBID + PyMuPDF hybrid extraction backend.

Phase 2 scope for Codex:
- local GROBID service plumbing
- TEI XML parsing into the shared paper_layout_ir schema
- PyMuPDF crop candidate generation

Out of scope here:
- paragraph <-> rectangle alignment. Claude owns that algorithm. This backend
  exposes `align_logical_blocks_to_geometry` as a deliberate stub and stores crop
  candidates under `source.crop_candidates` until alignment can safely place them.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import requests


DEFAULT_GROBID_URL = "http://localhost:8070"
TEI_NS = {"tei": "http://www.tei-c.org/ns/1.0"}


class GrobidError(RuntimeError):
    """Raised when the local GROBID service cannot produce TEI."""


@dataclass
class GrobidService:
    base_url: str = DEFAULT_GROBID_URL
    start_command: str | None = None
    startup_timeout_seconds: int = 90

    def api_url(self, path: str) -> str:
        return f"{self.base_url.rstrip('/')}/api/{path.lstrip('/')}"

    def is_alive(self) -> bool:
        try:
            response = requests.get(self.api_url("isalive"), timeout=5)
            return response.ok and response.text.strip().lower() in {"true", "1", "alive", "ok"}
        except requests.RequestException:
            return False

    def ensure_alive(self) -> None:
        if self.is_alive():
            return
        if not self.start_command:
            raise GrobidError(
                "GROBID service is not reachable. Start it first or set "
                "GROBID_START_COMMAND / pass --start-command."
            )

        subprocess.Popen(
            self.start_command,
            shell=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        deadline = time.time() + self.startup_timeout_seconds
        while time.time() < deadline:
            if self.is_alive():
                return
            time.sleep(2)
        raise GrobidError(f"GROBID did not become ready within {self.startup_timeout_seconds}s")

    def process_fulltext(self, pdf_path: Path) -> str:
        self.ensure_alive()
        with pdf_path.open("rb") as handle:
            files = {"input": (pdf_path.name, handle, "application/pdf")}
            data = [
                ("consolidateHeader", "1"),
                ("consolidateCitations", "1"),
                ("includeRawCitations", "1"),
                ("includeRawAffiliations", "1"),
                # Coordinates are best-effort and not sufficient for final
                # placement, but keeping them in TEI helps Claude's alignment pass.
                ("teiCoordinates", "persName"),
                ("teiCoordinates", "figure"),
                ("teiCoordinates", "ref"),
                ("teiCoordinates", "biblStruct"),
                ("teiCoordinates", "formula"),
            ]
            response = requests.post(
                self.api_url("processFulltextDocument"),
                files=files,
                data=data,
                timeout=180,
            )
        if response.status_code >= 400:
            raise GrobidError(f"GROBID processFulltextDocument failed: HTTP {response.status_code}: {response.text[:500]}")
        return response.text


def norm_space(text: str | None) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def tei_text(node: ET.Element | None) -> str:
    if node is None:
        return ""
    return norm_space("".join(node.itertext()))


def first_text(root: ET.Element, xpath: str) -> str:
    return tei_text(root.find(xpath, TEI_NS))


def list_text(root: ET.Element, xpath: str) -> list[str]:
    return [text for text in (tei_text(node) for node in root.findall(xpath, TEI_NS)) if text]


def parse_authors(root: ET.Element) -> list[str]:
    authors = []
    for author in root.findall(".//tei:teiHeader//tei:sourceDesc//tei:author", TEI_NS):
        name = tei_text(author)
        if name:
            authors.append(name)
    return authors


def parse_abstract(root: ET.Element) -> list[dict[str, Any]]:
    blocks = []
    abstract = root.find(".//tei:profileDesc/tei:abstract", TEI_NS)
    if abstract is None:
        return blocks
    paragraphs = abstract.findall(".//tei:p", TEI_NS)
    if not paragraphs:
        text = tei_text(abstract)
        if text:
            paragraphs = [abstract]
    for index, paragraph in enumerate(paragraphs, start=1):
        text = tei_text(paragraph)
        if text:
            blocks.append({"id": f"abstract_{index:04d}", "text": text})
    return blocks


def parse_div(div: ET.Element, section_index: int, level: int = 1) -> list[dict[str, Any]]:
    sections: list[dict[str, Any]] = []
    heading = first_text(div, "tei:head")
    section = {
        "id": f"grobid_section_{section_index:04d}",
        "level": min(max(level, 1), 3),
        "heading_original": heading or f"Section {section_index}",
        "page": None,
        "blocks": [],
    }

    block_index = 0
    for child in div:
        tag = child.tag.split("}", 1)[-1]
        if tag == "head":
            continue
        if tag == "p":
            text = tei_text(child)
            if text:
                block_index += 1
                section["blocks"].append(
                    {
                        "id": f"{section['id']}_p_{block_index:04d}",
                        "type": "paragraph",
                        "page": None,
                        "text": text,
                        "alignment": {"status": "pending"},
                    }
                )
        elif tag == "figure":
            text = tei_text(child)
            if text:
                block_index += 1
                section["blocks"].append(
                    {
                        "id": f"{section['id']}_figure_ref_{block_index:04d}",
                        "type": "paragraph",
                        "page": None,
                        "text": text,
                        "alignment": {"status": "pending"},
                    }
                )
        elif tag == "formula":
            text = tei_text(child)
            if text:
                block_index += 1
                section["blocks"].append(
                    {
                        "id": f"{section['id']}_formula_ref_{block_index:04d}",
                        "type": "paragraph",
                        "page": None,
                        "text": text,
                        "alignment": {"status": "pending"},
                    }
                )
        elif tag == "div":
            # Nested logical sections are appended after the current section.
            sections.extend(parse_div(child, section_index + len(sections) + 1, level + 1))

    if section["blocks"] or heading:
        sections.insert(0, section)
    return sections


def parse_body_sections(root: ET.Element) -> list[dict[str, Any]]:
    body = root.find(".//tei:text/tei:body", TEI_NS)
    if body is None:
        return []
    sections: list[dict[str, Any]] = []
    for div in body.findall("tei:div", TEI_NS):
        sections.extend(parse_div(div, len(sections) + 1, 1))
    if sections:
        return renumber_sections(sections)

    paragraphs = body.findall(".//tei:p", TEI_NS)
    blocks = []
    for index, paragraph in enumerate(paragraphs, start=1):
        text = tei_text(paragraph)
        if text:
            blocks.append(
                {
                    "id": f"grobid_body_p_{index:04d}",
                    "type": "paragraph",
                    "page": None,
                    "text": text,
                    "alignment": {"status": "pending"},
                }
            )
    return [{"id": "grobid_section_0001", "level": 1, "heading_original": "Body", "page": None, "blocks": blocks}]


def renumber_sections(sections: list[dict[str, Any]]) -> list[dict[str, Any]]:
    for section_index, section in enumerate(sections, start=1):
        old_id = section["id"]
        new_id = f"grobid_section_{section_index:04d}"
        section["id"] = new_id
        for block_index, block in enumerate(section.get("blocks", []), start=1):
            suffix = block["id"].replace(old_id, "").lstrip("_") or f"block_{block_index:04d}"
            block["id"] = f"{new_id}_{suffix}"
    return sections


def parse_references(root: ET.Element) -> list[dict[str, Any]]:
    references = []
    for index, bibl in enumerate(root.findall(".//tei:listBibl/tei:biblStruct", TEI_NS), start=1):
        xml_id = bibl.attrib.get("{http://www.w3.org/XML/1998/namespace}id") or f"b{index}"
        title = first_text(bibl, ".//tei:title[@level='a']") or first_text(bibl, ".//tei:title")
        authors = list_text(bibl, ".//tei:author")
        raw = tei_text(bibl)
        references.append(
            {
                "id": xml_id,
                "index": index,
                "title": title,
                "authors": authors,
                "raw": raw,
            }
        )
    return references


def parse_tei(tei_xml: str, pdf_path: Path) -> dict[str, Any]:
    root = ET.fromstring(tei_xml)
    title = (
        first_text(root, ".//tei:teiHeader//tei:titleStmt/tei:title")
        or first_text(root, ".//tei:sourceDesc//tei:title")
        or pdf_path.stem
    )
    return {
        "schema_version": "paper-ir-v2",
        "source_pdf": str(pdf_path.resolve()).replace("\\", "/"),
        "extraction_method": "grobid-pymupdf-hybrid",
        "title_original": title,
        "authors": parse_authors(root),
        "abstract": parse_abstract(root),
        "sections": parse_body_sections(root),
        "references": parse_references(root),
        "source": {
            "grobid": {
                "tei_available": True,
            }
        },
    }


def collect_pymupdf_crop_candidates(pdf_path: Path, output_dir: Path) -> dict[str, Any]:
    """Use the existing PyMuPDF extractor only for crop candidate plumbing.

    The DMD-tuned text blocks from the fallback extractor are intentionally not
    used as GROBID logical text. Claude's alignment layer will decide where these
    candidates belong in the logical IR.
    """
    from tools.extract_pdf_layout_ir import build_ir

    crop_dir = output_dir / "pymupdf_crops"
    fallback_ir = build_ir(pdf_path, crop_dir)
    candidates = []
    for section in fallback_ir.get("sections", []):
        for block in section.get("blocks", []):
            if block.get("type") not in {"figure", "table", "equation_image"}:
                continue
            candidates.append(
                {
                    "id": block.get("id"),
                    "type": block.get("type"),
                    "page": block.get("page"),
                    "label": block.get("label"),
                    "caption_original": block.get("caption_original", ""),
                    "text_original": block.get("text_original", ""),
                    "image_path": block.get("image_path"),
                    "bbox": block.get("bbox"),
                    "alignment": {"status": "pending"},
                }
            )
    # Text-block geometry anchors: alignment matches GROBID paragraphs to these to
    # learn each paragraph's (page, y) so crops can be slotted in by position.
    text_anchors = []
    for section in fallback_ir.get("sections", []):
        for block in section.get("blocks", []):
            if block.get("type") == "paragraph" and block.get("text"):
                text_anchors.append(
                    {"text": block["text"], "page": block.get("page"), "bbox": block.get("bbox")}
                )
    return {
        "candidates": candidates,
        "text_anchors": text_anchors,
        "source": fallback_ir.get("source", {}),
        "fallback_counts": {
            "pages": len(fallback_ir.get("sections", [])),
            "crop_candidates": len(candidates),
            "equation_images": sum(1 for item in candidates if item.get("type") == "equation_image"),
            "figures": sum(1 for item in candidates if item.get("type") == "figure"),
            "tables": sum(1 for item in candidates if item.get("type") == "table"),
        },
    }


_ALIGN_TOKEN_RE = re.compile(r"[0-9A-Za-z]+")
# Minimum 3-gram containment for a GROBID paragraph to trust a PyMuPDF anchor's
# position. Tuned conservatively; recalibrate once GROBID runs on the corpus.
MATCH_THRESHOLD = 0.45


def _align_tokens(text: str) -> list[str]:
    return [t.lower() for t in _ALIGN_TOKEN_RE.findall(text or "")]


def _shingles(tokens: list[str], n: int = 3) -> set[str]:
    if len(tokens) < n:
        return {" ".join(tokens)} if tokens else set()
    return {" ".join(tokens[i:i + n]) for i in range(len(tokens) - n + 1)}


def _containment(a: set[str], b: set[str]) -> float:
    """Fraction of the smaller shingle set found in the other (robust to GROBID
    merging several PyMuPDF blocks into one paragraph, or vice versa)."""
    if not a or not b:
        return 0.0
    return len(a & b) / min(len(a), len(b))


def _best_anchor(text: str, anchors: list[dict[str, Any]], anchor_shingles: list[set[str]]):
    """Return (page, y0, confidence) of the best-matching anchor, or None."""
    sh = _shingles(_align_tokens(text))
    best, best_score = None, 0.0
    for anchor, ash in zip(anchors, anchor_shingles):
        score = _containment(sh, ash)
        if score > best_score:
            best, best_score = anchor, score
    if best is None or best_score < MATCH_THRESHOLD:
        return None
    bbox = best.get("bbox") or [0, 0, 0, 0]
    return best.get("page"), bbox[1], round(best_score, 3)


def _crop_to_block(crop: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": crop.get("id"),
        "type": crop.get("type"),
        "page": crop.get("page"),
        "label": crop.get("label"),
        "caption_original": crop.get("caption_original", ""),
        "text_original": crop.get("text_original", ""),
        "image_path": crop.get("image_path"),
        "bbox": crop.get("bbox"),
        "alignment": {"status": "placed"},
    }


def _placement_target(ir: dict[str, Any], crop: dict[str, Any]):
    """Where to insert a crop: (section, index_to_insert_after) or None.
    (a) caption-label match (e.g. paragraph contains 'Figure 1') — strongest;
    (b) else nearest confidently-positioned paragraph at/above the crop on its page;
    (c) else None -> leave unplaced (never guess into a wrong section)."""
    label = (crop.get("label") or "").strip().lower()
    if label:
        for section in ir.get("sections", []):
            for idx, b in enumerate(section.get("blocks", [])):
                if b.get("type") == "paragraph" and label in (b.get("text", "").lower()):
                    return section, idx

    crop_page = crop.get("page")
    crop_y = (crop.get("bbox") or [0, 0, 0, 0])[1]
    best = None  # (y, section, idx)
    for section in ir.get("sections", []):
        for idx, b in enumerate(section.get("blocks", [])):
            a = b.get("alignment") or {}
            if a.get("status") != "matched" or a.get("page") != crop_page:
                continue
            y = a.get("y", 0)
            if y <= crop_y and (best is None or y > best[0]):
                best = (y, section, idx)
    if best:
        return best[1], best[2]
    return None


def align_logical_blocks_to_geometry(ir: dict[str, Any], crop_data: dict[str, Any]) -> dict[str, Any]:
    """Place PyMuPDF crops into GROBID's logical flow.

    GROBID's paragraph ORDER is trusted (it's reliable); geometry is used only to
    decide WHERE each figure/equation crop slots in. A crop is inserted only when
    a caption-label or a confidently-positioned paragraph anchors it — otherwise it
    stays in source.crop_candidates as 'unplaced' (never inserted into a wrong spot).
    """
    anchors = crop_data.get("text_anchors", [])
    anchor_shingles = [_shingles(_align_tokens(a.get("text", ""))) for a in anchors]

    matched = low_conf = 0
    for section in ir.get("sections", []):
        for block in section.get("blocks", []):
            if block.get("type") != "paragraph":
                continue
            pos = _best_anchor(block.get("text", ""), anchors, anchor_shingles)
            if pos:
                page, y0, conf = pos
                block["page"] = page
                block["alignment"] = {"status": "matched", "page": page, "y": y0, "confidence": conf}
                matched += 1
            else:
                block["alignment"] = {"status": "low_confidence"}
                low_conf += 1

    placed = 0
    unplaced = []
    for crop in crop_data.get("candidates", []):
        target = _placement_target(ir, crop)
        if target is None:
            crop["alignment"] = {"status": "unplaced", "reason": "no confident anchor on crop page"}
            unplaced.append(crop)
            continue
        section, idx = target
        section["blocks"].insert(idx + 1, _crop_to_block(crop))
        placed += 1

    ir.setdefault("source", {})
    ir["source"]["crop_candidates"] = unplaced  # only crops we could not safely place
    ir["source"]["pymupdf_crop_source"] = crop_data.get("source", {})
    ir["source"]["pymupdf_crop_counts"] = crop_data.get("fallback_counts", {})
    ir["source"]["alignment"] = {
        "status": "done",
        "owner": "Claude",
        "method": "3-gram shingle containment + caption-label + geometry, safe-fallback",
        "match_threshold": MATCH_THRESHOLD,
        "paragraphs_matched": matched,
        "paragraphs_low_confidence": low_conf,
        "crops_placed": placed,
        "crops_unplaced": len(unplaced),
    }
    return ir


def extract(
    pdf_path: str,
    output_dir: str,
    *,
    grobid_url: str | None = None,
    start_command: str | None = None,
    save_tei: bool = True,
) -> dict[str, Any]:
    pdf = Path(pdf_path).resolve()
    out = Path(output_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)

    service = GrobidService(
        base_url=grobid_url or os.environ.get("GROBID_URL", DEFAULT_GROBID_URL),
        start_command=start_command or os.environ.get("GROBID_START_COMMAND"),
    )
    tei_xml = service.process_fulltext(pdf)
    if save_tei:
        (out / "grobid.tei.xml").write_text(tei_xml, encoding="utf-8")

    ir = parse_tei(tei_xml, pdf)
    crop_data = collect_pymupdf_crop_candidates(pdf, out)
    ir = align_logical_blocks_to_geometry(ir, crop_data)
    ir["source"]["grobid"]["url"] = service.base_url
    return ir


def _main() -> int:
    parser = argparse.ArgumentParser(description="Extract a paper with the GROBID + PyMuPDF hybrid backend.")
    parser.add_argument("pdf")
    parser.add_argument("--output", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--grobid-url", default=os.environ.get("GROBID_URL", DEFAULT_GROBID_URL))
    parser.add_argument("--start-command", default=os.environ.get("GROBID_START_COMMAND"))
    args = parser.parse_args()

    ir = extract(
        args.pdf,
        args.output_dir,
        grobid_url=args.grobid_url,
        start_command=args.start_command,
    )
    output = Path(args.output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(ir, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "title": ir.get("title_original"),
                "sections": len(ir.get("sections", [])),
                "references": len(ir.get("references", [])),
                "crop_candidates": len(ir.get("source", {}).get("crop_candidates", [])),
                "output": str(output).replace("\\", "/"),
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
