#!/usr/bin/env python3
"""Audit a scientific translation against source segments using Python 3.10+.

SOURCE_JSON contains {"segments": [{"id": "...", "source": "...", "locator": "..."}]}
and may contain "glossary": [{"source": "...", "target": "...", "mode": "required"}].
Glossary mode defaults to "required" and also accepts "review".

TRANSLATION_JSON contains {"segments": [{"id": "...", "translation": "..."}]}.
An optional "status" accepts "translated" (default), "uncertain", or "untranslated".
Segment IDs are case sensitive and must be unique in each file.

The UTF-8 JSON report goes to stdout or -o REPORT_JSON. Each finding names its
segment ID, severity, code, and message, with the source locator when available.
Token differences carry sorted missing/added tokens and their occurrence counts.
Exit codes: 0 clean, 1 findings, 2 invalid input or I/O error.
Literal checks flag candidates for review. A clean report does not verify meaning.
"""

import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys
import unicodedata


FOLD = {code: code - 0xFEE0 for code in range(0xFF01, 0xFF5F)}
FOLD.update(str.maketrans("−–—µ₀₁₂₃₄₅₆₇₈₉〔〕【】", "---μ0123456789[][]"))
SUPERSCRIPTS = "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻"
SUPERSCRIPT_DIGITS = str.maketrans(SUPERSCRIPTS, "0123456789+-")
MATH_MARKER = re.compile(
    r"\\(?:begin|end)\{(?:align(?:at)?\*?|equation\*?|gather\*?|multline\*?|displaymath|math)\}"
    r"|\\[()\[\]]|(?<!\$)\${1,2}(?!\$)"
)
MATH_DELIMITERS = {r"\(": r"\)", r"\[": r"\]", "$": "$", "$$": "$$"}
CITATION_LIST = r"[0-9]+(?:\s*[,;-]\s*[0-9]+)*"
AUTHOR = (
    r"[A-Z][^\W\d_]*(?:[-'’][^\W\d_]+)*"
    r"(?:\s+(?:et\s+al\.?|等|(?:and|&)\s+[A-Z][^\W\d_]*))?"
)
YEAR = r"(?:19|20)[0-9]{2}[a-z]?"
CITATION = re.compile(
    rf"\[(?P<bracket>{CITATION_LIST})\]|<sup>(?P<sup>{CITATION_LIST})</sup>"
    rf"|\((?P<parenthetical>{AUTHOR}\s*,\s*{YEAR}(?:\s*;\s*{AUTHOR}\s*,\s*{YEAR})*)\)"
    rf"|(?P<author>{AUTHOR})\s*\(\s*(?P<year>{YEAR})\s*\)"
    r"|\\(?:cite(?:p|t|alp|author|year)?|autocite|parencite|textcite)\*?"
    r"(?P<cite_options>(?:\[[^\]\n]*\]){0,2})\{(?P<citekey>[^{}\n]+)\}"
    r"|\[(?P<pandoc>-?@[^\]\n]+)\]"
)
REFERENCE = re.compile(
    r"\\(?P<command>eqref|ref|autoref|cref|label)\{(?P<label>[^{}\n]+)\}"
    r"|(?:(?<![A-Za-z0-9_])(?:(?P<en_supp>supp(?:lementary)?\.?)\s*)?"
    r"(?P<en>fig(?:ure)?|table|eq(?:uation)?|section|appendix|chap(?:ter)?|ref(?:erence)?)\.?"
    r"|(?P<zh_supp>补充)?(?P<zh>图|表|公式|方程|章节|附录|第|文献))"
    r"\s*\(?\s*(?P<number>(?:[A-Z]?[0-9]+(?:\.[0-9]+)*"
    r"(?:[A-Z]|\s*\(\s*[A-Z](?:\s*[,;-]\s*[A-Z])*\s*\))?"
    r"|[A-Z](?![A-Za-z]))(?:\s*-\s*[A-Z]?[0-9]+[A-Z]?)?)\s*\)?"
    r"(?P<zh_suffix>节|章)?(?![A-Za-z0-9_])",
    re.IGNORECASE,
)
REFERENCE_NAMES = {
    "figure": "figure", "fig": "figure", "图": "figure", "table": "table", "表": "table",
    "equation": "equation", "eq": "equation", "公式": "equation", "方程": "equation",
    "section": "section", "章节": "section", "节": "section",
    "appendix": "appendix", "附录": "appendix", "chapter": "chapter", "chap": "chapter", "章": "chapter",
    "ref": "reference", "reference": "reference", "文献": "reference",
}
NUMBER = r"(?:[0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]+)?|[0-9]+(?:\.[0-9]+)?|\.[0-9]+)"
EXPONENT = (
    rf"(?:[eE]\s*(?P<e>[+-]?\s*[0-9]+)"
    rf"|[ \t]*[×xX·*][ \t]*10[ \t]*(?:\^[ \t]*\{{?[ \t]*(?P<power>[+-]?\s*[0-9]+)[ \t]*\}}?"
    rf"|(?P<sup_power>[{SUPERSCRIPTS}]+)))?"
)
UNIT_ATOM = (
    r"(?:[fpnumcμdkMGT]?(?:mol|kat|Hz|Pa|Da|Gy|Sv|Bq|Ohm|m|L|l|g|s|M|K|V|N|J|A|W|F|S|C|T|Ω)"
    r"|mmHg|cmH2O|kcal|cal|eV|keV|MeV|GeV|bar|rpm|bpm|min|h|hr|d|wk|°\s*[CFK]|°|%)"
)
UNIT_POWER = rf"(?:\^?[+-]?[0-9]+|[{SUPERSCRIPTS}]+)?"
UNIT = rf"{UNIT_ATOM}{UNIT_POWER}(?:[ \t]*[/·⋅][ \t]*{UNIT_ATOM}{UNIT_POWER})*"
TOKEN = re.compile(
    r"(?<![A-Za-z0-9_])(?:"
    r"(?:(?:https?://(?:dx\.)?doi\.org/|doi:\s*)?(?P<doi>10\.[0-9]{4,9}/[-._;()/:A-Za-z0-9]+))"
    r"|(?P<repository>(?:PMID|PMCID|arXiv)\s*:\s*(?:[A-Za-z.-]+/?)?[0-9]+(?:\.[0-9]+)?(?:v[0-9]+)?)"
    r"|(?P<year>[0-9]{4})(?:[-/](?P<month>[0-9]{1,2})[-/](?P<day>[0-9]{1,2})"
    r"|年\s*(?P<zh_month>[0-9]{1,2})月\s*(?P<zh_day>[0-9]{1,2})日)(?![0-9]))"
    rf"|(?:(?P<op>[<>]=?|[≤≥≈±=≠])|(?<![A-Za-z0-9_]))[ \t]*(?P<number>[+-]?{NUMBER}){EXPONENT}"
    rf"(?:[ \t]*(?P<unit>{UNIT}))?(?![A-Za-z0-9_])"
    r"|(?<![A-Za-z0-9_])(?P<identifier>[A-Za-zα-ωΑ-Ω][A-Za-z0-9α-ωΑ-Ω]*"
    r"(?:[-._][A-Za-z0-9α-ωΑ-Ω]+)*)",
)
STATUS_CODES = {"translated", "uncertain", "untranslated"}


def normalize(text):
    return unicodedata.normalize("NFC", text).translate(FOLD)


def json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def invalid_constant(value):
    raise ValueError(f"{value!r} is not a JSON value")


def load_json(path):
    try:
        return json.loads(
            path.read_text(encoding="utf-8-sig"),
            object_pairs_hook=json_object,
            parse_constant=invalid_constant,
        )
    except (OSError, ValueError, RecursionError) as exc:
        raise ValueError(f"{path}: {exc}") from exc


def require_fields(entry, path, fields, *, allow_blank=()):
    if not isinstance(entry, dict):
        raise ValueError(f"{path} must be an object")
    for key in fields:
        value = entry.get(key)
        if not isinstance(value, str) or (key not in allow_blank and not value.strip()):
            rule = "a string" if key in allow_blank else "a nonempty string"
            raise ValueError(f"{path}.{key} must be {rule}")
        if re.search(r"[\ud800-\udfff]", value):
            raise ValueError(f"{path}.{key} contains an unpaired Unicode surrogate")


def validate(data, path, *, source):
    if not isinstance(data, dict) or not isinstance(data.get("segments"), list):
        raise ValueError(f"{path}: segments must be an array")
    segments = data["segments"]
    if source and not segments:
        raise ValueError(f"{path}: segments must contain at least one source segment")

    for i, segment in enumerate(segments):
        location = f"{path}: segments[{i}]"
        if source:
            require_fields(segment, location, ("id", "source", "locator"))
            if "check_short_label" in segment and type(segment["check_short_label"]) is not bool:
                raise ValueError(f"{location}.check_short_label must be a boolean")
        else:
            require_fields(segment, location, ("id", "translation"), allow_blank=("translation",))
            segment.setdefault("status", "translated")
            require_fields(segment, location, ("status",))
            if segment["status"] not in STATUS_CODES:
                raise ValueError(f"{location}.status is invalid: {segment['status']!r}")

    glossary = data.get("glossary", []) if source else []
    if not isinstance(glossary, list):
        raise ValueError(f"{path}: glossary must be an array")
    for i, term in enumerate(glossary):
        location = f"{path}: glossary[{i}]"
        require_fields(term, location, ("source", "target"))
        term.setdefault("mode", "required")
        require_fields(term, location, ("mode",))
        if term["mode"] not in {"required", "review"}:
            raise ValueError(f"{location}.mode is invalid: {term['mode']!r}")
    return segments, glossary


def compact(text):
    return re.sub(r"\s+", "", text)


def is_escaped(text, start):
    preceding = start
    while preceding and text[preceding - 1] == "\\":
        preceding -= 1
    return (start - preceding) % 2 == 1


def math_content(text):
    markers = [match for match in MATH_MARKER.finditer(text) if not is_escaped(text, match.start())]
    bodies, spans, unmatched = [], [], []
    i = 0
    while i < len(markers):
        marker = markers[i]
        opening = marker.group()
        close = MATH_DELIMITERS.get(opening)
        if opening.startswith(r"\begin"):
            close = opening.replace(r"\begin", r"\end", 1)
        after = text[marker.end():marker.end() + 1]
        i += 1
        if opening == "$" and (not after or after.isspace() or after in ".,;:!?"):
            continue
        if close is None:
            unmatched.append(opening)
            spans.append(marker.span())
            continue

        candidate = markers[i] if i < len(markers) else None
        valid_close = candidate is not None and candidate.group() == close
        if valid_close and opening == "$":
            before = text[candidate.start() - 1]
            next_char = text[candidate.end():candidate.end() + 1]
            valid_close = not before.isspace() and not next_char.isdigit()
        if valid_close:
            kind = "inline" if opening in {"$", r"\(", r"\begin{math}"} else "display"
            body = text[marker.end():candidate.start()].strip()
            if re.fullmatch(r"[A-Za-z0-9\s=+*/^<>().,\-]+", body):
                body = re.sub(r"\s*([=+*/^<>-])\s*", r"\1", body)
            bodies.append((kind, body))
            spans.append((marker.start(), candidate.end()))
            i += 1
        elif opening != "$" or not after.isdigit():
            unmatched.append(opening)
            line_end = text.find("\n", marker.end())
            if line_end == -1:
                line_end = len(text)
            if candidate:
                line_end = min(line_end, candidate.start())
            spans.append((marker.start(), line_end))

    pieces, cursor = [], 0
    for start, end in spans:
        pieces.extend((text[cursor:start], " " * (end - start)))
        cursor = end
    pieces.append(text[cursor:])
    return "".join(pieces), bodies, unmatched


def citation_key(match):
    values = match.groupdict()
    if values["bracket"] or values["sup"]:
        return compact(values["bracket"] or values["sup"])
    if values["citekey"]:
        key = "keys " + compact(values["citekey"])
        options = " ".join(values["cite_options"].split())
        return f"{key} {options}" if options else key
    if values["pandoc"]:
        return "keys " + compact(values["pandoc"])
    author_year = values["parenthetical"] or f"{values['author']},{values['year']}"
    author_year = re.sub(r"\bet\s+al\.?|\s*等", " et al", author_year, flags=re.IGNORECASE)
    return compact(author_year.casefold())


def reference_key(match):
    if match["command"]:
        return f"{match['command']} {match['label']}"
    name = match["en"] or match["zh"]
    if name == "第":
        name = match["zh_suffix"]
    if not name:
        return None
    prefix = "supplementary " if match["en_supp"] or match["zh_supp"] else ""
    number = compact(match["number"]).upper().replace("(", "").replace(")", "")
    return f"{prefix}{REFERENCE_NAMES[name.casefold()]} {number}"


def extract(text, pattern, token_key):
    tokens = []

    def collect(match):
        token = token_key(match)
        if token is None:
            return match.group()
        tokens.append(token)
        return " " * len(match.group())

    return pattern.sub(collect, text), Counter(tokens)


def scientific_tokens(text):
    numbers, identifiers = [], []
    for match in TOKEN.finditer(text):
        if match["doi"] or match["repository"]:
            value = match["doi"] or compact(match["repository"])
            value = value.rstrip(".,;:")
            while value.endswith(")") and value.count(")") > value.count("("):
                value = value[:-1]
            identifiers.append(value)
        elif match["year"]:
            month = (match["month"] or match["zh_month"]).zfill(2)
            day = (match["day"] or match["zh_day"]).zfill(2)
            numbers.append(f"{match['year']}-{month}-{day}")
        elif match["number"]:
            sign = {"<=": "≤", ">=": "≥"}.get(match["op"], match["op"] or "")
            value = match["number"].replace(",", "")
            exponent = match["e"] or match["power"] or match["sup_power"]
            if exponent:
                exponent = compact(exponent).translate(SUPERSCRIPT_DIGITS).lstrip("+")
                negative = exponent.startswith("-")
                digits = exponent.lstrip("-").lstrip("0") or "0"
                value += f"e{'-' if negative and digits != '0' else ''}{digits}"
            if match["unit"]:
                value += " " + compact(match["unit"]).replace("⋅", "·")
            numbers.append(sign + value)
        elif any(char.isdigit() for char in match["identifier"]):
            identifiers.append(match["identifier"])
    return Counter(numbers), Counter(identifiers)


def term_pattern(term):
    left = r"(?<![A-Za-z0-9_])" if re.match(r"[A-Za-z0-9_]", term) else ""
    right = r"(?![A-Za-z0-9_])" if re.search(r"[A-Za-z0-9_]$", term) else ""
    return re.compile(left + re.escape(term) + right)


def audit_glossary(original, translated, glossary, finding):
    source_text = " ".join(original.casefold().split())
    target_text = " ".join(translated.split())
    target_folded = target_text.casefold()
    entries = [(" ".join(normalize(term["source"]).casefold().split()), term) for term in glossary]
    for source_term, term in sorted(entries, key=lambda entry: -len(entry[0])):
        # Reserve these source spans so shorter entries only match independent uses.
        source_text, matched = term_pattern(source_term).subn("\0", source_text)
        if not matched:
            continue
        target_term = " ".join(normalize(term["target"]).split())
        required = term["mode"] == "required"
        if not required:
            target_term = target_term.casefold()
        found = sum(1 for _ in term_pattern(target_term).finditer(target_text if required else target_folded))
        expected = matched if required else 1
        if found < expected:
            code = "required_term" if required else "review_term"
            counts = {"expected_count": expected, "found_count": found} if required else {}
            finding("review", code, "Check the expected glossary rendering.",
                    source_term=term["source"], expected_term=term["target"], **counts)


def is_copied_prose(source, target):
    def mask_scientific_token(match):
        word = match["identifier"]
        if word and not word.isupper() and not any(char.isdigit() for char in word):
            return match.group()
        return " "

    source = " ".join(TOKEN.sub(mask_scientific_token, source).split())
    target = " ".join(TOKEN.sub(mask_scientific_token, target).split())
    if source != target:
        return False

    # Keep short labels out of the review, including in scripts that omit word spaces.
    return (len(re.findall(r"[^\W\d_]{2,}", source)) >= 5
            or len(re.findall(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7a3]", source)) >= 12)


def is_copied_label(source, target):
    source = "".join(char for char in source.casefold() if char.isalnum())
    target = "".join(char for char in target.casefold() if char.isalnum())
    return source == target and any(char.isalpha() for char in source)


def audit_segment(original, translated, glossary, finding, *, check_untranslated_prose=False,
                  check_short_label=False):
    original, original_math, original_unmatched = math_content(original)
    translated, translated_math, translated_unmatched = math_content(translated)
    original, translated = normalize(original), normalize(translated)
    if original_unmatched:
        finding("review", "source_latex_delimiters", "Inspect unpaired source LaTeX delimiters.",
                delimiters=original_unmatched)
    if translated_unmatched:
        severity = "review" if original_unmatched else "error"
        finding(severity, "latex_delimiters", "Unpaired LaTeX delimiters in translation.",
                delimiters=translated_unmatched)

    def compare(code, label, before, after):
        if before != after:
            def evidence(delta):
                return [{"token": token, "count": delta[token]} for token in sorted(delta)]

            finding("review", code, f"Inspect changes in {label}.",
                    missing=evidence(before - after), added=evidence(after - before))

    if not original_unmatched and not translated_unmatched:
        compare("latex_count", "the count of inline or display LaTeX spans",
                Counter(kind for kind, _ in original_math), Counter(kind for kind, _ in translated_math))
        compare("latex_content", "LaTeX expressions",
                Counter(f"{kind} {body}" for kind, body in original_math),
                Counter(f"{kind} {body}" for kind, body in translated_math))

    source_prose, source_cites = extract(original, CITATION, citation_key)
    target_prose, target_cites = extract(translated, CITATION, citation_key)
    source_prose, source_refs = extract(source_prose, REFERENCE, reference_key)
    target_prose, target_refs = extract(target_prose, REFERENCE, reference_key)
    source_numbers, source_ids = scientific_tokens(source_prose)
    target_numbers, target_ids = scientific_tokens(target_prose)
    compare("numbers_or_units", "numbers, dates, signs, or units", source_numbers, target_numbers)
    compare("technical_identifiers", "technical or repository identifiers", source_ids, target_ids)
    compare("citation_markers", "citation markers", source_cites, target_cites)
    compare("reference_markers", "cross-reference markers", source_refs, target_refs)

    if check_untranslated_prose and is_copied_prose(source_prose, target_prose):
        finding("review", "unchanged_source_prose", "Check whether the source prose still needs translation.")
    elif check_untranslated_prose and check_short_label and is_copied_label(source_prose, target_prose):
        finding("review", "unchanged_requested_label", "The requested title, short caption or header still uses the source wording.")

    audit_glossary(original, translated, glossary, finding)


def audit(source, translation, glossary, *, check_untranslated_prose=False):
    findings = []
    source_counts = Counter(segment["id"] for segment in source)
    target_counts = Counter(segment["id"] for segment in translation)
    locators = {segment["id"]: segment["locator"] for segment in reversed(source)}
    targets = {segment["id"]: segment for segment in translation}

    def add(id_, severity, code, message, **evidence):
        finding = {"id": id_, "severity": severity, "code": code, "message": message}
        if id_ in locators:
            finding["locator"] = locators[id_]
        findings.append({**finding, **evidence})

    for id_, count in source_counts.items():
        if count > 1:
            add(id_, "error", "duplicate_source_id", "Duplicate source segment ID.", count=count)
        if id_ not in target_counts:
            add(id_, "error", "missing_id", "Missing translation segment.")
    for id_, count in target_counts.items():
        if count > 1:
            add(id_, "error", "duplicate_translation_id", "Duplicate translation segment ID.", count=count)
        if id_ not in source_counts:
            add(id_, "error", "unknown_id", "Translation segment ID has no source counterpart.")

    comparable = {id_ for id_, count in source_counts.items() if count == target_counts[id_] == 1}
    expected = [id_ for id_ in source_counts if id_ in comparable]
    actual = [id_ for id_ in target_counts if id_ in comparable]
    for expected_id, actual_id in zip(expected, actual):
        if expected_id != actual_id:
            add(actual_id, "error", "out_of_order", "Translation segments differ from source order.",
                expected_id=expected_id)
            break

    compared = 0
    for segment in source:
        id_ = segment["id"]
        if id_ not in comparable:
            continue
        target = targets[id_]
        if not target["translation"].strip():
            add(id_, "error", "empty_translation", "Translation text is empty.")
        if target["status"] == "uncertain":
            add(id_, "review", "uncertain", "Translation is marked uncertain.")
        if target["status"] == "untranslated":
            add(id_, "error", "untranslated", "Segment is marked untranslated.")
        if target["translation"].strip() and target["status"] != "untranslated":
            def add_for_segment(severity, code, message, **evidence):
                add(id_, severity, code, message, **evidence)

            audit_segment(segment["source"], target["translation"], glossary, add_for_segment,
                          check_untranslated_prose=check_untranslated_prose,
                          check_short_label=segment.get("check_short_label", False))
            compared += 1

    return {
        "status": "findings" if findings else "clean",
        "counts": {
            "source_segments": len(source),
            "translation_segments": len(translation),
            "compared_segments": compared,
            "errors": sum(finding["severity"] == "error" for finding in findings),
            "reviews": sum(finding["severity"] == "review" for finding in findings),
        },
        "findings": findings,
    }


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("source_json", type=Path, metavar="SOURCE_JSON")
    parser.add_argument("translation_json", type=Path, metavar="TRANSLATION_JSON")
    parser.add_argument("-o", "--output", type=Path, metavar="REPORT_JSON")
    parser.add_argument("--check-untranslated-prose", action="store_true",
                        help="Review substantial copied prose when source and target languages differ.")
    args = parser.parse_args()
    try:
        source, glossary = validate(load_json(args.source_json), args.source_json, source=True)
        translation, _ = validate(load_json(args.translation_json), args.translation_json, source=False)
        report = audit(source, translation, glossary, check_untranslated_prose=args.check_untranslated_prose)
        content = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
        if args.output:
            for input_path in (args.source_json, args.translation_json):
                if args.output.exists() and args.output.samefile(input_path):
                    raise ValueError("report output path would overwrite an input file")
            args.output.write_text(content, encoding="utf-8")
        else:
            sys.stdout.write(content)
    except (ValueError, OSError) as exc:
        print(f"audit.py: {exc}", file=sys.stderr)
        return 2
    return 1 if report["findings"] else 0


if __name__ == "__main__":
    sys.exit(main())
