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
               any(token in str(v).lower() for token in ("url(", "javascript:", "<", ">"))
               for v in attrs.values()):
            raise ValueError("Invalid presentation attribute")
        for key, val in attrs.items():
            by_id[target][0].set(key, str(val))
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