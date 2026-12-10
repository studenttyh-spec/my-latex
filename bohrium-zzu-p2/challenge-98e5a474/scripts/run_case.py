#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""run_case.py - case.json/task.md -> validated editable SVG + previews + result.json.

Topic: editable relationship / evidence schematic. The scientific extraction and
relationship typing are done by the agent from the real case files; this wrapper
only performs the reproducible build/validate/render/export/result steps. It never
invents a graph when the case does not supply or the agent does not pass one.

v2 adds a focused integrity gate on top of drawkit's rendering/export/edit path:
graph-vs-SVG comparison (dropped / reversed / misrouted nodes and edges, legend)
and source-preserving edit verification. Integrity problems mark the run partial
but never prevent the drawable SVG/PNG/PDF from being written.
"""
import argparse
import glob
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import drawkit  # noqa: E402
import integrity  # noqa: E402

TOPIC = "editable_relationship_schematic"


def _load(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _read(path):
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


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
    svg = args.svg_name
    png = args.png_name
    pdf = args.pdf_name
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


def _merge_integrity(dst, sub, key):
    """Copy one integrity sub-report into the top-level record."""
    dst[key] = sub
    dst["errors"].extend(sub.get("errors", []))
    dst["warnings"].extend(sub.get("warnings", []))
    dst["uncertainty"].extend(sub.get("uncertainty", []))


def main(argv=None):
    ap = argparse.ArgumentParser(description="%s case runner" % TOPIC)
    ap.add_argument("--input", default="/input")
    ap.add_argument("--output", default="/app/output")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--spec", default=None, help="agent-built graph spec JSON")
    ap.add_argument("--source-svg", default=None,
                    help="existing SVG for source-preserving selective edit")
    ap.add_argument("--edits", default=None, help="JSON list of id/text/attrs edits")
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
    status = "ok"
    change = []
    spec = {}
    wrote_source = False
    intg = {"ok": True, "version": integrity.VERSION, "graph": None,
            "svg": None, "edit": None, "errors": [], "warnings": [],
            "uncertainty": []}

    if args.source_svg and args.edits:
        with open(args.source_svg, "r", encoding="utf-8", newline="") as f:
            src = f.read()
        edits = _load(args.edits)
        if not isinstance(edits, list):
            edits = edits.get("edits", [])
        new_svg, erep = drawkit.edit_svg(src, edits)
        drawkit._write(out_svg, new_svg, newline="")
        wrote_source = True
        if erep["missing"]:
            status = "partial"
            notes.append("%d edit(s) could not be applied" % len(erep["missing"]))
        info = {"mode": "selective_edit", "applied": erep["applied"],
                "missing": erep["missing"]}
        change.append({"action": "selective_edit", "source": args.source_svg,
                       "applied": erep["applied"], "missing": erep["missing"]})
        edit_rep = integrity.check_edit_preservation(
            src, new_svg, erep["applied"])
        _merge_integrity(intg, edit_rep, "edit")
        for broken in edit_rep.get("broken", []):
            intg["errors"].append({
                "code": "E_EDIT_UNRELATED", "severity": "error",
                "ref": broken.get("id"),
                "message": "unrelated element %s: %s"
                           % (broken.get("id"), broken.get("reason"))})
        if not edit_rep["ok"]:
            status = "partial"
            notes.append("integrity: %d unrelated id/subtree(s) changed by edit"
                         % len(edit_rep["broken"]))
        if not args.no_preview:
            exports = drawkit.export_svg(out_svg, out_png, out_pdf, dpi=args.dpi)
            if exports.get("marker_partial"):
                status = "partial" if status == "ok" else status
                for message in exports.get("marker_notes") or []:
                    if message not in notes:
                        notes.append(message)
    else:
        spec, origin = discover_spec(args.input, args.spec)
        if spec:
            rep = drawkit.validate(spec)
            svg, info = drawkit.render_svg(spec)
            drawkit._write(out_svg, svg)
            wrote_source = True
            info["spec_origin"] = origin
            if not rep["ok"]:
                status = "partial"
                notes.append("validation reported %d error(s)" % rep["errors"])
            # v2 integrity gate: declared graph and the SVG actually produced.
            graph_rep = integrity.check_graph(spec)
            _merge_integrity(intg, graph_rep, "graph")
            if svg is not None:
                svg_rep = integrity.compare_graph_to_svg(
                    spec, svg, expected_edges=case.get("expected_edges"))
                _merge_integrity(intg, svg_rep, "svg")
            if intg["errors"]:
                status = "partial"
                notes.append("integrity: %d unmet check(s)" % len(intg["errors"]))
            for msg in graph_rep.get("uncertainty", []):
                notes.append("uncertainty: " + msg)
            if not args.no_preview:
                exports = drawkit.export_svg(out_svg, out_png, out_pdf, dpi=args.dpi)
                if (not exports.get("png")) or (not exports.get("pdf")):
                    status = "partial" if status == "ok" else status
                    notes.append("preview/PDF missing; see exports.notes")
                if exports.get("marker_partial"):
                    status = "partial" if status == "ok" else status
                    for message in exports.get("marker_notes") or []:
                        if message not in notes:
                            notes.append(message)
            change.append({"action": "render", "spec_origin": origin,
                           "tool": "drawkit.py", "version": drawkit.VERSION})
        else:
            status = "partial"
            notes.append("No graph spec found: pass --spec with an agent-built "
                         "spec (see SKILL.md) or a case JSON graph field. "
                         "No diagram was invented.")

    intg["ok"] = not intg["errors"]
    if wrote_source:
        artifacts.update(editable_source=out_svg, export_svg=out_svg)
        if not exports.get("png") or not exports.get("pdf"):
            status = "partial"
            notes.append("Preview incomplete; see export diagnostics.")
    if exports.get("png"):
        artifacts["export_png"] = out_png
    if exports.get("pdf"):
        artifacts["export_pdf"] = out_pdf
    uncertainty = case.get("uncertainty", []) if isinstance(
        case.get("uncertainty"), list) else []
    uncertainty = list(uncertainty) + list(intg["uncertainty"])
    values = {"editable_source": artifacts.get("editable_source"),
              "export_svg": artifacts.get("export_svg"),
              "export_png": artifacts.get("export_png"),
              "export_pdf": artifacts.get("export_pdf"),
              "artifacts": artifacts,
              "export_diagnostics": exports,
              "summary": args.summary or (
                  "Built from a validated graph spec" if rep.get("ok")
                  else "No valid spec / partial build"),
              "sources": case.get("sources") or ((spec or {}).get("citations", []) if isinstance(spec, dict) else []),
              "uncertainty": uncertainty,
              "integrity": intg,
              "change_record": change}
    result = drawkit.build_result(case_path if os.path.isfile(case_path) else None,
                                  values, status=status, validation=rep,
                                  notes=notes, case_id=case_id)
    status = result["status"]
    result["integrity"] = intg
    result_path = os.path.join(args.output, "result.json")
    drawkit._write(result_path, json.dumps(result, ensure_ascii=False, indent=2))
    drawkit._write(os.path.join(args.work, "run_log.json"), json.dumps({
        "topic": TOPIC, "input": os.path.abspath(args.input),
        "case_json_found": os.path.isfile(case_path),
        "task_md_found": os.path.isfile(task_path),
        "task_chars": len(task_text), "case_id": case_id,
        "status": status, "notes": notes, "exports": exports,
        "artifacts": artifacts, "integrity": intg, "result": result_path,
    }, ensure_ascii=False, indent=2))
    print(json.dumps({"topic": TOPIC, "status": status, "result": result_path,
                      "artifacts": artifacts, "validation": rep,
                      "integrity": intg, "exports": exports, "notes": notes},
                     ensure_ascii=False, indent=2))
    return 0 if status == "ok" else (1 if status == "partial" else 2)


if __name__ == "__main__":
    sys.exit(main())
