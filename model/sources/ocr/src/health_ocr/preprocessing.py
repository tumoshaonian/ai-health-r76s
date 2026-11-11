from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image

from health_ocr.document_detection import detect_document, perspective_correct

PREPROCESSING_VERSION = "engineering-preprocessing-v0.1"


@dataclass(frozen=True)
class PreparedPage:
    image: np.ndarray
    transformations: tuple[str, ...]
    warnings: tuple[str, ...]


def prepare_page(
    image: Image.Image,
    *,
    trusted_orientation_degrees: int | None = None,
    apply_perspective: bool = True,
) -> PreparedPage:
    array = np.asarray(image.convert("RGB"), dtype=np.uint8)
    transformations: list[str] = []
    warnings: list[str] = []
    if trusted_orientation_degrees is None:
        warnings.append("orientation_unverified")
    elif trusted_orientation_degrees not in {0, 90, 180, 270}:
        warnings.append("orientation_invalid")
    elif trusted_orientation_degrees:
        rotations = {
            90: cv2.ROTATE_90_CLOCKWISE,
            180: cv2.ROTATE_180,
            270: cv2.ROTATE_90_COUNTERCLOCKWISE,
        }
        array = cv2.rotate(array, rotations[trusted_orientation_degrees])
        transformations.append(f"rotate_{trusted_orientation_degrees}")
    if apply_perspective:
        detection = detect_document(array)
        warnings.extend(detection.warnings)
        corrected = perspective_correct(array, detection)
        if corrected.shape != array.shape or not np.array_equal(corrected, array):
            array = corrected
            transformations.append("perspective_correct")
    return PreparedPage(
        image=np.ascontiguousarray(array),
        transformations=tuple(transformations),
        warnings=tuple(dict.fromkeys(warnings)),
    )

