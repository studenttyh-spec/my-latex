# Review checklist - relationship / evidence schematic

## Traceability
- [ ] Every node has an `evidence` anchor pointing to a real location in the case
      source (page / section / figure / table). No invented entities.
- [ ] Every edge has `evidence` and a `rel` type consistent with the source
      sentence; direction (from -> to) matches upstream -> downstream.
- [ ] No gene, concentration, time point, unit or citation appears that is not in
      the source. `citations` contain no fabricated identifier.

## Semantics
- [ ] Activation vs inhibition vs association vs sequence vs feedback are drawn
      with distinct, legend-supported markers.
- [ ] Causal claims are labelled as claims, not promoted to established fact.
- [ ] Feedback loops use `feedback` and are visually distinct from forward edges.
- [ ] Group boundaries express real containment, not decoration.

## Layout / readability
- [ ] No clipped label; no node overlap; arrows terminate on the node boundary.
- [ ] Reading order follows the intended logic; branches are visible.
- [ ] Legend covers every drawn relation; legend marker matches the edge marker.
- [ ] Citations block is present and legible.

## Editability / export
- [ ] SVG contains `<text>`/`<tspan>` (not paths) and named layers
      (`layer-nodes`, `layer-edges`, `layer-legend`, `layer-citations`).
- [ ] Ids are stable (`node-<id>`, `text-<id>`, `edge-<id>`), so labels/fills can
      be selectively edited without touching other objects.
- [ ] PNG/PDF preview was actually rendered from the same SVG and inspected.
- [ ] `result.json` keeps all `output_contract` keys + `case_id`, with honest
      `status`, `uncertainty` and `change_record`.
