# academic-template-adaptation skill package

- **Package id:** `ppt-710fbc72`
- **Version:** 0.1.0 (2026-12)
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
3. Contain-adapt figures; do not stretch.
4. Verify: `py -3 scripts/ppt_kit.py preservation <source> <out>`
   and `diff <source> <out>` to confirm key values survived.
5. Render and visually compare.

## Example
`examples/example_invocation.md` shows the inspect -> build -> preservation ->
diff chain on `fixtures/`. Fixture material is synthetic and safe.

## Diagnostics
- `py -3 scripts/ppt_kit.py inspect <template.pptx>`
- `py -3 scripts/ppt_kit.py preservation <source.pptx> <out.pptx>`
- `py -3 scripts/ppt_kit.py diff <source.pptx> <out.pptx>`
- Smoke: `py -3 ../smoke/smoke_test.py --mode template-adaptation`

## Limitations
- Cannot edit charts/SmartArt/equations/OLE; keeps original objects and records
  the limitation instead of flattening them.
- Missing layouts trigger a documented fallback.
- Rendering preservation needs a real render; the helper reads fonts/size/media
  from the file, not pixels.
- No fabricated values, citations or formal answers.

## Verify editable source objects and assigned template

Use `scripts/inventory.py diff SOURCE.pptx OUT.pptx --template TARGET.pptx`.
The comparison reports placed images by content hash, nested grouping paths,
editable chart treatment, tables, notes and numeric changes. Verify assignment
of master, layout and target dimensions separately from preservation of source
content. Reordered slides and intentional crop changes need case-specific review.
