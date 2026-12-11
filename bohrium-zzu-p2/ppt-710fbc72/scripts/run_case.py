#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""run_case.py - one-command, end-to-end template delivery runner.

What it does
------------
Turns an actor-grounded build plan into a delivered, editable deck on an
assigned ``.pptx``/``.potx`` template, then writes the real artifacts and an
honest result contract:

  1. inspect the actual template (real masters/layouts/placeholders),
  2. build a new deck with ``ppt_kit.open_template``/``ppt_kit.build``
     (theme fonts/colours/slide size inherited, never force-set),
  3. optionally transfer already-mapped native charts with
     ``native_deck.transfer_chart``, in scratch, before rendering,
  4. verify target assignment with ``inventory.inspect`` and, when a starting
     deck is supplied, source preservation with ``inventory.diff``,
  5. write ``<deck>.pptx``, ``preservation.json``, ``adaptation_log.json`` and
     ``result.json`` under ``--output`` (honouring safe literal
     ``output_contract`` filenames),
  6. optionally make a *real* PDF preview.

Honesty rules
-------------
* The runner never invents scientific claims, quotes, numbers or citations.
  Every page's ``evidence``/``notes`` comes from the actor's plan and is only
  carried through.
* No mock previews. If no renderer is available the preview is ``null`` and
  the result says so; no placeholder PDF is ever written.
* Read-only with respect to source material. It never edits the template or a
  source deck; chart transfer always writes new scratch files.
* No network access.

Plan shape (existing fields, passed through unchanged)
------------------------------------------------------
``{"pages": [{"layout", "master_index", "layout_index", "title",
"title_size", "subtitle", "bullets", "picture", "notes", "evidence"}, ...],
"native_charts": [<native_deck.transfer_chart plan>, ...],
"omitted_native_charts": [{"slide", "shape_ids", "reason"}, ...]}``

``native_charts`` entries are forwarded to ``native_deck.transfer_chart``.
An entry may carry an explicit ``source`` (also ``source_deck``/``source_file``)
path naming which already-mapped source deck it belongs to; if omitted the
single ``--source`` deck is used. With more than one source deck the entry must
name its source, otherwise it is reported as unmapped and skipped.

With exactly one source deck, its native charts are reconciled by identity
(resolved source path, one-based slide, native shape id) against successful
transfer logs. A moved or duplicated transfer still counts; an unaccounted
chart becomes an actionable partial reason unless ``omitted_native_charts``
names that slide/shape pair with a real nonempty ``reason``.

Output contract
---------------
``case["output_contract"]`` may be a role -> literal filename mapping (or a
list of literal filenames / ``{role, filename}`` objects). Known roles are
``deck``, ``pdf``, ``preservation``, ``adaptation_log``, ``evidence`` and
``result`` (small documented aliases below). Filenames are treated as literal
basenames: absolute paths, path separators and traversal are rejected and fall
back to the default name with an honest partial result. Unknown original keys
are preserved in ``result["output_contract"]`` as ``null``.

Exit codes: 0 when a deck was delivered (``complete`` or ``partial``), 2 when
nothing usable could be produced (``failed``).
"""

import argparse
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import ppt_kit          # noqa: E402  (sibling module)
import inventory        # noqa: E402
import native_deck      # noqa: E402

DEFAULT_RENDER_TIMEOUT = 180.0
PDF_MAGIC = b"%PDF-"
SOURCE_KEYS = ("source", "source_deck", "source_file")
PLAN_PAGE_KEYS = {
    "layout", "master_index", "layout_index", "title", "title_size",
    "subtitle", "bullets", "picture", "notes", "evidence", "page", "source_slide", "claim",
}

# Small, documented role inference. A role key is matched exactly first, then
# by extension. This is intentionally narrow; unknown keys stay null.
ROLE_ALIASES = {
    "deck": {"deck", "deck_pptx", "pptx", "presentation", "presentation_pptx",
             "slides", "final_deck", "template_deck", "output_deck",
             "editable_deck", "deliverable"},
    "pdf": {"pdf", "preview", "preview_pdf", "rendered_pdf", "deck_pdf",
            "output_pdf", "pdf_preview"},
    "preservation": {"preservation", "preservation_json", "preserve",
                     "preservation_report"},
    "adaptation_log": {"adaptation_log", "adaptation", "log", "build_log",
                       "change_record", "changes", "adaptation_log_json",
                       "report"},
    "evidence": {"evidence", "evidence_json", "evidence_report",
                 "evidence_map", "slide_evidence", "source_evidence"},
    "result": {"result", "result_json", "run_result", "summary", "result_file"},
}

DEFAULT_NAMES = {
    "deck": "deck.pptx",
    "preservation": "preservation.json",
    "adaptation_log": "adaptation_log.json",
    "evidence": "evidence.json",
    "pdf": "deck.pdf",
    "result": "result.json",
}

CORE_RESULT_KEYS = {
    "case_id", "status", "summary", "template", "sources", "plan", "output",
    "pages", "evidence", "preservation", "adaptation_log", "change_record",
    "native_charts", "preview", "artifacts", "output_contract",
    "output_contract_values", "partial_reasons", "review_flags", "uncertainty",
    "limitations", "result_file",
}

_WINDOWS_BAD = set('<>:"/\\|?*')
_WINDOWS_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
    "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9",
}


class RunError(Exception):
    """A clear, reportable failure (no traceback needed)."""


# --------------------------------------------------------------------------- #
# small utilities
# --------------------------------------------------------------------------- #
def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_json(path, label):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except OSError as ex:
        raise RunError("cannot read %s %s: %s" % (label, path, ex))
    except ValueError as ex:
        raise RunError("%s %s is not valid JSON: %s" % (label, path, ex))


def safe_filename(name):
    """Accept a literal basename only; reject separators/traversal/reserved."""
    if not isinstance(name, str):
        return None
    name = name.strip()
    if not name or name in (".", ".."):
        return None
    if len(name) > 180:
        return None
    if any(ch in _WINDOWS_BAD or ord(ch) < 32 for ch in name):
        return None
    if name[-1] in " .":
        return None
    if name.split(".")[0].upper() in _WINDOWS_RESERVED:
        return None
    return name


def place_file(src, dst):
    """Copy src onto dst atomically (or leave it if it is the same file)."""
    src, dst = Path(src), Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        if src.resolve() == dst.resolve():
            return
    except OSError:
        pass
    tmp = dst.with_name(".%s.%s.tmp" % (dst.name, uuid.uuid4().hex))
    try:
        shutil.copyfile(str(src), str(tmp))
        os.replace(str(tmp), str(dst))
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def write_json(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(".%s.%s.tmp" % (path.name, uuid.uuid4().hex))
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        os.replace(str(tmp), str(path))
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def is_pdf(path):
    path = Path(path)
    if not path.is_file() or path.stat().st_size < len(PDF_MAGIC):
        return False
    try:
        with open(path, "rb") as fh:
            return fh.read(len(PDF_MAGIC)) == PDF_MAGIC
    except OSError:
        return False


def describe_source(path):
    p = Path(path)
    if not p.is_file():
        raise RunError("source not found: %s" % p)
    ext = p.suffix.lower()
    if ext in (".pptx", ".potx"):
        kind = "deck"
    elif ext == ".pdf":
        kind = "paper_pdf"
    elif ext in (".md", ".markdown", ".txt"):
        kind = "paper_text"
    else:
        kind = "unknown"
    return {
        "path": str(p),
        "kind": kind,
        "suffix": ext,
        "bytes": p.stat().st_size,
        "sha256": sha256_file(p),
    }


# --------------------------------------------------------------------------- #
# output contract
# --------------------------------------------------------------------------- #
def _contract_value(value):
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        for key in ("filename", "name", "path", "value"):
            if isinstance(value.get(key), str):
                return value[key]
    return None


def infer_role(key, value):
    norm = re.sub(r"[^a-z0-9]+", "_", str(key).lower()).strip("_")
    for role, aliases in ROLE_ALIASES.items():
        if norm == role or norm in aliases:
            return role
    filename = _contract_value(value)
    ext = Path(filename).suffix.lower() if filename else ""
    if ext in (".pptx", ".potx"):
        return "deck"
    if ext == ".pdf":
        return "pdf"
    if ext == ".json":
        for role, aliases in ROLE_ALIASES.items():
            if any(alias in norm for alias in aliases):
                return role
    return None


def contract_entries(case):
    raw = case.get("output_contract") if isinstance(case, dict) else None
    entries = []
    if isinstance(raw, dict):
        for key, value in raw.items():
            entries.append((str(key), value))
    elif isinstance(raw, list):
        for item in raw:
            if isinstance(item, str):
                entries.append((item, item))
            elif isinstance(item, dict):
                key = item.get("key") or item.get("role") or item.get("field")
                if key is not None:
                    value = (item.get("value") or item.get("filename")
                             or item.get("name"))
                    entries.append((str(key), value))
                else:
                    for key, value in item.items():
                        entries.append((str(key), value))
    return entries


def assign_contract(entries, supplied):
    """Map safe literal contract filenames onto known roles."""
    assigned, issues, used = {}, [], set()
    for key, value in entries:
        role = infer_role(key, value)
        if role is None:
            if key not in supplied and key not in {"case_id", "status", "sources", "uncertainty"}:
                issues.append("unknown_output_contract_key:%s" % key)
            continue
        filename = _contract_value(value)
        if filename is None or not filename.strip():
            # Explicit null/empty: keep the default filename for this role.
            continue
        safe = safe_filename(filename)
        if safe is None:
            issues.append("unsafe_output_contract_filename:%s" % key)
            continue
        if safe == "result.json" and role != "result":
            issues.append("reserved_output_contract_filename:%s" % key)
            continue
        if role in assigned:
            issues.append("duplicate_output_contract_role:%s" % key)
            continue
        if safe in used:
            issues.append("duplicate_output_contract_filename:%s" % key)
            continue
        assigned[role] = safe
        used.add(safe)
    return assigned, issues


def default_names(deck_name):
    deck_name = deck_name or DEFAULT_NAMES["deck"]
    pdf_name = str(Path(deck_name).with_suffix(".pdf"))
    return {
        "deck": deck_name,
        "preservation": DEFAULT_NAMES["preservation"],
        "adaptation_log": DEFAULT_NAMES["adaptation_log"],
        "evidence": DEFAULT_NAMES["evidence"],
        "pdf": pdf_name,
        "result": DEFAULT_NAMES["result"],
    }


def finalize_names(assigned, entries):
    """Resolve final unique artifact filenames, protecting result.json."""
    names, issues, used = {}, [], set()
    defaults = default_names(assigned.get("deck"))

    # Deterministic order keeps the pdf default tied to the deck filename.
    order = ["deck", "preservation", "adaptation_log", "evidence", "pdf", "result"]
    for role in order:
        name = assigned.get(role) or defaults[role]
        if role != "result" and name == "result.json":
            name = defaults[role]
            issues.append("reserved_output_contract_filename:%s" % role)
        if name in used:
            name = defaults[role]
            issues.append("artifact_name_collision:%s" % role)
        if name in used:
            stem, ext = os.path.splitext(defaults[role])
            name = "%s_%s%s" % (stem, role, ext)
        used.add(name)
        names[role] = name

    requested_roles = {infer_role(k, v) for k, v in entries}
    return names, issues, requested_roles


# --------------------------------------------------------------------------- #
# template / plan validation
# --------------------------------------------------------------------------- #
def validate_template(template, template_inspect):
    if not isinstance(template_inspect.get("template"), dict):
        raise RunError("template inspection did not return a template record")
    masters = template_inspect["template"].get("masters") or []
    if not masters:
        raise RunError("template has no usable slide masters/layouts: %s" % template)
    size = template_inspect["template"].get("slide_size") or {}
    if not size.get("width_emu") or not size.get("height_emu"):
        raise RunError("template has no usable slide size: %s" % template)


def validate_plan(plan, plan_path):
    if not isinstance(plan, dict):
        raise RunError("plan %s must be a JSON object" % plan_path)
    pages = plan.get("pages")
    if not isinstance(pages, list) or not pages:
        raise RunError("plan %s must contain a non-empty 'pages' list" % plan_path)
    for i, page in enumerate(pages):
        if not isinstance(page, dict):
            raise RunError("plan page %d must be an object" % (i + 1))
    charts = plan.get("native_charts")
    if charts is not None and not isinstance(charts, list):
        raise RunError("plan 'native_charts' must be a list when present")
    omitted = plan.get("omitted_native_charts")
    if omitted is not None and not isinstance(omitted, list):
        raise RunError("plan 'omitted_native_charts' must be a list when present")
    warnings = []
    for i, page in enumerate(pages):
        unknown = sorted(set(page) - PLAN_PAGE_KEYS)
        if unknown:
            warnings.append(
                "Page %d: unrecognized plan fields ignored by ppt_kit.build: %s"
                % (i + 1, ", ".join(unknown)))
    return warnings


# --------------------------------------------------------------------------- #
# chart transfer
# --------------------------------------------------------------------------- #
def chart_source(entry, deck_sources, plan_dir):
    for key in SOURCE_KEYS:
        raw = entry.get(key)
        if isinstance(raw, str) and raw.strip():
            p = Path(raw)
            if not p.is_absolute():
                p = plan_dir / p
            return p
    if len(deck_sources) == 1:
        return Path(deck_sources[0])
    return None


def transfer_native_charts(plan, base, scratch, plan_dir, deck_sources):
    charts = plan.get("native_charts") or []
    reports = []
    current = Path(base)
    for index, entry in enumerate(charts, start=1):
        report = {"index": index, "status": "failed"}
        try:
            if not isinstance(entry, dict):
                raise RunError("native_charts entry must be an object")
            source = chart_source(entry, deck_sources, plan_dir)
            if source is None:
                raise RunError(
                    "no source mapped: pass a single --source deck or name "
                    "'source' on this native_charts entry")
            if not source.is_file():
                raise RunError("chart source not found: %s" % source)
            if source.suffix.lower() != ".pptx":
                raise RunError("native chart source must be a .pptx deck")
            plan_copy = {k: v for k, v in entry.items()
                         if k not in SOURCE_KEYS and k != "note"}
            out_path = scratch / ("native-chart-%02d.pptx" % index)
            if out_path.exists():
                out_path.unlink()
            result = native_deck.transfer_chart(
                Path(source), current, plan_copy, out_path)
            current = out_path
            report.update({
                "status": "transferred",
                "source": str(source),
                "output_slide": plan_copy.get("target_slide"),
                "report": result,
            })
        except Exception as ex:  # keep going; report honestly
            report["error"] = str(ex)
        reports.append(report)
    return current, reports


def _resolved_path_key(path):
    """Stable key for 'the same source file' (resolved, case-normalized)."""
    try:
        resolved = os.path.realpath(str(path))
    except OSError:
        resolved = str(path)
    return os.path.normcase(resolved)


def _omission_shape_ids(entry):
    raw = entry.get("shape_ids")
    if isinstance(raw, (list, tuple)):
        return list(raw) if all(type(value) is int and value > 0 for value in raw) else []
    if type(raw) is int:
        return [raw]
    single = entry.get("shape_id")
    if type(single) is int:
        return [single]
    return []


def _omitted_native_charts(plan, source_charts):
    """Parse announced omissions: slide + shape ids + a real, nonempty reason.

    An omission only suppresses an actionable loss when it names at least one
    existing source chart on a one-based slide and carries a nonempty reason.
    Malformed entries are reported and never hide a chart.
    """
    keys, records, issues = set(), [], []
    existing = {(chart["slide"], chart["shape_id"]) for chart in source_charts}
    raw = plan.get("omitted_native_charts") or []
    if not isinstance(raw, list):
        return keys, records, ["invalid_omitted_native_charts"]
    for index, entry in enumerate(raw, start=1):
        if not isinstance(entry, dict):
            issues.append("invalid_omitted_native_chart:%d" % index)
            continue
        slide_no = entry.get("slide")
        if type(slide_no) is not int:
            slide_no = entry.get("source_slide")
        shape_ids = _omission_shape_ids(entry)
        reason = entry.get("reason")
        if (type(slide_no) is not int or slide_no < 1 or not shape_ids
                or not isinstance(reason, str) or not reason.strip()):
            issues.append("invalid_omitted_native_chart:%d" % index)
            continue
        matched = [sid for sid in shape_ids if (slide_no, sid) in existing]
        if len(matched) != len(shape_ids):
            issues.append("omitted_native_chart_not_found:%d" % index)
            continue
        for sid in matched:
            keys.add((slide_no, sid))
        records.append({"slide": slide_no, "shape_ids": matched,
                        "reason": reason.strip()})
    return keys, records, issues


def chart_accounting(source_deck, chart_reports, plan):
    """Reconcile one source deck's charts with successful native transfers.

    Identity is (same resolved source path, one-based slide, native shape id).
    Keying on identity (not on destination position) keeps legitimate moves
    and duplicate transfers accounted for, while a different source or a
    same-slot replacement can never credit an unaccounted source chart. Callers
    use this only when exactly one deck source is known; multi-source ambiguity
    is deliberately left to the existing path.
    """
    source_key = _resolved_path_key(source_deck)
    inventory_doc = inventory.inspect(str(source_deck))
    source_charts = []
    for slide in inventory_doc.get("slides", []):
        slide_no = slide.get("slide")
        for chart in slide.get("charts", []):
            shape_id = chart.get("shape_id")
            if type(slide_no) is not int or type(shape_id) is not int:
                continue
            source_charts.append({
                "slide": slide_no,
                "shape_id": shape_id,
                "chain": chart.get("chain"),
            })

    transferred = set()
    for report in chart_reports or []:
        if report.get("status") != "transferred":
            continue
        inner = report.get("report") or {}
        slide_no = inner.get("source_slide")
        shape_id = inner.get("source_shape_id")
        source = report.get("source")
        if (not source or type(slide_no) is not int
                or type(shape_id) is not int):
            continue
        if _resolved_path_key(source) == source_key:
            transferred.add((slide_no, shape_id))

    omitted_keys, omitted, omission_issues = _omitted_native_charts(
        plan, source_charts)
    unaccounted = [
        chart for chart in source_charts
        if (chart["slide"], chart["shape_id"]) not in transferred
        and (chart["slide"], chart["shape_id"]) not in omitted_keys
    ]
    return {
        "source": str(source_deck),
        "source_chart_count": len(source_charts),
        "transferred_chart_count": len(transferred),
        "omitted": omitted,
        "unaccounted": unaccounted,
        "omission_issues": omission_issues,
    }


# --------------------------------------------------------------------------- #
# preview rendering (real only; never a mock)
# --------------------------------------------------------------------------- #
def find_soffice():
    for name in ("soffice", "libreoffice"):
        found = shutil.which(name)
        if found:
            return found
    candidates = [
        r"C:\Program Files\LibreOffice\program\soffice.exe",
        r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
        "/Applications/LibreOffice.app/Contents/MacOS/soffice",
        "/usr/bin/soffice",
        "/usr/bin/libreoffice",
    ]
    for candidate in candidates:
        if os.path.isfile(candidate):
            return candidate
    return None


def _subprocess(cmd, cwd, timeout, env=None):
    return subprocess.run(
        cmd, cwd=str(cwd), env=env, timeout=timeout, check=False,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        encoding="utf-8", errors="replace",
    )


def _tail(text, limit=400):
    text = (text or "").strip()
    return text[-limit:] if len(text) > limit else text


def _renderer_argv(renderer):
    """Parse an explicit argv string, or a JSON array on awkward Windows paths."""
    raw = renderer.strip()
    if raw.startswith("["):
        try:
            tokens = json.loads(raw)
        except ValueError as ex:
            raise RunError("--renderer JSON argv is invalid: %s" % ex)
        if not isinstance(tokens, list) or not all(isinstance(t, str) for t in tokens):
            raise RunError("--renderer JSON argv must be a list of strings")
        return tokens
    tokens = shlex.split(renderer, posix=(sys.platform != "win32"))
    if sys.platform == "win32":
        tokens = [t[1:-1] if len(t) >= 2 and t[0] == t[-1] and t[0] in "\"'"
                  else t for t in tokens]
    return tokens


def render_with_renderer(renderer, pptx, outdir, workdir, timeout):
    tokens = _renderer_argv(renderer)
    if not tokens:
        raise RunError("--renderer is empty")
    outdir.mkdir(parents=True, exist_ok=True)
    pdf_target = outdir / (Path(pptx).stem + ".pdf")
    mapping = {
        "{pptx}": str(pptx),
        "{outdir}": str(outdir),
        "{pdf}": str(pdf_target),
    }
    cmd = []
    for token in tokens:
        for placeholder, value in mapping.items():
            token = token.replace(placeholder, value)
        cmd.append(token)
    proc = _subprocess(cmd, workdir, timeout)
    if proc.returncode != 0:
        raise RunError("renderer exited %d: %s"
                       % (proc.returncode, _tail(proc.stderr or proc.stdout)))
    if pdf_target.is_file() and is_pdf(pdf_target):
        return pdf_target
    for candidate in sorted(outdir.glob("*.pdf")):
        if is_pdf(candidate):
            return candidate
    raise RunError("renderer exited 0 but produced no readable PDF")


def render_with_libreoffice(soffice, pptx, outdir, workdir, timeout):
    outdir.mkdir(parents=True, exist_ok=True)
    profile = workdir / "lo-profile"
    profile.mkdir(parents=True, exist_ok=True)
    lo_tmp = workdir / "lo-tmp"
    lo_tmp.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["HOME"] = str(workdir)
    env["TMPDIR"] = str(lo_tmp)
    env["TMP"] = str(lo_tmp)
    env["TEMP"] = str(lo_tmp)
    # No shell and no pty: a plain child process with an explicit private
    # UserInstallation profile, a private cwd and a hard timeout.
    cmd = [
        soffice, "--headless", "--norestore", "--nolockcheck",
        "--nofirststartwizard",
        "-env:UserInstallation=" + profile.resolve().as_uri(),
        "--convert-to", "pdf", "--outdir", str(outdir), str(pptx),
    ]
    proc = _subprocess(cmd, workdir, timeout, env=env)
    pdf = outdir / (Path(pptx).stem + ".pdf")
    if pdf.is_file() and is_pdf(pdf):
        return pdf
    for candidate in sorted(outdir.glob("*.pdf")):
        if is_pdf(candidate):
            return candidate
    raise RunError("LibreOffice exited %d: %s"
                   % (proc.returncode, _tail(proc.stderr or proc.stdout)))


def render_with_powerpoint(pptx, pdf_path):
    try:
        import pythoncom
        import win32com.client as win32
    except ImportError:
        raise RunError("PowerPoint COM unavailable (pywin32 not installed)")
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    pythoncom.CoInitialize()
    app = None
    try:
        app = win32.DispatchEx("PowerPoint.Application")
        # Positional COM args: FileName, ReadOnly, Untitled, WithWindow.
        presentation = app.Presentations.Open(str(pptx), True, False, False)
        try:
            # 32 == ppSaveAsPDF in the PowerPoint object model.
            presentation.SaveAs(str(pdf_path), 32)
        finally:
            presentation.Close()
    finally:
        if app is not None:
            try:
                app.Quit()
            except Exception:
                pass
        pythoncom.CoUninitialize()
    if not (pdf_path.is_file() and is_pdf(pdf_path)):
        raise RunError("PowerPoint COM produced no readable PDF")
    return pdf_path


def make_preview(pptx, scratch, args):
    attempts = []
    if isinstance(args.preview_pdf, str):
        supplied = Path(args.preview_pdf)
        if not supplied.is_file():
            return {"status": "failed", "method": "caller_supplied_pdf",
                    "path": None, "attempts": attempts,
                    "note": "supplied PDF does not exist"}
        if not is_pdf(supplied):
            return {"status": "failed", "method": "caller_supplied_pdf",
                    "path": None, "attempts": attempts,
                    "note": "supplied file is not a readable PDF"}
        return {
            "status": "provided", "method": "caller_supplied_pdf",
            "path": str(supplied), "attempts": attempts,
            "note": "Caller asserts this PDF was rendered from the exact final "
                    "deck; the runner checks the PDF signature only.",
        }

    if args.no_render:
        return {"status": "skipped", "method": None, "path": None,
                "attempts": attempts, "note": "--no-render requested"}

    outdir = scratch / "render"
    if args.renderer:
        try:
            pdf = render_with_renderer(args.renderer, pptx, outdir,
                                       scratch, args.render_timeout)
            return {"status": "rendered", "method": "injected_renderer",
                    "path": str(pdf), "attempts": attempts, "note": None}
        except Exception as ex:
            attempts.append({"method": "injected_renderer",
                             "status": "failed", "error": str(ex)})

    soffice = find_soffice()
    if soffice:
        try:
            pdf = render_with_libreoffice(soffice, pptx, outdir,
                                          scratch, args.render_timeout)
            return {"status": "rendered", "method": "libreoffice",
                    "path": str(pdf), "attempts": attempts, "note": None}
        except Exception as ex:
            attempts.append({"method": "libreoffice", "status": "failed",
                             "error": str(ex)})
    else:
        attempts.append({"method": "libreoffice", "status": "not_found"})

    if sys.platform == "win32" and args.powerpoint_com:
        try:
            pdf = render_with_powerpoint(pptx, outdir / (Path(pptx).stem + ".pdf"))
            return {"status": "rendered", "method": "powerpoint_com",
                    "path": str(pdf), "attempts": attempts, "note": None}
        except Exception as ex:
            attempts.append({"method": "powerpoint_com", "status": "failed",
                             "error": str(ex)})

    return {
        "status": "unavailable", "method": None, "path": None,
        "attempts": attempts,
        "note": "No renderer produced a real PDF; no preview was written and "
                "no mock preview is ever created.",
    }


# --------------------------------------------------------------------------- #
# reporting helpers
# --------------------------------------------------------------------------- #
def build_page_records(plan):
    pages = []
    for index, page in enumerate(plan.get("pages", []), start=1):
        pages.append({
            "slide": index,
            "layout": page.get("layout"),
            "master_index": page.get("master_index"),
            "layout_index": page.get("layout_index"),
            "title": page.get("title"),
            "evidence": page.get("evidence"),
            "notes": page.get("notes"),
            "has_picture": bool(page.get("picture")),
        })
    return pages


def evidence_report(pages):
    checked = [{"page": p["slide"], **p["evidence"]}
               for p in pages if isinstance(p.get("evidence"), dict)]
    try:
        check = ppt_kit.check_evidence_map({"pages": checked})
    except Exception as ex:  # unexpected evidence shapes are reported, not fatal
        check = {"ok": False,
                 "problems": [{"issue": "evidence_check_error",
                               "error": str(ex)}]}
    missing = [p["slide"] for p in pages if not p.get("evidence")]
    return {
        "pages": pages,
        "check": check,
        "pages_without_evidence": missing,
        "note": "Evidence, claims and quotes are actor-supplied in the plan; "
                "the runner carries them through and never infers scientific "
                "content.",
    }


def verify_named_evidence(pages, roots):
    """Check literal local source paths and text quotes without inventing data."""
    issues = []
    for page in pages:
        entry = page.get("evidence")
        if not isinstance(entry, dict):
            continue
        raw = entry.get("source")
        if not isinstance(raw, str):
            continue
        named = Path(raw)
        if named.suffix.lower() not in {".md", ".txt", ".pdf", ".pptx", ".csv"}:
            continue
        candidates = [named] if named.is_absolute() else [base / named for base in roots]
        source = next((path for path in candidates if path.is_file()), None)
        if source is None:
            issues.append("evidence_source_missing:slide_%s:%s" % (page["slide"], raw))
            continue
        entry["source_sha256"] = sha256_file(source)
        quote = entry.get("quote")
        if isinstance(quote, str) and quote.strip() and source.suffix.lower() in {".md", ".txt", ".csv"}:
            content = source.read_text(encoding="utf-8-sig", errors="replace")
            if " ".join(quote.split()) not in " ".join(content.split()):
                issues.append("evidence_quote_not_found:slide_%s:%s" % (page["slide"], raw))
    return issues


def check_preview_pages(pdf_path, expected):
    try:
        import fitz
        with fitz.open(pdf_path) as doc:
            pages = len(doc)
    except ImportError:
        from pypdf import PdfReader
        pages = len(PdfReader(pdf_path).pages)
    if pages != expected:
        raise RunError("Rendered PDF has %s pages; the deck has %s." % (pages, expected))
    return pages


def preservation_summary(source_diff, ppt_kit_pres, template_checks):
    summary = {
        "assigned_template_matches": template_checks.get("assigned_template_matches"),
        "assigned_chain_matches": template_checks.get("assigned_chain_matches"),
        "assigned_theme_fonts_match": template_checks.get("assigned_theme_fonts_match"),
        "assigned_size_matches": template_checks.get("assigned_size_matches"),
        "source_deck_compared": source_diff is not None,
    }
    if source_diff is not None:
        summary["numeric_removal_slides"] = [
            {"slide": s["slide"], "removed": s.get("numerics_removed")}
            for s in source_diff.get("slides", [])
            if s.get("numerics_removed")
        ]
        summary["notes_numeric_removal_slides"] = [
            {"slide": s["slide"], "removed": s.get("notes_numerics_removed")}
            for s in source_diff.get("slides", [])
            if s.get("notes_numerics_removed")
        ]
        media = source_diff.get("media") or {}
        summary["media_removed"] = media.get("removed", [])
        summary["media_replaced_same_path"] = media.get("replaced_same_path", [])
        summary["unsupported_source_objects"] = (
            (source_diff.get("unsupported") or {}).get("source", []))
    if ppt_kit_pres is not None:
        summary["ppt_kit"] = {
            "theme_fonts_equal": ppt_kit_pres.get("theme_fonts_equal"),
            "slide_size_equal": ppt_kit_pres.get("slide_size_equal"),
            "media_source": ppt_kit_pres.get("media_source"),
            "media_out": ppt_kit_pres.get("media_out"),
        }
    return summary


def review_flags_from(source_diff):
    flags = []
    if not source_diff:
        return flags
    for slide in source_diff.get("slides", []):
        if slide.get("numerics_removed"):
            flags.append({"slide": slide["slide"],
                          "issue": "source_numerics_removed",
                          "values": slide["numerics_removed"]})
        if slide.get("notes_numerics_removed"):
            flags.append({"slide": slide["slide"],
                          "issue": "source_notes_numerics_removed",
                          "values": slide["notes_numerics_removed"]})
    media = source_diff.get("media") or {}
    if media.get("removed"):
        flags.append({"issue": "source_media_removed",
                      "parts": media["removed"]})
    if media.get("replaced_same_path"):
        flags.append({"issue": "source_media_replaced_same_path",
                      "parts": [row.get("part") for row in media["replaced_same_path"]]})
    return flags


# --------------------------------------------------------------------------- #
# main run
# --------------------------------------------------------------------------- #
def run(args):
    output = Path(args.output)
    if output.exists() and not output.is_dir():
        raise RunError("--output is not a directory: %s" % output)
    output.mkdir(parents=True, exist_ok=True)

    case = load_json(args.case, "case") if args.case else {}
    if not isinstance(case, dict):
        raise RunError("case JSON must be an object")
    plan_path = Path(args.plan)
    plan = load_json(plan_path, "plan")
    plan_dir = plan_path.resolve().parent
    plan_warnings = validate_plan(plan, plan_path)

    template = Path(args.template)
    if not template.is_file():
        raise RunError("template not found: %s" % template)

    sources = [describe_source(p) for p in (args.source or [])]
    deck_sources = [Path(s["path"]) for s in sources if s["kind"] == "deck"]

    entries = contract_entries(case)
    supplied = plan.get("contract_values", {})
    if not isinstance(supplied, dict):
        raise RunError("plan.contract_values must be an object")
    assigned, contract_issues = assign_contract(entries, supplied)
    names, name_issues, requested_roles = finalize_names(assigned, entries)
    contract_issues.extend(name_issues)

    pages = build_page_records(plan)
    evidence = evidence_report(pages)
    case_id = case.get("case_id") or plan.get("case_id")
    evidence_roots = [plan_dir]
    if args.case:
        evidence_roots.append(Path(args.case).resolve().parent)
    evidence_issues = verify_named_evidence(pages, evidence_roots)
    expected_count = case.get("slide_count", plan.get("slide_count"))
    count_mode = case.get("count_mode", plan.get("count_mode", "exact"))
    if type(expected_count) is int and expected_count > 0:
        actual_count = len(pages)
        if (actual_count > expected_count or
                count_mode != "maximum" and actual_count != expected_count):
            contract_issues.append("slide_count_mismatch:%s:%s" % (expected_count, actual_count))

    with tempfile.TemporaryDirectory(prefix="run_case_") as tmp:
        scratch = Path(tmp)

        template_inspect = inventory.inspect(str(template))
        validate_template(template, template_inspect)

        built = scratch / "built.pptx"
        spec = {"pages": plan["pages"]}
        build_log = ppt_kit.build(str(template), spec, str(built),
                                  spec_dir=str(plan_dir))
        build_log["out"] = names["deck"]

        final_deck, chart_reports = transfer_native_charts(
            plan, built, scratch, plan_dir, deck_sources)

        output_inspect = inventory.inspect(str(final_deck))
        template_checks = inventory.target_template_report(
            template_inspect, output_inspect)

        source_deck = deck_sources[0] if len(deck_sources) == 1 else None
        source_diff = None
        ppt_kit_pres = None
        chart_accounting_doc = None
        if source_deck is not None:
            source_diff = inventory.diff(str(source_deck), str(final_deck),
                                         target=str(template))
            source_diff["destination"] = names["deck"]
            # Judge chart preservation by source identity against the real
            # transfer log, not by the source diff's positional labels: a
            # moved chart is still preserved, and an unmapped one is a loss.
            chart_accounting_doc = chart_accounting(
                source_deck, chart_reports, plan)
            if source_deck.suffix.lower() == ".pptx":
                try:
                    ppt_kit_pres = ppt_kit.verify_preservation(
                        str(source_deck), str(final_deck))
                except Exception as ex:
                    ppt_kit_pres = {"error": str(ex)}

        artifacts = {role: None for role in
                     ("deck", "pdf", "preservation", "adaptation_log",
                      "evidence", "result")}
        artifacts["result"] = names["result"]

        place_file(final_deck, output / names["deck"])
        artifacts["deck"] = names["deck"]

        preview = make_preview(final_deck, scratch, args)
        if preview.get("path"):
            try:
                preview["page_count"] = check_preview_pages(preview["path"], len(pages))
            except (OSError, RuntimeError, ValueError, ImportError, RunError) as ex:
                preview.update(status="unavailable", path=None, note=str(ex))
            else:
                place_file(preview["path"], output / names["pdf"])
                artifacts["pdf"] = names["pdf"]
                preview["path"] = names["pdf"]
        else:
            preview["path"] = None

        summary = preservation_summary(source_diff, ppt_kit_pres, template_checks)

        preservation_doc = {
            "case_id": case_id,
            "template": str(template),
            "source_deck": str(source_deck) if source_deck else None,
            "source_deck_diff": source_diff,
            "ppt_kit_preservation": ppt_kit_pres,
            "template_checks": template_checks,
            "native_chart_accounting": chart_accounting_doc,
            "summary": summary,
            "note": "Assignment is checked along the real slide -> layout -> "
                    "master -> active-theme chain. Source differences are "
                    "reported, not silently approved.",
        }
        write_json(output / names["preservation"], preservation_doc)
        artifacts["preservation"] = names["preservation"]

        adaptation_doc = {
            "case_id": case_id,
            "template": str(template),
            "plan": str(plan_path),
            "sources": sources,
            "build": build_log,
            "fallbacks": build_log.get("warnings", []),
            "plan_warnings": plan_warnings,
            "native_chart_transfers": chart_reports,
            "native_chart_omissions": (chart_accounting_doc or {}).get("omitted", []),
            "native_chart_unaccounted": (chart_accounting_doc or {}).get("unaccounted", []),
            "output_deck": names["deck"],
            "note": "Build log and fallbacks are real. Page evidence/notes are "
                    "actor-supplied; no scientific content was inferred.",
        }
        write_json(output / names["adaptation_log"], adaptation_doc)
        artifacts["adaptation_log"] = names["adaptation_log"]

        if "evidence" in requested_roles or "evidence" in assigned:
            write_json(output / names["evidence"], evidence)
            artifacts["evidence"] = names["evidence"]

        change_record = []
        if source_diff is not None:
            for slide in source_diff.get("slides", []):
                change_record.append({
                    "slide": slide.get("slide"),
                    "change": slide.get("change"),
                    "source_layout": slide.get("source_layout"),
                    "destination_layout": slide.get("destination_layout"),
                    "text_changed": slide.get("text_changed"),
                    "numerics_removed": slide.get("numerics_removed"),
                    "numerics_added": slide.get("numerics_added"),
                    "notes_changed": slide.get("notes_changed"),
                    "tables_changed": slide.get("tables_changed"),
                })
        else:
            for page in build_log.get("pages", []):
                change_record.append({
                    "slide": page.get("slide"),
                    "layout": page.get("layout"),
                    "filled": page.get("filled"),
                    "evidence": page.get("evidence"),
                })

        issues = list(contract_issues) + evidence_issues
        if evidence["pages_without_evidence"]:
            issues.append("missing_evidence_pages:%s" % evidence["pages_without_evidence"])
        if plan.get("require_notes", case.get("require_notes", True)):
            missing_notes = [slide["slide"] for slide in output_inspect["slides"]
                             if not (slide.get("notes") or {}).get("text", "").strip()]
            if missing_notes:
                issues.append("missing_native_notes:%s" % missing_notes)
        if not template_checks.get("assigned_template_matches"):
            issues.append("assigned_template_mismatch")
        for chart in chart_reports:
            if chart.get("status") != "transferred":
                issues.append("native_chart_failed:%d" % chart["index"])
        if chart_accounting_doc is not None:
            issues.extend(chart_accounting_doc["omission_issues"])
            for chart in chart_accounting_doc["unaccounted"]:
                issues.append("native_chart_unaccounted:slide_%d:shape_%d"
                              % (chart["slide"], chart["shape_id"]))
        preview_required = (args.preview_pdf is not None
                            or "pdf" in requested_roles)
        if preview_required and not artifacts.get("pdf"):
            issues.append("preview_required_but_unavailable")

        contract_values = {}
        for key, value in entries:
            role = infer_role(key, value)
            if role == "evidence" and isinstance(value, dict) and value.get("type") == "array":
                contract_values[key] = evidence["pages"]
            elif key == "case_id":
                contract_values[key] = case_id
            elif key in {"status", "sources", "uncertainty"}:
                continue
            elif role:
                contract_values[key] = artifacts.get(role)
            else:
                contract_values[key] = supplied.get(key)
        if any(value is None for value in contract_values.values()):
            issues.append("output_contract_incomplete")

        seen, unique_issues = set(), []
        for issue in issues:
            if issue not in seen:
                seen.add(issue)
                unique_issues.append(issue)
        issues = unique_issues

        review_flags = review_flags_from(source_diff)
        uncertainty = [
            "Scientific claims, quotes, numbers and citations must come from "
            "the actor-supplied plan; the runner does not infer them.",
        ]
        if source_deck is None:
            if len(deck_sources) > 1:
                uncertainty.append(
                    "Multiple starting decks were supplied; none was chosen as "
                    "the source-preservation baseline because the plan does not "
                    "map one. Chart entries must name their own source.")
            else:
                uncertainty.append("No starting deck was supplied; source-level "
                                   "preservation was not compared.")
        if not artifacts.get("pdf"):
            uncertainty.append("No real preview was produced; layout, overflow "
                               "and font substitution were not visually verified.")
        if isinstance(args.preview_pdf, str):
            uncertainty.append("The caller-supplied PDF was not independently "
                               "proven to be the exact final deck.")
        if evidence.get("pages_without_evidence"):
            uncertainty.append("Some pages carry no evidence anchor: %s"
                               % evidence["pages_without_evidence"])
        if source_diff is not None:
            unsupported = (source_diff.get("unsupported") or {}).get("source", [])
            if unsupported:
                uncertainty.append("Unsupported source objects are named, not "
                                   "verified as preserved: %d object(s)."
                                   % len(unsupported))
        if chart_accounting_doc is not None:
            omitted = chart_accounting_doc.get("omitted") or []
            if omitted:
                uncertainty.append(
                    "Source native charts were explicitly omitted from the "
                    "transfer (reported separately): %s."
                    % ", ".join("slide %s shape %s"
                                % (row["slide"], ",".join(str(s) for s in row["shape_ids"]))
                                for row in omitted))

        limitations = [
            "Charts are transferred only through native_deck.transfer_chart "
            "(top-level standard charts with one embedded workbook).",
            "With one source deck, every source chart must be transferred or "
            "explicitly omitted with a nonempty reason; otherwise the result "
            "is partial even though the deck is kept.",
            "SmartArt, equations, OLE and other unsupported objects are named, "
            "not verified.",
            "Overflow is a heuristic estimate until a real render is examined.",
            "No network access is used and no mock preview is created.",
        ]

        result = {
            "case_id": case_id,
            "status": "partial" if issues else "complete",
            "summary": "Delivered %s on the assigned template with %d slide(s); "
                       "%d artifact(s)."
                       % (names["deck"], len(build_log.get("pages", [])),
                          len([v for v in artifacts.values() if v])),
            "template": {
                "path": str(template),
                "sha256": template_inspect.get("sha256"),
                "slide_size": template_inspect["template"].get("slide_size"),
                "masters": len(template_inspect["template"].get("masters", [])),
            },
            "sources": sources,
            "plan": {
                "path": str(plan_path),
                "pages": len(plan["pages"]),
                "native_charts": len(plan.get("native_charts") or []),
                "omitted_native_charts": len(plan.get("omitted_native_charts") or []),
                "warnings": plan_warnings,
            },
            "output": {"directory": str(output)},
            "pages": pages,
            "evidence": evidence,
            "preservation": {
                "artifact": names["preservation"],
                "summary": summary,
            },
            "adaptation_log": {
                "artifact": names["adaptation_log"],
                "build_warnings": build_log.get("warnings", []),
                "build_pages": build_log.get("pages", []),
                "native_chart_transfers": chart_reports,
            },
            "change_record": change_record,
            "native_charts": {
                "requested": len(plan.get("native_charts") or []),
                "transferred": sum(1 for c in chart_reports
                                   if c.get("status") == "transferred"),
                "failures": [c for c in chart_reports
                             if c.get("status") != "transferred"],
                "source_inventory_checked": chart_accounting_doc is not None,
                "omitted": (chart_accounting_doc or {}).get("omitted", []),
                "unaccounted": (chart_accounting_doc or {}).get("unaccounted", []),
            },
            "preview": preview,
            "artifacts": artifacts,
            "output_contract": contract_values,
            "partial_reasons": issues,
            "review_flags": review_flags,
            "uncertainty": uncertainty,
            "limitations": limitations,
            "result_file": "result.json",
        }

        # Keep the case's own output_contract keys at the top level when they
        # do not collide with a core result field.
        contract_top = {}
        for key, value in contract_values.items():
            if key in CORE_RESULT_KEYS or key in result:
                contract_top[key] = value
            else:
                result[key] = value
        if contract_top:
            result["output_contract_values"] = contract_top

        # result.json is always the canonical machine-readable result; a
        # contract-supplied result filename receives the same payload.
        write_json(output / "result.json", result)
        if names["result"] != "result.json":
            write_json(output / names["result"], result)

        return result


def failure_result(args, exc):
    out = Path(args.output) if args.output else None
    result = {
        "case_id": None,
        "status": "failed",
        "error": str(exc),
        "partial_reasons": ["failed"],
        "artifacts": {},
        "output_contract": {},
        "uncertainty": ["No deck was delivered."],
    }
    try:
        if args.case:
            case = load_json(args.case, "case")
            if isinstance(case, dict):
                result["case_id"] = case.get("case_id")
                result["output_contract"] = {
                    key: None for key, _ in contract_entries(case)}
    except Exception:
        pass
    if out is not None:
        try:
            out.mkdir(parents=True, exist_ok=True)
            write_json(out / "result.json", result)
        except Exception:
            pass
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="One-command template delivery runner: build, verify and "
                    "report an editable deck on an assigned template.")
    parser.add_argument("--case", metavar="JSON",
                        help="case.json holding case_id and output_contract")
    parser.add_argument("--template", required=True, metavar="PPTX/POTX",
                        help="assigned template whose masters/layouts are used")
    parser.add_argument("--plan", required=True, metavar="JSON",
                        help="build plan with 'pages' (and optional "
                             "'native_charts')")
    parser.add_argument("--output", required=True, metavar="DIR",
                        help="directory for deck, records and result.json")
    parser.add_argument("--source", action="append", default=[], metavar="FILE",
                        help="starting .pptx/.potx deck or actual paper "
                             "(.md/.txt/.pdf); repeatable only when already "
                             "mapped")
    parser.add_argument("--preview-PDF", dest="preview_pdf", nargs="?",
                        const=True, metavar="PDF",
                        help="existing PDF already rendered from this exact "
                             "deck; bare flag means require a real self-render")
    parser.add_argument("--renderer", metavar="ARGV",
                        help="injected local renderer argv (a quoted command "
                             "string or a JSON array of strings); placeholders "
                             "{pptx}, {outdir}, {pdf}")
    parser.add_argument("--render-timeout", type=float,
                        default=DEFAULT_RENDER_TIMEOUT, metavar="SECONDS",
                        help="hard timeout for the renderer process")
    parser.add_argument("--powerpoint-com", action="store_true",
                        help="allow the installed Windows PowerPoint COM "
                             "fallback after LibreOffice (opt-in; may open "
                             "PowerPoint without a hard timeout)")
    parser.add_argument("--no-render", action="store_true",
                        help="skip preview rendering entirely")
    args = parser.parse_args(argv)

    if args.render_timeout <= 0:
        parser.error("--render-timeout must be > 0")

    try:
        result = run(args)
    except Exception as exc:  # no traceback: report the honest failure
        failure_result(args, exc)
        sys.stderr.write("run_case failed: %s\n" % exc)
        print(json.dumps({
            "status": "failed",
            "error": str(exc),
            "result": str(Path(args.output) / "result.json"),
        }, ensure_ascii=False, indent=2))
        return 2

    print(json.dumps({
        "status": result["status"],
        "case_id": result.get("case_id"),
        "deck": result["artifacts"].get("deck"),
        "preview": result["preview"].get("status"),
        "result": str(Path(args.output) / "result.json"),
        "partial_reasons": result["partial_reasons"],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
