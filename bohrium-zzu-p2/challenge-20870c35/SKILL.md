---
name: evidence-based-report-organization
description: Organize given research material into a purpose-built academic talk - fix the report goal, audience, duration and slide budget, then lay out a claim-per-page narrative order with an evidence anchor and a confidence label per page, plus a Q&A backup plan. Use for "学术汇报内容组织" / report content organization tasks where the work is choosing what goes on each page, in what order, and how strongly to state it - not writing the science. Do not use for paper close-reading, prose polishing or drawing figures.
---

# Evidence-based report organization

Given already-produced research material, decide *what goes on each page, in
what order, and how strongly to claim it*, for a **specific** goal, audience and
time box. This package is about organization and traceability, not authorship.

## When to use
- The task says 学术汇报内容组织 / organize a talk / audience-and-time slide plan.
- You have source material (paper, results, prior slides) and a report purpose
  (group meeting, defense, review) with an audience and a time/slide budget.
- Output must be a page-ordered outline + evidence map + Q&A prep, buildable
  into an editable deck with real speaker notes.

Do not use for: literature review writing, generating new results, figure design.

## Runtime
Set `SKILL_DIR` to the directory containing this SKILL.md, normally
/skills/weekly-skill. Use python3; build and stage under /app/work and
write the requested files into /app/output. Read both task.md and case.json.
Copy all requested field names into /app/output/result.json, placing verified
case values in the fields and reporting missing evidence as partial.

## Organize the supplied case

1. Read the task, case JSON, source material, and assigned template or starting deck. Use
   the actual audience, time limit, required slide count, and output field names. Inspect
   the supplied layouts with `python3 "$SKILL_DIR/scripts/ppt_kit.py" inspect TEMPLATE.pptx`.
2. Set a talk goal and decide what the audience already knows, what it needs to see,
   and what it may challenge. Plan one main claim per slide, with timings in
   `pages[].seconds`, a transition, evidence, and caveats. Reserve time for
   audience questions when requested. Prepare likely questions, direct answers,
   and the page or source that supports each answer.
3. For every substantive claim, put the same `claim` in its plan and evidence
   rows. Record the actual source path, a 1-based PDF page, a figure/table/section
   locator, and the complete short supporting quote in `source_ref`. Keep
   `source` as a readable label and identify evidence strength explicitly. Match
   quoted values, units, denominators, comparisons and conditions to the original.
   For a chart, check the panel, axes, baseline and uncertainty visually. If source
   text is unavailable, preserve the locator and document manual confirmation or
   uncertainty in the result. The quote check establishes that the words appear.
   The case author must decide whether they support the claim.
4. Write a slide spec with the template layout, editable content, short visible
   citation and native speaking notes for each page. Include explanations and
   transitions in the notes. Use an optional `visible_claim` in the plan when
   the exact visible title or bullet differs from the evidence-map wording.
   For an edit or adaptation case, edit the actual starting deck in place on
   a work copy and pass that file via `--existing-deck`.
5. Run the command below, inspect the native deck and the rendered pages, and
   correct missing text, clipped labels, unreadable figures, fonts or colour.
   Record the edits, the inspected sources, and any limits in the case output.
   Use a dedicated output directory. Save the plan/evidence early if later
   rendering may take time.

## Build and verify the deliverables

Create the slide plan, page evidence and build spec in the work directory.
Use the artifact flags that match the case's actual `output_contract` keys.
This command uses the installed headless LibreOffice and PyMuPDF.

```bash
python3 "$SKILL_DIR/scripts/run_case.py" \
  --case /input/case.json --template /input/template.pptx \
  --plan org_plan.json --evidence evidence_map.json --spec spec.json \
  --source-root /input --output /app/output \
  --artifact-field editable_deck=deck --artifact-field rendered_preview=pdf \
  --artifact-field page_plan=plan --artifact-field page_evidence=evidence
```

- Set `--artifact-field FIELD=deck|pdf|plan|evidence|file` for case fields that
  name artifacts. `file` copies the supplied slide spec. Use a role once.
  A declared filename with the correct extension is used when available. Put
  verified values for other case fields in `plan.contract_values`.
- For an available local renderer, supply a trusted JSON argv list via
  `--renderer`. Include `{pptx}` and `{pdf}` as argument placeholders.
  See [the runnable example](examples/example_invocation.md) for setup.
- Evidence rows keep a human-readable `source` and a
  `source_ref: {file, page, quote, locator}`. PDF quotes are checked on the
  stated 1-based page. Text/Markdown files use a section locator and may omit
  `page`. Page numbering refers to the file, including any cover.
- A complete run verifies the fixed brief, native slide count, editable deck
  claims and notes, and the same claims in the exact preview page order.
  The result lists case-contract fields, sources, issues, checked measurements,
  available artifacts and a change record. Partial delivery retains available
  files. Read `result.json` even when the command exits zero.

`ppt_kit.py check-organization PLAN EVIDENCE --exact-slides N --deck DECK`
remains available for checking a prebuilt deck. The ordinary checker also
accepts a slide budget when an exact count is absent.
