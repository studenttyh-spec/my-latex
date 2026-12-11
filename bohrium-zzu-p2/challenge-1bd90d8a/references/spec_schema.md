# Spec schema (`schema_version` 1.0)

A spec is an independent JSON object. Data is never embedded in a figure; it is
resolved from the declared source at render time.

## Top level

| key | required | meaning |
|-|-|-|
| `schema_version` | yes | `"1.0"` |
| `case_id` | no | echoed into `result.json` |
| `chart` | yes | `type`, `title`, optional `subtitle` |
| `source` | yes | see below |
| `series` | yes | non-empty list |
| `axes` | no | `x` / `y` presentation and scale |
| `legend` | no | explicit one-to-one key |
| `comparisons` | no | source-bound comparison annotations (see below) |
| `error_semantics` | no | `yerr: "provided" \| "required"` |
| `style` | no | layout/export controls |

`chart.type` ∈ `line`, `errorbar` (alias of line), `bar`, `scatter`.
Any other type fails with `CHART_TYPE_UNSUPPORTED` and points to the extension
guide.

## source

CSV:

```json
{"kind": "csv", "path": "data.csv", "origin": "case file /input/data.csv",
 "sha256": "optional expected 64-char digest", "base_dir": "optional override"}
```

Inline table:

```json
{"kind": "inline", "origin": "case.json inline table",
 "columns": ["x", "y"], "rows": [["1", "2.0"], ["2", "3.1"]]}
```

- `origin` is **required** (provenance). Missing → `PROVENANCE_MISSING`.
- If `sha256` is present it must match the loaded bytes (CSV) or the canonical
  inline JSON; mismatch → `SOURCE_HASH_MISMATCH`.
- Relative `path` resolves against `source.base_dir`, else the spec directory
  (`run-case` uses the case directory).

## series item

```json
{
  "id": "s0", "name": "Sample A", "symbol": "circle",
  "color": "#1f5f99", "marker": "o", "linestyle": "-",
  "linewidth": 1.4, "marker_size": 5.0,
  "x": { "field": "temperature_K", "rows": [1,2,3], "type": "number", "unit": "K" },
  "y": { "field": "signal", "rows": [1,2,3], "type": "number", "unit": "mV",
         "expected": [1.2, 2.1, 3.4] },
  "yerr": { "field": "signal_err", "rows": [1,2,3], "type": "number", "unit": "mV" }
}
```

- `symbol` ∈ `circle, square, triangle, down_triangle, diamond, cross, plus,
  star, pentagon, hexagon`. The legend entry repeats this symbol so the legend is
  a quantitative series/shape key.
- `marker` optionally overrides the matplotlib marker; if absent it is derived
  from `symbol`.
- `visible: false` hides a series from the plot (keep the legend consistent).

## channel

| key | meaning |
|-|-|
| `field` | exact source column name |
| `rows` | 1-based physical data rows, header excluded |
| `keys` | values looked up in `key_field` (unique) |
| `all_rows` | `true` selects every data row |
| `type` | `number` (default) or `category` |
| `unit` | documented unit (recorded in bindings) |
| `expected` | optional exact/tolerance guard against wrong-row binding |
| `atol`, `rtol` | tolerance for `expected` (default 0) |

Exactly one of `rows`, `keys`, `all_rows` is required. `keys` requires
`key_field`. Values are parsed strictly: empty → `EMPTY_CELL`, non-numeric →
`NON_NUMERIC_CELL`, NaN/Inf → `NONFINITE_VALUE`. Errors are never inferred.

## axes

```json
"axes": {
  "x": {"scale": "linear", "min": null, "max": null,
        "label": {"text": "Time", "unit": "s"}},
  "y": {"scale": "log", "label": {"text": "Count rate", "unit": "s^-1"}}
}
```

- `scale` ∈ `linear`, `log`. Log axes append `[log]` to the label and reject
  non-positive central values (`LOG_NONPOSITIVE`) and any observed error interval
  with a non-positive endpoint (`LOG_ERROR_INTERVAL_NONPOSITIVE`), which
  Matplotlib would otherwise silently clip.
- Category x axes use the category order of first appearance as tick positions.

## legend

```json
"legend": {"show": true, "position": "upper right", "frame": false,
           "entries": [{"series": "s0", "label": "Sample A", "symbol": "circle"}]}
```

If entries are present they must reference real series exactly once
(`LEGEND_SERIES_MISMATCH` / `LEGEND_INCOMPLETE`) and their symbol must match the
series symbol. Omitting entries auto-generates them and records a warning.

## comparisons (optional, source-bound)

An optional list of comparison annotations. Each item links **two plotted
observations** and takes its **label literally from a source cell**. It never
computes or infers a statistic.

```json
"comparisons": [
  {
    "id": "c1",
    "left":  {"series": "s_a", "row": 1},
    "right": {"series": "s_b", "row": 1},
    "label_from": {"field": "comparison_label", "row": 1},
    "y_offset": 0.06
  }
]
```

| key | required | meaning |
|-|-|-|
| `id` | yes | unique annotation id (used for the SVG `gid`) |
| `left`, `right` | yes | `{series, row}`; `series` must be a declared, **plotted** series and `row` is the **1-based physical row** of an observation that series selects |
| `label_from` | yes | `{field, row}` naming the source column and 1-based physical row of the literal label text |
| `y_offset` | no | bracket clearance as a fraction of the y data span (linear) or a multiplicative factor for log y; defaults to a small clearance |

- The label is copied verbatim from the source cell (`COMPARISON_LABEL_EMPTY` if
  the cell is blank). No p-values, stars or significance thresholds are ever
  inferred; declaring such keys fails with `COMPARISON_INFERENCE_FORBIDDEN`.
- Endpoints that name an unknown series or a row the series does not plot fail
  with `COMPARISON_SERIES_MISMATCH` / `COMPARISON_ENDPOINT_NOT_PLOTTED`.
- Rendering draws an editable bracket plus native text anchored to the actual
  plotted coordinates, **including grouped-bar offsets**, and records endpoint
  and label provenance in `result.json`, `binding.json` and the embedded SVG
  `<metadata id="source-value-binding">` block.
- Specs without `comparisons` are unchanged; the key is not patchable by a
  design-only revision.

## style

`font_family` (list), `font_size`, `figure_width_in`, `figure_height_in`, `dpi`,
`line_width`, `marker_size`, `bar_width`, `grid`, `grid_alpha`,
`legend_position`, `legend_frame`, `background`, `xtick_rotation`,
`formats` (subset of `svg`, `png`, `pdf`).

Defaults are clean (no chartjunk, thin grid, 300 DPI, native SVG text).

## Revision patch (design-only)

Allowed top-level keys: `style`, `legend`, `chart` (`title`, `subtitle` only),
`axes` (`scale`, `min`, `max`, `label`, `tick_rotation`), and `series`
appearance fields (`name`, `symbol`, `color`, `marker`, `linestyle`,
`linewidth`, `marker_size`, `zorder`). Anything touching `source`, channel
`field`/`rows`/`keys`/`expected`, or `chart.type` fails with
`PATCH_FORBIDDEN_FIELD`. After merging, x/y/error values are re-resolved and
compared; a difference fails with `VALUE_INVARIANT_VIOLATION`.

## Error codes

- `AXIS_UNIT_MISMATCH`: explicit units disagree on a shared numeric axis, or a design revision changes a declared axis unit while keeping the values. Unit equality normalizes micro-prefix glyph variants (`µ`/`μ`) and explicit multiplication glyphs (`·`, `⋅`, `×`, `*`) to whitespace, then collapses whitespace; letter case and real scales are preserved, so `uOhm cm` == `uOhm·cm` but `m` != `M`. Normalize genuinely different data units before plotting.

`SPEC_UNREADABLE`, `SPEC_INVALID_JSON`, `SPEC_INVALID`,
`CHART_TYPE_UNSUPPORTED`, `SOURCE_NOT_FOUND`, `SOURCE_HASH_MISMATCH`,
`SOURCE_HASH_INVALID`, `SOURCE_KIND_INVALID`, `SOURCE_INLINE_INVALID`,
`SOURCE_NO_COLUMNS`, `SOURCE_ENCODING_INVALID`, `PROVENANCE_MISSING`,
`FIELD_NOT_FOUND`, `ROW_OUT_OF_RANGE`, `ROW_WIDTH_MISMATCH`, `KEY_NOT_FOUND`,
`DUPLICATE_KEY`, `EMPTY_CELL`, `NON_NUMERIC_CELL`, `NONFINITE_VALUE`,
`EXPECTED_VALUE_MISMATCH`, `LENGTH_MISMATCH`, `NEGATIVE_ERROR`,
`ERROR_REQUIRED_MISSING`, `ERROR_INFERENCE_FORBIDDEN`, `CHANNEL_SELECTOR_INVALID`,
`CHANNEL_INVALID`, `CHANNEL_EXPECTED_INVALID`, `SERIES_INVALID`,
`SERIES_SYMBOL_INVALID`, `SERIES_CHANNEL_MISSING`, `AXES_INVALID`,
`LOG_NONPOSITIVE`, `LOG_ERROR_INTERVAL_NONPOSITIVE`, `LEGEND_INVALID`,
`LEGEND_SERIES_MISMATCH`,
`LEGEND_INCOMPLETE`, `COMPARISON_INVALID`, `COMPARISON_SERIES_MISMATCH`,
`COMPARISON_ENDPOINT_NOT_PLOTTED`, `COMPARISON_LABEL_FIELD_NOT_FOUND`,
`COMPARISON_LABEL_ROW_OUT_OF_RANGE`, `COMPARISON_LABEL_EMPTY`,
`COMPARISON_INFERENCE_FORBIDDEN`, `PATCH_INVALID`, `PATCH_FORBIDDEN_FIELD`,
`VALUE_INVARIANT_VIOLATION`, `EXPORT_CHECK_FAILED`, `MATPLOTLIB_MISSING`,
`NO_CHART_SPEC`, `UNEXPECTED_ERROR`.
