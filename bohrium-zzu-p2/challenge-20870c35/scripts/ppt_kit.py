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
  * reconcile a plan and an evidence map by slide number + normalized claim
    (duplicates, bad/missing/extra pages, claim mismatches, timing), with an
    optional fixed `--exact-slides N` and an explicit invalid-duration report,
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
import unicodedata
import io
import math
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
def build(template_path, spec, out_path, spec_dir=None):
    """Build a new deck. spec = {"pages":[{...}, ...]} (see README)."""
    prs = open_template(template_path)
    # A template can contain sample pages. Preserve all layouts and masters,
    # but populate only the slides requested by the current assignment.
    for donor in list(prs.slides._sldIdLst):
        prs.part.drop_rel(donor.rId)
        prs.slides._sldIdLst.remove(donor)
    log = {"template": template_path, "out": out_path, "pages": [], "warnings": []}
    for i, page in enumerate(spec.get("pages", [])):
        kind = page.get("layout", "content")
        layout = pick_layout(prs, kind)
        if layout is None:
            log["warnings"].append("no layout found for kind=%s on page %d" % (kind, i + 1))
            layout = prs.slide_layouts[0]
        slide = prs.slides.add_slide(layout)
        filled = []
        title_ph = _first_ph(slide, ("TITLE", "CENTER_TITLE"))
        if title_ph is not None and page.get("title"):
            fill_placeholder(title_ph, page["title"], font_size=page.get("title_size"))
            filled.append("title")
        sub_ph = _first_ph(slide, ("SUBTITLE",))
        if sub_ph is not None and page.get("subtitle"):
            fill_placeholder(sub_ph, page["subtitle"])
            filled.append("subtitle")
        body_ph = _first_ph(slide, ("BODY", "OBJECT"))
        if body_ph is not None and page.get("bullets"):
            fill_placeholder(body_ph, page["bullets"])
            filled.append("body")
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
        log["pages"].append({
            "slide": i + 1,
            "kind": kind,
            "layout": layout.name,
            "filled": filled,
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
    pages = (evidence.get("pages") or []) if isinstance(evidence, dict) else []
    for p in pages:
        if not (p.get("claim") or "").strip():
            problems.append({"page": p.get("page"), "issue": "missing_claim"})
        if not (p.get("source") or "").strip():
            problems.append({"page": p.get("page"), "issue": "missing_source"})
    return {"pages": len(pages), "problems": problems, "ok": not problems}


def _bad_seconds(page, raw):
    return {
        "issue": "invalid_seconds",
        "page": page,
        "seconds": raw,
        "hint": "explicit page seconds must be a finite number greater than zero",
    }


def _bad_duration(raw):
    return {
        "issue": "invalid_duration",
        "duration_min": raw,
        "hint": "duration_min must be a finite number of minutes greater than "
                "zero; omit it to skip the timing budget check",
    }


def _finite_minutes(raw):
    """Return duration_min as finite positive minutes, or None when unusable."""
    if raw is None or raw == "" or isinstance(raw, bool):
        return None
    try:
        minutes = float(raw)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(minutes) or minutes <= 0:
        return None
    return minutes


def _timing_problems(plan):
    """Validate optional explicit per-page seconds.

    If a plan carries no page `seconds`, this returns no problems, so the
    original check-plan behaviour is unchanged for legacy plans. When page
    seconds *are* present and a `duration_min` is supplied, that duration must
    be a finite positive number; a non-finite/invalid value is reported
    explicitly instead of silently skipping the budget comparison.
    """
    problems = []
    timed = []
    pages = plan.get("pages") if isinstance(plan, dict) else None
    for p in pages if isinstance(pages, list) else []:
        if not isinstance(p, dict) or p.get("seconds") is None:
            continue
        raw = p.get("seconds")
        if isinstance(raw, bool):
            problems.append(_bad_seconds(p.get("page"), raw))
            continue
        try:
            value = float(raw)
        except (TypeError, ValueError):
            problems.append(_bad_seconds(p.get("page"), raw))
            continue
        if not math.isfinite(value) or value <= 0:
            problems.append(_bad_seconds(p.get("page"), raw))
            continue
        timed.append((p.get("page"), value))

    total = round(sum(value for _, value in timed), 3)
    duration_min = plan.get("duration_min") if isinstance(plan, dict) else None
    if timed and duration_min not in (None, ""):
        minutes = _finite_minutes(duration_min)
        if minutes is None:
            # Provided but unusable: say so rather than silently ignoring it.
            problems.append(_bad_duration(duration_min))
        else:
            budget_s = minutes * 60.0
            if total > budget_s + 1e-9:
                problems.append({
                    "issue": "seconds_overflow",
                    "total_seconds": total,
                    "duration_s": round(budget_s, 3),
                    "over_seconds": round(total - budget_s, 3),
                    "hint": "reduce explicit per-page seconds or increase duration_min",
                })
    return problems, total, len(timed)


def check_plan(plan):
    """Validate an audience/time/budget organization plan."""
    problems = []
    for key in ("audience", "duration_min", "slide_count"):
        if not plan.get(key):
            problems.append({"issue": "missing_%s" % key})
    pages = plan.get("pages") or []
    if plan.get("slide_count") and len(pages) and len(pages) > plan["slide_count"]:
        problems.append({"issue": "page_overflow",
                         "declared": plan["slide_count"], "actual": len(pages)})
    for p in pages:
        if not (p.get("claim") or "").strip():
            problems.append({"page": p.get("page"), "issue": "missing_claim"})
    # Optional, opt-in timing check. No page `seconds` => no new problems.
    timing_problems, _total, _n = _timing_problems(plan)
    problems.extend(timing_problems)
    return {"ok": not problems, "problems": problems}


# --------------------------------------------------------------------------- #
# cross-file organization reconciliation (plan <-> evidence)
# --------------------------------------------------------------------------- #
def _page_number(entry):
    """Return a positive-ish int slide number, or None when invalid."""
    raw = entry.get("page")
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, float) and not raw.is_integer():
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def _declared_slide_count(raw):
    """Return a declared slide_count as an int, or None when unusable."""
    if raw is None or raw == "" or isinstance(raw, bool):
        return None
    if isinstance(raw, float) and not raw.is_integer():
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def _collect_pages(pages, label):
    entries, problems = [], []
    if not isinstance(pages, list) or not pages:
        return [], [{"issue": "missing_pages", "file": label, "hint": "provide a nonempty pages list"}]
    for index, entry in enumerate(pages, 1):
        if not isinstance(entry, dict):
            problems.append({
                "issue": "invalid_entry",
                "file": label,
                "index": index,
                "hint": "each page entry must be a JSON object",
            })
            continue
        number = _page_number(entry)
        if number is None or number <= 0:
            problems.append({
                "issue": "invalid_page",
                "file": label,
                "page": entry.get("page"),
                "claim": entry.get("claim"),
                "hint": "use a positive integer slide number (1-based) so the "
                        "plan and evidence map can be paired",
            })
            continue
        entries.append((number, entry))
    return entries, problems


def _duplicate_problems(entries, label):
    counts = {}
    for number, _entry in entries:
        counts[number] = counts.get(number, 0) + 1
    return [
        {
            "issue": "duplicate_page",
            "file": label,
            "page": number,
            "count": count,
            "hint": "keep exactly one entry per slide number before building",
        }
        for number, count in sorted(counts.items())
        if count > 1
    ]


def _order_problems(entries, label):
    seq = [number for number, _entry in entries]
    expected = list(range(1, len(seq) + 1))
    if seq and seq != expected:
        return [{
            "issue": "page_order",
            "file": label,
            "pages": seq,
            "expected": expected,
            "hint": "list slides 1..N in presentation order; build uses file order",
        }]
    return []


def _plain_text(value):
    return value.strip() if isinstance(value, str) else ""


def _normalize_text(value):
    # Preserve language, case, units, numbers, signs, and comparison operators.
    # Normalize only whitespace and canonically equivalent Unicode.
    return " ".join(unicodedata.normalize("NFC", _plain_text(value)).split())


def _claims_match(a, b):
    left = _normalize_text(a)
    return bool(left) and left == _normalize_text(b)


def _shape_paragraph_texts(shape):
    """Normalized complete title/paragraph strings from one native shape."""
    properties = shape.element.xpath("./*/p:cNvPr")
    if properties and properties[0].get("hidden") in {"true", "1"}:
        return []
    texts = []
    if getattr(shape, "has_text_frame", False):
        for para in shape.text_frame.paragraphs:
            value = _normalize_text(para.text)
            if value:
                texts.append(value)
    if getattr(shape, "has_table", False):
        for row in shape.table.rows:
            for cell in row.cells:
                if cell.is_spanned:
                    continue
                frame = cell.text_frame
                if frame is None:
                    continue
                for para in frame.paragraphs:
                    value = _normalize_text(para.text)
                    if value:
                        texts.append(value)
    if hasattr(shape, "shapes"):  # grouped shapes
        for child in shape.shapes:
            texts.extend(_shape_paragraph_texts(child))
    return texts


def _slide_paragraph_texts(slide):
    """Visible on-slide title/paragraph texts; speaker notes are excluded."""
    if slide.element.get("show") in {"false", "0"}:
        return []
    texts = []
    for shape in slide.shapes:
        texts.extend(_shape_paragraph_texts(shape))
    return texts


def _check_deck(deck_path, expected_pages, expected_claims=None):
    """Optional measured check: slide count, native notes, visible claims.

    expected_claims maps a 1-based slide number to the exact visible
    title/paragraph text that must be on that slide (`plan.visible_claim`
    when provided, otherwise the plan `claim`).
    """
    try:
        prs = Presentation(deck_path)
    except Exception as exc:  # noqa: BLE001 - report, do not crash the CLI
        return {
            "path": deck_path,
            "expected_pages": expected_pages,
            "ok": False,
            "problems": [{
                "issue": "deck_open_failed",
                "detail": str(exc),
                "hint": "check the .pptx path and that python-pptx can open it",
            }],
        }
    slides = list(prs.slides)
    actual = len(slides)
    visible = [_slide_paragraph_texts(slide) for slide in slides]
    missing_notes = []
    for index, slide in enumerate(slides, 1):
        notes = ""
        if slide.has_notes_slide:
            frame = slide.notes_slide.notes_text_frame
            notes = frame.text.strip() if frame is not None else ""
        if not notes:
            missing_notes.append(index)

    missing_claims = []
    for number, claim in sorted((expected_claims or {}).items()):
        wanted = _normalize_text(claim)
        if not wanted or not (1 <= number <= actual):
            continue
        if wanted in visible[number - 1]:
            continue
        found_on = [
            page for page, texts in enumerate(visible, 1)
            if page != number and wanted in texts
        ]
        row = {"page": number, "claim": claim}
        if len(found_on) == 1:
            row["found_on"] = found_on[0]
        missing_claims.append(row)

    problems = []
    if expected_pages and actual != expected_pages:
        problems.append({
            "issue": "deck_page_count_mismatch",
            "expected": expected_pages,
            "actual": actual,
            "hint": "rebuild from the reconciled plan; do not add/remove slides "
                    "after checking",
        })
    if missing_notes:
        problems.append({
            "issue": "missing_native_notes",
            "slides": missing_notes,
            "hint": "write real speaker notes per slide (set_notes)",
        })
    for row in missing_claims:
        problem = {
            "issue": "missing_visible_claim",
            "page": row["page"],
            "claim": row["claim"],
            "hint": "put this complete title/paragraph on the expected slide; "
                    "notes, other slides and substrings do not count. If the "
                    "slide wording differs, set the plan row's visible_claim "
                    "to the exact on-slide text.",
        }
        if "found_on" in row:
            problem["found_on"] = row["found_on"]
        problems.append(problem)
    return {
        "path": deck_path,
        "expected_pages": expected_pages,
        "slide_count": actual,
        "missing_notes": missing_notes,
        "missing_visible_claims": missing_claims,
        "ok": not problems,
        "problems": problems,
    }


HUMAN_REVIEW = [
    "Confirm each matched claim is actually supported by the cited source; the "
    "checker normalizes text but does not read source content.",
    "Confirm the visible on-slide claim still means what the planned claim says; "
    "the deck check only proves the exact text appears on the expected slide.",
    "Confirm confidence/strength labels and every quoted number against the source.",
    "Confirm the narrative order and page count fit the fixed audience/time; page "
    "order is checked structurally, not rhetorically.",
    "Confirm native speaker notes are accurate and not just duplicated slide text; "
    "the checker only verifies that notes exist.",
]


def check_organization(plan, evidence, deck_path=None, exact_slides=None):
    """Reconcile an org plan and an evidence map by slide number + claim.

    The two legacy checks each pass a self-consistent-looking file in
    isolation. This check catches cross-file drift: duplicate/invalid pages,
    missing/extra pages, missing anchors, and claims that do not line up.

    When ``exact_slides`` is given (the fixed slide count of a case), the
    planned unique page count and the declared ``slide_count`` (when present)
    must equal it, and a supplied deck must measure that same native slide
    count. Callers that do not pass it keep the previous behaviour.
    """
    problems = []
    if not isinstance(plan, dict):
        problems.append({"issue": "invalid_input", "file": "plan",
                         "hint": "expected a JSON object with a pages list"})
        plan = {}
    if not isinstance(evidence, dict):
        problems.append({"issue": "invalid_input", "file": "evidence",
                         "hint": "expected a JSON object with a pages list"})
        evidence = {}

    plan_entries, plan_problems = _collect_pages(plan.get("pages") or [], "plan")
    ev_entries, ev_problems = _collect_pages(
        evidence.get("pages") or [], "evidence")
    problems.extend(plan_problems)
    problems.extend(ev_problems)
    problems.extend(_duplicate_problems(plan_entries, "plan"))
    problems.extend(_duplicate_problems(ev_entries, "evidence"))
    problems.extend(_order_problems(plan_entries, "plan"))
    problems.extend(_order_problems(ev_entries, "evidence"))

    plan_by, ev_by = {}, {}
    for number, entry in plan_entries:
        plan_by.setdefault(number, entry)
    for number, entry in ev_entries:
        ev_by.setdefault(number, entry)

    for number, entry in sorted(plan_by.items()):
        if not _plain_text(entry.get("claim")):
            problems.append({"issue": "missing_claim", "file": "plan",
                             "page": number,
                             "hint": "give every planned page one speakable claim"})
    for number, entry in sorted(ev_by.items()):
        if not _plain_text(entry.get("claim")):
            problems.append({"issue": "missing_claim", "file": "evidence",
                             "page": number,
                             "hint": "give every evidence row the claim it supports"})
        if not _plain_text(entry.get("source")):
            problems.append({"issue": "missing_source", "file": "evidence",
                             "page": number,
                             "hint": "add a figure/table/section anchor; "
                                     "unsupported evidence cannot be traced"})

    matched_claims = 0
    for number in sorted(set(plan_by) & set(ev_by)):
        plan_claim = plan_by[number].get("claim")
        ev_claim = ev_by[number].get("claim")
        if not _plain_text(plan_claim) or not _plain_text(ev_claim):
            continue
        if _claims_match(plan_claim, ev_claim):
            matched_claims += 1
        else:
            problems.append({
                "issue": "claim_mismatch",
                "page": number,
                "plan_claim": plan_claim,
                "evidence_claim": ev_claim,
                "hint": "align the page claim and its evidence claim, or move the "
                        "evidence to the slide it actually supports",
            })

    for number in sorted(set(plan_by) - set(ev_by)):
        problems.append({
            "issue": "missing_in_evidence",
            "page": number,
            "plan_claim": plan_by[number].get("claim"),
            "hint": "add an evidence row with this slide number and a matching "
                    "claim, or drop the page from the plan",
        })
    for number in sorted(set(ev_by) - set(plan_by)):
        problems.append({
            "issue": "extra_in_evidence",
            "page": number,
            "evidence_claim": ev_by[number].get("claim"),
            "hint": "unsupported evidence: no plan page uses this slide number; "
                    "remove it or add the page to the plan",
        })

    timing_problems, total_seconds, timed_pages = _timing_problems(plan)
    problems.extend(timing_problems)

    duration_s = None
    if plan.get("duration_min") not in (None, ""):
        minutes = _finite_minutes(plan["duration_min"])
        if minutes is not None:
            duration_s = round(minutes * 60.0, 3)

    # Optional fixed-count check for official cases with a set slide count.
    if exact_slides is not None:
        if isinstance(exact_slides, bool) or not isinstance(exact_slides, int) \
                or exact_slides <= 0:
            problems.append({
                "issue": "invalid_exact_slides",
                "exact_slides": exact_slides,
                "hint": "pass a positive integer slide count to --exact-slides",
            })
        else:
            if len(plan_by) != exact_slides:
                problems.append({
                    "issue": "exact_slides_plan_mismatch",
                    "file": "plan",
                    "expected": exact_slides,
                    "actual": len(plan_by),
                    "hint": "the plan must contain exactly the case's unique "
                            "page count; add or remove planned pages",
                })
            declared = plan.get("slide_count")
            if declared not in (None, ""):
                declared_int = _declared_slide_count(declared)
                if declared_int != exact_slides:
                    problems.append({
                        "issue": "exact_slides_declared_mismatch",
                        "file": "plan",
                        "expected": exact_slides,
                        "declared": declared,
                        "hint": "set slide_count to the case's fixed slide count",
                    })

    deck = None
    if deck_path:
        expected_pages = len(plan_by)
        if not expected_pages:
            expected_pages = _declared_slide_count(plan.get("slide_count")) or 0
        if exact_slides is not None and isinstance(exact_slides, int) \
                and not isinstance(exact_slides, bool) and exact_slides > 0:
            # The fixed count is authoritative for the measured deck.
            expected_pages = exact_slides
        expected_claims = {}
        for number, entry in plan_by.items():
            visible = (_plain_text(entry.get("visible_claim"))
                       or _plain_text(entry.get("claim")))
            if visible:
                expected_claims[number] = visible
        deck = _check_deck(deck_path, expected_pages, expected_claims)
        problems.extend(dict(p, file="deck") for p in deck["problems"])

    return {
        "ok": not problems,
        "summary": {
            "plan_pages": len(plan_entries),
            "evidence_pages": len(ev_entries),
            "unique_plan_pages": len(plan_by),
            "unique_evidence_pages": len(ev_by),
            "paired_pages": len(set(plan_by) & set(ev_by)),
            "matched_claims": matched_claims,
            "declared_slide_count": plan.get("slide_count"),
            "exact_slides": exact_slides,
            "duration_s": duration_s,
            "explicit_seconds_pages": timed_pages,
            "explicit_seconds_total": total_seconds,
        },
        "problems": problems,
        "human_review": list(HUMAN_REVIEW),
        "deck": deck,
    }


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
    p = sub.add_parser("check-organization")
    p.add_argument("plan")
    p.add_argument("evidence")
    p.add_argument("--deck", default=None,
                   help="optional built .pptx to measure slide count + native notes")
    p.add_argument("--exact-slides", type=int, default=None, metavar="N",
                   help="optional fixed slide count for official cases: require "
                        "the plan's unique page count, declared slide_count (when "
                        "present) and measured deck slide count to equal N")
    p = sub.add_parser("preservation"); p.add_argument("source"); p.add_argument("out")

    args = ap.parse_args(argv)
    if args.cmd == "inspect":
        print(json.dumps(inspect(args.pptx), ensure_ascii=False, indent=2))
    elif args.cmd == "theme":
        print(json.dumps(theme_fonts(args.pptx), ensure_ascii=False, indent=2))
    elif args.cmd == "build":
        log = build(args.template, _load_json(args.spec), args.out,
                    spec_dir=os.path.dirname(os.path.abspath(args.spec)))
        print(json.dumps(log, ensure_ascii=False, indent=2))
    elif args.cmd == "diff":
        print(json.dumps(diff_decks(args.a, args.b), ensure_ascii=False, indent=2))
    elif args.cmd == "check-evidence":
        print(json.dumps(check_evidence_map(_load_json(args.json)),
                         ensure_ascii=False, indent=2))
    elif args.cmd == "check-plan":
        print(json.dumps(check_plan(_load_json(args.json)),
                         ensure_ascii=False, indent=2))
    elif args.cmd == "check-organization":
        report = check_organization(_load_json(args.plan), _load_json(args.evidence),
                                    deck_path=args.deck,
                                    exact_slides=args.exact_slides)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["ok"] else 1
    elif args.cmd == "preservation":
        print(json.dumps(verify_preservation(args.source, args.out),
                         ensure_ascii=False, indent=2))
    else:
        ap.print_help()
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
