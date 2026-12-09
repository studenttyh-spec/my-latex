import argparse
import hashlib
import json
from pathlib import Path

from pptx import Presentation
from pptx.shapes.group import GroupShape


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def edit(source, plan, output):
    if source.resolve() == output.resolve() or output.exists():
        raise ValueError("Choose a new output deck.")
    deck=Presentation(source)
    changes=[]
    if not isinstance(plan, list) or not plan:
        raise ValueError("Expected a nonempty list of approved edits.")
    for change in plan:
        index=change["slide"]-1
        if not 0 <= index < len(deck.slides):
            raise ValueError("Slide number is out of range.")
        slide=deck.slides[index]
        if change.get("target") == "notes":
            frame=slide.notes_slide.notes_text_frame
        else:
            matches=[s for s in slide.shapes if s.shape_id==change["shape_id"] and s.has_text_frame]
            if len(matches)!=1:
                raise ValueError("Text shape ID is absent or ambiguous.")
            frame=matches[0].text_frame
        before,after=change["before"],change["after"]
        if not isinstance(before,str) or len(before)==0 or not isinstance(after,str):
            raise ValueError("The original and revised values must be exact text.")
        runs=[run for par in frame.paragraphs for run in par.runs]
        hits=[run for run in runs if before in run.text]
        if len(hits)!=1 or hits[0].text.count(before)!=1 or frame.text.count(before)!=1:
            raise ValueError("Target text is absent, ambiguous, or spans styled runs. Inspect and edit manually.")
        hits[0].text=hits[0].text.replace(before,after,1)
        changes.append({**change,"source_slide_id":slide.slide_id})
    output.parent.mkdir(parents=True,exist_ok=True)
    deck.save(output)
    return {"source_sha256":digest(source),"edited_sha256":digest(output),"slide_count":len(deck.slides),"changes":changes}


def picture_shapes(shapes, groups=()):
    for shape in shapes:
        if isinstance(shape, GroupShape):
            yield from picture_shapes(shape.shapes, groups + (shape.shape_id,))
            continue
        try:
            image = shape.image
        except (AttributeError, ValueError):
            continue
        yield groups, shape, image


def assets(source, output):
    output.mkdir(parents=True, exist_ok=True)
    deck = Presentation(source)
    rows = []
    for n, slide in enumerate(deck.slides, start=1):
        for groups, shape, image in picture_shapes(slide.shapes):
            blob = image.blob
            suffix = "-".join(str(i) for i in (*groups, shape.shape_id))
            name = f"slide-{n}-shape-{suffix}.{image.ext}"
            (output / name).write_bytes(blob)
            rows.append({
                "slide": n, "slide_id": slide.slide_id, "shape_id": shape.shape_id,
                "group_path": list(groups), "file": name, "width_emu": shape.width,
                "height_emu": shape.height,
                "crop": [shape.crop_left, shape.crop_top, shape.crop_right, shape.crop_bottom],
                "sha256": hashlib.sha256(blob).hexdigest(),
            })
    return {"source_sha256": digest(source), "assets": rows,
            "coverage": "native picture shapes including groups. Geometry within groups remains local; charts and equations are separate."}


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