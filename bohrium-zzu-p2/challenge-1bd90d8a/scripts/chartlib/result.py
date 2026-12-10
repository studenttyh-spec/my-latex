"""Assemble the honest, reviewable result.json document."""

import datetime
import os

from .util import sha256_file, write_json

SKILL_NAME = "source-value-chart"
SKILL_VERSION = "1.0.0"

LIMITS = [
    "Automatic scope is line/bar/scatter/error-bar with linear or log axes.",
    "Heatmaps, box/violin, contours, multi-panel composites, significance "
    "annotations and asymmetric errors require the documented matplotlib "
    "extension.",
    "Artifacts are only produced when every selected cell, field, row, error "
    "column, hash and provenance entry validates.",
    "Native-text and changed-pixel checks are structural checks, not scientific "
    "correctness or journal-compliance certificates.",
    "Shipped examples are synthetic and are not real measurements.",
]


def _now():
    return datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")


def _artifact_map(manifest):
    return {fmt: os.path.abspath(path)
            for fmt, path in manifest.get("artifacts", {}).items()}


def assemble_render(spec, manifest, mode="render", case_id=None,
                    binding_path=None):
    result = {
        "skill": SKILL_NAME,
        "skill_version": SKILL_VERSION,
        "status": "ok",
        "mode": mode,
        "case_id": case_id if case_id is not None else spec.get("case_id"),
        "generated_utc": _now(),
        "chart": {
            "type": spec["chart"]["type"],
            "title": spec["chart"]["title"],
            "subtitle": spec["chart"].get("subtitle"),
        },
        "source": manifest["table"],
        "artifacts": _artifact_map(manifest),
        "export_checks": manifest["export_checks"],
        "bindings": manifest["bindings"],
        "source_rows_used": sorted({point["y"]["row"] for point in manifest["bindings"]}),
        "series": manifest["series_summary"],
        "categories": manifest.get("categories", []),
        "comparisons": manifest.get("comparisons", []),
        "warnings": manifest.get("warnings", []),
        "uncertainty": [],
        "limits": list(LIMITS),
    }
    if binding_path:
        result["artifacts"]["binding"] = os.path.abspath(binding_path)
    return result


def assemble_error(mode, error, case_id=None, spec=None, extra=None):
    source = None
    if spec and isinstance(spec.get("source"), dict):
        source = {
            "kind": spec["source"].get("kind", "csv"),
            "path": spec["source"].get("path"),
            "origin": spec["source"].get("origin"),
        }
    result = {
        "skill": SKILL_NAME,
        "skill_version": SKILL_VERSION,
        "status": "error",
        "mode": mode,
        "case_id": case_id if case_id is not None else (
            spec.get("case_id") if isinstance(spec, dict) else None),
        "generated_utc": _now(),
        "error": error.to_dict(),
        "source": source,
        "artifacts": {},
        "bindings": [],
        "warnings": [],
        "uncertainty": [],
        "limits": list(LIMITS),
    }
    if extra:
        result.update(extra)
    return result


def attach_case_context(result, case, case_path, task_path):
    """Echo the real case contract and record the exact keys/task actually used."""
    if isinstance(case, dict):
        contract = case.get("output_contract")
        if isinstance(contract, dict):
            result["output_contract"] = contract
            artifacts = result.get("artifacts", {})
            aliases = {
                "editable_source": artifacts.get("svg"),
                "source_svg": artifacts.get("svg"),
                "export_svg": artifacts.get("svg"),
                "export_png": artifacts.get("png"),
                "preview_png": artifacts.get("png"),
                "export_pdf": artifacts.get("pdf"),
                "source_data_mapping": result.get("bindings"),
                "binding_manifest": artifacts.get("binding"),
                "render_spec": (result.get("spec_used") or {}).get("path"),
                "source_version": (result.get("source") or {}).get("sha256"),
            }
            for key in contract:
                result.setdefault(key, aliases.get(key))
            missing = [key for key in contract if result.get(key) is None]
            if missing:
                result["unresolved_contract_fields"] = missing
                result.setdefault("uncertainty", []).append(
                    "Needs case-specific evidence or completion: " + ", ".join(missing)
                )
                if result.get("status") == "ok":
                    result["status"] = "partial"
        result["case_keys"] = sorted(case.keys())
        result["case_file"] = os.path.abspath(case_path)
        try:
            result["case_file_sha256"] = sha256_file(case_path)
        except OSError:
            result["case_file_sha256"] = None
    if task_path and os.path.isfile(task_path):
        result["task"] = {
            "path": os.path.abspath(task_path),
            "sha256": sha256_file(task_path),
        }
    return result


def write_result(out_dir, result):
    path = os.path.join(out_dir, "result.json")
    write_json(path, result)
    return path
