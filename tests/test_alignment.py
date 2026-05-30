"""Unit test for GROBID<->PyMuPDF alignment (no live GROBID needed).

Synthetic GROBID IR + PyMuPDF anchors/crops with known positions, asserting:
  - paragraphs that match an anchor get a position (status=matched)
  - a paragraph with no anchor is flagged low_confidence (never silently positioned)
  - a figure crop is placed by caption-label ("Figure 1")
  - an equation crop is placed by geometry (nearest matched paragraph above it)
  - a crop with no anchor on its page stays UNPLACED (never inserted wrongly)
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from extractor_backends.grobid_backend import align_logical_blocks_to_geometry


def make_ir():
    return {
        "sections": [
            {"id": "s1", "heading_original": "Introduction", "blocks": [
                {"id": "p1", "type": "paragraph",
                 "text": "the dynamic window approach is a method for collision avoidance in mobile robots",
                 "alignment": {"status": "pending"}},
                {"id": "p2", "type": "paragraph",
                 "text": "as shown in Figure 1 the robot trajectory is smooth",
                 "alignment": {"status": "pending"}},
            ]},
            {"id": "s2", "heading_original": "Method", "blocks": [
                {"id": "p3", "type": "paragraph",
                 "text": "the velocity space defines admissible velocities for the robot",
                 "alignment": {"status": "pending"}},
                {"id": "p4", "type": "paragraph",
                 "text": "totally unrelated gibberish zzz qqq wibble",
                 "alignment": {"status": "pending"}},
            ]},
        ],
    }


def make_crop_data():
    return {
        "text_anchors": [
            {"text": "the dynamic window approach is a method for collision avoidance in mobile robots",
             "page": 1, "bbox": [50, 100, 500, 130]},
            {"text": "as shown in Figure 1 the robot trajectory is smooth",
             "page": 1, "bbox": [50, 200, 500, 230]},
            {"text": "the velocity space defines admissible velocities for the robot",
             "page": 2, "bbox": [50, 300, 500, 330]},
        ],
        "candidates": [
            {"id": "fig1", "type": "figure", "label": "Figure 1", "page": 1,
             "bbox": [50, 400, 500, 600], "image_path": "fig1.png"},
            {"id": "eq2", "type": "equation_image", "label": "Equation (2)", "page": 2,
             "bbox": [50, 350, 500, 380], "image_path": "eq2.png"},
            {"id": "eq9", "type": "equation_image", "label": "Equation (9)", "page": 5,
             "bbox": [50, 100, 500, 130], "image_path": "eq9.png"},
        ],
        "source": {}, "fallback_counts": {},
    }


def find_block(ir, bid):
    for s in ir["sections"]:
        for i, b in enumerate(s["blocks"]):
            if b.get("id") == bid:
                return s, i, b
    return None, None, None


def main():
    ir = align_logical_blocks_to_geometry(make_ir(), make_crop_data())
    ok = True

    def check(name, cond):
        nonlocal ok
        print(f"  [{'PASS' if cond else 'FAIL'}] {name}")
        ok = ok and cond

    _, _, p1 = find_block(ir, "p1")
    _, _, p3 = find_block(ir, "p3")
    _, _, p4 = find_block(ir, "p4")
    check("p1 matched on page 1", p1["alignment"]["status"] == "matched" and p1["alignment"]["page"] == 1)
    check("p3 matched on page 2", p3["alignment"]["status"] == "matched" and p3["alignment"]["page"] == 2)
    check("p4 low_confidence (no anchor)", p4["alignment"]["status"] == "low_confidence")

    # figure placed by caption-label: should sit right after p2
    s_fig, i_fig, fig = find_block(ir, "fig1")
    check("figure fig1 inserted", fig is not None)
    if fig is not None:
        check("figure right after its 'Figure 1' paragraph", s_fig["blocks"][i_fig - 1]["id"] == "p2")

    # equation eq2 placed by geometry: right after p3 (nearest matched above on page 2)
    s_eq, i_eq, eq2 = find_block(ir, "eq2")
    check("equation eq2 inserted", eq2 is not None)
    if eq2 is not None:
        check("eq2 right after nearest matched paragraph p3", s_eq["blocks"][i_eq - 1]["id"] == "p3")

    # eq9 on page 5 has no anchor -> must stay unplaced, never inserted
    _, _, eq9_in_body = find_block(ir, "eq9")
    unplaced_ids = [c["id"] for c in ir["source"]["crop_candidates"]]
    check("eq9 NOT inserted into body", eq9_in_body is None)
    check("eq9 kept as unplaced", "eq9" in unplaced_ids)

    summary = ir["source"]["alignment"]
    check("summary crops_placed == 2", summary["crops_placed"] == 2)
    check("summary crops_unplaced == 1", summary["crops_unplaced"] == 1)

    print("\nalignment summary:", summary)
    print("RESULT:", "ALL GOOD" if ok else "*** ALIGNMENT BUG ***")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
