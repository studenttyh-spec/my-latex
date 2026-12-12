"""Offline SVG -> PNG/PDF export QA.

export(svg, png, pdf, dpi=192, width_px=None) -> JSON-serializable dict.
No network, subprocess, or model calls. CairoSVG preferred, PyMuPDF fallback.
Pillow/PyMuPDF inspection is optional and missing checks are reported.
"""
import hashlib
import math
import re
from collections import Counter
from pathlib import Path
import xml.etree.ElementTree as ET

try:
    import cairosvg
except Exception:
    cairosvg = None
try:
    from PIL import Image
except Exception:
    Image = None
try:
    import fitz
except Exception:
    fitz = None

MAX_SVG_BYTES, MAX_PIXELS = 8 << 20, 80_000_000
INK_T, CMP_T = 16, 24
_UNIT = {"": 1.0, "px": 1.0, "pt": 96 / 72, "pc": 16.0,
         "mm": 96 / 25.4, "cm": 96 / 2.54, "in": 96.0}
_NUM = re.compile(r"^\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*([a-zA-Z%]*)\s*$")
_BAD = re.compile(r"<!doctype|<!entity|<script|xml-stylesheet|@import", re.I)
_EXT = re.compile(r'(?:href|xlink:href)\s*=\s*["\']\s*(?!#|data:)'
                  r'|url\(\s*["\']?\s*(?!#|data:)', re.I)


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def _len(value):
    """Length -> (CSS px, bare_number)."""
    m = _NUM.match(str(value or ""))
    if not m:
        return None, False
    number, unit = float(m.group(1)), m.group(2).lower()
    if unit == "%" or unit not in (set(_UNIT) | {"em", "ex"}):
        return None, False
    factor = 16.0 if unit == "em" else 8.0 if unit == "ex" else _UNIT[unit]
    return number * factor, unit == ""


def _dims(root):
    try:
        nums = [float(x) for x in re.split(r"[,\s]+", (root.get("viewBox") or "").strip()) if x]
    except ValueError:
        nums = []
    vb = nums[2:4] if len(nums) == 4 and nums[2] > 0 and nums[3] > 0 else None
    w, wb = _len(root.get("width"))
    h, hb = _len(root.get("height"))
    if w and h:
        return w, h, wb or hb
    if w and vb:
        return w, w * vb[1] / vb[0], wb
    if h and vb:
        return h * vb[0] / vb[1], h, hb
    if vb:
        return vb[0], vb[1], False
    return (w, w, wb) if w else (h, h, hb) if h else (300.0, 150.0, False)


def _read_svg(path):
    p = Path(path)
    if not p.is_file():
        raise ValueError("SVG input not found: %s" % p)
    size = p.stat().st_size
    if not 0 < size <= MAX_SVG_BYTES:
        raise ValueError("SVG is empty or exceeds %d bytes" % MAX_SVG_BYTES)
    data = p.read_bytes()
    low = data.decode("utf-8-sig", "replace").lower()
    if _BAD.search(low):
        raise ValueError("unsafe SVG: DOCTYPE/entity/script/stylesheet/import")
    if _EXT.search(low):
        raise ValueError("unsafe SVG: external resource reference")
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise ValueError("invalid SVG XML: %s" % exc)
    for el in root.iter():
        if _local(el.tag).lower() in ('script','foreignobject'): raise ValueError("unsupported active content")
        for attr,v in el.attrib.items():
            if _local(attr).lower().startswith('on'): raise ValueError("event attribute not supported")
            if _local(attr)=='href' and not v.strip().startswith(('#','data:image/png;base64,','data:image/jpeg;base64,')):
                raise ValueError("external reference not supported")
    if _local(root.tag) != "svg":
        raise ValueError("root element is not <svg>")
    return data, root


def _file_info(path):
    try:
        path = Path(path)
        if not path.is_file():
            return {"path": str(path), "exists": False, "bytes": 0, "sha256": None}
        digest = hashlib.sha256()
        with open(path, "rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                digest.update(chunk)
        return {"path": str(path), "exists": True, "bytes": path.stat().st_size,
                "sha256": digest.hexdigest()}
    except OSError as exc:
        return {"path": str(path), "exists": False, "bytes": None,
                "sha256": None, "error": str(exc)}


def _cairo(fn, data, path, **kw):
    try:
        fn(bytestring=data, write_to=str(path), unsafe=False, **kw)
    except TypeError:  # older CairoSVG without unsafe=
        fn(bytestring=data, write_to=str(path), **kw)


def _mu_pdf(data, path, width_pt, height_pt):
    src = fitz.open(stream=data, filetype="svg")
    conv = fitz.open(stream=src.convert_to_pdf(), filetype='pdf')
    out = fitz.open()
    try:
        for i in range(conv.page_count):
            page = out.new_page(width=width_pt, height=height_pt)
            page.show_pdf_page(page.rect, conv, i)
        out.save(str(path), garbage=3, deflate=True)
    finally:
        for doc in (out, conv, src):
            doc.close()


def _mu_png(pdf_path, png_path, width, height):
    doc = fitz.open(str(pdf_path))
    try:
        page = doc[0]
        if not page.rect.width or not page.rect.height:
            raise ValueError("empty PDF page")
        matrix = fitz.Matrix(width / page.rect.width, height / page.rect.height)
        page.get_pixmap(matrix=matrix, alpha=False, colorspace=fitz.csRGB).save(str(png_path))
    finally:
        doc.close()


def _stats(w, h, n, samples, mode=None):
    """Ink/background stats from tightly packed 8-bit samples."""
    def px(x, y):
        i = (y * w + x) * n
        return samples[i], samples[i + 1], samples[i + 2], samples[i + 3] if n >= 4 else 255

    pts = [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1),
           (w // 2, 0), (w // 2, h - 1), (0, h // 2), (w - 1, h // 2)]
    bg = Counter(px(*p) for p in pts).most_common(1)[0][0]
    transparent = any(px(*p)[3] < 255 for p in pts)
    step = max(1, int(math.sqrt(w * h / 1_000_000)))
    count = ink = 0
    x0 = y0 = 10 ** 9
    x1 = y1 = -1
    for y in range(0, h, step):
        for x in range(0, w, step):
            r, g, b, a = px(x, y)
            hit = a > 8 if transparent else max(abs(r - bg[0]), abs(g - bg[1]),
                                                abs(b - bg[2])) > INK_T
            count += 1
            if hit:
                ink += 1
                x0, y0, x1, y1 = min(x0, x), min(y0, y), max(x1, x), max(y1, y)
    return {"width": w, "height": h, "mode": mode or ("RGBA" if n >= 4 else "RGB"),
            "background": "transparent" if transparent else "#%02x%02x%02x" % bg[:3],
            "ink_bbox": [x0, y0, x1 + 1, y1 + 1] if ink else None,
            "ink_fraction": round(ink / max(1, count), 6), "blank": ink == 0}


def _fitz_stats(pix):
    if pix.colorspace is None or pix.n < 3:
        pix = fitz.Pixmap(fitz.csRGB, pix)
    return _stats(pix.width, pix.height, pix.n, pix.samples)


def _inspect_png(path):
    if Image is not None:
        with Image.open(path) as im:
            im.load()
            rgba = im.convert("RGBA")
            return _stats(rgba.width, rgba.height, 4, rgba.tobytes(), im.mode), "PIL"
    if fitz is not None:
        return _fitz_stats(fitz.Pixmap(str(path))), "PyMuPDF"
    return None, None


def _pdf_info(path, expected, dpi):
    info = _file_info(path)
    info.update({"pages": None, "page_size_pt": None,
                 "expected_page_size_pt": [round(x, 3) for x in expected],
                 "text_chars": None, "text_extractable": None, "font_names": [],
                 "raster_blank": None, "raster_size": None, "inspector": None})
    if fitz is None:
        info["inspector"] = "unavailable"
        return info, None
    pix = None
    try:
        doc = fitz.open(str(path))
        try:
            info["inspector"], info["pages"] = "PyMuPDF", doc.page_count
            page = doc[0]
            info["page_size_pt"] = [round(page.rect.width, 3), round(page.rect.height, 3)]
            text = page.get_text("text") or ""
            info["text_chars"], info["text_extractable"] = len(text.strip()), bool(text.strip())
            try:
                info["font_names"] = sorted({f[3] for f in page.get_fonts(full=True)
                                             if len(f) > 3 and f[3]})
            except Exception:
                pass
            try:
                pix = page.get_pixmap(matrix=fitz.Matrix(dpi / 72, dpi / 72),
                                      alpha=False, colorspace=fitz.csRGB)
                info["raster_size"] = [pix.width, pix.height]
                info["raster_blank"] = _fitz_stats(pix)["blank"]
            except Exception as exc:
                pix = None
                info["raster_error"] = str(exc)
        finally:
            doc.close()
    except Exception as exc:
        info["inspector"] = "error: %s" % exc
    return info, pix


def _empty_comparison(reason="not run"):
    return {"performed": False, "reason": reason, "same_size": None, "png_size": None,
            "pdf_raster_size": None, "compared_pixels": 0, "mean_abs_diff": None,
            "mismatch_fraction": None, "agreement": None, "threshold": CMP_T}


def _pixel(pix, x, y, s):
    n, i = pix.n, (y * pix.width + x) * pix.n
    if n >= 4:
        a = s[i + 3]
        return tuple(min(255, s[i+k]+255-a) for k in range(3))
    return s[i], s[i + 1], s[i + 2]


def _compare(png_path, pdf_pix, png_stats):
    result = _empty_comparison()
    if pdf_pix is None:
        result["reason"] = "PDF raster unavailable (PyMuPDF required)"
        return result
    result["pdf_raster_size"] = [pdf_pix.width, pdf_pix.height]
    if png_stats:
        result["png_size"] = [png_stats["width"], png_stats["height"]]
        result["same_size"] = result["png_size"] == result["pdf_raster_size"]
    if fitz is None or not png_stats:
        result["reason"] = "PNG/PDF pixel comparison unavailable"
        return result
    try:
        png_pix = fitz.Pixmap(str(png_path))
        if png_pix.colorspace is None or png_pix.n < 3:
            png_pix = fitz.Pixmap(fitz.csRGB, png_pix)
        width, height = min(png_pix.width, pdf_pix.width), min(png_pix.height, pdf_pix.height)
        step = max(1, int(math.sqrt(width * height / 20000)))
        a0,b0 = png_pix.samples,pdf_pix.samples
        total = mismatch = 0
        diff_sum = 0.0
        for y in range(0, height, step):
            for x in range(0, width, step):
                a, b = _pixel(png_pix,x,y,a0), _pixel(pdf_pix,x,y,b0)
                diff_sum += sum(abs(a[k] - b[k]) for k in range(3)) / 3.0
                total += 1
                if max(abs(a[k] - b[k]) for k in range(3)) > CMP_T:
                    mismatch += 1
        result.update({"performed": True, "compared_pixels": total,
                       "mean_abs_diff": round(diff_sum / max(1, total), 4),
                       "mismatch_fraction": round(mismatch / max(1, total), 6),
                       "agreement": round(1 - mismatch / max(1, total), 6)})
        result["reason"] = "sampled grid" + ("" if result["same_size"] else "; sizes differ")
    except Exception as exc:
        result["reason"] = "PyMuPDF comparison failed: %s" % exc
    return result


def _failure(msg, png_path, pdf_path, issues, notes):
    return {"ok": False, "png": _file_info(png_path), "pdf": _file_info(pdf_path),
            "comparison": _empty_comparison(msg), "renderer": "none",
            "issues": issues + [msg], "notes": notes}


def export(svg, png, pdf, dpi=192, width_px=None):
    """Export SVG to PNG and PDF, then measure and compare them."""
    png_path, pdf_path = Path(png), Path(pdf)
    if len({Path(p).resolve() for p in (svg,png,pdf)})!=3: raise ValueError('use distinct export paths')
    issues, notes, parts, stale_bad = [], [], [], False
    for path, label in ((png_path, "PNG"), (pdf_path, "PDF")):
        try:
            if path.exists():
                path.unlink()
                notes.append("Removed pre-existing %s output: %s" % (label, path))
        except OSError as exc:
            issues.append("Could not remove stale %s output: %s" % (label, exc))
            stale_bad = True
    try:
        dpi = float(dpi)
        if not math.isfinite(dpi) or dpi <= 0:
            raise ValueError
    except (TypeError, ValueError):
        dpi = 192.0
        issues.append("invalid dpi; using 192")
    if width_px is not None:
        try:
            width_px = float(width_px)
            if not math.isfinite(width_px) or width_px <= 0:
                raise ValueError
        except (TypeError, ValueError):
            width_px = None
            issues.append("invalid width_px ignored")
    try:
        data, root = _read_svg(svg)
        css_w, css_h, bare = _dims(root)
        if not (css_w > 0 and css_h > 0):
            raise ValueError("SVG has no usable intrinsic size")
    except Exception as exc:
        return _failure(str(exc), png_path, pdf_path, issues, notes)
    if width_px is not None:
        target_w, effective_dpi = max(1, int(round(width_px))), 96.0 * width_px / css_w
        target_h = max(1, int(round(css_h * width_px / css_w)))
    else:
        target_w = max(1, int(round(css_w * dpi / 96.0)))
        target_h = max(1, int(round(css_h * dpi / 96.0)))
        effective_dpi = dpi
    if target_w * target_h > MAX_PIXELS:
        return _failure("target raster exceeds %d pixels (%dx%d)" %
                        (MAX_PIXELS, target_w, target_h), png_path, pdf_path, issues, notes)
    expected_pt = (css_w * 0.75, css_h * 0.75)  # 96 CSS px/in -> 72 pt/in
    svg_has_text = any(_local(node.tag) == "text" for node in root.iter())
    if bare:
        notes.append("Unitless SVG sizes treated as CSS px and converted at 96/72.")
    png_ok = pdf_ok = False

    if cairosvg is not None:
        try:
            _cairo(cairosvg.svg2png, data, png_path,
                   output_width=target_w, output_height=target_h)
            png_ok = True
        except Exception as exc:
            notes.append("CairoSVG PNG failed: %s" % exc)
        try:
            _cairo(cairosvg.svg2pdf, data, pdf_path)
            pdf_ok = True
        except Exception as exc:
            notes.append("CairoSVG PDF failed: %s" % exc)
        if png_ok or pdf_ok:
            parts.append("cairosvg")
    if (not png_ok or not pdf_ok) and fitz is not None:
        if not pdf_ok:
            try:
                _mu_pdf(data, pdf_path, *expected_pt)
                pdf_ok = True
                notes.append("PyMuPDF rebuilt PDF at CSS-derived page size.")
            except Exception as exc:
                issues.append("PyMuPDF PDF fallback failed: %s" % exc)
        if not png_ok and pdf_ok:
            try:
                _mu_png(pdf_path, png_path, target_w, target_h)
                png_ok = True
                notes.append("PyMuPDF rasterized the PDF to the PNG target.")
            except Exception as exc:
                issues.append("PyMuPDF PNG fallback failed: %s" % exc)
        if pdf_ok or png_ok:
            parts.append("pymupdf")

    def nonempty(path):
        try:
            return path.is_file() and path.stat().st_size > 0
        except OSError:
            return False

    if png_ok and not nonempty(png_path):
        png_ok = False
        issues.append("renderer reported PNG success but wrote no file")
    if pdf_ok and not nonempty(pdf_path):
        pdf_ok = False
        issues.append("renderer reported PDF success but wrote no file")
    for path, ok, label in ((png_path, png_ok, "PNG"), (pdf_path, pdf_ok, "PDF")):
        if not ok and path.exists():
            try:
                path.unlink()
                notes.append("Removed incomplete %s output." % label)
            except OSError as exc:
                stale_bad = True
                issues.append("Could not remove incomplete %s: %s" % (label, exc))
    renderer = "+".join(parts) if parts else "none"
    if not png_ok:
        issues.append("PNG export unavailable or failed")
    if not pdf_ok:
        issues.append("PDF export unavailable or failed")
    if not (png_ok or pdf_ok):
        notes.append("Install CairoSVG (preferred) or PyMuPDF to export offline.")

    tagged_dpi=None
    if png_ok and Image is not None:
        with Image.open(png_path) as img:
            img.load()
            if abs(img.width-target_w)<=1 and abs(img.height-target_h)<=1 and img.size!=(target_w,target_h):
                img=img.resize((target_w,target_h))
            img.save(png_path,dpi=(effective_dpi,effective_dpi))
        with Image.open(png_path) as img:
            tagged_dpi=img.info.get('dpi')
    png_info = _file_info(png_path)
    png_info['metadata_dpi']=tagged_dpi
    png_info.update({"target_width": target_w, "target_height": target_h,
                     "requested_dpi": round(dpi, 3), "effective_dpi": round(effective_dpi, 3),
                     "width": None, "height": None, "mode": None, "background": None,
                     "ink_bbox": None, "ink_fraction": None, "blank": None, "inspector": None})
    png_stats = None
    if png_ok:
        png_stats, inspector = _inspect_png(png_path)
        if png_stats is None:
            issues.append("PNG not inspected; verification partial")
        else:
            png_info.update(png_stats)
            png_info["inspector"] = inspector
            if abs(png_stats["width"] - target_w) > 1 or abs(png_stats["height"] - target_h) > 1:
                issues.append("PNG size does not match requested target")
            if png_stats["blank"]:
                issues.append("PNG output appears blank")

    pdf_info = _file_info(pdf_path)
    pdf_info.update({"pages": None, "page_size_pt": None,
                     "expected_page_size_pt": [round(x, 3) for x in expected_pt],
                     "text_chars": None, "text_extractable": None, "font_names": [],
                     "raster_blank": None, "raster_size": None, "inspector": None})
    pdf_pix, size_bad, pdf_error = None, False, False
    if pdf_ok:
        pdf_info, pdf_pix = _pdf_info(pdf_path, expected_pt, effective_dpi)
        size = pdf_info.get("page_size_pt")
        size_bad = bool(size and (abs(size[0] - expected_pt[0]) > 1.5 or
                                  abs(size[1] - expected_pt[1]) > 1.5))
        pdf_error = str(pdf_info.get("inspector", "")).startswith("error")
        if size_bad:
            issues.append("PDF page size differs from CSS-to-point target")
        if pdf_info.get("raster_blank"):
            issues.append("PDF first page appears blank")
        if pdf_info.get("raster_error"):
            issues.append("PDF raster/blank inspection failed")
        if pdf_error:
            issues.append("PDF could not be inspected: %s" % pdf_info.get("inspector"))
        if pdf_info.get("inspector") == "unavailable":
            notes.append("PDF inspection partial: PyMuPDF missing.")
        if svg_has_text and pdf_info.get("text_extractable") is False:
            issues.append("SVG has text but PDF text is not extractable")
        if svg_has_text and pdf_info.get("inspector") == "PyMuPDF" and not pdf_info.get("font_names"):
            issues.append("PDF exposes no embedded font names for SVG text")

    comparison = _compare(png_path, pdf_pix, png_stats) if png_stats is not None \
        else _empty_comparison("PNG raster inspection unavailable")
    if comparison.get("performed"):
        notes.append("Mismatch threshold: channel difference over %d." % CMP_T)
        if not comparison["same_size"]:
            notes.append("Sizes differ; comparison sampled the common top-left region.")
        if comparison["agreement"] is not None and comparison["agreement"] < 0.95:
            issues.append("PNG and rasterized PDF disagree (agreement %.4f)" %
                          comparison["agreement"])
    elif pdf_ok and png_ok:
        issues.append("PNG/PDF comparison skipped: %s" % comparison.get("reason"))

    critical = (not png_ok or not pdf_ok or png_stats is None or pdf_error
                or (png_stats or {}).get("blank") is True
                or pdf_info.get("raster_blank") is True
                or pdf_info.get("raster_error") or stale_bad
                or (png_stats is not None and
                    (abs(png_stats["width"] - target_w) > 1
                     or abs(png_stats["height"] - target_h) > 1)))
    return {"ok": not (critical or size_bad or issues), "png": png_info, "pdf": pdf_info,
            "comparison": comparison, "renderer": renderer,
            "issues": issues, "notes": notes}
