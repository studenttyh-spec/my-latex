"""Extract an inspected rectangle of a real PDF page and record its provenance."""
import argparse
import hashlib
import json
from pathlib import Path

import fitz


def crop(source, page_number, caption, coordinates, target, dpi=240):
    if not caption.strip():
        raise ValueError("Supply the source's exact visible figure or table caption fragment.")
    if not 100 <= dpi <= 600:
        raise ValueError("Use 100–600 dpi.")
    with fitz.open(source) as pdf:
        if not 1 <= page_number <= len(pdf):
            raise ValueError("The requested PDF page is out of bounds.")
        page = pdf[page_number - 1]
        rect = fitz.Rect(*coordinates)
        if rect.is_empty or rect.is_infinite or rect not in page.rect:
            raise ValueError("The crop must be a nonempty rectangle on the inspected paper page.")
        if " ".join(caption.split()) not in " ".join(page.get_text().split()):
            raise ValueError("The caption was not located on this page. Inspect the page and record an alternative actual anchor.")
        target.parent.mkdir(parents=True, exist_ok=True)
        page.get_pixmap(clip=rect, dpi=dpi, alpha=False).save(target)
    return {
        "source_file": str(source), "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "source_page": page_number, "caption_fragment": caption,
        "clip_pts": coordinates, "dpi": dpi, "asset": str(target),
        "asset_sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--page", type=int, required=True)
    parser.add_argument("--caption", required=True)
    parser.add_argument("--clip", type=float, nargs=4, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--dpi", type=int, default=240)
    args = parser.parse_args()
    try:
        print(json.dumps(crop(args.source, args.page, args.caption, args.clip,
                              args.out, args.dpi), ensure_ascii=False, indent=2))
    except (OSError, ValueError, RuntimeError) as error:
        parser.exit(2, f"Cannot confirm the figure crop: {error}\n")


if __name__ == "__main__":
    main()