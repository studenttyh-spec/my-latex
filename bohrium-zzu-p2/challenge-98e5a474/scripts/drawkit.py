#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""drawkit.py v1.1 - compact source-grounded diagram toolkit.

Stdlib-only core: validate an entity/relationship graph spec, lay it out
deterministically, render an editable layered SVG (real <text>, anchored and
routed arrows, distinct relation types, legend, citations), selectively edit an
existing SVG while preserving untouched elements/ids/metadata, export PNG/PDF
through any discovered renderer, and assemble result.json that preserves every
original output_contract key plus case_id. No network. No external data.
"""
import argparse
import base64
import copy
import json
import math
import os
import re
from routing import detour_path, path_points, route_detour
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape
from xml.etree import ElementTree as ET
from xml.parsers import expat

VERSION = "1.1.0"
FLOW = {"activation", "inhibition", "sequence", "transport", "flow",
        "modification", "binding", "causal", "promotion"}
ALLOWED = FLOW | {"containment", "feedback", "association"}
# rel -> (marker kind, colour, dasharray)
STYLE = {
    "activation": ("arrow", "#1f6f3f", ""), "promotion": ("arrow", "#1f6f3f", ""),
    "causal": ("arrow", "#1f6f3f", ""), "sequence": ("arrow", "#2b4c7e", ""),
    "flow": ("arrow", "#2b4c7e", ""), "transport": ("openarrow", "#6a3d9a", ""),
    "inhibition": ("inhibit", "#b23b3b", ""), "binding": ("circle", "#8a6d3b", ""),
    "modification": ("diamond", "#7a4b00", ""),
    "feedback": ("openarrow", "#b23b3b", "5,4"),
    "association": ("none", "#6b7280", "3,3"),
    "containment": ("none", "#9aa0a6", "2,3"),
}
TEXT = {
    "activation": "activation / promotes", "promotion": "promotion",
    "causal": "causal relation", "inhibition": "inhibition / blocks",
    "sequence": "next step (order)", "flow": "material / energy flow",
    "transport": "transport", "binding": "binding",
    "modification": "modification", "feedback": "feedback (reverse)",
    "association": "association", "containment": "contains",
}
FILL = {
    "entity": "#e8f0fe", "source": "#e6f4ea", "sink": "#fce8e6",
    "process": "#fff4e5", "step": "#eef2ff", "apparatus": "#e9eef5",
    "sample": "#f3e8fd", "result": "#fde8f3", "conclusion": "#e8f7f2",
    "protein": "#e8f0fe", "gene": "#ede7f6", "complex": "#e0f2f1",
    "compartment": "#f5f5f5", "panel": "#ffffff", "milestone": "#fff8e1",
    "waste": "#f0f0f0", "question": "#eef7ff", "method": "#fff8e1",
    "data": "#eef2ff", "claim": "#e8f7f2", "unit": "#e9eef5",
}
FONT = "DejaVu Sans, Noto Sans, Noto Sans CJK SC, Arial, sans-serif"


def esc(v):
    return escape(str(v), {'"': "&quot;", "'": "&apos;"})


def est_width(text, size):
    w = 0.0
    for ch in str(text):
        o = ord(ch)
        if o > 0x2E80:
            w += size
        elif ch in "MW@%&":
            w += size * 0.88
        elif ch in "iljI.,:;'|!()[]":
            w += size * 0.30
        elif ch == " ":
            w += size * 0.30
        else:
            w += size * 0.58
    return w


def wrap_text(text, size, maxw):
    out = []
    for para in str(text).split("\n"):
        if not para:
            out.append("")
            continue
        toks, buf = [], ""
        for ch in para:
            if ch == " ":
                if buf:
                    toks.append(buf)
                    buf = ""
                toks.append(" ")
            elif ord(ch) > 0x2E80:
                if buf:
                    toks.append(buf)
                    buf = ""
                toks.append(ch)
            else:
                buf += ch
        if buf:
            toks.append(buf)
        line = ""
        for t in toks:
            cand = line + t
            if est_width(cand, size) <= maxw or not line.strip():
                line = cand
            else:
                out.append(line.rstrip())
                line = "" if t == " " else t
        out.append(line.rstrip())
    return out or [""]


def node_size(n):
    fs = float(n.get("font_size", 13))
    maxw = float(n.get("wrap", 220))
    label = n.get("label", "")
    lines = wrap_text(label, fs, maxw)
    tw = max([est_width(x, fs) for x in lines] + [0.0])
    p = n.get("pos") or []
    if len(p) >= 4:
        w, h = float(p[2]), float(p[3])
        lines = wrap_text(label, fs, max(40.0, w - 22))
    else:
        w = max(float(n.get("min_w", 120)), tw + 22)
        h = max(float(n.get("min_h", 40)), len(lines) * fs * 1.25 + 18)
    if len(lines) * fs * 1.25 + 18 > h:
        h = len(lines) * fs * 1.25 + 18
    return w, h, lines


def compute_ranks(nodes, edges):
    ids = [n["id"] for n in nodes]
    pred = dict((i, []) for i in ids)
    for e in edges:
        if e.get("rel") in FLOW and e.get("from") in pred and e.get("to") in pred \
                and e["from"] != e["to"]:
            pred[e["to"]].append(e["from"])
    rank, visiting = {}, set()

    def depth(n):
        if n in rank:
            return rank[n]
        if n in visiting:
            return 0
        visiting.add(n)
        r = 0
        for p in pred[n]:
            r = max(r, depth(p) + 1)
        visiting.discard(n)
        rank[n] = r
        return r

    for i in ids:
        depth(i)
    return rank


def layout(spec):
    nodes, edges = spec.get("nodes", []), spec.get("edges", [])
    margin = float(spec.get("margin", 28))
    title_h = 46 if spec.get("title") else 14
    y0 = margin + title_h
    rank = compute_ranks(nodes, edges)
    for n in nodes:
        n["_w"], n["_h"], n["_lines"] = node_size(n)
    cols = {}
    for n in nodes:
        cols.setdefault(rank.get(n["id"], 0), []).append(n)
    HGAP, VGAP = 72.0, 62.0
    colw = dict((r, max(n["_w"] for n in cols[r])) for r in cols)
    heights = dict((r, sum(n["_h"] for n in cols[r]) + VGAP * (len(cols[r]) - 1))
                   for r in cols)
    content_h = max(heights.values()) if heights else 0.0
    x, xpos = margin, {}
    for r in sorted(cols):
        xpos[r] = x
        x += colw[r] + HGAP
    content_w = (x - HGAP) if cols else 0.0
    for r in sorted(cols):
        yy = y0 + (content_h - heights[r]) / 2.0
        for n in cols[r]:
            n["_x"] = xpos[r] + (colw[r] - n["_w"]) / 2.0
            n["_y"] = yy
            yy += n["_h"] + VGAP
    for n in nodes:
        p = n.get("pos")
        if p and len(p) >= 2:
            n["_x"], n["_y"] = float(p[0]), float(p[1])
    groups = []
    for g in spec.get("groups", []):
        mem = [n for n in nodes if n["id"] in (g.get("nodes") or [])]
        if not mem:
            continue
        pad, head = 14.0, (24.0 if g.get("label") else 6.0)
        r = g.get("rect")
        if r and len(r) >= 4:
            gx, gy, gw, gh = float(r[0]), float(r[1]), float(r[2]), float(r[3])
        else:
            gx = min(n["_x"] for n in mem) - pad
            gy = min(n["_y"] for n in mem) - pad - head
            gw = max(n["_x"] + n["_w"] for n in mem) + pad - gx
            gh = max(n["_y"] + n["_h"] for n in mem) + pad - gy
        gg = dict(g)
        gg.update({"_x": gx, "_y": gy, "_w": gw, "_h": gh})
        groups.append(gg)
    return groups, content_w, content_h, y0


def _issue(code, sev, msg, ref=None):
    return {"code": code, "severity": sev, "message": msg, "ref": ref}


def validate(spec):
    issues = []
    nodes, edges = spec.get("nodes") or [], spec.get("edges") or []
    groups, citations = spec.get("groups") or [], spec.get("citations") or []
    cids = set(c.get("id") for c in citations if isinstance(c, dict))
    req = bool(spec.get("require_evidence", False))
    if not nodes:
        issues.append(_issue("E_NO_NODES", "error", "spec has no nodes"))
    ids = {}
    for n in nodes:
        nid = n.get("id")
        if not nid:
            issues.append(_issue("E_NODE_ID", "error", "node without id"))
            continue
        if nid in ids:
            issues.append(_issue("E_DUP_NODE", "error", "duplicate node id", nid))
        ids[nid] = n
        if not str(n.get("label", "")).strip():
            issues.append(_issue("E_NODE_LABEL", "error", "node has empty label", nid))
        if n.get("type", "entity") not in FILL:
            issues.append(_issue("W_NODE_TYPE", "warning",
                                 "unknown node type '%s'" % n.get("type"), nid))
        if req and not n.get("evidence"):
            issues.append(_issue("W_NODE_EVIDENCE", "warning",
                                 "node missing evidence/source", nid))
    eids, seen = set(), set()
    for e in edges:
        eid = e.get("id") or "%s->%s" % (e.get("from"), e.get("to"))
        if eid in eids:
            issues.append(_issue("E_DUP_EDGE", "error", "duplicate edge id", eid))
        eids.add(eid)
        if e.get("from") not in ids:
            issues.append(_issue("E_EDGE_FROM", "error",
                                 "edge source node not found", eid))
        if e.get("to") not in ids:
            issues.append(_issue("E_EDGE_TO", "error",
                                 "edge target node not found", eid))
        if e.get("rel") not in ALLOWED:
            issues.append(_issue("E_EDGE_REL", "error",
                                 "unknown relation '%s'" % e.get("rel"), eid))
        if e.get("from") == e.get("to") and e.get("rel") != "feedback":
            issues.append(_issue("W_SELF_LOOP", "warning",
                                 "self edge that is not feedback", eid))
        key = (e.get("from"), e.get("to"), e.get("rel"))
        if key in seen:
            issues.append(_issue("W_DUP_TRIPLE", "warning",
                                 "duplicate from/to/rel edge", eid))
        seen.add(key)
        if req and not e.get("evidence"):
            issues.append(_issue("W_EDGE_EVIDENCE", "warning",
                                 "edge missing evidence/source", eid))
        ev = e.get("evidence")
        if isinstance(ev, str) and cids and re.fullmatch(r"[A-Za-z]+\d+", ev) \
                and ev not in cids:
            issues.append(_issue("W_EDGE_CITATION", "warning",
                                 "edge cites unknown citation id '%s'" % ev, eid))
    for g in groups:
        for nid in g.get("nodes") or []:
            if nid not in ids:
                issues.append(_issue("E_GROUP_MEMBER", "error",
                                     "group member node not found", nid))
    used = [e.get("rel") for e in edges if e.get("rel") in STYLE]
    lrels = set(l.get("rel") for l in spec.get("legend", []) if isinstance(l, dict))
    for rel in sorted(set(used)):
        if rel != "containment" and lrels and rel not in lrels:
            issues.append(_issue("W_LEGEND_MISSING", "warning",
                                 "relation '%s' used but absent from legend" % rel,
                                 rel))
    if nodes:
        layout(spec)
        boxes = [(n["id"], n["_x"], n["_y"], n["_x"] + n["_w"], n["_y"] + n["_h"])
                 for n in nodes if "_x" in n]
        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                a, b = boxes[i], boxes[j]
                ox = min(a[3], b[3]) - max(a[1], b[1])
                oy = min(a[4], b[4]) - max(a[2], b[2])
                if ox > 2 and oy > 2:
                    issues.append(_issue("W_OVERLAP", "warning",
                                         "node boxes overlap: %s / %s" % (a[0], b[0]),
                                         a[0]))
        for n in nodes:
            inner = n["_w"] - 22
            for ln in n.get("_lines", []):
                if est_width(ln, float(n.get("font_size", 13))) > inner + 1:
                    issues.append(_issue("W_TEXT_OVERFLOW", "warning",
                                         "label may clip", n["id"]))
    errs = [i for i in issues if i["severity"] == "error"]
    return {"ok": not errs, "errors": len(errs), "warnings": len(issues) - len(errs),
            "issues": issues,
            "counts": {"nodes": len(nodes), "edges": len(edges),
                       "groups": len(groups), "citations": len(citations)}}


def _anchor(n, side):
    x, y, w, h = n["_x"], n["_y"], n["_w"], n["_h"]
    if side == "left":
        return x, y + h / 2.0
    if side == "right":
        return x + w, y + h / 2.0
    if side == "top":
        return x + w / 2.0, y
    return x + w / 2.0, y + h


def _terminal(kind, color, line):
    """Materialize arrowheads as ordinary editable paths, including in PDFs."""
    coords = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", line)]
    x, y = coords[-2:]
    ax, ay = coords[-4:-2]
    degrees = math.degrees(math.atan2(y-ay, x-ax))
    if kind == "arrow":
        glyph = '<path d="M-10 -4 L0 0 L-10 4 Z" fill="%s"/>' % color
    elif kind == "openarrow":
        glyph = '<path d="M-10 -4 L0 0 L-10 4" fill="none" stroke="%s" stroke-width="1.5"/>' % color
    elif kind == "inhibit":
        glyph = '<path d="M-2 -6 L-2 6" stroke="%s" stroke-width="2.2"/>' % color
    elif kind == "circle":
        glyph = '<circle cx="-4" cy="0" r="3.3" fill="white" stroke="%s" stroke-width="1.6"/>' % color
    elif kind == "diamond":
        glyph = '<path d="M-12 0 L-6 -4 L0 0 L-6 4 Z" fill="%s"/>' % color
    else:
        return ""
    return '<g class="edge-terminal" transform="translate(%.1f %.1f) rotate(%.1f)">%s</g>' % (x,y,degrees,glyph)


def _route(a, b):
    ax, ay = a["_x"] + a["_w"] / 2.0, a["_y"] + a["_h"] / 2.0
    bx, by = b["_x"] + b["_w"] / 2.0, b["_y"] + b["_h"] / 2.0
    dx, dy = bx - ax, by - ay
    if abs(dx) >= abs(dy):
        s = "right" if dx >= 0 else "left"
        t = "left" if dx >= 0 else "right"
        sx, sy = _anchor(a, s)
        tx, ty = _anchor(b, t)
        mx = (sx + tx) / 2.0
        d = "M %.1f %.1f L %.1f %.1f L %.1f %.1f L %.1f %.1f" % (
            sx, sy, mx, sy, mx, ty, tx, ty)
        lab = (mx, (sy + ty) / 2.0)
    else:
        s = "bottom" if dy >= 0 else "top"
        t = "top" if dy >= 0 else "bottom"
        sx, sy = _anchor(a, s)
        tx, ty = _anchor(b, t)
        my = (sy + ty) / 2.0
        d = "M %.1f %.1f L %.1f %.1f L %.1f %.1f L %.1f %.1f" % (
            sx, sy, sx, my, tx, my, tx, ty)
        lab = ((sx + tx) / 2.0, my)
    return d, lab


def _node_svg(n, group_color=None):
    x, y, w, h = n["_x"], n["_y"], n["_w"], n["_h"]
    fill = n.get("fill") or FILL.get(n.get("type", "entity"), "#eef2f7")
    stroke = n.get("stroke") or group_color or "#4a5568"
    shape, nid = n.get("shape", "rounded"), n["id"]
    out = ['<g id="node-%s" class="node type-%s" data-evidence="%s">'
           % (esc(nid), esc(n.get("type", "entity")), esc(n.get("evidence", "")))]
    out.append('<title>%s</title>' % esc(n.get("label", nid)))
    if shape in ("ellipse", "circle"):
        out.append('<ellipse cx="%.1f" cy="%.1f" rx="%.1f" ry="%.1f" fill="%s" '
                   'stroke="%s" stroke-width="1.4"/>'
                   % (x + w / 2, y + h / 2, w / 2, h / 2, fill, stroke))
    elif shape == "diamond":
        out.append('<polygon points="%.1f,%.1f %.1f,%.1f %.1f,%.1f %.1f,%.1f" '
                   'fill="%s" stroke="%s" stroke-width="1.4"/>'
                   % (x + w / 2, y, x + w, y + h / 2, x + w / 2, y + h, x,
                      y + h / 2, fill, stroke))
    else:
        out.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" rx="%d" '
                   'fill="%s" stroke="%s" stroke-width="1.4"/>'
                   % (x, y, w, h, 8 if shape != "rect" else 0, fill, stroke))
    fs = float(n.get("font_size", 13))
    lh = fs * 1.25
    cy = y + h / 2.0 - (len(n["_lines"]) - 1) * lh / 2.0 + fs * 0.34
    out.append('<text id="text-%s" x="%.1f" y="%.1f" text-anchor="middle" '
               'font-family="%s" font-size="%.1f" fill="#1a202c">'
               % (esc(nid), x + w / 2.0, cy, FONT, fs))
    for i, ln in enumerate(n["_lines"]):
        out.append('<tspan x="%.1f" dy="%.1f">%s</tspan>'
                   % (x + w / 2.0, 0 if i == 0 else lh, esc(ln)))
    out.append('</text></g>')
    return "".join(out)


def _legend_items(spec, edges):
    used = []
    for e in edges:
        rel = e.get("rel")
        if rel in STYLE and rel != "containment" and rel not in used:
            used.append(rel)
    custom = {}
    for it in spec.get("legend", []):
        if isinstance(it, dict) and it.get("rel"):
            custom[it["rel"]] = it.get("text", TEXT.get(it["rel"], it["rel"]))
    items = [("rel", r, custom.get(r, TEXT.get(r, r))) for r in used]
    for rel, txt in custom.items():
        if rel not in used and rel in STYLE:
            items.append(("rel", rel, txt))
    for enc in spec.get("encodings", []) or []:
        if isinstance(enc, dict):
            items.append(("enc", enc.get("value", "#cccccc"), enc.get("label", "")))
    return items


def render_svg(spec, extra_meta=None):
    groups, content_w, content_h, y0 = layout(spec)
    nodes = spec.get("nodes", [])
    nids = set(n["id"] for n in nodes)
    edges = [e for e in spec.get("edges", [])
             if e.get("from") in nids and e.get("to") in nids]
    idx = dict((n["id"], n) for n in nodes)
    margin = float(spec.get("margin", 28))
    loops = {edge["from"] for edge in edges if edge["from"] == edge["to"]}
    xs, ys = [], []
    for n in nodes:
        xs += [n["_x"], n["_x"] + n["_w"]]
        ys += [n["_y"], n["_y"] + n["_h"]]
        if n["id"] in loops:
            xs.append(n["_x"] + n["_w"] + 70)
    for g in groups:
        xs += [g["_x"], g["_x"] + g["_w"]]
        ys += [g["_y"], g["_y"] + g["_h"]]
    if not xs:
        xs, ys = [margin, margin + 400], [margin, margin + 200]
    minx, miny, maxx, maxy = min(xs), min(ys), max(xs), max(ys)
    dx = margin - minx if minx < margin else 0.0
    top = margin + (58 if spec.get("title") else 0)
    dy = max(0, top - miny)
    if dx or dy:
        for n in nodes:
            n["_x"] += dx
            n["_y"] += dy
        for g in groups:
            g["_x"] += dx
            g["_y"] += dy
        maxx, maxy = maxx + dx, maxy + dy
    routes = {}
    for edge in edges:
        a, b = idx[edge["from"]], idx[edge["to"]]
        if a is b or (edge.get("rel") == "containment" and not spec.get("draw_containment")):
            continue
        line, label = _route(a, b)
        detour = route_detour(a, b, nodes, path_points(line), _anchor,
                              max(4.0, margin - 12), max(8.0, top - 16))
        if detour:
            line, label = detour_path(detour)
            maxx = max(maxx, max(x for x, _ in detour) + 6)
            maxy = max(maxy, max(y for _, y in detour) + 6)
        if edge.get("label"):
            maxx = max(maxx, label[0] + est_width(edge["label"], 10.5) / 2 + 4)
        routes[id(edge)] = line, label
    items = _legend_items(spec, edges)
    rel_items = [i for i in items if i[0] == "rel"]
    enc_items = [i for i in items if i[0] == "enc"]
    ltext = max([est_width(i[2], 11) for i in items] + [120])
    legend_w = 94 + ltext
    legend_h = 26 + 20 * len(rel_items) + (8 + 20 * len(enc_items) if enc_items else 0)
    legend_top, legend_x = maxy + 28, margin
    citations = spec.get("citations", []) or []
    clines = []
    for c in citations:
        cid = c.get("id", "") if isinstance(c, dict) else ""
        txt = c.get("text", "") if isinstance(c, dict) else str(c)
        clines.append("%s  %s" % (cid, txt))
    cit_w = max([est_width(l, 9.5) for l in clines] + [180]) + 20
    cit_top = legend_top + legend_h + 16
    cit_h = 18 + 14 * max(1, len(clines))
    canvas_w = max(maxx + margin, legend_x + legend_w + margin,
                   legend_x + cit_w + margin, 320)
    canvas_h = cit_top + (cit_h if citations else 0) + margin
    meta = {"generator": "drawkit.py", "version": VERSION,
            "kind": spec.get("kind", ""), "title": spec.get("title", ""),
            "node_ids": [n["id"] for n in nodes],
            "edge_ids": [e.get("id") or "%s->%s" % (e.get("from"), e.get("to"))
                         for e in edges],
            "citations": [c.get("id") for c in citations if isinstance(c, dict)],
            "sources": spec.get("sources", [])}
    title_w = max(est_width(spec.get("title") or "", 20), est_width(spec.get("subtitle") or "", 12))
    canvas_w = max(canvas_w, title_w + 2 * margin)
    if extra_meta:
        meta.update(extra_meta)
    L = ['<?xml version="1.0" encoding="UTF-8"?>',
         '<svg xmlns="http://www.w3.org/2000/svg" width="%.1f" height="%.1f" '
         'viewBox="0 0 %.1f %.1f" font-family="%s">'
         % (canvas_w, canvas_h, canvas_w, canvas_h, FONT),
         '<metadata>%s</metadata>' % esc(json.dumps(meta, ensure_ascii=False)),
         '<desc>%s</desc>' % esc(spec.get("description", spec.get("title", ""))),
         '<rect id="background" x="0" y="0" width="%.1f" height="%.1f" fill="#ffffff"/>'
         % (canvas_w, canvas_h)]
    if spec.get("title"):
        L.append('<g id="layer-title"><text id="diagram-title" x="%.1f" y="%.1f" '
                 'font-size="20" font-weight="bold" fill="#111827">%s</text>'
                 % (margin, margin + 18, esc(spec["title"])))
        if spec.get("subtitle"):
            L.append('<text id="diagram-subtitle" x="%.1f" y="%.1f" font-size="12" '
                     'fill="#4b5563">%s</text>'
                     % (margin, margin + 36, esc(spec["subtitle"])))
        L.append('</g>')
    L.append('<g id="layer-groups">')
    for g in groups:
        L.append('<g id="group-%s" class="group">' % esc(g.get("id", "g")))
        L.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" rx="10" '
                 'fill="%s" stroke="%s" stroke-width="1.1" stroke-dasharray="5,3"/>'
                 % (g["_x"], g["_y"], g["_w"], g["_h"], g.get("fill", "#fbfcfe"),
                    g.get("stroke", "#cbd5e1")))
        if g.get("label"):
            L.append('<text id="group-label-%s" x="%.1f" y="%.1f" font-size="11" '
                     'font-weight="bold" fill="#475569">%s</text>'
                     % (esc(g.get("id", "g")), g["_x"] + 8, g["_y"] + 16,
                        esc(g["label"])))
        L.append('</g>')
    L.append('</g>')
    L.append('<g id="layer-edges">')
    drawn_edges = []
    for e in edges:
        rel = e.get("rel", "association")
        kind, color, dash = STYLE.get(rel, STYLE["association"])
        a, b = idx[e["from"]], idx[e["to"]]
        if rel == "containment" and not spec.get("draw_containment", False):
            continue
        if a is b:
            x = a["_x"] + a["_w"]
            y = a["_y"] + a["_h"] / 2
            d = "M %.1f %.1f C %.1f %.1f %.1f %.1f %.1f %.1f" % (
                x, y - 10, x + 62, y - 34, x + 62, y + 34, x + 2, y + 10)
            lab = (x + 35, y - 30)
        else:
            d, lab = routes[id(e)]
        dashattr = ' stroke-dasharray="%s"' % dash if dash else ""
        eid = e.get("id") or "%s->%s" % (e["from"], e["to"])
        drawn_edges.append(eid)
        L.append('<path id="edge-%s" class="edge rel-%s" d="%s" fill="none" '
                 'stroke="%s" stroke-width="%.1f"%s data-evidence="%s"><title>%s'
                 '</title></path>'
                 % (esc(eid), esc(rel), d, color, 2.4 if e.get("emphasis") else 1.8,
                    dashattr, esc(e.get("evidence", "")),
                    esc("%s: %s" % (rel, e.get("label", "")))))
        L.append(_terminal(kind, color, d))
        if e.get("label"):
            label = e["label"]
            label_w = est_width(label, 10.5) + 7
            L.append('<rect x="%.1f" y="%.1f" width="%.1f" height="13" rx="3" fill="#ffffff"/>' %
                     (lab[0] - label_w / 2, lab[1] - 14, label_w))
            L.append('<text class="edge-label" x="%.1f" y="%.1f" font-size="10.5" '
                     'text-anchor="middle" fill="#374151">%s</text>' %
                     (lab[0], lab[1] - 4, esc(label)))
    L.append('</g>')
    L.append('<g id="layer-nodes">')
    gcol = {}
    for g in groups:
        for nid in g.get("nodes") or []:
            gcol[nid] = g.get("stroke")
    for n in nodes:
        L.append(_node_svg(n, gcol.get(n["id"])))
    L.append('</g>')
    L.append('<g id="layer-legend">')
    if items:
        L.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" rx="8" '
                 'fill="#ffffff" stroke="#cbd5e1"/>'
                 % (legend_x, legend_top, legend_w, legend_h))
        L.append('<text id="legend-title" x="%.1f" y="%.1f" font-size="11" '
                 'font-weight="bold" fill="#111827">Legend</text>'
                 % (legend_x + 10, legend_top + 17))
        yy = legend_top + 34
        for kind, val, txt in items:
            if kind == "rel":
                terminal, color, dash = STYLE[val]
                L.append('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="%s" '
                         'stroke-width="2"%s/>' %
                         (legend_x + 12, yy, legend_x + 52, yy, color,
                          ' stroke-dasharray="%s"' % dash if dash else ""))
                L.append(_terminal(terminal, color, "M %s %s L %s %s" %
                                   (legend_x + 12, yy, legend_x + 52, yy)))
            else:
                L.append('<rect x="%.1f" y="%.1f" width="34" height="12" rx="3" '
                         'fill="%s" stroke="#94a3b8"/>'
                         % (legend_x + 12, yy - 7, esc(val)))
            L.append('<text x="%.1f" y="%.1f" font-size="11" fill="#1f2937">%s</text>'
                     % (legend_x + 62, yy + 4, esc(txt)))
            yy += 20
    L.append('</g>')
    L.append('<g id="layer-citations">')
    if citations:
        L.append('<text id="citations-title" x="%.1f" y="%.1f" font-size="9.5" '
                 'font-weight="bold" fill="#6b7280">Sources / citations</text>'
                 % (legend_x, cit_top + 11))
        yy = cit_top + 25
        for i, ln in enumerate(clines):
            L.append('<text id="citation-%d" x="%.1f" y="%.1f" font-size="9.5" '
                     'fill="#6b7280">%s</text>' % (i + 1, legend_x, yy, esc(ln)))
            yy += 14
    L.append('</g>')
    L.append('</svg>')
    info = {"width": round(canvas_w, 1), "height": round(canvas_h, 1),
            "nodes": len(nodes), "edges": len(drawn_edges),
            "legend_items": len(items), "citations": len(citations),
            "node_ids": [n["id"] for n in nodes],
            "edge_ids": drawn_edges}
    return "\n".join(L), info


# ---- selective / source-preserving edit ----------------------------------- #
_SVG_START_TAG = re.compile(rb"""<(?:[^'">]|"[^"]*"|'[^']*')*>""")
_SVG_ATTRIBUTE = re.compile(
    r"""(?P<name>[^\s<>=/]+)\s*=\s*(?P<quote>["'])(?P<value>.*?)(?P=quote)""", re.S
)


def _svg_elements(raw):
    """Read exact XML attribute names and literal source offsets."""
    found, stack = [], []
    parser = expat.ParserCreate("UTF-8")

    def on_start(name, attrs):
        row = None
        if "id" in attrs:
            offset = parser.CurrentByteIndex
            opening = _SVG_START_TAG.match(raw, offset)
            row = [name, attrs["id"], opening, None]
            found.append(row)
        stack.append(row)

    def on_end(name):
        row = stack.pop()
        if row is not None and row[2] is not None and not row[2].group().endswith(b"/>"):
            closing = parser.CurrentByteIndex
            if raw[closing:closing + 2] == b"</":
                row[3] = closing

    parser.StartElementHandler = on_start
    parser.EndElementHandler = on_end
    try:
        parser.Parse(raw, True)
    except expat.ExpatError as error:
        raise ValueError(f"Invalid SVG XML: {error}") from error
    return found


def discover_ids(svg):
    return [{"tag": name, "id": identifier}
            for name, identifier, opening, close in _svg_elements(svg.encode("utf-8"))]


def _find_element(svg, eid):
    raw = svg.encode("utf-8")
    matches = [row for row in _svg_elements(raw) if row[1] == eid]
    if len(matches) != 1:
        return None
    tag, _, opening, close = matches[0]
    if opening is None:
        return None

    def offset(byte):
        return len(raw[:byte].decode("utf-8"))

    return (tag, offset(opening.start()), offset(opening.end()),
            opening.group().decode("utf-8"), offset(close) if close is not None else None)


def replace_text(svg, eid, new_text):
    el = _find_element(svg, eid)
    if not el:
        return svg, False
    tag, start, inner_start, open_tag, close = el
    if close is None:
        return svg, False
    tag = tag.rsplit(":", 1)[-1]
    if tag == "g":
        inner = svg[inner_start:close]
        m = re.search(r'<text\b([^>]*)>', inner)
        if not m:
            return svg, False
        x = re.search(r'\bx="([^"]+)"', m.group(1))
        tclose = inner.find("</text>", m.end())
        if tclose < 0:
            return svg, False
        repl = ('<tspan x="%s">%s</tspan>' % (x.group(1), escape(new_text))
                if x else escape(new_text))
        return svg[:inner_start] + inner[:m.end()] + repl + inner[tclose:] + svg[close:], True
    if tag in ("text", "tspan", "title", "desc"):
        inner = svg[inner_start:close]
        if "<tspan" in inner:
            x = re.search(r'\bx="([^"]+)"', open_tag)
            repl = ('<tspan x="%s">%s</tspan>' % (x.group(1), escape(new_text))
                    if x else escape(new_text))
            return svg[:inner_start] + repl + svg[close:], True
        return svg[:inner_start] + escape(new_text) + svg[close:], True
    return svg, False


def set_attrs(svg, eid, attrs):
    el = _find_element(svg, eid)
    if not el:
        return svg, False
    tag, start, inner_start, open_tag, close = el
    new_open = open_tag
    for name, value in attrs.items():
        existing = next((match for match in _SVG_ATTRIBUTE.finditer(new_open)
                         if match.group("name") == name), None)
        encoded = esc(value)
        if existing is not None:
            a, b = existing.span("value")
            new_open = new_open[:a] + encoded + new_open[b:]
        elif new_open.endswith("/>"):
            new_open = new_open[:-2] + ' %s="%s"/>' % (name, encoded)
        else:
            new_open = new_open[:-1] + ' %s="%s">' % (name, encoded)
    return svg[:start] + new_open + svg[inner_start:], True


def remove_element(svg, eid):
    el = _find_element(svg, eid)
    if not el:
        return svg, False
    tag, start, inner_start, open_tag, close = el
    if close is None:
        return svg[:start] + svg[inner_start:], True
    return svg[:start] + svg[svg.index(">", close) + 1:], True


def edit_svg(svg, edits):
    applied, missing = [], []
    for ed in edits or []:
        eid = ed.get("id")
        if not eid:
            missing.append({"id": None, "reason": "edit without id"})
            continue
        if ed.get("remove"):
            svg, ok = remove_element(svg, eid)
        elif "text" in ed:
            svg, ok = replace_text(svg, ed["id"], ed["text"])
        elif "attrs" in ed:
            svg, ok = set_attrs(svg, ed["id"], ed["attrs"])
        else:
            ok = False
        if ok:
            applied.append(eid)
        else:
            matches = sum(row[1] == eid for row in _svg_elements(svg.encode("utf-8")))
            reason = "ambiguous duplicate id" if matches > 1 else "element not found/unsupported"
            missing.append({"id": eid, "reason": reason})
    try:
        ET.fromstring(svg)
    except ET.ParseError as error:
        raise ValueError("Edited SVG did not parse: " + str(error)) from error
    return svg, {"applied": applied, "missing": missing,
                 "preserved_ids": [d["id"] for d in discover_ids(svg)]}


# ---- exports -------------------------------------------------------------- #
_MARKER_ATTRIBUTES = ("marker", "marker-start", "marker-mid", "marker-end")
_MARKER_CSS = re.compile(r"(?:^|[;{])\s*marker(?:-(?:start|mid|end))?\s*:\s*url\s*\(", re.I)
_SVG_NUMBER = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"
_LENGTH = re.compile(r"^\s*(%s)\s*(px|pt|pc|mm|cm|in|q)?\s*$" % _SVG_NUMBER, re.I)
_UNIT_TO_PX = {"px": 1.0, "pt": 96.0 / 72.0, "pc": 16.0,
               "in": 96.0, "cm": 96.0 / 2.54, "mm": 96.0 / 25.4,
               "q": 96.0 / 101.6}


def svg_has_markers(root):
    """Detect marker references in real attributes or CSS declarations."""
    for element in root.iter():
        if any(re.match(r"\s*url\s*\(", element.get(key, ""), re.I)
               for key in _MARKER_ATTRIBUTES):
            return True
        if _MARKER_CSS.search(element.get("style", "")):
            return True
        if element.tag.rsplit("}", 1)[-1] == "style":
            if _MARKER_CSS.search("".join(element.itertext())):
                return True
    return False


def _length_to_px(value):
    match = _LENGTH.match(value or "")
    if not match:
        return None
    unit = (match.group(2) or "px").lower()
    number = float(match.group(1)) * _UNIT_TO_PX[unit]
    return number if math.isfinite(number) and number > 0 else None


def svg_dimensions(root):
    """Return the CSS-pixel dimensions or use a valid positive viewBox."""
    width = _length_to_px(root.get("width"))
    height = _length_to_px(root.get("height"))
    if width is not None and height is not None:
        return width, height
    viewbox = re.split(r"[\s,]+", root.get("viewBox", "").strip())
    if len(viewbox) != 4 or any(not re.fullmatch(_SVG_NUMBER, value) for value in viewbox):
        return None
    origin_x, origin_y, box_width, box_height = map(float, viewbox)
    if not all(map(math.isfinite, (origin_x, origin_y, box_width, box_height))):
        return None
    if box_width <= 0 or box_height <= 0:
        return None
    return width or box_width, height or box_height


def _browser_candidates():
    """Local Chrome/Edge executables, in stable probe order, no network use."""
    found, seen = [], set()

    def add(name, path):
        if path and path not in seen and os.path.isfile(path):
            seen.add(path)
            found.append((name, path))

    for name in ("chromium", "chromium-browser", "google-chrome",
                 "google-chrome-stable", "chrome", "msedge",
                 "microsoft-edge", "microsoft-edge-stable"):
        add(name, shutil.which(name))
    locations = (
        ("ProgramFiles", "Google/Chrome/Application/chrome.exe"),
        ("ProgramFiles(x86)", "Google/Chrome/Application/chrome.exe"),
        ("LOCALAPPDATA", "Google/Chrome/Application/chrome.exe"),
        ("ProgramFiles", "Microsoft/Edge/Application/msedge.exe"),
        ("ProgramFiles(x86)", "Microsoft/Edge/Application/msedge.exe"),
        ("LOCALAPPDATA", "Microsoft/Edge/Application/msedge.exe"),
    )
    for env, relative in locations:
        base = os.environ.get(env)
        if base:
            path = os.path.join(base, *relative.split("/"))
            add(os.path.basename(path), path)
    return found


def discover_renderers():
    found = {}
    for name in ("rsvg-convert", "inkscape", "magick", "convert"):
        p = shutil.which(name)
        if p:
            found[name] = p
    for module in ("cairosvg", "fitz"):
        try:
            __import__(module)
            found[module] = "python-module"
        except (ImportError, OSError):
            continue
    for name in ("chromium", "chromium-browser", "google-chrome",
                 "google-chrome-stable"):
        p = shutil.which(name)
        if p:
            found[name] = p
    for name, path in _browser_candidates():
        found.setdefault(name, path)
    return found


def _browser_render_pdf(svg_bytes, out_pdf, dimensions, info, timeout=30):
    """Offline, CSP-wrapped data-URI SVG -> vector PDF through local Chrome/Edge.

    Mirrors the local neutral browser probe: data URI only, no external
    resources, isolated temporary profile, no shell, finite timeout and the
    browser sandbox left enabled (no --no-sandbox).
    """
    width = max(1, int(round(dimensions[0])))
    height = max(1, int(round(dimensions[1])))
    payload = base64.b64encode(svg_bytes).decode("ascii")
    html = (
        '<!DOCTYPE html><html><head><meta charset="utf-8">'
        '<meta http-equiv="Content-Security-Policy" '
        'content="default-src &#39;none&#39;; img-src data:; '
        'style-src &#39;unsafe-inline&#39;">'
        '<style>@page{size: %dpx %dpx; margin:0} '
        'html,body{margin:0;padding:0}'
        'img{display:block;width:%dpx;height:%dpx}</style></head><body>'
        '<img src="data:image/svg+xml;base64,%s" alt=""></body></html>'
    ) % (width, height, width, height, payload)
    for name, exe in _browser_candidates():
        work = tempfile.mkdtemp(prefix="drawkit_browser_")
        try:
            html_path = os.path.join(work, "preview.html")
            with open(html_path, "w", encoding="utf-8") as handle:
                handle.write(html)
            pdf_path = os.path.join(work, "marker.pdf")
            command = [
                exe, "--headless=new", "--disable-gpu",
                "--no-first-run", "--no-default-browser-check",
                "--disable-background-networking", "--disable-sync",
                "--disable-component-update", "--disable-default-apps",
                "--disable-features=Translate,OptimizationHints,MediaRouter",
                "--host-resolver-rules=MAP * ~NOTFOUND",
                "--user-data-dir=" + os.path.join(work, "profile"),
                "--no-pdf-header-footer",
                "--print-to-pdf=" + pdf_path,
                Path(html_path).as_uri(),
            ]
            proc = subprocess.run(command, capture_output=True, timeout=timeout)
            if proc.returncode == 0 and os.path.isfile(pdf_path) \
                    and os.path.getsize(pdf_path) > 0:
                shutil.copyfile(pdf_path, out_pdf)
                info["notes"].append(
                    "marker SVG rendered through local %s to a vector PDF "
                    "(offline data URI, isolated profile, sandbox enabled)." % name)
                return True
            info["notes"].append("%s marker render failed (exit %s)."
                                 % (name, proc.returncode))
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            info["notes"].append("%s marker render failed: %s" % (name, error))
        finally:
            shutil.rmtree(work, ignore_errors=True)
    return False


def _pdf_to_png(pdf_path, out_png, dimensions, dpi, info):
    """Rasterize a browser-produced vector PDF at a size derived from SVG px."""
    try:
        import fitz
        with fitz.open(pdf_path) as doc:
            page = doc[0]
            target_w = max(1, int(round(dimensions[0] * dpi / 96.0)))
            target_h = max(1, int(round(dimensions[1] * dpi / 96.0)))
            scale_x = target_w / page.rect.width if page.rect.width else 1.0
            scale_y = target_h / page.rect.height if page.rect.height else 1.0
            pixmap = page.get_pixmap(matrix=fitz.Matrix(scale_x, scale_y),
                                     alpha=False)
            pixmap.save(out_png)
        return True
    except (OSError, ImportError, ValueError, RuntimeError) as error:
        info["notes"].append("rasterizing the browser marker PDF failed: %s"
                             % error)
        return False


def export_svg(svg_path, png_path=None, pdf_path=None, dpi=300):
    found = discover_renderers()
    info = {"renderers": list(found.keys()), "png": None, "pdf": None,
            "status": "partial", "notes": [], "marker_svg": False,
            "marker_partial": False, "marker_fidelity": {},
            "marker_renderers": {}, "marker_notes": []}
    try:
        with open(svg_path, "rb") as handle:
            svg_bytes = handle.read()
        svg_root = ET.fromstring(svg_bytes)
    except (OSError, ET.ParseError) as error:
        svg_bytes, svg_root = b"", None
        info["notes"].append("could not read SVG for renderer selection: %s"
                             % error)
    marker_svg = svg_root is not None and svg_has_markers(svg_root)
    dimensions = svg_dimensions(svg_root) if marker_svg else None
    info["marker_svg"] = marker_svg
    if marker_svg:
        info["marker_dimensions_px"] = (
            [round(dimensions[0], 3), round(dimensions[1], 3)]
            if dimensions else None)

    def marker_note(message):
        info["notes"].append(message)
        info["marker_notes"].append(message)

    def marker_preserved(fmt, renderer):
        info["marker_fidelity"][fmt] = "preserved"
        info["marker_renderers"][fmt] = renderer

    if not found:
        info["notes"].append("No SVG renderer discovered (cairosvg, rsvg-convert, "
                             "inkscape, magick, chromium). SVG written; preview absent.")
        return info

    def cairo(out, fmt):
        try:
            import cairosvg
            if fmt == "png":
                cairosvg.svg2png(url=svg_path, write_to=out, dpi=dpi)
            else:
                cairosvg.svg2pdf(url=svg_path, write_to=out)
            return True
        except Exception as ex:  # noqa: BLE001
            info["notes"].append("cairosvg %s failed: %s" % (fmt, ex))
            return False

    def run(cmd):
        try:
            subprocess.run(cmd, check=True, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE)
            return True
        except Exception as ex:  # noqa: BLE001
            info["notes"].append("command failed: %s (%s)" % (cmd[0], ex))
            return False

    def mupdf(out, png):
        if "fitz" not in found:
            return False
        try:
            import fitz
            with fitz.open(svg_path, filetype="svg") as svg_doc:
                if png:
                    svg_doc[0].get_pixmap(dpi=dpi).save(out)
                else:
                    with open(out, "wb") as output:
                        output.write(svg_doc.convert_to_pdf())
            if marker_svg:
                fmt = "png" if png else "pdf"
                info["marker_fidelity"][fmt] = "partial"
                info["marker_partial"] = True
                marker_note(
                    "%s: SVG marker-start/marker-mid/marker-end arrowheads may "
                    "be dropped by the PyMuPDF fallback; the preview is retained "
                    "but marker fidelity is NOT guaranteed (partial)."
                    % fmt.upper())
            else:
                info["notes"].append("PyMuPDF fallback: inspect vector markers, text and clipping in the rendered preview.")
            return True
        except (OSError, ValueError, RuntimeError) as error:
            info["notes"].append("PyMuPDF render failed: " + str(error))
            return False

    def browser_pdf(out):
        if not dimensions:
            marker_note("Browser marker fallback skipped for PDF: SVG width/"
                        "height could not be validated (default CSS px).")
            return False
        if _browser_render_pdf(svg_bytes, out, dimensions, info):
            marker_preserved("pdf", "browser-vector-pdf")
            return True
        return False

    def browser_png(out):
        if not dimensions:
            marker_note("Browser marker fallback skipped for PNG: SVG width/"
                        "height could not be validated (default CSS px).")
            return False
        work = tempfile.mkdtemp(prefix="drawkit_browser_png_")
        try:
            pdf_path = os.path.join(work, "marker.pdf")
            if not _browser_render_pdf(svg_bytes, pdf_path, dimensions, info):
                return False
            if _pdf_to_png(pdf_path, out, dimensions, dpi, info):
                marker_preserved("png", "browser-vector-pdf+fitz-raster")
                return True
            return False
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def to_png(out):
        if marker_svg:
            # Capable marker-aware renderers keep their existing order.
            if "cairosvg" in found and cairo(out, "png"):
                marker_preserved("png", "cairosvg")
                return True
            if "rsvg-convert" in found and run(["rsvg-convert", "-d", str(dpi),
                                                "-p", str(dpi), "-o", out,
                                                svg_path]):
                marker_preserved("png", "rsvg-convert")
                return True
            if "inkscape" in found and run(["inkscape", svg_path,
                                            "--export-type=png",
                                            "--export-dpi=%d" % dpi,
                                            "--export-filename=" + out]):
                marker_preserved("png", "inkscape")
                return True
            if browser_png(out):
                return True
            return mupdf(out, True)
        if "cairosvg" in found and cairo(out, "png"):
            return True
        if "rsvg-convert" in found and run(["rsvg-convert", "-d", str(dpi), "-p",
                                            str(dpi), "-o", out, svg_path]):
            return True
        if "inkscape" in found and run(["inkscape", svg_path, "--export-type=png",
                                        "--export-dpi=%d" % dpi,
                                        "--export-filename=" + out]):
            return True
        if "magick" in found and run(["magick", "-density", str(dpi), svg_path, out]):
            return True
        for br in ("chromium", "chromium-browser", "google-chrome",
                   "google-chrome-stable"):
            if br in found and run([br, "--headless", "--disable-gpu",
                                    "--no-sandbox", "--screenshot=" + out, svg_path]):
                return True
        return mupdf(out, True)

    def to_pdf(out):
        if marker_svg:
            if "cairosvg" in found and cairo(out, "pdf"):
                marker_preserved("pdf", "cairosvg")
                return True
            if "rsvg-convert" in found and run(["rsvg-convert", "-f", "pdf",
                                                "-o", out, svg_path]):
                marker_preserved("pdf", "rsvg-convert")
                return True
            if "inkscape" in found and run(["inkscape", svg_path,
                                            "--export-type=pdf",
                                            "--export-filename=" + out]):
                marker_preserved("pdf", "inkscape")
                return True
            if browser_pdf(out):
                return True
            return mupdf(out, False)
        if "cairosvg" in found and cairo(out, "pdf"):
            return True
        if "rsvg-convert" in found and run(["rsvg-convert", "-f", "pdf", "-o", out,
                                            svg_path]):
            return True
        if "inkscape" in found and run(["inkscape", svg_path, "--export-type=pdf",
                                        "--export-filename=" + out]):
            return True
        return mupdf(out, False)

    if png_path:
        info["png"] = png_path if to_png(png_path) else None
        if not info["png"]:
            info["notes"].append("PNG export failed with all discovered renderers.")
    if pdf_path:
        info["pdf"] = pdf_path if to_pdf(pdf_path) else None
        if not info["pdf"]:
            info["notes"].append("PDF export failed with all discovered renderers.")
    info["status"] = "ok" if ((not png_path or info["png"]) and
                              (not pdf_path or info["pdf"])) else "partial"
    if info["marker_partial"]:
        info["status"] = "partial"
    return info


# ---- result.json assembly ------------------------------------------------- #
def build_result(case_file, values=None, status="ok", validation=None, notes=None,
                 case_id=None):
    values, case = values or {}, {}
    if case_file and os.path.isfile(case_file):
        try:
            with open(case_file, "r", encoding="utf-8") as f:
                case = json.load(f)
        except Exception as ex:  # noqa: BLE001
            notes = (notes or []) + ["could not parse case.json: %s" % ex]
    contract = case.get("output_contract") or {}
    contract = contract if isinstance(contract, dict) else {}
    aliases = {
        "source_svg": values.get("editable_source"),
        "svg": values.get("export_svg"),
        "preview_png": values.get("export_png"),
        "png": values.get("export_png"),
        "preview_pdf": values.get("export_pdf"),
        "pdf": values.get("export_pdf"),
        "evidence_sources": values.get("sources"),
    }
    res = {key: values.get(key, aliases.get(key)) for key in contract}
    for key in ("editable_source", "export_svg", "export_png", "export_pdf"):
        res.setdefault(key, values.get(key))
    res["case_id"] = case_id if case_id is not None else (
        case.get("case_id") or case.get("id") or "")
    res["status"] = status
    res["summary"] = values.get("summary") or ""
    res["sources"] = values.get("sources", case.get("sources", []))
    res["uncertainty"] = values.get("uncertainty", [])
    res["change_record"] = values.get("change_record", [])
    res["validation"] = validation or {}
    res["artifacts"] = values.get("artifacts", {})
    res["export_diagnostics"] = values.get("export_diagnostics", {})
    res["partial_notes"] = notes or []
    res["contract_keys_present"] = sorted(contract.keys())
    missing = [key for key in contract if res[key] is None]
    if missing:
        res["partial_notes"] = res["partial_notes"] + [
            "Unfilled contract fields: " + ", ".join(missing)]
        if status == "ok":
            res["status"] = "partial"
    return res


# ---- CLI ------------------------------------------------------------------ #
def _write(path, text, newline=None):
    d = os.path.dirname(os.path.abspath(path))
    if d:
        os.makedirs(d, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline=newline) as f:
        f.write(text)


def _load(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def cmd_validate(a):
    rep = validate(_load(a.spec))
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0 if rep["ok"] else 2


def cmd_render(a):
    spec = _load(a.spec)
    rep = validate(spec)
    svg, info = render_svg(spec)
    _write(a.svg, svg)
    artifacts = {"editable_source": a.svg, "export_svg": a.svg}
    exports = {}
    if a.case and a.result and not a.png and not a.pdf:
        a.png = os.path.splitext(a.svg)[0] + ".png"
    if a.png or a.pdf:
        exports = export_svg(a.svg, a.png, a.pdf, dpi=a.dpi)
        if exports.get("png"):
            artifacts["export_png"] = exports["png"]
        if exports.get("pdf"):
            artifacts["export_pdf"] = exports["pdf"]
    status = a.status
    notes = list(a.note or [])
    if not rep["ok"]:
        status = "partial"
        notes.append("validation reported %d error(s)" % rep["errors"])
    if a.png and not exports.get("png"):
        status = "partial" if status == "ok" else status
        notes.append("PNG preview missing")
    if a.pdf and not exports.get("pdf"):
        status = "partial" if status == "ok" else status
        notes.append("PDF preview missing")
    if exports.get("marker_partial"):
        status = "partial" if status == "ok" else status
        for message in exports.get("marker_notes") or []:
            if message not in notes:
                notes.append(message)
    if a.case and a.result:
        values = {"editable_source": a.svg, "export_svg": a.svg,
                  "export_png": artifacts.get("export_png"),
                  "export_pdf": artifacts.get("export_pdf"),
                  "artifacts": artifacts,
                  "export_diagnostics": exports,
                  "summary": a.summary or "",
                  "sources": spec.get("sources", []),
                  "uncertainty": spec.get("uncertainty", []),
                  "change_record": [{"action": "render", "tool": "drawkit.py",
                                     "version": VERSION}]}
        res = build_result(a.case, values, status=status, validation=rep,
                           notes=notes)
        _write(a.result, json.dumps(res, ensure_ascii=False, indent=2))
    print(json.dumps({"status": status, "svg": a.svg, "info": info,
                      "validation": rep, "exports": exports, "notes": notes},
                     ensure_ascii=False, indent=2))
    return 0 if status == "ok" else (2 if status == "failed" else 1)


def cmd_edit(a):
    with open(a.source, "r", encoding="utf-8", newline="") as f:
        svg = f.read()
    edits = _load(a.edits)
    if not isinstance(edits, list):
        edits = edits.get("edits", [])
    new_svg, rep = edit_svg(svg, edits)
    if not a.dry_run:
        _write(a.out, new_svg, newline="")
    print(json.dumps({"out": None if a.dry_run else a.out, "edits": rep},
                     ensure_ascii=False, indent=2))
    return 0 if not rep["missing"] else 1


def cmd_inspect(a):
    if a.path.endswith(".svg"):
        with open(a.path, "r", encoding="utf-8") as f:
            svg = f.read()
        print(json.dumps({"kind": "svg", "ids": discover_ids(svg),
                          "bytes": len(svg.encode("utf-8")),
                          "text_elements": len(re.findall(r"<text\b", svg))},
                         ensure_ascii=False, indent=2))
    else:
        obj = _load(a.path)
        print(json.dumps({"top_keys": sorted(obj.keys()),
                          "case_id": obj.get("case_id") or obj.get("id"),
                          "output_contract": obj.get("output_contract")},
                         ensure_ascii=False, indent=2))
    return 0


def cmd_selftest(a):
    rep = validate(_demo_spec())
    svg, info = render_svg(_demo_spec())
    tmp = tempfile.mkdtemp(prefix="drawkit_selftest_")
    p = os.path.join(tmp, "demo.svg")
    _write(p, svg)
    with open(p, encoding="utf-8") as f:
        back = f.read()
    checks = {
        "validate_ok": rep["ok"],
        "has_text": "<text" in back,
        "has_layers": all('id="layer-%s"' % x in back
                          for x in ("nodes", "edges", "legend", "citations")),
        "text_is_text": "<tspan" in back,
        "ids_discoverable": any(d["id"] == "text-B" for d in discover_ids(back)),
    }
    edited, erep = edit_svg(back, [{"id": "text-B", "text": "Renamed process"}])
    checks["edit_applied"] = "Renamed process" in edited
    checks["edit_preserved"] = all('id="%s"' % x in edited
                                   for x in ("node-A", "node-C", "text-A"))
    ok = all(checks.values())
    print(json.dumps({"selftest": "pass" if ok else "fail", "checks": checks,
                      "tmp": tmp, "info": info, "edit_missing": erep["missing"]},
                     ensure_ascii=False, indent=2))
    return 0 if ok else 1


def _demo_spec():
    return {
        "title": "drawkit self-test (synthetic demo)", "kind": "relationship",
        "require_evidence": True,
        "nodes": [
            {"id": "A", "label": "Source entity", "type": "source", "evidence": "C1"},
            {"id": "B", "label": "Process node", "type": "process", "evidence": "C1"},
            {"id": "C", "label": "Downstream result", "type": "result",
             "evidence": "C2"},
        ],
        "edges": [
            {"id": "E1", "from": "A", "to": "B", "rel": "activation",
             "label": "promotes", "evidence": "C1"},
            {"id": "E2", "from": "B", "to": "C", "rel": "sequence",
             "label": "then", "evidence": "C2"},
            {"id": "E3", "from": "C", "to": "B", "rel": "feedback",
             "evidence": "C2"},
        ],
        "legend": [{"rel": "activation", "text": "promotes"},
                   {"rel": "sequence", "text": "ordered step"},
                   {"rel": "feedback", "text": "feedback"}],
        "citations": [{"id": "C1", "text": "Synthetic demo source 1"},
                      {"id": "C2", "text": "Synthetic demo source 2"}],
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description="drawkit.py v%s" % VERSION)
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("validate")
    p.add_argument("spec")
    p.set_defaults(func=cmd_validate)
    p = sub.add_parser("render")
    p.add_argument("spec")
    p.add_argument("--svg", required=True)
    p.add_argument("--png")
    p.add_argument("--pdf")
    p.add_argument("--dpi", type=int, default=300)
    p.add_argument("--case")
    p.add_argument("--result")
    p.add_argument("--status", default="ok", choices=["ok", "partial", "failed"])
    p.add_argument("--summary")
    p.add_argument("--note", action="append")
    p.set_defaults(func=cmd_render)
    p = sub.add_parser("edit")
    p.add_argument("source")
    p.add_argument("edits")
    p.add_argument("out")
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(func=cmd_edit)
    p = sub.add_parser("inspect")
    p.add_argument("path")
    p.set_defaults(func=cmd_inspect)
    p = sub.add_parser("selftest")
    p.set_defaults(func=cmd_selftest)
    a = ap.parse_args(argv)
    if not getattr(a, "func", None):
        ap.print_help()
        return 2
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main())
