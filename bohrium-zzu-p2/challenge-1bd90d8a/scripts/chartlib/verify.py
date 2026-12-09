"""Verification helpers: value signatures, hash checks, honest PNG delta."""

import json

from .errors import ChartError
from .util import sha256_json, sha256_file


def value_signature(resolved):
    """Canonical per-series values used to prove a revision changed no data."""
    signature = []
    for entry in resolved:
        item = entry["spec"]
        block = {
            "series": item["id"],
            "x": [record["value"] for record in entry["x"]],
            "y": [record["value"] for record in entry["y"]],
            "x_rows": [record["row"] for record in entry["x"]],
            "y_rows": [record["row"] for record in entry["y"]],
        }
        if entry["yerr"] is not None:
            block["yerr"] = [record["value"] for record in entry["yerr"]]
        if entry["xerr"] is not None:
            block["xerr"] = [record["value"] for record in entry["xerr"]]
        signature.append(block)
    return signature


def signature_hash(signature):
    return sha256_json(signature)


def compare_signatures(before, after):
    """Return a list of human-readable differences (empty == invariant holds)."""
    diffs = []
    if len(before) != len(after):
        diffs.append({"field": "series_count",
                      "before": len(before), "after": len(after)})
        return diffs
    for old, new in zip(before, after):
        if old.get("series") != new.get("series"):
            diffs.append({"field": "series_id",
                          "before": old.get("series"), "after": new.get("series")})
            continue
        for channel in ("x", "y", "yerr", "xerr", "x_rows", "y_rows"):
            if old.get(channel) != new.get(channel):
                diffs.append({
                    "field": f"{old.get('series')}.{channel}",
                    "before": old.get(channel),
                    "after": new.get(channel),
                })
    return diffs


def png_design_delta(path_a, path_b):
    """Measure changed-pixel fraction between two renders.

    This is a heuristic indicator of a minimal design change, not a proof of
    correctness. Returns a structured result and never raises.
    """
    import os
    if not (os.path.isfile(path_a) and os.path.isfile(path_b)):
        return {"computed": False, "reason": "missing PNG for comparison"}
    try:
        import matplotlib.image as mpimg
        import numpy as np
        image_a = mpimg.imread(path_a)
        image_b = mpimg.imread(path_b)
        if image_a.shape != image_b.shape:
            return {
                "computed": False,
                "reason": "render sizes differ",
                "shape_before": list(image_a.shape),
                "shape_after": list(image_b.shape),
            }
        diff = np.abs(image_a.astype("float64") - image_b.astype("float64"))
        if diff.ndim == 3:
            diff = diff[..., :3]
        changed = (diff.max(axis=2) > (2.0 / 255.0))
        return {
            "computed": True,
            "changed_pixel_fraction": round(float(changed.mean()), 6),
            "mean_abs_difference": round(float(diff.mean()), 6),
            "note": "Heuristic PNG comparison; not a scientific correctness check.",
        }
    except Exception as exc:  # matplotlib/numpy absence must not fake a pass
        return {"computed": False, "reason": f"{type(exc).__name__}: {exc}"}


def artifact_record(path, fmt):
    import os
    record = {
        "format": fmt,
        "path": os.path.abspath(path),
        "bytes": os.path.getsize(path),
        "sha256": sha256_file(path),
    }
    return record
