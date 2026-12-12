---
name: biological-mechanism-pathway
description: Build or edit source-grounded, non-sensitive biological mechanism and pathway diagrams. Use when a task needs entity types (gene, protein, complex, compartment), typed interactions (activation, inhibition, binding, modification, transport, causal), correct upstream/downstream direction and compartment placement, plus a layered editable SVG with legend, citations and checked PNG/PDF. Also use for source-preserving edits of an existing pathway SVG. Not for pathogens, toxins, hazardous procedures or operational risk.
---

# Biological mechanism / pathway (non-sensitive)

Express a mechanism as a **checkable statement**: entities, interaction types,
direction, compartment, evidence, legend, editable source, export.

## Safety scope (hard boundary)

Only standard, established, non-pathogen examples (e.g. generic signalling,
textbook metabolism, organelle/transport concepts). Do **not** produce pathogen
engineering, virulence/toxin mechanisms, gain-of-function, synthesis routes, or
any operationally risky protocol. If the case asks for such content, decline
that part and report `partial` with the reason.

## When to use / when not to

Use for: mechanism/pathway concept diagrams from text, entity-interaction maps,
multi-compartment signalling schematics, and selective edits of an existing
pathway SVG.
Do not use for: statistical/expression analysis, experimental design, or paper
writing.

## Runtime inputs

- `/input/case.json` - authoritative; read `case_id`, `output_contract`, sources.
- `/input/task.md` - the work order; read before drawing.
- Pathway text, tables, figures, or an initial SVG the case points to. Read the
  actual file. Never add a gene/protein/edge absent from the source.

## Workflow

1. **Extract entities**: distinguish gene vs protein vs complex vs cell type vs
   compartment; record species/prefix and evidence. Keep names exactly as the
   source uses them.
2. **Type every interaction** from the wording: promote/activate -> `activation`;
   inhibit/block -> `inhibition`; bind -> `binding`; phosphorylate/ubiquitinate
   -> `modification`; move -> `transport`; "leads to" evidence -> `causal`.
   Direction is upstream -> downstream; feedback uses `feedback`.
3. **Place compartments**: use `groups` with an explicit `rect` band for
   extracellular / membrane / cytoplasm / nucleus, and put each node in the
   correct band. A receptor must not sit inside the cytoplasm band.
4. **Write** `/app/work/spec.json`.
5. **Validate** and fix warnings/errors:
   `python3 scripts/drawkit.py validate /app/work/spec.json`
6. **Render/export/result:**
   `python3 scripts/run_case.py --input /input --output /app/output --work /app/work --spec /app/work/spec.json`
7. **Inspect the real PNG/PDF**: interaction glyphs match types, no reversed
   arrow, compartments correct, legend matches, no clipped label.
8. **Selective edit** if a source SVG must be preserved (`inspect` -> edits JSON
   -> `edit`). Ids match the exact `id` attribute only (`data-id="x"` is not
   `id="x"`); `attrs` changes the exact attribute only (`fill`, not `data-fill`).
   A duplicated id is ambiguous and is reported unapplied (`partial`) with the
   target unchanged; the edit report lists applied/missing per edit.

## Spec schema (portable helper format)

```json
{
  "title": "...", "kind": "biological_mechanism_pathway",
  "require_evidence": true,
  "nodes": [{"id": "RTK", "label": "Receptor tyrosine kinase", "type": "protein|gene|complex|compartment|result", "evidence": "S1", "pos": [220, 200, 230, 46]}],
  "edges": [{"id": "E2", "from": "RTK", "to": "CASCADE", "rel": "activation|inhibition|binding|modification|transport|causal|feedback", "label": "activates", "evidence": "S1"}],
  "groups": [{"id": "MEM", "label": "Plasma membrane", "nodes": ["RTK"], "rect": [150, 175, 860, 80]}],
  "legend": [{"rel": "inhibition", "text": "inhibition"}],
  "citations": [{"id": "S1", "text": "real source location"}]
}
```

`pos` (x,y,w,h) enables compartment-band placement; omit it for auto layered
layout. `groups[].rect` (x,y,w,h) draws an explicit compartment band.

## Honest status

`ok` only with zero validation errors and requested previews. Ambiguous entity
identity (same gene/protein name), missing direction, conflicting data, missing
renderer, or an unapplied edit => `partial` + explicit note; never guess a
direction or fabricate a fold-change/citation.

## Quality bar

`references/CHECKLIST.md`: entity disambiguation, typed interactions, correct
compartment and direction, legend-to-glyph match, real `<text>` SVG, inspected
preview, honest `result.json`.

Always inspect the rendered file: a PNG/PDF from a fallback renderer can omit
unsupported visual details even when the source parses. Compare each drawn
arrow and symbol against the editable SVG, and check text clipping and font
substitution. Repair or mark partial if the inspected preview is incomplete.
Treat contract descriptions as schema instructions. Fill the actual values
from this case, and leave unknown values explicitly unresolved.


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
