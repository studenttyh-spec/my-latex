# Usage, exact-span protection and bilingual review

## Invoke the Skill

Install the directory as an Agent Skill or load `SKILL.md` into an agent that can read the supplied materials. For example, ask it to use `scientific-translation-audit` for a Simplified Chinese translation with paragraph-level bilingual alignment and supporting locations. This is version 4.0. On Harbor the Skill is installed at `/skills/weekly-skill` and the materials are provided under `/input`. The scripts require Python 3.10 or newer and the standard library. Translation remains the agent's job.

The UTF-8 source JSON contains an ordered `segments` list and an optional `glossary` list. Each source row has `id`, `source`, and `locator` strings. A glossary entry has `source` and `target` strings, with optional `mode` of `required` or `review` (default `required`). Use `review` for forms that legitimately vary with sense or grammar. The draft and restored translation have an ordered `segments` list whose rows use the same `id` with `translation` text and optional `status` of `translated`, `uncertain`, or `untranslated` (default `translated`). Include a nonempty `reason` string for any `uncertain` or `untranslated` row. An uncertain row has a usable draft. An untranslated row has `"translation":""`. Retain these IDs, locators, and sentence mappings for the final case-specific output.

## Protect, translate, audit and project one batch

```sh
python3 scripts/protect.py prepare source.json masked-source.json
# Translate the masked prose while reading the original and glossary. Write draft.json.
python3 scripts/protect.py restore source.json draft.json translation.json
python3 scripts/audit.py source.json translation.json --check-untranslated-prose -o audit.json
python3 scripts/bilingual.py source.json translation.json review.md
```

Run from the Skill directory or use the same scripts under `/skills/weekly-skill/scripts` on Harbor. Keep ledgers and reports under `/app/work` in that runtime. On Windows, `py -3` can select the installed Python 3 interpreter. Use `--check-untranslated-prose` when the request changes language. This detects substantial prose copied from the source and leaves language judgment to the reviewer.

For a short heading or column label that must also be translated, set `"check_short_label": true` on its source row. A row such as `{"id":"H1","source":"Experimental Setup","locator":"p. 2, section heading","check_short_label":true}` reports `unchanged_requested_label` if the target is still `experimental setup.`. It clears when translated to `实验设置`. Apply the flag to language-bearing text that the case requires in the target language. An unmarked unit, abbreviation, or agreed invariant label keeps the ordinary audit behavior.

`prepare` masks recognized formulas, common numeric tokens, and citation spans with placeholders such as `[[[KEEP_000001]]]`. Consult the original during translation to preserve the relationship between each token and its subject, qualifier, or label. Keep the placeholders exactly once and in the correct source row. Restore with the same source batch and order used for `prepare`. The protection commands exit `0` on success and `2` on errors. A validation failure reports the affected ID and leaves the last valid translation file available. Correct the indicated row and rerun. If the protected route remains unsuitable for a required reformat or difficult passage, translate the affected row from the unmasked source. Check its exact symbols and meaning directly, then merge the verified row and record the method. Remove placeholder text from user-facing deliverables.

The post-restore audit checks source row coverage, formulas, values, units, technical identifiers, citations and figure/table references. It matches longer source terms before shorter overlapping entries and reports insufficient occurrences of required target spellings. Review deliberate omissions, sense changes, or approved conversions against their located source. Audit exit `0` means no findings, `1` means errors or review candidates, and `2` means invalid input or a command error. Resolve evidence by ID and record dispositions. A numeric token retained in the wrong study group can still pass literal checks, so review values and conditions in context.

The Markdown projector pairs each exact source block with its restored translation in the source's order. It displays ID, locator, translation status and any recorded reason. It validates matching IDs and order, rejects leaked KEEP markers, and requires reasons for unresolved rows. A successful run exits `0` and replaces a previous review at the same path. An input, validation or write error exits `2` and preserves the previous review. The projector refuses to overwrite either input ledger. Use this file directly when its form suits the requested Markdown output, or keep it as an internal review and derive the required editable, rendered or structured output from the same ledger. Apply the case's file names and output schema.

## Trace the details that can change meaning

- For sentence-level tasks use a sentence ID and an exact source sentence or pinpoint. If the target naturalizes one source sentence into two target spans, record both spans with the same source ID. Reassemble them into the contract's parent structure in source order.
- For table details record the cell ID, row and full column header path, visible value and unit, and applicable notes. Check the target cell against those fields before comparing aggregate values. The same two values in opposite columns can pass a paragraph-level numeric inventory.
- For a consequential wording choice record the short source wording, the target wording and what it governs. For example, check that “not all trials met the threshold” retains the partial scope of `all` and that “at least 5 mg” retains an inclusive lower bound. Preserve differences between “only if” and “if,” and check each group against the value attached by “respectively.”

Start with one short batch that includes a representative hard unit, such as a table header with a footnote or a sentence with both a comparator and citation. Save its restored and checked rows before taking the next coherent range. Keep notes and linked table cells in the same batch. Regenerate the paired review from the matching source and target IDs each time and reserve time to validate the final case fields and paths.

## Minimal synthetic example

This invented English-to-Chinese example begins with `source.json`.

```json
{
  "segments": [
    {"id":"D01-P001-001","source":"At 0.25 kPa, the optical depth did not exceed $d_0$ [7, 9].","locator":"Example excerpt, p. 1, paragraph 1"}
  ],
  "glossary": [{"source":"optical depth","target":"光学厚度","mode":"required"}]
}
```

The example `draft.json` retains the placeholders supplied by `prepare`.

```json
{
  "segments": [
    {"id":"D01-P001-001","translation":"在 [[[KEEP_000001]]] 下，光学厚度未超过 [[[KEEP_000002]]] [[[KEEP_000003]]]。","status":"translated"}
  ]
}
```

After restoration, `review.md` shows `D01-P001-001`, its original at the recorded locator, `translated` status, and the paired translation below.

> 在 0.25 kPa 下，光学厚度未超过 $d_0$ [7, 9]。

The clean example has one compared segment and no findings. Deleting a placeholder from the draft makes `restore` fail on `D01-P001-001`. Changing `0.25 kPa` to `0.52 kPa` in the restored text yields an audit finding. A leaked marker in the restored ledger causes the projector to reject the update. The paired review confirms that “未超过” preserves the negated threshold and that the pressure remains the condition for the same observation.

## Review and maintain the workflow

Keep case-specific glossary entries with their sources and review them before reusing them across fields. A context-specific sense may warrant a separate `review` entry instead of a global requirement. For a repeatable comparison, start both runs from the same actual scope, supplied glossary, model and time budget. Measure requested-unit coverage, preservation of evidence and scientific meaning, and review effort using source-backed checks. The local example exercises the interface. Official case outcomes and comparisons require the platform's evaluation records.
