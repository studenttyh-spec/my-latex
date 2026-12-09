---
name: apparatus-technical-route
description: Build or edit source-grounded experimental apparatus and technical-route diagrams. Use when a task asks for unit/port structure, numbered step order, branch/recycle material or energy flow, or phased research routes, and requires an editable layered SVG (real text) plus checked PNG/PDF export, traceable units/streams, a legend and citations. Also use for source-preserving edits of an existing apparatus SVG.
---

# Apparatus and technical route

Turn the actual apparatus list / protocol / method paragraph into a **traceable
flow diagram**: units, ports and order first, decoration last.

## When to use / when not to

Use for: apparatus schematics from component lists or assembly notes, numbered
protocol/process flowcharts, material/energy flow with branches and recycles,
and phased technical routes (goal -> method -> output -> milestone).
Do not use for: judging whether the experiment is scientifically sound, data
fitting/statistics, or journal page layout.

## Runtime inputs

- `/input/case.json` - authoritative; read `case_id`, `output_contract`, source
  pointers and any embedded component/protocol data.
- `/input/task.md` - the work order; read it before drawing.
- Component lists, method paragraphs, tables, PDFs, or an initial SVG that the
  case points to. Read the real file; never fill in a connection that is absent.
- If an initial apparatus SVG must be preserved, use the selective-edit path
  (`--source-svg` + `--edits`) instead of redrawing.

## Workflow

1. **Inventory units and streams.** List every real unit, its ports where
   stated, and every stated stream/order. Record a source anchor per unit and
   per connection. Do not "complete" a plausible pipe that the source omits;
   log it as `uncertainty`.
2. **Number the order** exactly as the source (do not reorder silently). Put the
   number in the node label (`1.` ...) so it can be cross-checked.
3. **Encode flow types** with `flow` (material/energy), `sequence` (order only),
   `feedback` (recycle/control, drawn dashed reverse), `transport` (transfer).
   Branch and merge by giving one source two (or two sources one) targets.
4. **Write** `/app/work/spec.json` (schema below).
5. **Validate**, fix errors/warnings:
   `python3 scripts/drawkit.py validate /app/work/spec.json`
6. **Render/export/result:**
   `python3 scripts/run_case.py --input /input --output /app/output --work /app/work --spec /app/work/spec.json`
7. **Inspect the real PNG/PDF.** Check arrow direction, branch points, recycle
   arrow, unit names/quantities, and that every numbered step matches the text.
   Use literal quantities/units from the source or omit them; never invent them.
8. **Selective edit** when preserving an original: `inspect` -> edit JSON ->
   `python3 scripts/drawkit.py edit src.svg edits.json out.svg`.

## Spec schema (same portable format as the helper)

```json
{
  "title": "...", "kind": "apparatus_and_technical_route",
  "require_evidence": true,
  "nodes": [{"id": "REACTOR", "label": "3. Reactor unit\n(setpoint T, P)", "type": "apparatus|source|sink|step|data|waste|process|unit|milestone", "evidence": "S1"}],
  "edges": [{"id": "E3", "from": "REACTOR", "to": "SEP", "rel": "flow|sequence|transport|feedback", "label": "product stream", "evidence": "S2"}],
  "groups": [{"id": "P2", "label": "Phase 2 - reaction & separation", "nodes": ["REACTOR", "SEP"]}],
  "legend": [{"rel": "flow", "text": "material / energy flow"}],
  "citations": [{"id": "S1", "text": "real source location"}]
}
```

Phase groups are optional. A group box encloses only its listed nodes; put a
side-branch node (e.g. waste) in the correct group or leave it ungrouped so it is
not visually implied to belong to a phase.

## Honest status

`ok` only when validation has no errors and requested previews exist. Missing
component data, ambiguous ports, conflicting step order, missing renderer or an
unapplied edit => `partial` + explicit note. Never invent a unit, pipe, setpoint,
concentration or time.

## Quality bar

`references/CHECKLIST.md`: unit names/quantities trace to source; step numbers
match the text; arrow directions and branch/merge/recycle are correct; legend
covers every relation; SVG text is real text; preview inspected.

Always inspect the rendered file: a PNG/PDF from a fallback renderer can omit
unsupported visual details even when the source parses. Compare each drawn
arrow and symbol against the editable SVG, and check text clipping and font
substitution. Repair or mark partial if the inspected preview is incomplete.
Treat contract descriptions as schema instructions. Fill the actual values
from this case, and leave unknown values explicitly unresolved.
