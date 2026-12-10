# academic-deck-generation-editing skill package

- **Package id:** `ppt-6ad93034`
- **Version:** 0.1.0 (2026-12)
- **Topic:** 学术 PPT 生成与编辑 - generate + iterate an academic deck.
- **License:** text-only, no binaries shipped. Assets generated at runtime.

## What it is
A narrow Skill for generating a deck from a paper and then editing it in
recorded rounds (compress/expand/audience/language/figure swap) while keeping
terms, symbols and figure numbers identical to the source. Ships the shared
python-pptx helper `scripts/ppt_kit.py` (build with verified original-PDF figure
placement, `diff`, evidence checks) and synthetic fixtures.

## Dependencies / discovery
- Python 3.9+; on Windows use `py -3` (`python` may be legacy 2.x).
- `python-pptx >= 0.6.21`: `py -3 -m pip install python-pptx`.
- PDF text: preinstalled `pdfplumber`/`pymupdf` or extraction from `task.md`.
- Preview: LibreOffice `soffice --headless --convert-to pdf` or advertised peer.
- Discover tools at runtime; never assume.

## Application
1. `py -3 scripts/ppt_kit.py inspect <tpl.pptx>`
2. Write `spec.json` (page roles, claims, bullets, pictures, notes, evidence).
3. `py -3 scripts/ppt_kit.py build --template <tpl> --spec spec.json --out deck_v1.pptx`
4. Apply edits to a copy of the spec; rebuild `deck_v2.pptx`.
5. `py -3 scripts/ppt_kit.py diff deck_v1.pptx deck_v2.pptx` -> record the round.
6. Render and visually check.

### Exact layout assignment (build)

To force one real template layout for a page, add **both** zero-based indices,
taken from `inspect`, to that page in `spec.json`:

```json
{"layout": "content", "master_index": 0, "layout_index": 5,
 "title": "Result", "bullets": ["..."]}
```

`build` validates that both are non-negative integers inside the template range,
uses that exact master/layout, and reports the actual `master_index` and
`layout_index` for every page in the log. A single index, a negative/non-integer
value, or an out-of-range index aborts with a clear error and writes no deck.
Pages without indices keep the existing signature-based layout fallback.

If a valid assigned layout has no placeholder for a requested non-empty
title/subtitle/body, `build` keeps the slide on that assigned layout and never
switches layouts or invents text. The exact field and layout appear in
`warnings` and under the top-level `unplaced` list (and each page's `unplaced`
list); repair the spec or choose a layout that owns the required slot before
delivering. Pictures and speaker notes are unaffected.

### Fill a specific text slot (`placeholder_text`)

The legacy `bullets` field always writes the **first** BODY/OBJECT placeholder,
so a layout with two legitimate text slots cannot have both populated by
`build` alone. Add an optional per-page `placeholder_text` list to write real
placeholders by the exact OOXML clone `idx` reported by `inspect`:

```json
{"layout": "content", "master_index": 0, "layout_index": 5,
 "title": "Result",
 "placeholder_text": [
   {"idx": 1, "text": ["Left column point", "second line"]},
   {"idx": 2, "text": "Right column text"}]}
```

- `idx` must be a non-negative integer (JSON `true`/`0.0` are rejected) and may
  appear at most once in the list.
- `text` must be a string, or a list of strings for bullets.
- An `idx` with no matching placeholder on the slide, or one that is not a text
  placeholder, aborts the build with a clear error and writes no deck — the
  exact slot is never faked with an added text box.
- An `idx` already written by the legacy `title`/`subtitle`/`bullets` fields is
  skipped with a warning, so no exact slot is double-written.
- Theme fonts, native formatting, speaker notes and editable placeholder text
  are preserved; the page log records each write as `placeholder_text[<idx>]`.

Pages without `placeholder_text` keep the existing legacy behaviour unchanged.

### Verified original PDF figures (`picture`)

A page may carry a `picture`. The legacy form is unchanged: a real image file
plus an explicit EMU box, contained without distortion.

```json
{"layout": "content",
 "picture": {"path": "figs/dose_curve.png", "box": [914400, 1600200, 5486400, 3200400]}}
```

To place the paper's **own** figure and prove where it came from, use the
verified-PDF form instead:

```json
{"layout": "content", "master_index": 0, "layout_index": 5,
 "title": "Dose response",
 "picture": {
   "source_pdf": "paper.pdf",
   "source_page": 3,
   "caption": "Figure 2. Germination vs. blue-light dose.",
   "clip_pts": [72.0, 240.0, 468.0, 540.0],
   "placeholder_idx": 1}}
```

- `source_pdf` is absolute or **relative to the spec directory** (`--spec`).
- `source_page` is 1-based; `clip_pts` is `[x0, y0, x1, y1]` in PDF points.
- `caption` must be an **exact on-page fragment**. The sibling
  `crop_figure.crop` re-checks page bounds, that the clip lies on the page and
  that the caption text really occurs on that page; a wrong/absent caption or an
  off-page clip aborts with a clear error and writes no deck.
- `placeholder_idx` is an **exact** `inspect` clone index for a native
  `PICTURE`/`OBJECT` slot. The crop is contained inside that slot's real
  geometry (aspect preserved, no stretch) and, where the slot supports it, is
  inserted as a real editable picture (`insert_picture`) rather than a slide
  screenshot. Text placeholders and speaker notes are untouched.
- The asset is written next to the output as `<deck>_assets/*.png` unless the
  page supplies `"asset"`. Its dpi defaults to 240 (100–600 allowed).
- The page's `picture` log entry records the real PDF source SHA-256, page,
  caption fragment, clip, asset SHA-256, the exact EMU geometry placed, and
  whether the slot was native.

An absent/ineligible slot, a non-integer or unknown `placeholder_idx`, a missing
`source_pdf`/asset, or both `path` and `source_pdf` supplied at once aborts the
build — no figure is fabricated and no slide is silently wrong.

## Native deck edit (targeted, keeps the original file)
`py -3 scripts/native_deck.py edit START.pptx EDITS.json OUT.pptx`

- plan: `[{"slide":2,"shape_id":4,"before":"exact phrase","after":"new text"}]`,
  or add `"target":"notes"` to edit speaker notes.
- `before` must occur exactly once in that text frame. It may span several styled
  runs in one paragraph: only the matched span is rewritten, the new text inherits
  the first matched run's style, the prefix/suffix keep their own runs and styles,
  fully covered middle or emptied runs are dropped, and runs are never merged or
  globally replaced. One-run matches behave exactly as before.
- Clear errors (no output written) for absent/repeated text, cross-paragraph or
  line-break spans, unknown/ambiguous shape IDs, an empty plan, or an existing
  `OUT.pptx`. The source archive is never modified. Text inside grouped shapes is
  not traversed, so ungroup or edit those manually.
- Verify a round with `py -3 scripts/ppt_kit.py diff START.pptx OUT.pptx`.
- Local red/green regression (synthetic, run from the repository root):
  `py -3 qa/regression_multirun.py`; details in `qa/README.md`.

## Example
`examples/example_invocation.md` runs a generation + one edit round on
`fixtures/` and prints the diff command. Fixture material is synthetic and safe.

## Diagnostics
- `py -3 scripts/ppt_kit.py diff <v1.pptx> <v2.pptx>`
- `py -3 scripts/ppt_kit.py inspect <deck.pptx>`
- `py -3 scripts/ppt_kit.py check-evidence fixtures/evidence_map.json`
- Smoke: `py -3 ../smoke/smoke_test.py --mode generation-editing`

## Limitations
- No rendering inside the package; overflow is an estimate.
- Cannot edit charts/SmartArt/equations; keep the original figure image.
- Version diff is text+notes+image level (image content hash and placement,
  including grouped pictures), not a pixel-perfect layout diff.
- No fabricated science, metrics or citations.
