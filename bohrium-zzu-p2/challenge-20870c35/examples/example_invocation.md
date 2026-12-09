# Example invocation (SAFE synthetic, illustrative output only)

Uses the Windows launcher `py -3`. Outputs go to a temp work dir, not the package.

```bat
set PKG=%CD%
set WORK=%TEMP%\pptorg-demo
mkdir %WORK%

REM 1) Validate the organization plan (audience / duration / slide budget):
py -3 "%PKG%\scripts\ppt_kit.py" check-plan "%PKG%\fixtures\org_plan.json"

REM 2) Validate the page evidence map (every page has claim + source):
py -3 "%PKG%\scripts\ppt_kit.py" check-evidence "%PKG%\fixtures\evidence_map.json"

REM 3) Make a stand-in template and build the deck in the planned page order:
py -3 -c "from pptx import Presentation; Presentation().save(r'%WORK%\tpl.pptx')"
py -3 "%PKG%\scripts\ppt_kit.py" build --template "%WORK%\tpl.pptx" --spec "%WORK%\spec.json" --out "%WORK%\deck.pptx"

REM 4) Render for visual inspection (if LibreOffice is present):
soffice --headless --convert-to pdf --outdir "%WORK%" "%WORK%\deck.pptx"
```

Expected (illustrative, **not** a formal case result):
- `check-plan` -> `{"ok": true, "problems": []}` for the fixture plan.
- `check-evidence` -> `{"ok": true, "problems": []}` for the fixture map.
- `build` respects the 5-page budget and writes native notes per page.

The fixture is fabricated for testing and must not be presented as a real result.
