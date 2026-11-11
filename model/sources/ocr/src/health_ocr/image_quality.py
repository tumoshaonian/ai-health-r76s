from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image


@dataclass(frozen=True)
class ImageQualityReport:
    status: str
    width: int
    height: int
    blur_variance: float
    mean_brightness: float
    dark_fraction: float
    overexposed_fraction: float
    clipped_fraction: float
    warnings: tuple[str, ...]


def _component_fractions(mask: np.ndarray, *, internal_only: bool) -> list[float]:
    height, width = mask.shape
    count, _, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), 8)
    fractions: list[float] = []
    for index in range(1, count):
        x, y, component_width, component_height, area = stats[index]
        if internal_only and (
            x == 0
            or y == 0
            or x + component_width >= width
            or y + component_height >= height
        ):
            continue
        fractions.append(int(area) / float(width * height))
    return fractions


def assess_image_quality(
    image: Image.Image,
    *,
    minimum_width: int,
    minimum_height: int,
    blur_variance_floor: float,
    dark_mean_floor: float,
    overexposed_fraction_ceiling: float,
    clipped_fraction_ceiling: float,
    possible_occlusion_area_fraction_floor: float = 0.03,
    possible_glare_area_fraction_floor: float = 0.01,
    possible_glare_area_fraction_ceiling: float = 0.25,
    colored_markup_fraction_floor: float = 0.002,
) -> ImageQualityReport:
    array = np.asarray(image.convert("RGB"), dtype=np.uint8)
    gray = cv2.cvtColor(array, cv2.COLOR_RGB2GRAY)
    blur_variance = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    mean_brightness = float(gray.mean())
    dark_fraction = float((gray <= 15).mean())
    overexposed_fraction = float((gray >= 245).mean())
    clipped_fraction = float(((gray <= 3) | (gray >= 252)).mean())
    contrast_standard_deviation = float(gray.std())
    dark_component_fractions = _component_fractions(gray <= 12, internal_only=False)
    largest_dark_component_fraction = max(dark_component_fractions, default=0.0)
    internal_bright_component_fractions = _component_fractions(
        gray >= 250, internal_only=True
    )
    localized_bright_candidates = [
        fraction
        for fraction in internal_bright_component_fractions
        if fraction >= possible_glare_area_fraction_floor
    ]
    largest_internal_bright_component_fraction = max(
        localized_bright_candidates, default=0.0
    )
    hsv = cv2.cvtColor(array, cv2.COLOR_RGB2HSV)
    blue_markup_fraction = float(
        ((hsv[:, :, 0] >= 90) & (hsv[:, :, 0] <= 135) & (hsv[:, :, 1] >= 90)).mean()
    )
    warnings: list[str] = []
    if image.width < minimum_width or image.height < minimum_height:
        warnings.append("image_too_small")
    if blur_variance < blur_variance_floor:
        warnings.append("image_blurry")
    if mean_brightness < dark_mean_floor:
        warnings.append("image_too_dark")
    if (
        overexposed_fraction > overexposed_fraction_ceiling
        and contrast_standard_deviation < 12.0
    ):
        warnings.append("image_overexposed")
    if clipped_fraction > clipped_fraction_ceiling and contrast_standard_deviation < 20.0:
        warnings.append("image_extreme_clipping")
    if largest_dark_component_fraction >= possible_occlusion_area_fraction_floor:
        warnings.append("possible_partial_occlusion")
    if (
        possible_glare_area_fraction_floor
        <= largest_internal_bright_component_fraction
        <= possible_glare_area_fraction_ceiling
        and len(localized_bright_candidates) <= 3
        and contrast_standard_deviation >= 20.0
    ):
        warnings.append("possible_localized_glare")
    if blue_markup_fraction >= colored_markup_fraction_floor:
        warnings.append("possible_handwritten_or_colored_markup")
    status = "PASS" if not warnings else "MANUAL_PROCESSING_REQUIRED"
    return ImageQualityReport(
        status=status,
        width=image.width,
        height=image.height,
        blur_variance=blur_variance,
        mean_brightness=mean_brightness,
        dark_fraction=dark_fraction,
        overexposed_fraction=overexposed_fraction,
        clipped_fraction=clipped_fraction,
        warnings=tuple(warnings),
    )
