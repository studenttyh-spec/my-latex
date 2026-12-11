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
import copy
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from xml.sax.saxutils import escape, unescape
from xml.etree import ElementTree as ET
from xml.parsers import expat

from routing import detour_path, hits_route, path_points, route_detour

VERSION = "1.2.0"
FLOW = {"activation", "inhibition", "sequence", "transport", "flow",
        "modification", "binding", "causal", "promotion"}
ALLOWED = FLOW | {"containment", "feedback", "association"}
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
        pad = 14.0
        label = g.get("label")
        r = g.get("rect")
        if r and len(r) >= 4:
            gx, gy, gw, gh = float(r[0]), float(r[1]), float(r[2]), float(r[3])
        else:
            gx = min(n["_x"] for n in mem) - pad
            gw = max(n["_x"] + n["_w"] for n in mem) + pad - gx
        # Wrap the heading to the measured panel width and reserve enough top
        # band for every wrapped line. A single-line heading keeps the historic
        # 24px head, so short-label drawings are unchanged.
        label_lines = wrap_text(label, 11, max(40.0, gw - 16.0)) if label else []
        head = 6.0 if not label else (24.0 + 13.0 * (len(label_lines) - 1))
        if not (r and len(r) >= 4):
            gy = min(n["_y"] for n in mem) - pad - head
            gh = max(n["_y"] + n["_h"] for n in mem) + pad - gy
        gg = dict(g)
        gg.update({"_x": gx, "_y": gy, "_w": gw, "_h": gh,
                   "_label_lines": label_lines, "_head": head})
        groups.append(gg)
    return groups, content_w, content_h, y0


def _issue(code, sev, msg, ref=None):
    return {"code": code, "severity": sev, "message": msg, "ref": ref}


# ---- v2 source/encoding evidence checks ----------------------------------- #
# An evidence value counts as a citation reference only when the *whole* value
# (or a compact ;/,/space separated list) is ID-shaped, e.g. "S1" or "S1; S2",
# AND its letter stem matches a declared citation (S1/S2 -> "S9" is flagged,
# while prose and unrelated tokens such as "pH7" are left alone). Free-text
# anchors like "fixtures/source.md, Study design" stay prose, which keeps the
# legacy correct graphs working unchanged.
_ID_REF = re.compile(r"[A-Za-z]+\d+")
_ID_STEM = re.compile(r"[A-Za-z]+")


def _stem(token):
    m = _ID_STEM.match(str(token))
    return m.group(0).lower() if m else ""


def _evidence_refs(value, stems):
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        toks = [str(v).strip() for v in value if str(v).strip()]
    elif isinstance(value, str):
        raw = value.strip()
        if not raw:
            return []
        toks = [p.strip() for p in re.split(r"[;,]", raw) if p.strip()]
        if len(toks) <= 1:
            toks = [p for p in raw.split() if p]
    else:
        return []
    if toks and all(_ID_REF.fullmatch(t) for t in toks):
        return [t for t in toks if _stem(t) in stems]
    return []


_NAMED_COLORS = {
    "white": "#ffffff", "black": "#000000", "red": "#ff0000",
    "green": "#008000", "lime": "#00ff00", "blue": "#0000ff",
    "gray": "#808080", "grey": "#808080", "yellow": "#ffff00",
    "orange": "#ffa500", "purple": "#800080", "pink": "#ffc0cb",
    "brown": "#a52a2a", "cyan": "#00ffff", "aqua": "#00ffff",
    "magenta": "#ff00ff", "fuchsia": "#ff00ff", "navy": "#000080",
    "teal": "#008080", "olive": "#808000", "maroon": "#800000",
    "silver": "#c0c0c0", "lightblue": "#add8e6", "lightgray": "#d3d3d3",
    "lightgrey": "#d3d3d3",
}


def _norm_color(value):
    """Return lowercase #rrggbb for a valid CSS colour, otherwise None.

    Non-colour encoding values (category words, sizes, gradient names) return
    None and are left alone, so unrelated encodings are never disturbed.
    """
    if not isinstance(value, str):
        return None
    v = value.strip().lower()
    if not v:
        return None
    if v in _NAMED_COLORS:
        return _NAMED_COLORS[v]
    m = re.fullmatch(r"#([0-9a-f]{3})", v)
    if m:
        return "#" + "".join(ch * 2 for ch in m.group(1))
    m = re.fullmatch(r"#([0-9a-f]{6})(?:[0-9a-f]{2})?", v)
    if m:
        return "#" + m.group(1)
    m = re.fullmatch(
        r"rgba?\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*"
        r"(?:,\s*[\d.]+\s*)?\)", v)
    if m:
        rgb = [max(0, min(255, int(x))) for x in m.groups()[:3]]
        return "#%02x%02x%02x" % tuple(rgb)
    return None


def _node_fill(n):
    """The fill actually drawn for a node (explicit, else type default)."""
    return n.get("fill") or FILL.get(n.get("type", "entity"), "#eef2f7")


def _check_evidence(issues, ev, ref, kind, citation_mode, cite_text, stems,
                    req, warn_code):
    """Require ID-shaped citations to resolve to a real nonempty source."""
    tag = "%s '%s'" % (kind, ref)
    code = "E_%s_CITATION" % kind.upper()
    if not ev:
        if req:
            severity = "error" if citation_mode else "warning"
            issues.append(_issue(code if citation_mode else warn_code, severity,
                                 "%s missing evidence/source" % tag, ref))
        return
    if citation_mode:
        for token in _evidence_refs(ev, stems):
            if token not in cite_text:
                issues.append(_issue(code, "error",
                                     "%s cites unknown citation id '%s'"
                                     % (tag, token), ref))
            elif not cite_text[token]:
                issues.append(_issue(code, "error",
                                     "%s cites citation '%s' with no source text"
                                     % (tag, token), ref))


def _drawn_shape_colors(svg):
    root = ET.fromstring(svg)
    colors = set()
    marks = {"rect", "ellipse", "polygon"}
    for layer_id in ("layer-nodes", "layer-groups"):
        layer = root.find(f".//*[@id='{layer_id}']")
        if layer is None:
            continue
        for shape in layer.iter():
            if shape.tag.rsplit("}", 1)[-1] in marks:
                colors.update(_norm_color(shape.get(key)) for key in ("fill", "stroke"))
    return colors


def _planned_shape_colors(nodes, groups):
    colors = set()
    group_strokes = {}
    for group in groups:
        colors.add(_norm_color(group.get("fill", "#fbfcfe")))
        colors.add(_norm_color(group.get("stroke", "#cbd5e1")))
        for identifier in group.get("nodes") or []:
            group_strokes[identifier] = group.get("stroke")
    for node in nodes:
        colors.add(_norm_color(_node_fill(node)))
        stroke = node.get("stroke") or group_strokes.get(node.get("id")) or "#4a5568"
        colors.add(_norm_color(stroke))
    return colors


def validate(spec, svg=None):
    issues = []
    nodes, edges = spec.get("nodes"), spec.get("edges")
    nodes = nodes if isinstance(nodes, list) else []
    edges = edges if isinstance(edges, list) else []
    groups = spec.get("groups") or []
    citations = spec.get("citations") or []
    req = bool(spec.get("require_evidence", False))
    cite_text = {}
    for c in citations:
        if isinstance(c, dict) and c.get("id"):
            txt = c.get("text")
            cite_text[str(c["id"])] = "" if txt is None else str(txt).strip()
        elif isinstance(c, str):
            m = re.match(r"\s*([A-Za-z]+\d+)\b\s*[:\-]?\s*(.*)", c)
            if m:
                cite_text[m.group(1)] = m.group(2).strip()
    citation_mode = bool(cite_text)
    citation_stems = set(_stem(cid) for cid in cite_text)
    citation_stems.discard("")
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
        _check_evidence(issues, n.get("evidence"), nid, "node", citation_mode,
                        cite_text, citation_stems, req, "W_NODE_EVIDENCE")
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
        _check_evidence(issues, e.get("evidence"), eid, "edge", citation_mode,
                        cite_text, citation_stems, req, "W_EDGE_EVIDENCE")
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
    visible_groups = layout(spec)[0] if nodes else []
    if svg is None:
        placed_colors = _planned_shape_colors(nodes, visible_groups)
    else:
        try:
            placed_colors = _drawn_shape_colors(svg)
        except ET.ParseError as exc:
            placed_colors = set()
            issues.append(_issue("E_SVG_PARSE", "error", str(exc)))
    # Explicit colour encodings must describe marks that are actually drawn.
    # Only declared colours are checked (decoration need not be declared), and
    # inspect fills and outlines on nodes and panels.
    meaning = {}
    for enc in spec.get("encodings") or []:
        if not isinstance(enc, dict):
            continue
        norm = _norm_color(enc.get("value"))
        if not norm:
            continue
        label = str(enc.get("label", "")).strip()
        if label:
            meaning.setdefault(norm, set()).add(label)
        if norm not in placed_colors:
            issues.append(_issue("E_ENCODING_UNUSED", "error",
                                 "declared colour '%s'%s does not appear in any "
                                 "placed node or panel" % (
                                     enc.get("value"),
                                     " (%s)" % label if label else ""),
                                 enc.get("value")))
    for norm, labels in sorted(meaning.items()):
        if len(labels) > 1:
            issues.append(_issue("E_ENCODING_CONFLICT", "error",
                                 "colour %s is declared with conflicting meanings: "
                                 "%s" % (norm, "; ".join(sorted(labels))), norm))
    if nodes:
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
    if svg is not None:
        _check_graph_geometry(spec, svg, issues)
    errs = [i for i in issues if i["severity"] == "error"]
    return {"ok": not errs, "errors": len(errs), "warnings": len(issues) - len(errs),
            "issues": issues,
            "counts": {"nodes": len(nodes), "edges": len(edges),
                       "groups": len(groups), "citations": len(citations)}}


def _node_bounds(element):
    """Read the outer shape of a generated node group."""
    shape = next((child for child in element
                  if child.tag.rsplit("}", 1)[-1] in {"rect", "ellipse", "polygon"}), None)
    if shape is None:
        return None
    kind = shape.tag.rsplit("}", 1)[-1]
    if kind == "rect":
        return tuple(float(shape.get(key)) for key in ("x", "y", "width", "height"))
    if kind == "ellipse":
        cx, cy, rx, ry = (float(shape.get(key)) for key in ("cx", "cy", "rx", "ry"))
        return cx - rx, cy - ry, 2 * rx, 2 * ry
    if kind == "polygon":
        coords = [tuple(map(float, pair.split(","))) for pair in shape.get("points", "").split()]
        if coords:
            xs, ys = zip(*coords)
            return min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)
    return None


def _check_graph_geometry(spec, svg, issues):
    try:
        elements = {node.get("id"): node for node in ET.fromstring(svg).iter() if node.get("id")}
    except ET.ParseError:
        return
    boxes = {}
    for node in spec.get("nodes", []):
        if "id" not in node:
            continue
        element = elements.get("node-" + str(node["id"]))
        if element is not None:
            box = _node_bounds(element)
            if box:
                boxes[node["id"]] = box
        if node["id"] not in boxes:
            issues.append(_issue("E_SVG_MISSING_NODE", "error", "Missing editable node", node["id"]))

    def near(box, coordinate):
        if box is None:
            return False
        x, y, w, h = box
        px, py = coordinate
        return x - 4 <= px <= x + w + 4 and y - 4 <= py <= y + h + 4

    for edge in spec.get("edges", []):
        if edge.get("rel") == "containment" and not spec.get("draw_containment"):
            continue
        source, target = edge.get("from"), edge.get("to")
        eid = edge.get("id") or "%s->%s" % (source, target)
        element = elements.get("edge-" + str(eid))
        points = path_points(element.get("d")) if element is not None else None
        if not points:
            issues.append(_issue("E_SVG_EDGE_GEOMETRY", "error", "Missing or unreadable editable connector", eid))
            continue
        if not near(boxes.get(source), points[0]) or not near(boxes.get(target), points[-1]):
            issues.append(_issue("E_SVG_EDGE_DIRECTION", "error", "Connector misses its declared endpoints", eid))
        blockers = [nid for nid, box in boxes.items()
                    if nid not in (source, target) and hits_route(points, box)]
        if blockers:
            issues.append(_issue("E_SVG_BLOCKED_EDGE", "error",
                                 "Connector intersects " + ", ".join(map(str, blockers)), eid))

    if "story" not in spec:
        return
    story = spec["story"]
    if not isinstance(story, dict):
        issues.append(_issue("E_STORY_FIELDS", "error", "Story must name the four beats"))
        return
    roles = ("question", "method", "result", "conclusion")
    ids = [story.get(role) for role in roles]
    if not all(isinstance(nid, str) and nid in boxes for nid in ids) or len(set(ids)) != 4:
        issues.append(_issue("E_STORY_FIELDS", "error", "Use four distinct, editable nodes for the story roles"))
        return
    direction = story.get("direction", "left-to-right")
    axes = {"left-to-right": 0, "top-to-bottom": 1}
    if direction not in axes:
        issues.append(_issue("E_STORY_DIRECTION", "error", "Specify left-to-right or top-to-bottom"))
        return
    axis = axes[direction]
    centers = [boxes[nid][axis] + boxes[nid][axis + 2] / 2 for nid in ids]
    if any(a >= b for a, b in zip(centers, centers[1:])):
        issues.append(_issue("E_STORY_ORDER", "error",
                             "The question, method, result and conclusion are out of the declared reading order"))


    if story.get("require_links"):
        routed = {
            (edge.get("from"), edge.get("to"))
            for edge in spec.get("edges", [])
            if edge.get("rel") in {"sequence", "flow", "causal"}
            and "edge-" + str(edge.get("id") or "%s->%s" % (edge.get("from"), edge.get("to"))) in elements
        }
        for source, target in zip(ids, ids[1:]):
            if (source, target) not in routed:
                issues.append(_issue("E_STORY_LINK", "error",
                                     "Missing forward connector between story panels",
                                     f"{source}->{target}"))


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


def _edge_label_svg(out, label, lab, a=None, b=None):
    """Draw an edge label, keeping it clear of the flanking node boxes.

    In a tight horizontal corridor a wide label would otherwise spill over both
    node boxes. Wrap it to the measured gap and stack the lines; when even that
    cannot fit (gap closed, or one unbreakable token wider than the gap) return
    False so the caller can record an actionable partial instead of silently
    claiming a clean render. A single short line keeps the historical drawing.
    """
    fits = True
    if a is not None and b is not None:
        ax = a["_x"] + a["_w"] / 2.0
        ay = a["_y"] + a["_h"] / 2.0
        bx = b["_x"] + b["_w"] / 2.0
        by = b["_y"] + b["_h"] / 2.0
        # Only the horizontal corridor can squeeze a label into the flanking
        # node boxes; a stacked (vertical) route leaves the lane clear.
        if abs(bx - ax) >= abs(by - ay) and bx != ax:
            left, right = (a, b) if bx > ax else (b, a)
            gap = right["_x"] - (left["_x"] + left["_w"])
            if est_width(label, 10.5) <= gap:
                _edge_label_one(out, label, lab)
                return True
            avail = gap - 7.0
            if avail >= 16.0:
                lines = wrap_text(label, 10.5, avail)
                if len(lines) > 1 and \
                        max(est_width(x, 10.5) for x in lines) <= avail:
                    _edge_label_lines(out, lines, lab)
                    return True
            # Corridor too tight to place the label clear of both boxes: keep
            # it visible but tell the caller, so the run is partial rather than
            # silently claiming a clean render.
            _edge_label_one(out, label, lab)
            return False
    _edge_label_one(out, label, lab)
    return fits


def _edge_label_one(out, label, lab):
    label_w = est_width(label, 10.5) + 7
    out.append('<rect x="%.1f" y="%.1f" width="%.1f" height="13" rx="3" '
               'fill="#ffffff"/>' % (lab[0] - label_w / 2, lab[1] - 14, label_w))
    out.append('<text class="edge-label" x="%.1f" y="%.1f" font-size="10.5" '
               'text-anchor="middle" fill="#374151">%s</text>'
               % (lab[0], lab[1] - 4, esc(label)))
    return True


def _edge_label_lines(out, lines, lab):
    line_h = 12.5
    label_w = max(est_width(x, 10.5) for x in lines) + 7
    top = lab[1] - 4 - (len(lines) - 1) * line_h
    out.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" rx="3" '
               'fill="#ffffff"/>'
               % (lab[0] - label_w / 2, top - 10, label_w,
                  (len(lines) - 1) * line_h + 13))
    out.append('<text class="edge-label" x="%.1f" y="%.1f" font-size="10.5" '
               'text-anchor="middle" fill="#374151">' % (lab[0], top))
    for i, ln in enumerate(lines):
        out.append('<tspan x="%.1f" dy="%.1f">%s</tspan>'
                   % (lab[0], 0 if i == 0 else line_h, esc(ln)))
    out.append('</text>')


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
        routes[id(edge)] = (line, label, bool(detour))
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
            gid = esc(g.get("id", "g"))
            lines = g.get("_label_lines") or [str(g["label"])]
            lx, ly = g["_x"] + 8, g["_y"] + 16
            if len(lines) <= 1:
                L.append('<text id="group-label-%s" x="%.1f" y="%.1f" font-size="11" '
                         'font-weight="bold" fill="#475569">%s</text>'
                         % (gid, lx, ly, esc(g["label"])))
            else:
                L.append('<text id="group-label-%s" x="%.1f" y="%.1f" font-size="11" '
                         'font-weight="bold" fill="#475569">' % (gid, lx, ly))
                for i, ln in enumerate(lines):
                    L.append('<tspan x="%.1f" dy="%.1f">%s</tspan>'
                             % (lx, 0 if i == 0 else 13, esc(ln)))
                L.append('</text>')
        L.append('</g>')
    L.append('</g>')
    L.append('<g id="layer-edges">')
    drawn_edges = []
    label_issues = []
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
            ends = (None, None)
        else:
            d, lab, detour = routes[id(e)]
            ends = (None, None) if detour else (a, b)
        dashattr = ' stroke-dasharray="%s"' % dash if dash else ""
        eid = e.get("id") or "%s->%s" % (e["from"], e["to"])
        drawn_edges.append(eid)
        # Keep the editable path id="edge-X" but wrap every code-owned visual
        # for this edge (path, arrow terminal, backing rect, label text) in a
        # stable identifiable parent. Removing edge-X can then drop the whole
        # component without touching sibling edges or neighbouring source text.
        L.append('<g id="edgegroup-%s" class="edge-group" data-edge="%s">'
                 % (esc(re.sub(r"[^A-Za-z0-9_.-]", "_", eid)), esc(eid)))
        L.append('<path id="edge-%s" class="edge rel-%s" d="%s" fill="none" '
                 'stroke="%s" stroke-width="%.1f"%s data-evidence="%s"><title>%s'
                 '</title></path>'
                 % (esc(eid), esc(rel), d, color, 2.4 if e.get("emphasis") else 1.8,
                    dashattr, esc(e.get("evidence", "")),
                    esc("%s: %s" % (rel, e.get("label", "")))))
        L.append(_terminal(kind, color, d))
        if e.get("label"):
            if not _edge_label_svg(L, e["label"], lab, ends[0], ends[1]):
                gap = max(b["_x"] - (a["_x"] + a["_w"]),
                          a["_x"] - (b["_x"] + b["_w"])) \
                    if a is not b else 0.0
                label_issues.append(
                    "edge '%s' label '%s' does not fit the %.0fpx corridor "
                    "between '%s' and '%s'; shorten it or give the nodes more "
                    "horizontal space (label drawn at its default position)"
                    % (eid, e.get("label"), gap, e.get("from"), e.get("to")))
        L.append('</g>')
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
    if label_issues:
        info["label_issues"] = label_issues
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
    # Removing a generated logical edge should drop its whole code-owned
    # component (path + terminal + label), not leave orphaned siblings. For an
    # external/legacy SVG without a code-owned parent this stays a single-id
    # removal, exactly as before.
    target = _edge_ownership(svg, eid)["group"] or eid
    el = _find_element(svg, target)
    if not el:
        return svg, False
    tag, start, inner_start, open_tag, close = el
    if close is None:
        return svg[:start] + svg[inner_start:], True
    return svg[:start] + svg[svg.index(">", close) + 1:], True


def _edge_ownership(svg, eid):
    """Classify an editable id for safe component removal.

    Returns a dict with ``group`` (the id of the <g class="edge-group"> that
    owns a generated edge), ``edge_id`` (the logical edge id whose metadata
    record may be pruned) and ``code_owned`` (True only when drawkit clearly
    generated the whole visual component). External/legacy SVGs without those
    markers yield ``code_owned=False`` so the caller keeps the historical
    single-element behaviour and reports the ambiguity instead of claiming a
    component was removed.
    """
    result = {"group": None, "edge_id": None, "code_owned": False}
    try:
        root = ET.fromstring(svg)
    except ET.ParseError:
        return result

    def is_group(el):
        cls = (el.get("class") or "").split()
        return "edge-group" in cls or el.get("data-edge") is not None

    parents, target = {}, None
    for node in root.iter():
        for child in node:
            parents[child] = node
        if target is None and node.get("id") == eid:
            target = node
    if target is None:
        return result
    if is_group(target):
        result.update(group=target.get("id"), edge_id=target.get("data-edge"),
                      code_owned=True)
        return result
    node = target
    while node in parents:
        node = parents[node]
        if is_group(node):
            result.update(group=node.get("id"), edge_id=node.get("data-edge"),
                          code_owned=True)
            break
    if result["edge_id"] is None:
        tid = target.get("id") or ""
        if tid.startswith("edge-"):
            result["edge_id"] = tid[len("edge-"):]
    return result


def _prune_metadata_edge(svg, edge_id):
    """Best-effort removal of a stale code-owned edge id from <metadata>.

    Only drawkit's own metadata JSON is touched; absent/foreign metadata is left
    byte-identical so external SVGs stay intact. Never raises.
    """
    m = re.search(r"<metadata>(.*?)</metadata>", svg, re.S)
    if not m:
        return svg, False
    try:
        raw = unescape(m.group(1), {"&quot;": '"', "&apos;": "'"})
        meta = json.loads(raw)
    except (ValueError, TypeError):
        return svg, False
    if not isinstance(meta, dict) or meta.get("generator") != "drawkit.py":
        return svg, False
    ids = meta.get("edge_ids")
    if not isinstance(ids, list) or edge_id not in ids:
        return svg, False
    meta["edge_ids"] = [x for x in ids if x != edge_id]
    return svg[:m.start(1)] + esc(json.dumps(meta, ensure_ascii=False)) \
        + svg[m.end(1):], True


def edit_svg(svg, edits):
    applied, missing = [], []
    components_removed, ambiguous, notes = [], [], []
    for ed in edits or []:
        eid = ed.get("id")
        if not eid:
            missing.append({"id": None, "reason": "edit without id"})
            continue
        if ed.get("remove"):
            own = _edge_ownership(svg, eid)
            svg, ok = remove_element(svg, own["group"] or eid)
            if ok:
                if own["edge_id"]:
                    svg, _ = _prune_metadata_edge(svg, own["edge_id"])
                if own["code_owned"]:
                    components_removed.append(eid)
                elif own["edge_id"]:
                    ambiguous.append(eid)
                    notes.append(
                        "remove '%s': removed only the matching element; no "
                        "code-owned edge group was found, so ownership of its "
                        "terminal/label/metadata record is ambiguous (external/"
                        "legacy SVG)." % eid)
        elif "text" in ed:
            svg, ok = replace_text(svg, ed["id"], ed["text"])
        elif "attrs" in ed:
            svg, ok = set_attrs(svg, ed["id"], ed["attrs"])
        else:
            ok = False
        (applied if ok else missing).append(
            eid if ok else {"id": eid, "reason": "element not found/unsupported"})
    try:
        ET.fromstring(svg)
    except ET.ParseError as error:
        raise ValueError("Edited SVG did not parse: " + str(error)) from error
    report = {"applied": applied, "missing": missing,
              "preserved_ids": [d["id"] for d in discover_ids(svg)]}
    if components_removed:
        report["components_removed"] = components_removed
    if ambiguous:
        report["ambiguous_removals"] = ambiguous
        report["notes"] = notes
    return svg, report


# ---- exports -------------------------------------------------------------- #
def discover_renderers():
    found = {}
    for name in ("rsvg-convert", "inkscape", "magick"):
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
    return found


def export_svg(svg_path, png_path=None, pdf_path=None, dpi=300):
    found = discover_renderers()
    info = {"renderers": list(found.keys()), "png": None, "pdf": None,
            "status": "partial", "notes": []}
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
            info["notes"].append("PyMuPDF fallback: inspect vector markers, text and clipping in the rendered preview.")
            return True
        except (OSError, ValueError, RuntimeError) as error:
            info["notes"].append("PyMuPDF render failed: " + str(error))
            return False

    def to_png(out):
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
    # Assemble every generated value before judging completeness, so a contract
    # that explicitly names status/case_id/summary/validation/change_record/...
    # is served from the real value instead of being misreported as unfilled.
    # Existing aliases and older contracts are preserved; the contract's own
    # description strings are never copied into output values.
    res["case_id"] = case_id if case_id is not None else (
        case.get("case_id") or case.get("id") or "")
    res["status"] = status
    res.setdefault("summary", values.get("summary", ""))
    if res.get("summary") is None:
        res["summary"] = ""
    res["sources"] = values.get("sources", case.get("sources", []))
    res["uncertainty"] = values.get("uncertainty", [])
    res["change_record"] = values.get("change_record", [])
    res["validation"] = validation or {}
    res["artifacts"] = values.get("artifacts", {})
    res["contract_keys_present"] = sorted(contract.keys())
    # Only genuinely unfilled declared fields (unknown keys that received no
    # value) keep the run partial; the generated fields above now hold concrete
    # values and are therefore considered filled.
    res["partial_notes"] = notes or []
    missing = [key for key in contract if res.get(key) is None]
    if missing:
        notes = (notes or []) + ["Unfilled contract fields: " + ", ".join(missing)]
        if res["status"] == "ok":
            res["status"] = "partial"
    res["partial_notes"] = notes or []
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
    svg, info = render_svg(spec)
    rep = validate(spec, svg=svg)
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
    if a.case and a.result:
        values = {"editable_source": a.svg, "export_svg": a.svg,
                  "export_png": artifacts.get("export_png"),
                  "export_pdf": artifacts.get("export_pdf"),
                  "artifacts": artifacts, "summary": a.summary or "",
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
    # Removing a generated logical edge drops its whole code-owned component.
    rm_svg, rrep = edit_svg(back, [{"id": "edge-E2", "remove": True}])
    checks["edge_group_removed"] = ("edge-E2" not in rm_svg
                                    and "edgegroup-E2" not in rm_svg)
    checks["edge_sibling_kept"] = ('id="edge-E1"' in rm_svg
                                   and 'id="edge-E3"' in rm_svg)
    checks["edge_text_kept"] = 'id="text-A"' in rm_svg
    checks["edge_component_reported"] = (
        rrep.get("components_removed") == ["edge-E2"]
        and not rrep.get("ambiguous_removals"))
    checks["edge_metadata_pruned"] = "E2" not in rm_svg
    # External/legacy SVG: single-id behaviour, ambiguity reported honestly.
    legacy = ('<svg xmlns="http://www.w3.org/2000/svg">'
              '<path id="edge-X" d="M 0 0 L 10 0"/></svg>')
    leg_svg, lrep = edit_svg(legacy, [{"id": "edge-X", "remove": True}])
    checks["legacy_single_removed"] = 'id="edge-X"' not in leg_svg
    checks["legacy_ambiguous_reported"] = (
        lrep.get("ambiguous_removals") == ["edge-X"]
        and not lrep.get("components_removed"))
    # A long panel heading wraps to the panel width instead of clipping.
    long_spec = {"title": "T", "nodes": [
        {"id": "A", "label": "A", "type": "source"},
        {"id": "B", "label": "B", "type": "result"}],
        "groups": [{"id": "P", "nodes": ["A"], "label":
                    "A very long panel heading that must wrap across several "
                    "lines inside the measured frame"}]}
    long_svg, _ = render_svg(long_spec)
    pstart = long_svg.find('id="group-label-P"')
    pend = long_svg.find("</text>", pstart)
    checks["panel_heading_wrapped"] = (
        pstart >= 0 and long_svg[pstart:pend].count("<tspan") >= 2)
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
