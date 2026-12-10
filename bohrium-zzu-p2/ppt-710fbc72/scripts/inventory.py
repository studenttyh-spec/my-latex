#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""inventory.py - read-only native-object inventory + source/destination diff.

Purpose
-------
Before (and after) adapting a source deck onto an assigned template, list what
the *source* actually carries and what the *destination* actually ended up with,
so silent losses can be seen instead of guessed. It complements the existing
ppt_kit/native_deck helpers; it does not rebuild decks and does not copy them.

It deliberately distinguishes two very different things:

  TEMPLATE PROPERTIES  theme fonts/colours, slide size, masters/layouts/
                       placeholders, and the slide -> layout -> master ->
                       active theme chain. A destination that uses the assigned
                       template *should* differ here from the source; that is a
                       legitimate template change. Compared against the assigned
                       template by canonical content, not by part-name position.

  SOURCE PRESERVATION  the assets and semantic data the source carries:
                       pictures (byte hash + original crop, including pictures
                       nested in groups), native chart series/categories/cached
                       values, tables, text + key numerics, native speaker notes.
                       Differences here are candidate losses.

Confirmed detection targets
---------------------------
  * A package picture whose part keeps the same name (ppt/media/image1.png)
    while its bytes were replaced -> reported as "replaced_same_path".
  * Pictures nested inside groups -> every object records its slide/shape chain
    and a group depth, so a grouped image is never missed.
  * Assignment is verified along the real slide -> slide-layout -> slide-master
    -> active-theme chain, comparing canonical OOXML content (package-scoped
    relationship ids resolved), so a different master colour palette is caught
    even when names, sizes and placeholder geometry match. Notes-only themes
    (reachable only from the notes master) are ignored on purpose.
  * A chart whose cached chart XML is byte-identical but whose referenced
    editable embedded workbook changed -> reported as
    "changed_embedded_workbook", not as "retained".

Honest limits
-------------
  * Read-only. It never edits or saves a deck.
  * It does not render, so it cannot prove font substitution or overflow.
  * It inspects native charts but never edits them; it cannot see inside OLE,
    SmartArt, ink or embedded media beyond naming them as unsupported.
  * .pptx/.potx only. `inspect`/`diff` are structural, not a quality review.

Deps: python-pptx (>=0.6.21) only.
"""

import argparse
from collections import Counter
import hashlib
import io
import json
import os
import re
import sys
import zipfile
import xml.etree.ElementTree as ET

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.shapes.group import GroupShape

EMU_PER_IN = 914400
CHART_NS = "http://schemas.openxmlformats.org/drawingml/2006/chart"
REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
THEME_RELTYPE = REL_NS + "/theme"
SLIDE_MASTER_RELTYPE = REL_NS + "/slideMaster"
PACKAGE_RELTYPE = REL_NS + "/package"
SML_SHEET_CT = ("application/vnd.openxmlformats-officedocument"
                ".spreadsheetml.sheet")

# Numbers that matter for scientific claims: integers, decimals, percents,
# thousands separators and scientific notation.
_NUM_RE = re.compile(r"[-+]?\d[\d,]*(?:\.\d+)?(?:[eE][-+]?\d+)?%?")

_STYPE_NAME = {}
for _k in ("EMBEDDED_OLE_OBJECT", "LINKED_OLE_OBJECT", "OLE_CONTROL_OBJECT",
           "DIAGRAM", "MEDIA", "WEB_VIDEO", "INK", "IGX_GRAPHIC", "CANVAS",
           "PICTURE", "GROUP", "TABLE", "CHART"):
    _v = getattr(MSO_SHAPE_TYPE, _k, None)
    if _v is not None:
        _STYPE_NAME[_v] = _k


# --------------------------------------------------------------------------- #
# small helpers
# --------------------------------------------------------------------------- #
def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def key_numerics(text):
    """Order-preserving unique numeric tokens in a text blob."""
    seen, out = set(), []
    for tok in _NUM_RE.findall(text or ""):
        if tok not in seen:
            seen.add(tok)
            out.append(tok)
    return out


def open_presentation(path):
    """Open a .pptx, or a .potx via an in-memory copy with fixed content type."""
    if not str(path).lower().endswith(".potx"):
        return Presentation(path)
    buffer = io.BytesIO()
    with zipfile.ZipFile(path) as zin, zipfile.ZipFile(buffer, "w") as zout:
        for info in zin.infolist():
            data = zin.read(info.filename)
            if info.filename == "[Content_Types].xml":
                data = data.replace(
                    b"application/vnd.openxmlformats-officedocument.presentationml.template.main+xml",
                    b"application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml")
            zout.writestr(info, data)
    buffer.seek(0)
    return Presentation(buffer)


def theme_fonts_from_zip(path):
    out = {}
    with zipfile.ZipFile(path) as z:
        for name in sorted(n for n in z.namelist()
                           if n.startswith("ppt/theme/") and n.endswith(".xml")):
            xml = z.read(name).decode("utf-8", "replace")
            major = re.search(r'<a:majorFont>.*?<a:latin[^>]*typeface="([^"]*)"', xml, re.S)
            minor = re.search(r'<a:minorFont>.*?<a:latin[^>]*typeface="([^"]*)"', xml, re.S)
            out[name] = {"major": major.group(1) if major else None,
                         "minor": minor.group(1) if minor else None}
    return out


def _theme_fonts_from_blob(blob):
    """Major/minor latin typefaces from one theme part's XML bytes."""
    xml = blob.decode("utf-8", "replace")
    major = re.search(r'<a:majorFont>.*?<a:latin[^>]*typeface="([^"]*)"', xml, re.S)
    minor = re.search(r'<a:minorFont>.*?<a:latin[^>]*typeface="([^"]*)"', xml, re.S)
    return {"major": major.group(1) if major else None,
            "minor": minor.group(1) if minor else None}


# --------------------------------------------------------------------------- #
# canonical OOXML comparison (assigned chain: slide -> layout -> master -> theme)
# --------------------------------------------------------------------------- #
def _related_part(part, reltype):
    """Resolve a package-scoped relationship id to its internal target part.

    Part names and r:ids are package-scoped, so the actual slide->layout->
    slide-master->theme chain is walked through relationships instead of by
    matching part-name strings across packages.
    """
    if part is None:
        return None
    try:
        rels = list(part.rels.values())
    except Exception:
        return None
    for rel in rels:
        try:
            if rel.reltype == reltype and not rel.is_external:
                return rel.target_part
        except Exception:
            continue
    return None


def _resolve_rel_ids(root, part):
    """Replace package-scoped references with relation and asset identity."""
    try:
        rels = part.rels
    except Exception:
        rels = None
    prefix = "{%s}" % REL_NS
    for el in root.iter():
        for key in list(el.attrib):
            if not key.startswith(prefix):
                continue
            value = el.attrib[key]
            token = value
            if rels is not None:
                try:
                    rel = rels.get(value)
                except Exception:
                    rel = None
                if rel is not None:
                    if getattr(rel, "is_external", False):
                        token = "external:%s" % (getattr(rel, "target_ref", "") or "")
                    else:
                        target = rel.target_part
                        # The slide chain checks structural parts separately.
                        # Hash resource bytes such as a master logo or background.
                        token = rel.reltype
                        if not rel.reltype.endswith(("/slideLayout", "/slideMaster")):
                            token += ":" + sha256_bytes(target.blob)
            el.attrib[key] = token


def _canonicalize_element(el):
    """Deterministic attribute order and pretty-print whitespace removal.

    Only whitespace that contains a line break is treated as insignificant
    formatting; a meaningful single space in a text node is preserved.
    """
    if el.attrib:
        items = sorted(el.attrib.items())
        el.attrib.clear()
        el.attrib.update(items)
    if (el.text is not None and not el.text.strip()
            and ("\n" in el.text or "\r" in el.text)):
        el.text = None
    if (el.tail is not None and not el.tail.strip()
            and ("\n" in el.tail or "\r" in el.tail)):
        el.tail = None
    for child in el:
        _canonicalize_element(child)


def _xml_part_sha256(part):
    """Canonical content hash of an XML part with relationships resolved."""
    if part is None:
        return None
    try:
        blob = part.blob
    except Exception:
        return None
    try:
        root = ET.fromstring(blob)
    except ET.ParseError:
        return sha256_bytes(blob)
    _resolve_rel_ids(root, part)
    _canonicalize_element(root)
    return sha256_bytes(ET.tostring(root, encoding="utf-8"))


def media_from_zip(path):
    rows = []
    with zipfile.ZipFile(path) as z:
        for name in sorted(n for n in z.namelist() if n.startswith("ppt/media/")):
            data = z.read(name)
            rows.append({
                "part": name,
                "bytes": len(data),
                "ext": os.path.splitext(name)[1].lstrip(".").lower() or None,
                "sha256": sha256_bytes(data),
            })
    return rows


# --------------------------------------------------------------------------- #
# per-object readers
# --------------------------------------------------------------------------- #
def _unsupported_reasons(shape, stype):
    reasons = []
    name = _STYPE_NAME.get(stype)
    mapping = {
        "EMBEDDED_OLE_OBJECT": "OLE embedded object: not read/edited; preservation not verified",
        "LINKED_OLE_OBJECT": "OLE linked object: not read/edited; preservation not verified",
        "OLE_CONTROL_OBJECT": "OLE control: not read/edited; preservation not verified",
        "DIAGRAM": "SmartArt/diagram: not read/edited; preservation not verified",
        "MEDIA": "embedded media: not extracted; preservation not verified",
        "WEB_VIDEO": "web video: not extracted; preservation not verified",
        "INK": "ink: not read; preservation not verified",
        "IGX_GRAPHIC": "IGX graphic: not read; preservation not verified",
        "CANVAS": "canvas: not read; preservation not verified",
    }
    if name in mapping:
        reasons.append(mapping[name])
    try:
        tag = shape.element.tag
    except Exception:
        tag = ""
    if tag.endswith("}graphicFrame") and not reasons:
        reasons.append("graphic frame not recognized as chart/table: not read")
    try:
        if "AlternateContent" in shape.element.xml:
            reasons.append("mc:AlternateContent fallback present "
                           "(modern object may be represented by a picture)")
    except Exception:
        pass
    return reasons


def _picture_info(shape, slide):
    image = shape.image
    blob = image.blob
    part = None
    try:
        r_id = shape._element.blip_rId
        part = str(slide.part.related_part(r_id).partname)
    except Exception:
        part = None
    try:
        crop = [round(shape.crop_left, 6), round(shape.crop_top, 6),
                round(shape.crop_right, 6), round(shape.crop_bottom, 6)]
    except Exception:
        crop = [0.0, 0.0, 0.0, 0.0]
    alt = None
    try:
        alt = shape._element._nvXxPr.cNvPr.get("descr")
    except Exception:
        pass
    return {
        "part": part,
        "sha256": sha256_bytes(blob),
        "sha1": getattr(image, "sha1", None),
        "ext": getattr(image, "ext", None),
        "bytes": len(blob),
        "crop_ltrb": crop,
        "size_emu": {"w": int(shape.width or 0), "h": int(shape.height or 0)},
        "alt_text": alt,
    }


def _parse_chart_series(xml_bytes):
    series = []
    if not xml_bytes:
        return series
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError:
        return series
    for ser in root.iter("{%s}ser" % CHART_NS):
        name = None
        tx = ser.find("{%s}tx" % CHART_NS)
        if tx is not None:
            v = tx.find(".//{%s}v" % CHART_NS)
            name = v.text if v is not None else None
        cats = []
        cat = ser.find("{%s}cat" % CHART_NS)
        if cat is not None:
            for pt in cat.iter("{%s}pt" % CHART_NS):
                v = pt.find("{%s}v" % CHART_NS)
                cats.append(v.text if v is not None else None)
        vals = []
        val = ser.find("{%s}val" % CHART_NS)
        if val is not None:
            for pt in val.iter("{%s}pt" % CHART_NS):
                v = pt.find("{%s}v" % CHART_NS)
                vals.append(v.text if v is not None else None)
        series.append({"name": name, "categories": cats, "values": vals})
    return series


def _chart_part_name(chart, slide, shape):
    """Resolve the chart part from python-pptx, else from the graphicFrame r:id."""
    try:
        return str(chart.part.partname)
    except Exception:
        pass
    try:
        rel_ns = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
        node = shape.element.find(".//{%s}chart" % CHART_NS)
        r_id = node.get("{%s}id" % rel_ns) if node is not None else None
        if r_id:
            return str(slide.part.related_part(r_id).partname)
    except Exception:
        pass
    return None


def _chart_workbook_info(chart):
    """Locate the chart's embedded editable workbook, if it has one.

    Charts backed only by cached values (no embedded .xlsx) return (None, None)
    and are still handled: they are compared by their chart XML alone.
    """
    try:
        chart_part = chart.part
    except Exception:
        return None, None
    try:
        rels = list(chart_part.rels.values())
    except Exception:
        rels = []
    for rel in rels:
        try:
            if rel.is_external:
                continue
            reltype = getattr(rel, "reltype", "") or ""
            target = rel.target_part
            content_type = getattr(target, "content_type", "") or ""
        except Exception:
            continue
        if content_type == SML_SHEET_CT or reltype == PACKAGE_RELTYPE:
            try:
                blob = target.blob
            except Exception:
                blob = None
            return (str(target.partname),
                    sha256_bytes(blob) if blob is not None else None)
    return None, None


def _chart_info(chart, slide, shape):
    part = _chart_part_name(chart, slide, shape)
    xml_bytes = None
    try:
        xml_bytes = chart.part.blob
    except Exception:
        xml_bytes = None
    if xml_bytes is None:
        try:
            xml_bytes = chart._chartSpace.xml.encode("utf-8")
        except Exception:
            xml_bytes = b""
    try:
        chart_type = str(chart.chart_type)
    except Exception:
        chart_type = None
    series = _parse_chart_series(xml_bytes)
    workbook_part, workbook_sha = _chart_workbook_info(chart)
    return {
        "part": part,
        "shape_id": shape.shape_id,
        "chart_type": chart_type,
        "xml_sha256": sha256_bytes(xml_bytes),
        "series_count": len(series),
        "series": series,
        "workbook_part": workbook_part,
        "workbook_sha256": workbook_sha,
    }


def _table_info(shape):
    table = shape.table
    cells = [[cell.text for cell in row.cells] for row in table.rows]
    flat = " ".join(text for row in cells for text in row)
    return {"rows": len(table.rows), "cols": len(table.columns),
            "cells": cells, "numerics": key_numerics(flat)}


def _placeholder_box(ph):
    box = {}
    for key in ("left", "top", "width", "height"):
        try:
            value = getattr(ph, key)
        except Exception:
            value = None
        box[key] = int(value) if value is not None else None
    return box


# --------------------------------------------------------------------------- #
# recursive shape walk (nested groups included)
# --------------------------------------------------------------------------- #
def _walk(shapes, prefix, depth, slide, slide_part, acc):
    for shape in shapes:
        name = getattr(shape, "name", None) or "shape"
        chain = "%s / %s" % (prefix, name)
        try:
            stype = shape.shape_type
        except Exception:
            stype = None

        if isinstance(shape, GroupShape):
            entry = {"kind": "group", "chain": chain, "depth": depth, "name": name}
            acc["groups"].append(entry)
            acc["objects"].append(entry)
            _walk(shape.shapes, chain, depth + 1, slide, slide_part, acc)
            continue

        if getattr(shape, "has_chart", False):
            info = _chart_info(shape.chart, slide, shape)
            info.update({"chain": chain, "depth": depth, "name": name})
            acc["charts"].append(info)
            acc["objects"].append({"kind": "chart", "chain": chain, "depth": depth,
                                   "name": name, "part": info.get("part"),
                                   "series": info["series"]})
            continue

        if getattr(shape, "has_table", False):
            info = _table_info(shape)
            info.update({"chain": chain, "depth": depth, "name": name, "part": slide_part})
            acc["tables"].append(info)
            acc["objects"].append({"kind": "table", "chain": chain, "depth": depth, "name": name})
            continue

        if stype == MSO_SHAPE_TYPE.PICTURE:
            try:
                info = _picture_info(shape, slide)
            except Exception as ex:
                entry = {"kind": "unsupported", "chain": chain, "depth": depth,
                         "name": name,
                         "reasons": ["picture could not be read (linked/unsupported image): %s" % ex]}
                acc["unsupported"].append(entry)
                acc["objects"].append(entry)
                continue
            info.update({"chain": chain, "depth": depth, "name": name})
            acc["pictures"].append(info)
            acc["objects"].append({"kind": "picture", "chain": chain, "depth": depth,
                                   "name": name, "part": info.get("part"),
                                   "sha256": info.get("sha256")})
            continue

        reasons = _unsupported_reasons(shape, stype)
        text = shape.text_frame.text if getattr(shape, "has_text_frame", False) else ""
        if reasons:
            entry = {"kind": "unsupported", "chain": chain, "depth": depth,
                     "name": name, "reasons": reasons}
            acc["unsupported"].append(entry)
            acc["objects"].append(entry)
        if text and text.strip():
            entry = {"kind": "text", "chain": chain, "depth": depth, "name": name,
                     "text": text, "numerics": key_numerics(text)}
            acc["texts"].append(entry)
            acc["objects"].append(entry)
        if not reasons and not (text and text.strip()):
            acc["objects"].append({"kind": "other", "chain": chain, "depth": depth,
                                   "name": name, "shape_type": _STYPE_NAME.get(stype, str(stype))})


# --------------------------------------------------------------------------- #
# deck inventory
# --------------------------------------------------------------------------- #
def inspect(path):
    """Full read-only inventory of a source or destination deck."""
    prs = open_presentation(path)
    slide_size = {
        "width_emu": int(prs.slide_width), "height_emu": int(prs.slide_height),
        "width_in": round(prs.slide_width / EMU_PER_IN, 3),
        "height_in": round(prs.slide_height / EMU_PER_IN, 3),
    }

    masters = []
    for mi, master in enumerate(prs.slide_masters):
        master_part = master.part
        theme_part = _related_part(master_part, THEME_RELTYPE)
        theme_sha = _xml_part_sha256(theme_part)
        theme_fonts = None
        if theme_part is not None:
            try:
                theme_fonts = _theme_fonts_from_blob(theme_part.blob)
            except Exception:
                theme_fonts = None
        layouts = []
        for li, layout in enumerate(master.slide_layouts):
            placeholders = []
            for ph in layout.placeholders:
                pf = ph.placeholder_format
                box = _placeholder_box(ph)
                placeholders.append({
                    "idx": pf.idx, "type": str(pf.type), "name": ph.name,
                    "has_size": bool(box["width"] and box["height"]),
                    "box_emu": box,
                })
            layouts.append({"index": li, "name": layout.name,
                            "placeholders": placeholders,
                            "part": str(layout.part.partname),
                            "content_sha256": _xml_part_sha256(layout.part)})
        masters.append({
            "index": mi,
            "layout_count": len(layouts),
            "part": str(master_part.partname),
            "content_sha256": _xml_part_sha256(master_part),
            "theme": {
                "part": str(theme_part.partname) if theme_part is not None else None,
                "content_sha256": theme_sha,
                "fonts": theme_fonts,
            },
            "layouts": layouts,
        })

    # Active theme fonts only: any theme reachable from a slide master. A
    # notes-only theme (referenced by the notes master, not a slide master) is
    # deliberately excluded so adding native notes cannot look like a mismatch.
    active_theme_fonts = []
    for master in masters:
        fonts = (master.get("theme") or {}).get("fonts")
        if fonts is not None and fonts not in active_theme_fonts:
            active_theme_fonts.append(fonts)

    slides = []
    media_uses = {}
    for n, slide in enumerate(prs.slides, start=1):
        slide_part = str(slide.part.partname)
        layout = slide.slide_layout
        try:
            layout_part = str(layout.part.partname)
        except Exception:
            layout_part = None
        # Real assignment chain: slide -> layout -> slide-master -> active theme.
        layout_master_part = _related_part(layout.part, SLIDE_MASTER_RELTYPE)
        if layout_master_part is None:
            try:
                layout_master_part = layout.slide_master.part
            except Exception:
                layout_master_part = None
        active_theme_part = (_related_part(layout_master_part, THEME_RELTYPE)
                             if layout_master_part is not None else None)
        layout_sha = _xml_part_sha256(layout.part)
        master_sha = _xml_part_sha256(layout_master_part)
        theme_sha = _xml_part_sha256(active_theme_part)
        master_index = None
        layout_index = None
        for mi, master in enumerate(prs.slide_masters):
            for li, candidate in enumerate(master.slide_layouts):
                try:
                    if layout_part and str(candidate.part.partname) == layout_part:
                        master_index = mi
                        layout_index = li
                        break
                except Exception:
                    continue
            if master_index is not None:
                break
        acc = {"objects": [], "groups": [], "pictures": [], "charts": [],
               "tables": [], "texts": [], "unsupported": []}
        _walk(slide.shapes, "Slide %d" % n, 0, slide, slide_part, acc)

        notes = None
        notes_part = None
        if slide.has_notes_slide:
            notes = slide.notes_slide.notes_text_frame.text or ""
            try:
                notes_part = str(slide.notes_slide.part.partname)
            except Exception:
                notes_part = None

        for pic in acc["pictures"]:
            if pic.get("part"):
                media_uses.setdefault(pic["part"], []).append(pic["chain"])

        slides.append({
            "slide": n,
            "slide_id": slide.slide_id,
            "slide_part": slide_part,
            "layout": layout.name,
            "layout_part": layout_part,
            "layout_content_sha256": layout_sha,
            "master_part": (str(layout_master_part.partname)
                            if layout_master_part is not None else None),
            "master_content_sha256": master_sha,
            "theme_part": (str(active_theme_part.partname)
                           if active_theme_part is not None else None),
            "theme_content_sha256": theme_sha,
            "master_index": master_index,
            "layout_index": layout_index,
            "notes": {"present": notes is not None,
                      "part": notes_part,
                      "text": notes or "",
                      "numerics": key_numerics(notes or "")},
            "object_count": len(acc["objects"]),
            "objects": acc["objects"],
            "groups": acc["groups"],
            "pictures": acc["pictures"],
            "charts": acc["charts"],
            "tables": acc["tables"],
            "texts": acc["texts"],
            "unsupported": acc["unsupported"],
        })

    all_media = media_from_zip(path)
    referenced = set(media_uses)
    for m in all_media:
        m["used_by"] = media_uses.get(m["part"], [])
    orphans = sorted(m["part"] for m in all_media if m["part"] not in referenced)

    unsupported = []
    for s in slides:
        for u in s["unsupported"]:
            unsupported.append({"slide": s["slide"], "chain": u["chain"],
                                "reasons": u["reasons"]})

    return {
        "file": str(path),
        "sha256": sha256_file(path),
        "template": {
            "slide_size": slide_size,
            "theme_fonts": theme_fonts_from_zip(path),
            "active_theme_fonts": active_theme_fonts,
            "masters": masters,
        },
        "slide_count": len(slides),
        "media": all_media,
        "media_orphans": orphans,
        "media_uses": media_uses,
        "slides": slides,
        "unsupported": unsupported,
    }


# --------------------------------------------------------------------------- #
# diff
# --------------------------------------------------------------------------- #
def _charts_by_slide(deck):
    out = {}
    for s in deck["slides"]:
        if s["charts"]:
            out[s["slide"]] = s["charts"]
    return out


def _series_tuple(chart):
    return [(ser.get("name"), tuple(ser.get("categories") or []),
             tuple(ser.get("values") or [])) for ser in chart.get("series", [])]


def _chart_identity(chart):
    """Exact identity used to pre-pair genuinely unchanged charts.

    The embedded workbook is part of the identity: a byte-identical chart XML
    whose editable workbook changed must not pre-pair as "retained".
    """
    return (chart.get("xml_sha256"), chart.get("chart_type"),
            tuple(_series_tuple(chart)), chart.get("workbook_sha256"))


def _slide_text(slide):
    """All visible text plus table cells, for numeric preservation checks."""
    parts = [t["text"] for t in slide["texts"]]
    for table in slide["tables"]:
        for row in table["cells"]:
            parts.append(" | ".join(row))
    return "\n".join(parts)


def placed_picture_hashes(deck):
    return Counter(picture["sha256"] for slide in deck["slides"]
                   for picture in slide["pictures"] if picture.get("sha256"))


def target_template_report(target, destination):
    """Verify the destination's real slide -> layout -> master -> theme chain.

    Comparison is content-based (canonical OOXML with relationships resolved),
    not by layout name/geometry or by package-scoped part names, so a different
    master colour palette is caught even when names and placeholder boxes match.
    Notes-only themes are excluded because they are reached from the notes
    master, never from a slide master.
    """
    expected = target["template"]
    actual = destination["template"]
    expected_masters = expected["masters"]

    # Chains the assigned template actually offers.
    expected_layout_sigs = set()
    expected_master_sigs = set()
    expected_theme_sigs = set()
    valid_chains = set()
    for master in expected_masters:
        master_sig = master.get("content_sha256")
        theme_sig = (master.get("theme") or {}).get("content_sha256")
        expected_master_sigs.add(master_sig)
        expected_theme_sigs.add(theme_sig)
        for layout in master["layouts"]:
            layout_sig = layout.get("content_sha256")
            expected_layout_sigs.add(layout_sig)
            valid_chains.add((layout_sig, master_sig, theme_sig))

    mismatches = []
    chain_mismatches = []
    theme_mismatch_slides = []
    master_mismatch_slides = []
    layout_mismatch_slides = []
    for slide in destination["slides"]:
        layout_sig = slide.get("layout_content_sha256")
        master_sig = slide.get("master_content_sha256")
        theme_sig = slide.get("theme_content_sha256")
        chain = (layout_sig, master_sig, theme_sig)
        reasons = []
        if layout_sig not in expected_layout_sigs:
            reasons.append("layout")
        if master_sig not in expected_master_sigs:
            reasons.append("master")
        if theme_sig not in expected_theme_sigs:
            reasons.append("theme")
        if not reasons and chain not in valid_chains:
            # Each part exists in the template but not in this combination.
            reasons.append("chain")
        if not reasons:
            continue
        mismatches.append(slide["slide"])
        if "layout" in reasons:
            layout_mismatch_slides.append(slide["slide"])
        if "master" in reasons:
            master_mismatch_slides.append(slide["slide"])
        if "theme" in reasons:
            theme_mismatch_slides.append(slide["slide"])
        chain_mismatches.append({
            "slide": slide["slide"],
            "reasons": reasons,
            "layout": slide.get("layout"),
            "layout_part": slide.get("layout_part"),
            "master_part": slide.get("master_part"),
            "theme_part": slide.get("theme_part"),
            "layout_content_sha256": layout_sig,
            "master_content_sha256": master_sig,
            "theme_content_sha256": theme_sig,
        })

    expected_fonts = expected.get("active_theme_fonts", [])
    actual_fonts = actual.get("active_theme_fonts", [])
    size_matches = expected["slide_size"] == actual["slide_size"]
    fonts_match = expected_fonts == actual_fonts
    chain_matches = not mismatches
    return {
        "assigned_size_matches": size_matches,
        "assigned_theme_fonts_match": fonts_match,
        "slides_with_unrecognized_layout": mismatches,
        # Precise, additive diagnostics ("theme", "layout", "master", "chain").
        "assigned_template_matches": size_matches and fonts_match and chain_matches,
        "assigned_chain_matches": chain_matches,
        "assigned_theme_matches": not theme_mismatch_slides,
        "assigned_master_matches": not master_mismatch_slides,
        "assigned_layout_matches": not layout_mismatch_slides,
        "slides_with_mismatched_theme": theme_mismatch_slides,
        "slides_with_mismatched_master": master_mismatch_slides,
        "slides_with_mismatched_layout": layout_mismatch_slides,
        "chain_mismatches": chain_mismatches,
        "notes_only_themes_ignored": True,
    }


def diff(source, destination, target=None):
    """Compare two decks, separating template changes from source losses."""
    a = inspect(source)
    b = inspect(destination)

    template = {
        "slide_size": {
            "source": a["template"]["slide_size"],
            "destination": b["template"]["slide_size"],
            "changed": a["template"]["slide_size"] != b["template"]["slide_size"],
        },
        "theme_fonts": {
            "source": a["template"]["theme_fonts"],
            "destination": b["template"]["theme_fonts"],
            "changed": a["template"]["theme_fonts"] != b["template"]["theme_fonts"],
        },
        "master_layout_counts": {
            "source": [m["layout_count"] for m in a["template"]["masters"]],
            "destination": [m["layout_count"] for m in b["template"]["masters"]],
        },
    }

    am = {m["part"]: m for m in a["media"]}
    bm = {m["part"]: m for m in b["media"]}
    common = sorted(set(am) & set(bm))
    media = {
        "replaced_same_path": [],
        "identical": [],
        "removed": sorted(set(am) - set(bm)),
        "added": sorted(set(bm) - set(am)),
    }
    for part in common:
        if am[part]["sha256"] == bm[part]["sha256"]:
            media["identical"].append(part)
        else:
            media["replaced_same_path"].append({
                "part": part,
                "source_sha256": am[part]["sha256"],
                "destination_sha256": bm[part]["sha256"],
                "source_used_by": am[part].get("used_by", []),
                "destination_used_by": bm[part].get("used_by", []),
            })

    old_hashes, new_hashes = placed_picture_hashes(a), placed_picture_hashes(b)
    media["placed_pictures_missing_by_hash"] = dict(old_hashes - new_hashes)
    media["placed_pictures_added_by_hash"] = dict(new_hashes - old_hashes)

    # pictures nested in groups must never be missed
    grouped = lambda deck: [
        {"slide": s["slide"], "chain": p["chain"], "part": p.get("part"),
         "sha256": p.get("sha256"), "crop_ltrb": p.get("crop_ltrb")}
        for s in deck["slides"] for p in s["pictures"] if p.get("depth", 0) > 0
    ]
    groups = {"source": grouped(a), "destination": grouped(b)}

    ca, cb = _charts_by_slide(a), _charts_by_slide(b)
    charts = []
    for slide_no in sorted(set(ca) | set(cb)):
        xs, ys = ca.get(slide_no, []), cb.get(slide_no, [])
        # Pre-pair identically retained charts before positional comparison so
        # a source chart kept after an earlier extra target chart is reported
        # retained, not as a change caused by the shifted index.
        y_buckets = {}
        for j, y in enumerate(ys):
            y_buckets.setdefault(_chart_identity(y), []).append(j)
        paired_x, paired_y = set(), set()
        for i, x in enumerate(xs):
            bucket = y_buckets.get(_chart_identity(x))
            if not bucket:
                continue
            j = bucket.pop(0)
            paired_x.add(i)
            paired_y.add(j)
            y = ys[j]
            charts.append({"slide": slide_no, "chain": y["chain"],
                           "status": "retained",
                           "source_type": x["chart_type"], "destination_type": y["chart_type"],
                           "chart_xml_changed": False,
                           "chart_workbook_changed": False,
                           "source_workbook_sha256": x.get("workbook_sha256"),
                           "destination_workbook_sha256": y.get("workbook_sha256")})
        xs = [x for i, x in enumerate(xs) if i not in paired_x]
        ys = [y for j, y in enumerate(ys) if j not in paired_y]
        for i in range(max(len(xs), len(ys))):
            if i >= len(xs):
                charts.append({"slide": slide_no, "chain": ys[i]["chain"],
                               "status": "added_native_chart",
                               "workbook_sha256": ys[i].get("workbook_sha256")})
            elif i >= len(ys):
                charts.append({"slide": slide_no, "chain": xs[i]["chain"],
                               "status": "removed_native_chart",
                               "workbook_sha256": xs[i].get("workbook_sha256")})
            else:
                x, y = xs[i], ys[i]
                xml_changed = x["xml_sha256"] != y["xml_sha256"]
                workbook_changed = (x.get("workbook_sha256")
                                    != y.get("workbook_sha256"))
                if _series_tuple(x) == _series_tuple(y):
                    chart_type_changed = x["chart_type"] != y["chart_type"]
                    if workbook_changed and not xml_changed and not chart_type_changed:
                        # Cached chart XML unchanged but the editable embedded
                        # workbook changed: a real edit, never "retained".
                        status = "changed_embedded_workbook"
                    elif chart_type_changed:
                        status = "changed_chart_type"
                    else:
                        status = "retained"
                    charts.append({
                        "slide": slide_no, "chain": y["chain"], "status": status,
                        "source_type": x["chart_type"], "destination_type": y["chart_type"],
                        "chart_xml_changed": xml_changed,
                        "chart_workbook_changed": workbook_changed,
                        "source_workbook_sha256": x.get("workbook_sha256"),
                        "destination_workbook_sha256": y.get("workbook_sha256"),
                        "source_workbook_part": x.get("workbook_part"),
                        "destination_workbook_part": y.get("workbook_part"),
                    })
                else:
                    charts.append({
                        "slide": slide_no, "chain": y["chain"], "status": "changed_or_corrupted",
                        "source": {"part": x.get("part"), "series": x["series"],
                                   "workbook_sha256": x.get("workbook_sha256")},
                        "destination": {"part": y.get("part"), "series": y["series"],
                                        "workbook_sha256": y.get("workbook_sha256")},
                        "chart_workbook_changed": workbook_changed,
                    })

    slides = []
    for i in range(max(len(a["slides"]), len(b["slides"]))):
        if i >= len(a["slides"]):
            slides.append({"slide": i + 1, "change": "added"})
            continue
        if i >= len(b["slides"]):
            slides.append({"slide": i + 1, "change": "removed"})
            continue
        x, y = a["slides"][i], b["slides"][i]
        tx = _slide_text(x)
        ty = _slide_text(y)
        na, nb = Counter(_NUM_RE.findall(tx)), Counter(_NUM_RE.findall(ty))
        notes_a = Counter(_NUM_RE.findall(x["notes"]["text"]))
        notes_b = Counter(_NUM_RE.findall(y["notes"]["text"]))
        rec = {
            "slide": i + 1,
            "source_layout": x["layout"], "destination_layout": y["layout"],
            "text_changed": tx != ty,
            "source_master_index": x["master_index"], "destination_master_index": y["master_index"],
            "source_layout_index": x["layout_index"], "destination_layout_index": y["layout_index"],
            "numerics_removed": dict(na - nb),
            "numerics_added": dict(nb - na),
            "notes_changed": x["notes"]["text"] != y["notes"]["text"],
            "notes_numerics_removed": dict(notes_a - notes_b),
            "notes_numerics_added": dict(notes_b - notes_a),
            "tables_changed": [table["cells"] for table in x["tables"]] != [table["cells"] for table in y["tables"]],
        }
        slides.append(rec)

    return {
        "source": str(source),
        "destination": str(destination),
        "source_sha256": a["sha256"],
        "destination_sha256": b["sha256"],
        "template_changes": template,
        "assigned_template_checks": target_template_report(inspect(target), b) if target else None,
        "slide_count": {"source": a["slide_count"], "destination": b["slide_count"]},
        "media": media,
        "pictures_in_groups": groups,
        "charts": charts,
        "slides": slides,
        "unsupported": {
            "source": a["unsupported"],
            "destination": b["unsupported"],
            "note": "these objects are named, not verified as preserved",
        },
    }


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def main(argv=None):
    ap = argparse.ArgumentParser(description="native-object deck inventory / diff")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("inspect", help="inventory one deck")
    p.add_argument("pptx")
    p.add_argument("--out", help="write JSON here instead of stdout")
    p = sub.add_parser("diff", help="compare source vs destination")
    p.add_argument("source")
    p.add_argument("destination")
    p.add_argument("--template", help="actual target template; separate from source preservation")
    p.add_argument("--out", help="write JSON here instead of stdout")
    args = ap.parse_args(argv)

    report = inspect(args.pptx) if args.cmd == "inspect" else diff(args.source, args.destination, args.template)
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(text)
        print("wrote %s" % args.out)
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
