"""Apply isolated cosmetic edits to an editable SVG, keeping source values."""
import argparse
import hashlib
import json
import re
from pathlib import Path
from xml.etree import ElementTree as ET

STYLE = {
    "fill", "stroke", "stroke-width", "stroke-dasharray", "opacity",
    "fill-opacity", "stroke-opacity", "font-family", "font-size",
    "font-weight", "letter-spacing",
}


PAINTED_TAGS = {
    "path", "rect", "circle", "ellipse", "line", "polyline", "polygon",
    "text", "image", "use",
}


# SVG group `opacity` composites the whole group as a single layer in the
# rendering model, so applying it to a real multi-mark series group is a
# deliberate, well-defined whole-series operation. Attributes that merely
# inherit per child (fill, stroke, font-*, *-opacity) are not composited the
# same way and stay ambiguous on a multi-mark group.
GROUP_COMPOSITED_STYLE = {"opacity"}


def style_target(element, identifier, attrs):
    if element.tag != "{http://www.w3.org/2000/svg}g":
        return element
    painted = [
        node for node in element.iter()
        if isinstance(node.tag, str) and node.tag.rsplit("}", 1)[-1] in PAINTED_TAGS
    ]
    if len(painted) == 1:
        return painted[0]
    if painted and set(attrs) <= GROUP_COMPOSITED_STYLE:
        # Whole-group opacity: apply to the real <g> with deliberate series
        # semantics rather than guessing one of several painted descendants.
        return element
    raise ValueError(
        f"Group {identifier} has {len(painted)} painted elements. Select the "
        "exact painted element by ID, or set only group `opacity` to style the "
        "whole series."
    )


def apply_style(element, attrs):
    # Existing inline CSS outranks SVG presentation attributes. Append explicit
    # declarations so the patch wins without rewriting unrelated declarations.
    existing = (element.get("style") or "").rstrip().rstrip(";")
    additions = "; ".join(f"{key}: {value} !important" for key, value in attrs.items())
    element.set("style", "; ".join(part for part in (existing, additions) if part))
    for key, value in attrs.items():
        element.set(key, str(value))


def revise(source, patches, output):
    if source.resolve() == output.resolve():
        raise ValueError("Write edits to a new file.")
    raw = source.read_bytes()
    if re.search(rb"<!\s*(?:DOCTYPE|ENTITY)\b", raw, re.I):
        # Matplotlib's standard public SVG DTD is a declaration only; it is
        # discarded without resolution. Reject all possible internal subsets.
        raw = re.sub(
            rb'<!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1\.1//EN"\s+"http://www\.w3\.org/Graphics/SVG/1\.1/DTD/svg11\.dtd"\s*>',
            b"", raw,
        )
        if re.search(rb"<!\s*(?:DOCTYPE|ENTITY)\b", raw, re.I):
            raise ValueError("Unsupported SVG document type.")
    ET.register_namespace("", "http://www.w3.org/2000/svg")
    ET.register_namespace("xlink", "http://www.w3.org/1999/xlink")
    parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True, insert_pis=True))
    root = ET.fromstring(raw, parser=parser)
    if root.tag != "{http://www.w3.org/2000/svg}svg":
        raise ValueError("Input must be an SVG.")
    if not isinstance(patches, dict) or not patches:
        raise ValueError("Expected a JSON object of element IDs to presentation attributes.")
    by_id = {}
    for elem in root.iter():
        if elem.get("id") in patches:
            by_id.setdefault(elem.get("id"), []).append(elem)
    for target, attrs in patches.items():
        if len(by_id.get(target, [])) != 1:
            raise ValueError("Expected exactly one matched ID: " + target)
        if not isinstance(attrs, dict) or not attrs or not attrs.keys() <= STYLE:
            raise ValueError("Patch includes a non-style attribute for " + target)
        if any(not isinstance(v, (str, int, float)) or not str(v).strip() or
               any(token in str(v).lower() for token in
                   ("url(", "javascript:", "<", ">", ";", "{", "}", "!", "\\"))
               for v in attrs.values()):
            raise ValueError("Invalid presentation attribute")
        apply_style(style_target(by_id[target][0], target, attrs), attrs)
    output.parent.mkdir(parents=True, exist_ok=True)
    ET.ElementTree(root).write(output, encoding="utf-8", xml_declaration=True)
    return {"edited_ids": sorted(patches), "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
            "output_sha256": hashlib.sha256(output.read_bytes()).hexdigest()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("patch", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(revise(args.source, json.loads(args.patch.read_text(encoding="utf-8")), args.output)))
    except (OSError, ValueError, ET.ParseError) as error:
        parser.exit(2, f"{error}\n")


if __name__ == "__main__":
    main()