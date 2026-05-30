import argparse
import json
import math
import re
import unicodedata
from pathlib import Path

import fitz


PRIVATE_MATH_RE = re.compile(r"[\uf8ee-\uf8ff]")
MATH_SYMBOL_RE = re.compile(r"[=+\-*/^_∑∏√≤≥≈≠∈→←·×÷∥′|{}\[\]()]")
INLINE_MATH_TRIGGER_RE = re.compile(r"[=+^_∑∏√≤≥≈≠∈→←·×÷∥′|{}]")
GREEK_RE = re.compile(r"[αβγδθλμσφΦΛΣΩ]")
MATH_FONT_RE = re.compile(r"(Math|CMSY|CMR|MSBM|PazoMath)", re.I)
LATEX_COMMAND_RE = re.compile(r"\\[A-Za-z]+")
EQUATION_NUMBER_RE = re.compile(r"\((\d+[a-zA-Z]?)\)\s*$")
EQUATION_NUMBER_ANY_RE = re.compile(r"\((\d+[a-zA-Z]?)\)")
SECTION_RE = re.compile(r"^(\d+(?:\.\d+)*)\.?\s+([A-Z][A-Za-z0-9,()& /:;'\-]{2,90})$")
SPECIAL_HEADING_RE = re.compile(r"^(Abbreviations|References|Acknowledgments?|Funding|Conflicts of Interest)$", re.I)
RUNNING_HEADER_RE = re.compile(r"^Sensors\s+2018,\s+18,\s+3461\b.*\b\d+\s+of\s+\d+\b", re.I)
ARTICLE_PREFIX_RE = re.compile(r"^(Article|Review|Letter|Communication|Editorial)\s+", re.I)
PANEL_LABEL_RE = re.compile(r"(?:\(?[a-z]\)?[\s,]*)+")
LONG_WORD_RE = re.compile(r"[A-Za-z]{4,}")
ALLOWED_MATH_WORDS = {
    "where",
    "vand",
    "pvand",
    "ttrbefore",
    "ttrafter",
    "trace",
    "tr",
}


def norm_text(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def clean_text(text: str, keep_private: bool = False) -> str:
    cleaned = []
    for ch in text or "":
        category = unicodedata.category(ch)
        if category.startswith("C") and not (keep_private and category == "Co"):
            continue
        cleaned.append(ch)
    return norm_text("".join(cleaned))


def clean_inline_text(text: str, keep_private: bool = False) -> str:
    cleaned = []
    for ch in text or "":
        category = unicodedata.category(ch)
        if category.startswith("C") and not (keep_private and category == "Co"):
            continue
        cleaned.append(ch)
    return "".join(cleaned)


def is_running_noise(text: str, bbox, page_rect):
    s = norm_text(text)
    if not s:
        return True
    if s.lower() == "sensors":
        return True
    if re.fullmatch(r"\d", s):
        return True
    if s in {"Therefore,", "Therefore"}:
        return True
    rect = fitz.Rect(bbox)
    if RUNNING_HEADER_RE.match(s):
        return True
    if rect.y1 < 76 and re.match(r"^Sensors\s+2018", s, re.I):
        return True
    if rect.y0 > page_rect.y1 - 85 and re.match(r"^Sensors\s+2018,\s+18,\s+3461;?\s+doi:", s, re.I):
        return True
    if rect.y0 > page_rect.y1 - 85 and "mdpi.com/journal/sensors" in s.lower():
        return True
    if re.fullmatch(r"\d+\s+of\s+\d+", s, re.I):
        return True
    if is_panel_label_text(s):
        return True
    return False


def is_panel_label_text(text: str) -> bool:
    s = norm_text(text)
    return bool(PANEL_LABEL_RE.fullmatch(s) and re.search(r"\([a-z]\)", s))


def clean_title(text: str) -> str:
    return ARTICLE_PREFIX_RE.sub("", norm_text(text or "")).strip()


def heading_info(text: str):
    s = norm_text(text)
    match = SECTION_RE.match(s)
    if match:
        number = match.group(1)
        return {"level": min(number.count(".") + 1, 3), "text": s}
    if SPECIAL_HEADING_RE.match(s):
        return {"level": 1, "text": s}
    return None


def clip_rect(rect, page_rect, pad=6):
    r = fitz.Rect(rect)
    r.x0 = max(page_rect.x0, r.x0 - pad)
    r.y0 = max(page_rect.y0, r.y0 - pad)
    r.x1 = min(page_rect.x1, r.x1 + pad)
    r.y1 = min(page_rect.y1, r.y1 + pad)
    return r


def save_crop(page, rect, out_path: Path, zoom: float = 2.5):
    pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=rect, alpha=False)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    pix.save(out_path)


def latex_atom(text: str) -> str:
    value = clean_inline_text(text).strip()
    replacements = {
        "×": r"\times ",
        "·": r"\cdot ",
        "−": "-",
        "∈": r"\in ",
        "≤": r"\le ",
        "≥": r"\ge ",
        "≈": r"\approx ",
        "≠": r"\ne ",
        "∑": r"\sum ",
        "∏": r"\prod ",
        "√": r"\sqrt ",
        "→": r"\to ",
        "←": r"\leftarrow ",
        "∀": r"\forall ",
        "\u0338=": r"\ne ",
        "∥": r"\|",
        "′": r"\prime ",
        "α": r"\alpha ",
        "β": r"\beta ",
        "γ": r"\gamma ",
        "δ": r"\delta ",
        "θ": r"\theta ",
        "λ": r"\lambda ",
        "μ": r"\mu ",
        "σ": r"\sigma ",
        "φ": r"\phi ",
        "Φ": r"\Phi ",
        "Λ": r"\Lambda ",
        "Σ": r"\Sigma ",
        "Ω": r"\Omega ",
    }
    for source, replacement in replacements.items():
        value = value.replace(source, replacement)
    value = value.replace(". . .", r"\cdots ")
    value = value.replace("· · ·", r"\cdots ")
    return re.sub(r"\s+", " ", value).strip()


def append_script(expression: str, role: str, script: str) -> str:
    script = latex_atom(script)
    if not expression or not script:
        return expression
    op = "_" if role == "sub" else "^"
    match = re.match(rf"^(.*)\{op}\{{([^{{}}]*)\}}$", expression)
    if match:
        before, existing = match.groups()
        separator = " " if (LATEX_COMMAND_RE.search(existing[-8:]) or LATEX_COMMAND_RE.match(script)) else ""
        return f"{before}{op}{{{existing}{separator}{script}}}"
    return f"{expression}{op}{{{script}}}"


def math_piece_is_strong(expression: str) -> bool:
    if not expression:
        return False
    return bool(
        "_" in expression
        or "^" in expression
        or "\\" in expression
        or re.search(r"[=+∈≤≥≈≠∥]", expression)
    )


def format_inline_expression(expression: str) -> str:
    expression = re.sub(r"\s+", " ", expression).strip()
    return expression


def latex_command_at_end(text: str) -> bool:
    return bool(re.search(r"\\[A-Za-z]+$", text or ""))


def latex_command_at_start(text: str) -> bool:
    return bool(re.match(r"\\[A-Za-z]+", text or ""))


def join_math_group(group) -> str:
    expression = ""
    for item in group:
        text = item["text"]
        if item["kind"] == "math" and expression:
            if latex_command_at_end(expression) and text[:1].isalpha():
                expression += " "
            elif expression[-1:].isalpha() and latex_command_at_start(text):
                expression += " "
        expression += text
    return format_inline_expression(expression)


def is_math_joiner_text(text: str) -> bool:
    return bool(re.fullmatch(r"[\s\d,.−\-]+", text or ""))


def collect_joiners_until_math(pieces, start: int):
    joiners = []
    index = start
    while index < len(pieces) and pieces[index]["kind"] == "plain" and is_math_joiner_text(pieces[index]["text"]):
        joiners.append(pieces[index])
        index += 1
    has_next_math = index < len(pieces) and pieces[index]["kind"] == "math"
    return joiners, index, has_next_math


def split_math_joiner_prefix(text: str):
    match = re.match(r"^([\s\d,.−\-]+)(.+)$", text or "")
    if not match:
        return "", text
    prefix, rest = match.group(1), match.group(2)
    while prefix.endswith(" ") and rest:
        prefix = prefix[:-1]
        rest = " " + rest
    return prefix, rest


def is_math_span(span, base_size: float, base_oy: float) -> bool:
    text = clean_inline_text(span.get("t", ""))
    stripped = text.strip()
    if not stripped:
        return False
    font = span.get("font", "")
    flags = int(span.get("fl") or 0)
    if INLINE_MATH_TRIGGER_RE.search(stripped) or GREEK_RE.search(stripped):
        return True
    if MATH_FONT_RE.search(font) and not re.fullmatch(r"[,.;:]", stripped):
        return True
    if flags != 4 and re.fullmatch(r"[A-Za-z]{1,3}", stripped):
        return True
    return False


def span_script_role(span, base_size: float, base_oy: float):
    text = clean_inline_text(span.get("t", ""))
    if not text.strip():
        return None
    size = float(span.get("sz") or 0)
    oy = float(span.get("oy") or base_oy)
    if size <= base_size * 0.86:
        if oy >= base_oy + 0.55:
            return "sub"
        if oy <= base_oy - 0.55:
            return "sup"
    return None


def split_math_edges(text: str):
    leading = re.match(r"^\s*", text).group(0)
    trailing = re.search(r"\s*$", text).group(0)
    core = text[len(leading) : len(text) - len(trailing) if trailing else len(text)]
    return leading, core, trailing


def render_math_aware(spans) -> str:
    if not spans:
        return ""

    visible = [
        span
        for span in spans
        if clean_inline_text(span.get("t", "")).strip() and float(span.get("sz") or 0) > 0
    ]
    if not visible:
        return clean_inline_text("".join(span.get("t", "") for span in spans))

    max_size = max(float(span.get("sz") or 0) for span in visible)
    normal = [span for span in visible if float(span.get("sz") or 0) >= max_size * 0.9]
    base_size = sorted(float(span.get("sz") or 0) for span in normal)[len(normal) // 2]
    base_oys = sorted(float(span.get("oy") or 0) for span in normal)
    base_oy = base_oys[len(base_oys) // 2]

    pieces = []
    for span in spans:
        raw = clean_inline_text(span.get("t", ""))
        if not raw:
            continue
        role = span_script_role(span, base_size, base_oy)
        if role and pieces and pieces[-1]["kind"] == "math":
            pieces[-1]["text"] = append_script(pieces[-1]["text"], role, raw)
            continue
        if role:
            pieces.append({"kind": "plain", "text": raw})
            continue

        if is_math_span(span, base_size, base_oy):
            leading, core, trailing = split_math_edges(raw)
            if leading:
                pieces.append({"kind": "plain", "text": leading})
            if core:
                pieces.append({"kind": "math", "text": latex_atom(core)})
            if trailing:
                pieces.append({"kind": "plain", "text": trailing})
        else:
            pieces.append({"kind": "plain", "text": raw})

    result = []
    i = 0
    while i < len(pieces):
        piece = pieces[i]
        if piece["kind"] != "math":
            result.append(piece["text"])
            i += 1
            continue

        group = [piece]
        j = i + 1
        while j < len(pieces):
            current = pieces[j]
            if current["kind"] == "math":
                group.append(current)
                j += 1
                continue
            if current["kind"] == "plain" and is_math_joiner_text(current["text"]):
                joiners, next_index, has_next_math = collect_joiners_until_math(pieces, j)
                if has_next_math:
                    group.extend(joiners)
                    group.append(pieces[next_index])
                    j = next_index + 1
                    continue
                joiner_text = "".join(item["text"] for item in joiners)
                current_expression = join_math_group(group)
                if next_index < len(pieces) and pieces[next_index]["kind"] == "plain":
                    prefix, rest = split_math_joiner_prefix(pieces[next_index]["text"])
                    if prefix and "=" in current_expression and re.search(r"\d", prefix):
                        group.extend(joiners)
                        group.append({"kind": "plain", "text": prefix})
                        pieces[next_index] = {"kind": "plain", "text": rest}
                        j = next_index
                        break
                if "=" in current_expression and re.search(r"\d", joiner_text):
                    group.extend(joiners)
                    j = next_index
                    break
                if any(ch in current_expression for ch in "[({") and re.search(r"\d", joiner_text):
                    group.extend(joiners)
                    j = next_index
                    break
                break
            if current["kind"] == "plain":
                prefix, rest = split_math_joiner_prefix(current["text"])
                current_expression = join_math_group(group)
                if prefix and "=" in current_expression and re.search(r"\d", prefix):
                    group.append({"kind": "plain", "text": prefix})
                    pieces[j] = {"kind": "plain", "text": rest}
                    break
            break

        expression = join_math_group(group)
        compact = expression.strip()
        strong = any(item["kind"] == "math" and math_piece_is_strong(item["text"]) for item in group)
        if strong and compact and len(compact) <= 90:
            result.append(f"${compact}$")
        else:
            result.append("".join(item["text"] for item in group))
        i = j

    return "".join(result)


def image_clusters(page, image_blocks):
    if not image_blocks:
        return []
    blocks = sorted([fitz.Rect(b["bbox"]) for b in image_blocks], key=lambda r: (r.y0, r.x0))
    clusters = []
    for rect in blocks:
        placed = False
        for cluster in clusters:
            union = fitz.Rect(cluster["rect"])
            vertically_close = rect.y0 <= union.y1 + 36 and rect.y1 >= union.y0 - 36
            horizontally_close = rect.x0 <= union.x1 + 60 and rect.x1 >= union.x0 - 60
            if vertically_close and horizontally_close:
                cluster["rect"] |= rect
                cluster["items"].append(rect)
                placed = True
                break
        if not placed:
            clusters.append({"rect": fitz.Rect(rect), "items": [rect]})
    return clusters


def caption_blocks(text_blocks):
    caps = []
    for block in text_blocks:
        text = norm_text(block["text"])
        if re.match(r"^(Figure|Fig\.|Table)\s+\d+", text, re.IGNORECASE):
            caps.append((fitz.Rect(block["bbox"]), text))
    return caps


def crop_for_caption(page, caption_rect, previous_caption_bottom):
    page_rect = page.rect
    top = max(72, previous_caption_bottom + 12)
    bottom = max(top + 40, caption_rect.y0 - 8)
    left = 60
    right = page_rect.x1 - 60
    return clip_rect(fitz.Rect(left, top, right, bottom), page_rect, pad=0)


def equation_canvas_rect(rect, page_rect, side_margin=60):
    r = fitz.Rect(rect)
    left = min(r.x0, page_rect.x0 + side_margin)
    right = max(r.x1, page_rect.x1 - side_margin)
    return clip_rect(fitz.Rect(left, r.y0, right, r.y1), page_rect, pad=0)


def extend_crop_to_panel_labels(crop_rect, text_blocks, caption_rect, page_rect):
    r = fitz.Rect(crop_rect)
    cap_top = caption_rect.y0 if caption_rect else page_rect.y1
    extended = False
    for row in visual_text_rows(text_blocks):
        if not is_panel_label_text(row["text"]):
            continue
        label_rect = row["rect"]
        horizontally_overlaps = label_rect.x1 >= r.x0 and label_rect.x0 <= r.x1
        close_below_crop = r.y1 - 12 <= label_rect.y0 <= r.y1 + 45
        above_caption = label_rect.y1 < cap_top - 2
        if horizontally_overlaps and close_below_crop and above_caption:
            r |= label_rect
            extended = True
    if extended:
        r.y1 = min(page_rect.y1, r.y1 + 4)
    return clip_rect(r, page_rect, pad=0)


def looks_like_display_math(text: str):
    s = norm_text(text)
    if not s:
        return False
    if re.match(r"^Sensors\s+2018", s, re.I):
        return False
    if re.match(r"^(Figure|Fig\.|Table)\s+\d+", s, re.I):
        return False
    if re.fullmatch(r"(?:\([a-zA-Z]\)\s*)+", s):
        return False

    if PRIVATE_MATH_RE.search(s):
        return True

    if len(s) > 220:
        return False

    if re.match(r"^[A-Za-z][A-Za-z0-9]*(?:before|after)?\s*=$", s):
        return True

    words = [word.lower() for word in LONG_WORD_RE.findall(s)]
    prose_words = [word for word in words if word not in ALLOWED_MATH_WORDS]
    if len(prose_words) > 1:
        return False

    has_equation_number = bool(EQUATION_NUMBER_RE.search(s))
    symbol_count = len(MATH_SYMBOL_RE.findall(s))
    has_operator = bool(re.search(r"(=|≈|≤|≥|≠|∈|\\(?:frac|sum|int|lambda|Phi|phi|sigma|mu|omega))", s))
    if GREEK_RE.search(s) and len(prose_words) == 0 and len(s.split()) <= 12:
        return True
    if has_equation_number and symbol_count >= 1:
        return True
    if len(prose_words) == 0 and len(s.split()) <= 4:
        if symbol_count >= 1:
            return True
        if re.match(r"^[A-Za-z][A-Za-z0-9]*(?:before|after)?$", s):
            return True
    if has_operator and len(s.split()) <= 4 and len(prose_words) == 0:
        return True
    if has_operator and symbol_count >= 2 and len(s.split()) <= 14:
        return True
    return False


def split_long_paragraph(text: str, max_len: int = 850):
    text = norm_text(text)
    if len(text) <= max_len:
        return [text]

    sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z(])", text)
    chunks = []
    current = ""
    for sentence in sentences:
        if not current:
            current = sentence
            continue
        if len(current) + 1 + len(sentence) <= max_len:
            current += " " + sentence
        else:
            chunks.append(current)
            current = sentence
    if current:
        chunks.append(current)

    if len(chunks) == 1 and len(chunks[0]) > max_len:
        chunks = []
        remaining = text
        while len(remaining) > max_len:
            cut = remaining.rfind(" ", 0, max_len)
            if cut < 300:
                cut = max_len
            chunks.append(remaining[:cut].strip())
            remaining = remaining[cut:].strip()
        if remaining:
            chunks.append(remaining)

    return chunks


def equation_label(texts):
    joined = " ".join(texts)
    matches = EQUATION_NUMBER_ANY_RE.findall(joined)
    if matches:
        return f"Equation ({matches[-1]})"
    return "Equation"


def visual_text_rows(text_blocks):
    line_items = []
    for block_index, block in enumerate(text_blocks):
        for line_index, line in enumerate(block.get("lines", [])):
            rect = fitz.Rect(line["bbox"])
            line_items.append(
                {
                    "id": (block_index, line_index),
                    "rect": rect,
                    "text": line["text"],
                    "center": (rect.y0 + rect.y1) / 2,
                }
            )

    rows = []
    for item in sorted(line_items, key=lambda it: (it["center"], it["rect"].x0)):
        placed = False
        for row in rows:
            close_center = abs(item["center"] - row["center"]) <= 6
            if close_center:
                row["items"].append(item)
                row["rect"] |= item["rect"]
                row["center"] = (row["rect"].y0 + row["rect"].y1) / 2
                placed = True
                break
        if not placed:
            rows.append({"items": [item], "rect": fitz.Rect(item["rect"]), "center": item["center"]})

    for row in rows:
        row["items"].sort(key=lambda it: it["rect"].x0)
        row["text"] = norm_text(" ".join(item["text"] for item in row["items"]))
        row["ids"] = {item["id"] for item in row["items"]}

    return sorted(rows, key=lambda row: (row["rect"].y0, row["rect"].x0))


def group_math_blocks(text_blocks):
    candidates = [row for row in visual_text_rows(text_blocks) if looks_like_display_math(row["text"])]

    groups = []
    current = []
    for item in candidates:
        if not current:
            current = [item]
            continue

        previous = current[-1]
        vertical_gap = item["rect"].y0 - previous["rect"].y1
        separate_numbered_equations = (
            any(EQUATION_NUMBER_ANY_RE.search(row["text"]) for row in current)
            and EQUATION_NUMBER_ANY_RE.search(item["text"])
            and vertical_gap > 4
        )
        if vertical_gap > 28 or separate_numbered_equations:
            groups.append(current)
            current = [item]
        else:
            current.append(item)

    if current:
        groups.append(current)

    return groups


def build_text_entries(page_index, raw_idx, tb, math_line_ids, page_rect):
    remaining = []
    for line_idx, line in enumerate(tb.get("lines", [])):
        if (raw_idx, line_idx) in math_line_ids:
            continue
        text = clean_text(render_math_aware(line.get("spans", [])) or line.get("text", ""), keep_private=False)
        if not text:
            continue
        line_rect = fitz.Rect(line["bbox"])
        if is_running_noise(text, line_rect, page_rect):
            continue
        remaining.append({"text": text, "rect": line_rect, "line_idx": line_idx})

    if not remaining:
        return []

    body_left = min(line["rect"].x0 for line in remaining)
    groups = []
    current = []

    def flush_current():
        nonlocal current
        if current:
            groups.append(current)
            current = []

    for line in remaining:
        info = heading_info(line["text"])
        if info and line["rect"].width < page_rect.width * 0.72:
            flush_current()
            groups.append([line])
            continue

        starts_indented = line["rect"].x0 > body_left + 15
        current_text = " ".join(item["text"] for item in current)
        previous = current[-1] if current else None
        vertical_gap = line["rect"].y0 - previous["rect"].y1 if previous else 0
        should_split = bool(
            current
            and (
                vertical_gap > max(5, previous["rect"].height * 0.55)
                or (starts_indented and len(current_text) > 180 and not current_text.rstrip().endswith("-"))
            )
        )
        if should_split:
            flush_current()
        current.append(line)

    flush_current()

    entries = []
    expanded_groups = []
    for group in groups:
        text = norm_text(" ".join(item["text"] for item in group))
        info = heading_info(text)
        if info and fitz.Rect(group[0]["rect"]).width < page_rect.width * 0.72:
            expanded_groups.append(group)
            continue
        if len(text) > 900:
            for sub_index, chunk in enumerate(split_long_paragraph(text), start=1):
                rect = fitz.Rect(group[0]["rect"])
                for item in group[1:]:
                    rect |= item["rect"]
                expanded_groups.append([{"text": chunk, "rect": rect, "line_idx": group[0]["line_idx"]}])
        else:
            expanded_groups.append(group)

    multi = len(expanded_groups) > 1
    for part_index, group in enumerate(expanded_groups, start=1):
        text = norm_text(" ".join(item["text"] for item in group))
        if not text:
            continue
        rect = fitz.Rect(group[0]["rect"])
        for item in group[1:]:
            rect |= item["rect"]
        if is_running_noise(text, rect, page_rect):
            continue

        info = heading_info(text)
        base_id = f"p{page_index:04d}_text_{raw_idx + 1:04d}"
        block_id = base_id if not multi else f"{base_id}_part{part_index:02d}"
        if info and rect.width < page_rect.width * 0.72:
            entries.append(
                {
                    "id": block_id,
                    "type": "heading",
                    "level": info["level"],
                    "page": page_index,
                    "text": info["text"],
                    "bbox": [round(v, 2) for v in rect],
                }
            )
        else:
            entries.append(
                {
                    "id": block_id,
                    "type": "paragraph",
                    "page": page_index,
                    "text": text,
                    "bbox": [round(v, 2) for v in rect],
                }
            )

    return entries


def build_ir(pdf_path: Path, output_dir: Path):
    doc = fitz.open(pdf_path)
    image_dir = output_dir / "figures"
    equation_dir = output_dir / "equations"
    page_preview_dir = output_dir / "page_previews"
    sections = []
    title = ""
    image_count = 0
    equation_count = 0

    for page_index, page in enumerate(doc, start=1):
        page_blocks = page.get_text("dict")["blocks"]
        text_blocks = []
        image_blocks = []

        for block in page_blocks:
            btype = block.get("type")
            if btype == 0:
                parts = []
                for line in block.get("lines", []):
                    spans = [span.get("text", "") for span in line.get("spans", [])]
                    line_text = clean_text("".join(spans), keep_private=True)
                    if line_text:
                        parts.append(line_text)
                text = norm_text(" ".join(parts))
                if text:
                    lines = []
                    for line in block.get("lines", []):
                        line_spans = [span.get("text", "") for span in line.get("spans", [])]
                        line_text = clean_text("".join(line_spans), keep_private=True)
                        if line_text:
                            lines.append(
                                {
                                    "bbox": line["bbox"],
                                    "text": line_text,
                                    "spans": [
                                        {
                                            "t": span.get("text", ""),
                                            "sz": span.get("size", 0),
                                            "oy": (span.get("origin") or [0, 0])[1],
                                            "fl": span.get("flags", 0),
                                            "font": span.get("font", ""),
                                        }
                                        for span in line.get("spans", [])
                                    ],
                                }
                            )
                    text_blocks.append({"bbox": block["bbox"], "text": text, "lines": lines})
            elif btype == 1:
                rect = fitz.Rect(block["bbox"])
                if rect.width >= 30 and rect.height >= 20:
                    image_blocks.append(block)

        if not title:
            for tb in text_blocks:
                t = tb["text"]
                if (
                    len(t) > 8
                    and t.lower() != "sensors"
                    and not is_running_noise(t, tb["bbox"], page.rect)
                    and not re.match(r"^\d+\s+of\s+\d+$", t)
                ):
                    title = t
                    break

        captions = caption_blocks(text_blocks)
        clusters = image_clusters(page, image_blocks)
        figure_blocks = []
        used_clusters = set()
        previous_caption_bottom = 72

        for cap_index, (cap_rect, cap_text) in enumerate(captions, start=1):
            label_match = re.match(r"^((?:Figure|Fig\.|Table)\s+\d+)", cap_text, re.IGNORECASE)
            label = label_match.group(1).replace("Fig.", "Figure") if label_match else f"Figure {cap_index}"
            kind = "table" if label.lower().startswith("table") else "figure"
            caption_suppressed = bool(re.search(r"\bcont(?:inued|\.)", cap_text, re.I))
            cap_clean = "" if caption_suppressed else cap_text
            crop_rect = None

            best_idx = None
            best_dist = math.inf
            for idx, cluster in enumerate(clusters):
                if idx in used_clusters:
                    continue
                rect = cluster["rect"]
                if rect.y1 <= cap_rect.y0 + 8:
                    dist = abs(cap_rect.y0 - rect.y1)
                    if dist < best_dist:
                        best_idx = idx
                        best_dist = dist
            if best_idx is not None and best_dist < 220:
                crop_rect = clip_rect(clusters[best_idx]["rect"], page.rect, pad=10)
                used_clusters.add(best_idx)
            else:
                crop_rect = crop_for_caption(page, cap_rect, previous_caption_bottom)
            if crop_rect:
                crop_rect = extend_crop_to_panel_labels(crop_rect, text_blocks, cap_rect, page.rect)

            if crop_rect and crop_rect.width > 40 and crop_rect.height > 30:
                image_count += 1
                img_name = f"page_{page_index:04d}_{kind}_{image_count:04d}.png"
                img_path = image_dir / img_name
                save_crop(page, crop_rect, img_path)
                figure_blocks.append(
                    {
                        "id": f"p{page_index:04d}_media_{image_count:04d}",
                        "type": kind,
                        "page": page_index,
                        "label": label,
                        "caption_original": cap_clean,
                        "caption_suppressed": caption_suppressed,
                        "image_path": str(img_path.resolve()).replace("\\", "/"),
                        "bbox": [round(v, 2) for v in crop_rect],
                    }
                )
            previous_caption_bottom = max(previous_caption_bottom, cap_rect.y1)

        equation_blocks = []
        math_groups = group_math_blocks(text_blocks)
        math_line_ids = set()
        for group in math_groups:
            crop_rect = fitz.Rect(group[0]["rect"])
            for item in group[1:]:
                crop_rect |= item["rect"]
            tight_rect = clip_rect(crop_rect, page.rect, pad=5)
            if tight_rect.width <= 20 or tight_rect.height <= 8:
                continue
            crop_rect = equation_canvas_rect(tight_rect, page.rect)

            equation_count += 1
            eq_name = f"page_{page_index:04d}_equation_{equation_count:04d}.png"
            eq_path = equation_dir / eq_name
            save_crop(page, crop_rect, eq_path, zoom=3.0)
            texts = [item["text"] for item in group]
            for item in group:
                math_line_ids.update(item["ids"])
            equation_blocks.append(
                {
                    "id": f"p{page_index:04d}_equation_image_{equation_count:04d}",
                    "type": "equation_image",
                    "page": page_index,
                    "label": equation_label(texts),
                    "text_original": norm_text(" ".join(texts)),
                    "image_path": str(eq_path.resolve()).replace("\\", "/"),
                    "bbox": [round(v, 2) for v in crop_rect],
                }
            )

        text_entries = []
        for raw_idx, tb in enumerate(text_blocks):
            entries = build_text_entries(page_index, raw_idx, tb, math_line_ids, page.rect)
            for entry in entries:
                if re.match(r"^(Figure|Fig\.|Table)\s+\d+", entry["text"], re.IGNORECASE):
                    continue
                text_entries.append(entry)

        # Preserve rough page order by merging blocks by vertical position.
        merged = []
        for item in text_entries:
            merged.append((item["bbox"][1], item))
        for item in figure_blocks:
            merged.append((item["bbox"][1], item))
        for item in equation_blocks:
            merged.append((item["bbox"][1], item))
        blocks = [item for _, item in sorted(merged, key=lambda x: x[0])]

        preview_path = page_preview_dir / f"page_{page_index:04d}.png"
        save_crop(page, page.rect, preview_path, zoom=1.5)

        sections.append(
            {
                "id": f"page_{page_index:04d}",
                "level": 1,
                "heading_original": f"Page {page_index}",
                "page": page_index,
                "blocks": blocks,
            }
        )

    return {
        "schema_version": "paper-ir-v2",
        "source_pdf": str(pdf_path.resolve()).replace("\\", "/"),
        "extraction_method": "pymupdf-layout",
        "title_original": clean_title(title or pdf_path.stem),
        "authors": [],
        "abstract": [],
        "sections": sections,
        "references": [],
        "source": {
            "pages": len(doc),
            "figure_image_dir": str(image_dir.resolve()).replace("\\", "/"),
            "equation_image_dir": str(equation_dir.resolve()).replace("\\", "/"),
            "page_preview_dir": str(page_preview_dir.resolve()).replace("\\", "/"),
        },
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("pdf")
    parser.add_argument("--output", required=True)
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args()

    output = Path(args.output).resolve()
    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    ir = build_ir(Path(args.pdf).resolve(), output_dir)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(ir, ensure_ascii=False, indent=2), encoding="utf-8")
    total_blocks = sum(len(section["blocks"]) for section in ir["sections"])
    total_media = sum(1 for section in ir["sections"] for block in section["blocks"] if block["type"] in {"figure", "table", "equation_image"})
    total_equations = sum(1 for section in ir["sections"] for block in section["blocks"] if block["type"] == "equation_image")
    print(json.dumps({"pages": len(ir["sections"]), "blocks": total_blocks, "media": total_media, "equation_images": total_equations}, ensure_ascii=False))


if __name__ == "__main__":
    main()
