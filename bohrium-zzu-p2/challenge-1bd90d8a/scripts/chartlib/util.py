"""Small shared helpers: hashing, JSON IO, label normalisation."""

import hashlib
import json
import os


def sha256_bytes(payload):
    return hashlib.sha256(payload).hexdigest()


def sha256_file(path):
    with open(path, "rb") as handle:
        return sha256_bytes(handle.read())


def sha256_json(obj):
    payload = json.dumps(obj, ensure_ascii=False, sort_keys=True,
                         separators=(",", ":")).encode("utf-8")
    return sha256_bytes(payload)


def ensure_dir(path):
    if path:
        os.makedirs(path, exist_ok=True)
    return path


def read_text(path):
    with open(path, "r", encoding="utf-8-sig") as handle:
        return handle.read()


def write_json(path, obj):
    ensure_dir(os.path.dirname(os.path.abspath(path)))
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(obj, handle, ensure_ascii=False, indent=2, sort_keys=True)
        handle.write("\n")


# Unicode glyphs that denote the micro prefix. They are typographic variants of
# the same prefix, so they compare equal without touching letter case.
_MICRO_GLYPHS = ("\u00b5", "\u03bc")  # MICRO SIGN, GREEK SMALL LETTER MU

# Characters that explicitly denote multiplication between unit factors. They
# are equivalent to a space between the factors.
_MULTIPLICATION_TOKENS = (
    "\u00b7",  # MIDDLE DOT
    "\u22c5",  # DOT OPERATOR
    "\u2219",  # BULLET OPERATOR
    "\u2022",  # BULLET
    "\u00d7",  # MULTIPLICATION SIGN
    "\u2217",  # ASTERISK OPERATOR
    "*",        # ASCII ASTERISK
)


def normalize_unit(value):
    """Canonicalise a unit label for equality checks only.

    Micro-prefix glyph variants are unified and explicit multiplication glyphs
    become whitespace, then whitespace is collapsed. Letter case and actual
    unit scales are deliberately preserved, so ``"eV"`` and ``"EV"`` or
    ``"m"`` and ``"M"`` remain distinct. Non-strings pass through unchanged.
    """
    if not isinstance(value, str):
        return value
    text = value
    for glyph in _MICRO_GLYPHS:
        text = text.replace(glyph, "\u03bc")
    for token in _MULTIPLICATION_TOKENS:
        text = text.replace(token, " ")
    return " ".join(text.split())


def label_text(label):
    """Accept a string or {text, unit} and return 'text (unit)'."""
    if label is None:
        return ""
    if isinstance(label, str):
        return label.strip()
    if isinstance(label, dict):
        text = str(label.get("text", "")).strip()
        unit = str(label.get("unit", "")).strip()
        if text and unit:
            return f"{text} ({unit})"
        return text or unit
    return str(label).strip()
