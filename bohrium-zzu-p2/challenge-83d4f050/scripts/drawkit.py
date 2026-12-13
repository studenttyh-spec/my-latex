"""Exact-ID, byte-preserving SVG changes and reusable text geometry."""
import json
import re
import math
from xml.sax.saxutils import escape
from xml.etree import ElementTree as ET
from xml.parsers import expat
from urllib.parse import quote

VERSION = "2.1.0"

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
            w += size * 0.65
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
        # Leave a small printed gap between the inhibition symbol and the target border.
        transform='translate(%.1f %.1f) rotate(%.1f)' % (x,y,degrees)
        return (f'<g class="terminal-gap" transform="{transform}"><path d="M-5 -10 L-5 10 M-5 0 L0 0" stroke="#FFFFFF" stroke-width="5" fill="none"/></g>'
                f'<g class="edge-terminal" transform="{transform}"><path d="M-9 0 L-5 0 M-5 -8 L-5 8" stroke="{color}" fill="none" stroke-width="2.8"/></g>')
    elif kind == "circle":
        glyph = '<circle cx="-4" cy="0" r="3.3" fill="white" stroke="%s" stroke-width="1.6"/>' % color
    elif kind == "diamond":
        glyph = '<path d="M-12 0 L-6 -4 L0 0 L-6 4 Z" fill="%s"/>' % color
    else:
        return ""
    return '<g class="edge-terminal" transform="translate(%.1f %.1f) rotate(%.1f)">%s</g>' % (x,y,degrees,glyph)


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
    if tag == "g" and len(re.findall(r"<text\b",svg[inner_start:close])) == 1:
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
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.:-]*", name) or name.lower().startswith("on") or name in ("id","href","xlink:href"):
            return svg, False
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


def _owned_edge_component(svg, path_id):
    """Return the whole edge only when the generated SVG's ownership agrees."""
    if not path_id.startswith("edge-") or not _find_element(svg, path_id):
        return None
    edge_id = path_id[len("edge-"):]
    metadata = re.search(r"<metadata>(.*?)</metadata>", svg, re.S)
    if metadata is None:
        return None
    try:
        root = ET.fromstring(svg)
        metadata_nodes = [el for el in root if el.tag.rsplit("}", 1)[-1] == "metadata"]
        if len(metadata_nodes) != 1:
            return None
        meta = json.loads(metadata_nodes[0].text or "")
    except (ET.ParseError, ValueError):
        return None
    if not isinstance(meta, dict) or meta.get("generator") != "drawkit.py":
        return None
    edge_ids = meta.get("edge_ids")
    if not isinstance(edge_ids, list) or edge_ids.count(edge_id) != 1:
        return None
    group_id = "edgegroup-" + quote(edge_id, safe="")
    layers = [el for el in root if el.get("id") == "layer-edges"]
    if len(layers) != 1:
        return None
    groups = [el for el in layers[0] if el.get("id") == group_id]
    if len(groups) != 1 or not _find_element(svg, group_id):
        return None
    group = groups[0]
    if (group.tag.rsplit("}", 1)[-1] != "g" or group.get("data-edge") != edge_id
            or "edge-group" not in group.get("class", "").split()):
        return None
    child_ids = [el.get("id") for el in group.iter() if el is not group and el.get("id")]
    if child_ids != [path_id] or not any(
        el.get("id") == path_id and el.tag.rsplit("}", 1)[-1] == "path" for el in group
    ):
        return None
    meta["edge_ids"] = [item for item in edge_ids if item != edge_id]
    return group_id, metadata, esc(json.dumps(meta, ensure_ascii=False))


def edit_svg(svg, edits):
    applied, missing = [], []
    components_removed, ambiguous, notes = [], [], []
    for ed in edits or []:
        eid = ed.get("id")
        if not eid:
            missing.append({"id": None, "reason": "edit without id"})
            continue
        if ed.get("remove"):
            owned = _owned_edge_component(svg, eid)
            if owned:
                group, match, replacement = owned
                staged = svg[:match.start(1)] + replacement + svg[match.end(1):]
                edited, ok = remove_element(staged, group)
                if ok:
                    svg = edited
                    components_removed.append(eid)
            else:
                svg, ok = remove_element(svg, eid)
                if ok and eid.startswith("edge-"):
                    ambiguous.append(eid)
                    notes.append("Removed only %s because the connector group ownership could not be verified." % eid)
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
                 "preserved_ids": [d["id"] for d in discover_ids(svg)],
                 "components_removed": components_removed,
                 "ambiguous_removals": ambiguous, "notes": notes}
