# source-value-chart

**Version:** 1.0.0
**Status:** implementation complete; local smoke executed only where Python +
matplotlib are available (see "Smoke").

A compact, agent-callable Skill that turns a declared source table into an
editable scientific data chart and supports rigorous, source-preserving
revisions. It is deliberately narrow: bounded chart types, explicit
field/physical-row binding, and fail-closed validation instead of guesswork.

## Dependencies

- Python 3.9 or newer
- `matplotlib` >= 3.5 (rendering only; parsing/validation uses the standard
  library and works without matplotlib)
- No network access, no external services, no credentials.

Install:

```bash
python -m pip install "matplotlib>=3.5"
```

## Layout

```text
SKILL.md                     agent-facing instructions (valid YAML frontmatter)
README.md                    this file
scripts/chart_skill.py       CLI: inspect | validate | render | revise | run-case
scripts/chartlib/            spec, source, render, verify, result modules
examples/                    safe synthetic physics/materials example inputs
references/                  schema, extension guide, review checklist
```

## Quick start

```bash
# 1. inspect the real source without inventing content
python scripts/chart_skill.py inspect --source examples/synthetic_physics.csv

# 2. validate then render a spec
python scripts/chart_skill.py validate --spec examples/synthetic_physics.line.spec.json
python scripts/chart_skill.py render \
  --spec examples/synthetic_physics.line.spec.json \
  --out /app/output

# 3. source-preserving revision (design-only patch)
python scripts/chart_skill.py revise \
  --base examples/synthetic_physics.line.spec.json \
  --patch examples/revise_style.patch.json \
  --out /app/output-revised

# 4. full runtime case (writes /app/output/result.json)
python scripts/chart_skill.py run-case \
  --case /input/case.json --task /input/task.md \
  --spec /app/work/spec.json --work /app/work --out /app/output
```

Artifacts per successful run: `figure.svg` (native text + binding metadata),
`figure.png` (300 DPI), `figure.pdf`, `binding.json`, `result.json`.

## Input contract (spec)

A spec is an independent JSON document. The minimum is `schema_version`,
`chart`, `source`, and `series` (each with explicit `x` and `y` channels).

- `source.kind: "csv"` uses `path` (relative to the spec, or absolute) and an
  optional expected `sha256`; `source.kind: "inline"` uses `columns` + `rows`.
- `source.origin` is required provenance ("synthetic example ..." or a case/file
  reference). Missing provenance fails closed.
- A channel is `{field, rows | keys, type?, unit?, expected?}`. `rows` are
  **1-based physical data rows excluding the header**. `keys` bind through an
  explicit `key_field`. `expected` values are checked for exactness/tolerance.
- Errors are only plotted from explicit `yerr`/`xerr` channels. `infer: true` is
  rejected.

Full schema and failure codes: `references/spec_schema.md`.

**Unit consistency.** Raw source values are plotted in their cell units, so an
explicit numeric `x`/`y` channel `unit` (and any explicit `xerr`/`yerr` unit)
must match an explicit `axes.x`/`axes.y` `label.unit` after the same
normalization used for error units. That normalization unifies micro-prefix glyph
variants (`µ`/`μ`) and treats explicit multiplication glyphs (`·`, `⋅`, `×`, `*`)
as whitespace before collapsing whitespace, so `uOhm cm`, `uOhm·cm` and
`uOhm  cm` are equivalent. Letter case and real unit scales are preserved, so
`m`/`M` and `eV`/`EV` remain genuine mismatches. A conflict fails closed with
`AXIS_UNIT_MISMATCH` (case/axis/series evidence in `result.json`) instead of
guessing a conversion. This is checked on public create (`validate`, `render`,
`run-case`) and design-only `revise` (both base and merged specs). Omitted units,
category axes and exact same-unit specs keep working unchanged.

**Comparison annotations (optional).** A spec may carry `comparisons[]` entries
that link two **plotted** observations and copy a label literally from the
source table:

```json
{"id": "c1",
 "left":  {"series": "s_a", "row": 1},
 "right": {"series": "s_b", "row": 1},
 "label_from": {"field": "comparison_label", "row": 1}}
```

`row` is always the 1-based physical data row (header excluded). The renderer
validates the named series/rows and the source label on `validate`, `render` and
`run-case`, draws an editable bracket/label anchored to the actual plotted points
(including grouped-bar offsets), and records endpoint and label provenance in
`result.json`, `binding.json` and the embedded SVG `<metadata>`. No p-value,
star or significance threshold is ever inferred; declaring one fails with
`COMPARISON_INFERENCE_FORBIDDEN`. Specs without `comparisons` are unchanged.

## Fail-closed behaviour

On any missing/inconsistent cell, field, row, key, error column, provenance or
source hash, the process exits non-zero and writes a `result.json` with
`status: "error"` and a stable error code. No partial figure is presented as
valid. Unsupported chart types are rejected with a pointer to
`references/extension_guide.md` rather than silently approximated.

**Log-axis error intervals.** For every actually plotted series, `validate`,
`render`, `revise` and `run-case` check the observed `observation ± error`
interval on each logarithmic axis before any artifact is produced. A
non-positive endpoint (for example an observation of `1` with a symmetric error
of `2`, reaching `-1`) fails closed with `LOG_ERROR_INTERVAL_NONPOSITIVE` and
reports the axis, series, 1-based physical row, observation and error. Matplotlib
would otherwise silently clip that endpoint; the tool never clips or converts an
uncertainty. The existing `LOG_NONPOSITIVE` central-value check and the
no-error, linear-axis and valid logarithmic controls are unchanged.

## Revision guarantees

`revise` loads the real starting spec, applies only allow-listed design fields,
re-resolves both versions, and refuses to render if any x/y/error value differs.
It records: the base and patch SHA-256, the design change list, a value-invariant
signature match, and a measured PNG changed-pixel fraction between base and
revised renders (a heuristic indicator of a minimal design change).

## Limitations

- Automatic scope: line/bar/scatter/error-bar with linear or log axes, plus
  optional source-bound comparison annotations (a bracket with a label copied
  literally from a source cell). Heatmaps, box/violin, contours, multi-panel
  composites, computed significance marks and asymmetric errors require the
  documented matplotlib extension.
- Binding uses field + physical row/key selection; it does not parse arbitrary
  Excel/PDF tables. Convert or provide an inline table.
- CJK text needs a CJK font installed and listed in `style.font_family`;
  otherwise matplotlib may render missing-glyph boxes. The tool warns, it cannot
  install fonts.
- Pixel-delta and "native text present" checks are structural checks, not
  scientific correctness or journal-compliance certificates.
- The shipped examples are **synthetic**, not real measurements.

## Smoke

The attached synthetic data are sufficient to reproduce a valid line
figure and a style-only revision using the quick start. In local regression,
the renderer also rejected an incorrect expected value, an out-of-range row,
a source hash mismatch, missing provenance and a patch that changed a source
binding. These are local checks on synthetic inputs.

For numeric bar charts, use the source-bound `xerr` and `yerr` channels to draw
horizontal and vertical uncertainty with caps. Verify the actual preview as
well as the binding manifest. When editing an existing SVG, a chart mark ID
may wrap one painted element. The editor updates that painted element and
preserves its geometry. If a group contains several marks, select the exact
painted element by ID. A group that wraps a whole series may instead take
`opacity`, which SVG composites as one layer (deliberate whole-series semantics);
other presentation attributes on a multi-mark group are rejected as ambiguous.
Render the edited SVG to confirm the intended change.

A synthetic comparison example is available at
`examples/synthetic_comparison.bar.spec.json` (grouped bars with literal
source-bound labels).

### Deliver a case revision

Pass `--case CASE.json --task task.md` directly to `chart_skill.py revise` to deliver the revised figure, binding manifest, value checks, and case fields in the same operation. Relative source paths resolve next to the spec, then the case directory; `--source-dir` sets an explicit base.
