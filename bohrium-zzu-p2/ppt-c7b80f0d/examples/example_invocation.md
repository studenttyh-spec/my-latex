# Local synthetic example

Run from the Skill directory with Python 3, python-pptx and a PowerPoint-compatible renderer.

```sh
PKG="$(pwd)"
WORK="$(mktemp -d)"
python3 -c 'from pptx import Presentation; import sys; Presentation().save(sys.argv[1])' "$WORK/template.pptx"
python3 "$PKG/scripts/ppt_kit.py" inspect "$WORK/template.pptx"
python3 "$PKG/scripts/ppt_kit.py" check-plan "$PKG/fixtures/spec.json"
python3 "$PKG/scripts/ppt_kit.py" build --template "$WORK/template.pptx" \
  --spec "$PKG/fixtures/spec.json" --out "$WORK/deck.pptx"
python3 "$PKG/scripts/ppt_evidence.py" --evidence "$PKG/fixtures/evidence_map.json" \
  --deck "$WORK/deck.pptx" --source-root "$PKG/fixtures"
soffice --headless --convert-to pdf --outdir "$WORK" "$WORK/deck.pptx"
```

With PowerPoint, export the produced presentation to `$WORK/deck.pdf` in
place of the LibreOffice command. Use the same editable file and inspect its
rendered slides. For a complete final audit, place these illustrative case files
in the work directory and use the command below:

```sh
printf '%s\n' '{"case_id":"SYNTHETIC-PAPER-TO-DECK","output_contract":{"editable_file":"deck.pptx","preview":"deck.pdf"}}' > "$WORK/case.json"
printf '%s\n' '{"editable_file":"deck.pptx","preview":"deck.pdf"}' > "$WORK/values.json"
python3 "$PKG/scripts/audit_delivery.py" --case "$WORK/case.json" \
  --plan "$PKG/fixtures/spec.json" --evidence "$PKG/fixtures/evidence_map.json" \
  --deck "$WORK/deck.pptx" --preview "$WORK/deck.pdf" --source-root "$PKG/fixtures" \
  --contract-values "$WORK/values.json" --output "$WORK/result.json"
```

This synthetic example expects five editable slides, native notes and the
illustrative endpoint counts 42/60, 54/60 and 44/60. The numbers describe the
synthetic fixture only. Change a page number or a quote and verify that the
audit records a partial result and identifies the failing check.
