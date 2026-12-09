"""Verify the finished deck, rendered preview, original anchors and case delivery."""
import argparse
import hashlib
import json
import re
import subprocess
import tempfile
import unicodedata
from pathlib import Path

from pptx import Presentation

from ppt_evidence import verify_evidence
from ppt_kit import check_plan


def normalized(text):
    text = re.sub(r"(?<=\w)-\s*\n\s*(?=[a-z])", "", text)
    return " ".join(unicodedata.normalize("NFKC", text).split()).casefold()


def slide_text(slide):
    for shape in slide.shapes:
        if shape.has_text_frame:
            yield shape.text
        if shape.has_table:
            for row in shape.table.rows:
                for cell in row.cells:
                    yield cell.text


def strings(value):
    if isinstance(value, str):
        return [value] if value.strip() else []
    return [str(item) for item in (value or []) if str(item).strip()]


def fingerprint(path):
    if not path.is_file():
        return None
    return {"path": str(path), "bytes": path.stat().st_size,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def compare_rendered_text(text, n, expected):
    visible = normalized(text)
    if not visible or "\ufffd" in visible:
        yield {"check": "rendered_text_unreadable", "page": n}
    for value in expected:
        if normalized(value) not in visible:
            yield {"check": "planned_text_not_rendered", "page": n, "text": value}


def preview_with_poppler(path, expected):
    result = subprocess.run(
        ["pdftotext", "-layout", "-enc", "UTF-8", str(path), "-"],
        capture_output=True, check=True, timeout=30,
    )
    pages = result.stdout.decode("utf-8").split("\f")
    if pages and not pages[-1].strip():
        pages.pop()
    issues = []
    if len(pages) != len(expected):
        issues.append({"check": "rendered_page_count", "expected": len(expected), "found": len(pages)})
    for n, text in enumerate(pages, 1):
        issues.extend(compare_rendered_text(text, n, expected[n - 1] if n <= len(expected) else []))
    return issues


def verify_preview(path, expected):
    issues = []
    try:
        import fitz
        with fitz.open(path) as doc:
            if len(doc) != len(expected):
                issues.append({"check": "rendered_page_count", "expected": len(expected), "found": len(doc)})
            for n, page in enumerate(doc, 1):
                issues.extend(compare_rendered_text(
                    page.get_text("text"), n, expected[n - 1] if n <= len(expected) else []))
                bounds = fitz.Rect(page.rect)
                bounds.x0 -= 1
                bounds.y0 -= 1
                bounds.x1 += 1
                bounds.y1 += 1
                if any(fitz.Rect(*b[:4]) not in bounds for b in page.get_text("blocks")
                       if len(b) >= 7 and b[6] == 0):
                    issues.append({"check": "rendered_text_outside_page", "page": n})
    except ImportError:
        try:
            return preview_with_poppler(path, expected)
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            issues.append({"check": "cannot_verify_preview", "detail": str(error)})
    except (OSError, RuntimeError, ValueError) as error:
        issues.append({"check": "cannot_verify_preview", "detail": str(error)})
    return issues


def protected_pictures(presentation, figures):
    problems = []
    for item in figures:
        page, shape_id = item.get("slide"), item.get("shape_id")
        if type(page) is not int or not 1 <= page <= len(presentation.slides):
            problems.append({"check": "figure_page_invalid", "page": page})
            continue
        shapes = [shape for shape in presentation.slides[page - 1].shapes
                  if shape.shape_id == shape_id]
        if len(shapes) != 1 or not hasattr(shapes[0], "image"):
            problems.append({"check": "figure_shape_missing", "page": page, "shape_id": shape_id})
            continue
        if hashlib.sha256(shapes[0].image.blob).hexdigest() != item.get("asset_sha256"):
            problems.append({"check": "figure_asset_differs", "page": page, "shape_id": shape_id})
    return problems


def evaluate(case, plan, evidence, deck_path, preview, source_root, supplied, figures=None):
    issues = []
    case_id = case.get("case_id")
    if not case_id:
        issues.append({"check": "missing_case_id"})
    plan_check = check_plan(plan)
    if not plan_check["ok"]:
        issues.append({"check": "plan_failed", "detail": plan_check["problems"]})
    pages = plan.get("pages", [])
    expected = []
    for item in pages:
        expected.append(strings(item.get("title")) + strings(item.get("subtitle")) + strings(item.get("bullets")))
    try:
        deck = Presentation(deck_path)
        if len(deck.slides) != len(pages):
            issues.append({"check": "actual_slides_differ_from_plan", "expected": len(pages), "found": len(deck.slides)})
        for i, slide in enumerate(deck.slides, 1):
            if i > len(pages):
                break
            onslide = normalized(" ".join(slide_text(slide)))
            for value in expected[i - 1]:
                if normalized(value) not in onslide:
                    issues.append({"check": "planned_text_missing_from_pptx", "page": i, "text": value})
            notes_frame = slide.notes_slide.notes_text_frame if slide.has_notes_slide else None
            actual_notes = normalized(notes_frame.text) if notes_frame is not None else ""
            for value in strings(pages[i - 1].get("notes")):
                if normalized(value) not in actual_notes:
                    issues.append({"check": "planned_notes_missing", "page": i})
                    break
        evidence_check = verify_evidence(evidence, deck_path, source_root)
        if not evidence_check["ok"]:
            issues.append({"check": "source_evidence_failed", "detail": evidence_check["problems"]})
        issues.extend(protected_pictures(deck, figures or []))
    except (OSError, ValueError, RuntimeError) as error:
        issues.append({"check": "cannot_verify_editable_deck", "detail": str(error)})
    issues.extend(verify_preview(preview, expected))
    contract = case.get("output_contract")
    if not isinstance(contract, dict):
        issues.append({"check": "invalid_output_contract"})
        contract = {}
    result = {name: supplied.get(name) for name in contract}
    for key in ("sources", "uncertainty", "change_record"):
        if key in supplied:
            result[key] = supplied[key]
    # Supplemental sources are traceable locations already named in the evidence map.
    if "sources" not in contract and "sources" not in supplied:
        result["sources"] = [
            {key: value for key, value in claim["source"].items() if key in {"file", "page", "locator"}}
            for row in evidence.get("pages", []) if isinstance(row, dict)
            for claim in row.get("claims", []) if isinstance(claim, dict) and isinstance(claim.get("source"), dict)
        ]
    if "uncertainty" not in contract and "uncertainty" not in supplied:
        result["uncertainty"] = []
    if "change_record" not in contract and "change_record" not in supplied:
        result["change_record"] = [
            {"action": "verified planned text, notes, preview and source anchors"}
        ]
    unresolved = []
    for name, value in result.items():
        if name in {"case_id", "status"}:
            continue
        if value is None or isinstance(value, str) and not value.strip():
            unresolved.append(name)
    if unresolved:
        issues.append({"check": "unresolved_contract_fields", "fields": unresolved})
    result["case_id"] = case_id
    result["status"] = "partial" if issues else "ok"
    result["case_status"] = "incomplete" if issues else "complete"
    result["verification"] = {
        "ok": not issues,
        "issues": issues,
        "editable_deck": fingerprint(deck_path),
        "inspected_render": fingerprint(preview),
    }
    return result


def load(path):
    with path.open(encoding="utf-8") as stream:
        return json.load(stream)


def write_atomic(path, result):
    path.parent.mkdir(parents=True, exist_ok=True)
    part = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         suffix=".tmp", delete=False) as stream:
            part = Path(stream.name)
            json.dump(result, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        part.replace(path)
    finally:
        if part is not None:
            part.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("case", "plan", "evidence", "deck", "preview", "output"):
        parser.add_argument("--" + option, required=True, type=Path)
    parser.add_argument("--source-root", type=Path, default=Path("/input"))
    parser.add_argument("--contract-values", required=True, type=Path)
    parser.add_argument("--figures", type=Path)
    args = parser.parse_args()
    try:
        result = evaluate(load(args.case), load(args.plan), load(args.evidence),
                          args.deck, args.preview, args.source_root,
                          load(args.contract_values), load(args.figures) if args.figures else None)
        write_atomic(args.output, result)
    except (OSError, ValueError, TypeError) as error:
        parser.exit(2, f"Delivery input error: {error}\n")
    print(json.dumps({"case_id": result["case_id"], "status": result["status"],
                      "issues": result["verification"]["issues"]}, ensure_ascii=False))
    return 0 if result["verification"]["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())