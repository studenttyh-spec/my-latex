#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""run_case.py - one-command delivery wrapper for the paper-to-deck skill.

Runs the documented loop in one place: build the editable deck from the case
plan with :func:`ppt_kit.build`, render it to PDF with a trusted explicit argv
or a locally installed headless LibreOffice (own temp profile, 90 s, no shell),
publish deck + PDF + evidence into the output directory, then audit the whole
delivery with :func:`audit_delivery.evaluate` - which reuses the existing plan
preflight, editable-slide, native-notes, rendered-preview and source-evidence
checks (positive containment and negative missing-literal findings) - and write
``result.json`` atomically.

It never invents scientific content, never edits an input, and never writes a
stub preview.  If the renderer is unavailable, the plan cannot be built, or the
delivery cannot be verified, the useable deck and evidence are still published
and an honest ``partial`` result is written instead.

Example::

    python3 scripts/run_case.py --case case.json --template template.potx \
      --plan plan.json --evidence evidence_map.json --source-root /input \
      --output out --contract-values values.json \
      --artifact-field editable_file=deck --artifact-field revision_pdf=pdf \
      --artifact-field evidence_map=evidence
"""
import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import ppt_kit
from audit_delivery import (evaluate, fingerprint, inside_output, parse_artifact_fields,
                            plain_filename, write_atomic)

RENDER_TIMEOUT = 90
DEFAULT_NAMES = {"deck": "deck.pptx", "pdf": "deck.pdf", "evidence": "evidence.json"}


def load(path):
    with open(path, encoding="utf-8") as stream:
        return json.load(stream)


def resolve_names(args, roles, contract, supplied):
    """Pick each published filename: explicit flag, contract literal, else safe default."""
    names = dict(DEFAULT_NAMES)
    explicit = {"deck": args.deck_name, "pdf": args.pdf_name,
                "evidence": args.evidence_name}
    for role, override in explicit.items():
        if override:
            names[role] = override
            continue
        for field, mapped in roles.items():
            if mapped == role:
                value = contract.get(field)
                if not plain_filename(value):
                    value = supplied.get(field)
                if plain_filename(value):
                    names[role] = value.strip()
                    break
    paths = set()
    for role, name in names.items():
        expected_extension = Path(DEFAULT_NAMES[role]).suffix
        if (not plain_filename(name) or ":" in name or name.casefold() == "result.json"
                or Path(name).suffix.casefold() != expected_extension
                or inside_output(name, args.output) is None
                or name.casefold() in paths):
            raise ValueError("Invalid or conflicting %s output name: %s" % (role, name))
        paths.add(name.casefold())
    return names


def _tail(data, limit=300):
    text = data.decode("utf-8", "replace") if isinstance(data, bytes) else str(data or "")
    return text.strip()[-limit:]


def _confirm_pdf(path):
    """A genuine, non-empty PDF produced by the renderer (checked before publish).

    The signature is checked here so a failed render is never published; the
    rendered page text is then inspected by the existing
    :func:`audit_delivery.verify_preview` helper inside :func:`evaluate`.
    """
    path = Path(path)
    if not path.is_file() or path.stat().st_size == 0:
        return False, "no PDF was produced"
    with open(path, "rb") as handle:
        header = handle.read(5)
    if not header.startswith(b"%PDF"):
        return False, "rendered file is not a genuine PDF (bad signature)"
    return True, None


def render_pdf(renderer, deck_path, pdf_path):
    """Render via a trusted explicit argv or LibreOffice; return ``(ok, detail)``.

    Placeholders ``{pptx}`` and ``{pdf}`` are substituted with the real paths.
    Uses a private temporary LibreOffice profile and never invokes a shell.
    """
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    if renderer:
        try:
            argv = json.loads(renderer)
        except json.JSONDecodeError as error:
            return False, "renderer argv is not JSON: %s" % error
        if not isinstance(argv, list) or not argv:
            return False, "renderer argv must be a non-empty JSON array"
        argv = [str(part).replace("{pptx}", str(deck_path)).replace("{pdf}", str(pdf_path))
                for part in argv]
        try:
            done = subprocess.run(argv, timeout=RENDER_TIMEOUT, shell=False,
                                  capture_output=True)
        except (OSError, subprocess.SubprocessError) as error:
            return False, "renderer failed: %s" % error
        if done.returncode != 0:
            return False, "renderer exited %d: %s" % (done.returncode, _tail(done.stderr))
        return _confirm_pdf(pdf_path)

    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        return False, "no --renderer given and LibreOffice (soffice) is not installed"
    with tempfile.TemporaryDirectory() as work:
        work = Path(work)
        command = [soffice, "--headless", "--norestore",
                   "-env:UserInstallation=" + (work / "profile").as_uri(),
                   "--convert-to", "pdf", "--outdir", str(work), str(deck_path)]
        try:
            done = subprocess.run(command, timeout=RENDER_TIMEOUT, shell=False,
                                  capture_output=True)
        except (OSError, subprocess.SubprocessError) as error:
            return False, "LibreOffice failed: %s" % error
        produced = work / (deck_path.stem + ".pdf")
        if not produced.is_file():
            return False, "LibreOffice produced no PDF: %s" % _tail(done.stderr)
        shutil.move(str(produced), str(pdf_path))
    return _confirm_pdf(pdf_path)


def partial_result(case, issues, deck=None, preview=None, evidence=None, detail=None):
    """An honest incomplete result; keeps fingerprints of whatever was published."""
    verification = {
        "ok": False,
        "issues": issues,
        "editable_deck": fingerprint(Path(deck)) if deck else None,
        "inspected_render": fingerprint(Path(preview)) if preview else None,
    }
    if evidence:
        verification["evidence"] = fingerprint(Path(evidence))
    if detail:
        verification["detail"] = detail
    return {"case_id": case.get("case_id"), "status": "partial",
            "case_status": "incomplete", "verification": verification}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--case", required=True, type=Path)
    parser.add_argument("--template", required=True, type=Path)
    parser.add_argument("--plan", required=True, type=Path)
    parser.add_argument("--evidence", required=True, type=Path)
    parser.add_argument("--source-root", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--renderer", help="trusted JSON argv using {pptx}/{pdf} placeholders")
    parser.add_argument("--artifact-field", action="append", default=[],
                        metavar="FIELD=ROLE", help="map an output key to deck/pdf/evidence/file")
    parser.add_argument("--contract-values", required=True, type=Path)
    parser.add_argument("--figures", type=Path)
    parser.add_argument("--deck-name")
    parser.add_argument("--pdf-name")
    parser.add_argument("--evidence-name")
    args = parser.parse_args(argv)

    args.output.mkdir(parents=True, exist_ok=True)
    result_path = args.output / "result.json"
    try:
        roles = parse_artifact_fields(args.artifact_field)
    except ValueError as error:
        parser.exit(2, "Delivery config error: %s\n" % error)

    try:
        case = load(args.case)
        plan = load(args.plan)
        evidence = load(args.evidence)
        supplied = load(args.contract_values)
        figures = load(args.figures) if args.figures else None
    except (OSError, ValueError, TypeError) as error:
        parser.exit(2, "Delivery input error: %s\n" % error)

    if any(not isinstance(item, dict) for item in (case, plan, evidence, supplied)):
        parser.exit(2, "Case, plan, evidence and contract values must be objects.\n")
    contract = case.get("output_contract", {})
    if not isinstance(contract, dict):
        parser.exit(2, "output_contract must be an object.\n")
    try:
        names = resolve_names(args, roles, contract, supplied)
    except ValueError as error:
        parser.exit(2, "%s\n" % error)
    evidence_out = args.output / names["evidence"]
    deck_out = args.output / names["deck"]
    pdf_out = args.output / names["pdf"]

    def finish(result):
        for field in contract:
            role = roles.get(field)
            path = result["verification"].get({
                "deck": "editable_deck", "pdf": "inspected_render",
                "evidence": "evidence",
            }.get(role, ""))
            value = names[role] if path else None
            result.setdefault(field, value)
        write_atomic(result_path, result)
        print(json.dumps({"case_id": result["case_id"], "status": result["status"],
                          "issues": result["verification"]["issues"]}, ensure_ascii=False))
        return 0 if result["verification"]["ok"] else 1

    mismatched = [label for label, record in (("plan", plan), ("evidence", evidence))
                  if record.get("case_id") is not None and record["case_id"] != case.get("case_id")]
    if mismatched:
        return finish(partial_result(
            case, [{"check": "case_id_mismatch", "input": label} for label in mismatched]
        ))

    # Preserve the useable evidence immediately; the input itself is untouched.
    if args.evidence.resolve() != evidence_out.resolve():
        shutil.copyfile(args.evidence, evidence_out)

    # Build the editable deck (plan preflight runs inside build).
    try:
        ppt_kit.build(str(args.template), plan, str(deck_out),
                      spec_dir=str(args.plan.parent))
        build_error = None
    except (ppt_kit.SpecError, OSError, ValueError, TypeError) as error:
        build_error = str(error)

    if build_error:
        return finish(partial_result(
            case, [{"check": "deck_build_failed", "detail": build_error}],
            evidence=evidence_out, detail=build_error))

    with tempfile.TemporaryDirectory(prefix="paper-render-") as scratch:
        rendered = Path(scratch) / pdf_out.name
        ok, detail = render_pdf(args.renderer, deck_out, rendered)
        if ok:
            shutil.copyfile(rendered, pdf_out)
    if not ok:
        return finish(partial_result(
            case, [{"check": "renderer_unavailable", "detail": detail}],
            deck=deck_out, evidence=evidence_out, detail=detail))

    # Point mapped artifact fields at the published files so the audit resolves them.
    for field, role in roles.items():
        if role in names:
            supplied[field] = names[role]

    try:
        result = evaluate(case, plan, evidence, deck_out, pdf_out, args.source_root,
                          supplied, evidence_path=evidence_out, output_dir=args.output,
                          artifact_roles=roles, figures=figures)
    except (OSError, ValueError, TypeError) as error:
        return finish(partial_result(
            case, [{"check": "delivery_unverifiable", "detail": str(error)}],
            deck=deck_out, preview=pdf_out, evidence=evidence_out, detail=str(error)))
    return finish(result)


if __name__ == "__main__":
    sys.exit(main())
