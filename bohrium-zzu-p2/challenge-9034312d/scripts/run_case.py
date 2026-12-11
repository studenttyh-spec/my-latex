#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""run_case.py - case.json/task.md -> validated editable SVG + previews + result.json.

Topic: apparatus and technical route. The agent extracts apparatus units, ports,
step order and material/energy flow from the real case; this wrapper only performs
the reproducible build/validate/render/export/result steps and never invents a
graph when none is supplied.
"""
import argparse
import glob
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import drawkit  # noqa: E402

TOPIC = "apparatus_and_technical_route"


def _load(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _read(path):
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def _actionable(issues, limit=8):
    """Turn validation issues into short, actionable notes (errors first)."""
    out = []
    ordered = sorted(issues or [],
                     key=lambda i: 0 if i.get("severity") == "error" else 1)
    for iss in ordered[:limit]:
        ref = (" [%s]" % iss["ref"]) if iss.get("ref") else ""
        out.append("%s: %s%s" % (iss.get("code"), iss.get("message"), ref))
    if len(issues or []) > limit:
        out.append("... %d more issue(s) in validation.issues/port_audit"
                   % (len(issues) - limit))
    return out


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


# Recognized contract roles and their literal-name aliases. A role's declared
# value is only used when it really is a safe relative file name for that role;
# free-text contract descriptions are never turned into file names.
ARTIFACT_ROLES = ("editable_source", "export_svg", "export_png",
                  "export_pdf", "validation_report")
ROLE_KEYS = {
    "editable_source": ("editable_source", "source_svg"),
    "export_svg": ("export_svg", "svg"),
    "export_png": ("export_png", "preview_png", "png"),
    "export_pdf": ("export_pdf", "preview_pdf", "pdf"),
    "validation_report": ("validation_report",),
}
ROLE_EXT = {
    "editable_source": ".svg", "export_svg": ".svg",
    "export_png": ".png", "export_pdf": ".pdf",
    "validation_report": ".json",
}
ROLE_DEFAULT = {
    "editable_source": "diagram.svg", "export_svg": "diagram.svg",
    "export_png": "preview.png", "export_pdf": "preview.pdf",
    "validation_report": "validation_report.json",
}
_UNSAFE_PATH_CHARS = re.compile(r'[\x00-\x1f<>:"|?*]')
_RESERVED_NAMES = set(["CON", "PRN", "AUX", "NUL"] +
                      ["COM%d" % i for i in range(1, 10)] +
                      ["LPT%d" % i for i in range(1, 10)])


def _classify_output_name(value, ext):
    """Return (safe relative path, 'ok') or (None, reason).

    Only literal relative names are accepted. Absolute paths, drive/UNC paths,
    traversal and control characters are "unsafe"; prose/descriptor values
    (spaces, mismatch extension, prose punctuation) are "descriptor".
    """
    if not isinstance(value, str):
        return None, "descriptor"
    raw = value.strip()
    if not raw:
        return None, "descriptor"
    if "\x00" in raw or "\r" in raw or "\n" in raw:
        return None, "unsafe"
    if re.search(r"\s", raw) or "://" in raw:
        return None, "descriptor"
    path = raw.replace("\\", "/")
    if path.startswith("/") or path.startswith("//") or re.match(r"^[A-Za-z]:", path):
        return None, "unsafe"
    if not path.lower().endswith(ext):
        return None, "descriptor"
    parts = path.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return None, "unsafe"
    for part in parts:
        if _UNSAFE_PATH_CHARS.search(part) or part != part.strip() \
                or part.endswith("."):
            return None, "unsafe"
        if part.split(".")[0].upper() in _RESERVED_NAMES:
            return None, "unsafe"
    return "/".join(parts), "ok"


def _path_escapes(root, rel):
    """True when an existing symlink would carry rel outside the output root."""
    root_abs = os.path.abspath(root)
    candidate = os.path.join(root_abs, *rel.split("/"))
    try:
        root_real = os.path.realpath(root_abs)
        real = os.path.realpath(candidate)
        return os.path.normcase(os.path.commonpath(
            [root_real, real])) != os.path.normcase(root_real)
    except (ValueError, OSError):
        return True


def _unique_rel(rel, role, used):
    base, ext = os.path.splitext(rel)
    candidate = "%s-%s%s" % (base, role, ext)
    n = 2
    while os.path.normcase(candidate) in used:
        candidate = "%s-%s-%d%s" % (base, role, n, ext)
        n += 1
    return candidate


def _declared_outputs(case, args):
    """Collect role -> (raw value, source) from CLI flags and the contract."""
    contract = case.get("output_contract") or {}
    if not isinstance(contract, dict):
        contract = {}
    declared = {}
    # The long-standing --svg-name flag names the SVG artifact; keep it working
    # by letting both recognized SVG roles share that one literal path.
    if args.svg_name:
        declared["editable_source"] = (args.svg_name, "cli")
        declared["export_svg"] = (args.svg_name, "cli")
    if args.png_name:
        declared["export_png"] = (args.png_name, "cli")
    if args.pdf_name:
        declared["export_pdf"] = (args.pdf_name, "cli")
    for role in ARTIFACT_ROLES:
        if role in declared:
            continue
        for key in ROLE_KEYS[role]:
            if key in contract and contract[key] is not None:
                declared[role] = (contract[key], "contract")
                break
    return declared


def resolve_output_paths(case, args, output_root):
    """Resolve each artifact role to a safe path under the output root.

    Literal relative names (including nested subdirectories) are honored per
    role. Unsafe/escaping/colliding declarations are rejected and replaced by
    the documented default; the caller reports those honestly as ``partial``.
    """
    declared = _declared_outputs(case, args)
    notes, problem = [], False
    candidates = {}
    for role in ARTIFACT_ROLES:
        raw, source = declared.get(role, (None, None))
        explicit = raw is not None
        rel = None
        if explicit:
            rel, reason = _classify_output_name(raw, ROLE_EXT[role])
            if rel is None:
                if reason == "unsafe":
                    notes.append("Rejected unsafe %s name %r; using default."
                                 % (role, raw))
                    problem = True
                else:
                    notes.append("Declared %s value is descriptive, not a "
                                 "literal path; using default." % role)
                explicit = False
            elif _path_escapes(output_root, rel):
                notes.append("Rejected %s path %r escaping the output root; "
                             "using default." % (role, rel))
                rel, explicit, problem = None, False, True
            elif role == "validation_report" \
                    and os.path.basename(rel).lower() == "result.json":
                notes.append("Rejected validation_report name colliding with "
                             "result.json; using default.")
                rel, explicit, problem = None, False, True
        candidates[role] = {"rel": rel, "explicit": explicit,
                            "source": source,
                            "default": ROLE_DEFAULT[role]}

    paths, used = {}, {}

    def place(role, rel, explicit):
        key = os.path.normcase(rel)
        if key not in used:
            used[key] = role
            paths[role] = rel
            return rel, None
        other = used[key]
        both_default = not explicit and not candidates[other]["explicit"]
        cli_pair = (candidates[role]["source"] == "cli" and
                    candidates[other]["source"] == "cli")
        if {role, other} == {"editable_source", "export_svg"} \
                and (both_default or cli_pair):
            # Documented aliasing: one shared SVG is acceptable when the case
            # did not ask for separate files.
            paths[role] = rel
            return rel, None
        new_rel = _unique_rel(rel, role, used)
        used[os.path.normcase(new_rel)] = role
        paths[role] = new_rel
        return new_rel, (role, other, rel)

    # Explicit declarations win their literal names before defaults are filled.
    for role in ARTIFACT_ROLES:
        cand = candidates[role]
        if not cand["explicit"]:
            continue
        rel, collision = place(role, cand["rel"], True)
        if collision:
            problem = True
            notes.append("Declared %s path %r collides with %s; wrote %r "
                         "instead." % (role, collision[2], collision[1], rel))
    for role in ARTIFACT_ROLES:
        if role in paths:
            continue
        cand = candidates[role]
        rel, collision = place(role, cand["default"], False)
        if collision:
            notes.append("Default %s path %r collides with %s; wrote %r "
                         "instead." % (role, collision[2], collision[1], rel))

    resolved = {}
    for role in ARTIFACT_ROLES:
        resolved[role] = os.path.join(output_root, *paths[role].split("/"))
    return resolved, notes, problem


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
    paths, path_notes, path_problem = resolve_output_paths(
        case, args, args.output)
    editable_path = paths["editable_source"]
    export_svg_path = paths["export_svg"]
    out_png = paths["export_png"]
    out_pdf = paths["export_pdf"]
    report_path = paths["validation_report"]

    rep, info, exports = {}, {}, {}
    notes, artifacts = list(path_notes), {}
    status, change = "partial" if path_problem else "ok", []
    wrote_source = False
    spec = {}

    if args.source_svg and args.edits:
        with open(args.source_svg, "r", encoding="utf-8", newline="") as f:
            src = f.read()
        edits = _load(args.edits)
        if not isinstance(edits, list):
            edits = edits.get("edits", [])
        new_svg, erep = drawkit.edit_svg(src, edits)
        drawkit._write(editable_path, new_svg, newline="")
        if export_svg_path != editable_path:
            drawkit._write(export_svg_path, new_svg, newline="")
        wrote_source = True
        if erep["missing"]:
            status = "partial"
            notes.append("%d edit(s) could not be applied" % len(erep["missing"]))
        info = {"mode": "selective_edit", "applied": erep["applied"],
                "missing": erep["missing"]}
        change.append({"action": "selective_edit", "source": args.source_svg,
                       "applied": erep["applied"], "missing": erep["missing"]})
        if not args.no_preview:
            exports = drawkit.export_svg(export_svg_path, out_png, out_pdf,
                                         dpi=args.dpi)
    else:
        spec, origin = discover_spec(args.input, args.spec)
        if spec:
            rep = drawkit.validate(spec)
            svg, info = drawkit.render_svg(spec)
            drawkit._write(editable_path, svg)
            if export_svg_path != editable_path:
                drawkit._write(export_svg_path, svg)
            wrote_source = True
            info["spec_origin"] = origin
            info["port_audit"] = rep.get("port_audit", {})
            if not rep["ok"]:
                status = "partial"
                notes.append("validation reported %d error(s)" % rep["errors"])
                notes.extend(_actionable(rep.get("issues")))
            if not args.no_preview:
                exports = drawkit.export_svg(export_svg_path, out_png, out_pdf,
                                             dpi=args.dpi)
                if not exports.get("png") or not exports.get("pdf"):
                    status = "partial" if status == "ok" else status
                    notes.append("preview/PDF missing; see exports.notes")
            change.append({"action": "render", "spec_origin": origin,
                           "tool": "drawkit.py", "version": drawkit.VERSION})
        else:
            status = "partial"
            notes.append("No graph spec found: pass --spec with an agent-built "
                         "spec (see SKILL.md) or a case JSON graph field. No "
                         "apparatus diagram was invented.")

    if wrote_source:
        artifacts.update(editable_source=editable_path,
                         export_svg=export_svg_path)
        if not args.no_preview and (not exports.get("png")
                                    or not exports.get("pdf")):
            status = "partial"
            notes.append("Preview incomplete; see export diagnostics.")
    if exports.get("png"):
        artifacts["export_png"] = out_png
    if exports.get("pdf"):
        artifacts["export_pdf"] = out_pdf
    # The declared evidence report path is always published, even when no spec
    # was found; in that case it honestly records the partial build.
    artifacts["validation_report"] = report_path
    values = {"editable_source": artifacts.get("editable_source"),
              "export_svg": artifacts.get("export_svg"),
              "export_png": artifacts.get("export_png"),
              "export_pdf": artifacts.get("export_pdf"),
              "artifacts": artifacts,
              "validation_report": artifacts.get("validation_report"),
              "summary": args.summary or (
                  "Built from a validated graph spec" if rep.get("ok")
                  else "No valid spec / partial build"),
              "sources": case.get("sources") or ((spec or {}).get("citations", []) if isinstance(spec, dict) else []),
              "uncertainty": case.get("uncertainty") if isinstance(
                  case.get("uncertainty"), list) else [],
              "change_record": change}
    result = drawkit.build_result(case_path if os.path.isfile(case_path) else None,
                                  values, status=status, validation=rep,
                                  notes=notes, case_id=case_id)
    status = result["status"]
    drawkit._write(report_path, json.dumps(
        {"topic": TOPIC, "case_id": case_id, "status": status,
         "validation": rep,
         "port_audit": rep.get("port_audit", {}) if isinstance(rep, dict) else {},
         "notes": result.get("partial_notes", notes)},
        ensure_ascii=False, indent=2))
    result_path = os.path.join(args.output, "result.json")
    drawkit._write(result_path, json.dumps(result, ensure_ascii=False, indent=2))
    drawkit._write(os.path.join(args.work, "run_log.json"), json.dumps({
        "topic": TOPIC, "input": os.path.abspath(args.input),
        "case_json_found": os.path.isfile(case_path),
        "task_md_found": os.path.isfile(task_path),
        "task_chars": len(task_text), "case_id": case_id, "status": status,
        "notes": notes, "exports": exports, "artifacts": artifacts,
        "port_audit": rep.get("port_audit", {}),
        "result": result_path}, ensure_ascii=False, indent=2))
    print(json.dumps({"topic": TOPIC, "status": status, "result": result_path,
                      "artifacts": artifacts, "validation": rep,
                      "exports": exports, "notes": notes},
                     ensure_ascii=False, indent=2))
    return 0 if status == "ok" else (1 if status == "partial" else 2)


if __name__ == "__main__":
    sys.exit(main())
