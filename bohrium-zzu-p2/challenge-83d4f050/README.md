# biological-mechanism-pathway

**Version:** 1.1.0 · **Topic:** source-grounded, non-sensitive biological
mechanism / pathway diagrams.

Builds a validated entity-interaction graph (typed edges, compartment bands),
renders a layered editable SVG with legend and citations, exports PNG/PDF through
a discovered renderer, and writes `result.json` mirroring the case
`output_contract`.

## Files

```
SKILL.md                     trigger + safety scope + workflow + schema
README.md                    this file
scripts/drawkit.py           portable validator / SVG renderer / editor / exporter
scripts/run_case.py          case.json/task.md -> artifacts + result.json
scripts/smoke_demo.py        offline synthetic demo runner
fixtures/demo_graph.json     generic textbook-style demo (invented, non-sensitive)
references/CHECKLIST.md      topic review checklist
```

## Safety

This package is for **standard, established, non-pathogen** diagrams only. It
must not be used for pathogen engineering, virulence/toxin mechanisms,
gain-of-function work, synthesis routes or other operationally risky content.

## Dependencies and discovery

- Python 3.8+ (`py -3` on Windows; `python` may be Python 2).
- Core: **stdlib only** (validate, layout, SVG, edit, result.json).
- Preview export: discovered from `cairosvg`, `rsvg-convert`, `inkscape`,
  `magick`, headless `chromium`. Install e.g. `pip install cairosvg` or
  `apt-get install librsvg2-bin`.
- Fonts: text stays as `<text>` with a fallback stack; install `fonts-noto-cjk`
  for CJK bitmap previews.

## Usage

```bash
py -3 scripts/drawkit.py validate /app/work/spec.json
py -3 scripts/run_case.py --input /input --output /app/output \
    --work /app/work --spec /app/work/spec.json
py -3 scripts/drawkit.py inspect original.svg
py -3 scripts/drawkit.py edit original.svg edits.json edited.svg
```

## Example (SYNTHETIC, non-sensitive)

```bash
py -3 scripts/drawkit.py selftest
py -3 scripts/smoke_demo.py --out ../smoke/pathway-demo
```

`fixtures/demo_graph.json` is a generic growth-factor signalling sketch:
ligand -> membrane RTK -> cytoplasmic kinase cascade -> transcription factor ->
nuclear target gene -> response, with a negative regulator. It is invented
teaching material, not a specific organism, disease or experimental result.

## result.json

`build_result` preserves **all** case `output_contract` keys, adds `case_id`, and
records `status`, `sources`, `uncertainty`, `change_record`, `validation`,
`artifacts`, `partial_notes`. No contract key or citation is fabricated.

## Limitations

- Layered DAG + optional manual compartment bands; not a force-directed pathway
  layout and not a membrane-geometry model.
- Crossing minimisation is heuristic; dense cycles may need manual `pos`.
- Text metrics are estimated; inspect the rendered preview.
- No PDF-layer/OCR extraction: use the text the case supplies.
- PNG/PDF requires a discovered renderer; otherwise run is `partial`.

## Diagnostics

| Symptom | Check |
|---|---|
| inhibition arrow looks like activation | `rel` must be `inhibition` |
| receptor in wrong band | group `rect` and node `pos` y-ranges |
| reversed direction | swap `from`/`to` |
| `W_LEGEND_MISSING` | add relation to `legend` |
| `status: partial`, no preview | install a renderer; see `exports.notes` |
| edit id missing | `drawkit.py inspect <svg>` |
| edit id duplicated (`ambiguous duplicate id`) | make ids unique; target left unchanged |
| edit changed the wrong element | ids/attrs match exact names only, never `data-*` substrings |


## Remove an editable connector

Generated connectors have a stable editable path ID such as `edge-E`.
To delete that connector, pass `{"id": "edge-E", "remove": true}` in the
edits list and run the selective edit workflow with the supplied SVG.
When the source records ownership of the connector's group, the edit
removes its line, terminal glyph, label, label background and edge
metadata. Other SVG elements retain their original content. Export a
fresh PNG and PDF from the edited file and review both against the request.

With a legacy or external SVG lacking recorded ownership, the edit
removes only the specified element. The result is `partial` and lists
the ambiguous removal. Inspect the original file for independently named
terminal or label elements before editing those IDs. The edit report
lists applied, missing and verified whole-connector removals.
