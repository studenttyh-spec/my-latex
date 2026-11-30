#!/usr/bin/env python3
"""Bind reviewed scientific claims to exact source units and build a local JSON ledger."""

import argparse
from decimal import Decimal, InvalidOperation
import hashlib
import json
from pathlib import Path
import re
import sys
import tempfile
import unicodedata


SCHEMA = "local-nanopub-ledger/1"
ATOM_FIELDS = ("subject", "predicate", "object", "polarity", "qualifiers")
UNIT_ALIASES = {
    "sec": "s", "second": "s", "seconds": "s", "秒": "s",
    "minute": "min", "minutes": "min", "分钟": "min",
    "hr": "h", "hour": "h", "hours": "h", "小时": "h", "days": "day", "天": "day",
    "℃": "°C", "℉": "°F", "µL": "μL", "µm": "μm",
}
UNITS = {"s", "ms", "min", "h", "day", "%", "°C", "°F", "K", "Pa", "kPa", "MPa", "GPa",
         "mW", "W", "kW", "μL", "mL", "L", "mL/min", "mL/h", "L/min", "L/h",
         "m", "cm", "mm", "μm", "nm", "mg", "g", "kg", "Hz", "kHz", "MHz"}
QUANTITY = re.compile(
    r"(?<![A-Za-z0-9_.+-])(?<!\d,)([+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?)\s*[-‐‑]?\s*"
    r"(" + "|".join(re.escape(unit) for unit in sorted(UNITS | UNIT_ALIASES.keys(), key=lambda unit: (-len(unit), unit)))
    + r")(?![A-Za-z0-9_/·^²³⁻])"
)


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def invalid_constant(value):
    raise ValueError(f"invalid JSON value {value!r}")


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"),
                          object_pairs_hook=unique_keys, parse_constant=invalid_constant)
    except (ValueError, OSError) as error:
        raise ValueError(f"{path}: {error}") from error


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def obj(value, label):
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be an object")
    return value


def rows(parent, key, *, optional=False):
    value = parent.get(key, [] if optional else None)
    if not isinstance(value, list):
        raise ValueError(f"{key} must be an array")
    return value


def text(value, key):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{key} must be a nonempty string")
    value.encode("utf-8")
    return value


def select(parent, names, *, nullable=False):
    return {name: (None if nullable and parent.get(name) is None else text(parent.get(name), name))
            for name in names}


def choice(parent, key, options, *, default=None):
    value = text(parent.get(key, default), key)
    if value not in options:
        raise ValueError(f"{key} must be one of {', '.join(options)}")
    return value


def pair(row):
    return text(row.get("source_id"), "source_id"), text(row.get("unit_id"), "unit_id")


def register(entries, key, value, label):
    if key in entries:
        raise ValueError(f"duplicate {label} {key!r}")
    entries[key] = value


def source_index(raw):
    obj(raw, "source index")
    sources, units = {}, {}
    for item in rows(raw, "sources"):
        item = obj(item, "source")
        required = select(item, ("source_id", "material"))
        metadata = select(item, ("title", "version", "metadata_locator"), nullable=True)
        authors = None if item.get("authors") is None else [text(a, "author") for a in rows(item, "authors")]
        year = item.get("year")
        if year is not None and (type(year) is not int or not 1000 <= year <= 9999):
            raise ValueError("source year must be a four-digit integer or null")
        identifiers = None if item.get("identifiers") is None else obj(item["identifiers"], "identifiers")
        if identifiers is not None:
            identifiers = {text(k, "identifier type"): text(v, k) for k, v in identifiers.items()}
        source = {**required, **metadata, "authors": authors, "year": year, "identifiers": identifiers}
        register(sources, source["source_id"], source, "source_id")

    for item in rows(raw, "units"):
        item = obj(item, "source unit")
        key = pair(item)
        if key[0] not in sources:
            raise ValueError(f"source/unit {key!r} refers to an unknown source")
        unit = select(item, ("source_id", "unit_id", "locator"))
        unit["kind"] = choice(item, "kind", ("text", "visual"), default="text")
        if unit["kind"] == "text":
            unit["text"] = text(item.get("text"), "unit text")
        register(units, key, unit, "source/unit")
    return sources, units


def resolve(item, units):
    key = pair(item)
    if key not in units:
        raise ValueError(f"unknown source/unit {key!r}")
    return units[key]


def word_char(char):
    east_asian = ("CJK", "HIRAGANA", "KATAKANA", "HANGUL", "IDEOGRAPHIC")
    return (char.isalnum() or char == "_") and not unicodedata.name(char, "").startswith(east_asian)


def complete_span(original, start, end):
    if start > 0 and word_char(original[start - 1]) and word_char(original[start]):
        return False
    if end < len(original) and word_char(original[end - 1]) and word_char(original[end]):
        return False
    if start > 1 and original[start].isdigit() and original[start - 1] in ".," and original[start - 2].isdigit():
        return False
    if end + 1 < len(original) and original[end - 1].isdigit() and original[end] in ".," and original[end + 1].isdigit():
        return False
    return not (start > 0 and original[start].isdigit() and original[start - 1] in "+−-")


def quote_bounds(unit, quote, supplied):
    original = unit["text"]
    if supplied is not None:
        if type(supplied) is not int or supplied < 0:
            raise ValueError("start_char must be a nonnegative Unicode code point offset")
        end = supplied + len(quote)
        if original.startswith(quote, supplied) and complete_span(original, supplied, end):
            return supplied, end
        raise ValueError("no complete exact quote at start_char")

    found = []
    at = original.find(quote)
    while at >= 0:
        end = at + len(quote)
        if complete_span(original, at, end):
            found.append((at, end))
        if len(found) > 1:
            raise ValueError("exact quote has multiple occurrences; use a longer span or set start_char")
        at = original.find(quote, at + 1)
    if not found:
        raise ValueError("no complete exact quote in the specified source unit")
    return found[0]


def bind(item, units):
    item = obj(item, "evidence")
    unit = resolve(item, units)
    evidence = select(unit, ("source_id", "unit_id", "locator"))
    evidence["relation"] = choice(item, "relation", ("supports", "premise", "contradicts"))
    mode = choice(item, "mode", ("quote", "visual"), default="quote")
    evidence["mode"] = mode
    if mode == "visual" and unit["kind"] == "visual":
        evidence["observation"] = text(item.get("observation"), "visual observation")
    elif mode == "quote" and unit["kind"] == "text":
        quote = text(item.get("quote"), "quote")
        start, end = quote_bounds(unit, quote, item.get("start_char"))
        evidence.update(quote=quote, start_char=start, end_char=end)
    else:
        raise ValueError(f"evidence mode {mode!r} is incompatible with unit kind {unit['kind']!r}")
    return evidence


def evidence_span(item):
    return pair(item), item.get("start_char"), item.get("end_char")


def quantities(value):
    value = re.sub(r"\s*/\s*", "/", value.replace("−", "-"))
    for number, unit in QUANTITY.findall(value):
        try:
            yield Decimal(number), UNIT_ALIASES.get(unit, unit)
        except InvalidOperation:
            continue


def quantity_flags(qualifiers, evidence):
    supported = {quantity for item in evidence if item["relation"] == "supports" and item["mode"] == "quote"
                 for quantity in quantities(item["quote"])}
    return [f"numeric_qualifier_needs_quote:{key}" for key, value in sorted(qualifiers.items())
            if set(quantities(value)) - supported]


def review_claim(evidence, certainty):
    spans = set()
    relations = set()
    flags = []
    for item in evidence:
        span = evidence_span(item)
        if span in spans:
            raise ValueError("evidence records must use distinct spans or visual source units")
        spans.add(span)
        relations.add(item["relation"])
    status = certainty["status"]
    if status == "reported" and ("supports" not in relations or "contradicts" in relations):
        raise ValueError("reported claims need direct supports evidence and no contradicts evidence")
    if status == "inferred" and ("premise" not in relations or "contradicts" in relations):
        raise ValueError("inferred claims need premise evidence and no contradicts evidence")
    if status == "conflicting" and not {"supports", "contradicts"} <= relations:
        raise ValueError("conflicting claims need both supports and contradicts evidence")
    if status == "inferred":
        if not certainty["limitations"]:
            raise ValueError("inferred claims need a limitation marking the inferential boundary")
        flags.append("inferred_claim")
    if status == "conflicting":
        flags.append("conflicting_evidence")
    if any(item["mode"] == "visual" for item in evidence):
        flags.append("visual_evidence")
    return flags


def curate_claim(item, units, sources, *, audit_quantities=False):
    atom = obj(item.get("assertion"), "assertion")
    assertion = select(atom, ("subject", "predicate", "object", "statement"))
    assertion["polarity"] = choice(atom, "polarity", ("affirmed", "negated"))
    qualifiers = obj(atom.get("qualifiers"), "assertion.qualifiers")
    assertion["qualifiers"] = {text(k, "qualifier key"): text(v, k) for k, v in qualifiers.items()}

    declared = obj(item.get("certainty"), "certainty")
    certainty = select(declared, ("rationale",))
    certainty["status"] = choice(declared, "status", ("reported", "inferred", "conflicting"))
    certainty["limitations"] = [text(x, "limitation") for x in rows(declared, "limitations", optional=True)]
    evidence = sorted((bind(item, units) for item in rows(item, "evidence")), key=canonical)
    flags = review_claim(evidence, certainty)
    if audit_quantities and certainty["status"] == "reported":
        flags.extend(quantity_flags(assertion["qualifiers"], evidence))
    cited = sorted({item["source_id"] for item in evidence})
    return assertion, {"evidence": evidence, "sources": [sources[key] for key in cited],
                       "certainty": certainty, "review_flags": flags}


def unresolved(item, units):
    status = choice(item, "status", ("not_reported", "unavailable", "insufficient_evidence", "out_of_scope"))
    searched = []
    for link in rows(item, "searched", optional=True):
        unit = resolve(obj(link, "searched unit"), units)
        searched.append(select(unit, ("source_id", "unit_id", "locator")))
    if status == "not_reported" and not searched:
        raise ValueError("not_reported requires at least one actually reviewed source unit")
    return {**select(item, ("draft_id", "query", "reason")), "status": status,
            "searched": sorted(searched, key=canonical)}


def atom_key(assertion):
    def normalized(value):
        return " ".join(unicodedata.normalize("NFC", value).split())

    fields = {key: normalized(assertion[key]) for key in ATOM_FIELDS if key != "qualifiers"}
    fields["qualifiers"] = sorted((normalized(key), normalized(value)) for key, value in assertion["qualifiers"].items())
    return canonical(fields)


def build(index, draft, *, audit_quantities=False):
    sources, units = source_index(index)
    obj(draft, "draft")
    case_id = text(draft.get("case_id"), "case_id")
    pubinfo = select(obj(draft.get("publicationInfo", {}), "publicationInfo"),
                     ("creator", "created_at", "license"), nullable=True)
    pubinfo["generator"] = "build_nanopubs.py/1"
    ids, atoms = {}, {}
    exported, pending = [], []
    for collection in ("claims", "unresolved"):
        for item in rows(draft, collection, optional=(collection == "unresolved")):
            item = obj(item, collection)
            draft_id = text(item.get("draft_id"), "draft_id")
            try:
                register(ids, draft_id, None, "draft_id")
                if collection == "unresolved":
                    pending.append(unresolved(item, units))
                    continue
                assertion, provenance = curate_claim(item, units, sources, audit_quantities=audit_quantities)
                key = atom_key(assertion)
                if key in atoms:
                    raise ValueError(f"duplicate atomic assertion; reconcile with {atoms[key]!r}")
                atoms[key] = draft_id
                content = {"assertion": assertion, "provenance": provenance, "publicationInfo": pubinfo}
                digest = hashlib.sha256(canonical([SCHEMA, case_id, content]).encode("utf-8")).hexdigest()
                exported.append({"id": f"urn:local-nanopub:sha256:{digest}", "draft_id": draft_id, **content})
            except ValueError as error:
                raise ValueError(f"draft {draft_id!r}: {error}") from error
    if not exported and not pending:
        raise ValueError("draft must contain at least one claim or unresolved item")
    return {"schema": SCHEMA, "case_id": case_id,
            "nanopublications": sorted(exported, key=lambda row: row["id"]),
            "unresolved": sorted(pending, key=lambda row: row["draft_id"])}


def write_json(path, result):
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", delete=False,
                                         dir=path.parent, prefix=".nanopub-", suffix=".tmp") as handle:
            temporary = Path(handle.name)
            json.dump(result, handle, indent=2, ensure_ascii=False, sort_keys=True, allow_nan=False)
            handle.write("\n")
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main():
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source_index", type=Path)
    parser.add_argument("draft", type=Path)
    parser.add_argument("--output", "-o", type=Path, required=True, help="local JSON ledger path")
    parser.add_argument("--audit-quantities", action="store_true", help="flag reported quantities missing from supporting quotes")
    args = parser.parse_args()
    try:
        source_path, draft_path = args.source_index.resolve(strict=True), args.draft.resolve(strict=True)
        target = args.output.resolve()
        if target.exists() and any(target.samefile(path) for path in (source_path, draft_path)):
            raise ValueError("output path would overwrite an input file")
        write_json(target, build(read_json(source_path), read_json(draft_path), audit_quantities=args.audit_quantities))
    except (ValueError, OSError, RecursionError) as error:
        print(f"build_nanopubs.py: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
