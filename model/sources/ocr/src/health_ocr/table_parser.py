from __future__ import annotations

from dataclasses import dataclass
from statistics import median

from health_ocr.schemas import OCRLine


@dataclass(frozen=True)
class TableRow:
    page: int
    lines: tuple[OCRLine, ...]


def _center(line: OCRLine) -> tuple[float, float]:
    x_values = line.source_box[0::2]
    y_values = line.source_box[1::2]
    return sum(x_values) / len(x_values), sum(y_values) / len(y_values)


def _page_text_slopes(lines: list[OCRLine]) -> dict[int, float]:
    slopes: dict[int, list[float]] = {}
    for line in lines:
        if len(line.source_box) != 8:
            continue
        x1, y1, x2, y2, x3, y3, x4, y4 = line.source_box
        candidates = []
        for left_x, left_y, right_x, right_y in (
            (x1, y1, x2, y2),
            (x4, y4, x3, y3),
        ):
            width = right_x - left_x
            if abs(width) >= 5:
                candidates.append((right_y - left_y) / width)
        if candidates:
            slope = median(candidates)
            if abs(slope) <= 0.20:
                slopes.setdefault(line.source_page, []).append(slope)
    return {page: median(values) for page, values in slopes.items() if values}


def group_rows(lines: list[OCRLine], *, y_tolerance: float = 12.0) -> list[TableRow]:
    rows: list[list[OCRLine]] = []
    adjusted_centers: list[float] = []
    page_slopes = _page_text_slopes(lines)
    for line in lines:
        if len(line.source_box) < 4:
            rows.append([line])
            adjusted_centers.append(float("inf"))
            continue
        center_x, center_y = _center(line)
        center = center_y - page_slopes.get(line.source_page, 0.0) * center_x
        placed = False
        for index, existing in enumerate(rows):
            same_page = existing[0].source_page == line.source_page
            aligned = abs(adjusted_centers[index] - center) <= y_tolerance
            if same_page and aligned:
                existing.append(line)
                count = len(existing)
                adjusted_centers[index] = (
                    adjusted_centers[index] * (count - 1) + center
                ) / count
                placed = True
                break
        if not placed:
            rows.append([line])
            adjusted_centers.append(center)
    result: list[TableRow] = []
    for row in rows:
        row.sort(key=lambda item: min(item.source_box[0::2]) if item.source_box else float("inf"))
        result.append(TableRow(page=row[0].source_page, lines=tuple(row)))
    return result


def merge_row_lines(rows: list[TableRow]) -> list[OCRLine]:
    merged: list[OCRLine] = []
    for row in rows:
        if len(row.lines) == 1:
            merged.append(row.lines[0])
            continue
        coordinates = [value for line in row.lines for value in line.source_box]
        x_values = coordinates[0::2]
        y_values = coordinates[1::2]
        merged.append(
            OCRLine(
                text=" ".join(line.text for line in row.lines),
                confidence=min(line.confidence for line in row.lines),
                source_page=row.page,
                source_box=[min(x_values), min(y_values), max(x_values), max(y_values)],
            )
        )
    return merged
