# paper-to-deck skill package

- **Package id:** `ppt-c7b80f0d`
- **Version:** 0.1.0 (2026-12)
- **Topic:** 论文转学术 PPT - organize pages, keep evidence mapping.
- **License:** text-only, no binaries shipped. Assets generated at runtime.

## What it is
A narrowly targeted, text-only Skill that turns one paper into an editable,
template-based academic deck whose every page carries a paper anchor and real
speaker notes. It ships one shared python-pptx helper (`scripts/ppt_kit.py`)
plus synthetic fixtures and an exact invocation example.

## Dependencies / discovery
- Python 3.9+ (on Windows use the `py -3` launcher; `python` may be legacy 2.x).
- `python-pptx >= 0.6.21`:
  ```
  py -3 -m pip install python-pptx
  ```
- PDF text extraction: use whatever is preinstalled (`pdfplumber`, `pymupdf`)
  or the extraction already present in `task.md`. The helper does not parse PDFs.
- Rendering / preview: LibreOffice (`soffice --headless --convert-to pdf`) or a
  preinstalled equivalent advertised in `environment/resources.yaml`.
- Discover the actual tools at runtime; do not assume they exist.

## Application
1. Inspect the real template: `py -3 scripts/ppt_kit.py inspect <tpl.pptx>`.
2. Read the paper, build the main line and the per-page evidence map.
3. Write `spec.json` (pages with layout/title/bullets/picture/notes/evidence).
4. Build: `py -3 scripts/ppt_kit.py build --template <tpl> --spec spec.json --out out.pptx`.
5. Render to PDF/PNG and inspect visually; record versions.

## Example
`examples/example_invocation.md` runs the whole chain on `fixtures/` and prints
a real command sequence. The fixture paper is synthetic and safe (lettuce
germination under light - no hazardous material).

## Diagnostics
- `py -3 scripts/ppt_kit.py check-evidence fixtures/evidence_map.json`
- `py -3 scripts/ppt_kit.py inspect <deck.pptx>` (layout/placeholder audit)
- `py -3 scripts/ppt_kit.py diff <v1.pptx> <v2.pptx>`
- Smoke: `py -3 ../smoke/smoke_test.py --mode paper-to-deck`

## Limitations
- No rendering inside this package; overflow is a documented estimate.
- No chart / SmartArt / equation editing - reference the original figure.
- Does not produce science, metrics or citations; only organizes given material.
- Font substitution can only be detected after a real LibreOffice render.
