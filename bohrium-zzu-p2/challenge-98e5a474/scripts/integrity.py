#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""integrity.py v2.0 - focused, separately testable integrity checks.

Complements drawkit.py, whose rendering / export / edit behaviour is left
untouched. A bare ``validate ok`` can still hide:

  * declared scientific entities/edges anchored to an id-shaped token that is
    absent from the citation table (e.g. ``ZZ999``), or to a citation whose text
    is empty, i.e. a "quoted ID" instead of a real source location;
  * a node with no evidence anchor while ``require_evidence`` is true;
  * node/edge ids that are duplicated or collide;
  * edges with missing endpoints, an unknown relation, or a self direction that
    is not ``feedback``;
  * editorial unknowns that are not represented explicitly;
  * edges/nodes that were dropped, reversed or misrouted between the declared
    graph and the editable SVG that was actually produced;
  * a legend that does not cover the drawn relations;
  * a supported local edit that silently mutated unrelated source ids/subtrees.

Guardrails
----------
* Machine-readable evidence only. When no citation table is declared we do NOT
  infer scientific meaning and we do NOT block a drawable result; the anchor is
  reported as ``unreadable_machine_evidence`` uncertainty instead.
* No source is ever fabricated. An id-shaped token missing from the declared
  citation table is a concrete unmet anchor check.
* Nothing here reroutes or rewrites a diagram; checks only report, and callers
  decide whether to mark a result partial.
"""
import argparse
from xml.etree import ElementTree as ET
import json
import os
import re
from routing import hits_route, path_points
import sys

VERSION = "2.0.0"

# --- optional drawkit reuse, with standalone fallbacks ----------------------- #
_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
try:  # reuse constants/helpers when the package is installed alongside
    import drawkit as _drawkit  # type: ignore
except Exception:  # noqa: BLE001 - standalone import must still work
    _drawkit = None

_FALLBACK_ALLOWED = {
    "activation", "inhibition", "sequence", "transport", "flow",
    "modification", "binding", "causal", "promotion",
    "containment", "feedback", "association"}
_FALLBACK_STYLE = {
    "activation": ("arrow", "#1f6f3f", ""), "promotion": ("arrow", "#1f6f3f", ""),
    "causal": ("arrow", "#1f6f3f", ""), "sequence": ("arrow", "#2b4c7e", ""),
    "flow": ("arrow", "#2b4c7e", ""), "transport": ("openarrow", "#6a3d9a", ""),
    "inhibition": ("inhibit", "#b23b3b", ""), "binding": ("circle", "#8a6d3b", ""),
    "modification": ("diamond", "#7a4b00", ""),
    "feedback": ("openarrow", "#b23b3b", "5,4"),
    "association": ("none", "#6b7280", "3,3"),
    "containment": ("none", "#9aa0a6", "2,3")}

ALLOWED = set(getattr(_drawkit, "ALLOWED", _FALLBACK_ALLOWED))
STYLE = dict(getattr(_drawkit, "STYLE", _FALLBACK_STYLE))
DIRECTED = ALLOWED - {"association"}
CITATION_TOKEN = re.compile(r"[A-Za-z]+\d+")

_NODE_G = re.compile(r'<g id="node-([^"]+)"[^>]*>(.*?)</g>', re.S)
_EDGE_PATH = re.compile(
    r'<path id="edge-([^"]+)"[^>]*?class="edge rel-([^"]+)"[^>]*?d="([^"]+)"',
    re.S)


def _issue(code, severity, ref, message):
    return {"code": code, "severity": severity, "ref": ref, "message": message}


def _is_id_token(value):
    return isinstance(value, str) and bool(CITATION_TOKEN.fullmatch(value.strip()))


def _explicit_unknown(obj):
    """True when an element declares its own unresolved evidence explicitly."""
    if not isinstance(obj, dict):
        return False
    if obj.get("unknown") is True or obj.get("unresolved") is True:
        return True
    return str(obj.get("evidence_status", "")).lower() in (
        "unknown", "unresolved", "none")


def _declared_unknown_refs(spec):
    refs = set()
    for key in ("unknowns", "uncertainty"):
        for item in spec.get(key) or []:
            if isinstance(item, str):
                refs.add(item)
            elif isinstance(item, dict):
                for k in ("ref", "id", "node", "edge"):
                    if item.get(k):
                        refs.add(str(item[k]))
    return refs


# --- declared-graph integrity ------------------------------------------------ #
def check_graph(spec):
    """Check declared entities/edges against declared evidence and semantics."""
    spec = spec or {}
    nodes = spec.get("nodes") or []
    edges = spec.get("edges") or []
    citations = spec.get("citations") or []
    req = bool(spec.get("require_evidence", False))
    unknown_refs = _declared_unknown_refs(spec)

    cit_text = {}
    for c in citations:
        if isinstance(c, dict) and c.get("id") is not None:
            cit_text[str(c.get("id"))] = str(c.get("text", "")).strip()
    declared_citations = len(cit_text) > 0

    errors, warnings, uncertainty, explicit_unknowns = [], [], [], []

    def err(code, ref, msg):
        errors.append(_issue(code, "error", ref, msg))

    def warn(code, ref, msg):
        warnings.append(_issue(code, "warning", ref, msg))

    # identity -------------------------------------------------------------- #
    node_ids = {}
    for n in nodes:
        nid = n.get("id")
        if nid is None:
            err("E_NODE_ID", None, "node has no id")
            continue
        if nid in node_ids:
            err("E_DUP_NODE_ID", nid, "duplicate node id")
        node_ids[nid] = n
    edge_ids = {}
    for e in edges:
        eid = e.get("id") or "%s->%s" % (e.get("from"), e.get("to"))
        if eid in edge_ids:
            err("E_DUP_EDGE_ID", eid, "duplicate edge id")
        edge_ids[eid] = e
        if eid in node_ids:
            err("E_ID_COLLISION", eid, "edge id collides with a node id")

    # source anchors -------------------------------------------------------- #
    def check_anchor(kind, ref, obj):
        ev = obj.get("evidence")
        if _explicit_unknown(obj) or ref in unknown_refs:
            explicit_unknowns.append(
                {"kind": kind, "ref": ref, "note": "declared unknown/unresolved"})
            return
        if not (isinstance(ev, str) and ev.strip()):
            if req:
                err("E_%s_NO_EVIDENCE" % kind.upper(), ref,
                    "%s has no evidence anchor though require_evidence is true" % kind)
            else:
                warn("W_%s_NO_EVIDENCE" % kind.upper(), ref,
                     "%s has no evidence anchor" % kind)
            return
        ev = ev.strip()
        if declared_citations:
            if _is_id_token(ev) and ev not in cit_text:
                err("E_%s_UNKNOWN_CITATION" % kind.upper(), ref,
                    "%s cites unknown citation id '%s' (not in citations table)"
                    % (kind, ev))
            elif ev in cit_text and not cit_text[ev]:
                err("E_%s_EMPTY_ANCHOR" % kind.upper(), ref,
                    "%s cites '%s' but that citation has no real source text"
                    % (kind, ev))
        else:
            # No citation table: cannot verify, never guess, never block.
            uncertainty.append(
                "unreadable_machine_evidence: %s %s anchor '%s' cannot be "
                "verified because no citations table was declared" % (kind, ref, ev))

    for n in nodes:
        if n.get("id") is not None:
            check_anchor("node", n["id"], n)
    for e in edges:
        eid = e.get("id") or "%s->%s" % (e.get("from"), e.get("to"))
        check_anchor("edge", eid, e)

    # endpoint / direction / relationship semantics ------------------------- #
    seen_triples, pair_rels = set(), {}
    for e in edges:
        eid = e.get("id") or "%s->%s" % (e.get("from"), e.get("to"))
        frm, to, rel = e.get("from"), e.get("to"), e.get("rel")
        if frm not in node_ids:
            err("E_EDGE_FROM", eid, "edge source node '%s' not found" % frm)
        if to not in node_ids:
            err("E_EDGE_TO", eid, "edge target node '%s' not found" % to)
        if rel not in ALLOWED:
            err("E_EDGE_REL", eid, "unknown relation '%s'" % rel)
        if frm == to and rel != "feedback":
            err("E_EDGE_DIRECTION", eid,
                "self edge must be 'feedback', got '%s'" % rel)
        key = (frm, to, rel)
        if key in seen_triples:
            warn("W_DUP_TRIPLE", eid, "duplicate from/to/rel edge")
        seen_triples.add(key)
        if isinstance(frm, str) and isinstance(to, str) and isinstance(rel, str):
            pair_rels.setdefault((frm, to), set()).add(rel)
    for pair, rels in pair_rels.items():
        if "activation" in rels and "inhibition" in rels:
            warn("W_CONTRADICTORY_REL", "%s->%s" % pair,
                 "same direction drawn as both activation and inhibition")

    return {
        "ok": not errors, "version": VERSION,
        "checked": {"nodes": len(nodes), "edges": len(edges),
                    "citations": len(cit_text), "require_evidence": req,
                    "declared_citations": declared_citations},
        "errors": errors, "warnings": warnings,
        "uncertainty": uncertainty, "explicit_unknowns": explicit_unknowns,
    }


# --- graph-vs-editable-SVG comparison ---------------------------------------- #
def _bbox(body):
    m = re.search(r'<rect[^>]*\bx="([-\d.]+)"[^>]*\by="([-\d.]+)"'
                  r'[^>]*\bwidth="([-\d.]+)"[^>]*\bheight="([-\d.]+)"', body)
    if m:
        return tuple(float(v) for v in m.groups())
    m = re.search(r'<ellipse[^>]*\bcx="([-\d.]+)"[^>]*\bcy="([-\d.]+)"'
                  r'[^>]*\brx="([-\d.]+)"[^>]*\bry="([-\d.]+)"', body)
    if m:
        cx, cy, rx, ry = (float(v) for v in m.groups())
        return (cx - rx, cy - ry, 2 * rx, 2 * ry)
    m = re.search(r'<polygon[^>]*points="([^"]+)"', body)
    if m:
        pts = [tuple(float(p) for p in pair.split(","))
               for pair in m.group(1).split()]
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        return (min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))
    return None


def _svg_node_boxes(svg):
    boxes = {}
    for m in _NODE_G.finditer(svg):
        boxes[m.group(1)] = _bbox(m.group(2))
    return boxes


def _edge_endpoints(d):
    nums = re.findall(r"-?\d+(?:\.\d+)?", d)
    pts = [(float(nums[i]), float(nums[i + 1]))
           for i in range(0, len(nums) - 1, 2)]
    if not pts:
        return (None, None), (None, None)
    return pts[0], pts[-1]


def _owner(boxes, pt, tol=5.0):
    if pt is None or pt[0] is None:
        return None
    cand = [(nid, b) for nid, b in boxes.items() if b and
            b[0] - tol <= pt[0] <= b[0] + b[2] + tol and
            b[1] - tol <= pt[1] <= b[1] + b[3] + tol]
    if not cand:
        return None

    def _dist(item):
        _, b = item
        cx, cy = b[0] + b[2] / 2.0, b[1] + b[3] / 2.0
        return (cx - pt[0]) ** 2 + (cy - pt[1]) ** 2

    return min(cand, key=_dist)[0]


def _between(svg, opening, closing):
    i = svg.find(opening)
    if i < 0:
        return None
    j = svg.find(closing, i + len(opening))
    return svg[i + len(opening):] if j < 0 else svg[i + len(opening):j]


def compare_graph_to_svg(spec, svg_text, expected_edges=None):
    """Mark nodes/edges dropped, misrouted or reversed in the produced SVG."""
    spec = spec or {}
    nodes = [n for n in (spec.get("nodes") or []) if n.get("id") is not None]
    edges = spec.get("edges") or []
    graph_node_ids = set(n["id"] for n in nodes)

    boxes = _svg_node_boxes(svg_text)
    svg_edges = {}
    for m in _EDGE_PATH.finditer(svg_text):
        start, end = _edge_endpoints(m.group(3))
        svg_edges[m.group(1)] = {
            "rel": m.group(2), "start": start, "end": end,
            "points": path_points(m.group(3)),
        }

    skip = set() if spec.get("draw_containment") else {"containment"}
    declared = {}
    for e in edges:
        eid = e.get("id") or "%s->%s" % (e.get("from"), e.get("to"))
        if e.get("rel") in skip:
            continue
        if e.get("from") not in graph_node_ids or e.get("to") not in graph_node_ids:
            continue  # already reported by check_graph
        declared[eid] = e

    errors, warnings = [], []
    missing_nodes = sorted(graph_node_ids - set(boxes))
    extra_nodes = sorted(set(boxes) - graph_node_ids)
    missing_edges = sorted(set(declared) - set(svg_edges))
    extra_edges = sorted(set(svg_edges) - set(declared))
    for nid in missing_nodes:
        errors.append(_issue("E_SVG_MISSING_NODE", "error", nid,
                             "declared node is absent from the editable SVG"))
    for eid in missing_edges:
        errors.append(_issue("E_SVG_MISSING_EDGE", "error", eid,
                             "declared edge is absent from the editable SVG"))

    routing = []
    for eid, e in declared.items():
        info = svg_edges.get(eid)
        if not info:
            continue
        s_owner = _owner(boxes, info["start"])
        e_owner = _owner(boxes, info["end"])
        declared_endpoints = e.get("from"), e.get("to")
        drawn_endpoints = s_owner, e_owner
        if drawn_endpoints == declared_endpoints:
            route = "ok"
        elif drawn_endpoints == declared_endpoints[::-1]:
            route = "reversed"
        else:
            route = "misrouted"
        points = info["points"]
        blockers = sorted(
            node for node, box in boxes.items()
            if box and node not in declared_endpoints and points and hits_route(points, box)
        )
        if blockers:
            errors.append(_issue("E_SVG_BLOCKED_EDGE", "error", eid,
                                 "connector intersects node(s): " + ", ".join(blockers)))
            if route == "ok":
                route = "blocked"
        elif points is None:
            errors.append(_issue("E_SVG_ROUTE_UNVERIFIED", "error", eid,
                                 "connector path geometry could not be inspected"))
            if route == "ok":
                route = "unverified"
        routing.append({"edge": eid, "declared": "%s->%s" % declared_endpoints,
                        "drawn": "%s->%s" % drawn_endpoints, "route": route,
                        "blocking_nodes": blockers})
        if route == "reversed":
            errors.append(_issue(
                "E_SVG_REVERSED_EDGE", "error", eid,
                "edge %s->%s is drawn %s->%s (direction reversed)"
                % (e.get("from"), e.get("to"), s_owner, e_owner)))
        elif route == "misrouted":
            errors.append(_issue(
                "E_SVG_MISROUTED_EDGE", "error", eid,
                "edge endpoints do not land on its declared nodes (%s->%s)"
                % (e.get("from"), e.get("to"))))
    for nid in extra_nodes:
        warnings.append(_issue("W_SVG_EXTRA_NODE", "warning", nid,
                               "SVG node not declared in the graph"))
    for eid in extra_edges:
        warnings.append(_issue("W_SVG_EXTRA_EDGE", "warning", eid,
                               "SVG edge not declared in the graph"))

    # legend inspection ----------------------------------------------------- #
    legend_block = _between(svg_text, 'id="layer-legend"', 'id="layer-citations"')
    legend_colors = set(re.findall(r'<line[^>]*stroke="(#[0-9a-fA-F]{6})"',
                                   legend_block or ""))
    legend_items = re.findall(r'<text[^>]*>(.*?)</text>', legend_block or "", re.S)
    drawn_rels = set(info["rel"] for info in svg_edges.values()) - {"containment"}
    legend_missing = sorted(rel for rel in drawn_rels
                            if rel in STYLE and STYLE[rel][1] not in legend_colors)
    for rel in legend_missing:
        warnings.append(_issue("W_LEGEND_MISSING", "warning", rel,
                               "relation '%s' drawn but absent from the legend" % rel))
    declared_legend = set(l.get("rel") for l in spec.get("legend", [])
                          if isinstance(l, dict))
    for rel in sorted(declared_legend - drawn_rels - {"containment"}):
        warnings.append(_issue("W_LEGEND_ORPHAN", "warning", rel,
                               "legend lists '%s' but no such edge is drawn" % rel))

    # desired expected edges (distinguish reverse changes) ------------------ #
    reverse_changes = []
    if expected_edges:
        drawn_by_pair = {}
        for eid, info in svg_edges.items():
            s = _owner(boxes, info["start"])
            t = _owner(boxes, info["end"])
            drawn_by_pair.setdefault(frozenset((s, t)), []).append((eid, s, t, info))
        for exp in expected_edges:
            frm, to, rel = exp.get("from"), exp.get("to"), exp.get("rel")
            cands = drawn_by_pair.get(frozenset((frm, to)), [])
            if not cands:
                reverse_changes.append({"expected": exp, "status": "dropped"})
                errors.append(_issue("E_EXPECTED_EDGE_DROPPED", "error",
                                     "%s->%s" % (frm, to),
                                     "expected edge was not drawn"))
                continue
            forward = [c for c in cands if c[1] == frm and c[2] == to]
            if forward:
                eid, _, _, info = forward[0]
                if rel and info.get("rel") != rel:
                    reverse_changes.append(
                        {"expected": exp, "edge": eid, "status": "relationship_changed",
                         "actual_rel": info.get("rel")})
                    errors.append(_issue(
                        "E_EXPECTED_REL_CHANGED", "error", eid,
                        "expected relation '%s', drew '%s'" % (rel, info.get("rel"))))
            else:
                eid, s, t, _info = cands[0]
                reverse_changes.append(
                    {"expected": exp, "edge": eid, "status": "reversed",
                     "actual": "%s->%s" % (s, t)})
                errors.append(_issue(
                    "E_EXPECTED_EDGE_REVERSED", "error", eid,
                    "expected %s->%s but drew %s->%s" % (frm, to, s, t)))

    return {
        "ok": not errors, "version": VERSION,
        "nodes": {"missing": missing_nodes, "extra": extra_nodes},
        "edges": {"missing": missing_edges, "extra": extra_edges, "routing": routing},
        "legend": {"present": legend_block is not None,
                   "items": [t.strip() for t in legend_items],
                   "colors": sorted(legend_colors), "missing": legend_missing},
        "expected_edges": reverse_changes,
        "errors": errors, "warnings": warnings,
    }


# --- source-preserving edit check -------------------------------------------- #
def _find_element_fallback(svg, eid):
    for m in re.finditer(r'<([A-Za-z][\w:-]*)\b([^>]*?)>', svg):
        attrs = m.group(2)
        if ('id="%s"' % eid) in attrs or ("id='%s'" % eid) in attrs:
            tag, start = m.group(1), m.start()
            if m.group(0).endswith("/>"):
                return tag, start, m.end(), m.group(0), None
            depth, pos = 1, m.end()
            close_tok = "</%s>" % tag
            open_re = re.compile(r'<%s\b' % re.escape(tag))
            while True:
                nxt_close = svg.find(close_tok, pos)
                if nxt_close < 0:
                    return None
                nxt_open = open_re.search(svg, pos)
                if nxt_open and nxt_open.start() < nxt_close:
                    end = svg.find(">", nxt_open.start()) + 1
                    if not svg[nxt_open.start():end].endswith("/>"):
                        depth += 1
                    pos = end
                    continue
                depth -= 1
                pos = nxt_close + len(close_tok)
                if depth == 0:
                    return tag, start, m.end(), m.group(0), nxt_close
    return None


def _locate(svg, eid):
    if _drawkit is not None and hasattr(_drawkit, "_find_element"):
        return _drawkit._find_element(svg, eid)
    return _find_element_fallback(svg, eid)


def _element_slice(svg, eid):
    el = _locate(svg, eid)
    if not el:
        return None
    tag, start, inner_start, _open_tag, close = el
    if close is None:
        return svg[start:inner_start]
    return svg[start:close + len("</%s>" % tag)]


def _element_span(svg, eid):
    """Return the (start, end) character span an element occupies, or None."""
    el = _locate(svg, eid)
    if not el:
        return None
    tag, start, inner_start, _open_tag, close = el
    if close is None:
        return (start, inner_start)
    return (start, close + len("</%s>" % tag))


def check_edit_preservation(svg_before, svg_after, changed_ids, protected_ids=None):
    """Assert a local edit touched only ``changed_ids`` and left the rest intact.

    An element that merely *contains* (or is contained by) a changed element is
    not counted as collateral damage: editing ``text-B`` legitimately rewrites
    its parent ``node-B`` subtree. Unrelated siblings must stay byte-identical.
    """
    changed = set(changed_ids or [])
    protected = set(protected_ids) if protected_ids is not None else None
    before_ids = set(d["id"] for d in _discover_ids(svg_before))
    after_ids = set(d["id"] for d in _discover_ids(svg_after))
    spans = {}
    for eid in before_ids:
        span = _element_span(svg_before, eid)
        if span:
            spans[eid] = span
    changed_spans = [spans[c] for c in changed if c in spans]

    def _overlaps(a, b):
        return not (a[1] <= b[0] or b[1] <= a[0])

    broken, preserved = [], []
    for eid in sorted(before_ids):
        if eid in changed:
            continue
        if protected is not None and eid not in protected:
            continue
        if eid in spans and any(_overlaps(spans[eid], cs) for cs in changed_spans):
            continue  # legitimate ancestor/descendant of a changed element
        if eid not in after_ids:
            broken.append({"id": eid, "reason": "removed"})
            continue
        if _element_slice(svg_before, eid) != _element_slice(svg_after, eid):
            broken.append({"id": eid, "reason": "mutated"})
        else:
            preserved.append(eid)
    if protected is None and not broken:
        def retained_structure(element):
            children = [retained_structure(child) for child in element
                        if child.get("id") not in changed]
            return (element.tag, sorted(element.attrib.items()),
                    (element.text or "").strip(), (element.tail or "").strip(), children)
        try:
            exact = retained_structure(ET.fromstring(svg_before)) == retained_structure(ET.fromstring(svg_after))
        except ET.ParseError:
            exact = False
        if not exact:
            broken.append({"id": "unselected-subtrees", "reason": "structural_change"})
    return {"ok": not broken, "version": VERSION,
            "changed": sorted(changed), "preserved": preserved, "broken": broken}


def _discover_ids(svg):
    if _drawkit is not None and hasattr(_drawkit, "discover_ids"):
        return _drawkit.discover_ids(svg)
    out = []
    for m in re.finditer(r'<([A-Za-z][\w:-]*)\b([^>]*?)>', svg):
        mm = re.search(r'\bid="([^"]+)"', m.group(2))
        if mm:
            out.append({"tag": m.group(1), "id": mm.group(1)})
    return out


# --- combined convenience ---------------------------------------------------- #
def check_integrity(spec, svg_text=None, expected_edges=None):
    result = {"ok": True, "version": VERSION, "graph": None, "svg": None,
              "errors": [], "warnings": [], "uncertainty": []}
    graph = check_graph(spec)
    result["graph"] = graph
    result["errors"].extend(graph["errors"])
    result["warnings"].extend(graph["warnings"])
    result["uncertainty"].extend(graph["uncertainty"])
    if svg_text is not None:
        svg = compare_graph_to_svg(spec, svg_text, expected_edges=expected_edges)
        result["svg"] = svg
        result["errors"].extend(svg["errors"])
        result["warnings"].extend(svg["warnings"])
    result["ok"] = not result["errors"]
    return result


# --- CLI --------------------------------------------------------------------- #
def _load(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _read(path):
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def cmd_check(a):
    rep = check_graph(_load(a.spec))
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0 if rep["ok"] else 2


def cmd_compare(a):
    expected = _load(a.expected) if a.expected else None
    rep = compare_graph_to_svg(_load(a.spec), _read(a.svg), expected_edges=expected)
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0 if rep["ok"] else 2


def cmd_preserve(a):
    changed = _load(a.changed) if a.changed else []
    if isinstance(changed, dict):
        changed = changed.get("ids", changed.get("changed", []))
    rep = check_edit_preservation(_read(a.before), _read(a.after), changed)
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0 if rep["ok"] else 2


def cmd_selftest(a):
    failure = {
        "title": "v1 failure reproduction", "kind": "relationship_schematic",
        "require_evidence": True,
        "nodes": [
            {"id": "IN", "label": "Material lot", "type": "source", "evidence": "S1"},
            {"id": "MACH", "label": "Machining step", "type": "process", "evidence": "S1"},
            {"id": "INSPECT", "label": "Inspection step", "type": "step"},
            {"id": "SHIP", "label": "Released assembly", "type": "sink", "evidence": "S2"}],
        "edges": [
            {"id": "E1", "from": "IN", "to": "MACH", "rel": "sequence",
             "label": "feeds", "evidence": "S1"},
            {"id": "E2", "from": "MACH", "to": "INSPECT", "rel": "sequence",
             "label": "then", "evidence": "ZZ999"},
            {"id": "E3", "from": "INSPECT", "to": "SHIP", "rel": "causal",
             "label": "enables", "evidence": "S2"}],
        "legend": [{"rel": "sequence", "text": "ordered step"},
                   {"rel": "causal", "text": "causal claim"}],
        "citations": [{"id": "S1", "text": "Synthetic spec sheet A (invented)"},
                      {"id": "S2", "text": "Synthetic inspection log (invented)"}],
    }
    clean = {
        "require_evidence": True,
        "nodes": [{"id": "A", "label": "A", "evidence": "S1"},
                  {"id": "B", "label": "B", "evidence": "S1"}],
        "edges": [{"id": "E1", "from": "A", "to": "B", "rel": "sequence",
                   "evidence": "S1"}],
        "citations": [{"id": "S1", "text": "Synthetic source (invented)"}],
    }
    fail_rep = check_graph(failure)
    clean_rep = check_graph(clean)
    codes = set(i["code"] for i in fail_rep["errors"])
    checks = {
        "v1_failure_flagged": not fail_rep["ok"],
        "unknown_citation_caught": "E_EDGE_UNKNOWN_CITATION" in codes,
        "missing_node_evidence_caught": "E_NODE_NO_EVIDENCE" in codes,
        "clean_graph_passes": clean_rep["ok"],
    }
    out = {"selftest": "pass" if all(checks.values()) else "fail",
           "checks": checks, "failure_errors": fail_rep["errors"],
           "version": VERSION}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if all(checks.values()) else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description="integrity.py v%s" % VERSION)
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("check", help="check declared graph anchors/semantics")
    p.add_argument("spec")
    p.set_defaults(func=cmd_check)
    p = sub.add_parser("compare", help="compare declared graph vs an editable SVG")
    p.add_argument("spec")
    p.add_argument("svg")
    p.add_argument("--expected", default=None, help="JSON list of expected edges")
    p.set_defaults(func=cmd_compare)
    p = sub.add_parser("preserve", help="check an edit preserved unrelated ids")
    p.add_argument("before")
    p.add_argument("after")
    p.add_argument("--changed", default=None, help="JSON list of changed ids")
    p.set_defaults(func=cmd_preserve)
    p = sub.add_parser("selftest", help="reproduce the v1 failure offline")
    p.set_defaults(func=cmd_selftest)
    a = ap.parse_args(argv)
    if not getattr(a, "func", None):
        ap.print_help()
        return 2
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main())
