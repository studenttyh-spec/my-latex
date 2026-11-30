"""Build an anchored scientific-document outline from the reviewed text layer."""

from collections import defaultdict
import re
from statistics import median


NAMED_HEADINGS = {
    "abstract", "acknowledgments", "acknowledgements", "background", "conclusion",
    "conclusions", "discussion", "introduction", "materials and methods", "methods",
    "references", "results", "related work", "summary", "bibliography",
    "摘要", "引言", "绪论", "方法", "材料和方法", "材料与方法", "结果", "讨论",
    "结论", "参考文献", "致谢",
}
REFERENCES = {"references", "bibliography", "参考文献"}
NUMBERED_HEADING = re.compile(r"^(\d{1,2}(?:\.\d{1,2}){0,4})\.?\s+(.+)$")
LABEL = r"[A-Z]?\d+(?:[.\-]\d+)*[A-Z]?|[IVXLCDM]+"
CAPTION = re.compile(rf"^(fig(?:ure)?\.?|table|图|表)\s*({LABEL})(?=\s*(?:$|[:：|–—(（]|\.(?!\d)))", re.I)
EQUATION = re.compile(r"\(\s*([A-Z]?\d+(?:\.\d+)*)\s*\)\s*$", re.I)
PAGE_LABEL = re.compile(r"(?:page\s+)?(?:\d+|[ivxlcdm]+)(?:\s+of\s+\d+)?", re.I)
FOOTNOTE = re.compile(r"^(?:[†‡*]|footnote\s+\w+[.:]|[¹²³⁴⁵⁶⁷⁸⁹⁰])\s*", re.I)
FRONT_MATTER = re.compile(r"^(authors?|affiliations?|作者|单位)\s*[:：]", re.I)
PAGE_LEVEL_ROLES = {"running_header", "running_footer", "page_label", "margin_candidate",
                    "title", "author", "affiliation"}


def heading(text):
    label = text.casefold().rstrip(":：").strip()
    if label in NAMED_HEADINGS:
        return None, 1, label
    match = NUMBERED_HEADING.fullmatch(text)
    if match:
        number, label = match.groups()
        if len(label) <= 110 and label[0].isalpha() and label[-1] not in ".。?!；;":
            return number, number.count(".") + 1, label.casefold().rstrip(":：").strip()
    return None


def margin_key(page, line):
    _, top, _, bottom = line["bbox"]
    text = " ".join(line["text"].casefold().split())
    if text and top < page["height"] * 0.07:
        return "top", text
    if text and bottom > page["height"] * 0.93:
        return "bottom", text
    return None


def repeated_margins(pages):
    appearances = defaultdict(set)
    for page in pages:
        for block in page["blocks"]:
            for line in block["lines"]:
                key = margin_key(page, line)
                if key:
                    appearances[key].add(page["physical_page"])
    return {key for key, locations in appearances.items() if len(locations) > 1}


def title_line(page, margins):
    if page["physical_page"] != 1:
        return None
    lines = [line for block in page["blocks"] for line in block["lines"]
             if line["text"].strip() and margin_key(page, line) not in margins]
    if len(lines) < 4:
        return None
    normal_height = median(line["bbox"][3] - line["bbox"][1] for line in lines)
    for line in lines[:3]:
        _, top, _, bottom = line["bbox"]
        value = line["text"].strip()
        if (top < page["height"] * 0.30 and bottom - top >= normal_height * 1.30
                and 12 <= len(value) <= 220 and value[-1] not in ".。?!"
                and heading(value) is None and CAPTION.match(value) is None):
            return line
    return None


def classify(page, line, repeated, title, in_references):
    text = " ".join(line["text"].split())
    _, top, _, _ = line["bbox"]
    caption = CAPTION.match(text)
    if caption:
        word, number = caption.groups()
        role = "figure_caption" if word.casefold().startswith("fig") or word == "图" else "table_caption"
        return {"role": role, "label": number}
    equation = EQUATION.search(text)
    if equation and len(text) <= 120 and any(symbol in text[:equation.start()] for symbol in "=∑∫±≤≥≈"):
        return {"role": "equation", "label": equation.group(1)}
    if top >= page["height"] * 0.84 and FOOTNOTE.match(text):
        return {"role": "footnote"}
    edge = margin_key(page, line)
    if edge:
        position, _ = edge
        if position == "bottom" and PAGE_LABEL.fullmatch(text):
            return {"role": "page_label", "label": text}
        if edge in repeated:
            return {"role": "running_header" if position == "top" else "running_footer"}
    if line is title:
        return {"role": "title"}
    found = heading(text)
    if found is not None:
        number, level, semantic = found
        return {"role": "heading", "label": number, "level": level, "semantic": semantic}
    front = FRONT_MATTER.match(text) if page["physical_page"] == 1 and top < page["height"] * 0.4 else None
    if front:
        return {"role": "author" if front.group(1).casefold().startswith("author") or front.group(1) == "作者" else "affiliation"}
    if edge:
        return {"role": "margin_candidate"}
    return {"role": "reference" if in_references else "paragraph"}


def fragment(page, block, source, first, last, details):
    lines = block["lines"][first - 1:last]
    boxes = [line["bbox"] for line in lines]
    box = [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)]
    uncertain = set(block["flags"]) - {"page_edge"}
    if details["role"] == "margin_candidate":
        uncertain.add("unclassified_page_margin")
    if details["role"] == "table_adjacent":
        uncertain.add("contains_words_outside_table")
    return {
        "id": f"{block['id']}-l{first:03d}",
        **details,
        "text": "\n".join(line["text"] for line in lines),
        "source": {"material": source, "physical_page": page["physical_page"], "block_id": block["id"],
                   "first_line": first, "last_line": last, "bbox": box},
        "flags": sorted(uncertain),
        "word_count": sum(len(line["words"]) for line in lines),
    }


def continues_footnote(start, previous, current):
    left, top, _, bottom = current["bbox"]
    _, previous_top, _, previous_bottom = previous["bbox"]
    height = previous_bottom - previous_top
    indent = left - start["bbox"][0]
    return (height > 0 and 0.25 * height <= indent <= 3 * height
            and 0 <= top - previous_bottom <= height
            and 0.80 * height <= bottom - top <= 1.25 * height)


def structure(layout, grid_lines=None):
    source = layout["source"]
    grid_lines = grid_lines or {}
    margins = repeated_margins(layout["pages"])
    outline, stack, out_pages = [], [], []
    in_references = False
    for page in layout["pages"]:
        title = title_line(page, margins)
        elements = []
        for block in page["blocks"]:
            first = 1
            previous = None

            def emit(start, end, details):
                element = fragment(page, block, source, start, end, details)
                if element["role"] == "heading":
                    while stack and stack[-1]["level"] >= element["level"]:
                        stack.pop()
                    if element["level"] > 1:
                        parent_label = element["label"].rsplit(".", 1)[0]
                        if not stack or stack[-1]["label"] != parent_label:
                            element["flags"].append("unobserved_heading_parent")
                            stack.clear()
                    element["parent_id"] = stack[-1]["id"] if stack else None
                    stack.append(element)
                    outline.append({key: element[key] for key in ("id", "label", "level", "parent_id", "text", "source")})
                else:
                    element["section_id"] = (stack[-1]["id"] if stack and element["role"] not in PAGE_LEVEL_ROLES
                                             else None)
                elements.append(element)

            for number, line in enumerate(block["lines"], 1):
                covered = grid_lines.get((block["id"], number))
                if covered:
                    details = {"role": "table_body" if len(covered) == len(line["words"]) else "table_adjacent"}
                else:
                    details = classify(page, line, margins, title, in_references)
                if (previous and previous["role"] == "footnote" and details["role"] in {"paragraph", "margin_candidate"}
                        and continues_footnote(block["lines"][first - 1], block["lines"][number - 2], line)):
                    continue
                if previous is not None and (details != previous or details["role"] not in {"paragraph", "reference"}):
                    emit(first, number - 1, previous)
                    first = number
                if details["role"] == "heading":
                    in_references = details["semantic"] in REFERENCES
                previous = details
            if previous is not None:
                emit(first, len(block["lines"]), previous)
        words = sum(e["word_count"] for e in elements)
        if words != page["word_count"]:
            raise ValueError(f"Structured output lost text on physical page {page['physical_page']}")
        layer_status = "needs_visual_review" if set(page["flags"]) & {"no_extracted_words", "only_page_edge_text"} else "extracted_text_layer"
        out_pages.append({"physical_page": page["physical_page"], "width": page["width"], "height": page["height"],
                          "layout": page["layout"], "text_status": layer_status, "flags": page["flags"],
                          "word_count": words, "elements": elements})
    return {
        "schema": "pdf-document-structure/1", "source": source,
        "bbox_convention": layout["bbox_convention"], "extraction_warnings": layout["extraction_warnings"],
        "structure_status": "candidate_roles_from_text_layer", "outline": outline, "pages": out_pages,
        "coverage": {"word_count": sum(p["word_count"] for p in out_pages),
                     "element_count": sum(len(p["elements"]) for p in out_pages)},
    }
