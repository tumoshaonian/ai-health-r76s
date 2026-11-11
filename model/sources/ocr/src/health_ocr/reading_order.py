from __future__ import annotations

from health_ocr.schemas import OCRLine


def reading_order(lines: list[OCRLine]) -> list[OCRLine]:
    def key(line: OCRLine) -> tuple[float, float, float]:
        if len(line.source_box) >= 4:
            x_values = line.source_box[0::2]
            y_values = line.source_box[1::2]
            return float(line.source_page), min(y_values), min(x_values)
        return float(line.source_page), float("inf"), float("inf")

    return sorted(lines, key=key)

