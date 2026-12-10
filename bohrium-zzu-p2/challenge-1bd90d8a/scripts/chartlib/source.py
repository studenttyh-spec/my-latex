"""Load a declared source table and resolve channel selectors to physical rows.

All value coercion is strict: a cell is either a finite number or it is an
error. Nothing is inferred, imputed or read from a figure.
"""

import csv
import io
import math
import os

from .errors import ChartError
from .util import normalize_unit, sha256_bytes, sha256_json


class Table:
    def __init__(self, columns, rows, sha256, kind, path, origin):
        self.columns = columns
        self.rows = rows            # list[dict[str, str | None]]
        self.sha256 = sha256
        self.kind = kind
        self.path = path
        self.origin = origin

    @property
    def n_rows(self):
        return len(self.rows)

    def summary(self):
        return {
            "kind": self.kind,
            "path": self.path,
            "origin": self.origin,
            "sha256": self.sha256,
            "n_rows": self.n_rows,
            "columns": list(self.columns),
        }


def _check_columns(columns, where):
    if not columns:
        raise ChartError("SOURCE_NO_COLUMNS", f"{where} has no columns.")
    cleaned = [str(c) for c in columns]
    if any(not c.strip() for c in cleaned):
        raise ChartError("SOURCE_INVALID", f"{where} has an empty column name.")
    if len(set(cleaned)) != len(cleaned):
        raise ChartError("SOURCE_INVALID", f"{where} has duplicate column names.")
    return cleaned


def _load_csv(source, base_dir):
    path = source["path"]
    if base_dir and not os.path.isabs(path):
        path = os.path.normpath(os.path.join(base_dir, path))
    if not os.path.isfile(path):
        raise ChartError("SOURCE_NOT_FOUND", f"Source CSV not found: {path}",
                         {"path": path})
    with open(path, "rb") as handle:
        raw = handle.read()
    digest = sha256_bytes(raw)
    expected = source.get("sha256")
    if expected and expected.strip().lower() != digest:
        raise ChartError(
            "SOURCE_HASH_MISMATCH",
            "Source file hash does not match the expected provenance hash.",
            {"path": path, "expected": expected.strip().lower(), "actual": digest},
        )
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ChartError("SOURCE_ENCODING_INVALID",
                         f"Source CSV is not UTF-8: {exc}")
    reader = csv.DictReader(io.StringIO(text, newline=""))
    columns = _check_columns(reader.fieldnames or [], f"CSV {path}")
    rows = []
    for index, row in enumerate(reader, start=1):
        if None in row:
            raise ChartError("ROW_WIDTH_MISMATCH",
                             "CSV row has more cells than the header.",
                             {"row": index, "header": columns})
        missing = [c for c in columns if c not in row]
        if missing:
            raise ChartError("ROW_WIDTH_MISMATCH",
                             "CSV row is missing header cells.",
                             {"row": index, "missing": missing})
        rows.append({c: row.get(c) for c in columns})
    return Table(columns, rows, digest, "csv", path, source.get("origin"))


def _load_inline(source):
    columns = _check_columns(source["columns"], "inline source")
    rows = []
    for index, raw_row in enumerate(source["rows"], start=1):
        if len(raw_row) != len(columns):
            raise ChartError("ROW_WIDTH_MISMATCH",
                             "Inline row width does not match columns.",
                             {"row": index})
        rows.append({c: ("" if v is None else str(v))
                     for c, v in zip(columns, raw_row)})
    digest = sha256_json({"columns": columns, "rows": source["rows"]})
    expected = source.get("sha256")
    if expected and expected.strip().lower() != digest:
        raise ChartError(
            "SOURCE_HASH_MISMATCH",
            "Inline table hash does not match the expected provenance hash.",
            {"expected": expected.strip().lower(), "actual": digest},
        )
    return Table(columns, rows, digest, "inline", None, source.get("origin"))


def load_source(source, base_dir=None):
    kind = source.get("kind", "csv")
    if kind == "csv":
        return _load_csv(source, base_dir)
    if kind == "inline":
        return _load_inline(source)
    raise ChartError("SOURCE_KIND_INVALID", f"Unknown source kind {kind!r}.")


def _select_indices(channel, table, where):
    if "rows" in channel and channel["rows"] is not None:
        indices = [r - 1 for r in channel["rows"]]
        selector = "rows"
    elif "keys" in channel and channel["keys"] is not None:
        key_field = channel["key_field"]
        if key_field not in table.columns:
            raise ChartError("FIELD_NOT_FOUND",
                             f"{where}.key_field {key_field!r} is not in source.",
                             {"field": key_field})
        lookup = {}
        for index, row in enumerate(table.rows):
            key = str(row.get(key_field))
            if key in lookup:
                raise ChartError("DUPLICATE_KEY",
                                 f"key_field {key_field!r} has duplicate value "
                                 f"{key!r}; key binding must be unique.",
                                 {"key": key})
            lookup[key] = index
        indices = []
        for key in channel["keys"]:
            token = str(key)
            if token not in lookup:
                raise ChartError("KEY_NOT_FOUND",
                                 f"{where} key {token!r} not found in "
                                 f"{key_field!r}.",
                                 {"key": token, "field": key_field})
            indices.append(lookup[token])
        selector = "keys"
    elif channel.get("all_rows") is True:
        indices = list(range(table.n_rows))
        selector = "all_rows"
    else:
        raise ChartError("CHANNEL_SELECTOR_INVALID",
                         f"{where} has no row selector.")
    for index in indices:
        if index < 0 or index >= table.n_rows:
            raise ChartError(
                "ROW_OUT_OF_RANGE",
                f"{where} selects physical row {index + 1}, but the source has "
                f"{table.n_rows} data rows.",
                {"row": index + 1, "n_rows": table.n_rows},
            )
    return indices, selector


def resolve_channel(channel, table, where):
    """Resolve one channel to records carrying raw cell, physical row and value."""
    field = channel["field"]
    if field not in table.columns:
        raise ChartError("FIELD_NOT_FOUND",
                         f"{where}.field {field!r} is not in the source columns.",
                         {"field": field, "columns": list(table.columns)})
    indices, selector = _select_indices(channel, table, where)
    ctype = channel.get("type", "number")
    records = []
    key_field = channel.get("key_field")
    for index in indices:
        raw = table.rows[index].get(field)
        if raw is None or str(raw).strip() == "":
            raise ChartError(
                "EMPTY_CELL",
                f"{where} has an empty cell at physical row {index + 1} for "
                f"field {field!r}; refusing to impute.",
                {"row": index + 1, "field": field},
            )
        token = str(raw).strip()
        if ctype == "number":
            try:
                value = float(token)
            except ValueError:
                raise ChartError(
                    "NON_NUMERIC_CELL",
                    f"{where} cell {token!r} at physical row {index + 1} of "
                    f"field {field!r} is not numeric.",
                    {"row": index + 1, "field": field, "raw": token},
                )
            if not math.isfinite(value):
                raise ChartError(
                    "NONFINITE_VALUE",
                    f"{where} cell {token!r} at physical row {index + 1} is not "
                    "finite.",
                    {"row": index + 1, "field": field, "raw": token},
                )
        else:
            value = token
        key = None
        if key_field:
            key = str(table.rows[index].get(key_field))
        records.append({
            "row": index + 1,
            "selector": selector,
            "key": key,
            "raw": token,
            "value": value,
        })
    expected = channel.get("expected")
    if expected is not None:
        atol = float(channel.get("atol", 0.0))
        rtol = float(channel.get("rtol", 0.0))
        if len(expected) != len(records):
            raise ChartError("CHANNEL_EXPECTED_INVALID",
                             f"{where}.expected length does not match records.",
                             {"expected": len(expected), "records": len(records)})
        for record, want in zip(records, expected):
            actual = record["value"]
            if ctype == "number":
                try:
                    want_num = float(want)
                except (TypeError, ValueError):
                    raise ChartError("CHANNEL_EXPECTED_INVALID",
                                     f"{where}.expected contains non-numeric value.")
                ok = abs(actual - want_num) <= atol + rtol * abs(want_num)
            else:
                ok = actual == str(want)
            if not ok:
                raise ChartError(
                    "EXPECTED_VALUE_MISMATCH",
                    f"{where} physical row {record['row']} field {field!r} is "
                    f"{actual!r} but the spec expected {want!r}.",
                    {"row": record["row"], "field": field,
                     "actual": actual, "expected": want},
                )
    return records


def _check_observation_rows(first, second, first_name, second_name, series_id):
    for index, (left, right) in enumerate(zip(first, second), 1):
        if left["row"] == right["row"]:
            continue
        raise ChartError(
            "OBSERVATION_ROW_MISMATCH",
            f"Series {series_id!r} point {index}: {first_name} uses source row "
            f"{left['row']} but {second_name} uses {right['row']}. "
            "Select the same observations in the same order.",
            {"series": series_id, "point": index, "first_channel": first_name,
             "first_row": left["row"], "second_channel": second_name,
             "second_row": right["row"]},
        )


def _check_error_unit(series, axis):
    error_axis = axis + "err"
    unit = series[axis].get("unit")
    error_unit = series[error_axis].get("unit")
    if not unit or not error_unit:
        return
    unit_label = normalize_unit(unit)
    error_label = normalize_unit(error_unit)
    if unit_label != error_label:
        raise ChartError(
            "ERROR_UNIT_MISMATCH",
            f"Series {series['id']!r} specifies {unit!r} for {axis} but "
            f"{error_unit!r} for {error_axis}. Supply a source-verified "
            "uncertainty column in the observation's units.",
            {"series": series["id"], "data_channel": axis, "unit": unit,
             "error_channel": error_axis, "error_unit": error_unit},
        )


def resolve_series(spec, base_dir=None):
    """Resolve every series channel, enforcing lengths and error semantics."""
    table = load_source(spec["source"], base_dir)
    results = []
    for item in spec["series"]:
        sid = item["id"]
        x = resolve_channel(item["x"], table, f"series[{sid}].x")
        y = resolve_channel(item["y"], table, f"series[{sid}].y")
        yerr = None
        xerr = None
        if item.get("yerr") is not None:
            yerr = resolve_channel(item["yerr"], table, f"series[{sid}].yerr")
            if len(yerr) != len(y):
                raise ChartError(
                    "LENGTH_MISMATCH",
                    f"series[{sid}] y and yerr select different numbers of rows.",
                    {"y": len(y), "yerr": len(yerr)},
                )
            for record in yerr:
                if record["value"] < 0:
                    raise ChartError(
                        "NEGATIVE_ERROR",
                        f"series[{sid}] yerr is negative at physical row "
                        f"{record['row']}; error magnitudes must be explicit and "
                        "non-negative.",
                        {"row": record["row"], "value": record["value"]},
                    )
        if item.get("xerr") is not None:
            xerr = resolve_channel(item["xerr"], table, f"series[{sid}].xerr")
            if len(xerr) != len(x):
                raise ChartError(
                    "LENGTH_MISMATCH",
                    f"series[{sid}] x and xerr select different numbers of rows.",
                    {"x": len(x), "xerr": len(xerr)},
                )
            for record in xerr:
                if record["value"] < 0:
                    raise ChartError(
                        "NEGATIVE_ERROR",
                        f"series[{sid}] xerr is negative at physical row "
                        f"{record['row']}.",
                        {"row": record["row"], "value": record["value"]},
                    )
        if len(x) != len(y):
            raise ChartError(
                "LENGTH_MISMATCH",
                f"series[{sid}] x and y select different numbers of rows.",
                {"x": len(x), "y": len(y)},
            )
        _check_observation_rows(x, y, "x", "y", sid)
        if yerr is not None:
            _check_observation_rows(y, yerr, "y", "yerr", sid)
            _check_error_unit(item, "y")
        if xerr is not None:
            _check_observation_rows(x, xerr, "x", "xerr", sid)
            _check_error_unit(item, "x")
        results.append({
            "spec": item, "x": x, "y": y, "yerr": yerr, "xerr": xerr,
        })
    return table, results


def _find_point(entry, row):
    for index, record in enumerate(entry["y"]):
        if record["row"] == row:
            return index
    return None


def _resolve_comparison_endpoint(endpoint, series_map, where):
    """Bind one comparison endpoint to an actual plotted observation."""
    sid = endpoint["series"]
    row = endpoint["row"]
    entry = series_map.get(sid)
    if entry is None:
        raise ChartError(
            "COMPARISON_SERIES_MISMATCH",
            f"{where} references unknown series {sid!r}.",
            {"location": where, "series": sid,
             "series_ids": sorted(series_map)},
        )
    if entry["spec"].get("visible", True) is False:
        raise ChartError(
            "COMPARISON_ENDPOINT_NOT_PLOTTED",
            f"{where} references hidden series {sid!r}; only plotted "
            "observations can be annotated.",
            {"location": where, "series": sid, "row": row},
        )
    point_index = _find_point(entry, row)
    if point_index is None:
        raise ChartError(
            "COMPARISON_ENDPOINT_NOT_PLOTTED",
            f"{where} references {sid!r} physical row {row}, but that series "
            "does not select that observation.",
            {"location": where, "series": sid, "row": row,
             "plotted_rows": [record["row"] for record in entry["y"]]},
        )
    xrec = entry["x"][point_index]
    yrec = entry["y"][point_index]
    return {
        "series": sid,
        "series_name": entry["spec"].get("name"),
        "row": row,
        "point_index": point_index,
        "x": {"field": entry["spec"]["x"]["field"], "row": xrec["row"],
              "key": xrec["key"], "raw": xrec["raw"], "value": xrec["value"]},
        "y": {"field": entry["spec"]["y"]["field"], "row": yrec["row"],
              "key": yrec["key"], "raw": yrec["raw"], "value": yrec["value"]},
    }


def _resolve_comparison_label(label_from, table, where):
    """Read the literal annotation label from the actual source table."""
    field = label_from["field"]
    if field not in table.columns:
        raise ChartError(
            "COMPARISON_LABEL_FIELD_NOT_FOUND",
            f"{where}.field {field!r} is not in the source columns.",
            {"location": where, "field": field,
             "columns": list(table.columns)},
        )
    row = label_from["row"]
    if row < 1 or row > table.n_rows:
        raise ChartError(
            "COMPARISON_LABEL_ROW_OUT_OF_RANGE",
            f"{where}.row {row} is outside the source (1..{table.n_rows}).",
            {"location": where, "row": row, "n_rows": table.n_rows},
        )
    raw = table.rows[row - 1].get(field)
    text = "" if raw is None else str(raw).strip()
    if not text:
        raise ChartError(
            "COMPARISON_LABEL_EMPTY",
            f"{where} source cell {field!r} at physical row {row} is empty; "
            "the label is taken literally from the source.",
            {"location": where, "field": field, "row": row},
        )
    return {"field": field, "row": row,
            "raw": "" if raw is None else str(raw), "text": text}


def resolve_comparisons(spec, table, resolved):
    """Bind every comparison endpoint/label to real source observations."""
    comparisons = spec.get("comparisons")
    if not comparisons:
        return []
    series_map = {entry["spec"]["id"]: entry for entry in resolved}
    records = []
    for item in comparisons:
        cid = item["id"]
        left = _resolve_comparison_endpoint(
            item["left"], series_map, f"comparison[{cid}].left")
        right = _resolve_comparison_endpoint(
            item["right"], series_map, f"comparison[{cid}].right")
        label = _resolve_comparison_label(
            item["label_from"], table, f"comparison[{cid}].label_from")
        record = {"id": cid, "left": left, "right": right, "label": label}
        if item.get("y_offset") is not None:
            record["y_offset"] = float(item["y_offset"])
        records.append(record)
    return records
