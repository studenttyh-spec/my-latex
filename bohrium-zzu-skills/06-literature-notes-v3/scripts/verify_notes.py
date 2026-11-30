#!/usr/bin/env python3
"""Check anchored evidence in research notes. Uses Python 3.10+ only.

See ../references/evidence-and-use.md for the source index and claim schema.
Exit 0 means no findings, 1 means errors or review candidates, and 2 means
invalid input or an I/O error. The report identifies claim IDs and locators.
Quote, coverage, and literal checks help review source support. Interpret
claims, visual observations, and inferences against the original material.
"""

import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys
import unicodedata


KINDS = {"question", "data", "method", "result", "conclusion", "limitation", "other"}
STATUSES = {"reported", "inferred", "conflicting", "not_reported", "unavailable"}
NUMBER = re.compile(
    r"(?<![A-Za-z0-9_])[+−-]?(?:(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)"
    r"(?:\.[0-9]+)?|\.[0-9]+)(?:[eE][+−-]?[0-9]+)?(?![A-Za-z0-9_]|\.[0-9])"
)


def unique_keys(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError(f"duplicate JSON key {key!r}")
        value[key] = item
    return value


def invalid_constant(value):
    raise ValueError(f"{value!r} is not a JSON value")


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"),
                          object_pairs_hook=unique_keys, parse_constant=invalid_constant)
    except (ValueError, OSError, RecursionError) as exc:
        raise ValueError(f"{path}: {exc}") from exc


def array(row, name, path, *, optional=False):
    if not isinstance(row, dict):
        raise ValueError(f"{path} must be an object")
    value = row.get(name, [] if optional else None)
    if not isinstance(value, list):
        raise ValueError(f"{path}.{name} must be an array")
    return value


def string(row, name, path, *, optional=False):
    if not isinstance(row, dict):
        raise ValueError(f"{path} must be an object")
    if optional and name not in row:
        return
    value = row.get(name)
    if not isinstance(value, str) or (not optional and not value.strip()):
        rule = "a string" if optional else "a nonempty string"
        raise ValueError(f"{path}.{name} must be {rule}")
    if re.search(r"[\ud800-\udfff]", value):
        raise ValueError(f"{path}.{name} contains an unpaired Unicode surrogate")
    return value


def choice(row, name, path, valid, *, default=None):
    if default is not None and name not in row:
        row[name] = default
    value = string(row, name, path)
    if value not in valid:
        raise ValueError(f"{path}.{name} must be one of {', '.join(sorted(valid))}")
    return value


def anchor(link):
    return link["source_id"], link["unit_id"]


def scope_item(row, path):
    source_id = string(row, "source_id", path)
    kind = choice(row, "kind", path, KINDS)
    section_id = string(row, "section_id", path) if "section_id" in row else None
    return source_id, section_id, kind


def requested_scope(notes):
    rows = array(notes, "scope_coverage", "notes", optional=True)
    scope = [scope_item(row, f"notes.scope_coverage[{i}]") for i, row in enumerate(rows)]
    if len(scope) != len(set(scope)):
        raise ValueError("notes.scope_coverage contains a duplicate requirement")
    return scope


def validate(index, notes):
    units = array(index, "units", "source index")
    claims = array(notes, "claims", "notes")
    required = array(notes, "required_kinds", "notes", optional=True)
    if any(not isinstance(kind, str) or kind not in KINDS for kind in required):
        raise ValueError("notes.required_kinds contains an unknown claim kind")

    for i, unit in enumerate(units):
        path = f"source index.units[{i}]"
        for name in ("source_id", "unit_id", "locator"):
            string(unit, name, path)
        if "section_id" in unit:
            string(unit, "section_id", path)
        kind = choice(unit, "kind", path, {"text", "visual"}, default="text")
        string(unit, "text", path, optional=(kind == "visual"))

    for i, claim in enumerate(claims):
        path = f"notes.claims[{i}]"
        string(claim, "id", path)
        string(claim, "statement", path)
        choice(claim, "kind", path, KINDS)
        choice(claim, "status", path, STATUSES)
        string(claim, "reason", path, optional=True)
        if "unavailable_at" in claim:
            _, _, kind = scope_item(claim["unavailable_at"], f"{path}.unavailable_at")
            if claim["status"] != "unavailable" or kind != claim["kind"]:
                raise ValueError(f"{path}.unavailable_at requires status unavailable and the same kind")
        for collection in ("evidence", "searched"):
            for j, link in enumerate(array(claim, collection, path, optional=True)):
                link_path = f"{path}.{collection}[{j}]"
                string(link, "source_id", link_path)
                string(link, "unit_id", link_path)
                if collection == "evidence":
                    mode = choice(link, "mode", link_path, {"quote", "visual"}, default="quote")
                    string(link, "quote" if mode == "quote" else "observation", link_path)
    return units, claims, required


def normalize(text):
    return " ".join(unicodedata.normalize("NFC", text).split())


def numbers(text):
    return {match.group().replace("−", "-").replace(",", "") for match in NUMBER.finditer(text)}


def verify(units, claims, required, scoped=()):
    findings = []

    def add(code, message, *, severity="error", id_=None, **detail):
        findings.append({"id": id_, "severity": severity, "code": code, "message": message, **detail})

    by_anchor = {anchor(unit): unit for unit in units}
    unit_counts = Counter(anchor(unit) for unit in units)
    normalized = {key: normalize(unit.get("text", "")) for key, unit in by_anchor.items()}
    for (source_id, unit_id), count in unit_counts.items():
        if count > 1:
            add("duplicate_unit", "Source unit is defined more than once.",
                source_id=source_id, unit_id=unit_id, count=count)

    def resolve(link, id_):
        key = anchor(link)
        detail = {"id_": id_, "source_id": key[0], "unit_id": key[1]}
        if not unit_counts[key]:
            add("unknown_unit", "The specified source and unit pair is absent.", **detail)
            return None, detail
        if unit_counts[key] > 1:
            add("ambiguous_unit", "The specified source and unit pair is ambiguous.", **detail)
            return None, detail
        unit = by_anchor[key]
        detail["locator"] = unit["locator"]
        return unit, detail

    claim_counts = Counter(claim["id"] for claim in claims)
    for id_, count in claim_counts.items():
        if count > 1:
            add("duplicate_claim", "Claim ID is repeated.", id_=id_, count=count)
    if not claims:
        add("empty_claims", "The notes ledger contains no claims or scoped status rows.")
    for kind in sorted(set(required) - {claim["kind"] for claim in claims}):
        add("missing_required_kind", "No claim or status row covers the required kind.", kind=kind)

    verified_evidence = 0
    verified_searches = 0
    coverage = set()
    for claim in claims:
        id_ = claim["id"]
        if claim_counts[id_] > 1:
            continue
        status = claim["status"]
        spans = set()
        supported_units = set()
        quotes = []
        evidence = claim.get("evidence", [])
        for link in evidence:
            unit, detail = resolve(link, id_)
            if unit is None:
                continue
            key = anchor(link)
            expected = "text" if link["mode"] == "quote" else "visual"
            if unit["kind"] != expected:
                add("wrong_unit_kind", f"This evidence mode requires a {expected} unit.", **detail)
                continue
            if expected == "visual":
                spans.add((key, "visual"))
                add("visual_evidence", "Review this observation against the specified rendered region.",
                    severity="review", observation=link["observation"], **detail)
            else:
                quote = normalize(link["quote"])
                start = normalized[key].find(quote)
                if start < 0:
                    add("quote_not_found", "The quote is absent from the specified source unit.",
                        quote=link["quote"], **detail)
                    continue
                spans.add((key, start, start + len(quote)))
                quotes.append(quote)
            supported_units.add(key)
            verified_evidence += 1

        searched = set()
        for link in claim.get("searched", []):
            unit, _ = resolve(link, id_)
            if unit is not None:
                searched.add(anchor(link))
        verified_searches += len(searched)

        if status in {"reported", "inferred"} and not spans:
            add("missing_evidence", "At least one valid evidence item is required.", id_=id_)
        if status == "inferred" and spans:
            add("inferred_claim", "Check the inference and the premises in context.", severity="review", id_=id_)
        if status == "conflicting":
            if len(spans) < 2:
                add("insufficient_conflict_evidence", "A conflict requires two distinct valid evidence spans.", id_=id_)
            else:
                add("conflicting_evidence", "Compare the conflicting passages and their respective scopes.",
                    severity="review", id_=id_)
        if status == "not_reported" and not searched:
            add("missing_searched_scope", "Name at least one inspected source unit for the scoped absence.", id_=id_)
        if status in {"not_reported", "unavailable"} and not claim.get("reason", "").strip():
            add("missing_reason", "Explain the reviewed scope or why the material was unavailable.", id_=id_)

        if status == "reported" and quotes and len(quotes) == len(evidence):
            unsupported = numbers(claim["statement"]) - numbers("\n".join(quotes))
            if unsupported:
                add("unsupported_numeric_literal", "Inspect numeric literals absent from the anchored quotes.",
                    severity="review", id_=id_, missing=sorted(unsupported))

        if scoped:
            kind = claim["kind"]
            anchors = set()
            if status in {"reported", "inferred"} or (status == "conflicting" and len(spans) >= 2):
                anchors = supported_units
            if status == "not_reported" and claim.get("reason", "").strip():
                anchors = searched
            for key in anchors:
                coverage.add((key[0], None, kind))
                coverage.add((key[0], by_anchor[key].get("section_id"), kind))
            if status == "unavailable" and claim.get("reason", "").strip() and "unavailable_at" in claim:
                target = scope_item(claim["unavailable_at"], "unavailable_at")
                coverage.add(target)

    for source_id, section_id, kind in scoped:
        if (source_id, section_id, kind) not in coverage:
            add("missing_scoped_coverage", "No anchored claim or scoped status row covers this requested item.",
                source_id=source_id, section_id=section_id, kind=kind)

    return {
        "status": "findings" if findings else "clean",
        "counts": {
            "source_units": len(units), "claims": len(claims),
            "validated_evidence": verified_evidence, "validated_searches": verified_searches,
            "errors": sum(row["severity"] == "error" for row in findings),
            "reviews": sum(row["severity"] == "review" for row in findings),
            **({"covered_scope_items": sum(item in coverage for item in scoped),
                "required_scope_items": len(scoped)} if scoped else {}),
        },
        "findings": findings,
    }


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("source_index", type=Path, metavar="SOURCE_INDEX")
    parser.add_argument("notes", type=Path, metavar="NOTES")
    parser.add_argument("-o", "--output", type=Path, metavar="REPORT_JSON")
    args = parser.parse_args()
    try:
        notes = read_json(args.notes)
        units, claims, required = validate(read_json(args.source_index), notes)
        report = verify(units, claims, required, requested_scope(notes))
        content = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
        if args.output:
            if args.output.exists() and any(args.output.samefile(path) for path in (args.source_index, args.notes)):
                raise ValueError("report output path would overwrite an input file")
            args.output.write_text(content, encoding="utf-8")
        else:
            sys.stdout.write(content)
    except (ValueError, OSError) as exc:
        print(f"verify_notes.py: {exc}", file=sys.stderr)
        return 2
    return 1 if report["findings"] else 0


if __name__ == "__main__":
    sys.exit(main())
