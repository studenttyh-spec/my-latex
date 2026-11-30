#!/usr/bin/env python3
"""Write an original synthetic PDF for the reading-order example."""

import argparse
from pathlib import Path


def text_at(x, y, text, size=11):
    literal = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    return f"BT /F1 {size} Tf 1 0 0 1 {x} {y} Tm ({literal}) Tj ET\n"


def stream(rows, graphics=""):
    data = (graphics + "".join(text_at(*row) for row in rows)).encode("ascii")
    return b"<< /Length %d >>\nstream\n%sendstream" % (len(data), data)


def make_pdf(use_structure_sample=False, use_table_sample=False):
    two_columns = [
        (40, 777, "SYNTHETIC LAYOUT SAMPLE", 9),
        (42, 714, "A synthetic report for checking the reading order of two columns", 16),
        (333, 652, "R1 The right column follows the left column."),
        (42, 650, "L1 First read the entire left column."),
        (333, 633, "R2 Continue here before the wide separator."),
        (42, 633, "L2 Then move to the next left-column line."),
        (333, 614, "R3 This is the final line on the upper right."),
        (42, 615, "L3 This is the final line on the upper left."),
        (42, 535, "This full-width line separates the upper columns from the lower columns.", 13),
        (333, 469, "R4 The lower right follows the lower left."),
        (42, 468, "L4 The lower band begins with this column."),
        (333, 451, "R5 Verification ends with this right-column line."),
        (42, 450, "L5 Do not jump to the right after L4."),
        (42, 28, "Synthetic footer, printed label i", 9),
    ]
    single_column = [
        (42, 710, "Single column control", 16),
        (42, 645, "S1 This page contains one column with a long line across the center of the page."),
        (42, 625, "S2 The text layer keeps punctuation such as parentheses (example) and a minus sign - intact."),
    ]
    if use_structure_sample:
        two_columns = [
            (42, 780, "FIELD SENSOR STUDY", 8),
            (42, 700, "Reading fixed-pattern variation", 19),
            (42, 650, "Abstract", 13),
            (42, 623, "This study follows a synthetic bench calibration.", 11),
            (42, 554, "1 Introduction", 14),
            (42, 528, "The sensor design admits direct verification.", 11),
            (42, 473, "1.1 Acquisition", 12),
            (42, 449, "Calibration was run after a fixed warm-up.", 11),
            (42, 68, "* Calibration note: no field readings were collected.", 9),
            (292, 25, "1", 9),
        ]
        single_column = [
            (42, 780, "FIELD SENSOR STUDY", 8),
            (42, 701, "2 Results", 14),
            (42, 669, "Table 1. Drift by sensor group.", 11),
            (42, 566, "E = mc^2 (1)", 11),
            (42, 502, "Fig. 2. Representative drift trace.", 11),
            (42, 426, "References", 14),
            (42, 398, "[1] A. Example and R. Sample. Calibration, 2025.", 11),
            (292, 25, "2", 9),
        ]
    table_lines = ""
    if use_table_sample:
        single_column = [
            (50, 665, "Table 1. Sensor drift by group."), (58, 620, "Group"),
            (260, 620, "Measured drift"), (58, 580, "Quartz"), (180, 580, "-1.25 mV"),
            (304, 580, "95%"), (58, 540, "Glass"), (180, 540, "2.50 mV"), (304, 540, "N/A"),
            (50, 490, "This paragraph belongs to the surrounding article."),
        ]
        table_lines = "".join(f"50 {y} m 395 {y} l S\n" for y in (645, 605, 565, 525))
        table_lines += "".join(f"{x} {605 if x == 285 else 645} m {x} 525 l S\n" for x in (50, 170, 285, 395))
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [4 0 R 6 0 R 8 0 R] /Count 3 >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    for contents, rows in ((5, two_columns), (7, single_column), (9, [])):
        objects.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 600 800] "
                       b"/Resources << /Font << /F1 3 0 R >> >> /Contents %d 0 R >>" % contents)
        objects.append(stream(rows, table_lines if contents == 7 else ""))
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, obj in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf.extend(b"%d 0 obj\n%s\nendobj\n" % (number, obj))
    xref = len(pdf)
    pdf.extend(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1))
    for offset in offsets:
        pdf.extend(b"%010d 00000 n \n" % offset)
    pdf.extend(b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref))
    return pdf


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    sample = parser.add_mutually_exclusive_group()
    sample.add_argument("--structured-example", action="store_true", help="use the scientific structure example")
    sample.add_argument("--table-example", action="store_true", help="place a ruled table on physical page 2")
    args = parser.parse_args()
    with args.output.open("xb") as handle:
        handle.write(make_pdf(args.structured_example, args.table_example))
