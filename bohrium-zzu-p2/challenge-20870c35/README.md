# evidence-based-report-organization skill package

- **Package id:** `challenge-20870c35`
- **Version:** 0.2.0 (2026-12)
- **Topic:** 学术汇报内容组织 - organize pages around audience, time and evidence.
- **License:** text-only, no binaries shipped. Assets generated at runtime.

## What it is
A narrow Skill that turns source material into a *purpose-built* talk: a fixed
goal/audience/time/slide budget, a claim-per-page narrative order with evidence
anchors and confidence labels, and a Q&A backup plan - then builds an editable
deck with native notes. Ships the shared python-pptx helper
`scripts/ppt_kit.py` (with `check-plan`, `check-evidence`, and the cross-file
`check-organization`).

## Dependencies / discovery
- Python 3.9+; Windows uses `py -3` (`python` may be legacy 2.x).
- `python-pptx >= 0.6.21`: `py -3 -m pip install python-pptx`.
- Preview: LibreOffice `soffice --headless --convert-to pdf` or advertised peer.
- Discover tools at runtime; do not assume they exist.

## Application
1. Read the fixed audience/duration/slide-count from `case.json` / `task.md`.
2. Write `org_plan.json` and `evidence_map.json`, then reconcile them together:
   ```
   py -3 scripts\ppt_kit.py check-organization org_plan.json evidence_map.json
   ```
   (use `python3 .../ppt_kit.py check-organization ...` outside Windows).
   When the case fixes a slide count `N`, add `--exact-slides N`; generic
   callers that only have a budget omit it. The individual `check-plan` /
   `check-evidence` commands still exist.
3. Write `spec.json` in the page order chosen, with notes and evidence per page.
4. Build, render, and visually inspect. Optionally re-run the reconciler with
   `--deck deck.pptx` to measure slide count, native notes and the expected
   visible claim on each page.
5. Record changes and uncertainty in `result.json` (keep original contract keys).

## Cross-file organization check
`check-organization` is the v2 addition. It reads the same `org_plan.json`
(`pages[].page`, `.claim`, optional `.visible_claim`, optional `.seconds`)
and `evidence_map.json` (`pages[].page`, `.claim`, `.source`) formats as
before and pairs rows by **slide number + normalized claim**. Copy the same
claim into both files.
Unicode composition and whitespace are normalized. Numbers, units, signs,
and wording are compared as written. It reports, with `file`, `page`, and both
claims where relevant:
- `duplicate_page`, `invalid_page` (non-positive / non-integer),
- `missing_in_evidence`, `extra_in_evidence` (extra evidence is unsupported),
- `missing_claim`, `missing_source`,
- `claim_mismatch`,
- `page_order` (rows must be 1..N in presentation order),
- explicit-timing problems (`invalid_seconds`, `invalid_duration`,
  `seconds_overflow`),
- `missing_visible_claim` under `--deck` (page + expected text).

Timing is opt-in: if any page has `seconds`, each value must be a positive
finite number and the sum must be `<= duration_min * 60`. Once page `seconds`
are present, a supplied `duration_min` that is missing, non-finite or
non-positive is reported explicitly as `invalid_duration` rather than being
silently ignored. If no page has `seconds`, behaviour is identical to the
legacy `check-plan` (no timing problems are invented, and `duration_min` is
not judged).

### Fixed slide count (`--exact-slides N`)
Official cases publish a **fixed** slide count; generic callers use
`slide_count` only as a budget. Pass `--exact-slides N` when the case fixes it
(the `N` from `case.json` / `task.md`). The flag is explicit and additive:
- the plan's **unique** page count (`len(unique pages)`) must equal `N` -
  otherwise `exact_slides_plan_mismatch`;
- the plan's declared `slide_count`, **when provided**, must equal `N` -
  otherwise `exact_slides_declared_mismatch`;
- when `--deck` is also supplied, the **measured native slide count** must
  equal `N` (reported through the deck's `deck_page_count_mismatch`);
- a non-positive/non-integer value is reported as `invalid_exact_slides`.

Omitting `--exact-slides` keeps the previous behaviour exactly (no
fixed-count requirement), so existing callers are unchanged.

`--deck deck.pptx` is an optional measured path: it opens the built deck,
compares its slide count with the number of unique plan pages (or with `N`
when `--exact-slides N` is given), checks that
every slide has real native speaker notes, and verifies the expected visible
claim on the expected slide. The expected text is the plan row's optional
`visible_claim` when present, otherwise its `claim`. The comparison reuses the
same Unicode/whitespace normalization and requires a **complete** native
title/paragraph match (grouped shapes and table cells included); it never
reads speaker notes, never accepts a substring, and never accepts the claim
just because it appears on an unrelated slide. A missing claim is reported
with its page and, when the exact text occurs on exactly one other slide,
that slide as `found_on`. Visual order and layout still require a real render.

### Authoring `visible_claim`
When the deck title or bullet must be shorter or differently worded than the
plan claim, add `visible_claim` to that plan row with the **exact on-slide
text**. Otherwise copy `claim` word-for-word onto the slide. Both are
compared with only Unicode composition and whitespace normalized, so keep
numbers, units, signs and wording as they appear. This check only proves the
text is present; whether the visible wording still means what the source
supports remains a human review item.

### What still needs human review
- Whether a matched claim is **factually supported** by the cited source (the
  checker does not parse source text).
- Whether the visible on-slide claim still preserves the meaning of the
  planned claim and the cited source (the deck check only proves the exact
  text appears on the expected slide).
- Confidence / strength labels and every quoted number.
- Whether narrative order and page count fit the fixed audience and time.
- Whether native notes are accurate, not just present or duplicated slide text.
- Fonts, colour, template compliance and overflow in the rendered PDF/PNG.

## Example
`examples/example_invocation.md` validates the fixture plan and builds a deck
from `fixtures/`. Fixture material is synthetic and safe.

## Diagnostics
- `py -3 scripts/ppt_kit.py check-plan fixtures/org_plan.json`
- `py -3 scripts/ppt_kit.py check-evidence fixtures/evidence_map.json`
- `py -3 scripts/ppt_kit.py check-organization fixtures/org_plan.json fixtures/evidence_map.json`
- `py -3 scripts/ppt_kit.py check-organization org_plan.json evidence_map.json --exact-slides 5`
- `py -3 scripts/ppt_kit.py check-organization org_plan.json evidence_map.json --deck deck.pptx`
- `py -3 scripts/ppt_kit.py check-organization org_plan.json evidence_map.json --exact-slides 5 --deck deck.pptx`
- `py -3 scripts/ppt_kit.py inspect <deck.pptx>`
- Smoke: `py -3 ../smoke/smoke_test.py --mode organization`

## Limitations
- Plan/evidence checks are structural (presence, pairing + budget), not
  scientific review; matched claims still need a human source check.
- Deck order is checked structurally at plan level; visual order needs a render.
- Overflow is an estimate; a real render is required for layout truth.
- No invented citations, data or formal answers.
