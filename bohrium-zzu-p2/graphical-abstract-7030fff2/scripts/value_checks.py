"""Compare selected editable text values with original cells in a case CSV."""
import csv
from pathlib import Path
import re
from xml.etree import ElementTree as ET


FIELDS = ("element_id", "token", "file", "key_column", "key", "value_column", "unit_column")


def _text(value):
    return " ".join(value.split())


def _issue(code, message, ref):
    return {"code": code, "severity": "error", "message": message, "ref": ref}


def _source_row(root, claim):
    path = Path(claim["file"])
    if path.is_absolute() or path.drive:
        raise ValueError("Use a CSV path relative to the case input directory")
    path = (root / path).resolve()
    try:
        path.relative_to(root)
    except ValueError:
        raise ValueError("Source must be a CSV inside the case input directory") from None
    if path.suffix.lower() != ".csv":
        raise ValueError("Source must be a CSV inside the case input directory")
    needed = {claim[key] for key in ("key_column", "value_column", "unit_column")}
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        fields = reader.fieldnames or []
        if not needed <= set(fields) or len(fields) != len(set(fields)):
            raise ValueError("Declared key, value and unit columns must appear exactly once")
        matches = []
        for row in reader:
            if row[claim["key_column"]] == claim["key"]:
                matches.append(row)
                if len(matches) > 1:
                    break
    if len(matches) > 1:
        raise ValueError("Ambiguous source row: expected exactly one match, found 2 or more")
    if not matches:
        raise ValueError("Expected one matching source row, found 0")
    row = matches[0]
    value, unit = row[claim["value_column"]], row[claim["unit_column"]]
    if not value or not unit or not _text(value) or not _text(unit):
        raise ValueError("Source value and unit cells must both contain text")
    return _text(value) + " " + _text(unit)


def check_values(spec, svg, input_dir):
    if "value_checks" not in spec:
        return []
    claims = spec["value_checks"]
    if not isinstance(claims, list) or not claims:
        return [_issue("E_VALUE_CHECK_FIELDS", "Provide a nonempty value_checks array", "value_checks")]
    try:
        document = ET.fromstring(svg)
    except ET.ParseError:
        return [_issue("E_VALUE_CHECK_SVG", "Could not read the editable SVG", "value_checks")]
    labels = {}
    for element in document.iter():
        identifier = element.get("id")
        if identifier:
            labels.setdefault(identifier, []).append(element)
    root = Path(input_dir).resolve()
    errors = []
    for claim in claims:
        if not isinstance(claim, dict) or not all(
            isinstance(claim.get(field), str) and claim[field].strip() for field in FIELDS
        ):
            errors.append(_issue("E_VALUE_CHECK_FIELDS", "Incomplete CSV value check", "value_checks"))
            continue
        ref, token = claim["element_id"], _text(claim["token"])
        try:
            actual = _source_row(root, claim)
        except (OSError, ValueError, csv.Error) as exc:
            errors.append(_issue("E_VALUE_SOURCE", str(exc), ref))
        else:
            if token != actual:
                errors.append(_issue("E_VALUE_SOURCE_MISMATCH", f"Expected source token {actual!r}", ref))
        elements = labels.get(ref, [])
        if len(elements) != 1 or elements[0].tag.rsplit("}", 1)[-1] != "text":
            errors.append(_issue("E_VALUE_EDITABLE_TEXT", "Use a unique editable SVG text ID", ref))
            continue
        displayed = _text(" ".join(elements[0].itertext()))
        if not re.search(r"(?<![\w.,+\-\u2212])" + re.escape(token) + r"(?!\w)", displayed):
            errors.append(_issue("E_VALUE_TEXT_MISMATCH", f"Editable label does not contain {token!r}", ref))
    return errors

