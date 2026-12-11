"""Matplotlib renderer: source-resolved values -> editable, bound figure."""

import json
import os
import struct
from xml.sax.saxutils import escape

from .errors import ChartError
from .source import resolve_comparisons, resolve_series
from .spec import SYMBOL_MARKERS, effective_style, validate_spec
from .util import ensure_dir, label_text, sha256_file
from .verify import artifact_record

SKILL_VERSION = "1.0.0"


def _channel_value(record):
    return record["value"]


def _log_check(scale, values, axis):
    if scale != "log":
        return
    for value in values:
        if not isinstance(value, (int, float)):
            raise ChartError(
                "AXES_INVALID",
                f"axes.{axis} is log but the channel is categorical; use a "
                "numeric channel.",
            )
        if value <= 0:
            raise ChartError(
                "LOG_NONPOSITIVE",
                f"axes.{axis} is log but a plotted value is {value!r} (must be > 0).",
                {"axis": axis, "value": value},
            )


def _log_error_interval_check(scale, observations, errors, axis, series_id):
    """Reject a log-axis error interval whose endpoint is non-positive.

    Errors are explicit, symmetric magnitudes, so the observed interval is
    ``observation ± error``. Matplotlib silently drops (clips) a non-positive
    log endpoint, leaving an interval that still looks plausible. This check
    fails closed before any figure exists; it never converts, clips or infers
    an uncertainty.
    """
    if scale != "log" or errors is None:
        return
    for observation, error in zip(observations, errors):
        center = observation["value"]
        magnitude = error["value"]
        lower = center - magnitude
        upper = center + magnitude
        if lower <= 0 or upper <= 0:
            raise ChartError(
                "LOG_ERROR_INTERVAL_NONPOSITIVE",
                f"axes.{axis} is log but series {series_id!r} observation "
                f"{center!r} ± {magnitude!r} at physical row "
                f"{observation['row']} spans a non-positive endpoint "
                f"({lower!r} to {upper!r}); a log error interval must stay "
                "positive. Supply a source-verified positive interval or use a "
                "linear axis; uncertainty is never clipped or converted.",
                {
                    "axis": axis,
                    "series": series_id,
                    "row": observation["row"],
                    "observation": center,
                    "error": magnitude,
                    "lower": lower,
                    "upper": upper,
                },
            )


def validate_log_axes(spec, resolved):
    """Central-value and error-interval checks for every logarithmic axis.

    Runs before any figure exists so a non-positive log endpoint can never be
    silently clipped by Matplotlib. Central values are checked for all resolved
    series (preserving ``LOG_NONPOSITIVE``); error intervals are checked for
    actually plotted (visible) series only. No value is converted or inferred.
    """
    axes = spec.get("axes") or {}
    x_axis = axes.get("x") or {}
    y_axis = axes.get("y") or {}

    if x_axis.get("scale") == "log":
        for entry in resolved:
            if entry["spec"]["x"].get("type", "number") == "category":
                raise ChartError(
                    "AXES_INVALID",
                    "axes.x cannot be log for a categorical x channel.",
                )
    x_numeric = []
    for entry in resolved:
        if entry["spec"]["x"].get("type", "number") == "number":
            x_numeric.extend(record["value"] for record in entry["x"])
    y_numeric = [record["value"] for entry in resolved for record in entry["y"]]
    _log_check(x_axis.get("scale", "linear"), x_numeric, "x")
    _log_check(y_axis.get("scale", "linear"), y_numeric, "y")

    x_scale = x_axis.get("scale", "linear")
    y_scale = y_axis.get("scale", "linear")
    for entry in resolved:
        if entry["spec"].get("visible", True) is False:
            continue
        series_id = entry["spec"]["id"]
        _log_error_interval_check(
            x_scale, entry["x"], entry["xerr"], "x", series_id)
        _log_error_interval_check(
            y_scale, entry["y"], entry["yerr"], "y", series_id)


def _build_bindings(resolved):
    bindings = []
    series_summary = []
    for entry in resolved:
        item = entry["spec"]
        sid = item["id"]
        count = len(entry["y"])
        series_summary.append({
            "id": sid,
            "name": item.get("name"),
            "symbol": item.get("symbol"),
            "n_points": count,
            "x_field": item["x"]["field"],
            "y_field": item["y"]["field"],
            "yerr_field": (item.get("yerr") or {}).get("field"),
            "xerr_field": (item.get("xerr") or {}).get("field"),
        })
        for index in range(count):
            record = {
                "gid": f"{sid}_p{index}",
                "series": sid,
                "series_name": item.get("name"),
                "point_index": index,
                "x": {
                    "field": item["x"]["field"],
                    "type": item["x"].get("type", "number"),
                    "unit": item["x"].get("unit"),
                    "row": entry["x"][index]["row"],
                    "key": entry["x"][index]["key"],
                    "raw": entry["x"][index]["raw"],
                    "value": _channel_value(entry["x"][index]),
                },
                "y": {
                    "field": item["y"]["field"],
                    "type": item["y"].get("type", "number"),
                    "unit": item["y"].get("unit"),
                    "row": entry["y"][index]["row"],
                    "key": entry["y"][index]["key"],
                    "raw": entry["y"][index]["raw"],
                    "value": _channel_value(entry["y"][index]),
                },
            }
            if entry["yerr"] is not None:
                record["yerr"] = {
                    "field": item["yerr"]["field"],
                    "unit": item["yerr"].get("unit"),
                    "row": entry["yerr"][index]["row"],
                    "raw": entry["yerr"][index]["raw"],
                    "value": _channel_value(entry["yerr"][index]),
                }
            if entry["xerr"] is not None:
                record["xerr"] = {
                    "field": item["xerr"]["field"],
                    "unit": item["xerr"].get("unit"),
                    "row": entry["xerr"][index]["row"],
                    "raw": entry["xerr"][index]["raw"],
                    "value": _channel_value(entry["xerr"][index]),
                }
            bindings.append(record)
    return bindings, series_summary


def _inject_svg_metadata(path, metadata):
    with open(path, "r", encoding="utf-8") as handle:
        content = handle.read()
    anchor = content.find("<svg")
    if anchor < 0:
        raise ChartError("EXPORT_CHECK_FAILED", "SVG has no <svg> root element.")
    end = content.find(">", anchor)
    payload = escape(json.dumps(metadata, ensure_ascii=False, sort_keys=True,
                                separators=(",", ":")))
    block = f'\n<metadata id="source-value-binding">{payload}</metadata>'
    content = content[:end + 1] + block + content[end + 1:]
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(content)


def _png_size(path):
    with open(path, "rb") as handle:
        header = handle.read(24)
    if len(header) < 24 or header[:8] != b"\x89PNG\r\n\x1a\n":
        return None, None
    width, height = struct.unpack(">II", header[16:24])
    return width, height


def _export_checks(paths, title, annotation_labels=None):
    checks = []
    labels = list(annotation_labels or [])
    for fmt, path in paths.items():
        record = artifact_record(path, fmt)
        if fmt == "svg":
            with open(path, "r", encoding="utf-8") as handle:
                content = handle.read()
            record["native_text_present"] = "<text" in content
            record["binding_metadata_present"] = (
                'id="source-value-binding"' in content
            )
            record["title_text_present"] = (
                title in content or escape(title) in content
            )
            record["annotation_count"] = len(labels)
            if labels:
                record["annotation_text_present"] = all(
                    text in content or escape(text) in content for text in labels
                )
        elif fmt == "png":
            width, height = _png_size(path)
            record["pixel_width"] = width
            record["pixel_height"] = height
            record["valid_png_header"] = width is not None
        elif fmt == "pdf":
            with open(path, "rb") as handle:
                head = handle.read(5)
            record["valid_pdf_header"] = head == b"%PDF-"
        checks.append(record)
    return checks


def render_chart(spec, base_dir=None, out_dir=".", formats=None,
                 filename="figure"):
    """Validate, resolve, draw and export. Returns a structured manifest."""
    validate_spec(spec)
    style = effective_style(spec)
    chosen = list(formats or style["formats"])
    for fmt in chosen:
        if fmt not in {"svg", "png", "pdf"}:
            raise ChartError("STYLE_INVALID", f"Unsupported format {fmt!r}.")
    table, resolved = resolve_series(spec, base_dir)
    if not resolved:
        raise ChartError("SERIES_INVALID", "No series to plot.")
    comparisons = resolve_comparisons(spec, table, resolved)

    axes = spec.get("axes") or {}
    x_axis = axes.get("x") or {}
    y_axis = axes.get("y") or {}
    chart_type = "line" if spec["chart"]["type"] == "errorbar" \
        else spec["chart"]["type"]

    # Log-scale checks (central values and observed error intervals) happen
    # before any figure is created.
    validate_log_axes(spec, resolved)

    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.lines import Line2D
    except Exception as exc:
        raise ChartError("MATPLOTLIB_MISSING",
                         "matplotlib is required to render figures.",
                         {"error": f"{type(exc).__name__}: {exc}"})

    plt.rcParams.update({
        "font.family": "sans-serif",
        "font.sans-serif": style["font_family"],
        "font.size": style["font_size"],
        "axes.linewidth": 0.8,
        "axes.unicode_minus": False,
        "svg.fonttype": "none",
        "pdf.fonttype": 42,
        "ps.fonttype": 42,
    })

    warnings = []
    fig, ax = plt.subplots(
        figsize=(style["figure_width_in"], style["figure_height_in"]),
        dpi=style["dpi"],
    )
    fig.patch.set_facecolor(style["background"])
    ax.set_facecolor(style["background"])

    categories = []
    category_index = {}

    def x_positions(entry):
        channel = entry["spec"]["x"]
        if channel.get("type", "number") == "category":
            values = []
            for record in entry["x"]:
                token = str(record["value"])
                if token not in category_index:
                    category_index[token] = len(categories)
                    categories.append(token)
                values.append(category_index[token])
            return values
        return [record["value"] for record in entry["x"]]

    visible = [entry for entry in resolved
               if entry["spec"].get("visible", True) is not False]
    if not visible:
        raise ChartError("SERIES_INVALID", "All series are hidden; nothing to plot.")

    # Actual plotted data coordinates per series, used to anchor annotations.
    plot_x = {}
    plot_y = {}
    plot_yerr = {}

    group_count = len(visible)
    for rank, entry in enumerate(visible):
        item = entry["spec"]
        sid = item["id"]
        color = item.get("color") or "#1f77b4"
        symbol = item.get("symbol", "circle")
        marker = item.get("marker") or SYMBOL_MARKERS[symbol]
        linestyle = item.get("linestyle", "-")
        linewidth = float(item.get("linewidth", style["line_width"]))
        marker_size = float(item.get("marker_size", style["marker_size"]))
        zorder = float(item.get("zorder", 3))
        xs = x_positions(entry)
        ys = [record["value"] for record in entry["y"]]
        yerrs = [record["value"] for record in entry["yerr"]] \
            if entry["yerr"] is not None else None
        xerrs = [record["value"] for record in entry["xerr"]] \
            if entry["xerr"] is not None else None

        if chart_type == "bar":
            width = float(style["bar_width"]) / group_count
            offset = (rank - (group_count - 1) / 2.0) * width
            positions = [position + offset for position in xs]
            bar_plot_x = positions
            bars = ax.bar(
                positions, ys, width=width * 0.92, color=color,
                edgecolor="#222222", linewidth=0.5,
                yerr=yerrs, xerr=xerrs,
                capsize=3 if yerrs is not None or xerrs is not None else 0,
                zorder=zorder, label=None,
            )
            for index, bar in enumerate(bars):
                bar.set_gid(f"{sid}_p{index}")
            plot_x[sid] = bar_plot_x
        else:
            if chart_type in {"line"} and linestyle not in ("", "None", "none", None):
                line, = ax.plot(
                    xs, ys, color=color, linestyle=linestyle,
                    linewidth=linewidth, marker="", zorder=zorder - 1,
                )
                line.set_gid(f"{sid}_line")
            if yerrs is not None or xerrs is not None:
                ax.errorbar(
                    xs, ys, yerr=yerrs, xerr=xerrs, fmt="none",
                    ecolor=color, elinewidth=max(0.6, linewidth * 0.7),
                    capsize=3, zorder=zorder - 1,
                )
            for index, (px, py) in enumerate(zip(xs, ys)):
                point = ax.scatter(
                    [px], [py], s=marker_size * marker_size * 2.0,
                    marker=marker, color=color, edgecolors=color,
                    linewidths=0.4, zorder=zorder,
                )
                point.set_gid(f"{sid}_p{index}")
            plot_x[sid] = xs
        plot_y[sid] = ys
        plot_yerr[sid] = yerrs

    # Legend: either the declared one-to-one mapping or an explicit auto note.
    legend_cfg = spec.get("legend") or {}
    legend_handles = []
    legend_labels = []
    if legend_cfg.get("show", True):
        entries = legend_cfg.get("entries")
        if entries is None:
            entries = [
                {"series": entry["spec"]["id"],
                 "label": entry["spec"].get("name"),
                 "symbol": entry["spec"].get("symbol")}
                for entry in visible
            ]
            warnings.append(
                "Legend entries were not declared; generated from series names. "
                "Declare legend.entries for a reviewable one-to-one key."
            )
        for entry in entries:
            sid = entry["series"]
            if sid not in {item["spec"]["id"] for item in visible}:
                continue
            item = next(x["spec"] for x in visible if x["spec"]["id"] == sid)
            symbol = item.get("symbol", "circle")
            declared = entry.get("symbol")
            if declared is not None and declared != symbol:
                raise ChartError(
                    "LEGEND_SERIES_MISMATCH",
                    f"Legend symbol for {sid!r} contradicts the series symbol.",
                    {"series": sid, "legend": declared, "series_symbol": symbol},
                )
            marker = item.get("marker") or SYMBOL_MARKERS[symbol]
            ls = item.get("linestyle", "-") if chart_type == "line" else "None"
            if ls in ("", "None", "none", None):
                ls = "None"
            legend_handles.append(Line2D(
                [0], [0], color=item.get("color") or "#1f77b4", marker=marker,
                linestyle=ls,
                linewidth=float(item.get("linewidth", style["line_width"])),
                markersize=float(item.get("marker_size", style["marker_size"])),
            ))
            legend_labels.append(str(entry.get("label") or item.get("name")))
        if legend_handles:
            position = legend_cfg.get("position") or style["legend_position"]
            if position not in {
                "best", "upper right", "upper left", "lower right", "lower left",
                "right", "center left", "center right", "lower center",
                "upper center", "center",
            }:
                warnings.append(f"Unknown legend position {position!r}; using 'best'.")
                position = "best"
            frame = legend_cfg.get("frame", style["legend_frame"])
            ax.legend(legend_handles, legend_labels, loc=position,
                      frameon=bool(frame),
                      fontsize=max(1.0, style["font_size"] - 1))

    # Axis labels carry units and log scale explicitly.
    xlabel = label_text(x_axis.get("label"))
    ylabel = label_text(y_axis.get("label"))
    if x_axis.get("scale") == "log":
        xlabel = (xlabel + " [log]").strip()
    if y_axis.get("scale") == "log":
        ylabel = (ylabel + " [log]").strip()
    ax.set_xlabel(xlabel)
    ax.set_ylabel(ylabel)
    if x_axis.get("scale") in {"linear", "log"}:
        ax.set_xscale(x_axis["scale"])
    if y_axis.get("scale") in {"linear", "log"}:
        ax.set_yscale(y_axis["scale"])
    if x_axis.get("min") is not None or x_axis.get("max") is not None:
        ax.set_xlim(left=x_axis.get("min"), right=x_axis.get("max"))
    if y_axis.get("min") is not None or y_axis.get("max") is not None:
        ax.set_ylim(bottom=y_axis.get("min"), top=y_axis.get("max"))

    if categories:
        rotation = style.get("xtick_rotation")
        if rotation is None:
            rotation = x_axis.get("tick_rotation")
        if rotation is None:
            rotation = 30 if max(len(str(c)) for c in categories) > 10 else 0
        ax.set_xticks(range(len(categories)))
        ax.set_xticklabels(categories, rotation=rotation,
                           ha="right" if rotation else "center")

    # Source-bound comparison annotations: an editable bracket plus the literal
    # source label, anchored to the actual plotted points (bar offsets included).
    if comparisons:
        y_scale = y_axis.get("scale", "linear")
        all_y = [value for ys in plot_y.values() for value in ys]
        span = (max(all_y) - min(all_y)) if len(all_y) > 1 else 0.0
        if span <= 0:
            span = abs(max(all_y)) if all_y else 0.0
        if span <= 0:
            span = 1.0
        comparison_color = style.get("comparison_color", "#222222")
        comparison_lw = float(style.get("comparison_linewidth",
                                        max(0.8, style["line_width"] * 0.7)))
        needed_top = None
        for comp in comparisons:
            left = comp["left"]
            right = comp["right"]
            lx = plot_x[left["series"]][left["point_index"]]
            rx = plot_x[right["series"]][right["point_index"]]
            ly = plot_y[left["series"]][left["point_index"]]
            ry = plot_y[right["series"]][right["point_index"]]
            lerr = plot_yerr.get(left["series"])
            rerr = plot_yerr.get(right["series"])
            l_top = ly + (lerr[left["point_index"]] if lerr else 0.0)
            r_top = ry + (rerr[right["point_index"]] if rerr else 0.0)
            top = max(l_top, r_top)
            offset = comp.get("y_offset")
            if y_scale == "log":
                factor = 1.0 + (offset if offset is not None else 0.08)
                if factor <= 1.0:
                    factor = 1.08
                bracket_y = top * factor
                tick = bracket_y * (1.0 - 1.0 / (1.0 + (factor - 1.0) * 0.5))
                label_y = bracket_y * (1.0 + (factor - 1.0) * 0.4)
            else:
                gap = (offset if offset is not None else 0.06) * span
                bracket_y = top + gap
                tick = gap * 0.5
                label_y = bracket_y + gap * 0.35
            bracket, = ax.plot(
                [lx, lx, rx, rx],
                [bracket_y - tick, bracket_y, bracket_y, bracket_y - tick],
                color=comparison_color, linewidth=comparison_lw,
                clip_on=False, zorder=5, solid_capstyle="butt",
            )
            bracket.set_gid(f"annotation_{comp['id']}_bracket")
            label = ax.text(
                (lx + rx) / 2.0, label_y, comp["label"]["text"],
                ha="center", va="bottom", color=comparison_color,
                fontsize=max(1.0, style["font_size"] - 1), clip_on=False,
                zorder=5,
            )
            label.set_gid(f"annotation_{comp['id']}_label")
            if needed_top is None or label_y > needed_top:
                needed_top = label_y
        if needed_top is not None:
            current_top = ax.get_ylim()[1]
            if needed_top > current_top:
                if y_axis.get("max") is not None:
                    plt.close(fig)
                    raise ChartError(
                        "COMPARISON_AXIS_BOUNDS",
                        "The source-bound comparison does not fit within the explicit "
                        "y maximum. Review the authorized axis bounds or omit the annotation.",
                        {"y_max": y_axis["max"], "required_top": needed_top},
                    )
                ax.set_ylim(top=needed_top)

    if style.get("grid", True):
        ax.grid(True, alpha=float(style["grid_alpha"]), linewidth=0.4)
        ax.set_axisbelow(True)

    title = spec["chart"]["title"]
    subtitle = spec["chart"].get("subtitle")
    ax.set_title(title + (f"\n{subtitle}" if subtitle else ""))

    try:
        fig.tight_layout()
    except Exception:
        warnings.append("tight_layout failed; default spacing kept.")

    ensure_dir(out_dir)
    paths = {}
    for fmt in chosen:
        path = os.path.join(out_dir, f"{filename}.{fmt}")
        if fmt == "png":
            # Agg PNG metadata accepts a limited key set.
            export_meta = {"Software": f"source-value-chart {SKILL_VERSION}"}
        else:
            export_meta = {"Title": title,
                           "Creator": f"source-value-chart {SKILL_VERSION}"}
        fig.savefig(path, format=fmt, dpi=style["dpi"], metadata=export_meta)
        paths[fmt] = path

    bindings, series_summary = _build_bindings(resolved)
    metadata = {
        "schema": "source-value-chart/binding@1",
        "skill_version": SKILL_VERSION,
        "chart_type": spec["chart"]["type"],
        "title": title,
        "source": table.summary(),
        "bindings": bindings,
        "comparisons": comparisons,
    }
    annotation_labels = [comp["label"]["text"] for comp in comparisons]
    if "svg" in paths:
        _inject_svg_metadata(paths["svg"], metadata)
    plt.close(fig)

    checks = _export_checks(paths, title, annotation_labels)
    if "svg" in paths:
        svg_check = next(c for c in checks if c["format"] == "svg")
        if not svg_check.get("native_text_present"):
            raise ChartError(
                "EXPORT_CHECK_FAILED",
                "SVG does not contain native text; text may have been outlined.",
            )
        if not svg_check.get("binding_metadata_present"):
            raise ChartError(
                "EXPORT_CHECK_FAILED",
                "SVG binding metadata was not embedded.",
            )
        if comparisons and not svg_check.get("annotation_text_present", True):
            raise ChartError(
                "EXPORT_CHECK_FAILED",
                "Comparison annotation label text was not found as native SVG "
                "text; refusing to present an unbound annotation.",
            )

    return {
        "artifacts": paths,
        "export_checks": checks,
        "bindings": bindings,
        "series_summary": series_summary,
        "table": table.summary(),
        "categories": categories,
        "comparisons": comparisons,
        "warnings": warnings,
        "metadata": metadata,
        "formats": chosen,
    }
