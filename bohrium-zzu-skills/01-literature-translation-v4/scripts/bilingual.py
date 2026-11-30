#!/usr/bin/env python3
"""Project source and restored translation ledgers into paired Markdown.

Requires Python 3.10+ and the sibling audit.py and protect.py. Rows must match
by unique source ID and order. Each pair shows its locator, translation
status, and any recorded reason. An uncertain row needs nonempty text and
a reason. An untranslated row needs empty text and a reason.

The literal blocks retain the exact source and restored translation. KEEP
markers are rejected. A valid run replaces OUTPUT_MD after validation and
cannot overwrite either input. Exit 0 on success, 2 on invalid input or I/O.
"""

import argparse
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile

sys.dont_write_bytecode = True
import audit
import protect


PARTIAL_KEEP = re.compile(r"(?<![A-Za-z0-9_])KEEP[ \t_-]*[0-9]{6,}(?![A-Za-z0-9_])", re.IGNORECASE)


def fence(text, character, minimum):
    longest = max((len(run) for run in re.findall(re.escape(character) + "+", text)), default=0)
    return character * max(minimum, longest + 1)


def literal_block(text):
    boundary = fence(text, "~", 3)
    return f"{boundary}\n{text}\n{boundary}"


def literal_field(text):
    visible = text.replace("\\", "\\\\").replace("\r", "\\r").replace("\n", "\\n").replace("\t", "\\t")
    boundary = fence(visible, "`", 1)
    return f"{boundary} {visible} {boundary}"


def paired_markdown(source, translation):
    ids = {}
    for segment in source:
        id_ = segment["id"]
        if id_ in ids:
            raise ValueError(f"segment {id_!r}: duplicate source ID")
        ids[id_] = None
    protect.validate_coverage(ids, translation)

    blocks = ["# Bilingual translation review"]
    for original, revised in zip(source, translation):
        id_ = original["id"]
        locator, source_text = original["locator"], original["source"]
        status, translation_text = revised["status"], revised["translation"]
        location = f"segment {id_!r}"
        if "reason" in revised:
            audit.require_fields(revised, location, ("reason",), allow_blank=("reason",))
        reason = revised.get("reason", "")
        if status == "untranslated" and translation_text:
            raise ValueError(f"{location}: untranslated rows require an empty translation")
        if status != "untranslated" and not translation_text.strip():
            raise ValueError(f"{location}: translated or uncertain rows require nonempty text")
        if status in {"uncertain", "untranslated"} and not reason.strip():
            raise ValueError(f"{location}: {status} rows require a nonempty reason")

        fields = {"id": id_, "locator": locator, "source": source_text,
                  "translation": translation_text, "reason": reason}
        for name, text in fields.items():
            folded = text.translate(audit.FOLD)
            if protect.TAG_PREFIX.search(folded) or PARTIAL_KEEP.search(folded):
                raise ValueError(f"{location}: unresolved KEEP placeholder in {name}")

        metadata = [f"- **Locator** {literal_field(locator)}", f"- **Status** {literal_field(status)}"]
        if reason:
            metadata.append(f"- **Reason** {literal_field(reason)}")
        blocks.extend((
            f"## {literal_field(id_)}",
            "\n".join(metadata),
            "### Source",
            literal_block(source_text),
            "### Translation",
            literal_block(translation_text),
        ))
    return "\n\n".join(blocks) + "\n"


def write_output(path, content):
    temporary = None
    try:
        with NamedTemporaryFile(mode="wb", dir=path.parent, suffix=".tmp", delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(content)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main():
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("source_json", type=Path, metavar="SOURCE_JSON")
    parser.add_argument("translation_json", type=Path, metavar="TRANSLATION_JSON")
    parser.add_argument("output_md", type=Path, metavar="OUTPUT_MD")
    args = parser.parse_args()
    try:
        source, _ = audit.validate(audit.load_json(args.source_json), args.source_json, source=True)
        translation, _ = audit.validate(audit.load_json(args.translation_json), args.translation_json, source=False)
        if args.output_md.exists() and any(
            args.output_md.samefile(path) for path in (args.source_json, args.translation_json)
        ):
            raise ValueError("output path would overwrite an input file")
        content = paired_markdown(source, translation).encode("utf-8")
        write_output(args.output_md, content)
    except (OSError, ValueError) as exc:
        print(f"bilingual.py: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
