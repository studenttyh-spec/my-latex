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
  * write REAL native PowerPoint speaker notes (notesSlide part),
  * fit a picture into a box without distortion (contain, not stretch),
  * diff two decks slide by slide (text + notes),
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

Deps: python-pptx (>=0.6.21). Install on Windows: python3 -m pip install python-pptx
"""

import argparse
import io
import os
import json
import re
import sys
import zipfile

try:
    from pptx import Presentation
    from pptx.util import Inches, Pt
    from pptx.enum.shapes import PP_PLACEHOLDER as P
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


def build(template_path, spec, out_path, spec_dir=None):
    """Build a new deck. spec = {"pages":[{...}, ...]} (see README).

    A page may name an exact template layout with both ``master_index`` and
    ``layout_index`` (zero-based, from ``inspect``). The chosen layout is used
    verbatim and its real indices are echoed in the log. A requested title /
    subtitle / body that has no matching placeholder on that layout is never
    faked: the slide stays on the assigned layout and the field is reported in
    warnings and in the ``unplaced`` list so the caller can repair the spec.
    """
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
        title_ph = _first_ph(slide, ("TITLE", "CENTER_TITLE"))
        if _requested_text(page.get("title")):
            if title_ph is not None:
                fill_placeholder(title_ph, page["title"], font_size=page.get("title_size"))
                filled.append("title")
            else:
                unplaced.append("title")
        sub_ph = _first_ph(slide, ("SUBTITLE",))
        if _requested_text(page.get("subtitle")):
            if sub_ph is not None:
                fill_placeholder(sub_ph, page["subtitle"])
                filled.append("subtitle")
            else:
                unplaced.append("subtitle")
        body_ph = _first_ph(slide, ("BODY", "OBJECT"))
        if _requested_text(page.get("bullets")):
            if body_ph is not None:
                fill_placeholder(body_ph, page["bullets"])
                filled.append("body")
            else:
                unplaced.append("body")
        if page.get("picture"):
            p = page["picture"]
            path = p["path"]
            if spec_dir and not os.path.isabs(path):
                path = os.path.join(spec_dir, path)
            contain_picture(slide, path, p["box"])
            filled.append("picture")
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


def diff_decks(path_a, path_b):
    ta = _slide_texts(Presentation(path_a))
    tb = _slide_texts(Presentation(path_b))
    changes = []
    for i in range(max(len(ta), len(tb))):
        x = ta[i] if i < len(ta) else None
        y = tb[i] if i < len(tb) else None
        if x is None:
            changes.append({"slide": i + 1, "change": "added"})
        elif y is None:
            changes.append({"slide": i + 1, "change": "removed"})
        elif x != y:
            changes.append({"slide": i + 1, "change": "modified",
                            "before": x, "after": y})
    return {"slides_a": len(ta), "slides_b": len(tb), "changes": changes}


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
