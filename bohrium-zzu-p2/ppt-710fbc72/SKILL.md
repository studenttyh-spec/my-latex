---
name: academic-template-adaptation
description: Adapt academic slides into an assigned master/layout template while preserving the source deck's identities, assets and key values. Use for "学术 PPT 模板与格式适配" / template-and-format adaptation tasks - inspect the real master/layout placeholders, rebuild pages on the correct layouts so theme fonts/colours/levels are truly inherited, preserve figure images and numeric values, and check target theme/layout independently from source image, chart, note and numeric preservation. Report honest limitations for charts, equations and layouts that cannot be edited instead of flattening them.
---

# Academic template & format adaptation

Move content into a **specific** template without destroying what the source
deck carries. The measure of success is verifiable preservation, not visual
approximation.

## When to use
- The task says 学术 PPT 模板与格式适配 / apply a template / format adaptation.
- You have source content (a starting deck or paper) and an **assigned** template
  (`.pptx`/`.potx`) whose masters/layouts must be inherited, not replaced.
- Output must be editable `.pptx` on the given template + PDF/PNG preview +
  a preservation/verification record.

Do not use for: writing the science, drawing charts, or choosing the report story.

## Runtime
Set `SKILL_DIR` to the directory containing this SKILL.md, normally
/skills/weekly-skill. Use python3; build and stage under /app/work and
write the requested files into /app/output. Read both task.md and case.json.
Copy all requested field names into /app/output/result.json, placing verified
case values in the fields and reporting missing evidence as partial.

## First command: run_case.py (preferred)

`scripts/run_case.py` is the one-command delivery runner. It inspects the real
template, calls `ppt_kit.open_template`/`ppt_kit.build`, transfers mapped native
charts in scratch, verifies the target with `inventory.inspect` and (when a
starting deck is given) source preservation with `inventory.diff`, then writes
the deck, `preservation.json`, `adaptation_log.json` and `result.json`.

```sh
python3 "$SKILL_DIR/scripts/run_case.py" \
  --case /input/case.json \
  --template /input/ASSIGNED_TEMPLATE.pptx \
  --plan /app/work/plan.json \
  --output /app/output \
  --source /input/STARTING_DECK.pptx
```

- `--template` accepts `.pptx` or `.potx`; its masters/layouts/theme and slide
  size are inherited. It is never edited.
- `--source` is optional and repeatable. A `.pptx`/`.potx` is compared as a
  starting deck; `.md`/`.txt`/`.pdf` is recorded as the actual paper. The runner
  does **not** extract or infer scientific claims from it.
- `--case` is optional for plan-only runs, but supply it whenever the task has
  `case_id`/`output_contract` fields.
- Exit code is 0 when a deck was delivered (`complete` or `partial`) and 2 when
  nothing usable was produced (`failed`). `result.json` is always written when
  the output directory is usable.

### Plan contract

The plan is JSON. `pages` is a list using exactly the existing `ppt_kit.build`
fields:

```json
{"pages": [
  {"layout": "title", "title": "Example title", "subtitle": "Example subtitle",
   "notes": ["Example speaker note"],
   "evidence": {"page": 1, "claim": "Example claim", "source": "Example source"}},
  {"layout": "content", "master_index": 0, "layout_index": 1,
   "title": "Example section", "bullets": ["Example point"],
   "notes": ["Example speaker note"],
   "evidence": {"page": 2, "claim": "Example claim", "source": "Example source"}}
]}
```

Allowed page fields: `layout`, `master_index`, `layout_index`, `title`,
`title_size`, `subtitle`, `bullets`, `picture` (`path` + `box`), `notes`,
`evidence`. Picture paths are resolved relative to the plan file. Unknown page
fields are reported and ignored.

The plan must already contain the actor-grounded claims, quotes, numbers and
citations. This skill **does not invent scientific content**. Page `evidence`
and `notes` are carried into `result.json` and `adaptation_log.json`; missing
evidence is reported as uncertainty, not filled in.

An optional top-level `native_charts` list is forwarded one item at a time to
`native_deck.transfer_chart` before rendering. Each item keeps the existing
chart-plan fields (`source_slide`, `source_shape_id`, `target_slide`,
`box_emu`). To mix multiple source decks, give each item an explicit `source`
path; with more than one `--source` deck an item without a mapped `source` is
skipped and reported. A single `--source` deck is used automatically.

With exactly one source deck, its native charts are reconciled by identity
(resolved source path + one-based slide + native shape id) against successful
transfer logs, so moved or duplicated transfers stay accounted for. A source
chart with no successful transfer is reported as an actionable `partial`
reason. If it is intentionally omitted, declare it explicitly:

```json
{"omitted_native_charts": [
  {"slide": 2, "shape_ids": [5], "reason": "Decorative chart, not part of the claim."}
]}
```

An omission needs a one-based `slide`, one or more integer shape ids and a real
nonempty `reason`; it is reported separately and never hides a different chart
or the same slot from another source. Multi-source ambiguity and decks with no
charts are unchanged.

For a case field with no standard artifact role, put the verified value under
top-level `plan.contract_values`. For a declared evidence array the runner emits
real page records. An evidence entry may reference a source file relative to the
plan or case; the runner records its hash and checks literal text quotes. Preview
page count must match the editable deck.

### Preview policy (no mocks, ever)

- Default: try an injected local renderer (`--renderer`), then a pty-free
  LibreOffice process with a private `UserInstallation` profile, private cwd and
  a hard `--render-timeout`, then (only with `--powerpoint-com`) installed
  Windows PowerPoint COM if available.
- `--preview-PDF PATH` is only for a PDF the actor has genuinely already
  rendered from the **exact final deck**. The runner verifies the PDF signature,
  copies it and records that exactness was not independently proven.
- Bare `--preview-PDF` means "require a real self-render".
- `--no-render` skips rendering.
- If no real render is produced, `preview` is `null`/`unavailable`, the result
  explains why, and **no placeholder or mock PDF is written**.

Injected renderer example (explicit argv, no shell; a JSON array of strings is
also accepted when a Windows path is awkward to quote):

```sh
python3 "$SKILL_DIR/scripts/run_case.py" ... \
  --renderer "local-render --in {pptx} --outdir {outdir}"
```

### output_contract

`case["output_contract"]` may map roles to literal filenames, or be a list of
literal filenames / `{role, filename}` objects. The small documented mapping is:

| role | accepted key aliases | default |
|-|-|-|
| deck | `deck`, `pptx`, `presentation`, `slides`, `output_deck` | `deck.pptx` |
| pdf | `pdf`, `preview`, `preview_pdf`, `rendered_pdf` | `<deck stem>.pdf` |
| preservation | `preservation`, `preserve`, `preservation_report` | `preservation.json` |
| adaptation_log | `adaptation_log`, `log`, `build_log`, `change_record`, `report` | `adaptation_log.json` |
| evidence | `evidence`, `evidence_report`, `evidence_map` | `evidence.json` |
| result | `result`, `result_json`, `summary` | `result.json` |

Filenames are literal **basenames**. Absolute paths, path separators, traversal
and Windows-reserved names are rejected and fall back to the default name with
an honest `partial` reason. Unknown original contract keys are preserved in
`result["output_contract"]` as `null`; nothing is silently dropped. `result.json`
is always written as the canonical result.

## Read the actual environment first (manual fallback)

Never assume layout names. Probe the real file:
```
python3 "$SKILL_DIR/scripts/ppt_kit.py" inspect /input/<template>.pptx
python3 "$SKILL_DIR/scripts/ppt_kit.py" theme   /input/<template>.pptx
python3 "$SKILL_DIR/scripts/ppt_kit.py" inspect /input/<source>.pptx
```
`pick_layout` selects by placeholder **type signature**, so it is robust to
renamed labels; if an assigned layout genuinely lacks a placeholder, record the
fallback rather than inventing one.

## Manual workflow (when the runner cannot be used)

1. Read the actual source deck and assigned template. Inventory the source's
   nested groups, placed images, editable charts, tables, text and notes.
   Inspect the target's actual masters, layouts and placeholder geometry.
   Sketch a source slide to target layout mapping and record which objects
   must survive and what the task authorizes changing.
2. When the case requests a limited edit to its starting deck, use that
   editable deck as the base and modify the indicated elements in place.
   When it assigns a separate target template, build on the actual template,
   mapping authorized content to compatible native placeholders. On a per-page
   build spec set both `master_index` and `layout_index` (zero based) when the
   case fixes a specific layout. Review any unplaced slots in the build log. Preserve
   original images without stretching and migrate native charts, tables and
   notes when supported. If a required native object cannot be moved, keep
   the editable partial file and record exactly what is missing.
3. After writing the first usable deck, compare source content separately
   from compliance with the assigned template:
   ```sh
   python3 "$SKILL_DIR/scripts/inventory.py" diff SOURCE.pptx OUT.pptx \
     --template TARGET.pptx --out /app/output/preservation.json
   ```
   Use per-slide findings alongside the actual mapping. Source-to-target
   size, theme, crop and layout changes can be legitimate. Compare placed
   image hashes even if package part names changed. Review missing or added
   native chart series, categories and values. The report identifies unsupported
   native objects without claiming their preservation.
4. Repair unapproved content losses. Render the actual editable PPTX and
   examine every page for readable layout, retained axes and captions,
   clipping, correct fonts and figure aspect. Preserve and describe the
   best partial deck if the case cannot be completed.

## Exact in-place edits use native_deck.py edit (separate path)

`run_case.py` is a *template delivery* path: it builds a new deck from a plan.
Do **not** use it for a case whose requirement is an exact, minimal in-place
edit of an existing deck on its own layout. For that task, use the older,
separate command:

```sh
python3 "$SKILL_DIR/scripts/native_deck.py" edit START.pptx EDITS.json OUT.pptx
```

An edit plan is an array such as
`{"slide": 2, "shape_id": 4, "before": "Original phrase", "after": "Revised phrase"}`.
For a note use `"target": "notes"` with the same slide and exact text fields.
Inspect shape IDs with python-pptx, verify each old phrase is unique, and record
that this helper preserves untouched native objects and text-run formatting.
For text split across styled runs, work from the original deck manually and
verify the affected spans; a rejected edit does not write a new deck.

## Output contract (minimum honest payload)

Keep the case's own `output_contract` keys. `run_case.py` writes:
- the editable deck on the assigned template (contract deck name or `deck.pptx`)
- a real PDF preview when a renderer is genuinely available (never a mock)
- `preservation.json` (template assignment + source evidence, key-value diff)
- `adaptation_log.json` (page -> layout, fallbacks, chart transfers)
- `evidence` inside the result/adaptation log (and `evidence.json` if requested)
- `result.json` with `case_id`, `status`, sources, artifacts, uncertainty,
  `change_record`, page evidence, preview status and honest `partial_reasons`.

## Inputs / outputs
- In: source content, assigned template, `/input/case.json`, `task.md`.
- Out: template-adapted editable pptx + real preview + preservation record.

## Limitations (honest)
- Chart transfer supports top-level standard charts with one embedded XLSX
  workbook. Record grouped charts, external links, additional chart parts,
  SmartArt, equations and embedded OLE that require local editing in PowerPoint.
- If a required layout is absent, the skill reports the fallback it used.
- Overflow is an estimate; preservation of *rendering* is only confirmed by a
  real LibreOffice/peer render. No renderer means no preview, not a fake one.
- No fabricated values, citations or formal answers.
- No network access.
