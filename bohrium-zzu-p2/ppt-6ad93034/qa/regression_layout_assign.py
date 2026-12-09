#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Local synthetic regression for explicit build layout assignment.

Run from the package root (the directory containing scripts/):

    py -3 qa/regression_layout_assign.py

It builds a throwaway template from python-pptx's default presentation, so no
fixture is modified and no network/credentials are used. The synthetic material
is a generic physical-science abstract (blue-light germination endpoint).
"""

import json
import os
import shutil
import sys
import tempfile

from pptx import Presentation
from pptx.enum.shapes import PP_PLACEHOLDER as P

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(PKG, "scripts"))

import ppt_kit  # noqa: E402


def _find_layout(prs, need_title, need_body):
    """Return (master_index, layout_index, name) matching the slot pattern."""
    for mi, master in enumerate(prs.slide_masters):
        for li, layout in enumerate(master.slide_layouts):
            types = [ph.placeholder_format.type for ph in layout.placeholders]
            has_title = P.TITLE in types or P.CENTER_TITLE in types
            has_body = P.BODY in types or P.OBJECT in types
            if has_title == need_title and has_body == need_body:
                return mi, li, layout.name
    return None


def _page_text(slide):
    return "\n".join(
        sh.text_frame.text for sh in slide.shapes
        if sh.has_text_frame and sh.text_frame.text
    )


def main():
    tmp = tempfile.mkdtemp(prefix="ppt_kit_layout_")
    try:
        tpl = os.path.join(tmp, "template.pptx")
        spec_path = os.path.join(tmp, "spec.json")
        out = os.path.join(tmp, "deck.pptx")

        Presentation().save(tpl)
        prs = Presentation(tpl)

        content = _find_layout(prs, True, True)
        title_only = _find_layout(prs, True, False)
        blank = _find_layout(prs, False, False)
        if not content or not title_only or not blank:
            print("SKIP: default template lacks the required layout patterns")
            return 0

        # 1. Explicit indices choose the exact real layout and are echoed.
        spec = {"pages": [{
            "layout": "content",
            "master_index": content[0], "layout_index": content[1],
            "title": "Blue-light germination endpoint",
            "bullets": ["Dark control 70.0%", "Blue pulse 90.0%"],
            "notes": ["Synthetic QA page; not a scientific claim."],
        }]}
        log = ppt_kit.build(tpl, spec, out)
        page = log["pages"][0]
        assert page["master_index"] == content[0], page
        assert page["layout_index"] == content[1], page
        assert page["layout"] == content[2], page
        assert page["unplaced"] == [], page
        assert "title" in page["filled"] and "body" in page["filled"], page
        assert "notes" in page["filled"], page
        assert log["unplaced"] == [], log
        built = Presentation(out)
        assert built.slides[0].slide_layout.name == content[2]
        assert built.slides[0].has_notes_slide

        # 2. Assigned layout without a body slot: keep layout, report body.
        spec = {"pages": [{
            "layout": "content",
            "master_index": title_only[0], "layout_index": title_only[1],
            "title": "Result",
            "bullets": ["This bullet must not be invented elsewhere."],
        }]}
        log = ppt_kit.build(tpl, spec, out)
        page = log["pages"][0]
        assert page["layout_index"] == title_only[1], page
        assert page["layout"] == title_only[2], page
        assert page["unplaced"] == ["body"], page
        assert len(log["unplaced"]) == 1, log
        item = log["unplaced"][0]
        assert item["field"] == "body", item
        assert item["layout"] == title_only[2], item
        assert item["master_index"] == title_only[0], item
        assert item["layout_index"] == title_only[1], item
        warn = "\n".join(log["warnings"]).lower()
        assert "body" in warn and "before delivering" in warn, log["warnings"]
        built = Presentation(out)
        assert built.slides[0].slide_layout.name == title_only[2]
        assert "This bullet must not be invented elsewhere." not in _page_text(built.slides[0])

        # 3. Assigned layout without a title slot: keep layout, report title.
        spec = {"pages": [{
            "layout": "title",
            "master_index": blank[0], "layout_index": blank[1],
            "title": "Must not be placed anywhere",
        }]}
        log = ppt_kit.build(tpl, spec, out)
        page = log["pages"][0]
        assert page["layout_index"] == blank[1], page
        assert page["unplaced"] == ["title"], page
        assert log["unplaced"][0]["field"] == "title", log
        built = Presentation(out)
        assert "Must not be placed anywhere" not in _page_text(built.slides[0])

        # 4. Single index is a clear CLI failure and writes no deck.
        bad = os.path.join(tmp, "single.pptx")
        with open(spec_path, "w", encoding="utf-8") as fh:
            json.dump({"pages": [{"master_index": 0, "title": "x"}]}, fh)
        rc = ppt_kit.main(["build", "--template", tpl,
                           "--spec", spec_path, "--out", bad])
        assert rc != 0, rc
        assert not os.path.exists(bad), "single index wrote a deck"

        # 5. Out-of-range index is a clear CLI failure and writes no deck.
        bad = os.path.join(tmp, "range.pptx")
        with open(spec_path, "w", encoding="utf-8") as fh:
            json.dump({"pages": [{
                "master_index": 0, "layout_index": 999, "title": "x",
            }]}, fh)
        rc = ppt_kit.main(["build", "--template", tpl,
                           "--spec", spec_path, "--out", bad])
        assert rc != 0, rc
        assert not os.path.exists(bad), "out-of-range index wrote a deck"

        # 6. Ordinary pages keep the implicit signature fallback.
        spec = {"pages": [{"layout": "content", "title": "Implicit",
                           "bullets": ["Still works"]}]}
        log = ppt_kit.build(tpl, spec, out)
        page = log["pages"][0]
        assert page["master_index"] == content[0], page
        assert page["layout_index"] == content[1], page
        assert page["unplaced"] == [], page

        print("PASS: explicit layout indices, unplaced reporting, CLI failures")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
