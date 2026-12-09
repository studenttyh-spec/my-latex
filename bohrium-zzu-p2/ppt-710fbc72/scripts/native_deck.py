import argparse
import hashlib
import json
from copy import deepcopy
from io import BytesIO
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from pptx import Presentation
from pptx.exc import PackageNotFoundError
from pptx.opc.constants import CONTENT_TYPE as CT, RELATIONSHIP_TYPE as RT
from pptx.opc.package import Part, _Relationship
from pptx.oxml.ns import qn
from pptx.parts.embeddedpackage import EmbeddedXlsxPart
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


def select_slide(deck, number, field):
    if type(number) is not int or not 1 <= number <= len(deck.slides):
        raise ValueError(f"{field} must select a valid 1-based slide.")
    return deck.slides[number - 1]


def transfer_chart(source, base, plan, output):
    """Copy one native chart with a single internal workbook into a template deck."""
    if output.exists() or output.resolve() in (source.resolve(), base.resolve()):
        raise ValueError("Choose a new output deck.")
    if not isinstance(plan, dict):
        raise ValueError("Chart transfer plan must be a JSON object.")
    original = Presentation(source)
    target = Presentation(base)
    source_slide = select_slide(original, plan.get("source_slide"), "source_slide")
    target_slide = select_slide(target, plan.get("target_slide"), "target_slide")
    shape_id = plan.get("source_shape_id")
    if type(shape_id) is not int:
        raise ValueError("source_shape_id must be an integer.")
    matches = [shape for shape in source_slide.shapes if shape.shape_id == shape_id]
    if len(matches) != 1 or not matches[0].has_chart:
        raise ValueError("source_shape_id must select one top-level native chart.")

    box = plan.get("box_emu")
    if not isinstance(box, list) or len(box) != 4 or any(type(v) is not int for v in box):
        raise ValueError("box_emu must contain [left, top, width, height] in integer EMU.")
    left, top, width, height = box
    if (left < 0 or top < 0 or width <= 0 or height <= 0
            or left + width > target.slide_width or top + height > target.slide_height):
        raise ValueError("The chart box must fit inside the target slide.")

    source_shape = matches[0]
    source_chart = source_shape.chart.part
    relationships = list(source_chart.rels.values())
    if len(relationships) != 1:
        raise ValueError("Chart must have exactly one relationship to an embedded .xlsx workbook.")
    relation = relationships[0]
    if relation.is_external or relation.reltype != RT.PACKAGE:
        raise ValueError("Chart needs an internal embedded .xlsx workbook.")
    workbook = relation.target_part
    if workbook.content_type != CT.SML_SHEET or workbook.rels:
        raise ValueError("Unsupported embedded workbook file type or relationship.")

    frame = deepcopy(source_shape._element)
    chart_ref, = frame.xpath(".//c:chart")
    relationship_prefix = qn("r:id").split("}")[0] + "}"
    frame_references = [
        (node, field) for node in frame.iter() for field in node.attrib
        if field.startswith(relationship_prefix)
    ]
    if frame_references != [(chart_ref, qn("r:id"))]:
        raise ValueError("Unsupported additional relationship in chart shape.")
    external_data = source_chart._element.xpath("./c:externalData")
    chart_references = [
        (node, value) for node in source_chart._element.iter()
        for field, value in node.attrib.items() if field.startswith(relationship_prefix)
    ]
    if (len(external_data) != 1
            or chart_references != [(external_data[0], relation.rId)]):
        raise ValueError("The chart must reference only its embedded workbook.")

    # Preserve the original archive bytes, including Excel data and chart XML.
    with ZipFile(source) as archive:
        chart_bytes = archive.read(str(source_chart.partname).lstrip("/"))
        workbook_bytes = archive.read(str(workbook.partname).lstrip("/"))
    package = target.part.package
    copied_workbook = EmbeddedXlsxPart.new(workbook_bytes, package)
    copied_chart = Part(package.next_partname("/ppt/charts/chart%d.xml"),
                        source_chart.content_type, package, chart_bytes)
    copied_chart.rels._rels[relation.rId] = _Relationship(
        copied_chart.partname.baseURI, relation.rId, RT.PACKAGE,
        target_mode="Internal", target=copied_workbook,
    )
    relationship_id = target_slide.part.relate_to(copied_chart, RT.CHART)
    shape_id = target_slide.shapes._next_shape_id
    frame.nvGraphicFramePr.cNvPr.id = shape_id
    chart_ref.set(qn("r:id"), relationship_id)
    frame.xfrm.x, frame.xfrm.y = left, top
    frame.xfrm.cx, frame.xfrm.cy = width, height
    target_slide.shapes._spTree.insert_element_before(frame, "p:extLst")

    buffer = BytesIO()
    target.save(buffer)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("xb") as handle:
        handle.write(buffer.getbuffer())
    return {
        "source_slide": plan["source_slide"], "source_shape_id": plan["source_shape_id"],
        "target_slide": plan["target_slide"], "target_shape_id": shape_id,
        "target_layout": target_slide.slide_layout.name, "box_emu": box,
        "chart_xml_sha256": hashlib.sha256(chart_bytes).hexdigest(),
        "workbook_sha256": hashlib.sha256(workbook_bytes).hexdigest(),
    }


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
    a=verbs.add_parser("transfer-chart")
    a.add_argument("source",type=Path)
    a.add_argument("base",type=Path)
    a.add_argument("plan",type=Path)
    a.add_argument("output",type=Path)
    args=parser.parse_args()
    try:
        if args.mode=="edit":
            report=edit(args.source,json.loads(args.plan.read_text(encoding="utf-8")),args.output)
        elif args.mode=="transfer-chart":
            plan=json.loads(args.plan.read_text(encoding="utf-8"))
            report=transfer_chart(args.source,args.base,plan,args.output)
        else:
            report=assets(args.source,args.output)
    except (OSError,ValueError,KeyError,TypeError,BadZipFile,PackageNotFoundError) as ex:
        parser.exit(2,f"{ex}\n")
    print(json.dumps(report,ensure_ascii=False,indent=2))


if __name__=="__main__":
    main()