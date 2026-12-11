#!/usr/bin/env python3
"""CLI for the source-value-chart Skill.

Commands:
  inspect   read a real source table and report its columns/rows (no invention)
  validate  validate a spec and resolve every selected cell
  render    render SVG/PNG/PDF plus binding.json and result.json
  revise    apply a design-only patch and prove value invariants
  run-case  runtime entry: read case.json + task.md, render to /app/output
"""

import argparse
import json
import os
import shutil
import sys
import tempfile
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from chartlib.errors import ChartError
from chartlib.render import render_chart, validate_log_axes
from chartlib.result import (
    SKILL_NAME,
    SKILL_VERSION,
    assemble_error,
    assemble_render,
    attach_case_context,
    write_result,
)
from chartlib.source import load_source, resolve_comparisons, resolve_series
from chartlib.spec import (
    effective_style,
    load_json,
    merge_design_patch,
    validate_spec,
)
from chartlib.util import ensure_dir, normalize_unit, sha256_file, write_json
from chartlib.verify import (
    compare_signatures,
    png_design_delta,
    signature_hash,
    value_signature,
)

BINDING_SCHEMA = "source-value-chart/binding@1"


def _base_dir_for(spec_path, spec):
    source = spec.get("source") if isinstance(spec, dict) else None
    if isinstance(source, dict) and source.get("base_dir"):
        return os.path.abspath(source["base_dir"])
    return os.path.dirname(os.path.abspath(spec_path))


def _normalize_unit(value):
    """Normalize a unit the same way the source-level error-unit check does.

    Micro-prefix glyph variants are unified and explicit multiplication glyphs
    (``·``, ``⋅``, ``×``, ``*`` ...) are treated as whitespace, so
    ``"uOhm cm"``, ``"uOhm·cm"`` and ``"uOhm  cm"`` compare equal. Letter case
    and real unit scales are preserved, so ``"m"`` and ``"M"`` or ``"eV"`` and
    ``"EV"`` stay a genuine mismatch. This reuses the shared normalizer's
    semantics rather than inventing a conversion.
    """
    return normalize_unit(value)


def _explicit_unit(value):
    """Return a normalized unit only when one was explicitly declared."""
    if not isinstance(value, str):
        return None
    normalized = _normalize_unit(value)
    return normalized or None


def _axis_label_unit(spec, axis):
    axis_spec = (spec.get("axes") or {}).get(axis) or {}
    label = axis_spec.get("label")
    return label.get("unit") if isinstance(label, dict) else None


def _check_axis_units(spec):
    """Check declared units on each shared numeric axis before reading values."""
    for axis in ("x", "y"):
        label_unit = _axis_label_unit(spec, axis)
        reference = _explicit_unit(label_unit)
        reference_desc = f"axes.{axis}.label.unit"
        for series in spec["series"]:
            if series[axis].get("type", "number") != "number":
                continue
            observation_unit = _explicit_unit(series[axis].get("unit"))
            for channel in (axis, axis + "err"):
                original = (series.get(channel) or {}).get("unit")
                unit = _explicit_unit(original)
                if unit is None:
                    continue
                # The source resolver reports the more specific error-unit mismatch.
                if channel != axis and observation_unit and unit != observation_unit:
                    continue
                if reference is None:
                    reference = unit
                    reference_desc = f"series {series['id']!r}, channel {channel}"
                    continue
                if unit != reference:
                    raise ChartError(
                        "AXIS_UNIT_MISMATCH",
                        f"Series {series['id']!r}, channel {channel} declares "
                        f"{original!r} but {reference_desc} declares {reference!r}. "
                        "Normalize the data units before plotting.",
                        {"case_id": spec.get("case_id"), "axis": axis,
                         "series": series["id"], "channel": channel,
                         "channel_unit": original, "reference": reference_desc,
                         "reference_unit": reference, "axis_label_unit": label_unit},
                    )


def _check_revised_axis_units(base, revised):
    for axis in ("x", "y"):
        original = _explicit_unit(_axis_label_unit(base, axis))
        changed = _explicit_unit(_axis_label_unit(revised, axis))
        if original and changed and changed != original:
            raise ChartError(
                "AXIS_UNIT_MISMATCH",
                f"The design patch relabels {axis} from {original!r} to "
                f"{changed!r} without changing source values.",
                {"case_id": base.get("case_id"), "axis": axis,
                 "original_unit": original, "changed_unit": changed},
            )


def _validate_spec_and_units(spec):
    """Validate structure and then axis/unit honesty before any artifact."""
    validate_spec(spec)
    _check_axis_units(spec)


def _parse_formats(value):
    if not value:
        return None
    formats = [part.strip() for part in value.split(",") if part.strip()]
    return formats or None


def _write_binding(out_dir, manifest, spec):
    payload = {
        "schema": BINDING_SCHEMA,
        "skill_version": SKILL_VERSION,
        "chart_type": spec["chart"]["type"],
        "source": manifest["table"],
        "series": manifest["series_summary"],
        "categories": manifest.get("categories", []),
        "bindings": manifest["bindings"],
        "comparisons": manifest.get("comparisons", []),
    }
    path = os.path.join(out_dir, "binding.json")
    write_json(path, payload)
    return path


def _print(obj):
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def cmd_inspect(args):
    try:
        if args.spec:
            spec = load_json(args.spec)
            source = spec.get("source", {})
            base_dir = _base_dir_for(args.spec, spec)
        else:
            if not args.source:
                raise ChartError("INSPECT_INVALID",
                                 "Provide --spec or --source.")
            source = {"kind": "csv", "path": args.source,
                      "origin": f"inspect {args.source}"}
            base_dir = os.getcwd()
        table = load_source(source, base_dir)
        limit = max(1, int(args.limit))
        rows = []
        for index in range(min(limit, table.n_rows)):
            rows.append({
                "physical_row": index + 1,
                "values": table.rows[index],
            })
        _print({
            "kind": table.kind,
            "path": table.path,
            "origin": table.origin,
            "sha256": table.sha256,
            "n_rows": table.n_rows,
            "columns": list(table.columns),
            "sample_rows": rows,
            "note": "physical_row is 1-based over data rows, header excluded.",
        })
        return 0
    except ChartError as error:
        _print({"status": "error", "error": error.to_dict()})
        return 2


def cmd_validate(args):
    try:
        spec = load_json(args.spec)
        _validate_spec_and_units(spec)
        base_dir = _base_dir_for(args.spec, spec)
        table, resolved = resolve_series(spec, base_dir)
        validate_log_axes(spec, resolved)
        comparisons = resolve_comparisons(spec, table, resolved)
        counts = [
            {"series": entry["spec"]["id"], "n_points": len(entry["y"]),
             "has_yerr": entry["yerr"] is not None,
             "has_xerr": entry["xerr"] is not None}
            for entry in resolved
        ]
        _print({
            "status": "ok",
            "chart_type": spec["chart"]["type"],
            "source": table.summary(),
            "series": counts,
            "comparisons": [
                {"id": comp["id"],
                 "left": {"series": comp["left"]["series"],
                          "row": comp["left"]["row"]},
                 "right": {"series": comp["right"]["series"],
                           "row": comp["right"]["row"]},
                 "label": comp["label"]}
                for comp in comparisons
            ],
            "formats": effective_style(spec)["formats"],
        })
        return 0
    except ChartError as error:
        _print({"status": "error", "error": error.to_dict()})
        return 2


def _render_to(spec, spec_path, out_dir, args):
    _validate_spec_and_units(spec)
    base_dir = _base_dir_for(spec_path, spec)
    formats = _parse_formats(args.formats)
    manifest = render_chart(spec, base_dir, out_dir, formats=formats,
                            filename=args.filename)
    binding_path = _write_binding(out_dir, manifest, spec)
    result = assemble_render(
        spec, manifest, mode=args._mode,
        case_id=spec.get("case_id"), binding_path=binding_path,
    )
    write_result(out_dir, result)
    return result


def cmd_render(args):
    ensure_dir(args.out)
    spec = None
    try:
        spec = load_json(args.spec)
        result = _render_to(spec, args.spec, args.out, args)
        _print({
            "status": "ok",
            "mode": "render",
            "artifacts": result["artifacts"],
            "n_points": len(result["bindings"]),
            "source_sha256": result["source"]["sha256"],
        })
        return 0
    except ChartError as error:
        result = assemble_error("render", error, spec=spec)
        write_result(args.out, result)
        _print({"status": "error", "error": error.to_dict()})
        return 2
    except Exception as exc:  # never fake success on an unexpected failure
        wrapped = ChartError("UNEXPECTED_ERROR", str(exc),
                             {"traceback": traceback.format_exc()})
        result = assemble_error("render", wrapped, spec=spec)
        write_result(args.out, result)
        _print({"status": "error", "error": wrapped.to_dict()})
        return 2


def cmd_revise(args):
    ensure_dir(args.out)
    base_spec = None
    case = None
    try:
        case = load_json(args.case, "case") if args.case else None
        if case is not None and not isinstance(case, dict):
            raise ChartError("CASE_INVALID", "The case must be a JSON object.")
        base_spec = load_json(args.base)
        patch = load_json(args.patch, "patch")
        merged, changes = merge_design_patch(base_spec, patch)
        _validate_spec_and_units(base_spec)
        _validate_spec_and_units(merged)
        _check_revised_axis_units(base_spec, merged)
        base_dir = _case_source_dir(base_spec, args.base, args.case, args.source_dir)
        _, base_resolved = resolve_series(base_spec, base_dir)
        _, merged_resolved = resolve_series(merged, base_dir)
        before = value_signature(base_resolved)
        after = value_signature(merged_resolved)
        diffs = compare_signatures(before, after)
        if diffs:
            raise ChartError(
                "VALUE_INVARIANT_VIOLATION",
                "The design patch changed source-resolved values; revisions must "
                "leave every x/y/error value unchanged.",
                {"differences": diffs},
            )

        work = tempfile.mkdtemp(prefix="svc-revise-")
        try:
            base_manifest = render_chart(
                base_spec, base_dir, work, formats=["png"], filename="base")
            manifest = render_chart(
                merged, base_dir, args.out,
                formats=_parse_formats(args.formats), filename=args.filename)
            revision_png = manifest["artifacts"].get("png")
            if revision_png is None:
                preview = render_chart(
                    merged, base_dir, work, formats=["png"], filename="revision")
                revision_png = preview["artifacts"]["png"]
            delta = png_design_delta(base_manifest["artifacts"]["png"], revision_png)
        finally:
            shutil.rmtree(work, ignore_errors=True)

        binding_path = _write_binding(args.out, manifest, merged)
        result = assemble_render(
            merged, manifest, mode="revise",
            case_id=merged.get("case_id"), binding_path=binding_path,
        )
        result["revision"] = {
            "base_spec": os.path.abspath(args.base),
            "base_spec_sha256": sha256_file(args.base),
            "patch": os.path.abspath(args.patch),
            "patch_sha256": sha256_file(args.patch),
            "changes": changes,
            "value_invariants": {
                "before_sha256": signature_hash(before),
                "after_sha256": signature_hash(after),
                "equal": True,
                "n_series": len(before),
                "n_points": len(result["bindings"]),
                "note": "Every x/y/error value and physical row is identical "
                        "before and after the design-only patch.",
            },
            "design_delta": delta,
            "verification": {
                "value_invariants": "pass",
                "exports_present": "pass",
                "minimal_change_heuristic": (
                    delta.get("changed_pixel_fraction")
                    if delta.get("computed") else None
                ),
                "honesty_note": "Automated checks cover values, bindings, exports "
                                "and a pixel-delta heuristic. Visual and "
                                "journal-style review remain human/LLM-judge work.",
            },
        }
        if case is not None:
            replay_path = os.path.join(args.out, "spec_used.json")
            write_json(replay_path, merged)
            result["spec_used"] = {"path": replay_path, "sha256": sha256_file(replay_path)}
            result["source"]["resolved_base_dir"] = base_dir
            result["case_id"] = case.get("case_id") or case.get("id") or result["case_id"]
            attach_case_context(result, case, args.case, args.task)
        write_result(args.out, result)
        _print({
            "status": result["status"],
            "mode": "revise",
            "changes": changes,
            "value_invariants_equal": True,
            "design_delta": delta,
            "artifacts": result["artifacts"],
        })
        return 0 if result["status"] == "ok" else 1
    except ChartError as error:
        result = assemble_error("revise", error, spec=base_spec,
                                case_id=(case or {}).get("case_id") if isinstance(case, dict) else None)
        if isinstance(case, dict):
            attach_case_context(result, case, args.case, args.task)
        write_result(args.out, result)
        _print({"status": "error", "error": error.to_dict()})
        return 2
    except Exception as exc:
        wrapped = ChartError("UNEXPECTED_ERROR", str(exc),
                             {"traceback": traceback.format_exc()})
        result = assemble_error("revise", wrapped, spec=base_spec,
                                case_id=(case or {}).get("case_id") if isinstance(case, dict) else None)
        if isinstance(case, dict):
            attach_case_context(result, case, args.case, args.task)
        write_result(args.out, result)
        _print({"status": "error", "error": wrapped.to_dict()})
        return 2


def _resolve_case_spec(case, case_dir, explicit_spec):
    if explicit_spec:
        return load_json(explicit_spec), os.path.abspath(explicit_spec)
    if "chart_spec" in case:
        spec = case["chart_spec"]
        if not isinstance(spec, dict):
            raise ChartError("NO_CHART_SPEC", "case.chart_spec must be an object.")
        return spec, None
    for key in ("spec_file", "spec_path"):
        if key in case:
            path = case[key]
            if not os.path.isabs(path):
                path = os.path.join(case_dir, path)
            return load_json(path), os.path.abspath(path)
    raise ChartError(
        "NO_CHART_SPEC",
        "case.json has no chart_spec/spec_file and no --spec was supplied. "
        "Inspect the real source, build an independent spec, then re-run.",
        {"case_keys": sorted(case.keys())},
    )


def _case_source_dir(spec, spec_path, case_path, source_dir):
    """Find a real CSV next to the authoring spec or the supplied case."""
    if source_dir:
        return os.path.abspath(source_dir)
    case_dir = os.path.dirname(os.path.abspath(case_path)) if case_path else None
    spec_dir = _base_dir_for(spec_path, spec) if spec_path else case_dir
    source = spec.get("source", {})
    path = source.get("path") if isinstance(source, dict) else None
    if (case_dir and spec_dir != case_dir and isinstance(path, str)
            and not os.path.isabs(path) and not os.path.isfile(os.path.join(spec_dir, path))):
        return case_dir
    return spec_dir or os.getcwd()


def cmd_run_case(args):
    ensure_dir(args.out)
    ensure_dir(args.work)
    case = None
    spec = None
    try:
        case = load_json(args.case, "case")
        case_dir = os.path.dirname(os.path.abspath(args.case))
        task_path = args.task
        if not task_path and isinstance(case.get("task"), str):
            candidate = case["task"]
            task_path = candidate if os.path.isabs(candidate) \
                else os.path.join(case_dir, candidate)
        spec, spec_path = _resolve_case_spec(case, case_dir, args.spec)

        source = spec.setdefault("source", {})
        if not isinstance(source, dict):
            raise ChartError("SOURCE_INVALID", "spec.source must be an object.")
        if not source.get("origin"):
            # Factual provenance only; never invented scientific content.
            source["origin"] = (
                f"case file {os.path.abspath(args.case)}; source "
                f"{source.get('path') or 'inline table'}"
            )
        base_dir = _case_source_dir(spec, spec_path, args.case, args.source_dir)

        _validate_spec_and_units(spec)

        resolved_spec_path = os.path.join(args.out, "spec_used.json")
        write_json(resolved_spec_path, spec)

        manifest = render_chart(
            spec, base_dir, args.out,
            formats=_parse_formats(args.formats), filename=args.filename)
        binding_path = _write_binding(args.out, manifest, spec)
        result = assemble_render(
            spec, manifest, mode="generate",
            case_id=case.get("case_id") or case.get("id"),
            binding_path=binding_path,
        )
        result["source"]["resolved_base_dir"] = base_dir
        result["spec_used"] = {
            "path": resolved_spec_path,
            "sha256": sha256_file(resolved_spec_path),
        }
        result["source_rows_used"] = sorted({point["y"]["row"] for point in result["bindings"]})
        attach_case_context(result, case, args.case, task_path)
        write_result(args.out, result)
        _print({
            "status": result["status"],
            "case_id": result.get("case_id"),
            "artifacts": result["artifacts"],
            "n_points": len(result["bindings"]),
            "case_keys": result.get("case_keys"),
            "unresolved_contract_fields": result.get("unresolved_contract_fields", []),
        })
        return 0 if result["status"] == "ok" else 1
    except ChartError as error:
        result = assemble_error("generate", error, spec=spec,
                                case_id=(case or {}).get("case_id"))
        if isinstance(case, dict):
            try:
                attach_case_context(result, case, args.case, args.task)
            except Exception:
                pass
        write_result(args.out, result)
        _print({"status": "error", "error": error.to_dict()})
        return 2
    except Exception as exc:
        wrapped = ChartError("UNEXPECTED_ERROR", str(exc),
                             {"traceback": traceback.format_exc()})
        result = assemble_error("generate", wrapped, spec=spec,
                                case_id=(case or {}).get("case_id"))
        write_result(args.out, result)
        _print({"status": "error", "error": wrapped.to_dict()})
        return 2


def build_parser():
    parser = argparse.ArgumentParser(
        prog="chart_skill",
        description="Source-value scientific chart generation and revision.",
    )
    parser.add_argument("--version", action="version",
                        version=f"{SKILL_NAME} {SKILL_VERSION}")
    sub = parser.add_subparsers(dest="command", required=True)

    inspect = sub.add_parser("inspect", help="inspect a real source table")
    inspect.add_argument("--source")
    inspect.add_argument("--spec")
    inspect.add_argument("--limit", default=20)
    inspect.set_defaults(func=cmd_inspect)

    validate = sub.add_parser("validate", help="validate spec and resolve cells")
    validate.add_argument("--spec", required=True)
    validate.set_defaults(func=cmd_validate)

    render = sub.add_parser("render", help="render a spec")
    render.add_argument("--spec", required=True)
    render.add_argument("--out", required=True)
    render.add_argument("--formats", default=None,
                        help="comma list of svg,png,pdf")
    render.add_argument("--filename", default="figure")
    render.set_defaults(func=cmd_render, _mode="render")

    revise = sub.add_parser("revise", help="design-only revision with invariants")
    revise.add_argument("--base", required=True)
    revise.add_argument("--patch", required=True)
    revise.add_argument("--out", required=True)
    revise.add_argument("--formats", default=None)
    revise.add_argument("--filename", default="figure")
    revise.add_argument("--case", help="attach the real case contract without regenerating")
    revise.add_argument("--task", help="actual case task Markdown")
    revise.add_argument("--source-dir", help="explicit base for relative source paths")
    revise.set_defaults(func=cmd_revise, _mode="revise")

    run_case = sub.add_parser("run-case", help="run a real case into /app/output")
    run_case.add_argument("--case", required=True)
    run_case.add_argument("--task", default=None)
    run_case.add_argument("--spec", default=None)
    run_case.add_argument("--work", default="/app/work")
    run_case.add_argument("--out", default="/app/output")
    run_case.add_argument("--source-dir", default=None)
    run_case.add_argument("--formats", default=None)
    run_case.add_argument("--filename", default="figure")
    run_case.set_defaults(func=cmd_run_case, _mode="generate")

    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
