# Example invocation (SAFE synthetic, illustrative output only)

Uses the Windows launcher `py -3`. Outputs go to a temp work dir, not the package.

```bat
set PKG=%CD%
set WORK=%TEMP%\pptgen-demo
mkdir %WORK%

REM 1) Make a stand-in template from the python-pptx default and inspect it:
py -3 -c "from pptx import Presentation; Presentation().save(r'%WORK%\tpl.pptx')"
py -3 "%PKG%\scripts\ppt_kit.py" inspect "%WORK%\tpl.pptx"

REM 2) Generate v1 from the fixture spec:
py -3 "%PKG%\scripts\ppt_kit.py" build --template "%WORK%\tpl.pptx" --spec "%PKG%\fixtures\spec_v1.json" --out "%WORK%\deck_v1.pptx"

REM 3) Apply the edit instruction to a COPY of the spec (edit specs\spec_v2.json),
REM    then generate v2:
py -3 "%PKG%\scripts\ppt_kit.py" build --template "%WORK%\tpl.pptx" --spec "%WORK%\spec_v2.json" --out "%WORK%\deck_v2.pptx"

REM 4) Record the edit round as a diff:
py -3 "%PKG%\scripts\ppt_kit.py" diff "%WORK%\deck_v1.pptx" "%WORK%\deck_v2.pptx" > "%WORK%\round1_diff.json"

REM 5) Render for visual check (if LibreOffice present):
soffice --headless --convert-to pdf --outdir "%WORK%" "%WORK%\deck_v2.pptx"
```

Optional, text-only example of the verified-PDF `picture` field (no binary is
shipped; point `source_pdf` at your own inspected paper and confirm the exact
on-page caption first). A page whose layout has a native picture slot with
`idx` from `inspect` can carry:

```json
{"picture": {"source_pdf": "paper.pdf", "source_page": 3,
             "caption": "Figure 2. Germination vs. blue-light dose.",
             "clip_pts": [72.0, 240.0, 468.0, 540.0],
             "placeholder_idx": 1}}
```

`build` crops that inspected rectangle, refuses a wrong/absent caption or slot,
and logs the PDF source hash, page, clip, asset hash and placed EMU geometry.

Expected (illustrative, **not** a formal case result):
- `diff` reports `slides_a:4, slides_b:4` and one `modified` entry for slide 3
  (its bullets changed), with the before/after text captured.
- The final `deck_v2.pptx` keeps every number and the Table 1 reference intact.

All fixture content is fabricated for testing and must not be presented as real.
