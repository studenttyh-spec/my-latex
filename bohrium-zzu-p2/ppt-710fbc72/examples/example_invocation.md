# Example invocation (SAFE synthetic, illustrative output only)

Uses the Windows launcher `py -3`. Outputs go to a temp work dir, not the package.

```bat
set PKG=%CD%
set WORK=%TEMP%\pptadapt-demo
mkdir %WORK%

REM 1) Create a "source" deck and a stand-in "assigned template" at runtime,
REM    then inspect both (masters/layouts/placeholders + theme fonts):
py -3 -c "from pptx import Presentation; p=Presentation(); p.save(r'%WORK%\source.pptx'); q=Presentation(); q.save(r'%WORK%\template.pptx')"
py -3 "%PKG%\scripts\ppt_kit.py" inspect "%WORK%\template.pptx"
py -3 "%PKG%\scripts\ppt_kit.py" theme   "%WORK%\source.pptx"

REM 2) Build the adapted deck on the assigned template (fonts left unset ->
REM    theme inheritance preserved):
py -3 "%PKG%\scripts\ppt_kit.py" build --template "%WORK%\template.pptx" --spec "%PKG%\fixtures\spec.json" --out "%WORK%\adapted.pptx"

REM 3) Verify preservation of theme fonts, slide size and media:
py -3 "%PKG%\scripts\ppt_kit.py" preservation "%WORK%\source.pptx" "%WORK%\adapted.pptx"

REM 4) Prove key values were not altered (text-level diff):
py -3 "%PKG%\scripts\ppt_kit.py" diff "%WORK%\source.pptx" "%WORK%\adapted.pptx"

REM 5) Render for a real visual check (if LibreOffice is present):
soffice --headless --convert-to pdf --outdir "%WORK%" "%WORK%\adapted.pptx"
```

Expected (illustrative, **not** a formal case result):
- `preservation` reports `theme_fonts_equal: true`, `slide_size_equal: true`,
  and identical media lists.
- `diff` shows only the intended slide text additions, never a changed number.
- `adapted.pptx` opens on the assigned template with its theme fonts intact.

Fixtures are fabricated for testing and must not be presented as a real result.
