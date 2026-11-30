#!/usr/bin/env python3
"""Propose auditable reading order for Poppler bbox-layout output."""

import argparse
import json
import math
from pathlib import Path
import re
import subprocess
import tempfile
import unicodedata
import xml.etree.ElementTree as ET


BBOX = ("xMin", "yMin", "xMax", "yMax")


def numbers(node, names):
    try:
        values = [float(node.attrib[name]) for name in names]
    except (KeyError, ValueError) as error:
        raise ValueError(f"Missing or invalid geometry ({', '.join(names)})") from error
    if not all(math.isfinite(value) for value in values):
        raise ValueError("Coordinates must be finite")
    return values


def bbox(node):
    x0, y0, x1, y1 = box = numbers(node, BBOX)
    if x0 > x1 or y0 > y1:
        raise ValueError(f"Reversed bounding rectangle: {box}")
    return box


def suspect_characters(text):
    return any(char == "\ufffd" or unicodedata.category(char) in {"Co", "Cc"} for char in text)


def read_blocks(page, page_number, width, height):
    blocks = []
    word_count = 0
    for index, node in enumerate(page.findall(".//{*}block"), 1):
        lines = []
        flags = set()
        for line in node.findall("./{*}line"):
            words = [
                {"bbox": bbox(word), "text": "".join(word.itertext())}
                for word in line.findall("./{*}word")
            ]
            if not words:
                continue
            text = " ".join(word["text"] for word in words)
            if suspect_characters(text):
                flags.add("suspect_characters")
            word_count += len(words)
            lines.append({"bbox": bbox(line), "text": text, "words": words})
        if not lines:
            continue
        x0, y0, x1, y1 = rect = bbox(node)
        if y0 < height * 0.07 or y1 > height * 0.93:
            flags.add("page_edge")
        if x0 < -1 or y0 < -1 or x1 > width + 1 or y1 > height + 1:
            flags.add("outside_crop_box")
        if {unicodedata.bidirectional(char) for line in lines for char in line["text"]} & {"R", "AL"}:
            flags.add("right_to_left_text")
        blocks.append({
            "id": f"p{page_number:04d}-b{index:04d}", "source_index": index, "bbox": rect,
            "text": "\n".join(line["text"] for line in lines), "lines": lines, "flags": sorted(flags),
        })
    if word_count != len(page.findall(".//{*}word")):
        raise ValueError(f"Physical page {page_number} contains words outside the expected block/line structure")
    return blocks, word_count


def spatial_order(block):
    return block["bbox"][1], block["bbox"][0], block["source_index"]


def side(box, gutter, width):
    tolerance = width * 0.008
    if box[2] <= gutter - tolerance:
        return "left"
    if box[0] >= gutter + tolerance:
        return "right"
    return "middle"


def gutter_candidate(blocks, width):
    best = None
    weak = False
    for percent in range(35, 66):
        gutter = width * percent / 100
        # Keep notes, short labels, and page edges out of gutter detection.
        lanes = {"left": [], "right": []}
        crossing = 0
        for block in blocks:
            box = block["bbox"]
            if box[2] - box[0] < width * 0.16 or "page_edge" in block["flags"]:
                continue
            lane = side(box, gutter, width)
            if lane in lanes:
                lanes[lane].extend(line["bbox"] for line in block["lines"])
            elif box[2] - box[0] < width * 0.50:
                crossing += 1
        left, right = lanes.values()
        if not left or not right:
            continue
        weak = True
        overlap = min(max(b[3] for b in left), max(b[3] for b in right)) - max(
            min(b[1] for b in left), min(b[1] for b in right)
        )
        if overlap <= 0:
            continue
        score = (min(len(left), len(right)), -crossing, -abs(percent - 50))
        if best is None or score > best[0]:
            best = score, gutter
    return (best[1] if best else None), weak


def order_blocks(blocks, width):
    gutter, weak = gutter_candidate(blocks, width)
    if gutter is None:
        flags = ["weak_column_candidate"] if weak else []
        if any(block["bbox"][2] - block["bbox"][0] < width * 0.4 for block in blocks) and any(
            block["bbox"][0] >= width * 0.55 for block in blocks
        ):
            flags = ["weak_column_candidate"]
        for block in blocks:
            block["role"] = "single"
        return sorted(blocks, key=spatial_order), None, flags

    lane_blocks = [block for block in blocks if side(block["bbox"], gutter, width) != "middle"
                   and "page_edge" not in block["flags"]]
    column_top = min(block["bbox"][1] for block in lane_blocks)
    column_bottom = max(block["bbox"][3] for block in lane_blocks)
    separators = []
    remainder = []
    for block in blocks:
        x0, y0, x1, y1 = box = block["bbox"]
        if "page_edge" in block["flags"] and (y1 <= column_top or y0 >= column_bottom):
            block["role"] = "page_edge"
            separators.append(block)
            continue
        role = side(box, gutter, width)
        if role != "middle":
            block["role"] = role
            remainder.append(block)
            continue
        overlaps = any(min(y1, item["bbox"][3]) > max(y0, item["bbox"][1]) for item in lane_blocks)
        line_sides = {side(line["bbox"], gutter, width) for line in block["lines"]}
        if {"left", "right"} <= line_sides:
            block["flags"].append("both_columns_in_block")
        if x1 - x0 >= width * 0.50 and not overlaps and "both_columns_in_block" not in block["flags"]:
            block["role"] = "full_width"
            separators.append(block)
            continue
        block["role"] = "ambiguous"
        block["flags"].append("crosses_gutter")
        if overlaps:
            block["flags"].append("overlaps_columns")
            remainder.append(block)
        else:
            separators.append(block)

    rank = {"left": 0, "right": 1, "ambiguous": 2}
    ordered = []
    for separator in sorted(separators, key=spatial_order):
        split_y = separator["bbox"][1]
        band = [block for block in remainder if block["bbox"][1] < split_y]
        ordered.extend(sorted(band, key=lambda block: (rank[block["role"]], spatial_order(block))))
        ordered.append(separator)
        remainder = [block for block in remainder if block["bbox"][1] >= split_y]
    ordered.extend(sorted(remainder, key=lambda block: (rank[block["role"]], spatial_order(block))))
    flags = ["provisional_gutter_blocks"] if any(block["role"] == "ambiguous" for block in blocks) else []
    return ordered, gutter, flags


def review(raw, first_page, last_page):
    xml = raw.decode("utf-8-sig")
    if "<!ENTITY" in xml or re.search(r"<!DOCTYPE[^>]*\[", xml, re.IGNORECASE):
        raise ValueError("Expected Poppler XHTML without XML entity declarations or an internal DTD")
    tree = ET.fromstring(xml)
    doc = tree.find("./{*}body/{*}doc")
    pages = [] if doc is None else doc.findall("./{*}page")
    if not pages:
        raise ValueError("No pages found in Poppler bbox-layout XHTML")
    if last_page is not None and len(pages) != last_page - first_page + 1:
        raise ValueError("Extracted page count differs from requested range. Check the PDF and page bounds.")

    result = []
    for physical_page, page in enumerate(pages, first_page):
        width, height = numbers(page, ("width", "height"))
        if width <= 0 or height <= 0:
            raise ValueError(f"Invalid dimensions for physical page {physical_page}")
        blocks, word_count = read_blocks(page, physical_page, width, height)
        ordered, gutter, flags = order_blocks(blocks, width)
        layout = "two_columns" if gutter is not None else "single_column"
        if not word_count or not any(block["text"].strip() for block in blocks):
            layout = "unresolved"
            flags.append("no_extracted_words")
        if blocks and all("page_edge" in block["flags"] for block in blocks):
            flags.append("only_page_edge_text")
        for index, block in enumerate(ordered, 1):
            block["proposed_index"] = index
        result.append({
            "physical_page": physical_page, "width": width, "height": height, "layout": layout,
            "gutter_x": gutter, "flags": flags, "word_count": word_count, "blocks": ordered,
            "source_block_order": [block["id"] for block in blocks],
        })
    return result


def extract_pdf(args, path):
    command = [args.pdftotext, "-bbox-layout", "-cropbox", "-enc", "UTF-8", "-f", str(args.first_page)]
    if args.last_page is not None:
        command.extend(["-l", str(args.last_page)])
    run = subprocess.run([*command, str(path), "-"], capture_output=True, timeout=args.timeout)
    notes = run.stderr.decode("utf-8", errors="replace").strip()
    if run.returncode:
        raise ValueError(f"pdftotext exited {run.returncode}: {notes or 'no diagnostic'}")
    return run.stdout, notes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--pdf", type=Path, help="source PDF to open with Poppler")
    source.add_argument("--bbox", type=Path, help="UTF-8 XHTML produced by Poppler -bbox-layout -cropbox")
    parser.add_argument("--source-label", help="original source PDF name or case material identifier")
    parser.add_argument("--output", required=True, type=Path, help="destination review JSON, separate from input")
    parser.add_argument("--first-page", type=int, default=1, help="1-based first physical page, default 1")
    parser.add_argument("--last-page", type=int, help="last physical page, inclusive")
    parser.add_argument("--pdftotext", default="pdftotext", help="Poppler executable name or full path")
    parser.add_argument("--timeout", default=90, type=int, help="maximum seconds for Poppler, default 90")
    parser.add_argument("--structured", action="store_true", help="emit anchored section and element candidates")
    parser.add_argument("--table-regions", type=Path, help="JSON of visually confirmed table row and column edges")
    args = parser.parse_args()
    if args.first_page < 1 or (args.last_page is not None and args.last_page < args.first_page) or args.timeout < 1:
        parser.error("Require 1 <= first-page <= last-page when supplied and timeout >= 1")
    if args.bbox and not (args.source_label and args.source_label.strip()):
        parser.error("--bbox requires --source-label identifying the original PDF")

    try:
        path = (args.pdf or args.bbox).resolve(strict=True)
        destination = args.output.resolve()
        region_path = args.table_regions.resolve(strict=True) if args.table_regions else None
        inputs = [source_path for source_path in (path, region_path) if source_path is not None]
        if any(destination == source_path or (destination.exists() and destination.samefile(source_path)) for source_path in inputs):
            parser.error("Output must be separate from source")
        raw, notes = extract_pdf(args, path) if args.pdf else (path.read_bytes(), "")
        pages = review(raw, args.first_page, args.last_page)
        report = {
            "schema": "pdf-layout-review/1", "source": args.source_label or path.name,
            "bbox_convention": "Poppler CropBox points, top-left origin, xMin/yMin/xMax/yMax",
            "extraction_warnings": notes.splitlines(), "pages": pages,
        }
        grid_lines = None
        if region_path:
            from table_grid import table_line_coverage, tables

            grid = tables(report, json.loads(region_path.read_text(encoding="utf-8-sig")))
            if args.structured:
                grid_lines = table_line_coverage(grid)
        if args.structured:
            from document_structure import structure

            report = structure(report, grid_lines)
        if region_path:
            report["tables"] = grid
        temp_path = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", dir=destination.parent,
                                             prefix=".layout-", suffix=".tmp", delete=False) as handle:
                temp_path = Path(handle.name)
                json.dump(report, handle, ensure_ascii=False, indent=2, allow_nan=False)
                handle.write("\n")
            temp_path.replace(destination)
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)
    except (ValueError, OSError, ET.ParseError, subprocess.TimeoutExpired) as error:
        parser.exit(2, f"layout review error: {error}\n")


if __name__ == "__main__":
    main()
