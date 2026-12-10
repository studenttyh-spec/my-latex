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

## Read the actual environment first
```
python3 "$SKILL_DIR/scripts/ppt_kit.py" inspect /input/<template>.pptx
```
Read `/input/case.json` and `task.md` for the **fixed** audience, duration and
slide count. Use those verbatim; do not loosen them.

## Workflow
1. **Goal -> checkable target.** Turn "what should this talk achieve" into a
   testable statement (e.g. "reviewers accept the method is novel") and derive
   page count / time / claim strength from it.
2. **Audience model.** Note prior knowledge, concerns and likely challenges;
   this sets how much background and evidence depth each page carries.
3. **Narrative order.** On the problem->method->results->conclusion spine,
   choose a path with a hook and a deliberate build-up - not the paper's table
   of contents.
4. **Per-page emphasis.** One claim per page + supporting evidence + a confidence
   label (primary / control / background / limitation). Compress paragraphs to
   one speakable sentence.
5. **Q&A prep.** Pre-empt questions on mechanism, data, controls and limitations;
   attach a backup slide / reference per anticipated question.
6. **Validate + build.** Run the cross-file reconciliation on *your own*
   generated `org_plan.json` + `evidence_map.json` (the fixtures are only for a
   smoke demo). When the case fixes a slide count `N` (official cases do; it
   is the `slide_count` in `case.json` / `task.md`), pass `--exact-slides N`:
   ```
   python3 "$SKILL_DIR/scripts/ppt_kit.py" check-organization \
       org_plan.json evidence_map.json --exact-slides N
   python3 "$SKILL_DIR/scripts/ppt_kit.py" build --template <tpl> --spec <spec> --out deck.pptx
   python3 "$SKILL_DIR/scripts/ppt_kit.py" check-organization \
       org_plan.json evidence_map.json --exact-slides N --deck deck.pptx
   ```
   For a generic caller that only has a **budget**, omit `--exact-slides` and the
   old behaviour is unchanged (no fixed-count requirement). `--exact-slides N`
   is explicit: it requires the plan's **unique** page count to equal `N`, the
   plan's declared `slide_count` (when present) to equal `N`, and, when
   `--deck` is also given, the **measured native slide count** to equal `N`
   (reported as `exact_slides_plan_mismatch`,
   `exact_slides_declared_mismatch`, and the deck's
   `deck_page_count_mismatch`). A positive integer is required; anything else
   is reported as `invalid_exact_slides`.
   `check-organization` pairs rows by slide number and a normalized claim
   string (only Unicode composition and whitespace are normalized). It
   flags duplicate/invalid pages, pages missing from either file, extra or
   unsupported evidence, missing claim/source anchors, claim mismatches,
   non-1..N page order, and explicit per-page `seconds` that are non-positive
   or sum past `duration_min * 60`. Timing is opt-in: a plan with no page
   `seconds` keeps the legacy `check-plan` behaviour and its `duration_min` is
   never judged. But once page `seconds` are present, a supplied
   `duration_min` that is missing, non-finite or non-positive is reported
   explicitly (`invalid_duration`) instead of being silently skipped. `--deck`
   checks the measured slide count against the unique plan pages (or against
   `N` when `--exact-slides` is given), that every slide has real native notes,
   and that the expected visible claim is on the expected slide: it reads
   native titles/bullets (including grouped shapes and table cells), never
   speaker notes, and requires a complete title/paragraph match - not a
   substring.
   The expected text is the plan row's optional `visible_claim` when present,
   otherwise its `claim`. When the on-slide title or bullet must be shortened
   or reworded, set `visible_claim` to that exact on-slide text; otherwise
   copy the `claim` word-for-word onto the slide. A missing claim is reported
   with its page and, when the exact text occurs on exactly one other slide,
   that page as `found_on`. The original `check-plan` / `check-evidence`
   commands still work and still validate each file on its own.

   **Requires human review (the checker cannot decide these):** whether a
   matched claim is actually supported by the cited source, whether the
   visible on-slide wording preserves the planned claim's meaning, the
   confidence / strength labels, whether the narrative order fits the fixed
   audience and time, and whether native notes are accurate rather than
   duplicated slide text.

## Output contract
Keep the case's own `output_contract` keys. Minimum honest payload in
`/app/output`:
- `org_plan.json` (goal, audience, duration, slide budget, page order, Q&A;
  optional per-page `seconds` when you want timing checked, and optional
  per-page `visible_claim` when the exact on-slide title/bullet differs from
  `claim`)
- `evidence_map.json` (page -> claim -> source -> strength)
- editable `deck.pptx` + PDF/PNG preview with native notes
- `result.json` with `case_id`, status, sources, uncertainty, change records.

## Inputs / outputs
- In: source material, fixed audience/time/count, template, `/input/case.json`.
- Out: org plan, evidence map, deck + preview, `result.json`.

## Limitations (honest)
- Confidence labels are the author's judgement and must cite where they come from.
- Overflow is an estimate; confirm on a real render.
- No fabricated citations, data or answers; missing material is reported as such.
