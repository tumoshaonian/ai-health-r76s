from __future__ import annotations

from PIL import Image, ImageDraw

from health_ocr.image_quality import assess_image_quality
from health_ocr.preprocessing import prepare_page


def test_blank_overexposed_image_requires_manual_processing() -> None:
    report = assess_image_quality(
        Image.new("RGB", (640, 480), "white"),
        minimum_width=320,
        minimum_height=320,
        blur_variance_floor=35.0,
        dark_mean_floor=35.0,
        overexposed_fraction_ceiling=0.35,
        clipped_fraction_ceiling=0.50,
    )
    assert report.status == "MANUAL_PROCESSING_REQUIRED"
    assert "image_overexposed" in report.warnings
    assert "image_blurry" in report.warnings


def test_unverified_orientation_is_not_silently_rotated() -> None:
    page = prepare_page(Image.new("RGB", (640, 480), "gray"), apply_perspective=False)
    assert "orientation_unverified" in page.warnings
    assert not page.transformations


def test_dark_and_blurry_images_require_manual_processing() -> None:
    common = {
        "minimum_width": 320,
        "minimum_height": 320,
        "blur_variance_floor": 35.0,
        "dark_mean_floor": 35.0,
        "overexposed_fraction_ceiling": 0.35,
        "clipped_fraction_ceiling": 0.50,
    }
    dark = assess_image_quality(Image.new("RGB", (640, 480), 10), **common)
    assert dark.status == "MANUAL_PROCESSING_REQUIRED"
    assert "image_too_dark" in dark.warnings
    blurry = assess_image_quality(Image.new("RGB", (640, 480), 100), **common)
    assert blurry.status == "MANUAL_PROCESSING_REQUIRED"
    assert "image_blurry" in blurry.warnings


def test_occlusion_glare_and_colored_markup_fail_closed() -> None:
    common = {
        "minimum_width": 320,
        "minimum_height": 320,
        "blur_variance_floor": 0.0,
        "dark_mean_floor": 35.0,
        "overexposed_fraction_ceiling": 0.35,
        "clipped_fraction_ceiling": 0.50,
    }
    occluded = Image.new("RGB", (640, 480), "white")
    ImageDraw.Draw(occluded).rectangle((160, 120, 480, 300), fill="black")
    occlusion_report = assess_image_quality(occluded, **common)
    assert occlusion_report.status == "MANUAL_PROCESSING_REQUIRED"
    assert "possible_partial_occlusion" in occlusion_report.warnings

    glare = Image.new("RGB", (640, 480), (165, 165, 165))
    glare_draw = ImageDraw.Draw(glare)
    for y in range(40, 440, 30):
        glare_draw.line((20, y, 620, y), fill=(40, 40, 40), width=2)
    glare_draw.ellipse((240, 140, 400, 340), fill="white")
    glare_report = assess_image_quality(glare, **common)
    assert glare_report.status == "MANUAL_PROCESSING_REQUIRED"
    assert "possible_localized_glare" in glare_report.warnings

    marked = Image.new("RGB", (640, 480), "white")
    marked_draw = ImageDraw.Draw(marked)
    marked_draw.line((80, 100, 560, 360), fill=(0, 70, 220), width=8)
    marked_draw.line((80, 360, 560, 100), fill=(0, 70, 220), width=8)
    markup_report = assess_image_quality(marked, **common)
    assert markup_report.status == "MANUAL_PROCESSING_REQUIRED"
    assert "possible_handwritten_or_colored_markup" in markup_report.warnings


def test_clean_white_table_cells_are_not_misclassified_as_glare() -> None:
    image = Image.new("RGB", (640, 480), "white")
    draw = ImageDraw.Draw(image)
    for x in range(40, 641, 100):
        draw.line((x, 40, x, 440), fill="black", width=3)
    for y in range(40, 441, 80):
        draw.line((40, y, 640, y), fill="black", width=3)
    report = assess_image_quality(
        image,
        minimum_width=320,
        minimum_height=320,
        blur_variance_floor=0.0,
        dark_mean_floor=35.0,
        overexposed_fraction_ceiling=0.95,
        clipped_fraction_ceiling=0.95,
    )
    assert "possible_localized_glare" not in report.warnings
