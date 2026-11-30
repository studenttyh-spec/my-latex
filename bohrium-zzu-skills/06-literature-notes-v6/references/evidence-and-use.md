# Source indexing and evidence verification

Load the `literature-notes` Skill and give the agent actual materials and the desired scope. For example, ask for a structured paper card that ties each result and limitation to the paragraph or figure that supports it. This Skill is version 5.0. It uses the agent to read and summarize the source. The bundled scripts run on Python 3.10 or later and the standard library. They need no credentials, external databases, or downloaded models.

## Build the source index

- Inspect the original material and preserve its version or file name separately from the notes. For a PDF where Poppler is available, `pdftotext -layout paper.pdf paper.txt` gets a layout-aware first pass. `pdftotext -bbox-layout paper.pdf paper.html` can locate text boxes, and `pdftoppm -f 4 -l 4 -r 150 -png paper.pdf page` renders physical page 4. Use the actual file and page range. Compare the layout with the rendered source before merging columns or continuing a paragraph across pages. If extraction fails, use available OCR and verify the region image before relying on symbols, units, or table structure.
- Use file plus section and subsection, paragraph or line range for text. Use page plus figure/table, panel, row-column, or region for graphics. Store visible labels and locations in the index rather than assigning guessed printed pages. Captions and visual regions have separate units. Use `text` for verified transcribed passages and `visual` for an actual visible region. Record a source limitation when the figure is referenced in text but unavailable to inspect.
- Freeze the index before verification. Correct extraction issues against the real material and log what changed. The index is a record of observed text and locations. Keep paraphrases and inferred content in the claim ledger.

## Audit the notes

The source index is a UTF-8 JSON object with `units`. Each unit has string `source_id`, `unit_id`, and `locator`. `kind` defaults to `text`, which requires nonempty `text`. A `visual` unit requires a real location and can omit `text`. Names form a pair, so `P001` can recur in two papers without ambiguity.

The notes file is a UTF-8 JSON object with `claims`. Each claim has a stable `id`, a `kind` of `question`, `data`, `method`, `result`, `conclusion`, `limitation`, or `other`, a nonempty `statement`, and a `status` from the table below. Use the optional `required_kinds` array for categories the case or requested scope explicitly requires. This is a check across the ledger. For multiple papers, also check the requested coverage separately for each paper and section. The original case contract defines the final output schema.

| Status | Required evidence or explanation |
| --- | --- |
| `reported` | Evidence that supports the statement |
| `inferred` | Evidence for the premises and a statement that explicitly labels the inference |
| `conflicting` | At least two distinct evidence spans, plus a statement naming the conflict |
| `not_reported` | A nonempty `reason` and `searched` unit references identifying the parts inspected |
| `unavailable` | A nonempty `reason` naming the unavailable material or why it could not be inspected |

Each `evidence` item has `source_id` and `unit_id`. The optional `mode` property defaults to `quote`. Provide one contiguous `quote` from the specified text unit. The checker tolerates whitespace reflow and Unicode canonical equivalence. Preserve signs, decimal digits, punctuation, and quote boundaries. If evidence spans multiple passages, add one item per passage. A `visual` item points to a visual unit and includes an `observation`, for example `{"source_id":"P1","unit_id":"fig3b","mode":"visual","observation":"The two plotted ranges overlap in panel B."}`. Confirm the observation against that rendered region. Each `searched` item has the relevant `source_id` and `unit_id`.

```sh
python3 scripts/verify_notes.py source-index.json notes.json -o verification.json
```

Run from the Skill directory or use `/skills/weekly-skill/scripts/verify_notes.py` on Harbor and place working ledgers in `/app/work`. Use `py -3` on Windows if needed. Exit `0` means there are no findings, `1` means structural or review findings remain, and `2` means an invalid input or command error. Review the report by claim ID and locator. For a missing anchor or quote, check the source index against the original material. The checker can flag literal numbers missing from the verified quotes of a reported claim. Check the units, scope, numbers used as labels, and any conversions in context. Confirm that the anchor supports the right population, comparison, and direction. Review inferences, visual observations, and conflicting evidence in context. Preserve justified review findings with their disposition. The validator can continue to report these for review after an agent has confirmed them.

For a reported near-copy of an English source, `negation_changed` flags differences confined to the words `no`, `not`, or `never`. For example, changing “Bench readings may not represent field drift” to “Bench readings may represent field drift” triggers an error at that quote's source locator and prevents Markdown export. Check changes to qualifiers, translations, and broader paraphrases against the original passage directly.

`clipped_numeric_quote` reports a numeric value cut off by a quote boundary. Quoting `5 mV` from `0.5 mV` would misstate the value even though the characters occur in the source. Use the whole value at the indicated locator, including its sign or exponent if present, and check the reported value against that passage before rendering the note.

## Minimal synthetic example

The following invented fragments demonstrate a result and a limitation that the scoped excerpt leaves unstated. Both numbered anchors are invented for this example.

`source-index.json`

```json
{
  "units": [
    {"source_id":"P1","unit_id":"methods-1","locator":"Example, Methods, paragraph 1","text":"The test included 24 readings from a bench instrument."},
    {"source_id":"P1","unit_id":"results-1","locator":"Example, Results, paragraph 1","text":"Median absolute deviation fell from 0.8 mV to 0.5 mV after calibration."}
  ]
}
```

`notes.json`

```json
{
  "required_kinds":["data","result","limitation"],
  "claims":[
    {"id":"N1","kind":"data","statement":"The test included 24 readings from one bench instrument.","status":"reported","evidence":[{"source_id":"P1","unit_id":"methods-1","quote":"24 readings from a bench instrument"}]},
    {"id":"N2","kind":"result","statement":"After calibration, the median absolute deviation fell from 0.8 mV to 0.5 mV.","status":"reported","evidence":[{"source_id":"P1","unit_id":"results-1","quote":"Median absolute deviation fell from 0.8 mV to 0.5 mV after calibration."}]},
    {"id":"N3","kind":"limitation","statement":"No author-stated limitation was located in the excerpt reviewed.","status":"not_reported","reason":"The supplied material contains one Methods paragraph and one Results paragraph.","searched":[{"source_id":"P1","unit_id":"methods-1"},{"source_id":"P1","unit_id":"results-1"}]}
  ]
}
```

For this synthetic example the verifier can resolve both quotes and both reviewed units. Changing the result quote to `0.8 mV to 0.4 mV` or moving it to `methods-1` should produce a finding. Render the note with the locators read from the index. A short note might read as follows.

- **Methods.** One bench instrument, 24 readings. (P1, Methods, paragraph 1.)
- **Results.** Median absolute deviation fell from 0.8 mV to 0.5 mV after calibration. (P1, Results, paragraph 1.)
- **Limitations.** The reviewed Methods and Results paragraphs contain no author-stated limitation.

Treat the timing as an observed comparison. A causal interpretation would require additional evidence.

## Generate an editable Markdown note

With the example files above, run `python3 scripts/render_notes.py source-index.json notes.json -o paper-notes.md`. The file contains three claim headings, two quoted sources and the two inspected locators for the unreported limitation. Add `"section":"Methods"` to the first source unit and `"section":"Results"` to the second to group entries by section in reading order. If two sections have the same displayed title, set their different original `section_id` values as well. Reuse the existing `source_id` and `unit_id` when several papers share the same native paragraph ID.

The renderer stops on an invalid quote, missing required field, or unsupported numerical literal. Restore the full supporting quote where it supplies the literal. For a requested conversion, keep the source value and calculation in the case's requested format and use the verifier report to locate the manual review. Confirm visual, inferred, and conflicting rows against the source and keep their review labels. The output is a view of the supplied working ledger. Shape the final `result.json` and any artifact paths to the actual case contract.
