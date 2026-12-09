# Review checklist - apparatus / technical route

## Source fidelity
- [ ] Every unit/node traces to a real component list or method sentence.
- [ ] Step numbers in the figure match the order in the source (no silent
      reordering); parallel branches and loops are stated by the source.
- [ ] Every connection/stream has an evidence anchor; no invented pipe.
- [ ] Quantities, setpoints, units and times are copied exactly or omitted.

## Structure and flow
- [ ] Stream direction (from -> to) is correct; recycle/control uses `feedback`.
- [ ] Branches and merges are explicit (no false convergence).
- [ ] Waste/effluent outlet is shown when the source has one, and is not visually
      enclosed by an unrelated phase group.
- [ ] Phase/technical-route reading order is clear; phases enclose only their
      real members.

## Readability
- [ ] Unit name + number legible; no clipped label or overlap.
- [ ] Arrows terminate on node boundaries; no dangling arrow.
- [ ] Legend covers every drawn relation and matches marker shapes.

## Editability / export
- [ ] SVG uses `<text>`/`<tspan>` and named layers; ids are stable.
- [ ] Selective edit changes only targeted ids and preserves the rest.
- [ ] PNG/PDF preview rendered from the same SVG was inspected.
- [ ] `result.json` keeps all `output_contract` keys + `case_id`, with honest
      `status`/`uncertainty`/`change_record`.
