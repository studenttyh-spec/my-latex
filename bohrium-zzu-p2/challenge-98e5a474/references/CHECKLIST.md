# Review checklist - relationship / evidence schematic (v2)

## Traceability / integrity (`scripts/integrity.py`)
- [ ] Every node and edge has an `evidence` anchor pointing to a real location
      in the case source (page / section / figure / table). No invented entities.
- [ ] Every id-shaped anchor token (e.g. `S1`, `ZZ999`) resolves to an entry in
      `citations` with non-empty source text. A quoted ID alone is not evidence.
- [ ] Under `require_evidence: true`, no node or edge is left without evidence
      unless it explicitly declares `unknown` / `evidence_status: unknown` /
      an `unknowns` entry.
- [ ] When no citation table is declared, the anchor is reported as
      `unreadable_machine_evidence` uncertainty (not guessed, not blocked).
- [ ] Node ids and edge ids are unique and do not collide with each other.
- [ ] Every edge has valid `from` / `to` endpoints, a known `rel`, and a
      direction consistent with the source (upstream -> downstream).
- [ ] Self edges use `feedback`; same-direction activation+inhibition pairs are
      reviewed (reported as a warning, not silently accepted).

## Graph vs editable SVG (`integrity.compare_graph_to_svg`)
- [ ] Every declared node appears as `id="node-<id>"` in the SVG.
- [ ] Every declared edge appears as `id="edge-<id>"` and is routed from its
      declared `from` node to its declared `to` node.
- [ ] No drawn edge is reversed relative to the declared direction; a supplied
      `expected_edges` list distinguishes a **reverse change** from a misroute.
- [ ] The legend covers every drawn relation and its marker colour matches the
      edge style; an orphan legend entry is flagged.

## Semantics
- [ ] Activation vs inhibition vs association vs sequence vs feedback are drawn
      with distinct, legend-supported markers.
- [ ] Causal claims are labelled as claims, not promoted to established fact.
- [ ] Group boundaries express real containment, not decoration.

## Layout / readability
- [ ] No clipped label; no node overlap; arrows terminate on the node boundary.
- [ ] Reading order follows the intended logic; branches are visible.
- [ ] Citations block is present and legible.

## Editability / export / edit preservation
- [ ] SVG contains `<text>`/`<tspan>` (not paths) and named layers
      (`layer-nodes`, `layer-edges`, `layer-legend`, `layer-citations`).
- [ ] Ids are stable (`node-<id>`, `text-<id>`, `edge-<id>`).
- [ ] A supported local edit changes only its targeted ids; unrelated ids keep
      byte-identical subtrees (`integrity.check_edit_preservation`).
- [ ] PNG/PDF preview was actually rendered from the same SVG and inspected.
- [ ] `result.json` keeps all `output_contract` keys + `case_id`, with honest
      `status`, `uncertainty`, `change_record` and `integrity`.
