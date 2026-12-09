---
name: paper-to-deck
description: Turn a provided paper PDF or paper-derived research material into an evidence-anchored, editable academic deck (pptx) using the case's own master/layout template. Use for "论文转学术 PPT" / paper-to-slides tasks - extract the paper main line (question, method, key results, limitations), plan a claim-per-page narrative order, bind every page to a figure/table/section anchor, write real native speaker notes, and prepare a rendered preview for inspection. Do not use it to write the science, draw new charts, or polish prose.
---

# Paper to academic deck (paper-to-deck)

Convert one paper (or already-extracted research material) into a *speakable*,
*verifiable*, *editable* academic deck. The unit of design is the **page claim**,
not the paragraph.

## When to use
- The task says 论文转学术 PPT / paper to slides / 学术汇报幻灯片.
- Input is `/input/case.json` + `task.md`, plus the actual paper PDF/material
  and an assigned template (`.pptx` / `.potx`) under `/input`.
- Output must be an editable `.pptx` built on the **given** master/layouts,
  with per-page evidence anchors and a PDF/PNG preview.

Do **not** use for: literature review writing, scientific figure design,
academic prose polishing, or generating results the paper does not contain.

## Read the actual environment first
Locate this SKILL.md in the loaded Skill directory, normally /skills/weekly-skill.
Set `SKILL_DIR` to its absolute parent path and use the runtime's `python3`
interpreter. Work in `/app/work`; create `/app/output` before writing.
Inspect the actual files:
```
python3 "$SKILL_DIR/scripts/ppt_kit.py" inspect /input/<template>.pptx
python3 "$SKILL_DIR/scripts/ppt_kit.py" theme   /input/<template>.pptx
```
Parse the PDF yourself (e.g. `pdfplumber`/`pymupdf` if present, otherwise use the advertised PDF text extractor. Inspect actual page renders for tables, OCR, multipanel captions and formulas). Record page/section/figure/table
coordinates as you go; they become the evidence anchors.

## Workflow
1. **Main line.** From the paper, write a 4-6 beat skeleton:
   *problem -> gap -> method -> key results -> limitations -> takeaway*.
   Each beat is one page claim expressed as a sentence.
2. **Page plan.** One claim per page; 2-5 support bullets; decide which
   figure/table belongs to which page. Keep the assigned audience, time and
   slide-count budget from `case.json`/`task.md` fixed.
3. **Evidence map.** Produce a JSON map with one row per page:
   `{"page": n, "claim": "...", "source": "Fig.2 / Sec.3.4 / Table 1", "strength": "..."}`.
   Validate it:
   ```
   python3 "$SKILL_DIR/scripts/ppt_kit.py" check-evidence evidence_map.json
   ```
4. **Build the deck** on the real template:
   ```
   python3 "$SKILL_DIR/scripts/ppt_kit.py" build --template /input/tpl.pptx --spec spec.json --out /app/output/deck.pptx
   ```
   `spec.json` is an object with a `pages` array, each with `layout` (title/section/content/
   two_content/title_only), `title`, `bullets`, optional `picture` (real figure
   crop, contained not stretched), `notes`, and the page's `evidence` row.
5. **Native notes.** Every page gets a `notes` array written for speaking
   (transition, emphasis, expected question) - never a copy of the on-slide text.
6. **Render + check.** Export to PDF/PNG (LibreOffice or the advertised
   equivalent) and confirm the pptx matches the render. Record fonts, template
   and file versions. Copy values using their stated denominator, uncertainty
   and metric definition. A nonsignificant result only supports a bounded
   statement about the observed comparison. Match exact slide count and the
   rendered content to every row of the evidence map. If the template has
   placeholder examples, use its layouts but replace the sample slides.

## Output contract (per case)
Keep the case's own `output_contract` keys; do not invent a shadow schema.
Minimum honest payload under `/app/output`:
- `deck.pptx` (real, editable, template-based) + rendered `deck.pdf` / PNG
- `evidence_map.json` (page -> source anchor)
- `result.json` with `case_id`, status, sources, uncertainty, change records.

## Inputs / outputs
- In: paper PDF/material, assigned template, `/input/case.json`, `task.md`.
- Out: editable `.pptx`, PDF/PNG preview, evidence map, notes, `result.json`.

## Invocation (exact, SAFE synthetic example)
See `examples/example_invocation.md`. Fixtures live in `fixtures/`.

## Limitations (honest)
- Overflow reporting is an **estimate**; confirm on the rendered PDF/PNG.
- Charts/SmartArt/equations are not edited by this skill; keep the original
  figure image and note the limitation instead of flattening the meaning.
- The skill never fabricates data, citations, metrics or answers. Missing
  material must be reported as missing/partial, not filled in.
