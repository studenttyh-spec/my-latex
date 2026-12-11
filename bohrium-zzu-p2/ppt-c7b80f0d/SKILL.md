---
name: paper-to-deck
description: Convert an actual research paper into a source-verifiable, editable academic presentation on the assigned PowerPoint master and layouts. Use for 论文转学术 PPT, paper-to-slides, lab meetings and paper presentations with an explicit audience, duration, slide budget, native notes, and traceable figures or results.
---

# Paper to academic presentation

The result is a talk the assigned audience can give. Keep the paper's comparison, metric, denominator, uncertainty and scope. Use the current case's exact deliverable names and fields.

## Read the real inputs

1. Read `/input/case.json` and `/input/task.md`, locate the actual paper, template and other case files. Work under `/app/work` and deliver to `/app/output`. Set `SKILL_DIR` to this file's parent, normally `/skills/weekly-skill`.
2. Record audience, time, whether the count is exact or an upper bound, permitted formats and each original `output_contract` field. Save an honest draft result when a source is unavailable.
3. Read the actual paper and view its figure/table pages. Record PDF page numbers separately from printed page numbers when they differ. Distinguish the paper's own measurements, background, comparisons and inference. Preserve units, denominators, uncertainty, controls and scope. State observed effects, never causal or equivalence conclusions unsupported by the paper.
4. Run `python3 "$SKILL_DIR/scripts/ppt_kit.py" inspect TEMPLATE`. Choose from the actual masters and layouts. Inspect slots for titles, content and figures. The new-deck path removes existing donor sample pages. When the case requires actual starting pages to be preserved, edit or migrate them separately with the available native tools.

## Plan claims, notes and evidence

Use one main claim per slide and enough background for the stated audience. Assign timings for setup, method, primary result and its limits. Reserve notes for interpretation, transitions or likely questions. The plan contains `audience`, `duration_min`, `slide_count`, `count_mode` (`exact` or `maximum`), and ordered `pages`. Each page has `page` (1 based), `seconds`, `title`, `bullets`, `notes` and `layout` or both `master_index` and `layout_index`. When both indices are given, the final audit resolves the built slide's real layout and master and reports the page, expected and actual indices on a mismatch; plans without indices stay compatible. Set `picture.path` and `picture.box` in EMU for a needed original asset. The shape stays editable and keeps the image's proportions.

For a paper figure, inspect the source page, subpanel, axes, legend and caption. Crop the actual material by providing its PDF page, a confirmed caption fragment, and the actual bounding rectangle in PDF points:

```sh
python3 "$SKILL_DIR/scripts/crop_figure.py" --source PAPER.pdf --page N \
  --caption 'Exact visible caption fragment' --clip LEFT TOP RIGHT BOTTOM \
  --out /app/work/figure.png > /app/work/figure-origin.json
```

Check the rendered crop before using it. Put the real figure number and conditions next to it. For a scanned or non-extractable figure, inspect the page and disclose limitations. Link per-claim provenance to visible evidence rather than inventing a figure or computing a value from a chart shape.

Create an evidence map covering slides 1 through N. Each claim has `id`, exact deck text (`text`), location (`on: "slide"` or `"notes"`), and a `source` with a relative `file`, one-based PDF `page`, a `quote` verified on that page, and optional `locator` for a table cell or subpanel. Include substantive factual claims in both slide content and notes. The evidence checker tests native slide or note wording, quote presence and quantitative literals where supported. Read the actual source to check meaning and argument strength; mark unknown or OCR-dependent claims accurately.

## Build, render and verify the final delivery

```sh
python3 "$SKILL_DIR/scripts/ppt_kit.py" check-plan /app/work/plan.json
python3 "$SKILL_DIR/scripts/ppt_kit.py" build --template TEMPLATE \
  --spec /app/work/plan.json --out /app/output/deck.pptx
python3 "$SKILL_DIR/scripts/ppt_evidence.py" --evidence /app/output/evidence_map.json \
  --deck /app/output/deck.pptx --source-root /input
```

Render the exact final PPTX using the provided office renderer. Read each rendered page for clipping, missing figures, contrast, text order, font substitution and scientific fidelity. If only PNG is requested, render an internal PDF under `/app/work` (outside the output directory) for the text check, pass it as `--preview`, and do not add a dummy PDF field to `output_contract`. For figures traced with the crop helper, add the final slide number (`slide`) and native image shape ID (`shape_id`) to each provenance record; pass an array with `--figures` to check the images retained in the deck.

Map the original case keys to actual values in `/app/work/contract_values.json`. Include the evidence, sources, uncertainty and change record when requested. Resolve each required filename and field explicitly.

Case field names are arbitrary, so declare which real key is which artifact with a repeatable `--artifact-field FIELD=ROLE`. Roles are `deck`, `pdf`, `evidence` (each must be the audited file or a byte-identical copy) and `file` (any existing output). A relative value is resolved against the `result.json` directory, and every mapped path must exist inside the output directory. Explicit filenames declared by the case get a safe existence check, and a literal `output_contract` filename must match the resolved filename even for an aliased field; descriptive schemas are exempt. A named field that points away from the audited deliverable is reported as a partial result with diagnostics, while `verification` keeps the actual PPTX/PDF fingerprints. Use the actual PDF path for `--preview`. The example delivers a PDF. Use the case's real field names.

```sh
python3 "$SKILL_DIR/scripts/audit_delivery.py" --case /input/case.json \
  --plan /app/work/plan.json --evidence /app/output/evidence_map.json \
  --deck /app/output/deck.pptx --preview /app/output/deck.pdf --source-root /input \
  --contract-values /app/work/contract_values.json \
  --artifact-field editable_file=deck --artifact-field preview_pdf=pdf \
  --output /app/output/result.json
```

To run the whole loop as one command, `scripts/run_case.py` chains these steps: it builds the deck, renders a genuine PDF (a trusted `--renderer` JSON argv using `{pptx}`/`{pdf}` placeholders, or a locally installed headless LibreOffice with its own temp profile, 90 s, no shell), publishes deck + PDF + evidence and writes the audited `result.json`. Give it the same `--case`, `--template`, `--plan`, `--evidence`, `--source-root`, `--output` (a directory), `--contract-values`, `--artifact-field` and `--figures`. `--deck-name`/`--pdf-name`/`--evidence-name` fix exact artifact names, otherwise safe literal names are inferred from the declared roles. If the renderer is unavailable or a source does not verify, the useable deck and evidence are still published and an honest partial result is written - never a stub preview.

```sh
python3 "$SKILL_DIR/scripts/run_case.py" --case /input/case.json \
  --template TEMPLATE --plan /app/work/plan.json --evidence /app/output/evidence_map.json \
  --source-root /input --output /app/output --contract-values /app/work/contract_values.json \
  --artifact-field editable_file=deck --artifact-field preview_pdf=pdf \
  --artifact-field evidence_map=evidence
```

Repair missing evidence, unsupported claims, wrong layout slots or absent output first; rebuild and render the new deck. Preserve partial files and describe the exact limit if dependencies or source material prevent completion. Use the elapsed-time and tool budget from the actual case.
