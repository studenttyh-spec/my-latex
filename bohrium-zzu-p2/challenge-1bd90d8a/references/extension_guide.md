# Extending beyond line / bar / scatter / error bars

Automatic scope is deliberately bounded. Do **not** approximate a heatmap,
box/violin, contour, multi-panel composite, 3-D plot, computed significance mark
or asymmetric error bar with a supported type. (A **source-bound comparison
annotation** — a bracket between two plotted observations with a label copied
literally from a source cell — is supported and declared through the spec's
`comparisons` list; see `spec_schema.md`. Computing a p-value, stars or a
significance threshold is *not* supported and must never be inferred.) Instead,
add a small renderer while keeping the same binding and export contract.

## Rules for an extension

1. Keep the **source and channel resolution unchanged.** Call
   `chartlib.source.resolve_series(spec, base_dir)` so every plotted value still
   has `field`, physical `row`, `raw` and parsed `value`.
2. Keep **fail-closed validation.** Extend `validate_spec` (or add a sibling
   validator) so missing/empty/non-finite cells, absent error columns, hash
   mismatches and missing provenance still raise `ChartError`.
3. Keep **native text + binding metadata**. Save SVG with
   `matplotlib.rcParams["svg.fonttype"] = "none"` and reuse
   `chartlib.render._inject_svg_metadata`. Give each artist a stable `gid`
   (`<series>_p<index>`, or `<series>_cell_<row>_<col>`) and add the matching
   record to `bindings`.
4. Keep **exports**. Produce SVG + PNG + PDF, and record sizes/hashes in
   `result.json` with the same `export_checks` shape.
5. Document the new type in `references/spec_schema.md` and add a smoke case.

## Minimal pattern

```python
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from chartlib.errors import ChartError
from chartlib.source import resolve_series

def render_heatmap(spec, base_dir, out_dir, style):
    table, resolved = resolve_series(spec, base_dir)
    # Build a 2-D array ONLY from resolved records; never from raw literals.
    # Every cell must map to an explicit source row/column or fail closed.
    ...
    fig, ax = plt.subplots(figsize=(style["figure_width_in"],
                                    style["figure_height_in"]))
    image = ax.imshow(matrix, aspect="auto", origin="lower")
    image.set_gid("heatmap")
    ...
    fig.savefig(out_dir + "/figure.svg")
    # then inject metadata and record export checks
```

For values with asymmetric errors, add `yerr_lower` / `yerr_upper` channels and
draw with `ax.errorbar(yerr=[lower, upper])`; never derive one side from the
other.

For multi-panel figures, create an explicit `panels` structure where each panel
names its own chart type and its own channels. Resolve every panel through the
same source table, and bind every artist gid to `panel/series/row`.

## Unsupported report

If a task truly requires an unsupported construct and time does not allow a safe
extension, render the supported subset **only if it is scientifically honest**,
and state in `result.json`:

```json
"status": "partial",
"limits": ["Requested heatmap is not in automatic scope; see extension guide."]
```

Never present an approximated figure as the requested one.
