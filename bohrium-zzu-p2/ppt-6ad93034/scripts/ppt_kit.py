#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ppt_kit.py - minimal, text-only python-pptx helper for academic deck skills.

Shared by the four deck packages (paper-to-deck, generation/editing,
evidence-based organization, template/format adaptation). It is deliberately
small and honest about what it cannot do.

What it does:
  * inspect a template's masters / layouts / placeholders (by real types),
  * read theme fonts + slide size straight from the pptx zip,
  * build a NEW deck from a template using the real layouts and placeholders
    (theme font / colour / hierarchy inherited, never force-overwritten),
  * fill any real text placeholder by its exact OOXML clone ``idx`` (the number
    ``inspect`` reports) through an optional per-slide ``placeholder_text`` list,
    so a layout's *other* text slot can be populated without adding a
    non-editable text box,
  * write REAL native PowerPoint speaker notes (notesSlide part),
  * fit a picture into a box without distortion (contain, not stretch),
  * place a *verified* original PDF figure: crop an inspected rectangle, check
    the exact on-page caption, keep the PDF source/page/clip/asset hashes and
    reuse an explicitly selected native picture/object placeholder frame so the
    placed image is a real editable picture, not a slide screenshot,
  * diff two decks slide by slide (text + notes + image content/placement),
  * check a per-page evidence map for missing claim / source anchors,
  * check a report-organization plan (audience, duration, slide budget),
  * a clearly-labelled overflow *estimate* (heuristic, not a renderer).

Honest limits (see README):
  * it does NOT render, so overflow is an estimate and fonts are not verified
    against LibreOffice output - run LibreOffice/pdf export separately,
  * it does NOT edit charts, SmartArt, equations or embedded OLE,
  * it never sets an explicit font name unless the caller asks, so the theme
    inheritance of an assigned template is preserved,
  * it does not invent scientific content; every page must carry its own
    evidence/source anchor supplied by the caller.
  * verified-PDF figure placement needs the sibling ``crop_figure.py`` and
    PyMuPDF (``fitz``); without them only the legacy ``picture.path`` + ``box``
    form is available.

Deps: python-pptx (>=0.6.21). Install on Windows: python3 -m pip install python-pptx
"""

import argparse
import hashlib
import io
import os
import json
import re
import sys
import zipfile
from pathlib import Path

try:
    from pptx import Presentation
    from pptx.util import Inches, Pt
    from pptx.enum.shapes import PP_PLACEHOLDER as P, MSO_SHAPE_TYPE
except ImportError:  # pragma: no cover
    sys.stderr.write(
        "ppt_kit requires python-pptx. Install: python3 -m pip install python-pptx\n"
    )
    raise

EMU_PER_IN = 914400


# --------------------------------------------------------------------------- #
# inspection
# --------------------------------------------------------------------------- #
def deck_size(prs):
    return {
        "width_emu": int(prs.slide_width),
        "height_emu": int(prs.slide_height),
        "width_in": round(prs.slide_width / EMU_PER_IN, 3),
        "height_in": round(prs.slide_height / EMU_PER_IN, 3),
    }


def theme_fonts(pptx_path):
    """Read major/minor latin fonts from every theme part, via the zip."""
    out = {}
    with zipfile.ZipFile(pptx_path) as z:
        names = sorted(
            n for n in z.namelist()
            if n.startswith("ppt/theme/") and n.endswith(".xml")
        )
        for n in names:
            xml = z.read(n).decode("utf-8", "replace")
            major = re.search(r"<a:majorFont>.*?<a:latin[^>]*typeface=\"([^\"]*)\"", xml, re.S)
            minor = re.search(r"<a:minorFont>.*?<a:latin[^>]*typeface=\"([^\"]*)\"", xml, re.S)
            out[n] = {
                "major": major.group(1) if major else None,
                "minor": minor.group(1) if minor else None,
            }
    return out


def media_names(pptx_path):
    with zipfile.ZipFile(pptx_path) as z:
        return sorted(n for n in z.namelist() if n.startswith("ppt/media/"))


def _ph_row(ph):
    pf = ph.placeholder_format
    return {
        "idx": pf.idx,
        "type": str(pf.type),
        "name": ph.name,
        "has_size": bool(ph.width and ph.height),
    }


def open_template(path):
    """Open a PPTX or a standard POTX while preserving its themes and layouts."""
    if not str(path).lower().endswith(".potx"):
        return Presentation(path)
    buffer = io.BytesIO()
    with zipfile.ZipFile(path) as source, zipfile.ZipFile(buffer, "w") as dest:
        for info in source.infolist():
            data = source.read(info)
            if info.filename == "[Content_Types].xml":
                data = data.replace(
                    b"application/vnd.openxmlformats-officedocument.presentationml.template.main+xml",
                    b"application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml",
                )
            dest.writestr(info, data)
    buffer.seek(0)
    return Presentation(buffer)


def inspect(path):
    """Return a JSON-able description of the template's real structure."""
    prs = open_template(path)
    result = {
        "file": path,
        "size": deck_size(prs),
        "theme_fonts": theme_fonts(path),
        "media": media_names(path),
        "slide_count": len(prs.slides._sldIdLst),
        "masters": [],
    }
    for mi, master in enumerate(prs.slide_masters):
        m = {"index": mi, "layouts": []}
        for li, layout in enumerate(master.slide_layouts):
            m["layouts"].append({
                "index": li,
                "name": layout.name,
                "placeholders": [_ph_row(ph) for ph in layout.placeholders],
            })
        result["masters"].append(m)
    return result


# --------------------------------------------------------------------------- #
# layout / placeholder selection (robust to label wording)
# --------------------------------------------------------------------------- #
def _types(layout_or_slide):
    return [ph.placeholder_format.type for ph in layout_or_slide.placeholders]


def pick_layout(prs, kind="content"):
    """Choose a layout by placeholder *signature*, not by its label text."""
    best, best_score = None, None
    for layout in prs.slide_layouts:
        t = _types(layout)
        has_title = (P.TITLE in t) or (P.CENTER_TITLE in t)
        has_body = (P.BODY in t) or (P.OBJECT in t)
        has_sub = (P.SUBTITLE in t)
        n_body = sum(1 for x in t if x in (P.BODY, P.OBJECT))
        if kind == "title":
            score = (P.CENTER_TITLE in t, has_sub, has_title and not has_body)
        elif kind == "section":
            score = (has_title and not has_body, P.CENTER_TITLE in t, has_sub)
        elif kind == "title_only":
            score = (has_title and not has_body and not has_sub, has_title)
        elif kind == "two_content":
            score = (n_body >= 2, has_title and has_body)
        else:  # content
            score = (has_title and has_body and not has_sub, has_body)
        if best is None or score > best_score:
            best, best_score = layout, score
    return best


def _first_ph(slide, names):
    wanted = [getattr(P, n) for n in names]
    for ph in slide.placeholders:
        if ph.placeholder_format.type in wanted:
            return ph
    return None


def fill_placeholder(ph, text, font_size=None, bold=None, font_name=None):
    """Set placeholder text. Theme font is preserved unless font_name given."""
    if isinstance(text, str):
        lines = [text]
    else:
        lines = list(text)
    tf = ph.text_frame
    tf.word_wrap = True
    tf.text = lines[0] if lines else ""
    for line in lines[1:]:
        tf.add_paragraph().text = line
    if font_size or bold is not None or font_name:
        for para in tf.paragraphs:
            for run in para.runs:
                if font_size:
                    run.font.size = Pt(font_size)
                if bold is not None:
                    run.font.bold = bold
                if font_name:  # explicit override only on request
                    run.font.name = font_name
    return ph


def set_notes(slide, notes):
    """Create a real native notesSlide with speaker notes."""
    if isinstance(notes, str):
        notes = [notes]
    slide.notes_slide.notes_text_frame.text = "\n".join(n for n in notes if n)
    return slide


def contain_picture(slide, image_path, box, center=True):
    """Add a picture contained inside box=(left,top,w,h) EMU, no distortion."""
    left, top, w, h = box
    pic = slide.shapes.add_picture(image_path, left, top, width=int(w))
    if pic.height > h:
        pic._element.getparent().remove(pic._element)
        pic = slide.shapes.add_picture(image_path, left, top, height=int(h))
    if center:
        pic.left = int(left + (w - pic.width) / 2)
        pic.top = int(top + (h - pic.height) / 2)
    return pic


# --------------------------------------------------------------------------- #
# build a new deck from a template + page spec
# --------------------------------------------------------------------------- #
class BuildError(ValueError):
    """Build cannot honour the spec without producing an invalid deck."""


def _is_index(value):
    """True for a real non-negative integer. JSON floats such as 0.0 fail."""
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _layout_position(prs, layout):
    """Return the real (master_index, layout_index) of a layout object."""
    target = getattr(getattr(layout, "part", None), "partname", None)
    for mi, master in enumerate(prs.slide_masters):
        for li, candidate in enumerate(master.slide_layouts):
            if candidate is layout or candidate.part.partname == target:
                return mi, li
    return None, None


def _requested_text(value):
    """True only when the page actually asks for non-empty text in a slot."""
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, tuple)):
        return any(_requested_text(v) for v in value)
    return bool(value)


def _is_text_value(value):
    """True for a string or a list/tuple of strings (bullet lines)."""
    if isinstance(value, str):
        return True
    if isinstance(value, (list, tuple)):
        return all(isinstance(v, str) for v in value)
    return False


def _ph_by_idx(slide, idx):
    """Return the slide placeholder whose OOXML clone idx == idx, else None."""
    for ph in slide.placeholders:
        if ph.placeholder_format.idx == idx:
            return ph
    return None


def _placeholder_text_specs(page, page_no):
    """Normalise page["placeholder_text"] into an ordered [(idx, text), ...].

    ``placeholder_text`` is an optional list of exact-slot writes::

        [{"idx": 1, "text": ["left line", "second line"]},
         {"idx": 2, "text": "right column text"}]

    ``idx`` is the real OOXML clone index reported by ``inspect``; ``text`` is
    a string or a list of strings for bullets. The caller fails loudly instead
    of writing an approximate slot when the list or an item is malformed, the
    ``idx`` is not a non-negative integer, an ``idx`` repeats, or ``text`` is
    not string-like.
    """
    raw = page.get("placeholder_text")
    if raw is None:
        return []
    if not isinstance(raw, (list, tuple)):
        raise BuildError(
            "page %d: placeholder_text must be a list of "
            "{\"idx\": <int>, \"text\": <str|[str, ...]>} objects; got %s"
            % (page_no, type(raw).__name__))
    specs = []
    seen = set()
    for pos, item in enumerate(raw):
        label = "placeholder_text[%d]" % pos
        if not isinstance(item, dict):
            raise BuildError(
                "page %d: %s must be an object with 'idx' and 'text'; got %s"
                % (page_no, label, type(item).__name__))
        idx = item.get("idx")
        if not _is_index(idx):
            raise BuildError(
                "page %d: %s 'idx' must be a non-negative integer (got %r)"
                % (page_no, label, idx))
        if "text" not in item:
            raise BuildError("page %d: %s is missing 'text'" % (page_no, label))
        text = item["text"]
        if not _is_text_value(text):
            raise BuildError(
                "page %d: %s 'text' must be a string or a list of strings "
                "(got %r)" % (page_no, label, text))
        if idx in seen:
            raise BuildError(
                "page %d: placeholder_text names idx=%d more than once; each "
                "exact idx may be written only once" % (page_no, idx))
        seen.add(idx)
        specs.append((idx, text))
    return specs


def _resolve_assigned_layout(prs, page, page_no):
    """Validate explicit zero-based indices and return that exact real layout.

    Both indices must be supplied together, be non-negative integers and be in
    range. Anything else raises BuildError so the caller fails loudly instead of
    silently falling back to the default layout.
    """
    has_master = "master_index" in page
    has_layout = "layout_index" in page
    if has_master != has_layout:
        provided = "master_index" if has_master else "layout_index"
        missing = "layout_index" if has_master else "master_index"
        raise BuildError(
            "page %d: %s was supplied without %s; supply both zero-based "
            "indices together or neither" % (page_no, provided, missing)
        )
    master_index, layout_index = page.get("master_index"), page.get("layout_index")
    if not _is_index(master_index) or not _is_index(layout_index):
        raise BuildError(
            "page %d: master_index and layout_index must be non-negative integers "
            "(got master_index=%r, layout_index=%r)"
            % (page_no, master_index, layout_index)
        )
    masters = list(prs.slide_masters)
    if master_index >= len(masters):
        raise BuildError(
            "page %d: master_index %d is out of range; the template has %d master(s)"
            % (page_no, master_index, len(masters))
        )
    layouts = list(masters[master_index].slide_layouts)
    if layout_index >= len(layouts):
        raise BuildError(
            "page %d: layout_index %d is out of range for master %d; that master "
            "has %d layout(s)" % (page_no, layout_index, master_index, len(layouts))
        )
    return layouts[layout_index]


# --------------------------------------------------------------------------- #
# picture placement (legacy file box + verified PDF crop)
# --------------------------------------------------------------------------- #
#: Picture/object placeholder types that may receive a contained picture.
_PICTURE_SLOT_TYPES = (P.PICTURE, P.OBJECT)


def _sha256_file(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def _slug(text):
    slug = re.sub(r"[^0-9A-Za-z]+", "_", text or "").strip("_")
    return slug[:40] or "figure"


def _validate_box(box, page_no):
    """Validate a legacy ``box`` [left, top, width, height] in EMU."""
    if not isinstance(box, (list, tuple)) or len(box) != 4:
        raise BuildError(
            "page %d: picture.box must be [left, top, width, height] in EMU "
            "(got %r)" % (page_no, box))
    values = []
    for value in box:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise BuildError(
                "page %d: picture.box values must be numbers in EMU (got %r)"
                % (page_no, box))
        values.append(int(value))
    if values[2] <= 0 or values[3] <= 0:
        raise BuildError(
            "page %d: picture.box width and height must be positive EMU "
            "(got %r)" % (page_no, box))
    return tuple(values)


def _validate_clip_pts(clip, page_no):
    """Validate ``clip_pts`` [x0, y0, x1, y1] in PDF points."""
    if not isinstance(clip, (list, tuple)) or len(clip) != 4:
        raise BuildError(
            "page %d: picture.clip_pts must be [x0, y0, x1, y1] in PDF points "
            "(got %r)" % (page_no, clip))
    values = []
    for value in clip:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise BuildError(
                "page %d: picture.clip_pts values must be numbers in PDF points "
                "(got %r)" % (page_no, clip))
        values.append(float(value))
    if values[0] >= values[2] or values[1] >= values[3]:
        raise BuildError(
            "page %d: picture.clip_pts needs x0 < x1 and y0 < y1 (got %r)"
            % (page_no, clip))
    return values


def _crop_pdf_figure(source_pdf, page_number, caption, clip_pts, target, dpi):
    """Run the sibling crop validation, keeping it importable without pdf deps."""
    try:
        from crop_figure import crop as crop_pdf
    except ImportError as exc:  # pragma: no cover - depends on local install
        raise BuildError(
            "PDF figure placement needs the sibling crop_figure.py and PyMuPDF "
            "(fitz): install it with 'python -m pip install pymupdf', or use the "
            "legacy picture.path + picture.box form (%s)" % exc)
    return crop_pdf(source_pdf, page_number, caption, clip_pts, target, dpi)


def _fit_picture_in_box(picture, box, center=True):
    """Contain an already-placed picture inside box=(l,t,w,h) EMU, no stretch.

    Used after a native picture placeholder accepts the asset, so the placed
    figure stays a real editable picture while its aspect ratio is preserved.
    """
    left, top, w, h = box
    try:
        px_w, px_h = picture.image.size
        aspect = (px_w / float(px_h)) if px_h else 1.0
    except Exception:
        aspect = (picture.width / float(picture.height)) if picture.height else 1.0
    box_aspect = (w / float(h)) if h else aspect
    if aspect >= box_aspect:
        new_w, new_h = w, int(round(w / aspect))
    else:
        new_h, new_w = h, int(round(h * aspect))
    new_w, new_h = max(1, new_w), max(1, new_h)
    if center:
        picture.left = int(left + (w - new_w) / 2)
        picture.top = int(top + (h - new_h) / 2)
    else:
        picture.left, picture.top = int(left), int(top)
    picture.width, picture.height = int(new_w), int(new_h)
    # Native insertion uses cover/crop by default. The selected PDF clip is
    # already the intended boundary, so retain every pixel in the fitted box.
    picture.crop_left = picture.crop_top = 0.0
    picture.crop_right = picture.crop_bottom = 0.0
    return picture


def _place_file_picture(slide, picture, page_no, spec_dir):
    """Legacy form: ``{"path": ..., "box": [l, t, w, h]}`` in EMU."""
    path = picture.get("path")
    if not isinstance(path, str) or not path.strip():
        raise BuildError(
            "page %d: picture.path must be a non-empty string (absolute or "
            "relative to the spec directory)" % page_no)
    resolved = path
    if spec_dir and not os.path.isabs(resolved):
        resolved = os.path.join(spec_dir, resolved)
    if not os.path.isfile(resolved):
        raise BuildError(
            "page %d: picture.path %r does not exist (resolved to %r)"
            % (page_no, path, resolved))
    box = _validate_box(picture.get("box"), page_no)
    pic = contain_picture(slide, resolved, box)
    return {
        "mode": "file",
        "path": path,
        "resolved_path": resolved,
        "source_sha256": _sha256_file(resolved),
        "asset_sha256": _sha256_file(resolved),
        "box_emu": list(box),
        "native": False,
        "left": int(pic.left),
        "top": int(pic.top),
        "width": int(pic.width),
        "height": int(pic.height),
    }


def _place_pdf_picture(slide, picture, page_no, spec_dir, asset_dir):
    """New form: crop an inspected PDF rectangle into a native slot.

    ``{"source_pdf": ..., "source_page": 1, "caption": "...",
       "clip_pts": [x0, y0, x1, y1], "placeholder_idx": 1}``
    """
    for key in ("source_pdf", "source_page", "caption", "clip_pts"):
        if key not in picture:
            raise BuildError(
                "page %d: PDF picture is missing %r; supply source_pdf, "
                "source_page, caption and clip_pts together" % (page_no, key))
    source_pdf = picture["source_pdf"]
    if not isinstance(source_pdf, str) or not source_pdf.strip():
        raise BuildError(
            "page %d: picture.source_pdf must be a non-empty string (absolute "
            "or relative to the spec directory)" % page_no)
    resolved_pdf = source_pdf
    if spec_dir and not os.path.isabs(resolved_pdf):
        resolved_pdf = os.path.join(spec_dir, resolved_pdf)
    if not os.path.isfile(resolved_pdf):
        raise BuildError(
            "page %d: picture.source_pdf %r does not exist (resolved to %r; "
            "relative paths run from the spec directory)"
            % (page_no, source_pdf, resolved_pdf))
    page_number = picture["source_page"]
    if not _is_index(page_number) or page_number < 1:
        raise BuildError(
            "page %d: picture.source_page must be a positive, 1-based integer "
            "(got %r)" % (page_no, page_number))
    caption = picture["caption"]
    if not isinstance(caption, str) or not caption.strip():
        raise BuildError(
            "page %d: picture.caption must be the exact on-page caption/figure "
            "fragment to verify; an empty caption cannot be confirmed" % page_no)
    clip_pts = _validate_clip_pts(picture["clip_pts"], page_no)
    dpi = picture.get("dpi", 240)
    if isinstance(dpi, bool) or not isinstance(dpi, int) or not (100 <= dpi <= 600):
        raise BuildError(
            "page %d: picture.dpi must be an integer between 100 and 600 "
            "(got %r)" % (page_no, dpi))

    asset = picture.get("asset")
    if asset is not None:
        if not isinstance(asset, str) or not asset.strip():
            raise BuildError(
                "page %d: picture.asset must be a non-empty path when supplied"
                % page_no)
        if spec_dir and not os.path.isabs(asset):
            asset = os.path.join(spec_dir, asset)
    else:
        stem = "figure_p%d_pdf%d_%s" % (page_no, page_number, _slug(caption))
        asset = os.path.join(asset_dir, stem + ".png")
    asset_path = Path(asset)

    # crop_figure.crop re-checks page bounds, clip-in-page and the exact caption.
    try:
        provenance = _crop_pdf_figure(
            Path(resolved_pdf), page_number, caption, clip_pts, asset_path, dpi)
    except BuildError:
        raise
    except (OSError, ValueError, RuntimeError) as exc:
        raise BuildError(
            "page %d: could not verify or crop the PDF figure %r (page %d, "
            "caption %r, clip_pts %r): %s"
            % (page_no, source_pdf, page_number, caption, clip_pts, exc))

    placeholder_idx = picture.get("placeholder_idx")
    box = picture.get("box")
    entry = dict(provenance)
    entry["mode"] = "pdf_crop"
    entry["placeholder_idx"] = placeholder_idx
    if placeholder_idx is not None:
        if not _is_index(placeholder_idx):
            raise BuildError(
                "page %d: picture.placeholder_idx must be a non-negative "
                "integer from inspect (got %r)" % (page_no, placeholder_idx))
        ph = _ph_by_idx(slide, placeholder_idx)
        if ph is None:
            raise BuildError(
                "page %d: picture.placeholder_idx=%d has no matching placeholder "
                "on this slide; use an idx reported by inspect" % (page_no, placeholder_idx))
        if ph.placeholder_format.type not in _PICTURE_SLOT_TYPES:
            raise BuildError(
                "page %d: picture.placeholder_idx=%d is %s, not an eligible "
                "PICTURE/OBJECT slot; choose a native picture slot or supply an "
                "explicit picture.box in EMU"
                % (page_no, placeholder_idx, ph.placeholder_format.type))
        if not (ph.left is not None and ph.top is not None
                and ph.width and ph.height):
            raise BuildError(
                "page %d: picture.placeholder_idx=%d has no explicit geometry; "
                "assign a layout whose picture slot defines position and size"
                % (page_no, placeholder_idx))
        box = (int(ph.left), int(ph.top), int(ph.width), int(ph.height))
        insert = getattr(ph, "insert_picture", None)
        if callable(insert):
            # Real editable picture inside the native frame (not a screenshot).
            try:
                pic = _fit_picture_in_box(insert(str(asset_path)), box)
            except (OSError, ValueError, RuntimeError) as exc:
                raise BuildError(
                    "page %d: could not place the verified crop %r into native "
                    "picture placeholder idx=%d: %s"
                    % (page_no, str(asset_path), placeholder_idx, exc))
            entry["native"] = True
        else:
            # Object slot without insert_picture: contain over its geometry.
            if getattr(ph, "has_text_frame", False) and ph.text_frame.text.strip():
                raise BuildError(
                    "page %d: picture.placeholder_idx=%d already holds text; "
                    "placing a figure there would overwrite editable content. "
                    "Choose an empty native picture slot" % (page_no, placeholder_idx))
            pic = contain_picture(slide, str(asset_path), box)
            entry["native"] = False
    elif box is not None:
        box = _validate_box(box, page_no)
        pic = contain_picture(slide, str(asset_path), box)
        entry["native"] = False
    else:
        raise BuildError(
            "page %d: PDF picture needs picture.placeholder_idx (an eligible "
            "native PICTURE/OBJECT slot from inspect) or an explicit "
            "picture.box in EMU" % page_no)
    # Carry the verified provenance as the picture's alt text so the placed
    # figure remains self-describing outside this build log.
    properties = pic._element.xpath("./p:nvPicPr/p:cNvPr")
    if properties:
        properties[0].set("descr", "%s, p. %d. %s" % (
            Path(source_pdf).name, page_number, caption.strip()))
    entry.update({
        "box_emu": list(box),
        "left": int(pic.left),
        "top": int(pic.top),
        "width": int(pic.width),
        "height": int(pic.height),
    })
    return entry


def _place_page_picture(slide, picture, page_no, spec_dir, asset_dir):
    """Dispatch one page ``picture`` spec to the legacy or verified PDF form."""
    if not isinstance(picture, dict):
        raise BuildError(
            "page %d: picture must be an object; got %s"
            % (page_no, type(picture).__name__))
    pdf_keys = ("source_pdf", "source_page", "caption", "clip_pts")
    has_pdf = any(key in picture for key in pdf_keys)
    has_path = "path" in picture
    if has_pdf and has_path:
        raise BuildError(
            "page %d: picture must use either the legacy 'path' + 'box' form "
            "or the PDF 'source_pdf'/'source_page'/'caption'/'clip_pts' form, "
            "not both" % page_no)
    if not has_pdf and not has_path:
        raise BuildError(
            "page %d: picture needs 'path' + 'box' (EMU) or 'source_pdf' + "
            "'source_page' + 'caption' + 'clip_pts' (+ optional "
            "'placeholder_idx')" % page_no)
    if has_path:
        return _place_file_picture(slide, picture, page_no, spec_dir)
    return _place_pdf_picture(slide, picture, page_no, spec_dir, asset_dir)


def build(template_path, spec, out_path, spec_dir=None, asset_dir=None):
    """Build a new deck. spec = {"pages":[{...}, ...]} (see README).

    A page may name an exact template layout with both ``master_index`` and
    ``layout_index`` (zero-based, from ``inspect``). The chosen layout is used
    verbatim and its real indices are echoed in the log. A requested title /
    subtitle / body that has no matching placeholder on that layout is never
    faked: the slide stays on the assigned layout and the field is reported in
    warnings and in the ``unplaced`` list so the caller can repair the spec.

    A page may also carry an optional ``placeholder_text`` list to write real
    text placeholders by their exact OOXML clone ``idx`` (as reported by
    ``inspect``); see ``_placeholder_text_specs``. This is the supported way to
    populate a layout's *second* text slot without adding a non-editable text
    box. A malformed entry, a bad/repeated ``idx`` or an ``idx`` that has no
    text placeholder raises :class:`BuildError` and writes no deck; an ``idx``
    already written by the legacy title/subtitle/bullets fields is skipped with
    a warning so no exact slot is double-written.

    A page may carry an optional ``picture``. The legacy form
    ``{"path": ..., "box": [left, top, width, height]}`` (EMU) is unchanged. The
    verified-PDF form
    ``{"source_pdf": ..., "source_page": n, "caption": "...",
       "clip_pts": [x0, y0, x1, y1], "placeholder_idx": idx}``
    crops that exact rectangle (relative ``source_pdf`` resolves from
    ``spec_dir``), re-checks the caption is really on that page, and places the
    crop contained in a native PICTURE/OBJECT placeholder slot named by
    ``placeholder_idx`` (as reported by ``inspect``). Provenance (PDF source
    hash, page, clip, asset hash) and the placed EMU geometry are recorded under
    the page's ``picture`` log entry. A wrong caption, an absent/ineligible slot
    or a missing asset aborts with :class:`BuildError` and writes no deck.
    """
    if asset_dir is None:
        asset_dir = os.path.splitext(os.path.abspath(out_path))[0] + "_assets"
    prs = open_template(template_path)
    # A template can contain sample pages. Preserve all layouts and masters,
    # but populate only the slides requested by the current assignment.
    for donor in list(prs.slides._sldIdLst):
        prs.part.drop_rel(donor.rId)
        prs.slides._sldIdLst.remove(donor)
    log = {"template": template_path, "out": out_path, "pages": [],
           "warnings": [], "unplaced": []}
    for i, page in enumerate(spec.get("pages", [])):
        page_no = i + 1
        kind = page.get("layout", "content")
        if "master_index" in page or "layout_index" in page:
            layout = _resolve_assigned_layout(prs, page, page_no)
        else:
            layout = pick_layout(prs, kind)
            if layout is None:
                log["warnings"].append(
                    "no layout found for kind=%s on page %d; using layout 0"
                    % (kind, page_no))
                layout = prs.slide_layouts[0]
        master_index, layout_index = _layout_position(prs, layout)
        slide = prs.slides.add_slide(layout)
        filled = []
        unplaced = []
        used_idx = {}  # exact OOXML placeholder idx -> legacy field that wrote it
        title_ph = _first_ph(slide, ("TITLE", "CENTER_TITLE"))
        if _requested_text(page.get("title")):
            if title_ph is not None:
                fill_placeholder(title_ph, page["title"], font_size=page.get("title_size"))
                filled.append("title")
                used_idx[title_ph.placeholder_format.idx] = "title"
            else:
                unplaced.append("title")
        sub_ph = _first_ph(slide, ("SUBTITLE",))
        if _requested_text(page.get("subtitle")):
            if sub_ph is not None:
                fill_placeholder(sub_ph, page["subtitle"])
                filled.append("subtitle")
                used_idx[sub_ph.placeholder_format.idx] = "subtitle"
            else:
                unplaced.append("subtitle")
        body_ph = _first_ph(slide, ("BODY", "OBJECT"))
        if _requested_text(page.get("bullets")):
            if body_ph is not None:
                fill_placeholder(body_ph, page["bullets"])
                filled.append("body")
                used_idx[body_ph.placeholder_format.idx] = "body"
            else:
                unplaced.append("body")
        for slot_idx, slot_text in _placeholder_text_specs(page, page_no):
            if slot_idx in used_idx:
                log["warnings"].append(
                    "page %d: placeholder_text idx=%d was already written by the "
                    "legacy %r field; skipped to avoid double-writing that exact "
                    "slot" % (page_no, slot_idx, used_idx[slot_idx]))
                continue
            slot_ph = _ph_by_idx(slide, slot_idx)
            if slot_ph is None:
                raise BuildError(
                    "page %d: placeholder_text idx=%d has no matching placeholder "
                    "on layout %r (master_index=%s, layout_index=%s); use an idx "
                    "reported by inspect" % (page_no, slot_idx, layout.name,
                                             master_index, layout_index))
            if not slot_ph.has_text_frame:
                raise BuildError(
                    "page %d: placeholder_text idx=%d on layout %r is not a text "
                    "placeholder; only text slots can be filled"
                    % (page_no, slot_idx, layout.name))
            fill_placeholder(slot_ph, slot_text)
            used_idx[slot_idx] = "placeholder_text"
            filled.append("placeholder_text[%d]" % slot_idx)
        if page.get("picture"):
            picture_entry = _place_page_picture(
                slide, page["picture"], page_no, spec_dir, asset_dir)
            filled.append("picture")
        else:
            picture_entry = None
        if page.get("notes"):
            set_notes(slide, page["notes"])
            filled.append("notes")
        for field in unplaced:
            log["warnings"].append(
                "page %d: requested %s has no matching placeholder on layout %r "
                "(master_index=%s, layout_index=%s); kept the editable slide on "
                "that layout without adding text - repair the spec or choose a "
                "layout with the required slot before delivering"
                % (page_no, field, layout.name, master_index, layout_index))
            log["unplaced"].append({
                "slide": page_no,
                "field": field,
                "layout": layout.name,
                "master_index": master_index,
                "layout_index": layout_index,
            })
        log["pages"].append({
            "slide": page_no,
            "kind": kind,
            "layout": layout.name,
            "master_index": master_index,
            "layout_index": layout_index,
            "filled": filled,
            "unplaced": unplaced,
            "evidence": page.get("evidence"),
            "picture": picture_entry,
            "overflow_estimate": estimate_overflow(slide),
        })
    prs.save(out_path)
    return log


# --------------------------------------------------------------------------- #
# verification helpers
# --------------------------------------------------------------------------- #
def _slide_texts(prs):
    out = []
    for slide in prs.slides:
        texts = []
        for sh in slide.shapes:
            if sh.has_text_frame and sh.text_frame.text.strip():
                texts.append(sh.text_frame.text)
        notes = ""
        if slide.has_notes_slide:
            notes = slide.notes_slide.notes_text_frame.text
        out.append({"texts": texts, "notes": notes})
    return out


def _iter_pictures(shapes, prefix=""):
    """Yield (shape, group_prefix, image) for pictures, recursing into groups.

    Grouped pictures are reported with a ``Group/Picture`` name prefix and their
    local geometry; this keeps the common case auditable without pretending we
    can reproduce every group transform.
    """
    for sh in shapes:
        try:
            shape_type = sh.shape_type
        except Exception:
            shape_type = None
        if shape_type == MSO_SHAPE_TYPE.GROUP:
            try:
                children = sh.shapes
            except (AttributeError, ValueError):
                continue
            for item in _iter_pictures(children, prefix + str(sh.name) + "/"):
                yield item
            continue
        try:
            image = sh.image
        except Exception:
            continue
        if image is None:
            continue
        yield sh, prefix, image


def _emu_or_none(value):
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _num_or_none(value):
    try:
        return round(float(value), 6)
    except (TypeError, ValueError):
        return None


def _slide_data(prs):
    """Per-slide text, notes and image signatures (content + placement)."""
    out = []
    for slide in prs.slides:
        texts = []
        for sh in slide.shapes:
            if sh.has_text_frame and sh.text_frame.text.strip():
                texts.append(sh.text_frame.text)
        notes = ""
        if slide.has_notes_slide:
            notes = slide.notes_slide.notes_text_frame.text
        images = []
        for sh, prefix, image in _iter_pictures(slide.shapes):
            try:
                blob = image.blob
            except Exception:
                blob = None
            images.append({
                "name": prefix + str(sh.name),
                "shape_id": _emu_or_none(getattr(sh, "shape_id", None)),
                "sha256": (hashlib.sha256(blob).hexdigest()
                           if blob is not None else None),
                "left": _emu_or_none(sh.left),
                "top": _emu_or_none(sh.top),
                "width": _emu_or_none(sh.width),
                "height": _emu_or_none(sh.height),
                "crop": [_num_or_none(sh.crop_left), _num_or_none(sh.crop_top),
                         _num_or_none(sh.crop_right), _num_or_none(sh.crop_bottom)],
            })
        out.append({"texts": texts, "notes": notes, "images": images})
    return out


def _image_signature(image):
    """Content + placement fingerprint used to detect figure-only revisions."""
    return (
        image.get("sha256"),
        image.get("left"), image.get("top"),
        image.get("width"), image.get("height"),
        tuple(image.get("crop") or ()),
    )


def _diff_images(before, after):
    """Compare native pictures by slide-local shape ID, including repeated names."""
    def indexed(images):
        return {image["shape_id"] if image["shape_id"] is not None else ("order", index): image
                for index, image in enumerate(images)}

    before_by, after_by = indexed(before), indexed(after)
    added = [image for key, image in after_by.items() if key not in before_by]
    removed = [image for key, image in before_by.items() if key not in after_by]
    changed = []
    for key, image in before_by.items():
        revised = after_by.get(key)
        if revised is not None and _image_signature(image) != _image_signature(revised):
            changed.append({"name": revised["name"], "before": image, "after": revised})
    return added, removed, changed


def diff_decks(path_a, path_b):
    da = _slide_data(Presentation(path_a))
    db = _slide_data(Presentation(path_b))
    changes = []
    for i in range(max(len(da), len(db))):
        x = da[i] if i < len(da) else None
        y = db[i] if i < len(db) else None
        slide_no = i + 1
        if x is None:
            entry = {"slide": slide_no, "change": "added"}
            if y["images"]:
                entry["images_added"] = y["images"]
            changes.append(entry)
        elif y is None:
            entry = {"slide": slide_no, "change": "removed"}
            if x["images"]:
                entry["images_removed"] = x["images"]
            changes.append(entry)
        else:
            text_changed = (x["texts"] != y["texts"]) or (x["notes"] != y["notes"])
            added, removed, changed = _diff_images(x["images"], y["images"])
            if not text_changed and not (added or removed or changed):
                continue
            aspects = []
            if text_changed:
                aspects.append("text_notes")
            if added or removed or changed:
                aspects.append("images")
            entry = {
                "slide": slide_no,
                "change": "modified",
                "aspects": aspects,
                "before": {"texts": x["texts"], "notes": x["notes"]},
                "after": {"texts": y["texts"], "notes": y["notes"]},
            }
            if added:
                entry["images_added"] = added
            if removed:
                entry["images_removed"] = removed
            if changed:
                entry["images_changed"] = changed
            changes.append(entry)
    return {"slides_a": len(da), "slides_b": len(db), "changes": changes}


def check_evidence_map(evidence):
    """evidence = {"pages":[{"page":n,"claim":str,"source":str,...}]}"""
    problems = []
    pages = evidence.get("pages", []) if isinstance(evidence, dict) else []
    for p in pages:
        if not (p.get("claim") or "").strip():
            problems.append({"page": p.get("page"), "issue": "missing_claim"})
        if not (p.get("source") or "").strip():
            problems.append({"page": p.get("page"), "issue": "missing_source"})
    return {"pages": len(pages), "problems": problems, "ok": not problems}


def check_plan(plan):
    """Validate an audience/time/budget organization plan."""
    problems = []
    for key in ("audience", "duration_min", "slide_count"):
        if not plan.get(key):
            problems.append({"issue": "missing_%s" % key})
    pages = plan.get("pages", [])
    if plan.get("slide_count") and len(pages) and len(pages) > plan["slide_count"]:
        problems.append({"issue": "page_overflow",
                         "declared": plan["slide_count"], "actual": len(pages)})
    for p in pages:
        if not (p.get("claim") or "").strip():
            problems.append({"page": p.get("page"), "issue": "missing_claim"})
    return {"ok": not problems, "problems": problems}


def verify_preservation(source_path, out_path):
    """Check that theme fonts, slide size and media of a source deck survive."""
    fs, fo = theme_fonts(source_path), theme_fonts(out_path)
    ps, po = Presentation(source_path), Presentation(out_path)
    return {
        "theme_fonts_equal": fs == fo,
        "source_theme_fonts": fs,
        "out_theme_fonts": fo,
        "slide_size_equal": deck_size(ps) == deck_size(po),
        "media_source": media_names(source_path),
        "media_out": media_names(out_path),
        "source_slide_count": len(ps.slides._sldIdLst),
        "out_slide_count": len(po.slides._sldIdLst),
    }


def estimate_overflow(slide, safety=1.35, default_pt=18):
    """HEURISTIC ONLY. Flags text shapes likely to overflow their frame."""
    flags = []
    for sh in slide.shapes:
        if not sh.has_text_frame or not sh.text_frame.text.strip():
            continue
        if not (sh.width and sh.height):
            continue
        size = default_pt
        for para in sh.text_frame.paragraphs:
            got = False
            for run in para.runs:
                if run.font.size:
                    size = run.font.size.pt
                    got = True
                    break
            if got:
                break
        box_w_pt = sh.width / EMU_PER_IN * 72.0
        box_h_pt = sh.height / EMU_PER_IN * 72.0
        chars = max(8, int(box_w_pt / (size * 0.55)))
        lines = 0
        for para in sh.text_frame.paragraphs:
            lines += max(1, -(-len(para.text or "") // chars))
        needed_pt = lines * size * 1.25
        if needed_pt > box_h_pt * safety:
            flags.append({
                "shape": sh.name,
                "est_needed_pt": round(needed_pt),
                "box_pt": round(box_h_pt),
                "note": "estimate only; confirm on rendered PDF/PNG",
            })
    return flags


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def _load_json(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def main(argv=None):
    ap = argparse.ArgumentParser(description="python-pptx deck helper")
    sub = ap.add_subparsers(dest="cmd")

    p = sub.add_parser("inspect"); p.add_argument("pptx")
    p = sub.add_parser("theme"); p.add_argument("pptx")
    p = sub.add_parser("build")
    p.add_argument("--template", required=True)
    p.add_argument("--spec", required=True)
    p.add_argument("--out", required=True)
    p = sub.add_parser("diff"); p.add_argument("a"); p.add_argument("b")
    p = sub.add_parser("check-evidence"); p.add_argument("json")
    p = sub.add_parser("check-plan"); p.add_argument("json")
    p = sub.add_parser("preservation"); p.add_argument("source"); p.add_argument("out")

    args = ap.parse_args(argv)
    if args.cmd == "inspect":
        print(json.dumps(inspect(args.pptx), ensure_ascii=False, indent=2))
    elif args.cmd == "theme":
        print(json.dumps(theme_fonts(args.pptx), ensure_ascii=False, indent=2))
    elif args.cmd == "build":
        try:
            log = build(args.template, _load_json(args.spec), args.out,
                        spec_dir=os.path.dirname(os.path.abspath(args.spec)))
        except BuildError as exc:
            sys.stderr.write("build failed: %s\n" % exc)
            return 2
        print(json.dumps(log, ensure_ascii=False, indent=2))
    elif args.cmd == "diff":
        print(json.dumps(diff_decks(args.a, args.b), ensure_ascii=False, indent=2))
    elif args.cmd == "check-evidence":
        print(json.dumps(check_evidence_map(_load_json(args.json)),
                         ensure_ascii=False, indent=2))
    elif args.cmd == "check-plan":
        print(json.dumps(check_plan(_load_json(args.json)),
                         ensure_ascii=False, indent=2))
    elif args.cmd == "preservation":
        print(json.dumps(verify_preservation(args.source, args.out),
                         ensure_ascii=False, indent=2))
    else:
        ap.print_help()
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
