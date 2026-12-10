# Review checklist

Run through this before delivering a figure.

## Values and mapping

- [ ] Every series x/y/error channel names an existing field.
- [ ] Every point shows a 1-based physical row (or key) in `binding.json`.
- [ ] `expected` guards are present where a wrong-row error would be plausible.
- [ ] Source SHA-256 is recorded and matches the file actually read.
- [ ] No value was imputed, smoothed, aggregated or read off a picture.

## Errors

- [ ] Error bars come from an explicit column.
- [ ] Error magnitudes are non-negative.
- [ ] `error_semantics.yerr: "required"` is used when the task requires bars.
- [ ] No `infer: true` anywhere.

## Labels, legend, axes

- [ ] Axis labels carry the documented unit.
- [ ] Log axes say `[log]` and contain only positive data.
- [ ] Legend has exactly one entry per plotted series and repeats its symbol.
- [ ] Species/gene/material names are copied exactly from the source/task, not
      paraphrased.
- [ ] Category tick labels match source strings.

## Comparison annotations

- [ ] Each `left`/`right` endpoint names a plotted series and a 1-based physical
      row that the series actually selects.
- [ ] `label_from` points at a real source field/row and the label is copied
      literally (not paraphrased).
- [ ] No p-value, star or significance threshold was inferred or invented.
- [ ] Endpoint and label provenance appear in `result.json`, `binding.json` and
      the SVG `<metadata>` block.

## Exports

- [ ] SVG present, text is native (`<text`, not outlined paths).
- [ ] SVG contains `<metadata id="source-value-binding">`.
- [ ] PNG present at the intended DPI.
- [ ] PDF present with embedded (not outlined) text.
- [ ] `result.json` status is `ok` (or an honest `error`/`partial`).

## Revisions

- [ ] The real starting spec was loaded (base SHA recorded).
- [ ] Only design fields changed; binding fields untouched.
- [ ] `value_invariants.equal` is true.
- [ ] `design_delta` is reported and understood as a heuristic.
- [ ] Visual and journal-style review still performed by a human/LLM judge.

## Honesty

- [ ] Synthetic examples are labelled synthetic.
- [ ] No fabricated benchmark scores or official-case results.
- [ ] Limitations and uncertainty are stated in `result.json`.
