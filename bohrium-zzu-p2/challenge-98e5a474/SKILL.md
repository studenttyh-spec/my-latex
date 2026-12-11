---
name: editable-relationship-schematic
description: Generate or edit source-grounded scientific relationship schematics that stay editable. Use when a task asks for an entity-relationship, concept or evidence schematic where typed relations (activation, inhibition, sequence, causal, association, feedback, containment) must trace to source material, labels must not clip, and the deliverable must include a layered SVG with real text plus checked PNG/PDF exports. Also use for selective source-preserving edits of an existing SVG.
---

# Editable relationship schematic (v2)

Build a **reviewable relationship/evidence diagram** from the actual case
material, not from a template: entities, typed directed relations, evidence
anchors, legend, citations, editable layered SVG, and honest export results.

v2 keeps v1's generated SVG/PNG/PDF and selective-edit path unchanged, and adds
one separate integrity gate (`scripts/integrity.py`) so that a bare
`validate ok` can no longer hide a broken evidence chain.

## When to use / when not to

Use for: entity-relationship schematics, conceptual mechanism chains, evidence
maps, upstream/downstream concept diagrams, and selective edits of an existing
SVG where unrelated objects must be preserved.

Do not use for: statistical plotting or numerical analysis, decorative
illustration, poster layout, or inventing biology/data absent from the source.

## Inputs at runtime

- `/input/case.json` - authoritative. Read `case_id`, `output_contract`, source
  pointers and any embedded material. **Do not assume** filenames or schema.
- `/input/task.md` - the work order; read it before drawing.
- Any source files the case points to (text, tables, SVG, PDF). Read the actual
  file; never trust a label alone.
- If the case supplies an initial SVG and asks to keep it editable, prefer the
  selective-edit path (`--source-svg` + `--edits`) over regenerating.
- Optional `case.expected_edges` (list of `{from,to,rel}`) lets the comparison
  distinguish a **reversed** edge from a merely misrouted one.

Set `SKILL_DIR` to the directory containing this file, normally `/skills/weekly-skill`.

## Workflow (do this, in order)

1. **Inspect.** `python3 "$SKILL_DIR/scripts/run_case.py"` never invents a graph. First read
   the case, list real entities and relations, and record a citation anchor for
   each node and edge (page/section/figure/table). If direction or type is
   ambiguous, record it under `uncertainty` (or set `"unknown": true` on that
   node/edge) rather than guessing.
2. **Write a graph spec** (JSON, schema below) into `/app/work/spec.json`.
3. **Validate before drawing:** `python3 "$SKILL_DIR/scripts/drawkit.py" validate /app/work/spec.json`.
   Fix every `error`; treat `warning`s as review items.
4. **Check integrity before/with drawing:**
   `python3 "$SKILL_DIR/scripts/integrity.py" check /app/work/spec.json`.
   This is the gate that v1 lacked. It reports an **error** when an id-shaped
   anchor such as `ZZ999` is absent from the declared `citations`, when a node
   or edge has no evidence while `require_evidence` is true, when a citation is
   only a quoted ID with empty text, or when ids/endpoints/direction are
   inconsistent. When **no** citation table is declared it does not guess: it
   emits `unreadable_machine_evidence` uncertainty instead of blocking a
   drawable result.
5. **Render + export + result:**
   `python3 "$SKILL_DIR/scripts/run_case.py" --input /input --output /app/output --work /app/work --spec /app/work/spec.json`
   This writes the editable SVG, attempts PNG/PDF through any discovered
   renderer, runs the graph-vs-SVG comparison, and writes `result.json`
   preserving all `output_contract` keys and `case_id` plus an `integrity` block.
6. **Compare the real preview.** Open the produced PNG/PDF (same source as the
   SVG). Confirm: text is selectable (SVG `<text>`), no clipped labels, arrow
   heads sit on node boundaries, legend types match the drawn edges. The
   integrity block already flags any declared node/edge that was dropped,
   reversed or misrouted, and any drawn relation missing from the legend.
7. **Selective edit (if required):** inspect ids with
   `python3 "$SKILL_DIR/scripts/drawkit.py" inspect /app/output/diagram.svg`, then apply a JSON
   edit list with `python3 "$SKILL_DIR/scripts/drawkit.py" edit <src.svg> edits.json <out.svg>`.
   Feed the editor a **unique XML `id`** reported by `inspect`. The actual SVG
   `id`/attributes are distinct from metadata such as `data-id` or `data-fill`:
   the editor matches the exact attribute name, never a `data-` lookalike. Both
   `"..."` and `'...'` attribute quote styles are accepted. If an id occurs more
   than once, the edit is refused and reported as `partial` with reason
   `ambiguous duplicate id` instead of silently changing an arbitrary element.
   Only targeted ids change. `run_case.py` verifies this with
   `integrity.check_edit_preservation`: every unrelated id must keep a
   byte-identical subtree, otherwise the result is marked partial and the exact
   broken ids are listed.

## Graph spec schema

```json
{
  "title": "...", "subtitle": "...", "kind": "relationship_schematic",
  "require_evidence": true,
  "nodes": [{"id": "N1", "label": "Entity", "type": "entity|claim|method|result|conclusion|question|source|sink|process|step", "evidence": "S1", "shape": "rounded|rect|ellipse|diamond", "pos": [x, y, w, h], "unknown": false}],
  "edges": [{"id": "E1", "from": "N1", "to": "N2", "rel": "activation|inhibition|sequence|transport|flow|modification|binding|causal|promotion|association|feedback|containment", "label": "promotes", "evidence": "S1", "unknown": false}],
  "groups": [{"id": "G1", "label": "Framing", "nodes": ["N1", "N2"]}],
  "legend": [{"rel": "causal", "text": "causal claim"}],
  "encodings": [{"value": "#93c5fd", "label": "low"}],
  "citations": [{"id": "S1", "text": "real source location"}],
  "sources": ["..."],
  "unknowns": ["N7"],
  "expected_edges": [{"from": "N1", "to": "N2", "rel": "activation"}]
}
```

`pos` is optional; omit it to get deterministic layered layout. `containment`
edges are represented by groups and are not drawn by default. A node/edge may
declare `"unknown": true` (or set `"evidence_status": "unknown"`, or list its id
in `unknowns`) to represent an editorial unknown explicitly instead of leaving a
silent gap.

## Commands

```bash
python3 "$SKILL_DIR/scripts/drawkit.py" selftest                 # offline render/edit check
python3 "$SKILL_DIR/scripts/drawkit.py" validate spec.json
python3 "$SKILL_DIR/scripts/integrity.py" check spec.json        # anchors, ids, semantics
python3 "$SKILL_DIR/scripts/integrity.py" compare spec.json out.svg --expected expected.json
python3 "$SKILL_DIR/scripts/integrity.py" preserve before.svg after.svg --changed ids.json
python3 "$SKILL_DIR/scripts/integrity.py" selftest               # reproduces the v1 failure
python3 "$SKILL_DIR/scripts/drawkit.py" render spec.json --svg out.svg --png out.png --pdf out.pdf --case /input/case.json --result /app/output/result.json
python3 "$SKILL_DIR/scripts/drawkit.py" inspect out.svg
python3 "$SKILL_DIR/scripts/drawkit.py" edit src.svg edits.json out.svg
python3 "$SKILL_DIR/scripts/smoke_demo.py" --out ../smoke/<topic>-demo
```

## Honest status rules

- `status: ok` only if validation has no errors, `integrity.ok` is true, and
  requested previews exist.
- Missing renderer, missing source, ambiguous relation, unapplied edit, or an
  integrity error (dropped / reversed / misrouted edge, unknown citation,
  missing evidence under `require_evidence`, non-unique id, broken edit) =>
  `status: partial` with the exact unmet check listed in `partial_notes` and the
  full `integrity` block.
- `unreadable_machine_evidence` (no citation table declared) is uncertainty,
  not an error, and must not block a drawable result.
- Never fabricate a citation, metric, gene, concentration, time point or unit.
- Never claim a preview exists if no renderer was discovered.

## Quality checklist

See `references/CHECKLIST.md`. Minimum bar: every node/edge has a source anchor;
arrow direction and type are correct; legend covers every drawn relation; all
label text is real `<text>`; no clipped label; preview inspected; and the
declared graph matches the produced SVG (nothing dropped, reversed or misrouted).

Always inspect the rendered file: a PNG/PDF from a fallback renderer can omit
unsupported visual details even when the source parses. When a fallback renderer
(e.g. PyMuPDF) is used, some SVG marker/arrowhead features render differently;
inspect each rendered arrow and symbol against the editable SVG, and check text
clipping and font substitution. Repair or mark partial if the inspected preview
is incomplete.
Treat contract descriptions as schema instructions. Fill the actual values
from this case, and leave unknown values explicitly unresolved.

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
