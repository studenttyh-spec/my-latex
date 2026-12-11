# Synthetic materials-measurement example

Use a fresh working directory. The generator writes the made-up source PDF,
template and JSON inputs. The Skill reads those inputs from disk.

```bash
SKILL_DIR="$PWD"
WORK="$(mktemp -d)"
python3 "$SKILL_DIR/examples/make_demo.py" "$WORK"
python3 "$SKILL_DIR/scripts/run_case.py" \
  --case "$WORK/case.json" --template "$WORK/template.pptx" \
  --plan "$WORK/plan.json" --evidence "$WORK/evidence.json" \
  --spec "$WORK/spec.json" --source-root "$WORK" --output "$WORK/output" \
  --artifact-field presentation=deck --artifact-field preview=pdf \
  --artifact-field outline=plan --artifact-field citations=evidence
```

With the dependencies and renderer installed, open `output/review.pptx`,
`output/review.pdf` and `output/result.json`. The synthetic deck has two
editable slides, native notes, and one verified source page per slide.
The result records the available artifact paths and the measured preview order.

On Windows, use `py -3` for Python. To use an installed alternative to
LibreOffice, pass `--renderer` with trusted JSON command arguments containing
`{pptx}` and `{pdf}`. See `run_case.py --help` for the complete CLI.

