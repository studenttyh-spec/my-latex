#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""smoke_demo.py - offline synthetic demo for this package only.

Renders the bundled fixture (a safe, invented teaching example, not a real
study) and writes demo.svg / demo.png / demo.pdf + demo_report.json to --out.
All output is written OUTSIDE the package. Renderer absence is reported honestly.
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import drawkit  # noqa: E402

TOPIC = "editable_relationship_schematic"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="_smoke_demo")
    ap.add_argument("--dpi", type=int, default=200)
    args = ap.parse_args(argv)
    fixture = os.path.join(HERE, "..", "fixtures", "demo_graph.json")
    with open(fixture, "r", encoding="utf-8") as f:
        spec = json.load(f)
    os.makedirs(args.out, exist_ok=True)
    rep = drawkit.validate(spec)
    svg, info = drawkit.render_svg(spec)
    svg_path = os.path.join(args.out, "demo.svg")
    drawkit._write(svg_path, svg)
    exports = drawkit.export_svg(svg_path, os.path.join(args.out, "demo.png"),
                                 os.path.join(args.out, "demo.pdf"), dpi=args.dpi)
    status = "ok"
    notes = []
    if not rep["ok"]:
        status = "partial"
        notes.append("validation errors: %d" % rep["errors"])
    if not exports.get("png") or not exports.get("pdf"):
        status = "partial"
        notes.append("preview export unavailable (see exports.notes)")
    report = {"topic": TOPIC, "fixture": os.path.relpath(fixture, HERE),
              "synthetic": True, "status": status, "validation": rep,
              "info": info, "exports": exports, "notes": notes,
              "files": sorted(os.listdir(args.out))}
    drawkit._write(os.path.join(args.out, "demo_report.json"),
                   json.dumps(report, ensure_ascii=False, indent=2))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if status == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
