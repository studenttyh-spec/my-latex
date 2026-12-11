---
name: source-value-chart
description: Generate and rigorously revise editable scientific data charts (line, bar, scatter, error bars) from a source CSV or an explicitly grounded source table, with reversible figure-to-source field/physical-row binding, quantitative shape/symbol/series/axis/scale legends, fail-closed error and provenance checks, and native-text SVG plus PNG/PDF exports. Use when a scientific figure must trace every plotted value back to a named field and row.
---

# source-value-chart

Turn a **source table** into an **editable, source-traceable scientific figure**, or
perform a **source-preserving revision** of an existing figure spec.

The core rule: *no value is ever invented or inferred.* Every plotted point is
resolved from a named column and an explicit physical row (or key) of a declared
source. If a cell, field, row, error column, source hash, or provenance note is
missing or inconsistent, the tool **fails closed** and writes an error result.

## When to use

Use this skill when the task is: "make/repair a paper figure from this data table
and keep it editable and auditable." Supported chart types:

- `line` (with optional symmetric `yerr` / `xerr`) and `errorbar`
- `bar` (single or grouped series, optional `yerr`)
- `scatter` (with optional `yerr` / `xerr`)

Anything else (heatmap, box/violin, contour, multi-panel composite, 3-D,
computed significance marks) is out of automatic scope. Optional **source-bound
comparison annotations** are supported: a bracket between two plotted
observations with a label copied literally from a source cell (see step 2). Do
**not** approximate anything else silently. Follow
`references/extension_guide.md`, which explains how to extend the renderer with a
small matplotlib function while keeping the same binding, validation and export
contract. State the limitation in `result.json`.

## Runtime inputs

The harness supplies:

- `/input/case.json` — case metadata, source reference, and `output_contract`
- `/input/task.md` — the concrete drawing/editing request
- the actual source data file referenced by the case (CSV) or an inline table

Locate SKILL.md in the loaded Skill directory (normally /skills/weekly-skill);
set `SKILL_DIR` to its absolute parent. Work in /app/work. Read the real files.
Never assume content from labels. Build a spec from the
actual columns and physical rows you inspected (`scripts/chart_skill.py inspect`).

## Workflow

1. **Inspect the source** (read-only):
   `python3 "$SKILL_DIR/scripts/chart_skill.py" inspect --source /input/data.csv --limit 20`
   Confirm exact column names, row count and units.
2. **Write an independent spec** (JSON) next to your work, e.g.
   `/app/work/spec.json`. The spec declares:
   - `source` (kind `csv` with `path`, or `kind: inline` with columns/rows),
     `origin` provenance string, optional expected `sha256`;
   - `chart.type`, `chart.title`;
   - `axes.x` / `axes.y` with `scale` (`linear`/`log`), optional `min`/`max`,
     `label.text` and `label.unit`;
   - `series[]` each with `id`, `name`, `symbol`, `color`, marker/line style and
     explicit `x`/`y` (and optional `yerr`/`xerr`) channels;
   - `legend` entries that map **one-to-one** to series and repeat the series
     symbol, so the legend is a quantitative key for series identity;
   - optional `comparisons[]` linking two **plotted** observations with
     `left`/`right` endpoints of `{series, row}` (1-based physical row) and a
     `label_from` of `{field, row}` naming the source cell whose text is copied
     literally onto the bracket. Never invent a p-value, star or significance
     threshold;
   - `style` for font, size, DPI, line width, grid, legend position, formats.
   When showing error bars, put their source-stated interpretation (SD, SE, CI,
   measurement bounds, or unspecified magnitude) and any known sample size in
   the chart caption or subtitle. Do not assign a convention absent from the
   source. Preserve graph units and all explicit bounds.
   See `references/spec_schema.md`.
3. **Create and deliver a new chart** with one command:
   `python3 "$SKILL_DIR/scripts/chart_skill.py" run-case --case /input/case.json --task /input/task.md --spec /app/work/spec.json --work /app/work --out /app/output`
4. **Deliver a design-only revision** with one command:
   `python3 "$SKILL_DIR/scripts/chart_skill.py" revise --base /app/work/spec.json --patch /app/work/patch.json --case /input/case.json --task /input/task.md --out /app/output`
   This command writes the revised files, case contract, source bindings, and measured value and style checks together. The patch can only change presentation. Use `render` or `revise` without a case for standalone development.
5. Open the actual SVG, PNG and PDF and check the plot, legend, uncertainty and exported text against the real material.

Public delivery commands exit 0 for complete output, 1 for unresolved case fields, or 2 for input or verification failure. Relative CSV paths resolve next to the spec with a case-directory fallback, and `--source-dir` overrides both.

When a real starting vector figure is provided, open its layers and identify
the target marks first. Apply cosmetic-only SVG edits to the original source
using `python3 "$SKILL_DIR/scripts/revise_svg_style.py" ORIGINAL.svg patch.json
EDITED.svg`. Use a JSON object mapping element IDs to presentation attributes.
The helper pins geometry and numeric/text data and rejects missing IDs,
unsupported attributes and unsafe XML. Render the edited file with the same
dimensions and inspect axis limits, plotted marks, legends and CJK text again.
For source-supported value/label changes, write a new evidenced spec or patch
the existing chart source using the native tool; state exactly which values
or semantics were intentionally changed. Never infer quantitative values by
measuring a raster figure.

## Outputs

For an `ok` run the output directory contains:

- `figure.svg` — vector, **native editable text** (`svg.fonttype=none`), with a
  `<metadata id="source-value-binding">` block mapping every artist `gid`
  (`<series>_p<index>`) to its source field and physical row;
- `figure.png` — 300 DPI raster preview;
- `figure.pdf` — vector with embedded (not outlined) text;
- `binding.json` — the same reversible figure→source map;
- `result.json` — status, source hash/columns/row count, per-point bindings,
  comparison endpoint/label provenance, export checks, warnings, uncertainties
  and (for revisions) value invariants, the design change list and a measured
  design-delta fraction. Comparison provenance is also embedded in the SVG
  `<metadata id="source-value-binding">` block and in `binding.json`.

`run-case` also copies `case_id`, maps real artifact/evidence values to original `output_contract` fields,
records `case_keys` and the `task.md` SHA-256. Complete case-specific unknown fields from actual outputs; keep unresolvable fields null or a case-valid partial value.

## Observation checks

Every observation and its uncertainty must bind the same physical source row
after resolving row selectors or keys. Filtering or reversing the order is
permitted when all series channels use the same resulting order. Incompatible
explicit error and observation units are rejected. If a unit is absent, carry
the omission into the audit; the tool does not infer a conversion.

## Error semantics (never infer)

The renderer rejects, without writing a figure:

- missing/empty/non-numeric/non-finite cells (`EMPTY_CELL`, `NON_NUMERIC_CELL`,
  `NONFINITE_VALUE`);
- a field, row, key or requested error column that is absent
  (`FIELD_NOT_FOUND`, `ROW_OUT_OF_RANGE`, `KEY_NOT_FOUND`,
  `ERROR_REQUIRED_MISSING`);
- negative error magnitudes (`NEGATIVE_ERROR`);
- an expected source value that does not match (`EXPECTED_VALUE_MISMATCH`);
- source hash mismatch (`SOURCE_HASH_MISMATCH`) or missing provenance
  (`PROVENANCE_MISSING`);
- legend/series mismatch or incomplete legend (`LEGEND_SERIES_MISMATCH`,
  `LEGEND_INCOMPLETE`);
- any attempt to infer errors (`infer: true` → `ERROR_INFERENCE_FORBIDDEN`);
- log scale over non-positive central data (`LOG_NONPOSITIVE`);
- an observed error interval on a log axis whose endpoint is non-positive
  (`LOG_ERROR_INTERVAL_NONPOSITIVE`), e.g. an observation of `1` with an error of
  `2` reaching `-1`. Matplotlib silently clips such an endpoint, so the renderer
  validates every plotted series' intervals on both log axes before exporting and
  never clips or converts an uncertainty;
- a comparison endpoint/label that names an unknown series, a row the series
  does not plot, a missing source field/row, or an empty label
  (`COMPARISON_SERIES_MISMATCH`, `COMPARISON_ENDPOINT_NOT_PLOTTED`,
  `COMPARISON_LABEL_FIELD_NOT_FOUND`, `COMPARISON_LABEL_ROW_OUT_OF_RANGE`,
  `COMPARISON_LABEL_EMPTY`), or that tries to infer significance
  (`COMPARISON_INFERENCE_FORBIDDEN`);
- a patch that touches binding/value fields (`PATCH_FORBIDDEN_FIELD`);
- a revision whose values change (`VALUE_INVARIANT_VIOLATION`).

Errors are also written to `result.json` with the failing code, message and
details so a reviewer can see exactly which cell/row was rejected.

## Scientific integrity notes

- Anything reproduced or generated for demonstration uses clearly labelled
  **synthetic** physics/materials data; it is not a real measurement and must not
  be represented as one.
- Error bars are plotted only from explicit error columns. They are never
  computed from replicates or read off a picture.
- Revisions preserve the starting spec file, change only presentation, and record
  both the value-invariant signature and an honest pixel-delta measurement (a
  heuristic, not proof of scientific correctness).
- The tool does not decide statistical significance or infer error meaning; that
  remains an author/LLM-judge responsibility.

## Dependencies

Python 3.9+, `matplotlib` (tested API ≥ 3.5). Standard library otherwise. See
`README.md` for version, install and smoke commands.

For numeric bar charts, use the source-bound `xerr` and `yerr` channels to draw
horizontal and vertical uncertainty with caps. Verify the actual preview as
well as the binding manifest. When editing an existing SVG, a chart mark ID
may wrap one painted element. The editor updates that painted element and
preserves its geometry. If a group contains several marks, select the exact
painted element by ID. A group that wraps a whole series may instead be given
`opacity`, which SVG composites as one layer (deliberate whole-series
semantics); any other presentation attribute on a multi-mark group is rejected
as ambiguous. Render the edited SVG to confirm the intended change.
