---
name: academic-template-adaptation
description: Adapt academic slides into an assigned master/layout template while preserving the source deck's identities, assets and key values. Use for "学术 PPT 模板与格式适配" / template-and-format adaptation tasks - inspect the real master/layout placeholders, rebuild pages on the correct layouts so theme fonts/colours/levels are truly inherited, preserve figure images and numeric values, and verify that theme fonts, slide size, media and key values survive. Report honest limitations for charts, equations and layouts that cannot be edited instead of flattening them.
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
python3 "$SKILL_DIR/scripts/ppt_kit.py" inspect /input/<template>.pptx   REM masters/layouts/placeholders
python3 "$SKILL_DIR/scripts/ppt_kit.py" theme   /input/<template>.pptx   REM major/minor fonts
python3 "$SKILL_DIR/scripts/ppt_kit.py" inspect /input/<source>.pptx     REM source identities
```
`pick_layout` selects by placeholder **type signature**, so it is robust to
renamed labels; if an assigned layout genuinely lacks a placeholder, record the
fallback rather than inventing one.

## Workflow
1. Inventory the template (masters, layouts, placeholder idx/type) and the
   source (theme fonts, slide size, `ppt/media/*`, key numeric values).
2. Map each source page to a template layout by placeholder signature.
3. Rebuild via `ppt_kit.py build` on the real template. Do **not** set font
   names or colours unless required - leaving them unset preserves the theme.
4. Geometrically adapt figures with `contain_picture` (contain, never stretch).
5. Verify preservation:
   ```
   python3 "$SKILL_DIR/scripts/ppt_kit.py" preservation /input/<source>.pptx work/out.pptx
   ```
   Confirms `theme_fonts_equal`, `slide_size_equal`, and lists media before/after.
6. Keep key values. Diff source vs output text to prove numbers, units, figure
   numbers and captions were not altered:
   ```
   python3 "$SKILL_DIR/scripts/ppt_kit.py" diff /input/<source>.pptx work/out.pptx
   ```
7. Render to PDF/PNG; confirm pptx == render; record fonts and versions.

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
- Charts, SmartArt, equations and embedded OLE are **not** edited here; keep the
  original image/object and state the limitation rather than rasterizing or
  silently reshaping it.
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
to recover and hash original top-level pictures without resampling. Track the
source slide, shape and crop when migrating each figure; apply the original crop
only if compatible with the target layout and task. Open the real source to
check native charts, animations, equations and grouped assets separately.
Verify source text, values, footnotes and speaker notes against the adapted
presentation, then render the result and record any unrecoverable objects.
