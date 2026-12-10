# academic-template-adaptation skill package

- **Package id:** `ppt-710fbc72`
- **Version:** 0.3.0 (2026-12)
- **Topic:** 学术 PPT 模板与格式适配 - inherit the real master/layout template.
- **License:** text-only, no binaries shipped. Assets generated at runtime.

## What it is
A narrow Skill that applies an assigned template to academic content by
inheriting its **real** masters, layouts and placeholders, preserving theme
fonts, slide size, media and key values, and verifying that preservation. Ships
the shared python-pptx helper `scripts/ppt_kit.py` (`inspect`, `theme`,
`preservation`, `diff`) and synthetic fixtures.

## Dependencies / discovery
- Python 3.9+; Windows uses `py -3` (`python` may be legacy 2.x).
- `python-pptx >= 0.6.21`: `py -3 -m pip install python-pptx`.
- Preview: LibreOffice `soffice --headless --convert-to pdf` or advertised peer.
- Discover tools at runtime; never assume.

## Application
1. `py -3 scripts/ppt_kit.py inspect <template.pptx>` and `<source.pptx>`.
2. Map source pages to template layouts; rebuild with `build` (fonts unset).
3. Place source figures at their original aspect ratio. Transfer required native charts into the built deck.
4. Verify: `py -3 scripts/ppt_kit.py preservation <source> <out>`
   and `diff <source> <out>` to confirm key values survived.
5. Render and visually compare.

## Transfer an editable chart

Use `scripts/inventory.py inspect SOURCE.pptx` to find the source slide and
chart shape ID. Save the approved mapping as `CHART_PLAN.json`. A synthetic
mapping is:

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
- `py -3 scripts/ppt_kit.py inspect <template.pptx>`
- `py -3 scripts/ppt_kit.py preservation <source.pptx> <out.pptx>`
- `py -3 scripts/ppt_kit.py diff <source.pptx> <out.pptx>`
- Smoke: `py -3 ../smoke/smoke_test.py --mode template-adaptation`

## Limitations
- Chart transfer handles a top-level native chart with one embedded XLSX
  workbook. SmartArt, equations and OLE require manual editing.
- Missing layouts trigger a documented fallback.
- Rendering preservation needs a real render; the helper reads fonts/size/media
  from the file, not pixels.
- No fabricated values, citations or formal answers.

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
