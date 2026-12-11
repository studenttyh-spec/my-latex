# editable-relationship-schematic

**Version:** 1.1.0 · **Type:** SKILL package · **Topic:** source-grounded editable
relationship / evidence schematic.

Turns real case material into a validated, typed entity-relationship graph and
then into a layered, editable SVG with legend and citations, plus PNG/PDF
exports and a `result.json` that mirrors the case `output_contract`.

## Files

```
SKILL.md                     trigger + workflow + schema
README.md                    this file
scripts/drawkit.py           portable validator / SVG renderer / editor / exporter
scripts/run_case.py          case.json/task.md -> artifacts + result.json
scripts/smoke_demo.py        offline synthetic demo runner
fixtures/demo_graph.json     safe synthetic demo spec (invented, not a study)
references/CHECKLIST.md      topic review checklist
```

## Dependencies and tool discovery

- Python 3.8+ (on Windows invoke `py -3`, because `python` may be Python 2).
- Core (validate, layout, SVG, selective edit, result.json): **standard library
  only** - no pip install required.
- Raster/PDF export: none is required to produce the editable SVG. At runtime
  the tool **discovers** any of: `cairosvg` (Python module), `rsvg-convert`,
  `inkscape`, ImageMagick `magick`, headless `chromium`/`google-chrome`, and
  local Chrome/Edge (Windows `chrome.exe` / `msedge.exe`).
  - Debian/Ubuntu: `apt-get install librsvg2-bin` (rsvg-convert) or
    `apt-get install inkscape`; or `pip install cairosvg`.
  - Verify: `py -3 -c "import drawkit,json;print(json.dumps(drawkit.discover_renderers()))"`
    from `scripts/`.
- Fonts: SVG text stays text and uses a fallback stack
  (`DejaVu Sans, Noto Sans, Noto Sans CJK SC, Arial`). Install `fonts-noto-cjk`
  if CJK labels must render in the bitmap preview. No font is embedded by this
  stdlib SVG path.

## Application

1. Read `/input/case.json` and `/input/task.md`; extract entities, relations and
   evidence anchors yourself (this is the scientific judgement step).
2. Write `/app/work/spec.json` in the schema in `SKILL.md`.
3. Run:
   ```bash
   py -3 scripts/run_case.py --input /input --output /app/output \
       --work /app/work --spec /app/work/spec.json
   ```
4. Inspect `/app/output/*.png` / `*.pdf` (same source as the SVG) and check the
   `result.json` status.

### Selective / source-preserving edit

```bash
py -3 scripts/drawkit.py inspect original.svg        # discover ids
# edits.json: [{"id":"text-N3","text":"new label"},
#              {"id":"node-N3","attrs":{"fill":"#fde68a"}}]
py -3 scripts/drawkit.py edit original.svg edits.json edited.svg
```
Feed the editor a unique XML `id` from `inspect`. The real SVG `id`/attributes
are distinct from metadata such as `data-id`/`data-fill`; the editor matches the
exact attribute name, never a `data-` lookalike. Both `"..."` and `'...'`
attribute quote styles are accepted. A duplicate id is refused and reported as
`partial` (`ambiguous duplicate id`) rather than changing an arbitrary object.
Only targeted ids change; all other elements, ids, classes and metadata are
byte-preserved.

When a fallback renderer (e.g. PyMuPDF) is used, some SVG marker/arrowhead
features can render differently: inspect each rendered arrow in the PNG/PDF
against the editable SVG before treating the preview as complete.

### SVG marker fidelity (externally supplied SVGs)

An externally supplied SVG that uses standard `marker-start` / `marker-mid` /
`marker-end` arrowheads (as attributes or in a `style`) is rendered through a
marker-capable renderer first, in the existing order: CairoSVG, then
`rsvg-convert`, then Inkscape. The original SVG is read only and never rewritten.

If none of those is available, the tool optionally renders the marker-bearing
SVG through a locally discovered Chrome/Edge to a **vector PDF**, then
rasterizes that PDF with PyMuPDF. The browser pass follows the offline probe
conventions: a CSP-wrapped `data:` SVG, an isolated temporary browser profile,
no shell, a finite timeout, and the browser sandbox left enabled. The page size
comes from the validated SVG `width`/`height` (default CSS px, falling back to a
positive `viewBox`); a PNG is emitted at `width * dpi / 96` pixels so real colors
and selectable text survive.

If no marker-capable renderer and no browser can run, the last-resort PyMuPDF
preview is **retained** but the export is reported `partial`. Explicit,
per-format marker-fidelity notes (`png` / `pdf`) are propagated through
`export_diagnostics` and `partial_notes` all the way to `result.json`. Non-marker
SVGs keep the previous renderer order and status behavior unchanged.

## Example (explicitly a SYNTHETIC demo)

```bash
py -3 scripts/drawkit.py selftest
py -3 scripts/smoke_demo.py --out ../smoke/relationship-demo
```

`fixtures/demo_graph.json` is an invented teaching example ("treatment X",
"mediator M", sources `S1`/`S2`). It is not a real study and must not be cited.

## result.json

`drawkit.build_result` copies **every key present in the case
`output_contract`** unchanged (then fills the artifact paths where the key name
matches), and always includes `case_id`, `status`, `sources`, `uncertainty`,
`change_record`, `validation`, `artifacts`, `partial_notes`. It does not invent
contract keys.

## Limitations

- Layout is a deterministic layered DAG heuristic, not a general graph-drawing
  solver; very dense cyclic graphs may need manual `pos` overrides.
- Text metrics are estimated (CJK-aware), so uncommon fonts can still shift;
  always inspect the rendered PNG/PDF.
- Crossings are not globally minimised.
- PDF export depends on a discovered renderer; if none exists the SVG is still
  valid and the run is reported `partial`.
- Fallback rendering of marker-bearing SVG may not preserve arrowheads. When
  only PyMuPDF is available, previews are kept but marked `partial` with
  per-format marker notes rather than being reported as a clean success.
- Does not read PDF content layers or OCR; use whatever text/source the case
  provides.

## Diagnostics

| Symptom | Check |
|---|---|
| `E_EDGE_FROM/TO` | edge endpoint id not in `nodes` |
| `E_EDGE_REL` | relation not in the allowed set |
| `W_LEGEND_MISSING` | add the relation to `legend` |
| `W_TEXT_OVERFLOW` / `W_OVERLAP` | raise `wrap`, `min_w`, or set `pos` |
| `status: partial`, no PNG | `discover_renderers()` empty; install one renderer |
| edit `missing` id | run `inspect` to see actual ids |

Set `PYTHONIOENCODING=utf-8` on Windows if console output garbles CJK.

## Post-render audit

`scripts/integrity.py` checks declared evidence anchors and compares the
resulting editable SVG with graph nodes, connector endpoints and relation
classes. A localized edit also reports unrelated SVG changes. Use the report
to review the actual source and rendered previews. A failed check retains the
draft SVG and identifies what remains unresolved.

## Connector clearance

The renderer tests each regular connector against intervening node bounds.
A blocked connector uses another attachment side and searches the available
orthogonal lanes around the bounds. The same relation ID, direction, style
and evidence are retained. Geometry from the editable SVG is checked again
after rendering. Inspect that the PNG and PDF show the same distinct links.

If the fixed layout yields no clear route, the checker reports
`E_SVG_BLOCKED_EDGE` with the connector and blocking node IDs. Keep the
eligible artifacts and mark the case as partial. When the task permits,
space the nodes further apart and rerun the case to clear the issue.
Node bounds are conservative for nonrectangular shapes. This is a
node-clearance check. Review relation-to-relation crossings and label
placement in the actual preview.
