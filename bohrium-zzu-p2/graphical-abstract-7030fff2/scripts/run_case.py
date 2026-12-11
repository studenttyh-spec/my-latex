#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""run_case.py - case.json/task.md -> validated editable SVG + previews + result.json.

Topic: graphical abstract. The agent extracts the problem, approach, key result
and conclusion, plus any real data encoding, from the actual case; this wrapper
performs the reproducible build/validate/render/export/result steps and never
invents a result value or contract key when none is supplied.
"""
import argparse
import glob
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import drawkit  # noqa: E402
from value_checks import check_values  # noqa: E402

TOPIC = "graphical_abstract"


def _load(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _read(path):
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def _issue_notes(rep):
    """Turn validation errors into actionable result.json partial_notes."""
    out = []
    for it in (rep or {}).get("issues", []) or []:
        if it.get("severity") != "error":
            continue
        ref = it.get("ref")
        out.append("validation %s: %s%s" % (it.get("code"), it.get("message"),
                                            " [%s]" % ref if ref else ""))
    return out


def _merge_checks(report, added):
    report.setdefault("issues", []).extend(added)
    report["errors"] = sum(issue["severity"] == "error" for issue in report["issues"])
    report["warnings"] = len(report["issues"]) - report["errors"]
    report["ok"] = not report["errors"]


def _check_source_values(report, spec, svg, input_dir):
    if "value_checks" not in spec:
        return
    issues = check_values(spec, svg, input_dir)
    _merge_checks(report, issues)
    report["value_provenance"] = {
        "checks": spec["value_checks"],
        "ok": not issues,
    }


def discover_spec(input_dir, explicit):
    if explicit:
        return _load(explicit), "explicit --spec"
    case_path = os.path.join(input_dir, "case.json")
    if os.path.isfile(case_path):
        case = _load(case_path)
        for key in ("graph_spec", "diagram_spec", "spec", "diagram", "graph"):
            if isinstance(case.get(key), dict) and case[key].get("nodes"):
                return case[key], "case.json:%s" % key
    for p in sorted(glob.glob(os.path.join(input_dir, "*.json"))):
        if os.path.basename(p) == "case.json":
            continue
        try:
            obj = _load(p)
        except Exception:
            continue
        if isinstance(obj, dict) and obj.get("nodes") and obj.get("edges"):
            return obj, os.path.basename(p)
    return None, None


def choose_names(case, args):
    svg, png, pdf = args.svg_name, args.png_name, args.pdf_name
    for v in (case.get("output_contract") or {}).values():
        if not isinstance(v, str):
            continue
        low = v.lower()
        if low.endswith(".svg") and not svg:
            svg = os.path.basename(v)
        elif low.endswith(".png") and not png:
            png = os.path.basename(v)
        elif low.endswith(".pdf") and not pdf:
            pdf = os.path.basename(v)
    return svg or "diagram.svg", png or "preview.png", pdf or "preview.pdf"


def main(argv=None):
    ap = argparse.ArgumentParser(description="%s case runner" % TOPIC)
    ap.add_argument("--input", default="/input")
    ap.add_argument("--output", default="/app/output")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--spec", default=None)
    ap.add_argument("--source-svg", default=None)
    ap.add_argument("--edits", default=None)
    ap.add_argument("--svg-name", default=None)
    ap.add_argument("--png-name", default=None)
    ap.add_argument("--pdf-name", default=None)
    ap.add_argument("--dpi", type=int, default=300)
    ap.add_argument("--no-preview", action="store_true")
    ap.add_argument("--summary", default=None)
    args = ap.parse_args(argv)

    os.makedirs(args.output, exist_ok=True)
    os.makedirs(args.work, exist_ok=True)
    case_path = os.path.join(args.input, "case.json")
    task_path = os.path.join(args.input, "task.md")
    case = _load(case_path) if os.path.isfile(case_path) else {}
    task_text = _read(task_path) if os.path.isfile(task_path) else ""
    case_id = case.get("case_id") or case.get("id") or os.path.basename(
        os.path.abspath(args.input))
    svg_name, png_name, pdf_name = choose_names(case, args)
    out_svg = os.path.join(args.output, svg_name)
    out_png = os.path.join(args.output, png_name)
    out_pdf = os.path.join(args.output, pdf_name)

    rep, info, exports = {}, {}, {}
    notes, artifacts = [], {}
    status, change = "ok", []
    wrote_source = False
    spec = {}

    if args.source_svg and args.edits:
        with open(args.source_svg, "r", encoding="utf-8", newline="") as f:
            src = f.read()
        edits = _load(args.edits)
        if not isinstance(edits, list):
            edits = edits.get("edits", [])
        new_svg, erep = drawkit.edit_svg(src, edits)
        drawkit._write(out_svg, new_svg, newline="")
        wrote_source = True
        if args.spec:
            spec = _load(args.spec)
            _check_source_values(rep, spec, new_svg, args.input)
            if rep.get("ok") is False:
                status = "partial"
                notes.extend(_issue_notes(rep))
        if erep["missing"]:
            status = "partial"
            notes.append("%d edit(s) could not be applied" % len(erep["missing"]))
        info = {"mode": "selective_edit", "applied": erep["applied"],
                "missing": erep["missing"]}
        if erep.get("components_removed"):
            info["components_removed"] = erep["components_removed"]
        if erep.get("ambiguous_removals"):
            info["ambiguous_removals"] = erep["ambiguous_removals"]
            status = "partial" if status == "ok" else status
            notes.extend(erep.get("notes") or [])
        change.append({"action": "selective_edit", "source": args.source_svg,
                       "applied": erep["applied"], "missing": erep["missing"],
                       "components_removed": erep.get("components_removed", []),
                       "ambiguous_removals": erep.get("ambiguous_removals", [])})
        if not args.no_preview:
            exports = drawkit.export_svg(out_svg, out_png, out_pdf, dpi=args.dpi)
    else:
        spec, origin = discover_spec(args.input, args.spec)
        if spec:
            svg, info = drawkit.render_svg(spec)
            rep = drawkit.validate(spec, svg=svg)
            _check_source_values(rep, spec, svg, args.input)
            drawkit._write(out_svg, svg)
            wrote_source = True
            info["spec_origin"] = origin
            if info.get("label_issues"):
                status = "partial" if status == "ok" else status
                notes.extend(info["label_issues"])
            if not rep["ok"]:
                status = "partial"
                notes.append("validation reported %d error(s)" % rep["errors"])
                notes.extend(_issue_notes(rep))
            if not args.no_preview:
                exports = drawkit.export_svg(out_svg, out_png, out_pdf, dpi=args.dpi)
                if not exports.get("png") or not exports.get("pdf"):
                    status = "partial" if status == "ok" else status
                    notes.append("preview/PDF missing; see exports.notes")
            change.append({"action": "render", "spec_origin": origin,
                           "tool": "drawkit.py", "version": drawkit.VERSION,
                           "label_issues": info.get("label_issues", [])})
        else:
            status = "partial"
            notes.append("No graph spec found: pass --spec with an agent-built "
                         "spec (see SKILL.md) or a case JSON graph field. No "
                         "abstract or data value was invented.")

    if wrote_source:
        artifacts.update(editable_source=out_svg, export_svg=out_svg)
        if not exports.get("png") or not exports.get("pdf"):
            status = "partial"
            notes.append("Preview incomplete; see export diagnostics.")
    if exports.get("png"):
        artifacts["export_png"] = out_png
    if exports.get("pdf"):
        artifacts["export_pdf"] = out_pdf
    values = {"editable_source": artifacts.get("editable_source"), "export_svg": artifacts.get("export_svg"),
              "export_png": artifacts.get("export_png"),
              "export_pdf": artifacts.get("export_pdf"),
              "artifacts": artifacts,
              "summary": args.summary or (
                  "Edited the supplied SVG" if args.source_svg and args.edits else
                  "Built from a validated graph spec" if rep.get("ok") else
                  "No valid spec / partial build"),
              "sources": case.get("sources") or ((spec or {}).get("citations", []) if isinstance(spec, dict) else []),
              "uncertainty": case.get("uncertainty") if isinstance(
                  case.get("uncertainty"), list) else [],
              "change_record": change}
    result = drawkit.build_result(case_path if os.path.isfile(case_path) else None,
                                  values, status=status, validation=rep,
                                  notes=notes, case_id=case_id)
    status = result["status"]
    result_path = os.path.join(args.output, "result.json")
    drawkit._write(result_path, json.dumps(result, ensure_ascii=False, indent=2))
    drawkit._write(os.path.join(args.work, "run_log.json"), json.dumps({
        "topic": TOPIC, "input": os.path.abspath(args.input),
        "case_json_found": os.path.isfile(case_path),
        "task_md_found": os.path.isfile(task_path),
        "task_chars": len(task_text), "case_id": case_id, "status": status,
        "notes": notes, "exports": exports, "artifacts": artifacts,
        "result": result_path}, ensure_ascii=False, indent=2))
    print(json.dumps({"topic": TOPIC, "status": status, "result": result_path,
                      "artifacts": artifacts, "validation": rep,
                      "exports": exports, "notes": notes},
                     ensure_ascii=False, indent=2))
    return 0 if status == "ok" else (1 if status == "partial" else 2)


if __name__ == "__main__":
    sys.exit(main())
