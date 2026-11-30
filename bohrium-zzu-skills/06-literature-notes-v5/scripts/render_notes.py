#!/usr/bin/env python3
"""Write an editable Markdown note directly from a source index and checked claims."""

import argparse
from collections import defaultdict
from pathlib import Path
import re
import sys
import tempfile

sys.dont_write_bytecode = True
import verify_notes as evidence


LABELS = {
    "en": {
        "title": "Literature notes", "cross": "Cross-source claims", "unavailable_group": "Unanchored scope",
        "unsectioned": "Unsectioned material", "location": "Source", "search": "Inspected",
        "reason": "Reason", "review": "Review", "visual": "Visual observation",
        "question": "Research question", "data": "Data", "method": "Methods", "result": "Result",
        "conclusion": "Conclusion", "limitation": "Limitation", "other": "Note", "reported": "Reported",
        "inferred": "Inference", "conflicting": "Conflicting evidence", "not_reported": "Not reported",
        "unavailable": "Unavailable",
    },
    "zh": {
        "title": "文献笔记", "cross": "跨来源陈述", "unavailable_group": "无法定位的范围",
        "unsectioned": "未分节材料", "location": "来源", "search": "已查范围",
        "reason": "原因", "review": "待复核", "visual": "图像观察",
        "question": "研究问题", "data": "数据", "method": "方法", "result": "结果",
        "conclusion": "结论", "limitation": "局限", "other": "笔记", "reported": "原文报告",
        "inferred": "推断", "conflicting": "证据冲突", "not_reported": "未报告", "unavailable": "材料不可用",
    },
}


def inline(text):
    return re.sub(r"([\\`*_<>{}\[\]~|&#])", r"\\\1", " ".join(text.split()))


def render(units, claims, findings, labels):
    by_anchor = {evidence.anchor(unit): unit for unit in units}
    unit_order = {key: i for i, key in enumerate(by_anchor)}
    sources, sections, section_titles, unit_sections = {}, {}, {}, {}
    for i, unit in enumerate(units):
        path = f"source index.units[{i}]"
        title = evidence.string(unit, "section", path, optional=True)
        section = evidence.string(unit, "section_id", path, optional=True)
        key = unit["source_id"], section or title or ""
        unit_sections[evidence.anchor(unit)] = key
        sources.setdefault(key[0], i)
        sections.setdefault(key, i)
        section_titles.setdefault(key, title or section or labels["unsectioned"])

    grouped = defaultdict(list)
    for claim in claims:
        links = claim.get("searched", []) if claim["status"] == "not_reported" else claim.get("evidence", [])
        anchors = sorted({evidence.anchor(link) for link in links}, key=unit_order.__getitem__)
        source_ids = {source_id for source_id, _ in anchors}
        if len(source_ids) == 1:
            key = unit_sections[anchors[0]]
            grouped[key].append((unit_order[anchors[0]], claim))
        else:
            group = "cross" if source_ids else "unavailable_group"
            grouped[(None, group)].append((len(units), claim))

    reviews = defaultdict(list)
    for finding in findings:
        reviews[finding["id"]].append(finding["code"])
    lines = [f"# {labels['title']}", ""]
    last_source = None
    keys = sorted(grouped, key=lambda key: (sources.get(key[0], len(units)), sections.get(key, len(units)), key[1]))
    for source_id, section in keys:
        if source_id is None:
            lines.extend([f"## {labels[section]}", ""])
        else:
            if source_id != last_source:
                lines.extend([f"## {inline(source_id)}", ""])
            lines.extend([f"### {inline(section_titles[source_id, section])}", ""])
        last_source = source_id
        for _, claim in sorted(grouped[source_id, section], key=lambda row: row[0]):
            id_, status, kind = claim["id"], claim["status"], claim["kind"]
            lines.extend([f"**{labels[kind]} · {labels[status]} ({inline(id_)})**  ", inline(claim["statement"]), ""])
            if claim.get("reason"):
                lines.append(f"- {labels['reason']}: {inline(claim['reason'])}")
            for link in claim.get("evidence", []):
                key = evidence.anchor(link)
                body = (link["quote"] if link["mode"] == "quote" else
                        f"{labels['visual']}: {link['observation']}")
                lines.append(f"- {labels['location']}: {inline(' / '.join((*key, by_anchor[key]['locator'])))} — {inline(body)}")
            for key in dict.fromkeys(evidence.anchor(link) for link in claim.get("searched", [])):
                lines.append(f"- {labels['search']}: {inline(' / '.join((*key, by_anchor[key]['locator'])))}")
            if reviews[id_]:
                codes = ", ".join(f"`{code}`" for code in dict.fromkeys(reviews[id_]))
                lines.append(f"- {labels['review']}: {codes}")
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def write_note(destination, markdown):
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", dir=destination.parent,
                                         prefix=destination.name + ".", suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(markdown)
        temporary.replace(destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main():
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source_index", type=Path)
    parser.add_argument("claims", type=Path)
    parser.add_argument("-o", "--output", type=Path, required=True)
    parser.add_argument("--language", choices=LABELS, default="en")
    args = parser.parse_args()
    try:
        inputs = (args.source_index, args.claims)
        if args.output.exists() and any(args.output.samefile(path) for path in inputs):
            raise ValueError("output path would overwrite an input")
        units, claims, required = evidence.validate(*(evidence.read_json(path) for path in inputs))
        result = evidence.verify(units, claims, required)
        findings = result["findings"]
        blockers = [row for row in findings if row["severity"] == "error" or row["code"] == "unsupported_numeric_literal"]
        if blockers:
            for row in blockers:
                print(f"{row['id'] or 'ledger'}: {row['code']} — {row['message']}", file=sys.stderr)
            return 1
        write_note(args.output, render(units, claims, findings, LABELS[args.language]))
    except (ValueError, OSError) as exc:
        print(f"render_notes.py: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
