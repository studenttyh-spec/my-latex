# evidence-based-report-organization skill package

- **Package id:** `challenge-20870c35`
- **Version:** 0.3.0 (2026-12)
- **Topic:** 学术汇报内容组织 - organize pages around audience, time and evidence.
- **License:** text-only, no binaries shipped. Assets generated at runtime.

## What it is
A narrow Skill that turns source material into a *purpose-built* talk: a fixed
goal/audience/time/slide budget, a claim-per-page narrative order with evidence
anchors and confidence labels, and a Q&A backup plan - then builds an editable
deck with native notes. Ships the shared python-pptx helper
`scripts/ppt_kit.py` (with `check-plan`, `check-evidence`, and the cross-file
`check-organization`).

## Dependencies

Python 3.9 or later with `python-pptx` and `PyMuPDF`. Install these with
`python3 -m pip install python-pptx PyMuPDF`. Use `py -3` on Windows.
Install or discover LibreOffice for PDF export. For another installed
renderer, supply a trusted command through `--renderer`.

## Run the Skill

Follow [SKILL.md](SKILL.md) for evidence collection, page planning, and the
verified deliverable command. [The runnable example](examples/example_invocation.md)
generates a generic template, a source PDF and a two-page talk for a synthetic
materials measurement. This example exercises the actual CLI.

### Input files

| File | Content |
| --- | --- |
| Case JSON | Case identifier, provided constraints, and original `output_contract` keys |
| PPTX template | Actual master and layouts supplied for the case |
| Plan JSON | Goal, audience, duration, slide count, question preparation and numbered pages with claims, time and transitions |
| Evidence JSON | Numbered pages, matching claims, evidence strength, readable source labels and source references |
| Spec JSON | Page layout, title, bullets, native notes and optional figure path and box |
| Optional adapted deck | A working copy of the supplied starting deck, edited in place and passed through `--existing-deck` |

The core filenames default to `deck.pptx`, `deck.pdf`, `org_plan.json`
and `evidence_map.json`. Use `--artifact-field` for original contract keys
and provide verified custom values in `plan.contract_values`.
Results are recorded in `result.json`. `ok` denotes a completed technical
check, `partial` identifies unresolved evidence or deliverable problems,
and `failed` identifies invalid inputs. Inspect the result to determine
which files can be used.

### Diagnostics

- `python3 scripts/ppt_kit.py inspect TEMPLATE.pptx` discovers layouts and placeholders.
- `python3 scripts/ppt_kit.py check-organization PLAN EVIDENCE --exact-slides N --deck DECK`
  checks the native deck, exact count, notes, and visible claims. Leave
  `--exact-slides` off when the caller only specifies a maximum budget.
- Compare cited numbers, units and figure panels with the source. Inspect
  the rendered file for visual legibility and confirm the speaking notes,
  narrative and conclusion strength for the requested audience.
