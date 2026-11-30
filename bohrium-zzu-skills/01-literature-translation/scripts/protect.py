#!/usr/bin/env python3
"""Protect literal spans during scientific translation using Python 3.10+.

prepare SOURCE_JSON MASKED_JSON copies source fields and replaces protected
spans with stable [[[KEEP_000001]]] markers. Translate surrounding prose
into each draft row's "translation" field. Copy each marker verbatim once
in its original segment and keep segment rows in source order.

restore SOURCE_JSON DRAFT_JSON OUTPUT_JSON uses the original source to
check marker ownership and coverage, then reinstates the exact spans.
Use an empty translation for an explicitly untranslated segment.
Malformed inputs and marker failures exit 2 with a diagnostic before
changing the output. Successful preparation and restoration exit 0.
"""

import argparse
from collections import Counter
from copy import deepcopy
import json
from pathlib import Path
import re
import sys

sys.dont_write_bytecode = True
import audit


TAG = re.compile(r"\[\[\[KEEP_[0-9]{6,}\]\]\]")
TAG_PREFIX = re.compile(r"\[\s*\[\s*\[\s*KEEP(?=\s*[_0-9\]])", re.IGNORECASE)


def math_spans(text):
    markers = [m for m in audit.MATH_MARKER.finditer(text) if not audit.is_escaped(text, m.start())]
    spans = []
    pending = {}
    for position, marker in enumerate(markers):
        value = marker.group()
        if value == "$":
            following = markers[position + 1] if position + 1 < len(markers) else None
            if following is None or following.group() != "$":
                continue
            after = text[following.end():following.end() + 1]
            body = text[marker.end():following.start()]
            # Dollar amounts can occur before a formula. Prefer a clear math
            # expression when whitespace touches either inline delimiter.
            if not body.strip() or after.isdigit():
                continue
            if body != body.strip() and not (
                re.search(r"[\\=+*/<>^_]", body) or re.fullmatch(r"\w", body.strip())
            ):
                continue
            spans.append((marker.start(), following.end()))
        elif pending.get(value):
            opening = pending[value].pop()
            spans.append((opening, marker.end()))
        else:
            close = audit.MATH_DELIMITERS.get(value)
            if value.startswith(r"\begin"):
                close = value.replace(r"\begin", r"\end", 1)
            if close is not None:
                pending.setdefault(close, []).append(marker.start())
    return spans


def nonoverlapping(spans):
    selected = []
    for start, end in sorted(spans, key=lambda span: (span[0], -span[1])):
        if not selected or start >= selected[-1][1]:
            selected.append((start, end))
    return selected


def gaps(length, spans):
    cursor = 0
    for start, end in spans:
        if cursor < start:
            yield cursor, start
        cursor = end
    if cursor < length:
        yield cursor, length


def protected_spans(text):
    math = nonoverlapping(math_spans(text))
    # This table folds one character to one character, keeping offsets in
    # the original string. Only the unmodified original spans are restored.
    lex = text.translate(audit.FOLD)
    citations = []
    for start, end in gaps(len(text), math):
        for match in audit.CITATION.finditer(lex[start:end]):
            if match.lastgroup in {"bracket", "sup", "citekey", "pandoc"}:
                span_start = start + match.start()
                if not audit.is_escaped(text, span_start):
                    citations.append((span_start, start + match.end()))

    fixed = sorted(math + citations)
    numbers = []
    for start, end in gaps(len(text), fixed):
        part = lex[start:end]
        for match in audit.TOKEN.finditer(part):
            if match["number"] is not None or match["year"] is not None:
                offset = len(match.group()) - len(match.group().lstrip())
                numbers.append((start + match.start() + offset, start + match.end()))
    return sorted(fixed + numbers)


def prepare(source):
    ledger = {}
    next_id = 1
    for segment in source["segments"]:
        id_ = segment["id"]
        text = segment["source"]
        if id_ in ledger:
            raise ValueError(f"segment {id_!r}: duplicate source ID")
        if TAG_PREFIX.search(text.translate(audit.FOLD)):
            raise ValueError(f"segment {id_!r}: source text contains the reserved KEEP marker prefix")

        originals = {}
        pieces = []
        cursor = 0
        for start, end in protected_spans(text):
            tag = f"[[[KEEP_{next_id:06d}]]]"
            originals[tag] = text[start:end]
            pieces.extend((text[cursor:start], tag))
            cursor = end
            next_id += 1
        pieces.append(text[cursor:])
        ledger[id_] = originals
        segment["source"] = "".join(pieces)
    return ledger


def validate_coverage(ledger, rows):
    seen = set()
    for row in rows:
        actual = row["id"]
        if actual not in ledger:
            raise ValueError(f"segment {actual!r}: unknown draft ID")
        if actual in seen:
            raise ValueError(f"segment {actual!r}: duplicate draft ID")
        seen.add(actual)
    for expected in ledger:
        if expected not in seen:
            raise ValueError(f"segment {expected!r}: missing draft row")
    for expected, row in zip(ledger, rows):
        if row["id"] != expected:
            raise ValueError(f"segment {row['id']!r}: out of source order, expected {expected!r}")


def restore(ledger, draft):
    rows = draft["segments"]
    validate_coverage(ledger, rows)
    owners = {tag: id_ for id_, originals in ledger.items() for tag in originals}
    for row in rows:
        id_, text = row["id"], row["translation"]
        if row.get("status") == "untranslated":
            if text:
                raise ValueError(f"segment {id_!r}: untranslated rows require an empty translation")
            continue
        if not text.strip():
            raise ValueError(f"segment {id_!r}: translated or uncertain rows require a nonempty translation")

        expected = ledger[id_]
        present = Counter(TAG.findall(text))
        if TAG_PREFIX.search(TAG.sub("", text).translate(audit.FOLD)):
            raise ValueError(f"segment {id_!r}: malformed KEEP marker")
        for tag, count in present.items():
            if tag not in owners:
                raise ValueError(f"segment {id_!r}: unknown marker {tag}")
            if owners[tag] != id_:
                raise ValueError(f"segment {id_!r}: marker {tag} belongs to segment {owners[tag]!r}")
            if count != 1:
                raise ValueError(f"segment {id_!r}: duplicate marker {tag}")
        missing = expected.keys() - present.keys()
        if missing:
            raise ValueError(f"segment {id_!r}: missing markers {', '.join(sorted(missing))}")
        row["translation"] = TAG.sub(lambda match: expected[match.group()], text)


def main():
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    prepare_parser = commands.add_parser("prepare", help="replace literal spans with KEEP markers")
    prepare_parser.add_argument("source_json", type=Path, metavar="SOURCE_JSON")
    prepare_parser.add_argument("output_json", type=Path, metavar="MASKED_JSON")
    restore_parser = commands.add_parser("restore", help="validate markers and restore their original spans")
    restore_parser.add_argument("source_json", type=Path, metavar="SOURCE_JSON")
    restore_parser.add_argument("draft_json", type=Path, metavar="DRAFT_JSON")
    restore_parser.add_argument("output_json", type=Path, metavar="OUTPUT_JSON")
    args = parser.parse_args()

    try:
        inputs = [args.source_json]
        if args.command == "restore":
            inputs.append(args.draft_json)
        if args.output_json.exists() and any(args.output_json.samefile(path) for path in inputs):
            raise ValueError("output path would overwrite an input file")
        source = audit.load_json(args.source_json)
        audit.validate(deepcopy(source), args.source_json, source=True)
        ledger = prepare(source)
        result = source
        if args.command == "restore":
            result = audit.load_json(args.draft_json)
            audit.validate(deepcopy(result), args.draft_json, source=False)
            restore(ledger, result)
        output = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
        args.output_json.write_text(output, encoding="utf-8", errors="backslashreplace")
    except (OSError, ValueError) as exc:
        print(f"protect.py: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
