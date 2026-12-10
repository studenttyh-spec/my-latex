"""Spec loading, fail-closed validation, and design-only patch merging.

The spec is an independent JSON document; data lives only in the declared
source. Validation never mutates the caller's object.
"""

import copy
import json
import os

from .errors import ChartError

SCHEMA_VERSIONS = {"1.0"}
CHART_TYPES = {"line", "bar", "scatter", "errorbar"}
SYMBOL_MARKERS = {
    "circle": "o",
    "square": "s",
    "triangle": "^",
    "down_triangle": "v",
    "diamond": "D",
    "cross": "x",
    "plus": "+",
    "star": "*",
    "pentagon": "p",
    "hexagon": "h",
}
LEGEND_LOCATIONS = {
    "best", "upper right", "upper left", "lower right", "lower left",
    "right", "center left", "center right", "lower center",
    "upper center", "center",
}
FORMATS = {"svg", "png", "pdf"}

DEFAULT_STYLE = {
    "font_family": ["DejaVu Sans", "Arial", "sans-serif"],
    "font_size": 9.0,
    "figure_width_in": 6.4,
    "figure_height_in": 4.2,
    "dpi": 300,
    "line_width": 1.4,
    "marker_size": 5.0,
    "bar_width": 0.7,
    "grid": True,
    "grid_alpha": 0.25,
    "legend_position": "upper right",
    "legend_frame": False,
    "formats": ["svg", "png", "pdf"],
    "background": "white",
    "xtick_rotation": None,
}

# Optional source-bound comparison annotations. A comparison links two plotted
# observations and takes its label literally from a source cell; no statistic is
# ever inferred.
COMPARISON_KEYS = {"id", "left", "right", "label_from", "y_offset"}
COMPARISON_ENDPOINT_KEYS = {"series", "row"}
COMPARISON_LABEL_KEYS = {"field", "row"}
COMPARISON_FORBIDDEN_KEYS = {
    "p", "p_value", "pvalue", "stars", "star", "significance", "significant",
    "threshold", "alpha", "confidence", "confidence_interval", "ci", "test",
}

# Design-only patch surface for revisions.
DESIGN_TOP = {"style", "legend", "chart", "axes", "series"}
CHART_DESIGN = {"title", "subtitle"}
SERIES_DESIGN = {
    "name", "symbol", "color", "marker", "linestyle", "linewidth",
    "marker_size", "visible", "zorder",
}
AXIS_DESIGN = {"scale", "min", "max", "label", "tick_rotation"}


def load_json(path, what="spec"):
    if not os.path.isfile(path):
        raise ChartError("SPEC_UNREADABLE", f"{what} file not found: {path}")
    try:
        with open(path, "r", encoding="utf-8-sig") as handle:
            data = json.load(handle)
    except json.JSONDecodeError as exc:
        raise ChartError("SPEC_INVALID_JSON", f"{what} is not valid JSON: {exc}")
    if not isinstance(data, dict):
        raise ChartError("SPEC_INVALID", f"{what} must be a JSON object")
    return data


def _scan_for_inference(obj, where="spec"):
    if isinstance(obj, dict):
        for key, value in obj.items():
            if key.lower() == "infer" and value:
                raise ChartError(
                    "ERROR_INFERENCE_FORBIDDEN",
                    "Errors and values must never be inferred; give an explicit "
                    "source column instead.",
                    {"location": where, "key": key},
                )
            _scan_for_inference(value, f"{where}.{key}")
    elif isinstance(obj, list):
        for index, value in enumerate(obj):
            _scan_for_inference(value, f"{where}[{index}]")


def _require(obj, key, code, where):
    if not isinstance(obj, dict) or key not in obj:
        raise ChartError(code, f"Missing required key '{key}' at {where}.",
                         {"location": where})
    return obj[key]


def validate_source(source):
    if not isinstance(source, dict):
        raise ChartError("SOURCE_INVALID", "'source' must be an object.")
    kind = source.get("kind", "csv")
    if kind not in {"csv", "inline"}:
        raise ChartError("SOURCE_KIND_INVALID",
                         f"source.kind must be 'csv' or 'inline', got {kind!r}.")
    if kind == "csv":
        path = source.get("path")
        if not isinstance(path, str) or not path.strip():
            raise ChartError("SOURCE_PATH_MISSING",
                             "source.path is required for kind 'csv'.")
        expected = source.get("sha256")
        if expected is not None:
            if not isinstance(expected, str) or len(expected.strip()) != 64:
                raise ChartError("SOURCE_HASH_INVALID",
                                 "source.sha256 must be a 64-character hex digest.")
    else:
        columns = source.get("columns")
        rows = source.get("rows")
        if not isinstance(columns, list) or not columns:
            raise ChartError("SOURCE_INLINE_INVALID",
                             "source.columns must be a non-empty list.")
        if not all(isinstance(c, str) and c.strip() for c in columns):
            raise ChartError("SOURCE_INLINE_INVALID",
                             "source.columns must be non-empty strings.")
        if len(set(columns)) != len(columns):
            raise ChartError("SOURCE_INLINE_INVALID",
                             "source.columns contains duplicates.")
        if not isinstance(rows, list):
            raise ChartError("SOURCE_INLINE_INVALID",
                             "source.rows must be a list of row lists.")
        for index, row in enumerate(rows, start=1):
            if not isinstance(row, list) or len(row) != len(columns):
                raise ChartError("ROW_WIDTH_MISMATCH",
                                 "Inline row width does not match columns.",
                                 {"row": index, "expected": len(columns)})
    origin = source.get("origin")
    if not isinstance(origin, str) or not origin.strip():
        raise ChartError(
            "PROVENANCE_MISSING",
            "source.origin is required so every figure has declared provenance.",
        )


def _validate_channel(channel, where):
    if not isinstance(channel, dict):
        raise ChartError("CHANNEL_INVALID", f"{where} must be an object.")
    field = channel.get("field")
    if not isinstance(field, str) or not field.strip():
        raise ChartError("CHANNEL_INVALID", f"{where}.field must be a name.")
    ctype = channel.get("type", "number")
    if ctype not in {"number", "category"}:
        raise ChartError("CHANNEL_INVALID",
                         f"{where}.type must be 'number' or 'category'.")
    selectors = []
    if "rows" in channel and channel["rows"] is not None:
        selectors.append("rows")
    if "keys" in channel and channel["keys"] is not None:
        selectors.append("keys")
    if channel.get("all_rows") is True:
        selectors.append("all_rows")
    if len(selectors) != 1:
        raise ChartError(
            "CHANNEL_SELECTOR_INVALID",
            f"{where} must use exactly one of rows, keys, all_rows.",
            {"found": selectors},
        )
    if "rows" in selectors:
        rows = channel["rows"]
        if not isinstance(rows, list) or not rows:
            raise ChartError("CHANNEL_SELECTOR_INVALID",
                             f"{where}.rows must be a non-empty list.")
        for row in rows:
            if isinstance(row, bool) or not isinstance(row, int) or row < 1:
                raise ChartError("CHANNEL_SELECTOR_INVALID",
                                 f"{where}.rows must be 1-based integers.",
                                 {"row": row})
        if len(set(rows)) != len(rows):
            raise ChartError("CHANNEL_SELECTOR_INVALID",
                             f"{where}.rows contains duplicates.")
    if "keys" in selectors:
        keys = channel["keys"]
        key_field = channel.get("key_field")
        if not isinstance(keys, list) or not keys:
            raise ChartError("CHANNEL_SELECTOR_INVALID",
                             f"{where}.keys must be a non-empty list.")
        if not isinstance(key_field, str) or not key_field.strip():
            raise ChartError("CHANNEL_SELECTOR_INVALID",
                             f"{where}.key_field is required with keys.")
    expected = channel.get("expected")
    if expected is not None:
        if not isinstance(expected, list):
            raise ChartError("CHANNEL_EXPECTED_INVALID",
                             f"{where}.expected must be a list.")
        if len(expected) != len(channel.get("rows") or channel.get("keys") or []) \
                and not channel.get("all_rows"):
            raise ChartError(
                "CHANNEL_EXPECTED_INVALID",
                f"{where}.expected length must match the selected rows/keys.",
            )
    if channel.get("atol") is not None and not isinstance(channel["atol"], (int, float)):
        raise ChartError("CHANNEL_INVALID", f"{where}.atol must be numeric.")
    if channel.get("rtol") is not None and not isinstance(channel["rtol"], (int, float)):
        raise ChartError("CHANNEL_INVALID", f"{where}.rtol must be numeric.")


def _validate_series(series):
    if not isinstance(series, list) or not series:
        raise ChartError("SERIES_INVALID", "'series' must be a non-empty list.")
    ids = set()
    names = set()
    for index, item in enumerate(series):
        where = f"series[{index}]"
        if not isinstance(item, dict):
            raise ChartError("SERIES_INVALID", f"{where} must be an object.")
        sid = item.get("id")
        name = item.get("name")
        if not isinstance(sid, str) or not sid.strip():
            raise ChartError("SERIES_INVALID", f"{where}.id must be a string.")
        if sid in ids:
            raise ChartError("SERIES_INVALID", f"Duplicate series id {sid!r}.")
        ids.add(sid)
        if not isinstance(name, str) or not name.strip():
            raise ChartError("SERIES_INVALID", f"{where}.name must be a string.")
        if name in names:
            raise ChartError("SERIES_INVALID", f"Duplicate series name {name!r}.")
        names.add(name)
        symbol = item.get("symbol")
        if symbol not in SYMBOL_MARKERS:
            raise ChartError(
                "SERIES_SYMBOL_INVALID",
                f"{where}.symbol must be one of {sorted(SYMBOL_MARKERS)}.",
            )
        _validate_channel(_require(item, "x", "SERIES_CHANNEL_MISSING", where),
                          f"{where}.x")
        _validate_channel(_require(item, "y", "SERIES_CHANNEL_MISSING", where),
                          f"{where}.y")
        if item["y"].get("type", "number") != "number":
            raise ChartError(
                "CHANNEL_INVALID",
                f"{where}.y must be a numeric channel; categorical y is not "
                "supported.",
            )
        for optional in ("yerr", "xerr"):
            if item.get(optional) is not None:
                _validate_channel(item[optional], f"{where}.{optional}")
                if item[optional].get("type", "number") != "number":
                    raise ChartError(
                        "CHANNEL_INVALID",
                        f"{where}.{optional} must be a numeric error channel.",
                    )
    return ids, names


def validate_axes(axes):
    if axes is None:
        return
    if not isinstance(axes, dict):
        raise ChartError("AXES_INVALID", "'axes' must be an object.")
    for axis in ("x", "y"):
        spec = axes.get(axis)
        if spec is None:
            continue
        if not isinstance(spec, dict):
            raise ChartError("AXES_INVALID", f"axes.{axis} must be an object.")
        scale = spec.get("scale", "linear")
        if scale not in {"linear", "log"}:
            raise ChartError("AXES_INVALID",
                             f"axes.{axis}.scale must be 'linear' or 'log'.")
        lo, hi = spec.get("min"), spec.get("max")
        for bound in (lo, hi):
            if bound is not None and not isinstance(bound, (int, float)):
                raise ChartError("AXES_INVALID",
                                 f"axes.{axis} bounds must be numeric or null.")
        if lo is not None and hi is not None and lo >= hi:
            raise ChartError("AXES_INVALID",
                             f"axes.{axis}.min must be less than max.")


def validate_legend(legend, series_ids, series_names):
    if legend is None:
        return
    if not isinstance(legend, dict):
        raise ChartError("LEGEND_INVALID", "'legend' must be an object.")
    entries = legend.get("entries")
    show = legend.get("show", True)
    location = legend.get("position")
    if location is not None and location not in LEGEND_LOCATIONS:
        raise ChartError("LEGEND_INVALID",
                         f"Unknown legend position {location!r}.")
    if not show:
        return
    if entries is None:
        return
    if not isinstance(entries, list) or not entries:
        raise ChartError("LEGEND_INVALID", "legend.entries must be a non-empty list.")
    seen = set()
    for entry in entries:
        if not isinstance(entry, dict):
            raise ChartError("LEGEND_INVALID", "Legend entry must be an object.")
        ref = entry.get("series")
        if ref not in series_ids:
            raise ChartError(
                "LEGEND_SERIES_MISMATCH",
                f"Legend entry references unknown series {ref!r}.",
            )
        if ref in seen:
            raise ChartError("LEGEND_SERIES_MISMATCH",
                             f"Duplicate legend entry for series {ref!r}.")
        seen.add(ref)
        symbol = entry.get("symbol")
        if symbol is not None and symbol not in SYMBOL_MARKERS:
            raise ChartError("LEGEND_INVALID",
                             f"Unknown legend symbol {symbol!r}.")
    if seen != series_ids:
        raise ChartError(
            "LEGEND_INCOMPLETE",
            "Every plotted series needs exactly one legend entry.",
            {"missing": sorted(series_ids - seen), "unknown": sorted(seen - series_ids)},
        )


def _validate_comparison_endpoint(endpoint, where, series_ids):
    if not isinstance(endpoint, dict):
        raise ChartError("COMPARISON_INVALID", f"{where} must be an object.")
    unknown = set(endpoint) - COMPARISON_ENDPOINT_KEYS
    if unknown:
        raise ChartError("COMPARISON_INVALID",
                         f"{where} has unsupported keys {sorted(unknown)}.",
                         {"location": where, "keys": sorted(unknown)})
    sid = endpoint.get("series")
    if sid not in series_ids:
        raise ChartError(
            "COMPARISON_SERIES_MISMATCH",
            f"{where}.series {sid!r} is not a declared series.",
            {"location": where, "series": sid,
             "series_ids": sorted(series_ids)},
        )
    row = endpoint.get("row")
    if isinstance(row, bool) or not isinstance(row, int) or row < 1:
        raise ChartError(
            "COMPARISON_INVALID",
            f"{where}.row must be a 1-based physical row integer.",
            {"location": where, "row": row},
        )
    return sid, row


def validate_comparisons(comparisons, series_ids):
    """Structural validation of source-bound comparison annotations."""
    if comparisons is None:
        return set()
    if not isinstance(comparisons, list) or not comparisons:
        raise ChartError("COMPARISON_INVALID",
                         "'comparisons' must be a non-empty list when present.")
    ids = set()
    for index, item in enumerate(comparisons):
        where = f"comparisons[{index}]"
        if not isinstance(item, dict):
            raise ChartError("COMPARISON_INVALID", f"{where} must be an object.")
        forbidden = set(item) & COMPARISON_FORBIDDEN_KEYS
        if forbidden:
            raise ChartError(
                "COMPARISON_INFERENCE_FORBIDDEN",
                f"{where} declares {sorted(forbidden)}; comparison annotations "
                "take their label literally from the source and never infer "
                "p-values, stars or a significance threshold.",
                {"location": where, "keys": sorted(forbidden)},
            )
        unknown = set(item) - COMPARISON_KEYS
        if unknown:
            raise ChartError("COMPARISON_INVALID",
                             f"{where} has unsupported keys {sorted(unknown)}.",
                             {"location": where, "keys": sorted(unknown)})
        cid = item.get("id")
        if not isinstance(cid, str) or not cid.strip():
            raise ChartError("COMPARISON_INVALID", f"{where}.id must be a string.")
        if cid in ids:
            raise ChartError("COMPARISON_INVALID",
                             f"Duplicate comparison id {cid!r}.")
        ids.add(cid)
        for side in ("left", "right"):
            if side not in item:
                raise ChartError("COMPARISON_INVALID",
                                 f"{where}.{side} is required.",
                                 {"location": where})
            _validate_comparison_endpoint(item[side], f"{where}.{side}", series_ids)
        label_from = item.get("label_from")
        if not isinstance(label_from, dict):
            raise ChartError("COMPARISON_INVALID",
                             f"{where}.label_from must be an object.",
                             {"location": where})
        unknown = set(label_from) - COMPARISON_LABEL_KEYS
        if unknown:
            raise ChartError("COMPARISON_INVALID",
                             f"{where}.label_from has unsupported keys "
                             f"{sorted(unknown)}.", {"location": where})
        field = label_from.get("field")
        if not isinstance(field, str) or not field.strip():
            raise ChartError("COMPARISON_INVALID",
                             f"{where}.label_from.field must be a name.",
                             {"location": where})
        row = label_from.get("row")
        if isinstance(row, bool) or not isinstance(row, int) or row < 1:
            raise ChartError(
                "COMPARISON_INVALID",
                f"{where}.label_from.row must be a 1-based physical row integer.",
                {"location": where, "row": row},
            )
        if item.get("y_offset") is not None and (
                isinstance(item["y_offset"], bool)
                or not isinstance(item["y_offset"], (int, float))):
            raise ChartError("COMPARISON_INVALID",
                             f"{where}.y_offset must be numeric.",
                             {"location": where})
    return ids


def effective_style(spec):
    style = copy.deepcopy(DEFAULT_STYLE)
    user = spec.get("style") or {}
    if not isinstance(user, dict):
        raise ChartError("STYLE_INVALID", "'style' must be an object.")
    style.update(copy.deepcopy(user))
    family = style.get("font_family")
    if isinstance(family, str):
        family = [family]
    if not isinstance(family, (list, tuple)) or not family:
        family = list(DEFAULT_STYLE["font_family"])
    style["font_family"] = [str(name) for name in family if str(name).strip()]
    if not style["font_family"]:
        style["font_family"] = list(DEFAULT_STYLE["font_family"])
    for key in ("font_size", "figure_width_in", "figure_height_in", "dpi",
                "line_width", "marker_size", "bar_width", "grid_alpha"):
        value = style[key]
        if not isinstance(value, (int, float)) or isinstance(value, bool) or value <= 0:
            raise ChartError("STYLE_INVALID", f"style.{key} must be positive numeric.",
                             {"key": key})
    style["dpi"] = int(style["dpi"])
    formats = style.get("formats") or DEFAULT_STYLE["formats"]
    if not isinstance(formats, list) or not formats:
        raise ChartError("STYLE_INVALID", "style.formats must be a non-empty list.")
    for fmt in formats:
        if fmt not in FORMATS:
            raise ChartError("STYLE_INVALID", f"Unsupported format {fmt!r}.",
                             {"supported": sorted(FORMATS)})
    style["formats"] = list(dict.fromkeys(formats))
    return style


def validate_spec(spec):
    if not isinstance(spec, dict):
        raise ChartError("SPEC_INVALID", "Spec must be a JSON object.")
    _scan_for_inference(spec)
    if str(spec.get("schema_version")) not in SCHEMA_VERSIONS:
        raise ChartError("SPEC_INVALID",
                         f"schema_version must be one of {sorted(SCHEMA_VERSIONS)}.")
    chart = _require(spec, "chart", "SPEC_INVALID", "spec")
    if not isinstance(chart, dict):
        raise ChartError("SPEC_INVALID", "'chart' must be an object.")
    chart_type = chart.get("type")
    if chart_type not in CHART_TYPES:
        raise ChartError(
            "CHART_TYPE_UNSUPPORTED",
            f"chart.type {chart_type!r} is not implemented automatically. See "
            "references/extension_guide.md for a matplotlib extension pattern.",
            {"supported": sorted(CHART_TYPES)},
        )
    title = chart.get("title")
    if not isinstance(title, str) or not title.strip():
        raise ChartError("SPEC_INVALID", "chart.title must be a non-empty string.")
    validate_source(_require(spec, "source", "SPEC_INVALID", "spec"))
    series = _require(spec, "series", "SPEC_INVALID", "spec")
    ids, _names = _validate_series(series)
    validate_axes(spec.get("axes"))
    validate_legend(spec.get("legend"), ids, _names)
    validate_comparisons(spec.get("comparisons"), ids)
    effective_style(spec)
    semantics = spec.get("error_semantics")
    if semantics is not None and not isinstance(semantics, dict):
        raise ChartError("SPEC_INVALID", "'error_semantics' must be an object.")
    if semantics and semantics.get("yerr") == "required":
        for item in series:
            if item.get("yerr") is None:
                raise ChartError(
                    "ERROR_REQUIRED_MISSING",
                    "error_semantics.yerr is 'required' but a series has no yerr "
                    "channel.",
                    {"series": item.get("id")},
                )
    return spec


def _record_change(changes, path, before, after):
    if before != after:
        changes.append({"path": path, "before": before, "after": after})


def merge_design_patch(base, patch):
    """Apply a design-only patch to a deep copy of base.

    Raises PATCH_FORBIDDEN_FIELD if the patch touches source, values, channel
    selection or any non-presentation field.
    """
    if not isinstance(patch, dict):
        raise ChartError("PATCH_INVALID", "Patch must be a JSON object.")
    merged = copy.deepcopy(base)
    changes = []
    for key, value in patch.items():
        if key not in DESIGN_TOP:
            raise ChartError(
                "PATCH_FORBIDDEN_FIELD",
                f"Patch field {key!r} is not a presentation field; revisions may "
                "not change source/binding/value data.",
                {"field": key, "allowed": sorted(DESIGN_TOP)},
            )
        if key == "style":
            if not isinstance(value, dict):
                raise ChartError("PATCH_INVALID", "style patch must be an object.")
            merged.setdefault("style", {})
            for sub, sub_value in value.items():
                _record_change(changes, f"style.{sub}",
                               merged["style"].get(sub), sub_value)
                merged["style"][sub] = copy.deepcopy(sub_value)
        elif key == "legend":
            if not isinstance(value, dict):
                raise ChartError("PATCH_INVALID", "legend patch must be an object.")
            _record_change(changes, "legend", merged.get("legend"), value)
            merged["legend"] = copy.deepcopy(value)
        elif key == "chart":
            if not isinstance(value, dict):
                raise ChartError("PATCH_INVALID", "chart patch must be an object.")
            for sub, sub_value in value.items():
                if sub not in CHART_DESIGN:
                    raise ChartError(
                        "PATCH_FORBIDDEN_FIELD",
                        f"chart.{sub} is not a design-only field; chart type and "
                        "encoding are fixed for a source-preserving revision.",
                        {"field": f"chart.{sub}"},
                    )
                merged.setdefault("chart", {})
                _record_change(changes, f"chart.{sub}",
                               merged["chart"].get(sub), sub_value)
                merged["chart"][sub] = copy.deepcopy(sub_value)
        elif key == "axes":
            if not isinstance(value, dict):
                raise ChartError("PATCH_INVALID", "axes patch must be an object.")
            for axis, axis_value in value.items():
                if axis not in {"x", "y"} or not isinstance(axis_value, dict):
                    raise ChartError("PATCH_INVALID",
                                     "axes patch must be {x:{...}} or {y:{...}}.")
                for sub, sub_value in axis_value.items():
                    if sub not in AXIS_DESIGN:
                        raise ChartError(
                            "PATCH_FORBIDDEN_FIELD",
                            f"axes.{axis}.{sub} is not a design-only field.",
                            {"field": f"axes.{axis}.{sub}"},
                        )
                    merged.setdefault("axes", {}).setdefault(axis, {})
                    _record_change(changes, f"axes.{axis}.{sub}",
                                   merged["axes"][axis].get(sub), sub_value)
                    merged["axes"][axis][sub] = copy.deepcopy(sub_value)
        elif key == "series":
            if not isinstance(value, list):
                raise ChartError("PATCH_INVALID", "series patch must be a list.")
            by_id = {item.get("id"): item for item in merged.get("series", [])}
            for partial in value:
                if not isinstance(partial, dict) or partial.get("id") not in by_id:
                    raise ChartError("PATCH_INVALID",
                                     "series patch entries need a known id.")
                target = by_id[partial["id"]]
                for sub, sub_value in partial.items():
                    if sub == "id":
                        continue
                    if sub not in SERIES_DESIGN:
                        raise ChartError(
                            "PATCH_FORBIDDEN_FIELD",
                            f"series.{partial['id']}.{sub} is not a design-only "
                            "field; binding/data fields cannot be patched.",
                            {"field": f"series.{sub}"},
                        )
                    _record_change(changes, f"series[{partial['id']}].{sub}",
                                   target.get(sub), sub_value)
                    target[sub] = copy.deepcopy(sub_value)
    return merged, changes
