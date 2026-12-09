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
  * select a layout across *all* masters that actually contains every
    required placeholder (title / subtitle / body / extra), instead of
    silently dropping content into a layout that lacks a slot,
  * validate an optional audience/time/slide-count plan *before* writing,
  * write REAL native PowerPoint speaker notes (notesSlide part),
  * fit a picture into a box without distortion (contain, not stretch),
    clamping an oversized spec box to the real slide bounds,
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

Build contract (v2, backwards compatible where possible):
  spec = {
    "audience": "...",                 # optional unless a plan is supplied
    "duration_min": 12.5,              # optional decimal
    "slide_count": 8,                  # optional positive int
    "count_mode": "exact"|"maximum",   # optional, default "exact"
    "pages": [
      {
        "page": 1,                     # optional; when present must be 1..N
        "seconds": 90,                 # required when duration_min supplied
        "title": "...",
        "subtitle": "...",             # optional
        "claim": "...",                # optional evidence claim
        "bullets": ["...", "..."],
        "extra": ["..."] | {"slot": "..."},   # additional text placeholders
        "notes": "..." | ["...", "..."],
        "layout": "title|section|content|two_content|title_only",  # keyword
        "master_index": 0, "layout_index": 2, # explicit pair (both required)
        "picture": {"path": "fig.png", "box": [l, t, w, h]},  # EMU
        "evidence": {...}
      }
    ]
  }

If any plan key is present, the plan is validated *before* the deck is
written.  The build never saves an apparently usable deck when a required
title / subtitle / body / extra item could not be placed: it raises a build
error instead.  The only documented fallback is an explicit layout with
``"allow_layout_fallback": true``, which stays on the same master and picks a
layout that does satisfy every required slot (the rejection is logged).

Deps: python-pptx (>=0.6.21). Install on Windows: py -3 -m pip install python-pptx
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
KNOWN_KINDS = ("title", "section", "content", "two_content", "title_only")
BODY_TYPES = (P.BODY, P.OBJECT)
TITLE_TYPES = (P.TITLE, P.CENTER_TITLE)


# --------------------------------------------------------------------------- #
# errors
# --------------------------------------------------------------------------- #
class SpecError(Exception):
    """A spec/plan cannot be honoured without losing content."""


class BuildError(SpecError):
    """A build failed; ``log`` carries the partial diagnostics."""

    def __init__(self, message, log=None):
        super(BuildError, self).__init__(message)
        self.log = log if log is not None else {}


# --------------------------------------------------------------------------- #
# small type / validation helpers
# --------------------------------------------------------------------------- #
def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_positive_int(value):
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _is_nonempty_str(value):
    return isinstance(value, str) and bool(value.strip())


def _valid_notes(value):
    if isinstance(value, str):
        return True
    if isinstance(value, (list, tuple)):
        return all(isinstance(item, str) for item in value)
    return False


def _problem_summary(problems, limit=6):
    parts = []
    for problem in problems[:limit]:
        page = problem.get("page")
        issue = problem.get("issue", "problem")
        parts.append(("page %s: " % page if page else "") + issue)
    if len(problems) > limit:
        parts.append("...")
    return "; ".join(parts)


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
# plan validation (used by check-plan and by build preflight)
# --------------------------------------------------------------------------- #
def extract_plan(spec):
    """Return the plan embedded in a build spec, or None when none was given.

    A case may supply ``spec["plan"] = {...}`` or put ``audience`` /
    ``duration_min`` / ``slide_count`` at the spec's top level.  In both
    forms ``pages`` defaults to the top-level build pages.
    """
    if not isinstance(spec, dict):
        return None
    if isinstance(spec.get("plan"), dict):
        plan = dict(spec["plan"])
        if "pages" not in plan:
            plan["pages"] = spec.get("pages", [])
        return plan
    plan_keys = ("audience", "duration_min", "slide_count", "count_mode")
    if any(key in spec for key in plan_keys):
        plan = {key: spec[key] for key in plan_keys if key in spec}
        plan["pages"] = spec.get("pages", [])
        return plan
    return None


def check_plan(plan):
    """Validate an audience/time/budget organization plan.

    Returns ``{"ok": bool, "problems": [...], ...}``.  A failing plan has
    ``ok == False`` and the CLI exits non-zero.
    """
    if not isinstance(plan, dict):
        return {"ok": False, "problems": [{"issue": "plan_not_object"}],
                "pages": 0, "total_seconds": None, "budget_seconds": None}

    problems = []

    audience = plan.get("audience")
    if audience is None:
        problems.append({"issue": "missing_audience"})
    elif not _is_nonempty_str(audience):
        problems.append({"issue": "invalid_audience", "value": audience})

    duration = plan.get("duration_min")
    duration_ok = False
    if duration is None:
        problems.append({"issue": "missing_duration_min"})
    elif not _is_number(duration) or duration <= 0:
        problems.append({"issue": "invalid_duration_min", "value": duration})
    else:
        duration_ok = True

    slide_count = plan.get("slide_count")
    count_ok = False
    if slide_count is None:
        problems.append({"issue": "missing_slide_count"})
    elif not _is_positive_int(slide_count):
        problems.append({"issue": "invalid_slide_count", "value": slide_count})
    else:
        count_ok = True

    count_mode = plan.get("count_mode", "exact")
    if count_mode not in ("exact", "maximum"):
        problems.append({"issue": "invalid_count_mode", "value": count_mode})
        count_mode = "exact"

    pages = plan.get("pages", [])
    if not isinstance(pages, list):
        problems.append({"issue": "pages_not_array"})
        pages = []

    if count_ok:
        if count_mode == "exact" and len(pages) != slide_count:
            problems.append({
                "issue": "slide_count_mismatch",
                "declared": slide_count,
                "actual": len(pages),
                "count_mode": "exact",
            })
        elif count_mode == "maximum" and len(pages) > slide_count:
            problems.append({
                "issue": "page_overflow",
                "declared": slide_count,
                "actual": len(pages),
                "count_mode": "maximum",
            })

    total_seconds = 0
    seconds_complete = True
    for index, page in enumerate(pages):
        position = index + 1
        if not isinstance(page, dict):
            problems.append({"page": position, "issue": "page_not_object"})
            seconds_complete = False
            continue

        declared = page.get("page")
        if declared is not None:
            if (not isinstance(declared, int) or isinstance(declared, bool)
                    or declared != position):
                problems.append({
                    "page": position,
                    "issue": "page_out_of_order",
                    "declared": declared,
                    "expected": position,
                })

        title = page.get("title")
        if title is not None and not isinstance(title, str):
            problems.append({"page": position, "issue": "invalid_title"})

        subtitle = page.get("subtitle")
        if subtitle is not None and not isinstance(subtitle, str):
            problems.append({"page": position, "issue": "invalid_subtitle"})

        claim = page.get("claim")
        if claim is not None and not isinstance(claim, str):
            problems.append({"page": position, "issue": "invalid_claim"})

        bullets = page.get("bullets")
        if bullets is not None:
            if (not isinstance(bullets, list)
                    or any(not isinstance(item, str) for item in bullets)):
                problems.append({"page": position, "issue": "invalid_bullets"})

        notes = page.get("notes")
        if notes is not None and not _valid_notes(notes):
            problems.append({"page": position, "issue": "invalid_notes"})

        layout = page.get("layout")
        if layout is not None and not _is_nonempty_str(layout):
            problems.append({"page": position, "issue": "invalid_layout"})

        master_index = page.get("master_index")
        layout_index = page.get("layout_index")
        if (master_index is None) != (layout_index is None):
            problems.append({"page": position, "issue": "incomplete_layout_index"})
        elif master_index is not None:
            if (not isinstance(master_index, int) or isinstance(master_index, bool)
                    or master_index < 0):
                problems.append({"page": position, "issue": "invalid_master_index"})
            if (not isinstance(layout_index, int) or isinstance(layout_index, bool)
                    or layout_index < 0):
                problems.append({"page": position, "issue": "invalid_layout_index"})

        if duration_ok:
            seconds = page.get("seconds")
            if not _is_positive_int(seconds):
                problems.append({
                    "page": position,
                    "issue": "missing_seconds" if seconds is None else "invalid_seconds",
                })
                seconds_complete = False
            else:
                total_seconds += seconds

    budget_seconds = (duration * 60.0) if duration_ok else None
    if (duration_ok and seconds_complete
            and total_seconds > budget_seconds + 1e-9):
        problems.append({
            "issue": "duration_budget_exceeded",
            "budget_seconds": round(budget_seconds, 3),
            "total_seconds": total_seconds,
        })

    return {
        "ok": not problems,
        "problems": problems,
        "pages": len(pages),
        "total_seconds": total_seconds if seconds_complete else None,
        "budget_seconds": round(budget_seconds, 3) if budget_seconds is not None else None,
    }


# --------------------------------------------------------------------------- #
# layout / placeholder selection (robust to label wording, all masters)
# --------------------------------------------------------------------------- #
def _types(layout_or_slide):
    return [ph.placeholder_format.type for ph in layout_or_slide.placeholders]


def iter_layouts(prs):
    """Yield ``(master_index, layout_index, layout)`` for every real layout."""
    for master_index, master in enumerate(prs.slide_masters):
        for layout_index, layout in enumerate(master.slide_layouts):
            yield master_index, layout_index, layout


def _capabilities(layout):
    phs = list(layout.placeholders)
    types = [ph.placeholder_format.type for ph in phs]
    return {
        "has_title": any(t in TITLE_TYPES for t in types),
        "has_center_title": any(t == P.CENTER_TITLE for t in types),
        "has_subtitle": any(t == P.SUBTITLE for t in types),
        "body_count": sum(1 for t in types if t in BODY_TYPES),
        "types": types,
    }


def _infer_kind(value):
    """Map a layout keyword or a real layout name to a structural family."""
    if not value:
        return "content"
    text = str(value).strip().lower()
    if text in KNOWN_KINDS:
        return text
    if "title" in text and "only" in text:
        return "title_only"
    if "two" in text or "2" in text:
        return "two_content"
    if "section" in text or "divider" in text:
        return "section"
    if "title" in text:
        return "title"
    return "content"


def _kind_score(caps, kind):
    has_title = caps["has_title"]
    has_body = caps["body_count"] > 0
    has_sub = caps["has_subtitle"]
    if kind == "title":
        return (caps["has_center_title"], has_sub, has_title and not has_body)
    if kind == "section":
        return (has_title and not has_body, caps["has_center_title"], has_sub)
    if kind == "title_only":
        return (has_title and not has_body and not has_sub, has_title)
    if kind == "two_content":
        return (caps["body_count"] >= 2, has_title and has_body)
    return (has_title and has_body and not has_sub, has_body)


def _name_match_score(name, keyword):
    if not keyword:
        return 0
    name_l = str(name).strip().lower()
    key_l = str(keyword).strip().lower()
    if name_l == key_l:
        return 3
    if key_l in name_l:
        return 2
    if _infer_kind(name_l) == _infer_kind(key_l):
        return 1
    return 0


def _normalize_extra(extra):
    """Normalise the page ``extra`` field into a list of text items.

    Accepted forms are a string, an array of strings, an array of
    ``{"text": ...}`` objects, or an object whose values are strings/arrays.
    Invalid shapes raise instead of being silently dropped.
    """
    if extra is None:
        return []
    if isinstance(extra, str):
        return [extra]
    if isinstance(extra, dict):
        values = list(extra.values())
    elif isinstance(extra, (list, tuple)):
        values = list(extra)
    else:
        raise SpecError("extra must be a string, object or array")

    items = []
    for value in values:
        if isinstance(value, str):
            items.append(value)
        elif isinstance(value, (list, tuple)) and all(isinstance(x, str) for x in value):
            items.append(list(value))
        elif isinstance(value, dict) and "text" in value:
            text = value["text"]
            if isinstance(text, str):
                items.append(text)
            elif (isinstance(text, (list, tuple))
                  and all(isinstance(x, str) for x in text)):
                items.append(list(text))
            else:
                raise SpecError("extra item 'text' must be a string or string array")
        else:
            raise SpecError(
                "extra item must be a string, string array or object with text"
            )
    return items


def _page_requirements(page):
    return {
        "title": _is_nonempty_str(page.get("title")),
        "subtitle": _is_nonempty_str(page.get("subtitle")),
        "body": bool(page.get("bullets")),
        "extra": len(_normalize_extra(page.get("extra"))),
    }


def _missing_slots(caps, required):
    missing = []
    if required.get("title") and not caps["has_title"]:
        missing.append("title")
    if required.get("subtitle") and not caps["has_subtitle"]:
        missing.append("subtitle")
    needed_body = (1 if required.get("body") else 0) + required.get("extra", 0)
    if needed_body > caps["body_count"]:
        missing.append("body/extra (need %d, have %d)" % (needed_body, caps["body_count"]))
    return missing


def _required_names(required):
    names = []
    if required.get("title"):
        names.append("title")
    if required.get("subtitle"):
        names.append("subtitle")
    if required.get("body"):
        names.append("body")
    if required.get("extra"):
        names.append("extra")
    return names


def _layout_satisfies(caps, required):
    return not _missing_slots(caps, required)


def _choose_auto_layout(prs, keyword, required, master_index=None):
    """Best layout that contains every required slot, across all masters."""
    kind = _infer_kind(keyword)
    best = None
    best_score = None
    for mi, li, layout in iter_layouts(prs):
        if master_index is not None and mi != master_index:
            continue
        caps = _capabilities(layout)
        if not _layout_satisfies(caps, required):
            continue
        score = (_name_match_score(layout.name, keyword),) + _kind_score(caps, kind)
        if best is None or score > best_score:
            best = (mi, li, layout)
            best_score = score
    return best


def pick_layout(prs, kind="content"):
    """Choose a layout by placeholder *signature*, not by its label text.

    Kept for backwards compatibility; searches layouts on *all* masters.
    """
    chosen = _choose_auto_layout(prs, kind, {})
    return chosen[2] if chosen else None


def resolve_layout(prs, page, log):
    """Resolve a page's layout, failing before any content is dropped."""
    required = _page_requirements(page)
    master_index = page.get("master_index")
    layout_index = page.get("layout_index")
    if (master_index is None) != (layout_index is None):
        raise SpecError("master_index and layout_index must be supplied together")

    masters = list(prs.slide_masters)
    if master_index is not None:
        if (not isinstance(master_index, int) or isinstance(master_index, bool)
                or not (0 <= master_index < len(masters))):
            raise SpecError(
                "master_index %r out of range 0..%d"
                % (master_index, len(masters) - 1)
            )
        layouts = list(masters[master_index].slide_layouts)
        if (not isinstance(layout_index, int) or isinstance(layout_index, bool)
                or not (0 <= layout_index < len(layouts))):
            raise SpecError(
                "layout_index %r out of range 0..%d on master %d"
                % (layout_index, len(layouts) - 1, master_index)
            )
        layout = layouts[layout_index]
        caps = _capabilities(layout)
        missing = _missing_slots(caps, required)
        if missing:
            if page.get("allow_layout_fallback"):
                fallback = _choose_auto_layout(
                    prs, page.get("layout", "content"), required,
                    master_index=master_index,
                )
                if fallback is None:
                    raise SpecError(
                        "explicit layout master %d/layout %d (%r) lacks %s and no "
                        "fallback on that master satisfies it"
                        % (master_index, layout_index, layout.name, ", ".join(missing))
                    )
                log.setdefault("rejected", []).append({
                    "field": "layout",
                    "explicit": {"master_index": master_index,
                                 "layout_index": layout_index,
                                 "name": layout.name},
                    "reason": "missing_required_slots",
                    "missing": missing,
                })
                return {
                    "master_index": fallback[0],
                    "layout_index": fallback[1],
                    "layout": fallback[2],
                    "name": fallback[2].name,
                    "selected_by": "fallback",
                    "missing_in_explicit": missing,
                    "required": required,
                }
            raise SpecError(
                "explicit layout master %d/layout %d (%r) lacks required "
                "placeholder(s): %s"
                % (master_index, layout_index, layout.name, ", ".join(missing))
            )
        return {
            "master_index": master_index,
            "layout_index": layout_index,
            "layout": layout,
            "name": layout.name,
            "selected_by": "explicit",
            "required": required,
        }

    chosen = _choose_auto_layout(prs, page.get("layout", "content"), required)
    if chosen is None:
        raise SpecError(
            "no layout across %d master(s) provides required placeholder(s): "
            "%s (requested %r)"
            % (len(masters), ", ".join(_required_names(required)) or "none",
               page.get("layout", "content"))
        )
    return {
        "master_index": chosen[0],
        "layout_index": chosen[1],
        "layout": chosen[2],
        "name": chosen[2].name,
        "selected_by": "auto",
        "required": required,
    }


# --------------------------------------------------------------------------- #
# placeholder / picture / notes writers
# --------------------------------------------------------------------------- #
def _first_ph(slide, names):
    wanted = tuple(getattr(P, n) if isinstance(n, str) else n for n in names)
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


def _normalize_box(box):
    keys = ("left", "top", "width", "height")
    if isinstance(box, (list, tuple)) and len(box) == 4:
        values = box
    elif isinstance(box, dict):
        missing = [key for key in keys if key not in box]
        if missing:
            raise SpecError("picture box missing key(s): %s" % ", ".join(missing))
        values = [box[key] for key in keys]
    else:
        raise SpecError("picture box must be [left, top, width, height] or an object")
    try:
        left, top, width, height = [int(value) for value in values]
    except (TypeError, ValueError):
        raise SpecError("picture box values must be integers (EMU)")
    if width <= 0 or height <= 0:
        raise SpecError("picture box width/height must be positive")
    return left, top, width, height


def contain_picture_ex(slide, image_path, box, center=True, slide_size=None):
    """Add a picture contained in ``box``, optionally clamped to slide bounds.

    Returns ``(picture, info)``.  ``info`` records the effective box and any
    clamping warnings.  The source image is always fully visible (contain,
    never crop/stretch), and the effective box is kept inside ``slide_size``
    ``(width, height)`` EMU when supplied.
    """
    left, top, width, height = _normalize_box(box)
    warnings = []
    if slide_size is not None:
        slide_w, slide_h = [int(value) for value in slide_size]
        x0, y0 = max(0, left), max(0, top)
        x1, y1 = min(slide_w, left + width), min(slide_h, top + height)
        if x1 <= x0 or y1 <= y0:
            raise SpecError("picture box lies entirely outside the slide bounds")
        if (x0, y0, x1 - x0, y1 - y0) != (left, top, width, height):
            warnings.append(
                "picture box clamped from [%d,%d,%d,%d] to [%d,%d,%d,%d] "
                "(slide bounds)" % (left, top, width, height, x0, y0, x1 - x0, y1 - y0)
            )
        left, top, width, height = x0, y0, x1 - x0, y1 - y0

    pic = slide.shapes.add_picture(image_path, left, top, width=int(width))
    if pic.height > height:
        pic._element.getparent().remove(pic._element)
        pic = slide.shapes.add_picture(image_path, left, top, height=int(height))
    if center:
        pic.left = int(left + (width - pic.width) / 2)
        pic.top = int(top + (height - pic.height) / 2)

    if slide_size is not None:
        slide_w, slide_h = [int(value) for value in slide_size]
        if (pic.left < 0 or pic.top < 0
                or pic.left + pic.width > slide_w
                or pic.top + pic.height > slide_h):
            warnings.append("placed picture extends beyond the slide bounds")

    info = {
        "box": [int(left), int(top), int(width), int(height)],
        "left": int(pic.left),
        "top": int(pic.top),
        "width": int(pic.width),
        "height": int(pic.height),
        "contained": True,
        "warnings": warnings,
    }
    return pic, info


def contain_picture(slide, image_path, box, center=True):
    """Add a picture contained inside box=(left,top,w,h) EMU, no distortion."""
    pic, _info = contain_picture_ex(slide, image_path, box, center=center)
    return pic


# --------------------------------------------------------------------------- #
# build a new deck from a template + page spec
# --------------------------------------------------------------------------- #
def _validate_page_fields(page, position):
    if not isinstance(page, dict):
        raise SpecError("page %d is not an object" % position)
    for key in ("title", "subtitle"):
        value = page.get(key)
        if value is not None and not isinstance(value, str):
            raise SpecError("page %d: %s must be a string" % (position, key))
    bullets = page.get("bullets")
    if bullets is not None:
        if (not isinstance(bullets, list)
                or any(not isinstance(item, str) for item in bullets)):
            raise SpecError("page %d: bullets must be an array of strings" % position)
    notes = page.get("notes")
    if notes is not None and not _valid_notes(notes):
        raise SpecError("page %d: notes must be a string or string array" % position)
    layout = page.get("layout")
    if layout is not None and not _is_nonempty_str(layout):
        raise SpecError("page %d: layout must be a non-empty string" % position)
    master_index = page.get("master_index")
    layout_index = page.get("layout_index")
    if (master_index is None) != (layout_index is None):
        raise SpecError(
            "page %d: master_index and layout_index must be supplied together"
            % position
        )
    if master_index is not None:
        for key, value in (("master_index", master_index),
                           ("layout_index", layout_index)):
            if (not isinstance(value, int) or isinstance(value, bool) or value < 0):
                raise SpecError(
                    "page %d: %s must be a non-negative integer" % (position, key)
                )
    picture = page.get("picture")
    if picture is not None:
        if not isinstance(picture, dict):
            raise SpecError("page %d: picture must be an object" % position)
        if "path" not in picture or "box" not in picture:
            raise SpecError(
                "page %d: picture requires both path and box" % position
            )
    # Raises on malformed extras instead of letting them vanish.
    _normalize_extra(page.get("extra"))


def _first_unused_body(slide, used_idx):
    for ph in slide.placeholders:
        if ph.placeholder_format.type in BODY_TYPES:
            if ph.placeholder_format.idx not in used_idx:
                return ph
    return None


def build(template_path, spec, out_path, spec_dir=None):
    """Build a new deck. spec = {"pages":[{...}, ...]} (see module docstring).

    Validates the optional plan first, resolves every page's layout across all
    masters, then writes.  If a required title/subtitle/body/extra item cannot
    be placed, raises :class:`BuildError` and does **not** write ``out_path``.
    """
    if not isinstance(spec, dict):
        raise SpecError("spec must be a JSON object")

    log = {
        "template": template_path,
        "out": out_path,
        "ok": False,
        "preflight": None,
        "pages": [],
        "warnings": [],
        "rejected": [],
        "source_slides_removed": 0,
    }

    plan = extract_plan(spec)
    if plan is not None:
        preflight = check_plan(plan)
        log["preflight"] = preflight
        if not preflight["ok"]:
            raise BuildError(
                "plan preflight failed: " + _problem_summary(preflight["problems"]),
                log,
            )
    else:
        log["warnings"].append(
            "no plan supplied; audience/duration/slide_count were not validated"
        )

    pages = spec.get("pages", [])
    if not isinstance(pages, list):
        raise BuildError("spec.pages must be an array", log)
    for index, page in enumerate(pages):
        try:
            _validate_page_fields(page, index + 1)
        except SpecError as exc:
            raise BuildError(str(exc), log)

    prs = open_template(template_path)
    preserve_source = bool(spec.get("preserve_source_slides", False))
    if not preserve_source:
        # v1 behaviour: a template/starting deck may contain sample pages; keep
        # masters/layouts/themes but populate only the requested slides.
        for donor in list(prs.slides._sldIdLst):
            prs.part.drop_rel(donor.rId)
            prs.slides._sldIdLst.remove(donor)
            log["source_slides_removed"] += 1
    else:
        log["warnings"].append(
            "preserve_source_slides=True: donor slides retained and new pages appended"
        )

    for index, page in enumerate(pages):
        position = index + 1
        try:
            resolved = resolve_layout(prs, page, log)
            extra_items = _normalize_extra(page.get("extra"))
        except SpecError as exc:
            raise BuildError("page %d: %s" % (position, exc), log)

        layout = resolved["layout"]
        slide = prs.slides.add_slide(layout)
        filled = []
        completed = []
        rejected = []
        used_body_idx = set()

        def reject(field, reason):
            rejected.append({"field": field, "reason": reason})

        # title ------------------------------------------------------------
        if _is_nonempty_str(page.get("title")):
            ph = _first_ph(slide, ("TITLE", "CENTER_TITLE"))
            if ph is None:
                reject("title", "layout has no title placeholder")
            else:
                fill_placeholder(
                    ph, page["title"], font_size=page.get("title_size")
                )
                filled.append("title")
                completed.append({
                    "field": "title",
                    "placeholder": ph.name,
                    "idx": ph.placeholder_format.idx,
                })

        # subtitle ---------------------------------------------------------
        if _is_nonempty_str(page.get("subtitle")):
            ph = _first_ph(slide, ("SUBTITLE",))
            if ph is None:
                reject("subtitle", "layout has no subtitle placeholder")
            else:
                fill_placeholder(ph, page["subtitle"])
                filled.append("subtitle")
                completed.append({
                    "field": "subtitle",
                    "placeholder": ph.name,
                    "idx": ph.placeholder_format.idx,
                })

        # body -------------------------------------------------------------
        if page.get("bullets"):
            ph = _first_unused_body(slide, used_body_idx)
            if ph is None:
                reject("body", "no unused body/object placeholder")
            else:
                fill_placeholder(ph, [str(item) for item in page["bullets"]])
                used_body_idx.add(ph.placeholder_format.idx)
                filled.append("body")
                completed.append({
                    "field": "body",
                    "placeholder": ph.name,
                    "idx": ph.placeholder_format.idx,
                    "paragraphs": len(page["bullets"]),
                })

        # extra text placeholders -----------------------------------------
        for extra_index, extra_text in enumerate(extra_items):
            ph = _first_unused_body(slide, used_body_idx)
            if ph is None:
                reject("extra[%d]" % extra_index,
                       "no unused body/object placeholder")
                continue
            fill_placeholder(ph, extra_text)
            used_body_idx.add(ph.placeholder_format.idx)
            filled.append("extra")
            completed.append({
                "field": "extra[%d]" % extra_index,
                "placeholder": ph.name,
                "idx": ph.placeholder_format.idx,
            })

        # picture ----------------------------------------------------------
        picture_info = None
        if page.get("picture"):
            picture = page["picture"]
            path = picture["path"]
            if spec_dir and not os.path.isabs(path):
                path = os.path.join(spec_dir, path)
            if not os.path.isfile(path):
                raise BuildError(
                    "page %d: picture not found: %s" % (position, path), log
                )
            try:
                _pic, picture_info = contain_picture_ex(
                    slide, path, picture["box"],
                    center=picture.get("center", True),
                    slide_size=(prs.slide_width, prs.slide_height),
                )
            except SpecError as exc:
                raise BuildError("page %d: %s" % (position, exc), log)
            filled.append("picture")
            completed.append({
                "field": "picture",
                "fits_slide": not any(
                    "beyond" in warning for warning in picture_info["warnings"]
                ),
            })
            for warning in picture_info["warnings"]:
                log["warnings"].append("page %d: %s" % (position, warning))

        # native notes -----------------------------------------------------
        if page.get("notes"):
            set_notes(slide, page["notes"])
            filled.append("notes")
            completed.append({"field": "notes", "native_notes": True})

        log["pages"].append({
            "slide": position,
            "kind": page.get("layout", "content"),
            "layout": resolved["name"],
            "layout_detail": {
                "master_index": resolved["master_index"],
                "layout_index": resolved["layout_index"],
                "name": resolved["name"],
                "selected_by": resolved["selected_by"],
            },
            "filled": filled,
            "completed": completed,
            "rejected": rejected,
            "picture": picture_info,
            "evidence": page.get("evidence"),
            "overflow_estimate": estimate_overflow(slide),
        })

        if rejected:
            raise BuildError(
                "page %d could not place required field(s): %s"
                % (position, ", ".join(item["field"] for item in rejected)),
                log,
            )

    if any(page_log["rejected"] for page_log in log["pages"]):
        raise BuildError(
            "one or more required fields could not be placed; deck not written",
            log,
        )

    prs.save(out_path)
    log["ok"] = True
    log["slide_count"] = len(prs.slides._sldIdLst)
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
            payload = dict(exc.log or {})
            payload["ok"] = False
            payload["error"] = str(exc)
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return 1
        except SpecError as exc:
            print(json.dumps({"ok": False, "error": str(exc)},
                             ensure_ascii=False, indent=2))
            return 1
        print(json.dumps(log, ensure_ascii=False, indent=2))
        return 0 if log.get("ok") else 1
    elif args.cmd == "diff":
        print(json.dumps(diff_decks(args.a, args.b), ensure_ascii=False, indent=2))
    elif args.cmd == "check-evidence":
        print(json.dumps(check_evidence_map(_load_json(args.json)),
                         ensure_ascii=False, indent=2))
    elif args.cmd == "check-plan":
        result = check_plan(_load_json(args.json))
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["ok"] else 1
    elif args.cmd == "preservation":
        print(json.dumps(verify_preservation(args.source, args.out),
                         ensure_ascii=False, indent=2))
    else:
        ap.print_help()
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
