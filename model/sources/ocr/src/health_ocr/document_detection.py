from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np


@dataclass(frozen=True)
class DocumentDetectionResult:
    corners: np.ndarray | None
    confidence: float
    warnings: tuple[str, ...]


def _order_points(points: np.ndarray) -> np.ndarray:
    ordered = np.zeros((4, 2), dtype=np.float32)
    coordinate_sum = points.sum(axis=1)
    coordinate_diff = np.diff(points, axis=1).ravel()
    ordered[0] = points[np.argmin(coordinate_sum)]
    ordered[2] = points[np.argmax(coordinate_sum)]
    ordered[1] = points[np.argmin(coordinate_diff)]
    ordered[3] = points[np.argmax(coordinate_diff)]
    return ordered


def detect_document(image: np.ndarray) -> DocumentDetectionResult:
    height, width = image.shape[:2]
    gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    blurred = cv2.GaussianBlur(gray, (5, 5), 0)
    edges = cv2.Canny(blurred, 50, 150)
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    image_area = float(width * height)
    for contour in sorted(contours, key=cv2.contourArea, reverse=True)[:10]:
        perimeter = cv2.arcLength(contour, True)
        polygon = cv2.approxPolyDP(contour, 0.02 * perimeter, True)
        area_ratio = cv2.contourArea(contour) / image_area
        if len(polygon) == 4 and area_ratio >= 0.45:
            confidence = min(0.99, max(0.0, area_ratio))
            return DocumentDetectionResult(
                corners=_order_points(polygon.reshape(4, 2).astype(np.float32)),
                confidence=confidence,
                warnings=(),
            )
    return DocumentDetectionResult(
        corners=None,
        confidence=0.0,
        warnings=("document_boundary_uncertain",),
    )


def perspective_correct(image: np.ndarray, detection: DocumentDetectionResult) -> np.ndarray:
    if detection.corners is None or detection.confidence < 0.60:
        return image.copy()
    top_left, top_right, bottom_right, bottom_left = detection.corners
    width = int(
        max(
            np.linalg.norm(bottom_right - bottom_left),
            np.linalg.norm(top_right - top_left),
        )
    )
    height = int(
        max(
            np.linalg.norm(top_right - bottom_right),
            np.linalg.norm(top_left - bottom_left),
        )
    )
    if width < 32 or height < 32:
        return image.copy()
    destination = np.array(
        [[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]],
        dtype=np.float32,
    )
    matrix = cv2.getPerspectiveTransform(detection.corners, destination)
    return cv2.warpPerspective(image, matrix, (width, height))

