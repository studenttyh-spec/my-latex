# Example invocation (SAFE synthetic, illustrative output only)

All commands use the Windows launcher `py -3`. The `--dir` workspace root is the
package's parent (`deliverables/ppt-c7b80f0d`). Outputs go to a work directory,
never into the package (packages are text-only).

```bat
set PKG=%CD%
set WORK=%TEMP%\pptctl-demo
mkdir %WORK%

REM 1) Inspect a real template (use your assigned template; here, build one from
REM    the default python-pptx template and save it as a .pptx to stand in):
py -3 -c "from pptx import Presentation; p=Presentation(); p.save(r'%WORK%\tpl.pptx')"
py -3 "%PKG%\scripts\ppt_kit.py" inspect "%WORK%\tpl.pptx"

REM 2) Generate a safe synthetic figure (a wide PNG, no external data):
py -3 -c "import struct,zlib; w,h=320,80; raw=b''.join(b'\x00'+bytes((40,90,160))*w for _ in range(h)); ch=lambda t,d:struct.pack('>I',len(d))+t+d+struct.pack('>I',zlib.crc32(t+d)&0xffffffff); open(r'%WORK%\figure.png','wb').write(b'\x89PNG\r\n\x1a\n'+ch(b'IHDR',struct.pack('>IIBBBBB',w,h,8,2,0,0,0))+ch(b'IDAT',zlib.compress(raw))+ch(b'IEND',b''))"

REM 3) Validate the page evidence map:
py -3 "%PKG%\scripts\ppt_kit.py" check-evidence "%PKG%\fixtures\evidence_map.json"

REM 4) Build the deck on the template (uses real layouts + native notes):
py -3 "%PKG%\scripts\ppt_kit.py" build --template "%WORK%\tpl.pptx" --spec "%PKG%\fixtures\spec.json" --out "%WORK%\deck.pptx"

REM 5) Optional: add a contained figure. Point a page's "picture" at %WORK%\figure.png.
REM 6) Render for visual inspection (if LibreOffice is present):
soffice --headless --convert-to pdf --outdir "%WORK%" "%WORK%\deck.pptx"
```

Expected (illustrative, **not** a formal case result):
- `inspect` prints each master, its layouts and their placeholder idx/type/name.
- `check-evidence` prints `{"ok": true, "problems": []}` for the fixture.
- `build` prints a per-slide log with `layout`, `filled` and `overflow_estimate`.
- `deck.pptx` opens in PowerPoint/LibreOffice with 5 slides, each with native
  notes; `deck.pdf` is the render for visual checking.

The synthetic fixture paper and figure are fabricated for testing only and must
not be presented as a real scientific result.
