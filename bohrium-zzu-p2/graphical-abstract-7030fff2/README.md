# graphical-abstract

**Version:** 1.1.0 · **Topic:** source-grounded, single-page graphical abstract.

Compresses the study into Question -> Approach -> Key result -> Conclusion,
renders a layered editable SVG (real selectable text) with legend, data-encoding
swatches and citations, exports PNG/PDF through a discovered renderer, and writes
`result.json` mirroring the case `output_contract`.

## Files

```
SKILL.md                     trigger + workflow + schema
README.md                    this file
scripts/drawkit.py           portable validator / SVG renderer / editor / exporter
scripts/run_case.py          case.json/task.md -> artifacts + result.json
scripts/smoke_demo.py        offline synthetic demo runner
fixtures/demo_graph.json     safe synthetic demo (invented values, clearly marked)
references/CHECKLIST.md      topic review checklist
```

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

## Example (SYNTHETIC)

```bash
py -3 scripts/drawkit.py selftest
py -3 scripts/smoke_demo.py --out ../smoke/graphical-abstract-demo
```

`fixtures/demo_graph.json` is an invented four-panel abstract ("sorbent A",
"pollutant P", "85% removal") where every value is explicitly labelled as
illustrative demo data. It must not be cited as a real result.

## result.json

`build_result` preserves **all** case `output_contract` keys, adds `case_id`, and
records `status`, `sources`, `uncertainty`, `change_record`, `validation`,
`artifacts`, `partial_notes`. No contract key or value is fabricated. All
generated values are assembled first, so a contract that explicitly lists
`case_id`/`status`/`summary`/`validation`/`change_record` is served the real
value (never the contract's description text); `partial` is reserved for declared
fields that genuinely have no value.

## Source and encoding QA (v3)

`drawkit.py validate` now checks the evidence chain, not just its presence:

1. **Citation resolution** - if `citations` is declared, any ID-shaped
   node/edge `evidence` (e.g. `S1`, `S1; S2`, or a list) must name a declared
   citation with nonempty `text`. Unknown, misspelled or empty-source ids are
   `E_NODE_CITATION` / `E_EDGE_CITATION`. Free-text anchors are never forced to
   resolve, so legacy correct graphs and prose stay valid. Citation-free
   navigation is valid when source evidence is optional, but an explicit
   ID-shaped `evidence` that does not resolve is still rejected.
2. **Colour encoding** - a declared, valid colour in `encodings` must actually
   appear on the fill or outline of a drawn node or panel (`E_ENCODING_UNUSED`), and one normalised colour
   declared with two different labels is `E_ENCODING_CONFLICT`. Generic edge
   styling, canvas backgrounds and the legend are excluded, and decoration
   colours need not be declared.

Static `validate` checks the colour on the modeled visual marks (node and panel
fills and outlines); the runtime render then checks the actual rendered SVG.
Generic arrow strokes and legend samples do not count as a node/panel colour.
When these checks fail the run is `partial`: the real editable SVG and any renderer
previews that succeeded are still written next to `result.json`, whose
`partial_notes` lists each actionable error. The layout/render path is
unchanged, so a normal synthetic spec still renders byte-identically.

## QA

```bash
py -3 scripts/drawkit.py selftest        # original tool self-test (no regression)
```

## Limitations

- Panel layout is a deterministic layered flow with optional manual `pos`/`rect`;
  it is not a full magazine-layout engine.
- Colour accessibility is supported by distinct panel positions and an explicit
  encoding legend, but a greyscale/substitution check must be done by inspecting
  the preview.
- Text metrics are estimated; inspect the rendered preview.
- No PDF-layer/OCR extraction: use the values the case supplies.
- PNG/PDF requires a discovered renderer; otherwise run is `partial`.

## Diagnostics

| Symptom | Check |
|---|---|
| value not in source | remove it; record under `uncertainty` |
| legend colour mismatch | `encodings` must match a node or panel fill or outline |
| declared colour unused | every colour `value` in `encodings` must appear on a drawn node or panel fill or outline (`E_ENCODING_UNUSED`); static `validate` checks the modeled marks, the runtime checks the rendered SVG, and generic arrow strokes or legend samples do not count |
| colour means two things | one normalised colour with two labels is `E_ENCODING_CONFLICT` |
| unknown/missing citation id | ID-shaped node/edge `evidence` must resolve to a declared citation with nonempty `text` (`E_NODE_CITATION` / `E_EDGE_CITATION`); citation-free navigation is valid when evidence is optional, but explicit invalid IDs are still rejected; free-text anchors stay prose |
| wrong reading order | the `sequence` edge chain Q -> M -> R -> C |
| `status: partial`, no preview | install a renderer; see `exports.notes` |
| label clipped | raise `wrap`/`min_w` or set `pos` |
| long panel heading overflows | headings wrap to the measured panel width and the top band grows by one line height per extra row, so only genuinely over-long short labels are redrawn |
| edge label overlaps both nodes | a wide label in a tight horizontal corridor is wrapped into the gap; if it still cannot fit, `result.json` is `partial` with an actionable note instead of claiming a clean render |
| removing an edge leaves an orphan arrow/label | each generated edge keeps `id="edge-X"` inside a code-owned `edgegroup-X` parent, so removing `edge-X` also drops its terminal, label and metadata record; an external/legacy SVG without that parent removes only the named element and is reported `partial` (ambiguous ownership) |
| edit id missing | `drawkit.py inspect <svg>` |


## Verification for a one-page abstract

Use the [case runner and spec example](SKILL.md) to check the four-beat
reading order and declared CSV source cells. For each checked numeric label,
the runner keeps the original result contract and identifies the element in
the validation report if the source row or displayed text disagrees. A
separate geometry check measures the editable SVG routes after drawing.
The renderer tries clear orthogonal paths around intervening node bounds.
Review labels and edge crossings at the requested print size in both
previews. Confirm units, conditions and scientific meaning with the source
for each element, including elements without a CSV check.
