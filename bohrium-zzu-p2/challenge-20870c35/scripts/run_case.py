#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Verified delivery entry point for one report-organization case.

This is a thin, honest wrapper around ``ppt_kit.build`` and
``ppt_kit.check_organization``.  It does not write slide content and it never
derives executable commands from case data.  The only executable command it
runs is the trusted ``--renderer`` argv supplied on the command line, or a
locally discovered headless LibreOffice.

It reads the case's fixed audience / duration_min / slide_count (when
declared), reconciles plan <-> evidence before AND after the build, verifies
each ``source_ref`` quote against a root-contained real source file, copies the
plan/evidence, renders a fresh PDF and writes ``result.json``.

Legacy ``ppt_kit.py`` commands are untouched.
"""

import argparse
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import ppt_kit  # noqa: E402

ROLES = ("deck", "pdf", "plan", "evidence", "file")
SUFFIXES = {"deck": {".pptx"}, "pdf": {".pdf"}, "plan": {".json"},
            "evidence": {".json"}, "file": {".json"}}
RESULT_FIELDS = {"case_id", "status", "artifacts", "output_contract", "fixed",
                 "issues", "sources", "uncertainty", "change_record",
                 "contract_values", "verification"}
DEFAULTS = {
    "deck": "deck.pptx",
    "pdf": "deck.pdf",
    "plan": "org_plan.json",
    "evidence": "evidence_map.json",
}
TEXT_EXTS = {".txt", ".md", ".markdown", ".text", ".rst"}
PDF_EXTS = {".pdf"}


# --------------------------------------------------------------------------- #
# small JSON / scalar helpers
# --------------------------------------------------------------------------- #
def _load_json(path):
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def _norm(value):
    if not isinstance(value, str):
        return ""
    return " ".join(unicodedata.normalize("NFC", value).split())


def _finite(value):
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return number


def _positive_int(value):
    if value is None or value == "" or isinstance(value, bool):
        return None
    if isinstance(value, float) and not value.is_integer():
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _safe_filename(value):
    """Accept only a plain, safe basename; reject paths/traversal/drives."""
    if not isinstance(value, str) or value != value.strip() or not value:
        return None
    if value in (".", "..") or "\x00" in value:
        return None
    if re.search(r'[<>:"/\\|?*\x00-\x1f]', value) or value.endswith("."):
        return None
    if os.path.splitdrive(value)[0] or re.match(r"^[A-Za-z]:", value):
        return None
    return value


def _case_value(case, key):
    """Read a fixed case value from the usual top level or a shallow group."""
    if isinstance(case, dict) and key in case:
        return case[key]
    for group in ("case", "fixed", "constraints", "brief"):
        nested = case.get(group) if isinstance(case, dict) else None
        if isinstance(nested, dict) and key in nested:
            return nested[key]
    return None


def _contract(case):
    value = _case_value(case, "output_contract")
    return value if isinstance(value, dict) else {}


def _plan_contract_values(plan):
    value = plan.get("contract_values") if isinstance(plan, dict) else None
    return value if isinstance(value, dict) else {}


def _add_issue(issues, code, **detail):
    row = {"code": code}
    row.update(detail)
    issues.append(row)


def _extend(issues, problems, phase):
    for problem in problems or []:
        row = {"phase": phase}
        if isinstance(problem, dict):
            row.update(problem)
        else:
            row["detail"] = str(problem)
        issues.append(row)


# --------------------------------------------------------------------------- #
# fixed case checks + plan/evidence reconciliation
# --------------------------------------------------------------------------- #
def _fixed_checks(case, plan):
    """Compare the plan's declared target with the case's fixed values."""
    plan = plan if isinstance(plan, dict) else {}
    issues = []
    audience = _case_value(case, "audience")
    if audience not in (None, ""):
        if not _norm(audience) or _norm(plan.get("audience")) != _norm(audience):
            _add_issue(
                issues, "audience_mismatch",
                expected=audience, actual=plan.get("audience"),
                hint="copy the case's fixed audience verbatim into the plan",
            )

    duration = _case_value(case, "duration_min")
    if duration not in (None, ""):
        expected = _finite(duration)
        actual = _finite(plan.get("duration_min"))
        if expected is None or expected <= 0:
            _add_issue(issues, "invalid_case_duration", duration_min=duration)
        elif actual is None or abs(actual - expected) > 1e-9:
            _add_issue(
                issues, "duration_mismatch",
                expected=duration, actual=plan.get("duration_min"),
                hint="copy the case's fixed duration_min; do not loosen it",
            )

        for page in plan.get("pages", []):
            seconds = _finite(page.get("seconds"))
            if seconds is None or seconds <= 0:
                _add_issue(issues, "missing_page_timing", page=page.get("page"))

    slide_count = _positive_int(_case_value(case, "slide_count"))
    raw_count = _case_value(case, "slide_count")
    if raw_count not in (None, "") and slide_count is None:
        _add_issue(issues, "invalid_case_slide_count", slide_count=raw_count)
    if slide_count is not None:
        declared = _positive_int(plan.get("slide_count"))
        if plan.get("slide_count") not in (None, "") and declared != slide_count:
            _add_issue(
                issues, "slide_count_mismatch",
                expected=slide_count, actual=plan.get("slide_count"),
                hint="the plan's declared slide_count must equal the case",
            )
    return issues, slide_count


def _unique_plan_pages(plan):
    seen = set()
    for entry in (plan.get("pages") or []) if isinstance(plan, dict) else []:
        if not isinstance(entry, dict):
            continue
        number = _positive_int(entry.get("page"))
        if number is not None:
            seen.add(number)
    return len(seen)


# --------------------------------------------------------------------------- #
# source_ref verification (literal quote in a real, root-contained file)
# --------------------------------------------------------------------------- #
def _contained_path(root, relative):
    if not isinstance(relative, str) or not relative.strip():
        return None, "missing_source_file"
    if os.path.isabs(relative) or re.match(r"^[A-Za-z]:", relative):
        return None, "unsafe_source_path"
    candidate = os.path.realpath(os.path.join(root, relative))
    root_real = os.path.realpath(root)
    try:
        if os.path.commonpath([root_real, candidate]) != root_real:
            return None, "unsafe_source_path"
    except ValueError:
        return None, "unsafe_source_path"
    if not os.path.isfile(candidate):
        return None, "source_file_missing"
    return candidate, None


def _pdf_text(path, page_number):
    try:
        import fitz  # PyMuPDF
    except ImportError:
        try:
            import pymupdf as fitz  # newer package name
        except ImportError:
            return None, "pdf_reader_unavailable"
    try:
        with fitz.open(path) as doc:
            if page_number < 1 or page_number > doc.page_count:
                return None, "source_page_out_of_range"
            return doc.load_page(page_number - 1).get_text(), None
    except Exception as exc:  # noqa: BLE001 - report honestly
        return None, "pdf_read_failed: %s" % exc


def _verify_ref(ref, root):
    """Return (status, detail). Status: verified / partial / mismatch / unsafe."""
    if not isinstance(ref, dict):
        return "partial", {"reason": "invalid_source_ref"}
    relative = ref.get("file")
    quote = ref.get("quote")
    if not isinstance(quote, str) or not _norm(quote):
        return "partial", {"reason": "missing_source_quote"}
    if not _norm(ref.get("locator")):
        return "partial", {"reason": "missing_source_locator"}
    path, problem = _contained_path(root, relative)
    if problem == "unsafe_source_path":
        return "unsafe", {"reason": problem, "file": relative}
    if problem:
        return "partial", {"reason": problem, "file": relative}

    ext = os.path.splitext(path)[1].lower()
    if ext in PDF_EXTS:
        page_number = _positive_int(ref.get("page"))
        if page_number is None:
            return "partial", {"reason": "invalid_source_page", "file": relative}
        text, problem = _pdf_text(path, page_number)
        if problem:
            detail = {"reason": problem, "file": relative,
                      "page": ref.get("page")}
            return "partial", detail
    elif ext in TEXT_EXTS:
        try:
            with open(path, "r", encoding="utf-8") as handle:
                text = handle.read()
        except UnicodeDecodeError as exc:
            return "partial", {"reason": "not_utf8_text: %s" % exc,
                               "file": relative}
        except OSError as exc:
            return "partial", {"reason": "source_read_failed: %s" % exc,
                               "file": relative}
    else:
        return "partial", {"reason": "unsupported_source_type",
                           "file": relative}

    if _norm(quote) in _norm(text):
        return "verified", {"file": relative,
                            "page": ref.get("page"),
                            "locator": ref.get("locator")}
    return "mismatch", {"reason": "quote_not_found", "file": relative,
                        "page": ref.get("page"),
                        "locator": ref.get("locator")}


def _verify_sources(evidence, source_root):
    """Verify every verifiable source_ref; keep legacy source strings."""
    entries = []
    fatal = []
    partial = 0
    legacy = 0
    root = os.path.realpath(source_root)
    rows = evidence.get("pages") if isinstance(evidence, dict) else []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        entry = {"page": row.get("page"), "claim": row.get("claim")}
        source = row.get("source")
        if isinstance(source, str) and source.strip():
            entry["source"] = source
        ref = row.get("source_ref")
        if isinstance(ref, dict):
            entry["source_ref"] = ref
            status, detail = _verify_ref(ref, root)
            entry.update(detail)
            entry["status"] = status
            if status == "verified":
                pass
            elif status == "partial":
                partial += 1
            else:  # mismatch / unsafe: a wrong/unsafe citation is fatal
                fatal.append({
                    "code": "source_%s" % detail.get("reason", status),
                    "phase": "evidence",
                    "page": row.get("page"),
                    "claim": row.get("claim"),
                    "source": source,
                    "source_ref": ref,
                })
        elif isinstance(source, str) and source.strip():
            entry["status"] = "legacy"
            legacy += 1
        else:
            entry["status"] = "missing"
        entries.append(entry)
    return entries, fatal, partial, legacy


# --------------------------------------------------------------------------- #
# artifact / contract mapping
# --------------------------------------------------------------------------- #
def _parse_mappings(values):
    issues, mappings = [], {}
    for raw in values or []:
        if "=" not in raw:
            _add_issue(issues, "invalid_artifact_field", value=raw,
                       hint="use FIELD=deck|pdf|plan|evidence|file")
            continue
        field, role = raw.split("=", 1)
        field, role = field.strip(), role.strip().lower()
        if not field or role not in ROLES:
            _add_issue(issues, "invalid_artifact_field", value=raw,
                       hint="use FIELD=deck|pdf|plan|evidence|file")
            continue
        if field in mappings:
            _add_issue(issues, "duplicate_artifact_field", field=field)
            continue
        mappings[field] = role
    return issues, mappings


def _resolve_contract(case, plan, mappings, output_dir):
    """Build the field -> value map and the target filenames to produce."""
    issues = []
    contract = _contract(case)
    custom = _plan_contract_values(plan)
    resolved = {}
    targets = {}
    used = {}

    # If the caller did not spell out a contract key that is itself a role
    # name, treat it as that role.  This is only a naming convenience; nothing
    # is inferred from case *content*.
    effective = dict(mappings)
    mapped_roles = set(effective.values())
    for field in contract:
        if field in effective or field not in ROLES:
            continue
        if field not in mapped_roles:
            effective[field] = field

    def claim_name(field, role):
        declared = contract.get(field)
        if isinstance(declared, dict):
            declared = declared.get("filename") or declared.get("path")
        name = custom.get(field)
        if name is None and isinstance(declared, str):
            # A contract entry can be a filename or a field description.
            if os.path.splitext(declared)[1].lower() in SUFFIXES[role]:
                name = declared
        if name is None:
            name = DEFAULTS.get(role, "slide_spec.json")
        if not _safe_filename(name) or os.path.splitext(name)[1].lower() not in SUFFIXES[role]:
            _add_issue(issues, "invalid_contract_filename", field=field, value=name, role=role)
            return None
        key = name.casefold()
        if key in used or key == "result.json":
            _add_issue(issues, "contract_filename_collision", field=field, filename=name)
            return None
        used[key] = field or role
        return name

    for field, role in effective.items():
        if field in RESULT_FIELDS or role in targets:
            _add_issue(issues, "conflicting_artifact_field", field=field, role=role)
            continue
        name = claim_name(field, role)
        if name is not None:
            resolved[field] = name
            targets[role] = {"field": field, "filename": name,
                             "path": os.path.join(output_dir, name)}

    for role in DEFAULTS:
        if role not in targets:
            name = claim_name(None, role)
            if name is not None:
                targets[role] = {"field": None, "filename": name,
                                 "path": os.path.join(output_dir, name)}

    for field in contract:
        if field in effective or field in RESULT_FIELDS:
            continue
        if field in custom:
            resolved[field] = custom[field]
        else:
            resolved[field] = None
            _add_issue(issues, "unmapped_contract_field", field=field,
                       hint="set an artifact mapping or plan.contract_values")
    return issues, resolved, targets


# --------------------------------------------------------------------------- #
# PDF rendering + page count
# --------------------------------------------------------------------------- #
def _parse_renderer(raw):
    if raw is None:
        return None, []
    try:
        argv = json.loads(raw)
    except ValueError as exc:
        return None, [{"code": "invalid_renderer", "detail": str(exc)}]
    if not isinstance(argv, list) or not argv \
            or not all(isinstance(arg, str) and arg for arg in argv):
        return None, [{"code": "invalid_renderer",
                       "hint": "expected a JSON array of nonempty argv strings"}]
    joined = " ".join(argv)
    if "{pptx}" not in joined or "{pdf}" not in joined:
        return None, [{"code": "invalid_renderer",
                       "hint": "argv must contain both {pptx} and {pdf}"}]
    return argv, []


def _check_preview(path, plan, expected_pages):
    try:
        import pymupdf
    except ImportError:
        return {}, [{"code": "pdf_reader_unavailable", "hint": "install PyMuPDF"}]
    try:
        with pymupdf.open(path) as document:
            if not document.is_pdf or document.is_repaired:
                return {}, [{"code": "invalid_preview"}]
            count = document.page_count
            measured = {"pages": count, "claims_checked": 0}
            if count != expected_pages:
                return measured, [{"code": "pdf_page_count_mismatch",
                                   "expected": expected_pages, "actual": count}]
            issues = []
            for row in plan["pages"]:
                page = int(row["page"])
                expected = _norm(row.get("visible_claim")) or _norm(row.get("claim"))
                text = _norm(document[page - 1].get_text())
                if expected and expected in text:
                    measured["claims_checked"] += 1
                else:
                    issues.append({"code": "missing_rendered_claim", "page": page,
                                   "claim": expected})
            return measured, issues
    except (OSError, RuntimeError, ValueError) as exc:
        return {}, [{"code": "invalid_preview", "detail": str(exc)}]


def _fresh_pdf(path):
    if not os.path.isfile(path) or os.path.getsize(path) == 0:
        return False, "missing_preview"
    try:
        with open(path, "rb") as handle:
            if not handle.read(5).startswith(b"%PDF-"):
                return False, "not_a_pdf"
    except OSError as exc:
        return False, "preview_read_failed: %s" % exc
    return True, None


def _render_pdf(deck_path, pdf_path, renderer):
    issues = []
    try:
        if os.path.exists(pdf_path):
            os.remove(pdf_path)
    except OSError as exc:
        return [{"code": "preview_cleanup_failed", "detail": str(exc)}]

    if renderer:
        argv = [arg.replace("{pptx}", deck_path).replace("{pdf}", pdf_path)
                for arg in renderer]
        try:
            proc = subprocess.run(
                argv, capture_output=True, encoding="utf-8", errors="replace", timeout=120,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return [{"code": "renderer_failed", "detail": str(exc)}]
        if proc.returncode != 0:
            tail = (proc.stderr or proc.stdout or "").strip()[-800:]
            return [{"code": "renderer_failed", "returncode": proc.returncode,
                     "detail": tail}]
    else:
        exe = shutil.which("soffice") or shutil.which("libreoffice")
        if not exe:
            return [{"code": "renderer_unavailable",
                     "hint": "supply --renderer or install headless LibreOffice"}]
        render_dir = tempfile.mkdtemp(prefix="run_case_render_")
        profile_dir = tempfile.mkdtemp(prefix="run_case_profile_")
        try:
            profile_uri = Path(profile_dir).resolve().as_uri()
            cmd = [exe, "-env:UserInstallation=" + profile_uri,
                   "--headless", "--norestore", "--convert-to", "pdf",
                   "--outdir", render_dir, deck_path]
            proc = subprocess.run(cmd, capture_output=True, encoding="utf-8",
                                  errors="replace", timeout=120)
            if proc.returncode != 0:
                tail = (proc.stderr or proc.stdout or "").strip()[-800:]
                return [{"code": "renderer_failed",
                         "returncode": proc.returncode, "detail": tail}]
            produced = [os.path.join(render_dir, name)
                        for name in os.listdir(render_dir)
                        if name.lower().endswith(".pdf")]
            if not produced:
                return [{"code": "missing_preview",
                         "hint": "LibreOffice did not write a PDF"}]
            shutil.move(produced[0], pdf_path)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return [{"code": "renderer_failed", "detail": str(exc)}]
        finally:
            shutil.rmtree(render_dir, ignore_errors=True)
            shutil.rmtree(profile_dir, ignore_errors=True)

    ok, problem = _fresh_pdf(pdf_path)
    if not ok:
        issues.append({"code": problem, "path": pdf_path})
    return issues


# --------------------------------------------------------------------------- #
# main workflow
# --------------------------------------------------------------------------- #
def run(args):
    output = Path(args.output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    case, plan, evidence, spec = (_load_json(path) for path in
                                  (args.case, args.plan, args.evidence, args.spec))
    if not all(isinstance(document, dict) for document in (case, plan, evidence, spec)):
        raise ValueError("case, plan, evidence and spec must be JSON objects")
    if not all(isinstance(rows, list) and all(isinstance(row, dict) for row in rows)
               for rows in (plan.get("pages"), evidence.get("pages"), spec.get("pages"))):
        raise ValueError("plan, evidence and spec each need a pages array of objects")

    issues = list(args._renderer_errors)
    changes = []
    uncertainty = []
    verification = {}
    published = {}
    case_id = _case_value(case, "case_id") or case.get("id")
    if not case_id:
        _add_issue(issues, "missing_case_id")
    for label, data in (("plan", plan), ("evidence", evidence), ("spec", spec)):
        if data.get("case_id") is not None and data["case_id"] != case_id:
            _add_issue(issues, "case_id_mismatch", artifact=label, actual=data["case_id"])

    fixed_issues, exact_slides = _fixed_checks(case, plan)
    issues.extend(fixed_issues)
    expected_pages = exact_slides or _unique_plan_pages(plan)
    if not expected_pages:
        _add_issue(issues, "missing_expected_pages")
    before = ppt_kit.check_organization(plan, evidence, exact_slides=exact_slides)
    _extend(issues, before["problems"], "plan")
    verification["organization"] = before["summary"]
    sources, source_errors, partial, legacy = _verify_sources(evidence, args.source_root)
    issues.extend(source_errors)
    if partial or legacy:
        uncertainty.append("Unverified source references are identified in sources.")

    flag_issues, artifact_fields = _parse_mappings(args.artifact_fields)
    issues.extend(flag_issues)
    mapping_issues, mapping, targets = _resolve_contract(
        case, plan, artifact_fields, output)
    issues.extend(mapping_issues)

    def finish(status):
        result = dict(mapping)
        for role, target in targets.items():
            if target["field"] is not None:
                result[target["field"]] = published.get(role)
        for field in _contract(case):
            result.setdefault(field, None)
        result.update({
            "case_id": case_id, "status": status, "artifacts": published,
            "output_contract": _contract(case),
            "fixed": {key: _case_value(case, key)
                      for key in ("audience", "duration_min", "slide_count")},
            "verification": verification, "issues": issues, "sources": sources,
            "uncertainty": uncertainty + list(ppt_kit.HUMAN_REVIEW),
            "change_record": changes + [{
                "at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                "result": status,
            }],
        })
        _write_result(output, result)
        return result, (1 if status == "failed" else 0)

    copied = {"plan": args.plan, "evidence": args.evidence, "file": args.spec}
    inputs = {Path(path).resolve() for path in
              (args.case, args.template, args.plan, args.evidence, args.spec,
               args.existing_deck) if path}
    if (output / "result.json").resolve() in inputs:
        raise ValueError("result.json would overwrite an input file")
    for role, target in targets.items():
        path = Path(target["path"])
        if path.is_symlink() or (
            path.resolve() in inputs
            and (role not in copied or path.resolve() != Path(copied[role]).resolve())
        ):
            _add_issue(issues, "artifact_conflicts_with_input", artifact=role)
    if issues:
        return finish("failed")

    try:
        for role, source in copied.items():
            if role in targets:
                target = targets[role]
                if Path(source).resolve() != Path(target["path"]).resolve():
                    shutil.copyfile(source, target["path"])
                published[role] = target["filename"]
    except OSError as exc:
        _add_issue(issues, "artifact_copy_failed", detail=str(exc))
        return finish("failed")

    deck_path = targets["deck"]["path"]
    try:
        if args.existing_deck:
            shutil.copyfile(args.existing_deck, deck_path)
            changes.append("retained the editable deck prepared from the starting slides")
        else:
            build_log = ppt_kit.build(
                args.template, spec, deck_path,
                spec_dir=str(Path(args.spec).resolve().parent))
            changes.append("built editable slides and notes using the supplied template")
            for source, page in zip(spec["pages"], build_log["pages"]):
                for key, slot in (("title", "title"), ("subtitle", "subtitle"),
                                  ("bullets", "body"), ("notes", "notes"), ("picture", "picture")):
                    if source.get(key) and slot not in page["filled"]:
                        _add_issue(issues, "unfilled_template_slot", page=page["slide"], field=key)
            _extend(issues, build_log["warnings"], "template")
    except Exception as exc:
        _add_issue(issues, "build_failed", detail=str(exc))
        return finish("partial")
    published["deck"] = targets["deck"]["filename"]

    after = ppt_kit.check_organization(plan, evidence, deck_path=deck_path,
                                       exact_slides=exact_slides)
    verification["editable_slides"] = (after["deck"] or {}).get("slide_count")
    _extend(issues, after["problems"], "editable_slides")
    if issues:
        return finish("partial")

    pdf_path = targets["pdf"]["path"]
    render_issues = _render_pdf(deck_path, pdf_path, args._renderer_argv)
    issues.extend(render_issues)
    if not render_issues:
        measurement, preview_issues = _check_preview(pdf_path, plan, expected_pages)
        verification["preview"] = measurement
        issues.extend(preview_issues)
        if not preview_issues:
            published["pdf"] = targets["pdf"]["filename"]
            changes.append("rendered a fresh PDF and verified every slide claim in page order")
    return finish("partial" if issues or partial or legacy else "ok")


def _write_result(output, result):
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=output,
                                     delete=False) as handle:
        path = Path(handle.name)
        try:
            json.dump(result, handle, ensure_ascii=False, indent=2, allow_nan=False)
        except (ValueError, TypeError):
            handle.close()
            path.unlink(missing_ok=True)
            raise
    path.replace(output / "result.json")


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Build and verify one report-organization case delivery")
    parser.add_argument("--case", required=True)
    parser.add_argument("--template", required=True)
    parser.add_argument("--existing-deck",
                        help="editable PPTX already adapted in place from the required starting deck")
    parser.add_argument("--plan", required=True)
    parser.add_argument("--evidence", required=True)
    parser.add_argument("--spec", required=True)
    parser.add_argument("--source-root", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--renderer", default=None,
                        help="trusted JSON argv list containing {pptx} and {pdf}")
    parser.add_argument("--artifact-field", action="append", default=[],
                        dest="artifact_fields", metavar="FIELD=ROLE",
                        help="repeatable: FIELD=deck|pdf|plan|evidence|file")
    args = parser.parse_args(argv)

    renderer, renderer_issues = _parse_renderer(args.renderer)
    args._renderer_argv = renderer
    args._renderer_errors = renderer_issues
    try:
        _payload, code = run(args)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        sys.stderr.write("run_case failed: %s\n" % exc)
        return 2
    return code


if __name__ == "__main__":
    sys.exit(main())
