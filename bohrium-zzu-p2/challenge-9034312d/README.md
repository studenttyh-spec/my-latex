# apparatus-technical-route

**Version:** 1.1.0 · **Topic:** source-grounded experimental apparatus and
technical-route diagrams.

Builds a validated unit/stream/step graph, lays it out left-to-right by flow
order, and renders a layered editable SVG with legend and citations, plus PNG/PDF
exports and a `result.json` mirroring the case `output_contract`.

## Files

```
SKILL.md                     trigger + workflow + schema
README.md                    this file
scripts/drawkit.py           portable validator / SVG renderer / editor / exporter
scripts/run_case.py          case.json/task.md -> artifacts + result.json
scripts/smoke_demo.py        offline synthetic demo runner
fixtures/demo_graph.json     safe synthetic demo spec (invented apparatus)
references/CHECKLIST.md      topic review checklist
```

## Dependencies and discovery

- Python 3.8+ (`py -3` on Windows; `python` may be legacy Python 2).
- Core: **stdlib only** (validate, layout, SVG, edit, result.json).
- Preview export: discovered at runtime from `cairosvg`, `rsvg-convert`,
  `inkscape`, ImageMagick `magick`, headless `chromium`/`google-chrome`.
  Install e.g. `apt-get install librsvg2-bin` or `pip install cairosvg`.
- Fonts: SVG keeps text as `<text>` with a fallback stack; install
  `fonts-noto-cjk` for CJK in bitmap previews.

## Usage

```bash
# 1. author the spec from the real case (see SKILL.md)
# 2. validate
py -3 scripts/drawkit.py validate /app/work/spec.json
# 3. build outputs + result.json
py -3 scripts/run_case.py --input /input --output /app/output \
    --work /app/work --spec /app/work/spec.json
# 4. selective edit of an existing apparatus SVG
py -3 scripts/drawkit.py inspect original.svg
py -3 scripts/drawkit.py edit original.svg edits.json edited.svg
```

## Example (SYNTHETIC)

```bash
py -3 scripts/drawkit.py selftest
py -3 scripts/smoke_demo.py --out ../smoke/apparatus-demo
```

`fixtures/demo_graph.json` is an invented 6-step feed -> reaction -> separation ->
characterization route with an effluent branch. It is not a real apparatus and
must not be cited.

## result.json

`build_result` preserves **all** case `output_contract` keys, adds `case_id`, and
records `status`, `sources`, `uncertainty`, `change_record`, `validation`,
`artifacts`, `partial_notes`. No contract key is fabricated.

## Limitations

- Layered DAG layout, not a piping/engineering CAD solver; port-level geometry is
  represented by ordered anchors, not true port coordinates.
- Crossings are not globally minimised; dense recycle networks may need `pos`.
- Text width is estimated; inspect the rendered preview.
- PDF/PNG depends on a discovered renderer; otherwise run is `partial`.
- No OCR/PDF-layer parsing: use the text/tables the case supplies.

## Diagnostics

| Symptom | Check |
|---|---|
| arrow points backwards | swap `from`/`to`; feedback only for recycles |
| step numbers wrong | labels are free text; re-check against `task.md` |
| branch looks merged | ensure distinct edges share the correct source id |
| `status: partial` no preview | install a renderer; see `exports.notes` |
| label clipped | raise node `wrap`/`min_w` or set `pos` |
| edit id missing | `drawkit.py inspect <svg>` |
