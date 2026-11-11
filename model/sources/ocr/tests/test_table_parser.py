from __future__ import annotations

from health_ocr.layout_analysis import analyze_layout
from health_ocr.schemas import OCRLine
from health_ocr.table_parser import group_rows, merge_row_lines


def test_table_cells_in_same_row_are_merged_for_structured_extraction() -> None:
    lines = [
        OCRLine(text="空腹血糖", confidence=0.98, source_page=1, source_box=[10, 20, 100, 50]),
        OCRLine(text="6.8", confidence=0.97, source_page=1, source_box=[120, 21, 180, 50]),
        OCRLine(text="mmol/L", confidence=0.96, source_page=1, source_box=[200, 20, 280, 51]),
    ]
    result = analyze_layout(lines)
    assert result.table_like is True
    assert len(result.ordered_lines) == 1
    assert result.ordered_lines[0].text == "空腹血糖 6.8 mmol/L"
    assert result.ordered_lines[0].confidence == 0.96


def test_sloped_cells_merge_without_crossing_into_next_row() -> None:
    lines = [
        OCRLine(text="空腹血糖", confidence=0.99, source_page=1, source_box=[10, 60, 100, 90]),
        OCRLine(text="6.8", confidence=0.99, source_page=1, source_box=[150, 45, 200, 75]),
        OCRLine(text="mmol/L", confidence=0.99, source_page=1, source_box=[250, 30, 340, 60]),
        OCRLine(text="尿酸", confidence=0.99, source_page=1, source_box=[10, 180, 100, 210]),
        OCRLine(text="420", confidence=0.99, source_page=1, source_box=[150, 165, 200, 195]),
        OCRLine(text="umol/L", confidence=0.99, source_page=1, source_box=[250, 150, 340, 180]),
    ]
    result = analyze_layout(lines)
    assert [line.text for line in result.ordered_lines] == [
        "空腹血糖 6.8 mmol/L",
        "尿酸 420 umol/L",
    ]


def test_rotated_table_cells_are_grouped_using_polygon_slope() -> None:
    lines = [
        OCRLine(
            text="空腹血糖",
            confidence=0.98,
            source_page=1,
            source_box=[10, 20, 100, 23, 100, 53, 10, 50],
        ),
        OCRLine(
            text="6.8",
            confidence=0.97,
            source_page=1,
            source_box=[520, 37, 580, 39, 580, 69, 520, 67],
        ),
        OCRLine(
            text="mmol/L",
            confidence=0.96,
            source_page=1,
            source_box=[900, 50, 1010, 54, 1010, 84, 900, 80],
        ),
    ]
    rows = group_rows(lines, y_tolerance=12.0)
    assert len(rows) == 1
    assert merge_row_lines(rows)[0].text == "空腹血糖 6.8 mmol/L"
