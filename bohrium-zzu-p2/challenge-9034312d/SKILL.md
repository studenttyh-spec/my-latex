---
name: apparatus-technical-route
description: Build or edit source-grounded experimental apparatus and technical-route diagrams. Use when a task asks for unit/port structure, numbered step order, branch/recycle material or energy flow, or phased research routes, and requires an editable layered SVG (real text) plus checked PNG/PDF export, traceable units/streams, a legend and citations. Also use for source-preserving edits of an existing apparatus SVG. When the source states interfaces or step numbers, optional structured ports and from_port/to_port endpoints are validated. Do not use for judging scientific soundness or journal layout.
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
   per connection. If the source names interfaces or step numbers, add the
   optional `ports`/`step` fields and matching `from_port`/`to_port`; otherwise
   leave them out. Do not "complete" a plausible pipe that the source omits;
   log it as `uncertainty`.
2. **Number the order** exactly as the source (do not reorder silently). Put the
   number in the node label (`1.` ...) so it can be cross-checked, and mirror the
   numeric order in the optional integer `step`. `rel: "sequence"` must run in
   ascending `step` order.
3. **Encode flow types** with `flow` (material/energy), `sequence` (order only),
   `feedback` (recycle/control, drawn dashed reverse), `transport` (transfer).
   Branch and merge by giving one source two (or two sources one) targets.
4. **Write** `/app/work/spec.json` (schema below).
5. **Validate**, fix errors/warnings:
   `python3 scripts/drawkit.py validate /app/work/spec.json`
   Read `port_audit` when ports/steps are used: confirm every referenced port
   resolved, `flow_ok` is true, and sequence `step_order` is ascending.
6. **Render/export/result:**
   `python3 scripts/run_case.py --input /input --output /app/output --work /app/work --spec /app/work/spec.json`
   Recognized `output_contract` roles use their literal relative names (safe
   nested subpaths under `--output` allowed): the editable SVG and export SVG
   are distinct files, and PNG/PDF/report are written where declared. Unsafe,
   escaping or colliding names are rejected and reported `partial`; descriptive
   values are never treated as file names.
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
  "nodes": [{"id": "REACTOR", "label": "3. Reactor unit\n(setpoint T, P)", "type": "apparatus|source|sink|step|data|waste|process|unit|milestone", "step": 3, "ports": [{"id": "FEED_IN", "direction": "in"}, {"id": "PROD_OUT", "direction": "out"}], "evidence": "S1"}],
  "edges": [{"id": "E3", "from": "REACTOR", "to": "SEP", "from_port": "PROD_OUT", "to_port": "FEED_IN", "rel": "flow|sequence|transport|feedback", "label": "product stream", "evidence": "S2"}],
  "groups": [{"id": "P2", "label": "Phase 2 - reaction & separation", "nodes": ["REACTOR", "SEP"]}],
  "legend": [{"rel": "flow", "text": "material / energy flow"}],
  "citations": [{"id": "S1", "text": "real source location"}]
}
```

Phase groups are optional. A group box encloses only its listed nodes; put a
side-branch node (e.g. waste) in the correct group or leave it ungrouped so it is
not visually implied to belong to a phase.

## Optional structured ports and steps (v1.2, backward compatible)

These fields are **optional** and only matter when the source explicitly states
them. A spec without them behaves exactly as before.

- `node.ports`: list of `{"id": "<string>", "direction": "in" | "out" | "both"}`.
  Use only ids/directions the source gives; never invent an interface.
- `edge.from_port` / `edge.to_port`: the port id on the `from` / `to` node that
  the stream actually uses.
- `node.step`: an integer step number, copied from the source.

Enforced when present (each failure is an actionable issue, and the run stays
`partial` while still producing the editable SVG/PNG/PDF):

- a referenced `from_port`/`to_port` must exist on its endpoint node
  (`E_FROM_PORT` / `E_TO_PORT`);
- the endpoint direction must allow flow: leaving an `out`/`both` port into an
  `in`/`both` port (`E_PORT_FLOW`);
- for `rel: "sequence"` only, when both endpoints carry an integer `step`, the
  direction must follow ascending step order (`E_SEQ_DIRECTION`; equal steps warn).
  Other relations, including `feedback`/recycles, are **not** step-ordered.

Two reciprocal edges between the same nodes (e.g. a forward route and a
`feedback` return) that both bind named ports are offset deterministically onto
opposite sides, so they do not retrace one path or overlap labels. Single or
port-less edges keep their normal geometry.

`validate` returns a `port_audit` object in its report (also written by
`run_case.py` to the declared `validation_report` path, default
`validation_report.json`): every edge endpoint with
`from_port`/`to_port`, the resolved direction, `*_resolved`, `flow_ok` and
`step_order`. This is evidence only; it is not an `output_contract` key.
When ports/steps are used, the SVG `<metadata>` also records them; a spec with
neither renders byte-identically to the first release.


## Honest status

`ok` only when validation has no errors and requested previews exist. Missing
component data, ambiguous ports, conflicting step order, missing renderer or an
unapplied edit => `partial` + explicit note. A bad port reference or a
sequence edge that runs against `step` order is an error but does not discard
the diagram: the SVG/PNG/PDF are still written and the failure is listed in
`validation.issues` and `port_audit`. Never invent a unit, pipe, port, setpoint,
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
