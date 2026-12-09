---
name: editable-relationship-schematic
description: Generate or edit source-grounded scientific relationship schematics that stay editable. Use when a task asks for an entity-relationship, concept or evidence schematic where typed relations (activation, inhibition, sequence, causal, association, feedback, containment) must trace to source material, labels must not clip, and the deliverable must include a layered SVG with real text plus checked PNG/PDF exports. Also use for selective source-preserving edits of an existing SVG.
---

# Editable relationship schematic

Build a **reviewable relationship/evidence diagram** from the actual case
material, not from a template: entities, typed directed relations, evidence
anchors, legend, citations, editable layered SVG, and honest export results.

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

## Workflow (do this, in order)

1. **Inspect.** `python3 scripts/run_case.py` never invents a graph. First read
   the case, list real entities and relations, and record a citation anchor for
   each node and edge (page/section/figure/table). If direction or type is
   ambiguous, record it under `uncertainty` rather than guessing.
2. **Write a graph spec** (JSON, schema below) into `/app/work/spec.json`.
3. **Validate before drawing:** `python3 scripts/drawkit.py validate /app/work/spec.json`.
   Fix every `error`; justify or fix `warning`s (overlap, missing legend,
   missing evidence, unknown citation id).
4. **Render + export + result:**
   `python3 scripts/run_case.py --input /input --output /app/output --work /app/work --spec /app/work/spec.json`
   This writes the editable SVG, attempts PNG/PDF through any discovered
   renderer, and writes `result.json` preserving all `output_contract` keys and
   `case_id`.
5. **Inspect the real preview.** Open the produced PNG/PDF (same source as the
   SVG). Confirm: text is selectable (SVG `<text>`), no clipped labels, arrow
   heads sit on node boundaries, legend types match the drawn edges.
6. **Selective edit (if required):** inspect ids with
   `python3 scripts/drawkit.py inspect /app/output/diagram.svg`, then apply a JSON
   edit list with `python3 scripts/drawkit.py edit <src.svg> edits.json <out.svg>`.
   Only targeted ids change; other elements, ids and metadata are preserved.

## Graph spec schema

```json
{
  "title": "...", "subtitle": "...", "kind": "relationship_schematic",
  "require_evidence": true,
  "nodes": [{"id": "N1", "label": "Entity", "type": "entity|claim|method|result|conclusion|question|source|sink|process|step", "evidence": "S1", "shape": "rounded|rect|ellipse|diamond", "pos": [x, y, w, h]}],
  "edges": [{"id": "E1", "from": "N1", "to": "N2", "rel": "activation|inhibition|sequence|transport|flow|modification|binding|causal|promotion|association|feedback|containment", "label": "promotes", "evidence": "S1"}],
  "groups": [{"id": "G1", "label": "Framing", "nodes": ["N1", "N2"]}],
  "legend": [{"rel": "causal", "text": "causal claim"}],
  "encodings": [{"value": "#93c5fd", "label": "low"}],
  "citations": [{"id": "S1", "text": "real source location"}],
  "sources": ["..."]
}
```

`pos` is optional; omit it to get deterministic layered layout. `containment`
edges are represented by groups and are not drawn by default.

## Commands

```bash
python3 scripts/drawkit.py selftest                 # offline end-to-end check
python3 scripts/drawkit.py validate spec.json
python3 scripts/drawkit.py render spec.json --svg out.svg --png out.png --pdf out.pdf --case /input/case.json --result /app/output/result.json
python3 scripts/drawkit.py inspect out.svg
python3 scripts/drawkit.py edit src.svg edits.json out.svg
python3 scripts/smoke_demo.py --out ../smoke/<topic>-demo
```

## Honest status rules

- `status: ok` only if validation has no errors and requested previews exist.
- Missing renderer, missing source, ambiguous relation, or unapplied edit =>
  `status: partial` with an explicit `partial_notes` / `uncertainty` entry.
- Never fabricate a citation, metric, gene, concentration, time point or unit.
- Never claim a preview exists if no renderer was discovered.

## Quality checklist

See `references/CHECKLIST.md`. Minimum bar: every node/edge has a source anchor;
arrow direction and type are correct; legend covers every drawn relation; all
label text is real `<text>`; no clipped label; preview inspected.

Always inspect the rendered file: a PNG/PDF from a fallback renderer can omit
unsupported visual details even when the source parses. Compare each drawn
arrow and symbol against the editable SVG, and check text clipping and font
substitution. Repair or mark partial if the inspected preview is incomplete.
Treat contract descriptions as schema instructions. Fill the actual values
from this case, and leave unknown values explicitly unresolved.
