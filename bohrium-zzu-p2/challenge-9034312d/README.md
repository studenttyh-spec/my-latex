# apparatus-technical-route

**Version:** 1.2.0 · **Topic:** source-grounded experimental apparatus and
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

## Optional ports and steps (v1.2, backward compatible)

The source may explicitly name interfaces and step numbers. When it does, add
**optional** structured fields; when it does not, leave them out and nothing
changes.

```jsonc
"nodes": [{
  "id": "REACTOR",
  "step": 3,                                  // optional integer
  "ports": [                                  // optional list
    {"id": "FEED_IN", "direction": "in"},
    {"id": "PROD_OUT", "direction": "out"},
    {"id": "SAMPLE",  "direction": "both"}
  ]
}],
"edges": [{
  "id": "E3", "from": "REACTOR", "to": "SEP",
  "from_port": "PROD_OUT", "to_port": "FEED_IN"   // optional
}]
```

Rules enforced only when the fields are present:

- `from_port`/`to_port` must exist on the endpoint node (`E_FROM_PORT`,
  `E_TO_PORT`) and the direction must permit flow - out/both -> in/both
  (`E_PORT_FLOW`).
- For `rel: "sequence"` only, if both endpoints carry an integer `step`, the
  edge must run ascending (`E_SEQ_DIRECTION`); equal steps are a warning.
  `flow`/`transport` and `feedback`/recycles are never step-ordered.
- Invalid field shapes (`E_PORTS_TYPE`, `E_PORT_ID`, `E_DUP_PORT`,
  `E_PORT_DIR`, `E_NODE_STEP`) are reported with the node/edge `ref`.

### Parallel edges with declared ports

Two edges between the same ordered node pair are treated as **parallel only
when each explicitly declares a distinct `from_port`/`to_port` pair**. Those
edges get deterministic, separate routed endpoints and label positions so they
no longer draw the same `d` path or overlap, and the duplicate-edge identity
includes the exact port ids so they are not reported as `W_DUP_TRIPLE`
(malformed or unhashable port values are guarded and cannot crash validation).
Specs that declare no such parallel ports keep their original geometry
byte-for-byte.

**Reciprocal declared-port edges.** Two edges that run in opposite directions
between the same node pair (a forward route and its `feedback`/return) are given
deterministic perpendicular offsets when each direction binds named ports, so
they no longer retrace the same path and label box. Opposite directions are
separated by node id order. Single edges, edges without declared ports, and
same-direction parallel bundles keep their original geometry.

Failures make the run `partial` but **do not discard the diagram**: the editable
SVG and any PNG/PDF are still written, and the issues are listed in
`validation.issues` plus a `port_audit` of every resolved endpoint
(`from_port`, `to_port`, resolved direction, `flow_ok`, `step_order`).

`validate` prints the audit. `run_case.py` also writes it to the contract's
declared `validation_report` path (default `<output>/validation_report.json`)
and records the path under `artifacts.validation_report`. These are helper
evidence, **not** invented `output_contract` keys. When ports/steps are used the
SVG `<metadata>` records them too; a spec that uses neither renders
byte-identically to v1.1.

## Declared output paths

When `output_contract` gives a literal relative name for a recognized role
(`editable_source`, `export_svg`, `export_png`, `export_pdf`,
`validation_report`, plus the documented aliases), `run_case.py` honors that
name exactly, including safe nested subdirectories under `--output`. The
editable SVG and the export SVG are written to their own declared files; PNG
and PDF are rendered from the export SVG. Absolute paths, `..` traversal,
symlink escapes, unsafe names and role-name collisions are rejected (the
documented default is used instead) and the run is reported `partial`.
Free-text contract descriptions are not treated as file names. Missing or
unrecognized declared artifacts are likewise reported honestly as `partial`.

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
records `status`, `sources`, `uncertainty`, `change_record`, `validation`
(including `port_audit`), `artifacts`, `partial_notes`. No contract key is
fabricated. All generated values are assembled first, so a contract that
explicitly lists `case_id`/`status`/`summary`/`validation`/`change_record` is
served the real value (never the contract's description text); `partial` is
reserved for declared fields that genuinely have no value.

## Local tests

Run `python3 scripts/drawkit.py selftest` and `python3 scripts/smoke_demo.py` from this package.

## Limitations

- Layered DAG layout, not a piping/engineering CAD solver; port-level geometry is
  represented by ordered anchors, not true port coordinates. Optional ports are
  validated and recorded as evidence, not drawn as separate port glyphs.
- Crossings are not globally minimised; dense recycle networks may need `pos`.
- Text width is estimated; inspect the rendered preview.
- PDF/PNG depends on a discovered renderer; otherwise run is `partial`.
- No OCR/PDF-layer parsing: use the text/tables the case supplies.

## Diagnostics

| Symptom | Check |
|---|---|
| arrow points backwards | swap `from`/`to`; feedback only for recycles |
| step numbers wrong | labels are free text; re-check against `task.md` |
| `E_SEQ_DIRECTION` | sequence edge must run ascending `step` |
| `E_FROM_PORT` / `E_TO_PORT` | port id not declared on that node's `ports` |
| `E_PORT_FLOW` | in-only port used as source, or out-only as target |
| branch looks merged | ensure distinct edges share the correct source id |
| `status: partial` no preview | install a renderer; see `exports.notes` |
| label clipped | raise node `wrap`/`min_w` or set `pos` |
| edit id missing | `drawkit.py inspect <svg>` |
