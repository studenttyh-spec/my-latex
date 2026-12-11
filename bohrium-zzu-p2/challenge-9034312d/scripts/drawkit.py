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
from xml.sax.saxutils import escape
from xml.etree import ElementTree as ET
from xml.parsers import expat

VERSION = "1.2.0"
# Specs that use none of the optional port/step fields keep this metadata version
# so untouched generic demos render byte-identically to the first release.
LEGACY_META_VERSION = "1.1.0"
FLOW = {"activation", "inhibition", "sequence", "transport", "flow",
        "modification", "binding", "causal", "promotion"}
ALLOWED = FLOW | {"containment", "feedback", "association"}
# Optional node port directions. "both" allows flow in either direction.
PORT_DIRECTIONS = ("in", "out", "both")
# port direction that may leave / receive a stream
_OUT_DIRS = ("out", "both")
_IN_DIRS = ("in", "both")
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


def _hashable(value):
    """Best-effort hashable token so malformed port ids cannot crash checks."""
    try:
        hash(value)
    except TypeError:
        return ("<unhashable>", repr(value))
    return value


def _edge_identity(e):
    """Stable duplicate identity: ordered pair, relation and exact port ids.

    Two edges between the same nodes are only the same edge when they also use
    the same declared ``from_port``/``to_port``; distinct declared ports are
    therefore treated as distinct parallel edges instead of duplicates.
    """
    return (_hashable(e.get("from")), _hashable(e.get("to")),
            _hashable(e.get("rel")), _hashable(e.get("from_port")),
            _hashable(e.get("to_port")))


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
        # Optional structured ports: [{"id": "IN", "direction": "in|out|both"}].
        # Backward compatible - nodes without a 'ports' key are untouched.
        ports = n.get("ports")
        if ports is not None:
            if not isinstance(ports, list):
                issues.append(_issue("E_PORTS_TYPE", "error",
                                     "ports must be a list of {id, direction}", nid))
            else:
                seenp = set()
                for p in ports:
                    if not isinstance(p, dict):
                        issues.append(_issue("E_PORT_ID", "error",
                                             "port must be an object with id and "
                                             "direction", nid))
                        continue
                    pid = p.get("id")
                    if not isinstance(pid, str) or not pid.strip():
                        issues.append(_issue("E_PORT_ID", "error",
                                             "port id must be a non-empty string",
                                             nid))
                        continue
                    if pid in seenp:
                        issues.append(_issue("E_DUP_PORT", "error",
                                             "duplicate port id '%s'" % pid, nid))
                    seenp.add(pid)
                    if p.get("direction") not in PORT_DIRECTIONS:
                        issues.append(_issue("E_PORT_DIR", "error",
                                             "port '%s' needs direction in/out/both"
                                             % pid, nid))
        # Optional integer step used only to verify rel=sequence direction.
        if n.get("step") is not None:
            st = n.get("step")
            if isinstance(st, bool) or not isinstance(st, int):
                issues.append(_issue("E_NODE_STEP", "error",
                                     "node step must be an integer", nid))
            elif st < 0:
                issues.append(_issue("W_NODE_STEP", "warning",
                                     "negative step number %d" % st, nid))
    port_map = {}
    for nid, n in ids.items():
        pm = {}
        if isinstance(n.get("ports"), list):
            for p in n["ports"]:
                if isinstance(p, dict) and isinstance(p.get("id"), str) \
                        and p.get("id"):
                    pm[p["id"]] = p
        port_map[nid] = pm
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
        key = _edge_identity(e)
        if key in seen:
            issues.append(_issue("W_DUP_TRIPLE", "warning",
                                 "duplicate from/to/rel/ports edge", eid))
        seen.add(key)
        if req and not e.get("evidence"):
            issues.append(_issue("W_EDGE_EVIDENCE", "warning",
                                 "edge missing evidence/source", eid))
        ev = e.get("evidence")
        if isinstance(ev, str) and cids and re.fullmatch(r"[A-Za-z]+\d+", ev) \
                and ev not in cids:
            issues.append(_issue("W_EDGE_CITATION", "warning",
                                 "edge cites unknown citation id '%s'" % ev, eid))
        # Optional endpoint ports: enforce that referenced ports exist and that
        # the endpoint directions allow the flow (out/both -> in/both).
        fp, tp = e.get("from_port"), e.get("to_port")
        if fp is not None:
            fpm = port_map.get(e.get("from"), {})
            if not isinstance(fp, str) or not fp:
                issues.append(_issue("E_FROM_PORT", "error",
                                     "from_port must be a non-empty string port id",
                                     eid))
            elif not fpm:
                issues.append(_issue("E_FROM_PORT", "error",
                                     "from_port '%s' but node '%s' has no ports"
                                     % (fp, e.get("from")), eid))
            elif fp not in fpm:
                issues.append(_issue("E_FROM_PORT", "error",
                                     "from_port '%s' not on node '%s'"
                                     % (fp, e.get("from")), eid))
            elif fpm[fp].get("direction") not in _OUT_DIRS:
                issues.append(_issue("E_PORT_FLOW", "error",
                                     "from_port '%s' is in-only; flow cannot leave"
                                     % fp, eid))
        if tp is not None:
            tpm = port_map.get(e.get("to"), {})
            if not isinstance(tp, str) or not tp:
                issues.append(_issue("E_TO_PORT", "error",
                                     "to_port must be a non-empty string port id",
                                     eid))
            elif not tpm:
                issues.append(_issue("E_TO_PORT", "error",
                                     "to_port '%s' but node '%s' has no ports"
                                     % (tp, e.get("to")), eid))
            elif tp not in tpm:
                issues.append(_issue("E_TO_PORT", "error",
                                     "to_port '%s' not on node '%s'"
                                     % (tp, e.get("to")), eid))
            elif tpm[tp].get("direction") not in _IN_DIRS:
                issues.append(_issue("E_PORT_FLOW", "error",
                                     "to_port '%s' is out-only; flow cannot enter"
                                     % tp, eid))
        # A rel=sequence edge is the main order and must follow ascending step
        # numbers when both endpoints carry an integer step. Other relations
        # (flow/transport) and feedback/recycles are deliberately not ordered.
        if e.get("rel") == "sequence":
            fnode, tnode = ids.get(e.get("from")), ids.get(e.get("to"))
            fs = fnode.get("step") if fnode else None
            ts = tnode.get("step") if tnode else None
            fs = fs if isinstance(fs, int) and not isinstance(fs, bool) else None
            ts = ts if isinstance(ts, int) and not isinstance(ts, bool) else None
            if fs is not None and ts is not None:
                if fs > ts:
                    issues.append(_issue("E_SEQ_DIRECTION", "error",
                                         "sequence edge runs step %d -> step %d; "
                                         "main order must be ascending" % (fs, ts),
                                         eid))
                elif fs == ts:
                    issues.append(_issue("W_SEQ_EQUAL_STEP", "warning",
                                         "sequence edge has equal step %d; order "
                                         "is ambiguous" % fs, eid))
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
    audit = _port_audit(spec, ids, port_map, edges)
    return {"ok": not errs, "errors": len(errs), "warnings": len(issues) - len(errs),
            "issues": issues,
            "counts": {"nodes": len(nodes), "edges": len(edges),
                       "groups": len(groups), "citations": len(citations)},
            "port_audit": audit}


def _port_audit(spec, ids, port_map, edges):
    """JSON-serializable evidence audit of resolved ports and endpoints.

    Additive only: reports every edge endpoint, which optional ports were
    referenced, whether they resolved and whether their directions permit flow.
    Never mutates the spec and never invents output_contract keys.
    """
    nodes = spec.get("nodes") or []
    uses_ports = any(isinstance(n.get("ports"), list) and n.get("ports")
                     for n in nodes) or any(
        e.get("from_port") is not None or e.get("to_port") is not None
        for e in edges)
    uses_steps = any(n.get("step") is not None for n in nodes)
    audit_nodes = []
    for n in nodes:
        if (isinstance(n.get("ports"), list) and n.get("ports")) or \
                n.get("step") is not None:
            entry = {"id": n.get("id")}
            if n.get("step") is not None:
                entry["step"] = n.get("step")
            if isinstance(n.get("ports"), list):
                entry["ports"] = [{"id": p.get("id"), "direction": p.get("direction")}
                                  for p in n["ports"] if isinstance(p, dict)]
            audit_nodes.append(entry)
    audit_edges = []
    for e in edges:
        eid = e.get("id") or "%s->%s" % (e.get("from"), e.get("to"))
        fp, tp = e.get("from_port"), e.get("to_port")
        fpm = port_map.get(e.get("from"), {})
        tpm = port_map.get(e.get("to"), {})
        fdir = fpm.get(fp, {}).get("direction") \
            if isinstance(fp, str) else None
        tdir = tpm.get(tp, {}).get("direction") \
            if isinstance(tp, str) else None
        fnode, tnode = ids.get(e.get("from")), ids.get(e.get("to"))
        fs = fnode.get("step") if fnode else None
        ts = tnode.get("step") if tnode else None
        fs = fs if isinstance(fs, int) and not isinstance(fs, bool) else None
        ts = ts if isinstance(ts, int) and not isinstance(ts, bool) else None
        if e.get("rel") == "sequence" and fs is not None and ts is not None:
            order = "ascending" if fs < ts else ("equal" if fs == ts else "violation")
        else:
            order = None
        audit_edges.append({
            "id": eid, "from": e.get("from"), "to": e.get("to"),
            "rel": e.get("rel"),
            "from_port": fp, "from_port_direction": fdir,
            "from_port_resolved": fp is None or (isinstance(fp, str) and fp in fpm),
            "to_port": tp, "to_port_direction": tdir,
            "to_port_resolved": tp is None or (isinstance(tp, str) and tp in tpm),
            "flow_ok": ((fp is None or fdir in _OUT_DIRS) and
                        (tp is None or tdir in _IN_DIRS)),
            "from_step": fs, "to_step": ts, "step_order": order,
        })
    return {"uses_ports": uses_ports, "uses_steps": uses_steps,
            "nodes": audit_nodes, "edges": audit_edges}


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


def _elbow(start, end, lane, count, bias):
    """Give each port lane its own orthogonal turn inside the corridor."""
    span = abs(end - start)
    lane_spacing = min(16.0, span / (count + 1))
    bias_shift = min(abs(bias) * 0.5, span / 12.0)
    shift = lane * lane_spacing + (-bias_shift if bias < 0 else bias_shift)
    return (start + end) / 2.0 + shift


def _route(a, b, parallel_lane=(0.0, 1), bias=0.0):
    ax, ay = a["_x"] + a["_w"] / 2.0, a["_y"] + a["_h"] / 2.0
    bx, by = b["_x"] + b["_w"] / 2.0, b["_y"] + b["_h"] / 2.0
    dx, dy = bx - ax, by - ay
    lane, count = parallel_lane
    horizontal = abs(dx) >= abs(dy)
    shift = 0.0
    if horizontal:
        s = "right" if dx >= 0 else "left"
        t = "left" if dx >= 0 else "right"
        sx, sy = _anchor(a, s)
        tx, ty = _anchor(b, t)
        if count > 1:
            usable_height = max(0.0, min(a["_h"], b["_h"]) - 8.0)
            offset = lane * min(16.0, usable_height / (count - 1))
            sy, ty = sy + offset, ty + offset
        if bias:
            limit = max(0.0, min(a["_h"], b["_h"]) / 2.0 - 4.0)
            shift = max(-limit, min(limit, bias))
            sy, ty = sy + shift, ty + shift
        mx = _elbow(sx, tx, lane, count, bias)
        d = "M %.1f %.1f L %.1f %.1f L %.1f %.1f L %.1f %.1f" % (
            sx, sy, mx, sy, mx, ty, tx, ty)
        label_y = (sy + ty) / 2.0
        if count > 1:
            label_y = (max((ay + by) / 2.0, 14.0 + (count - 1) * 8.0)
                       + lane * 16.0 + shift)
        lab = (mx, label_y)
    else:
        s = "bottom" if dy >= 0 else "top"
        t = "top" if dy >= 0 else "bottom"
        sx, sy = _anchor(a, s)
        tx, ty = _anchor(b, t)
        if count > 1:
            usable_width = max(0.0, min(a["_w"], b["_w"]) - 8.0)
            offset = lane * min(16.0, usable_width / (count - 1))
            sx, tx = sx + offset, tx + offset
        if bias:
            limit = max(0.0, min(a["_w"], b["_w"]) / 2.0 - 4.0)
            shift = max(-limit, min(limit, bias))
            sx, tx = sx + shift, tx + shift
        my = _elbow(sy, ty, lane, count, bias)
        d = "M %.1f %.1f L %.1f %.1f L %.1f %.1f L %.1f %.1f" % (
            sx, sy, sx, my, tx, my, tx, ty)
        label_y = my
        if count > 1:
            label_y = max(my, 14.0 + (count - 1) * 8.0) + lane * 16.0
        lab = ((sx + tx) / 2.0, label_y)
    return d, lab


def _declared_ports(e):
    for key in ("from_port", "to_port"):
        value = e.get(key)
        if isinstance(value, str) and value.strip():
            return True
    return False


def _port_identity(e):
    return (_hashable(e.get("from_port")), _hashable(e.get("to_port")))


def _parallel_lanes(edges):
    """Centered lane rank and lane count for explicitly declared parallel edges.

    Only an ordered node pair with at least two edges that explicitly declare
    distinct ``from_port``/``to_port`` pairs is considered parallel. Edges in
    that group get deterministic, symmetric offsets so their paths and labels no
    longer coincide. Ordinary edges keep the original centered geometry.
    """
    lanes, groups = {}, {}
    for index, e in enumerate(edges):
        if e.get("from") == e.get("to"):
            continue  # self loops use their own fixed geometry
        pair = (_hashable(e.get("from")), _hashable(e.get("to")))
        groups.setdefault(pair, []).append((index, e))
    for members in groups.values():
        declared = [(index, e) for index, e in members if _declared_ports(e)]
        if len(declared) < 2:
            continue
        identities = [_port_identity(e) for _, e in declared]
        # Only genuinely distinct, well-formed declarations are parallel; an
        # ambiguous duplicate port pair keeps the normal geometry.
        if len(set(identities)) != len(identities):
            continue
        declared.sort(key=lambda item: (repr(_port_identity(item[1])), item[0]))
        count = len(declared)
        for slot, (index, _) in enumerate(declared):
            lanes[index] = slot - (count - 1) / 2.0, count
    return lanes


RECIPROCAL_BIAS = 14.0


def _reciprocal_biases(edges):
    """Perpendicular bias for reciprocal declared-port edges.

    Two edges that point in opposite directions between the same node pair drew
    exactly the same retraced path and label box. When each direction really
    binds named ports, offset each direction onto its own side of the pair's
    centreline. Edges without declared ports, single edges and same-direction
    parallel bundles keep their original geometry.
    """
    groups = {}
    for index, e in enumerate(edges):
        if e.get("from") == e.get("to"):
            continue
        a, b = _hashable(e.get("from")), _hashable(e.get("to"))
        key = tuple(sorted((a, b), key=repr))
        groups.setdefault(key, []).append((index, e))
    biases = {}
    for members in groups.values():
        by_dir = {}
        for index, e in members:
            direction = (_hashable(e.get("from")), _hashable(e.get("to")))
            by_dir.setdefault(direction, []).append((index, e))
        if len(by_dir) != 2:
            continue
        directions = sorted(by_dir, key=repr)
        if not all(any(_declared_ports(e) for _, e in by_dir[d])
                   for d in directions):
            continue
        for slot, direction in enumerate(directions):
            sign = -1.0 if slot == 0 else 1.0
            for index, e in by_dir[direction]:
                if _declared_ports(e):
                    biases[index] = sign * RECIPROCAL_BIAS
    return biases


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
    # Optional port/step evidence is attached as SVG metadata only when the
    # spec explicitly uses these fields, so untouched generic demos keep their
    # original bytes (including the legacy metadata version).
    uses_ports = any(isinstance(n.get("ports"), list) and n.get("ports")
                     for n in nodes) or any(
        e.get("from_port") is not None or e.get("to_port") is not None
        for e in edges)
    uses_steps = any(n.get("step") is not None for n in nodes)
    if not (uses_ports or uses_steps):
        meta["version"] = LEGACY_META_VERSION
    if uses_ports:
        pnodes = []
        for n in nodes:
            if isinstance(n.get("ports"), list) and n.get("ports"):
                pnodes.append({"node": n["id"],
                               "ports": [{"id": p.get("id"),
                                          "direction": p.get("direction")}
                                         for p in n["ports"]
                                         if isinstance(p, dict)]})
        pedges = []
        for e in edges:
            if e.get("from_port") is not None or e.get("to_port") is not None:
                pedges.append({
                    "id": e.get("id") or "%s->%s" % (e.get("from"), e.get("to")),
                    "from": e.get("from"), "from_port": e.get("from_port"),
                    "to": e.get("to"), "to_port": e.get("to_port"),
                    "rel": e.get("rel")})
        meta["ports"] = {"nodes": pnodes, "edges": pedges}
    if uses_steps:
        meta["steps"] = [{"id": n["id"], "step": n.get("step")}
                         for n in nodes if n.get("step") is not None]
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
    show_containment = spec.get("draw_containment", False)
    routable = [e for e in edges
                if not (e.get("rel") == "containment" and not show_containment)]
    lanes = _parallel_lanes(routable)
    reciprocal = _reciprocal_biases(routable)
    for index, e in enumerate(routable):
        rel = e.get("rel", "association")
        kind, color, dash = STYLE.get(rel, STYLE["association"])
        a, b = idx[e["from"]], idx[e["to"]]
        if rel == "containment" and not show_containment:
            continue
        if a is b:
            x = a["_x"] + a["_w"]
            y = a["_y"] + a["_h"] / 2
            d = "M %.1f %.1f C %.1f %.1f %.1f %.1f %.1f %.1f" % (
                x, y - 10, x + 62, y - 34, x + 62, y + 34, x + 2, y + 10)
            lab = (x + 35, y - 30)
        else:
            d, lab = _route(a, b, lanes.get(index, (0.0, 1)),
                            reciprocal.get(index, 0.0))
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
