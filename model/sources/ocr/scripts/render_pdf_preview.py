from __future__ import annotations

import sys
from pathlib import Path

from health_ocr.pdf_io import render_pdf


def main() -> int:
    if len(sys.argv) != 3:
        raise SystemExit("usage: render_pdf_preview.py INPUT.pdf OUTPUT_DIR")
    source = Path(sys.argv[1]).resolve()
    output = Path(sys.argv[2]).resolve()
    output.mkdir(parents=True, exist_ok=True)
    rendered = render_pdf(source.read_bytes(), maximum_pages=10, maximum_pixels_per_page=40_000_000)
    for index, image in enumerate(rendered.pages, start=1):
        image.save(output / f"page-{index}.png")
    print(f"rendered {len(rendered.pages)} pages")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
