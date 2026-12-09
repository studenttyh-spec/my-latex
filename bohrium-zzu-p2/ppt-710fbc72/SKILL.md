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

## Read the actual environment first
Never assume layout names. Probe the real file:
```
python3 "$SKILL_DIR/scripts/ppt_kit.py" inspect /input/<template>.pptx  
python3 "$SKILL_DIR/scripts/ppt_kit.py" theme   /input/<template>.pptx  
python3 "$SKILL_DIR/scripts/ppt_kit.py" inspect /input/<source>.pptx    
```
`pick_layout` selects by placeholder **type signature**, so it is robust to
renamed labels; if an assigned layout genuinely lacks a placeholder, record the
fallback rather than inventing one.

## Workflow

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

   To migrate a chart, run `inventory.py inspect SOURCE.pptx` and select its
   actual slide number and `shape_id` from the chart record. Choose a free box
   on the assigned target slide. After `build`, apply a JSON plan with
   `source_slide`, `source_shape_id`, `target_slide` and `box_emu`
   (left, top, width, height in EMU). Slide numbers are 1-based.
   ```sh
   python3 "$SKILL_DIR/scripts/native_deck.py" transfer-chart SOURCE.pptx      BASE.pptx CHART_PLAN.json OUT.pptx > chart_transfer.json
   ```
   The next transfer uses the preceding output as its base. Keep each transfer
   report with the adaptation log. Confirm both the data and the final rendered
   axes, labels and placement.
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

## Output contract
Keep the case's own `output_contract` keys. Minimum honest payload in
`/app/output`:
- `deck.pptx` on the assigned template + PDF/PNG preview
- `preservation.json` (theme fonts, size, media, key-value diff)
- `adaptation_log.json` (source page -> layout, fallbacks taken)
- `result.json` with `case_id`, status, sources, uncertainty, change records.

## Inputs / outputs
- In: source content, assigned template, `/input/case.json`, `task.md`.
- Out: template-adapted editable pptx + preview + preservation record.

## Limitations (honest)
- Chart transfer supports top-level standard charts with one embedded XLSX
  workbook. Record grouped charts, external links, additional chart parts,
  SmartArt, equations and embedded OLE that require local editing in PowerPoint.
- If a required layout is absent, the skill reports the fallback it used.
- Overflow is an estimate; preservation of *rendering* is only confirmed by a
  real LibreOffice/peer render.
- No fabricated values, citations or formal answers.

## Use the actual starting deck

When the task is a targeted edit to a supplied deck on its own layout, run
`python3 "$SKILL_DIR/scripts/native_deck.py" edit START.pptx EDITS.json OUT.pptx`.
An edit plan is an array of items such as
`{"slide": 2, "shape_id": 4, "before": "Original phrase", "after": "Revised phrase"}`.
For a note use `"target": "notes"` with the same slide and exact text fields.
Inspect shape IDs using python-pptx, and verify each old phrase is unique.
The helper preserves untouched native objects and retains text run formatting.
For text split across styled runs, work from the original deck manually and
verify the affected spans; a rejected edit does not write a new deck.

When the assignment specifies a different target template, build on that
actual template after inventorying the source. Run
`python3 "$SKILL_DIR/scripts/native_deck.py" assets START.pptx /app/work/assets`
to recover and hash original pictures, including nested groups without resampling. Track the
source slide, shape and crop when migrating each figure; apply the original crop
only if compatible with the target layout and task. Open the real source to
check native charts, animations, equations and grouped assets separately.
Verify source text, values, footnotes and speaker notes against the adapted
presentation, then render the result and record any unrecoverable objects.
