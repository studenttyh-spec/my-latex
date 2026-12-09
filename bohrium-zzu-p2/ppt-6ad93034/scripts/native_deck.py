import argparse
import hashlib
import json
from pathlib import Path

from pptx import Presentation
from pptx.oxml.ns import qn


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _paragraph_chars(paragraph):
    """Return [(character, run_or_None)] for one paragraph in document order.

    Ordinary text keeps its own run so the run's style can be preserved.
    Line breaks and fields are boundary markers with run None.
    """
    runs = list(paragraph.runs)
    run_index = 0
    chars = []
    for child in paragraph._p:
        if child.tag == qn("a:r"):
            run = runs[run_index]
            run_index += 1
            chars.extend((char, run) for char in (run.text or ""))
        elif child.tag == qn("a:br"):
            chars.append(("\n", None))
        elif child.tag == qn("a:fld"):
            field_text = child.find(qn("a:t"))
            text = field_text.text if field_text is not None and field_text.text else ""
            chars.extend((char, None) for char in text)
    return chars


def _find_unique_span(frame, before):
    """Find the single contiguous match of before inside one paragraph.

    Returns (chars, start, end). Rejects missing, repeated, cross-paragraph and
    cross-break targets so a partial deck is never written by mistake.
    """
    if "\n" in before or "\v" in before:
        raise ValueError(
            "Target text crosses a paragraph or line break; edit each paragraph separately."
        )
    matches = []
    for paragraph in frame.paragraphs:
        chars = _paragraph_chars(paragraph)
        text = "".join(char for char, _ in chars)
        start = text.find(before)
        while start != -1:
            matches.append((chars, start, start + len(before)))
            start = text.find(before, start + 1)
    if not matches:
        raise ValueError("Target text is absent from the requested text frame.")
    if len(matches) != 1:
        raise ValueError(
            "Target text is ambiguous: %d matches in the text frame; use a unique phrase."
            % len(matches)
        )
    chars, start, end = matches[0]
    if any(run is None for _, run in chars[start:end]):
        raise ValueError(
            "Target text crosses a line break or non-run content; edit that span manually."
        )
    return chars, start, end


def _remove_run(run):
    """Remove one run element if it is still attached to its paragraph."""
    element = run._r
    if element.getparent() is not None:
        element.getparent().remove(element)


def _replace_span(chars, start, end, after):
    """Replace one run-contiguous span, keeping all untouched runs/styles.

    A one-run match keeps its original run. For a multi-run match the first and
    last run objects stay in place: the new text goes into the first matched run
    (so it inherits that run's style), the last run keeps its suffix, and fully
    covered middle runs are removed. Runs are never merged; only runs left with
    no text at all are dropped.
    """
    first_run = chars[start][1]
    last_run = chars[end - 1][1]
    if first_run is last_run:
        before = "".join(char for char, _ in chars[start:end])
        first_run.text = (first_run.text or "").replace(before, after, 1)
        return

    first_start = start
    while first_start > 0 and chars[first_start - 1][1] is first_run:
        first_start -= 1
    prefix_len = start - first_start

    last_start = end - 1
    while last_start > 0 and chars[last_start - 1][1] is last_run:
        last_start -= 1
    suffix = (last_run.text or "")[end - last_start:]

    first_run.text = (first_run.text or "")[:prefix_len] + after
    for _, run in chars[start:end]:
        if run is not first_run and run is not last_run:
            _remove_run(run)
    last_run.text = suffix

    # A run emptied by the edit holds no untouched text; drop it so the
    # paragraph never keeps an empty a:t (which some readers report as None).
    if not (first_run.text or ""):
        _remove_run(first_run)
    if last_run is not first_run and not (last_run.text or ""):
        _remove_run(last_run)


def edit(source, plan, output):
    if source.resolve() == output.resolve() or output.exists():
        raise ValueError("Choose a new output deck.")
    deck = Presentation(source)
    changes = []
    if not isinstance(plan, list) or not plan:
        raise ValueError("Expected a nonempty list of approved edits.")
    for change in plan:
        index = change["slide"] - 1
        if not 0 <= index < len(deck.slides):
            raise ValueError("Slide number is out of range.")
        slide = deck.slides[index]
        if change.get("target") == "notes":
            frame = slide.notes_slide.notes_text_frame
        else:
            matches = [
                shape for shape in slide.shapes
                if shape.shape_id == change["shape_id"] and shape.has_text_frame
            ]
            if len(matches) != 1:
                raise ValueError("Text shape ID is absent or ambiguous.")
            frame = matches[0].text_frame
        before, after = change["before"], change["after"]
        if not isinstance(before, str) or len(before) == 0 or not isinstance(after, str):
            raise ValueError("The original and revised values must be exact text.")
        chars, start, end = _find_unique_span(frame, before)
        _replace_span(chars, start, end, after)
        changes.append({**change, "source_slide_id": slide.slide_id})
    output.parent.mkdir(parents=True, exist_ok=True)
    deck.save(output)
    return {
        "source_sha256": digest(source),
        "edited_sha256": digest(output),
        "slide_count": len(deck.slides),
        "changes": changes,
    }


def assets(source, output):
    output.mkdir(parents=True,exist_ok=True)
    deck=Presentation(source)
    rows=[]
    for n, slide in enumerate(deck.slides,start=1):
        for shape in slide.shapes:
            try:
                image=shape.image
            except (AttributeError,ValueError):
                continue
            blob=image.blob
            name=f"slide-{n}-shape-{shape.shape_id}.{image.ext}"
            (output/name).write_bytes(blob)
            rows.append({
                "slide":n,"slide_id":slide.slide_id,"shape_id":shape.shape_id,
                "file":name,"width_emu":shape.width,"height_emu":shape.height,
                "crop":[shape.crop_left,shape.crop_top,shape.crop_right,shape.crop_bottom],
                "sha256":hashlib.sha256(blob).hexdigest(),
            })
    return {"source_sha256":digest(source),"assets":rows,
            "coverage":"top-level picture shapes; native charts, grouped shapes and equation objects require separate handling"}


def main():
    parser=argparse.ArgumentParser(description="Plain PowerPoint edits and source picture inventory")
    verbs=parser.add_subparsers(dest="mode",required=True)
    a=verbs.add_parser("edit")
    a.add_argument("source",type=Path)
    a.add_argument("plan",type=Path)
    a.add_argument("output",type=Path)
    a=verbs.add_parser("assets")
    a.add_argument("source",type=Path)
    a.add_argument("output",type=Path)
    args=parser.parse_args()
    try:
        if args.mode=="edit":
            report=edit(args.source,json.loads(args.plan.read_text(encoding="utf-8")),args.output)
        else:
            report=assets(args.source,args.output)
    except (OSError,ValueError,KeyError,TypeError) as ex:
        parser.exit(2,f"{ex}\n")
    print(json.dumps(report,ensure_ascii=False,indent=2))


if __name__=="__main__":
    main()