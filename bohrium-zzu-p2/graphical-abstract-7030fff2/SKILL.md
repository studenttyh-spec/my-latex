---
name: graphical-abstract
description: Build or edit a source-grounded, single-page graphical abstract. Use when a task needs the research question, approach, key result and conclusion compressed into one coherent visual story with true entities, correct causal reading order, real data encoding and legend, a layered editable SVG with selectable text, checked PNG/PDF export, and a result.json mirroring the case output_contract. Also use for selective source-preserving edits of an existing graphical abstract SVG.
---

# Graphical abstract

Compress the real study into **Question -> Approach -> Key result -> Conclusion**
without inventing any value, entity or citation.

## When to use / when not to

Use for: journal/funder single-page graphical abstracts, visual summaries of a
study, and multi-panel one-page storyboards whose panels must be traceable and
editable.
Do not use for: statistics, experimental design, manuscript writing, or
decorative illustration.

## Runtime inputs

- `/input/case.json` - authoritative; read `case_id`, `output_contract`, sources.
- `/input/task.md` - the work order; read before drawing.
- Abstracts, result tables, figures, or an initial SVG the case points to. Read
  the actual file. Every number shown must exist in the source; if it is absent,
  omit it and record the gap under `uncertainty`.

## Workflow

1. **Pick the four beats** from the source: question, approach/method, key
   result(s), conclusion. Put anything that belongs only in the caption into
   `uncertainty`/notes instead of the canvas.
2. **Map real entities and values.** Every panel item gets an evidence anchor.
   Any quantitative label (e.g. removal %, fold-change, n) must be copied
   exactly, with its unit, or omitted. Never synthesise a result number.
3. **Choose visual channels deliberately**: position for reading order, fill
   colour for category/level, and put the mapping in `encodings` so the legend is
   checkable. Do not encode two different meanings with the same channel. Every
   declared colour `value` must be a real colour used on a drawn node or panel
   fill or outline (an outline counts, not node fills only); generic arrow
   strokes, the canvas background and legend samples do not count, and
   decoration colours need not be declared.
4. **Write** `/app/work/spec.json`, one `group` per panel. For a new abstract,
   bind the four visible story nodes using `story`. Use the requested reading
   direction and use the result panel as the focus. Where a visible number or
   unit comes from an input CSV, add a `value_checks` row pointing to its real
   data row and editable text. The case runner compares both values. For
   sources without this structure, retain the actual page, table or panel
   locator and check the text against the source before finishing.
5. **Validate** and fix:
   `python3 scripts/drawkit.py validate /app/work/spec.json`.
   Static `validate` checks the modeled visual marks: a declared colour that
   appears on no node or panel fill or outline is an error, as is one normalised
   colour mapped to two different meanings. The runtime render then checks the
   actual rendered SVG. It checks declared story order and whether connector
   geometry reaches its endpoint nodes and stays clear of intervening nodes.
   Generic arrow strokes and legend samples do not count as
   node/panel colour. When `citations` is present, ID-shaped evidence on
   nodes/edges (e.g. `S1`) must resolve to a declared citation with nonempty
   `text`; free-text anchors such as `"fixtures/source.md, Study design"` are
   kept as prose. Citation-free specs are valid where source evidence is
   optional, but explicit invalid IDs are still rejected. Set `require_evidence`
   for the scientific relations that require an anchor. Review the source for
   factual support.
6. **Render/export/result:**
   `python3 scripts/run_case.py --input /input --output /app/output --work /app/work --spec /app/work/spec.json`
7. **Inspect the real PNG/PDF** at print scale: reading order is unambiguous, the
   focus panel stands out, all numbers/units match the source, legend matches the
   encoding, no clipped text, colour still readable in greyscale. Long panel
   headings wrap to the measured panel width (the top band grows for extra lines)
   and a long edge label is wrapped into the tight horizontal corridor between
   its nodes; if it still cannot fit, the run is `partial` with an actionable note.
8. **Selective edit** to preserve an original layout: `inspect` -> edits JSON ->
   `edit`. Each generated edge keeps its editable path id `edge-X` inside a
   code-owned `edgegroup-X` parent, so removing `edge-X` also drops that edge's
   own terminal, backing rect, label and stale metadata record without touching
   sibling edges or nearby source text. For an external/legacy SVG that lacks
   that parent the tool removes only the named element and reports the ownership
   ambiguity instead of claiming a component removal.

## Spec schema

```json
{
  "title": "...", "subtitle": "scope / condition / demo marker",
  "kind": "graphical_abstract", "require_evidence": true,
  "nodes": [{"id": "R", "label": "Key result:\n85% removal\n(unit/condition)", "type": "question|method|result|conclusion|entity", "evidence": "S2", "fill": "#93c5fd"}],
  "edges": [{"id": "E2", "from": "M", "to": "R", "rel": "sequence|causal|association|activation|inhibition", "label": "yields", "evidence": "S2"}],
  "groups": [{"id": "P3", "label": "3  Key result", "nodes": ["R"]}],
  "legend": [{"rel": "causal", "text": "approach -> result"}],
  "encodings": [{"value": "#93c5fd", "label": "what the colour means in the data"}],
  "citations": [{"id": "S1", "text": "real source location"}]
}
```

## Check story placement and CSV-derived values

Set `story` to the IDs of four distinct editable nodes. The runner checks
their actual positions in the generated SVG for the declared direction.
Example with invented material-measurement inputs.

```json
{
  "story": {
    "question": "Q", "method": "M", "result": "R", "conclusion": "C",
    "direction": "left-to-right"
  },
  "value_checks": [
    {
      "element_id": "text-R",
      "token": "49 micrometres",
      "file": "measurements.csv",
      "key_column": "condition", "key": "Room",
      "value_column": "thickness", "unit_column": "unit"
    }
  ]
}
```

For a vertical abstract, use `"top-to-bottom"`. When the case requires an
explicit four-panel sequence, set `"require_links": true` in `story` and
cite the forward connectors between consecutive panels. Here the source contains
`condition,thickness,unit` with data row `Room,49,micrometres`. Use the
actual displayed token, source columns, and unique source key. The file is
relative to the input directory. `text-R` refers to the editable node
label generated for node R. For a selective edit, pass the value checks in
`--spec` to check the resulting editable file against the CSV. Use the
case's original export filenames and record any remaining uncertainty.

## Honest status

`ok` only with zero validation errors and requested previews. Missing value,
ambiguous result, encoding/legend mismatch, missing renderer or an unapplied edit
=> `partial` with an explicit note. An edge label too wide for its tight
horizontal corridor, or a removal whose component ownership cannot be verified
(external/legacy SVG), is reported as `partial` rather than silently accepted. A
blocked connector, reversed story order or mismatched checked value yields
`partial` with the affected element. Move nodes or correct labels using the
source and re-run. A complete technical check still requires the source and
preview inspection described above.

## Quality bar

`references/CHECKLIST.md`: four beats present, entities/values traceable,
encoding matches legend, reading order clear, real `<text>` SVG, inspected
preview, honest `result.json`.

Always inspect the rendered file: a PNG/PDF from a fallback renderer can omit
unsupported visual details even when the source parses. Compare each drawn
arrow and symbol against the editable SVG, and check text clipping and font
substitution. Repair or mark partial if the inspected preview is incomplete.
Treat contract descriptions as schema instructions. Fill the actual values
from this case, and leave unknown values explicitly unresolved.
