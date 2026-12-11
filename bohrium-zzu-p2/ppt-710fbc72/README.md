# academic-template-adaptation skill package

- **Package id:** `ppt-710fbc72`
- **Version:** 0.4.0 (2026-12)
- **Topic:** 学术 PPT 模板与格式适配 - inherit the real master/layout template.
- **License:** text-only, no binaries shipped. Assets generated at runtime.

## What it is
A narrow Skill that applies an assigned template to academic content by
inheriting its **real** masters, layouts and placeholders, preserving theme
fonts, slide size, media and key values, and verifying that preservation. Ships
the shared python-pptx helper `scripts/ppt_kit.py`, the native-object helpers
`scripts/inventory.py` / `scripts/native_deck.py`, the one-command delivery
runner `scripts/run_case.py`, and synthetic fixtures.

## Dependencies / discovery
- Python 3.9+; Windows uses `py -3` (`python` may be legacy 2.x).
- `python-pptx >= 0.6.21`: `py -3 -m pip install python-pptx`.
- Preview: LibreOffice `soffice --headless --convert-to pdf`, installed Windows
  PowerPoint COM, or an injected local renderer. Discover tools at runtime;
  never assume. No network access is used.

## First command: deliver a case end-to-end

`run_case.py` is the preferred first command. It inspects the real template,
calls `ppt_kit.open_template`/`ppt_kit.build`, transfers mapped native charts in
scratch, verifies the target with `inventory.inspect` and (when a starting deck
is supplied) source preservation with `inventory.diff`, then writes the deck and
records.

```sh
python3 scripts/run_case.py \
  --case /input/case.json \
  --template /input/ASSIGNED_TEMPLATE.pptx \
  --plan /app/work/plan.json \
  --output /app/output \
  --source /input/STARTING_DECK.pptx
```

Options:

- `--template PPTX/POTX` - assigned template; inherited, never edited.
- `--plan JSON` - build plan (below).
- `--output DIR` - deck and records destination.
- `--case JSON` - optional `case_id` + `output_contract` source.
- `--source FILE` - optional and repeatable: a `.pptx`/`.potx` starting deck or
  the actual `.md`/`.txt`/`.pdf` paper. Papers are recorded, never parsed into
  invented claims.
- `--preview-PDF [PDF]` - an existing PDF the actor already rendered from the
  **exact final deck**; a bare flag means "require a real self-render".
- `--renderer ARGV` - injected local renderer argv (quoted command string or
  JSON array of strings) with `{pptx}`, `{outdir}` and `{pdf}` placeholders; no
  shell is used.
- `--powerpoint-com` - opt in to the installed Windows PowerPoint COM fallback
  after LibreOffice (it has no hard child-process timeout).
- `--render-timeout SECONDS` - hard child-process timeout (default 180).
- `--no-render` - skip rendering.

Exit code 0 means a deck was delivered (`complete` or `partial`); 2 means
nothing usable was produced (`failed`). `result.json` is written whenever the
output directory is usable.

### Plan

`pages` uses exactly the existing `ppt_kit.build` fields:

```json
{
  "pages": [
    {"layout": "title", "title": "Example title", "subtitle": "Example subtitle",
     "notes": ["Example speaker note"],
     "evidence": {"page": 1, "claim": "Example claim", "source": "Example source"}},
    {"layout": "content", "master_index": 0, "layout_index": 1,
     "title": "Example section", "bullets": ["Example point"],
     "notes": ["Example speaker note"],
     "evidence": {"page": 2, "claim": "Example claim", "source": "Example source"}}
  ]
}
```

Allowed page fields: `layout`, `master_index`, `layout_index`, `title`,
`title_size`, `subtitle`, `bullets`, `picture` (`path` + `box`), `notes`,
`evidence`. Picture paths resolve relative to the plan file. Unknown page fields
are reported and ignored. The plan must already carry actor-grounded claims,
quotes and numbers; the runner does not infer scientific content. Page evidence
and notes are carried into `result.json` and `adaptation_log.json`.

An optional top-level `native_charts` list is forwarded, in order, to
`native_deck.transfer_chart` before rendering:

```json
{"native_charts": [
  {"source": "source-a.pptx", "source_slide": 1, "source_shape_id": 4,
   "target_slide": 2, "box_emu": [914400, 2743200, 4572000, 1828800]}
]}
```

Each item keeps the existing chart-plan fields (`source_slide`,
`source_shape_id`, `target_slide`, `box_emu`). Use an explicit `source` per item
when mixing multiple source decks; a single `--source` deck is used
automatically. With more than one source deck, an item without a mapped source
is skipped and reported instead of guessed.

With exactly one source deck, every native source chart is reconciled by
identity (resolved source path + one-based slide + native shape id) against the
successful transfer logs, so a moved or duplicated transfer is still preserved.
Any source chart without a successful transfer makes the result `partial`,
unless it is explicitly omitted with a one-based slide, integer shape id(s) and
a real nonempty reason:

```json
{"omitted_native_charts": [
  {"slide": 2, "shape_ids": [5], "reason": "Decorative chart, not part of the claim."}
]}
```

Omissions are reported separately in the result and adaptation log. Multi-source
ambiguity and no-chart decks keep their existing behavior.

### Output contract

`case["output_contract"]` may be a role -> literal filename mapping, or a list
of literal filenames / `{role, filename}` objects. The small documented mapping:

| role | accepted key aliases | default |
|-|-|-|
| deck | `deck`, `pptx`, `presentation`, `slides`, `output_deck` | `deck.pptx` |
| pdf | `pdf`, `preview`, `preview_pdf`, `rendered_pdf` | `<deck stem>.pdf` |
| preservation | `preservation`, `preserve`, `preservation_report` | `preservation.json` |
| adaptation_log | `adaptation_log`, `log`, `build_log`, `change_record`, `report` | `adaptation_log.json` |
| evidence | `evidence`, `evidence_report`, `evidence_map` | `evidence.json` |
| result | `result`, `result_json`, `summary` | `result.json` |

Filenames are literal **basenames**. Absolute paths, path separators, traversal
and Windows-reserved names are rejected and fall back to the default name with
an honest `partial` reason. Unknown original keys are preserved in
`result["output_contract"]` as `null`. `result.json` is always written as the
canonical result; a contract-supplied result filename receives the same payload.

### Preview policy (never a mock)

The runner tries, in order: an injected `--renderer`, a pty-free LibreOffice
process with a private `UserInstallation` profile and private cwd/cache plus a
hard timeout, then (only with `--powerpoint-com`) installed Windows PowerPoint
COM. If a caller supplies
`--preview-PDF PATH`, the PDF signature is checked and the file is copied; the
result records that exact-deck provenance was not independently proven. If no
real render happens, `preview` is `null`/`unavailable` and the reason is
recorded. No placeholder PDF is ever written.

## Manual fallback

1. `py -3 scripts/ppt_kit.py inspect <template.pptx>` and `<source.pptx>`.
2. Map source pages to template layouts; rebuild with `build` (fonts unset).
3. Place source figures at their original aspect ratio. Transfer required native charts into the built deck.
4. Verify: `py -3 scripts/ppt_kit.py preservation <source> <out>`
   and `diff <source> <out>` to confirm key values survived.
5. Render and visually compare.

## Exact in-place edits are a separate path

`run_case.py` builds a new deck from a plan. When the case is a minimal exact
edit of a supplied deck on its own layout, use the older separate command:

```sh
python3 scripts/native_deck.py edit START.pptx EDITS.json OUT.pptx
```

An edit plan is an array of exact text replacements with `slide`, `shape_id`,
`before`, `after` (or `"target": "notes"`). It preserves untouched objects and
run formatting, and refuses ambiguous or split-run matches.

## Transfer an editable chart manually

Use `scripts/inventory.py inspect SOURCE.pptx` to find the source slide and
chart shape ID. Save the approved mapping as `CHART_PLAN.json`:

```json
{"source_slide": 1, "source_shape_id": 4, "target_slide": 1,
 "box_emu": [914400, 2743200, 4572000, 1828800]}
```

```sh
python3 scripts/native_deck.py transfer-chart SOURCE.pptx BASE.pptx CHART_PLAN.json OUT.pptx
```

Slide numbers are 1-based. The box is left, top, width and height in integer
EMU. Choose a region within the target canvas using the assigned layout.
The command writes a new deck and reports the destination shape ID and SHA-256
digests for the original chart XML and workbook. Use `inventory.py diff` and
render the editable output to confirm the data and placement. Tested with
`python-pptx 1.0.2`. Charts with external data or additional linked parts
require a separate PowerPoint workflow.

## Example
`examples/example_invocation.md` shows the inspect -> build -> preservation ->
diff chain on `fixtures/`. Fixture material is synthetic and safe.

## Diagnostics
- `py -3 scripts/run_case.py --help`
- `py -3 scripts/ppt_kit.py inspect <template.pptx>`
- `py -3 scripts/ppt_kit.py preservation <source.pptx> <out.pptx>`
- `py -3 scripts/ppt_kit.py diff <source.pptx> <out.pptx>`
- Smoke: `py -3 ../smoke/smoke_test.py --mode template-adaptation`

## Limitations
- Chart transfer handles a top-level native chart with one embedded XLSX
  workbook. SmartArt, equations and OLE require manual editing.
- Missing layouts trigger a documented fallback.
- Rendering preservation needs a real render; the helper reads fonts/size/media
  from the file, not pixels. No renderer means no preview, never a fake one.
- No fabricated values, citations or formal answers.
- No network access.

## Verify editable source objects and assigned template

Use `scripts/inventory.py diff SOURCE.pptx OUT.pptx --template TARGET.pptx`.
The comparison reports placed images by content hash, nested grouping paths,
editable chart treatment, tables, notes and numeric changes. Verify assignment
of master, layout and target dimensions separately from preservation of source
content. Assignment is checked along the real slide -> layout -> slide-master ->
active-theme chain using canonical OOXML content (package-scoped relationship
ids resolved), so a different master colour palette fails even when names and
placeholder geometry match, while notes-only themes are ignored so adding native
notes still matches the assigned template. A chart whose cached chart XML is
unchanged but whose embedded editable workbook changed is reported as
`changed_embedded_workbook`; charts without an embedded workbook are still
compared by their chart XML alone. Reordered slides and intentional crop changes
need case-specific review.
