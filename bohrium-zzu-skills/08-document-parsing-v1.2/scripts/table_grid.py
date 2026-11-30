"""Use visually confirmed dividers to attach PDF text-layer words to table cells."""

from bisect import bisect_left, bisect_right
from collections import defaultdict
from itertools import chain


def edges(spec, field, limit):
    values = spec.get(field)
    if not isinstance(values, list) or not 2 <= len(values) <= 501:
        raise ValueError(f"{field} needs 2 to 501 grid edges")
    if any(type(value) not in (int, float) or not 0 <= value <= limit for value in values):
        raise ValueError(f"{field} has invalid or out-of-page coordinates")
    if any(left >= right for left, right in zip(values, values[1:])):
        raise ValueError(f"{field} must be strictly increasing")
    return values


def visible_cells(spec, rows, columns):
    row_count, column_count = len(rows) - 1, len(columns) - 1
    if row_count * column_count > 10_000:
        raise ValueError("Table grid exceeds 10,000 elementary cells")
    spans = spec.get("spans", [])
    if not isinstance(spans, list):
        raise ValueError("spans must be an array")
    owners, dimensions = {}, {}
    for entry in spans:
        if not isinstance(entry, dict):
            raise ValueError("Each span needs a row, column and positive extent")
        row, column, height, width = (entry.get("row"), entry.get("column"),
                                      entry.get("rowspan", 1), entry.get("colspan", 1))
        if (any(type(value) is not int or value < 1 for value in (row, column, height, width))
                or row + height - 1 > row_count or column + width - 1 > column_count):
            raise ValueError("A span must fit inside the grid, using one-based row and column positions")
        covered = [(r, c) for r in range(row, row + height) for c in range(column, column + width)]
        if owners.keys() & covered:
            raise ValueError("Declared spans overlap")
        owners.update(dict.fromkeys(covered, (row, column)))
        dimensions[row, column] = (height, width)
    for r in range(1, row_count + 1):
        for c in range(1, column_count + 1):
            if (r, c) not in owners:
                owners[r, c] = (r, c)
                dimensions[r, c] = (1, 1)
    return owners, dimensions


def intersects(a, b):
    return min(a[2], b[2]) > max(a[0], b[0]) and min(a[3], b[3]) > max(a[1], b[1])


def grid_hits(axis, begin, end):
    """Return one-based elementary intervals with positive overlap."""
    return range(max(1, bisect_right(axis, begin)), min(len(axis) - 1, bisect_left(axis, end)) + 1)


def page_words(page):
    for block in page["blocks"]:
        for line_number, line in enumerate(block["lines"], 1):
            for word_number, word in enumerate(line["words"], 1):
                yield {**word, "block_id": block["id"], "line": line_number, "word": word_number}


def cell_text(words):
    lines = []
    leading_box = None
    for word in sorted(words, key=lambda word: ((word["bbox"][1] + word["bbox"][3]) / 2, word["bbox"][0])):
        _, top, _, bottom = word["bbox"]
        center = (top + bottom) / 2
        if leading_box is None or not leading_box[1] <= center <= leading_box[3]:
            lines.append([])
            leading_box = word["bbox"]
        lines[-1].append(word)
    ordered = [sorted(line, key=lambda word: word["bbox"][0]) for line in lines]
    return "\n".join(" ".join(word["text"] for word in line) for line in ordered), [
        word for line in ordered for word in line
    ]


def extract_grid(page, source, id_, rows, columns, owners, dimensions):
    region = [columns[0], rows[0], columns[-1], rows[-1]]
    assigned = defaultdict(list)
    ambiguous = set()
    unresolved = []
    for word in page_words(page):
        left, top, right, bottom = word["bbox"]
        if not intersects(word["bbox"], region):
            continue
        hits = {owners[row, col] for row in grid_hits(rows, top, bottom) for col in grid_hits(columns, left, right)}
        fits = columns[0] <= left <= right <= columns[-1] and rows[0] <= top <= bottom <= rows[-1]
        if fits and len(hits) == 1:
            assigned[next(iter(hits))].append(word)
        else:
            ambiguous.update(hits)
            unresolved.append({**word, "reason": "crosses_cell_boundary" if fits else "crosses_table_boundary",
                               "candidate_cells": [{"row": row, "column": column} for row, column in sorted(hits)]})
    cells = []
    for (row, column), (height, width) in sorted(dimensions.items()):
        text, words = cell_text(assigned[row, column])
        if (row, column) in ambiguous:
            status = "ambiguous_boundary"
        else:
            status = "text_layer_candidate" if text.strip() else "no_extracted_words"
        cells.append({
            "row": row, "column": column, "rowspan": height, "colspan": width, "text": text,
            "bbox": [columns[column - 1], rows[row - 1], columns[column + width - 1], rows[row + height - 1]],
            "status": status, "words": words,
        })
    needs_review = bool(unresolved) or any(cell["status"] != "text_layer_candidate" for cell in cells)
    return {
        "id": id_, "material": source, "physical_page": page["physical_page"], "bbox": region,
        "row_edges": rows, "column_edges": columns,
        "status": "needs_visual_review" if needs_review else "text_layer_candidates",
        "cells": cells, "unassigned_words": unresolved,
    }


def tables(layout, manifest):
    specs = manifest.get("tables") if isinstance(manifest, dict) else None
    if not isinstance(specs, list) or not specs:
        raise ValueError("Table regions must be an object with a nonempty tables array")
    pages = {page["physical_page"]: page for page in layout["pages"]}
    occupied = defaultdict(list)
    seen = set()
    result = []
    for spec in specs:
        if not isinstance(spec, dict):
            raise ValueError("Each table region must be an object")
        id_, physical_page = spec.get("id"), spec.get("physical_page")
        if not isinstance(id_, str) or not id_.strip() or id_ in seen:
            raise ValueError("Table IDs must be unique nonempty strings")
        if type(physical_page) is not int or physical_page not in pages:
            raise ValueError(f"Table {id_} requests a physical page outside this extraction")
        page = pages[physical_page]
        rows = edges(spec, "row_edges", page["height"])
        columns = edges(spec, "column_edges", page["width"])
        rectangle = [columns[0], rows[0], columns[-1], rows[-1]]
        if any(intersects(rectangle, prior) for prior in occupied[physical_page]):
            raise ValueError(f"Table regions overlap on physical page {physical_page}")
        owners, dimensions = visible_cells(spec, rows, columns)
        result.append(extract_grid(page, layout["source"], id_, rows, columns, owners, dimensions))
        occupied[physical_page].append(rectangle)
        seen.add(id_)
    return result


def table_line_coverage(table_reports):
    covered = defaultdict(set)
    for table in table_reports:
        for word in chain(table["unassigned_words"], *(cell["words"] for cell in table["cells"])):
            covered[word["block_id"], word["line"]].add(word["word"])
    return covered
