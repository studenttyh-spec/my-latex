# Review checklist - graphical abstract

## Scientific content
- [ ] All four beats present: question, approach, key result, conclusion.
- [ ] Every entity/value traces to the source; no invented number, unit,
      significance level, condition or citation.
- [ ] Causal direction and reading order (question -> approach -> result ->
      conclusion) is unambiguous and correct.
- [ ] Scope/conditions (e.g. n, time, pH) shown only when they are in the source.

## Data encoding / legend
- [ ] Each visual channel (colour, size, position) encodes one clearly stated
      meaning; `encodings` matches the actual node fills/marks.
- [ ] Legend explains every encoding and every relation drawn.
- [ ] Still interpretable without colour (position/labels carry the story).

## Layout / readability
- [ ] Reading order is obvious; visual focus lands on the key result.
- [ ] No clipped label or overlap at print scale; panel headings legible.
- [ ] Units/conditions are visible, not hidden in a caption.

## Editability / export
- [ ] SVG text is real `<text>`/`<tspan>`; layers and ids are stable.
- [ ] Selective edit changes only targeted ids and preserves the rest.
- [ ] PNG/PDF preview rendered from the same SVG was inspected.
- [ ] `result.json` keeps all `output_contract` keys + `case_id`, honest status,
      uncertainty and change record.
