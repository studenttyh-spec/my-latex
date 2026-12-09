# evidence-based-report-organization skill package

- **Package id:** `challenge-20870c35`
- **Version:** 0.1.0 (2026-12)
- **Topic:** 学术汇报内容组织 - organize pages around audience, time and evidence.
- **License:** text-only, no binaries shipped. Assets generated at runtime.

## What it is
A narrow Skill that turns source material into a *purpose-built* talk: a fixed
goal/audience/time/slide budget, a claim-per-page narrative order with evidence
anchors and confidence labels, and a Q&A backup plan - then builds an editable
deck with native notes. Ships the shared python-pptx helper
`scripts/ppt_kit.py` (with `check-plan` + `check-evidence`).

## Dependencies / discovery
- Python 3.9+; Windows uses `py -3` (`python` may be legacy 2.x).
- `python-pptx >= 0.6.21`: `py -3 -m pip install python-pptx`.
- Preview: LibreOffice `soffice --headless --convert-to pdf` or advertised peer.
- Discover tools at runtime; do not assume they exist.

## Application
1. Read the fixed audience/duration/slide-count from `case.json` / `task.md`.
2. Write `org_plan.json` and `evidence_map.json`; validate both with the helper.
3. Write `spec.json` in the page order chosen, with notes and evidence per page.
4. Build, render, and visually inspect.
5. Record changes and uncertainty in `result.json` (keep original contract keys).

## Example
`examples/example_invocation.md` validates the fixture plan and builds a deck
from `fixtures/`. Fixture material is synthetic and safe.

## Diagnostics
- `py -3 scripts/ppt_kit.py check-plan fixtures/org_plan.json`
- `py -3 scripts/ppt_kit.py check-evidence fixtures/evidence_map.json`
- `py -3 scripts/ppt_kit.py inspect <deck.pptx>`
- Smoke: `py -3 ../smoke/smoke_test.py --mode organization`

## Limitations
- Plan/evidence checks are structural (presence + budget), not scientific review.
- Overflow is an estimate; a real render is required for layout truth.
- No invented citations, data or formal answers.
