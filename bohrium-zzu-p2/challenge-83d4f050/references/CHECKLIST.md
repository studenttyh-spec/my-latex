# Review checklist - biological mechanism / pathway (non-sensitive)

## Scope / safety
- [ ] Content is standard, established, non-pathogen and non-hazardous.
- [ ] Refused or omitted any pathogen/virulence/toxin/operational-risk content,
      with the reason recorded as `partial`.

## Entities
- [ ] Gene vs protein vs complex vs compartment not mixed; species/prefix kept.
- [ ] Every entity traces to the source or a standard nomenclature; no invented
      gene/protein name, fold-change or concentration.

## Interactions and direction
- [ ] Every edge has a typed `rel` (activation / inhibition / binding /
      modification / transport / causal / feedback) consistent with the wording.
- [ ] Upstream -> downstream direction is correct; feedback is distinct.
- [ ] Inhibition uses the T-bar glyph, not an activation arrow.
- [ ] Branches and feedback loops present in the source are represented.

## Compartments / layout
- [ ] Extracellular / membrane / cytoplasm / nucleus placement is correct
      (receptor on the membrane band, not inside the cytoplasm).
- [ ] No clipped label or node overlap; reading order is clear.

## Legend / export / editability
- [ ] Legend covers every interaction type and matches glyphs.
- [ ] SVG text is real `<text>`/`<tspan>`; layers and ids are stable.
- [ ] Selective edit changes only targeted ids and preserves the rest.
- [ ] PNG/PDF preview rendered from the same SVG was inspected.
- [ ] `result.json` keeps all `output_contract` keys + `case_id`, honest status,
      uncertainty and change record.
