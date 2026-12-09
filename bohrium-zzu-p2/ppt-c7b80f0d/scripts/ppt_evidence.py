"""Deterministic evidence verification for a paper-to-deck deliverable.

The module checks that an evidence map is mechanically consistent with the two
things it claims to describe:

* the **editable deck** actually produced (``.pptx``: slide text, tables and
  speaker notes, read through python-pptx), and
* the **original source material** (PDF text via PyMuPDF when installed, or a
  UTF-8 plain-text file).

It deliberately proves *presence*, not scientific entailment: a normalized
substring being present on a slide or page says nothing about whether the
sentence means what the author intended.  Unit conversions and other
semantic rewrites are reported as ``unsupported_conversion`` instead of being
silently accepted.

Public entry point::

    verify_evidence(evidence, deck_path, source_root) -> {
        "ok": bool,
        "problems": [issue, ...],
        "counts": {...},
        "paths": {...},
        "limits": [...],
    }

Evidence schema (one row per expected page, pages ``1..N`` each exactly once)::

    {"pages": [
      {"page": 1, "claims": [
        {"id": "c1",
         "text": "<exact selected substring of the final deck>",
         "on": "slide" | "notes",
         "source": {"file": "paper.pdf", "page": 1,
                    "quote": "<anchoring excerpt on that source page>",
                    "locator": "Table 1, row 2"}}]}],
     # optional and only checked when present:
     "sha256": {"deck": "<hex>",
                "sources": {"paper.pdf": "<hex>"}}}

Normalization is intentionally conservative: NFC, NBSP -> space, zero-width
characters removed, and whitespace runs collapsed to one space.  Case,
punctuation and wording are preserved, so matching stays literal.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import subprocess
import sys
import unicodedata
from pathlib import Path

__all__ = ["verify_evidence", "main"]

VALID_ON = frozenset({"slide", "notes"})
TEXT_SUFFIXES = frozenset({".txt", ".text", ".md", ".csv", ".tsv"})

_WS_RE = re.compile(r"\s+")
# Signed decimals / integers / scientific notation, not embedded in a word.
_NUM_RE = re.compile(
    r"(?<![\w.])[+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?(?!\w)"
)
_COMMA_RE = re.compile(r"(?<=\d),(?=\d)")


# Check explicit magnitudes in frequently confused scientific units.
# This does not attempt implicit conversion or interpret prose.
_QUANTITY_RE = re.compile(
    r'(?<![\w.])([+\-−]?\d+(?:\.\d+)?(?:[eE][+\-]?\d+)?)'
    r'\s*(%|ppm|ppb|mV|µV|μV|V|mA|µA|μA|A|kPa|MPa|Pa|kg|µg|μg|mg|g|'
    r'nm|µm|μm|mm|cm|mL|µL|μL|L|°\s*C|°\s*F|K)(?![A-Za-z])'
)


def _quantities(text):
    return {
        (float(number.replace("−", "-")), unit.replace("µ", "μ").replace(" ", ""))
        for number, unit in _QUANTITY_RE.findall(text)
    }

_LIMITS = [
    "Substring containment proves only that the text/quote is present; it never "
    "proves scientific entailment or that a claim is correctly phrased.",
    "Normalization is conservative (NFC, NBSP/zero-width removal, whitespace "
    "collapse); case and punctuation are significant.",
    "Percent/ratio and other unit conversions are not auto-accepted; they are "
    "reported as unsupported_conversion and require a manual check.",
    "Every numeric token in a claim is treated as required in its source quote; "
    "reference numbers such as 'Table 3' share the same literal rule.",
    "PDF text uses PyMuPDF or pdftotext. Unreadable anchors remain unresolved.",
    "Plain-text sources support only page 1; other page numbers are a bounds error.",
]


# ---------------------------------------------------------------------------
# errors and small helpers
# ---------------------------------------------------------------------------


class DeckError(Exception):
    """The deck could not be read as an editable pptx."""


class SourceError(Exception):
    """A source file could not be read."""


class SourceUnsupported(SourceError):
    """The source type or reader is not supported."""


class SourcePageBounds(SourceError):
    """The requested source page is outside the readable range."""


class PathEscapeError(Exception):
    """A source path would leave the allowed root."""


def _norm(text):
    """Conservative formatting normalization used for all containment checks."""

    if not isinstance(text, str):
        return ""
    text = unicodedata.normalize("NFC", text)
    text = text.replace("\u00a0", " ").replace("\u200b", "")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return _WS_RE.sub(" ", text).strip()


def _abs(path):
    try:
        return str(Path(path).resolve())
    except OSError:
        return str(path)


def _num_label(value):
    if abs(value - round(value)) < 1e-12 and abs(value) < 1e15:
        return str(int(round(value)))
    return format(value, ".12g")


def _num_close(a, b):
    return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-12)


def _extract_numbers(text):
    """Return numeric values from ``text`` with formatting-only cleanup."""

    if not isinstance(text, str):
        return []
    cleaned = text.replace("\u2212", "-")  # unicode minus -> ascii
    cleaned = _COMMA_RE.sub("", cleaned)  # 1,000 -> 1000
    values = []
    for match in _NUM_RE.finditer(cleaned):
        try:
            values.append(float(match.group(0)))
        except ValueError:  # pragma: no cover - regex makes this unlikely
            continue
    return values


def _match_numbers(claim_values, quote_values):
    """Greedily pair claim numbers with quote numbers; return unmatched claims."""

    used = [False] * len(quote_values)
    unmatched = []
    for value in claim_values:
        found = False
        for index, quote_value in enumerate(quote_values):
            if not used[index] and _num_close(value, quote_value):
                used[index] = True
                found = True
                break
        if not found:
            unmatched.append(value)
    return unmatched


def _looks_like_unit_conversion(unmatched, quote_values):
    """True when a claim number matches a quote number after a 100x rescale."""

    for value in unmatched:
        if abs(value) >= 1e300:
            continue
        for quote_value in quote_values:
            if _num_close(value * 100.0, quote_value) or _num_close(
                value / 100.0, quote_value
            ):
                return True
    return False


def _resolve_within(root, relative):
    """Resolve ``relative`` under ``root`` and reject any escape."""

    root = Path(root).resolve()
    candidate = Path(relative)
    if candidate.is_absolute():
        raise PathEscapeError("absolute paths are not allowed")
    target = (root / candidate).resolve()
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise PathEscapeError("path resolves outside source_root") from exc
    return target


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


# ---------------------------------------------------------------------------
# deck reading
# ---------------------------------------------------------------------------


def _shape_texts(shape):
    """Yield text from one shape, recursing into groups and table cells."""

    try:
        from pptx.enum.shapes import MSO_SHAPE_TYPE
    except ImportError:  # pragma: no cover - guarded by caller
        return

    if getattr(shape, "shape_type", None) == MSO_SHAPE_TYPE.GROUP:
        for child in shape.shapes:
            yield from _shape_texts(child)
        return

    if getattr(shape, "has_text_frame", False):
        yield shape.text_frame.text

    if getattr(shape, "has_table", False):
        for row in shape.table.rows:
            for cell in row.cells:
                yield cell.text


def _load_deck(deck_path):
    """Return ``[{"slide": normalized_text, "notes": normalized_text}, ...]``."""

    try:
        from pptx import Presentation
    except ImportError as exc:
        raise DeckError(
            "python-pptx is not installed; cannot read the editable deck"
        ) from exc

    try:
        presentation = Presentation(str(deck_path))
    except Exception as exc:  # noqa: BLE001 - surface any reader failure
        raise DeckError(f"cannot open deck: {exc}") from exc

    slides = []
    for slide in presentation.slides:
        parts = []
        for shape in slide.shapes:
            parts.extend(_shape_texts(shape))
        notes = ""
        if slide.has_notes_slide:
            notes = slide.notes_slide.notes_text_frame.text
        slides.append({"slide": _norm("\n".join(parts)), "notes": _norm(notes)})
    return slides


# ---------------------------------------------------------------------------
# source reading
# ---------------------------------------------------------------------------


def _read_source_page(path, page):
    """Return the text of one source page, or raise a specific SourceError."""

    if isinstance(page, bool):
        raise SourcePageBounds("page must be an integer, not a boolean")
    if page is None:
        page = 1

    suffix = path.suffix.lower()
    if suffix == ".pdf":
        try:
            import fitz  # PyMuPDF
        except ImportError:
            if type(page) is not int or page < 1:
                raise SourcePageBounds("PDF source requires a positive integer page")
            try:
                extracted = subprocess.run(
                    ["pdftotext", "-f", str(page), "-l", str(page), "-layout",
                     "-enc", "UTF-8", str(path), "-"],
                    capture_output=True, check=True, timeout=30,
                )
            except FileNotFoundError as exc:
                raise SourceUnsupported("No PyMuPDF or pdftotext found") from exc
            except (subprocess.SubprocessError, OSError) as exc:
                raise SourceError("Could not read the requested PDF page with pdftotext") from exc
            return extracted.stdout.decode("utf-8")
        try:
            document = fitz.open(str(path))
        except Exception as exc:  # noqa: BLE001
            raise SourceError(f"cannot open PDF: {exc}") from exc
        try:
            if isinstance(page, bool) or not isinstance(page, int):
                raise SourcePageBounds("PDF source requires an integer page")
            if page < 1 or page > document.page_count:
                raise SourcePageBounds(
                    f"page {page} outside PDF bounds 1..{document.page_count}"
                )
            return document.load_page(page - 1).get_text("text")
        finally:
            document.close()

    if suffix in TEXT_SUFFIXES:
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            raise SourceError(f"cannot read UTF-8 text: {exc}") from exc
        if page in (None, 1):
            return text
        raise SourcePageBounds(
            f"plain-text source supports only page 1 (got {page!r})"
        )

    raise SourceUnsupported(
        f"unsupported source type {suffix!r}; supported: PDF and UTF-8 text, Markdown or delimited data"
    )


# ---------------------------------------------------------------------------
# public API
# ---------------------------------------------------------------------------


def verify_evidence(evidence, deck_path, source_root):
    """Verify every claimed page against the deck and its source.

    Parameters
    ----------
    evidence:
        Parsed evidence dict (see module docstring).  A malformed structure is
        reported as a problem rather than raising.
    deck_path:
        Path to the final editable ``.pptx``.
    source_root:
        Directory that source ``file`` paths are resolved against.  Absolute
        paths and ``..`` escapes are rejected.

    Returns
    -------
    dict with ``ok`` (bool), ``problems`` (list of issue dicts), ``counts``,
    local ``paths`` for clicking, and ``limits``.
    """

    deck_path = Path(deck_path)
    source_root = Path(source_root)
    deck_abs = _abs(deck_path)
    source_abs = _abs(source_root)

    problems = []
    counts = {
        "deck_pages": 0,
        "evidence_pages": 0,
        "pages_expected": 0,
        "pages_verified": 0,
        "claims_total": 0,
        "claims_verified": 0,
        "claims_failed": 0,
        "duplicate_claim_ids": 0,
        "sha256_checked": 0,
    }

    def issue(kind, message, **fields):
        item = {"kind": kind, "message": message}
        item.update(fields)
        problems.append(item)
        return item

    source_pages = {}
    # --- read the deck ----------------------------------------------------
    slides = []
    if not deck_path.is_file():
        issue("deck_unreadable", f"deck does not exist: {deck_path}", path=deck_abs)
    else:
        try:
            slides = _load_deck(deck_path)
        except DeckError as exc:
            issue("deck_unreadable", str(exc), path=deck_abs)
        else:
            if not slides:
                issue("deck_empty", "deck contains no slides", path=deck_abs)
        counts["deck_pages"] = len(slides)

    # --- validate evidence structure and page coverage --------------------
    raw_pages = evidence.get("pages") if isinstance(evidence, dict) else None
    if not isinstance(raw_pages, list):
        issue("evidence_invalid", "evidence must be an object with a 'pages' list")
        raw_pages = []
    counts["evidence_pages"] = len(raw_pages)

    parsed_pages = []
    page_rows = {}
    for index, raw_page in enumerate(raw_pages):
        if not isinstance(raw_page, dict):
            issue("page_invalid", f"pages[{index}] is not an object", index=index)
            continue
        page_no = raw_page.get("page")
        if isinstance(page_no, bool) or not isinstance(page_no, int):
            issue(
                "page_invalid",
                f"pages[{index}].page must be an integer",
                index=index,
            )
            continue
        parsed_pages.append(raw_page)
        page_rows.setdefault(page_no, []).append(index)

    for page_no, rows in page_rows.items():
        if len(rows) > 1:
            issue(
                "page_duplicate",
                f"page {page_no} appears in {len(rows)} rows",
                page=page_no,
                rows=rows,
            )

    expected = set(range(1, len(slides) + 1))
    present = set(page_rows)
    for page_no in sorted(expected - present):
        issue(
            "page_missing",
            f"evidence has no row for page {page_no} (deck has {len(slides)} slides)",
            page=page_no,
        )
    for page_no in sorted(present - expected):
        issue(
            "page_extra",
            f"evidence page {page_no} is outside deck range 1..{len(slides)}",
            page=page_no,
        )

    # --- validate each claim ---------------------------------------------
    seen_ids = set()

    def check_claim(page_no, slide, claim, claim_index):
        ok = True
        where = f"page {page_no} claim[{claim_index}]"

        if not isinstance(claim, dict):
            issue("claim_invalid", f"{where} is not an object", page=page_no)
            return False

        claim_id = claim.get("id")
        if not isinstance(claim_id, str) or not claim_id.strip():
            issue(
                "claim_invalid",
                f"{where} has no non-empty string 'id'",
                page=page_no,
            )
            claim_id = None
            ok = False
        else:
            claim_id = claim_id.strip()
            if claim_id in seen_ids:
                counts["duplicate_claim_ids"] += 1
                issue(
                    "duplicate_id",
                    f"claim id {claim_id!r} is used more than once",
                    page=page_no,
                    claim_id=claim_id,
                )
                ok = False
            else:
                seen_ids.add(claim_id)
        fields = {} if claim_id is None else {"claim_id": claim_id}

        text = claim.get("text")
        normalized_text = _norm(text) if isinstance(text, str) else ""
        if not normalized_text:
            issue(
                "claim_invalid",
                f"{where} has empty 'text'",
                page=page_no,
                **fields,
            )
            ok = False

        on = claim.get("on")
        if on not in VALID_ON:
            issue(
                "claim_invalid",
                f"{where} 'on' must be 'slide' or 'notes'",
                page=page_no,
                **fields,
            )
            ok = False

        if normalized_text and on in VALID_ON and isinstance(slide, dict):
            if normalized_text not in slide[on]:
                issue(
                    "claim_text_missing",
                    f"{where} text is not an exact substring of deck {on}",
                    page=page_no,
                    location=f"slide {page_no}/{on}",
                    path=deck_abs,
                    **fields,
                )
                ok = False

        source = claim.get("source")
        if not isinstance(source, dict):
            issue(
                "source_invalid",
                f"{where} has no 'source' object",
                page=page_no,
                **fields,
            )
            return False

        locator = source.get("locator")
        extra = dict(fields)
        if isinstance(locator, str) and locator.strip():
            extra["locator"] = locator.strip()

        relative = source.get("file")
        target = None
        if not isinstance(relative, str) or not relative.strip():
            issue(
                "source_invalid",
                f"{where} source.file is empty",
                page=page_no,
                **extra,
            )
            ok = False
        else:
            try:
                target = _resolve_within(source_root, relative.strip())
            except PathEscapeError as exc:
                issue(
                    "source_invalid",
                    f"{where} source.file is unsafe: {exc}",
                    page=page_no,
                    **extra,
                )
                ok = False
            except OSError as exc:
                issue(
                    "source_invalid",
                    f"{where} source.file is invalid: {exc}",
                    page=page_no,
                    **extra,
                )
                ok = False
            else:
                if not target.is_file():
                    issue(
                        "source_missing",
                        f"{where} source file not found: {relative}",
                        page=page_no,
                        path=_abs(target),
                        **extra,
                    )
                    target = None
                    ok = False

        quote = source.get("quote")
        quote_text = quote if isinstance(quote, str) else ""
        if not _norm(quote_text):
            issue(
                "source_invalid",
                f"{where} source.quote is empty",
                page=page_no,
                **extra,
            )
            ok = False

        if target is not None and _norm(quote_text):
            source_page = source.get("page", 1)
            if source_page is None:
                source_page = 1
            try:
                if type(source_page) is not int or source_page < 1:
                    raise SourcePageBounds("source page must be a positive integer")
                lookup = (target, source_page)
                if lookup not in source_pages:
                    source_pages[lookup] = _read_source_page(target, source_page)
                page_text = source_pages[lookup]
            except SourcePageBounds as exc:
                issue(
                    "source_page_bounds",
                    f"{where}: {exc}",
                    page=page_no,
                    source_page=source_page,
                    path=_abs(target),
                    **extra,
                )
                ok = False
            except SourceUnsupported as exc:
                issue(
                    "unsupported_source",
                    f"{where}: {exc}",
                    page=page_no,
                    path=_abs(target),
                    **extra,
                )
                ok = False
            except SourceError as exc:
                issue(
                    "source_unreadable",
                    f"{where}: {exc}",
                    page=page_no,
                    path=_abs(target),
                    **extra,
                )
                ok = False
            else:
                if _norm(quote_text) not in _norm(page_text):
                    issue(
                        "quote_missing",
                        f"{where} quote not found on source page {source_page}",
                        page=page_no,
                        source_page=source_page,
                        path=_abs(target),
                        **extra,
                    )
                    ok = False
                else:
                    mismatched_units = _quantities(normalized_text) - _quantities(quote_text)
                    if mismatched_units:
                        issue(
                            "quantity_unit_missing",
                            f"{where} quantity and unit pair absent from source quote",
                            page=page_no,
                            **extra,
                        )
                        ok = False
                    claim_numbers = _extract_numbers(normalized_text)
                    if claim_numbers:
                        quote_numbers = _extract_numbers(quote_text)
                        unmatched = _match_numbers(claim_numbers, quote_numbers)
                        if unmatched:
                            labels = [_num_label(value) for value in unmatched]
                            if _looks_like_unit_conversion(
                                unmatched, quote_numbers
                            ):
                                issue(
                                    "unsupported_conversion",
                                    f"{where} numbers match only after a "
                                    "percent/ratio rescale; manual check required",
                                    page=page_no,
                                    numbers=labels,
                                    path=_abs(target),
                                    **extra,
                                )
                            else:
                                issue(
                                    "number_missing",
                                    f"{where} claim numbers absent from quote: "
                                    + ", ".join(labels),
                                    page=page_no,
                                    numbers=labels,
                                    path=_abs(target),
                                    **extra,
                                )
                            ok = False
        return ok

    page_ok = {}
    for raw_page in parsed_pages:
        page_no = raw_page["page"]
        this_ok = True
        claims = raw_page.get("claims")

        if not isinstance(claims, list):
            issue(
                "page_invalid",
                f"page {page_no} has no 'claims' list",
                page=page_no,
            )
            claims = []
            this_ok = False
        elif not claims:
            issue("page_empty", f"page {page_no} has no claims", page=page_no)
            this_ok = False

        slide = slides[page_no - 1] if 1 <= page_no <= len(slides) else None
        for claim_index, claim in enumerate(claims):
            counts["claims_total"] += 1
            if check_claim(page_no, slide, claim, claim_index):
                counts["claims_verified"] += 1
            else:
                counts["claims_failed"] += 1
                this_ok = False

        page_ok[page_no] = page_ok.get(page_no, True) and this_ok

    counts["pages_expected"] = len(slides)
    counts["pages_verified"] = sum(
        1
        for page_no in range(1, len(slides) + 1)
        if page_ok.get(page_no) and len(page_rows.get(page_no, [])) == 1
    )

    # --- optional, meaningful artifact hashes -----------------------------
    checksums = evidence.get("sha256") if isinstance(evidence, dict) else None
    if isinstance(checksums, dict):
        deck_hash = checksums.get("deck")
        if isinstance(deck_hash, str) and deck_hash.strip():
            if deck_path.is_file():
                counts["sha256_checked"] += 1
                actual = _sha256(deck_path)
                if actual.lower() != deck_hash.strip().lower():
                    issue(
                        "sha256_mismatch",
                        "deck SHA-256 does not match evidence",
                        path=deck_abs,
                        expected=deck_hash.strip().lower(),
                        actual=actual,
                    )
        source_hashes = checksums.get("sources")
        if isinstance(source_hashes, dict):
            for relative, expected_hash in source_hashes.items():
                if not isinstance(relative, str) or not isinstance(
                    expected_hash, str
                ):
                    issue(
                        "sha256_mismatch",
                        "sha256.sources entries must map file strings to hex strings",
                        path=source_abs,
                    )
                    continue
                try:
                    target = _resolve_within(source_root, relative)
                except (PathEscapeError, OSError) as exc:
                    issue(
                        "source_invalid",
                        f"sha256 source path is unsafe: {relative}: {exc}",
                        path=source_abs,
                    )
                    continue
                if not target.is_file():
                    issue(
                        "source_missing",
                        f"sha256 source file not found: {relative}",
                        path=_abs(target),
                    )
                    continue
                counts["sha256_checked"] += 1
                actual = _sha256(target)
                if actual.lower() != expected_hash.strip().lower():
                    issue(
                        "sha256_mismatch",
                        f"source SHA-256 does not match evidence: {relative}",
                        path=_abs(target),
                        expected=expected_hash.strip().lower(),
                        actual=actual,
                    )

    return {
        "ok": not problems,
        "problems": problems,
        "counts": counts,
        "paths": {"deck": deck_abs, "source_root": source_abs},
        "limits": list(_LIMITS),
    }


# ---------------------------------------------------------------------------
# command line
# ---------------------------------------------------------------------------


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Verify a paper-to-deck evidence map against a deck and sources."
    )
    parser.add_argument("--evidence", required=True, help="evidence JSON file")
    parser.add_argument("--deck", required=True, help="final editable .pptx")
    parser.add_argument("--source-root", required=True, help="directory for source files")
    parser.add_argument("--out", help="optional path to write the JSON report")
    args = parser.parse_args(argv)

    try:
        evidence = json.loads(Path(args.evidence).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        result = {
            "ok": False,
            "problems": [
                {
                    "kind": "evidence_unreadable",
                    "message": f"cannot read evidence JSON: {exc}",
                    "path": _abs(args.evidence),
                }
            ],
            "counts": {},
            "paths": {
                "deck": _abs(args.deck),
                "source_root": _abs(args.source_root),
            },
            "limits": list(_LIMITS),
        }
    else:
        result = verify_evidence(evidence, Path(args.deck), Path(args.source_root))

    report = json.dumps(result, ensure_ascii=False, indent=2)
    if args.out:
        try:
            Path(args.out).write_text(report + "\n", encoding="utf-8")
        except OSError as exc:
            print(f"could not write --out report: {exc}", file=sys.stderr)
    print(report)
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
