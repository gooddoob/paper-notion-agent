import argparse
import json
import difflib
import mimetypes
import os
import re
import time
from pathlib import Path

import requests


NOTION_API = "https://api.notion.com/v1"

INLINE_MATH_RE = re.compile(
    r"(\\\[(?P<bracket>.+?)\\\]|\\\((?P<paren>.+?)\\\)|\$\$(?P<display>.+?)\$\$|\$(?P<dollar>(?:\\.|[^$])+?)\$)",
    re.DOTALL,
)
MATH_SYMBOL_RE = re.compile(r"[=+\-*/^_∑∏√≤≥≈≠∈→←·×÷|{}\[\]()]")
HANGUL_RE = re.compile(r"[가-힣]")

UNICODE_LATEX_REPLACEMENTS = {
    "· · ·": r"\cdots",
    "···": r"\cdots",
    "·": r"\cdot",
    "−": "-",
    "×": r"\times",
    "÷": r"\div",
    "≤": r"\le",
    "≥": r"\ge",
    "≈": r"\approx",
    "≠": r"\ne",
    "∈": r"\in",
    "∑": r"\sum",
    "∏": r"\prod",
    "√": r"\sqrt",
    "→": r"\to",
    "←": r"\leftarrow",
    "∀": r"\forall",
    "\u0338=": r"\ne",
    "λ": r"\lambda",
    "Λ": r"\Lambda",
    "μ": r"\mu",
    "σ": r"\sigma",
    "Σ": r"\Sigma",
    "φ": r"\phi",
    "Φ": r"\Phi",
    "ω": r"\omega",
    "Ω": r"\Omega",
    "α": r"\alpha",
    "β": r"\beta",
    "γ": r"\gamma",
    "Γ": r"\Gamma",
    "δ": r"\delta",
    "Δ": r"\Delta",
    "ε": r"\epsilon",
    "θ": r"\theta",
    "Θ": r"\Theta",
}


def load_env(path: Path):
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        name = name.strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(name, value)


def normalize_equation(text: str):
    expression = (text or "").strip()
    expression = expression.replace("\x00", "(").replace("\x01", ")")
    expression = expression.replace("\x10", "(").replace("\x11", ")")
    for left, right in (("$$", "$$"), ("$", "$"), (r"\[", r"\]"), (r"\(", r"\)")):
        if expression.startswith(left) and expression.endswith(right):
            expression = expression[len(left) : len(expression) - len(right)].strip()
            break

    tag = re.search(r"\s*\((\d+[a-zA-Z]?)\)\s*$", expression)
    if tag:
        expression = expression[: tag.start()].rstrip() + rf" \tag{{{tag.group(1)}}}"

    for source, replacement in UNICODE_LATEX_REPLACEMENTS.items():
        expression = expression.replace(source, replacement)

    greek_lower = "alpha|beta|gamma|delta|epsilon|theta|lambda|mu|sigma|phi|omega"
    greek_upper = "Gamma|Delta|Theta|Lambda|Sigma|Phi|Omega"
    expression = re.sub(rf"\\({greek_lower})(\d+(?:-\d+)?|[ijknNp](?:-\d+)?)", r"\\\1_{\2}", expression)
    expression = re.sub(rf"\\({greek_upper})(?=[A-Za-z])", r"\\\1 ", expression)
    expression = re.sub(r"\b([Xxz])(\d+(?:-\d+)?|[Nijklr](?:-\d+)?)\b", r"\1_{\2}", expression)
    expression = re.sub(r"\b([A-Z])([lr])\b", r"\1_{\2}", expression)
    expression = re.sub(r"\b([xz])_\{i\}\+1\b", r"\1_{i+1}", expression)
    expression = re.sub(r"\]T\b", r"]^T", expression)
    expression = re.sub(r"\beT\b", r"e^T", expression)
    expression = re.sub(r"(?<!\{)\b([ARUVWQK])-1\b", r"\1^{-1}", expression)
    expression = re.sub(r"\b([A-Z])H\b", r"\1^H", expression)
    expression = re.sub(r"\\\s+", r"\\", expression)
    expression = re.sub(r"\s+", " ", expression).strip()
    return expression


def plain_text_item(text: str):
    return {"type": "text", "text": {"content": text or ""}}


def equation_text_item(expression: str):
    return {"type": "equation", "equation": {"expression": normalize_equation(expression)}}


def _katex_unsafe(normalized: str) -> bool:
    """True if the expression is structurally broken LaTeX (renders as a red KaTeX
    error in Notion): empty, unbalanced braces, or a leading/bare/trailing ^ or _.
    Single source of truth shared by the inline ($...$) and block-level paths."""
    s = (normalized or "").strip()
    if not s or s.count("{") != s.count("}"):
        return True
    if s[0] in "^_":
        return True
    n = len(s)
    for i, ch in enumerate(s):
        if ch in "^_":
            j = i + 1
            while j < n and s[j] == " ":
                j += 1
            if j >= n or s[j] in "^_}":
                return True
    return False


def is_safe_inline_equation(expression: str):
    raw = (expression or "").strip()
    normalized = normalize_equation(raw)
    if not normalized or len(normalized) > 90:
        return False
    if r"\tag" in normalized:
        return False
    if any(ord(ch) < 32 for ch in normalized):
        return False
    if normalized.count("{") != normalized.count("}"):
        return False
    if normalized.count("[") != normalized.count("]"):
        return False
    if HANGUL_RE.search(normalized):
        return False
    if re.search(r"(=|\+|-|\\times|\\div|\\approx|\\in)\s*$", normalized):
        return False
    if re.fullmatch(r"[A-Za-z]\s*=\s*\d+(?:\s*,\s*\d+)*,?", normalized):
        return False
    if re.fullmatch(r"[A-Za-z]\s*=\s*[A-Za-z]", normalized):
        return False
    if _katex_unsafe(normalized):  # broken sub/superscripts -> demote to plain text
        return False
    return bool(MATH_SYMBOL_RE.search(normalized) or "\\" in normalized)


def rich_text(text: str, parse_math: bool = True, parse_bare_math: bool = False):
    text = text or ""
    if not parse_math:
        return [plain_text_item(text)]

    items = []
    pos = 0
    for match in INLINE_MATH_RE.finditer(text):
        if match.start() > pos:
            items.append(plain_text_item(text[pos : match.start()]))
        expression = next(value for value in match.groupdict().values() if value is not None)
        if expression.strip():
            if is_safe_inline_equation(expression):
                items.append(equation_text_item(expression))
            else:
                items.append(plain_text_item(expression))
        pos = match.end()
    if pos < len(text):
        items.append(plain_text_item(text[pos:]))

    return items or [plain_text_item("")]


def looks_like_equation(text: str):
    s = (text or "").strip()
    if not s or len(s) > 240 or HANGUL_RE.search(s):
        return False
    if "@" in s or "://" in s:
        return False
    if INLINE_MATH_RE.fullmatch(s):
        return True

    math_symbols = len(MATH_SYMBOL_RE.findall(s))
    has_operator = bool(re.search(r"(=|≈|≤|≥|≠|\\(?:frac|sum|int|lambda|Phi|phi|sigma|mu|omega))", s))
    has_equation_number = bool(re.search(r"\(\d+[a-zA-Z]?\)\s*$", s))
    if has_operator and (math_symbols >= 2 or has_equation_number):
        return True
    if has_equation_number and math_symbols >= 3 and len(s.split()) <= 20:
        return True
    return False


def split_text(text: str, max_len: int = 1800):
    text = (text or "").strip()
    if not text:
        return []
    chunks = []
    while len(text) > max_len:
        cut = text.rfind(" ", 0, max_len)
        if cut < 300:
            cut = max_len
        chunks.append(text[:cut].strip())
        text = text[cut:].strip()
    if text:
        chunks.append(text)
    return chunks


def paragraph_units(text: str):
    text = (text or "").strip()
    if not text:
        return []

    units = []
    paragraphs = [part.strip() for part in re.split(r"\n\s*\n", text) if part.strip()]
    for paragraph in paragraphs:
        lines = [line.strip() for line in paragraph.splitlines() if line.strip()]
        if len(lines) > 1 and any(looks_like_equation(line) for line in lines):
            for line in lines:
                units.append(("equation" if looks_like_equation(line) else "paragraph", line))
        else:
            units.append(("equation" if looks_like_equation(paragraph) else "paragraph", paragraph))
    return units


def paragraph_blocks(text: str):
    blocks = []
    for kind, unit_text in paragraph_units(text):
        if kind == "equation":
            blocks.append(equation_block(unit_text))
            continue
        blocks.extend(
            {"object": "block", "type": "paragraph", "paragraph": {"rich_text": rich_text(chunk)}}
            for chunk in split_text(unit_text)
        )
    return blocks


def compact_equation_text(text: str):
    return re.sub(r"[^0-9A-Za-z\\{}()\[\]=+\-*/^_.,:]", "", text or "").lower()


def same_equationish_tail(tail: str, equation_text: str):
    compact_tail = compact_equation_text(tail)
    compact_equation = compact_equation_text(equation_text)
    if len(compact_tail) < 8 or len(compact_equation) < 8:
        return False
    if compact_tail in compact_equation or compact_equation in compact_tail:
        return True
    return difflib.SequenceMatcher(None, compact_tail, compact_equation).ratio() >= 0.55


def trim_added_equation_tail(text: str, source_text: str, next_block):
    if not text or not next_block or next_block.get("type") != "equation_image":
        return text
    if not (source_text or "").rstrip().endswith(":"):
        return text

    stripped = text.rstrip()
    colon_index = max(stripped.rfind(":"), stripped.rfind("\uff1a"))
    if colon_index < 0 or colon_index == len(stripped) - 1:
        return text

    tail = stripped[colon_index + 1 :].strip()
    equation_text = next_block.get("text_original") or ""
    if tail and (same_equationish_tail(tail, equation_text) or len(tail) >= 4):
        return stripped[: colon_index + 1]
    return text


def heading_block(level: int, text: str):
    level = max(1, min(3, int(level)))
    key = f"heading_{level}"
    return {"object": "block", "type": key, key: {"rich_text": rich_text(text or "Untitled")}}


def equation_block(text: str):
    expr = normalize_equation(text or "")
    if _katex_unsafe(expr):
        # broken expression -> demote to a plain-text paragraph (never a red KaTeX block)
        return {
            "object": "block",
            "type": "paragraph",
            "paragraph": {"rich_text": [plain_text_item(text or "")]},
        }
    return {
        "object": "block",
        "type": "equation",
        "equation": {"expression": expr},
    }


def code_block(text: str, language: str = "plain text"):
    return {
        "object": "block",
        "type": "code",
        "code": {"rich_text": rich_text(text or ""), "language": language},
    }


def divider_block():
    return {"object": "block", "type": "divider", "divider": {}}


def notion_headers(token: str, version: str):
    return {"Authorization": f"Bearer {token}", "Notion-Version": version}


def notion_json(method: str, url: str, token: str, version: str, body=None):
    headers = notion_headers(token, version)
    headers["Content-Type"] = "application/json; charset=utf-8"
    response = requests.request(method, url, headers=headers, json=body, timeout=60)
    if response.status_code >= 400:
        raise RuntimeError(f"Notion API {response.status_code}: {response.text}")
    return response.json()


def get_page(page_id: str, token: str, version: str):
    return notion_json("GET", f"{NOTION_API}/pages/{page_id}", token, version)


def update_page_title(page_id: str, title: str, token: str, version: str):
    body = {"properties": {"title": {"title": rich_text(title, parse_math=False)}}}
    return notion_json("PATCH", f"{NOTION_API}/pages/{page_id}", token, version, body)


def list_children(block_id: str, token: str, version: str):
    children = []
    cursor = None
    while True:
        url = f"{NOTION_API}/blocks/{block_id}/children?page_size=100"
        if cursor:
            url += f"&start_cursor={cursor}"
        response = notion_json("GET", url, token, version)
        children.extend(response.get("results", []))
        if not response.get("has_more"):
            return children
        cursor = response.get("next_cursor")


def clear_children(block_id: str, token: str, version: str):
    for child in list_children(block_id, token, version):
        notion_json("DELETE", f"{NOTION_API}/blocks/{child['id']}", token, version)
        time.sleep(0.05)


def upload_file(path: Path, token: str, version: str):
    filename = path.name
    content_type = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
    create_body = {"filename": filename, "content_type": content_type}
    created = notion_json("POST", f"{NOTION_API}/file_uploads", token, version, create_body)
    upload_id = created["id"]
    upload_url = created.get("upload_url") or f"{NOTION_API}/file_uploads/{upload_id}/send"

    headers = notion_headers(token, version)
    with path.open("rb") as f:
        response = requests.post(
            upload_url,
            headers=headers,
            files={"file": (filename, f, content_type)},
            timeout=120,
        )
    if response.status_code >= 400:
        raise RuntimeError(f"Notion file upload {response.status_code}: {response.text}")

    return upload_id


def image_block(path: Path, upload_id: str, caption: str):
    block = {
        "object": "block",
        "type": "image",
        "image": {
            "type": "file_upload",
            "file_upload": {"id": upload_id},
        },
    }
    if caption:
        block["image"]["caption"] = rich_text(caption[:1800])
    return block


def build_blocks(paper, token: str, version: str, dry_run: bool):
    title = paper.get("title_ko") or paper.get("title_original") or "Translated Paper"
    blocks = []
    if paper.get("title_original") and paper.get("title_original") != title:
        blocks.extend(paragraph_blocks("Original title: " + paper["title_original"]))
    if paper.get("source_pdf"):
        blocks.extend(paragraph_blocks("Source PDF: " + paper["source_pdf"]))
    blocks.append(divider_block())

    upload_manifest = []
    for section in paper.get("sections", []):
        heading = section.get("heading_ko") or section.get("heading_original") or f"Page {section.get('page', '')}"
        level = min(int(section.get("level") or 1) + 1, 3)
        if not re.match(r"^Page\s+\d+$", str(section.get("heading_original") or ""), re.I):
            blocks.append(heading_block(level, heading))

        section_blocks = section.get("blocks", [])
        for index, block in enumerate(section_blocks):
            next_block = section_blocks[index + 1] if index + 1 < len(section_blocks) else None
            btype = block.get("type")
            if btype == "paragraph":
                paragraph_text = block.get("text_ko") or block.get("text") or ""
                paragraph_text = trim_added_equation_tail(paragraph_text, block.get("text") or "", next_block)
                blocks.extend(paragraph_blocks(paragraph_text))
            elif btype == "heading":
                heading_text = block.get("heading_ko") or block.get("text_ko") or block.get("text") or ""
                heading_level = min(int(block.get("level") or 1) + 1, 3)
                blocks.append(heading_block(heading_level, heading_text))
            elif btype == "equation":
                if block.get("label"):
                    blocks.extend(paragraph_blocks(str(block["label"])))
                blocks.append(equation_block(block.get("latex") or block.get("text") or ""))
            elif btype in {"figure", "table", "equation_image"}:
                if btype == "equation_image":
                    caption = ""
                elif block.get("caption_suppressed"):
                    caption = ""
                else:
                    caption = block.get("caption_ko") or block.get("caption_original") or block.get("label") or ""
                image_path = block.get("image_path")
                if image_path and Path(image_path).exists():
                    if dry_run:
                        upload_id = "DRY_RUN_FILE_UPLOAD_ID"
                    else:
                        upload_id = upload_file(Path(image_path), token, version)
                    blocks.append(image_block(Path(image_path), upload_id, caption))
                    upload_manifest.append(
                        {
                            "block_id": block.get("id"),
                            "label": block.get("label"),
                            "image_path": image_path,
                            "file_upload_id": upload_id,
                        }
                    )
                elif caption:
                    blocks.extend(paragraph_blocks(caption))
            else:
                text = block.get("text_ko") or block.get("text")
                if text:
                    blocks.extend(paragraph_blocks(text))

    return title, blocks, upload_manifest


def append_children(parent_id: str, blocks, token: str, version: str):
    for start in range(0, len(blocks), 90):
        batch = blocks[start : start + 90]
        notion_json("PATCH", f"{NOTION_API}/blocks/{parent_id}/children", token, version, {"children": batch})
        time.sleep(0.35)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--translated-json", required=True)
    parser.add_argument("--blocks-output", default="output/notion_layout_blocks.json")
    parser.add_argument("--result-output", default="output/notion_layout_publish_result.json")
    parser.add_argument("--page-id", default="", help="Publish into an existing Notion page instead of creating a new page.")
    parser.add_argument("--replace", action="store_true", help="Delete existing children before publishing to --page-id.")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    load_env(Path(".env"))
    token = os.environ.get("NOTION_API_KEY")
    parent_page_id = os.environ.get("NOTION_PARENT_PAGE_ID")
    version = os.environ.get("NOTION_VERSION", "2026-03-11")
    if not token:
        raise SystemExit("NOTION_API_KEY is required.")
    if not parent_page_id:
        raise SystemExit("NOTION_PARENT_PAGE_ID is required.")

    paper = json.loads(Path(args.translated_json).read_text(encoding="utf-8"))
    title, blocks, upload_manifest = build_blocks(paper, token, version, args.dry_run)

    preview = {"title": title, "block_count": len(blocks), "uploads": upload_manifest, "children": blocks}
    Path(args.blocks_output).parent.mkdir(parents=True, exist_ok=True)
    Path(args.blocks_output).write_text(json.dumps(preview, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"dry_run": args.dry_run, "title": title, "blocks": len(blocks), "uploads": len(upload_manifest)}, ensure_ascii=False))
    if args.dry_run:
        return

    if args.page_id:
        page_id = args.page_id
        if args.replace:
            clear_children(page_id, token, version)
        update_page_title(page_id, title, token, version)
        append_children(page_id, blocks, token, version)
        page = get_page(page_id, token, version)
    else:
        page_body = {
            "parent": {"page_id": parent_page_id},
            "properties": {"title": {"title": rich_text(title, parse_math=False)}},
            "children": blocks[:90],
        }
        page = notion_json("POST", f"{NOTION_API}/pages", token, version, page_body)
        page_id = page["id"]
        if len(blocks) > 90:
            append_children(page_id, blocks[90:], token, version)

    result = {
        "title": title,
        "page_id": page_id,
        "url": page.get("url"),
        "block_count": len(blocks),
        "uploads": upload_manifest,
        "notion_version": version,
        "replaced": bool(args.page_id and args.replace),
    }
    Path(args.result_output).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"published": True, "url": page.get("url"), "blocks": len(blocks), "uploads": len(upload_manifest)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
