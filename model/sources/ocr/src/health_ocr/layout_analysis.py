from __future__ import annotations

from dataclasses import dataclass

from health_ocr.reading_order import reading_order
from health_ocr.schemas import OCRLine
from health_ocr.table_parser import group_rows, merge_row_lines

ENGINEERING_ROW_Y_TOLERANCE = 55.0


@dataclass(frozen=True)
class LayoutResult:
    ordered_lines: list[OCRLine]
    table_like: bool
    confidence: float
    warnings: tuple[str, ...]


def analyze_layout(lines: list[OCRLine]) -> LayoutResult:
    ordered = reading_order(lines)
    boxed = [line for line in ordered if len(line.source_box) >= 4]
    table_like = len(boxed) >= 3
    confidence = min(0.95, len(boxed) / max(1, len(ordered)))
    warnings = () if table_like else ("table_layout_uncertain",)
    if table_like:
        ordered = merge_row_lines(
            group_rows(ordered, y_tolerance=ENGINEERING_ROW_Y_TOLERANCE)
        )
    return LayoutResult(ordered, table_like, confidence, warnings)
