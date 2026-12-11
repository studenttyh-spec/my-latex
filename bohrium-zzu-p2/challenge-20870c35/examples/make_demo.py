import json
from pathlib import Path
import sys

import pymupdf
from pptx import Presentation


def main(work):
    work.mkdir(parents=True, exist_ok=True)
    case_id = "materials-measurement-demo"
    audience = "Materials group meeting"
    duration = 2
    claims = [
        "The coupon was measured at room temperature.",
        "The measured thickness was 49 micrometres.",
    ]
    notes = [
        "Explain the measurement conditions, then introduce the measurement result.",
        "State the observed value and explain that the source describes only one coupon.",
    ]
    case = {
        "case_id": case_id, "audience": audience, "duration_min": duration,
        "slide_count": len(claims),
        "output_contract": {
            "presentation": "review.pptx", "preview": {"filename": "review.pdf"},
            "outline": "review-plan.json", "citations": "review-evidence.json",
        },
    }
    plan = {
        "case_id": case_id, "audience": audience, "duration_min": duration,
        "slide_count": len(claims), "goal": "Explain the measured result and its scope.",
        "pages": [{"page": i, "claim": claim, "seconds": 50}
                  for i, claim in enumerate(claims, 1)],
    }
    evidence = {"case_id": case_id, "pages": [
        {"page": i, "claim": claim, "source": f"Measurement record, page {i}",
         "strength": "direct observation",
         "source_ref": {"file": "source.pdf", "page": i, "quote": claim,
                        "locator": "Measurement record"}}
        for i, claim in enumerate(claims, 1)
    ]}
    spec = {"pages": [
        {"layout": "content", "title": claim, "bullets": [f"Measurement record, page {i}"],
         "notes": note}
        for i, (claim, note) in enumerate(zip(claims, notes), 1)
    ]}
    for name, data in (("case", case), ("plan", plan), ("evidence", evidence), ("spec", spec)):
        (work / f"{name}.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    Presentation().save(work / "template.pptx")
    with pymupdf.open() as document:
        for claim in claims:
            document.new_page().insert_text((72, 72), claim)
        document.save(work / "source.pdf")


if __name__ == "__main__":
    main(Path(sys.argv[1]))

