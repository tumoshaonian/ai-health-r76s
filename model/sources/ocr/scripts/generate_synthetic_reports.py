from __future__ import annotations

import hashlib
import io
import json
import random
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "data" / "synthetic"
FONT_PATH = Path("C:/Windows/Fonts/msyh.ttc")
SEED = 20260805
DISCLAIMER = "SYNTHETIC_ENGINEERING_ONLY / 合成工程样本 / 禁止产品训练与正式评测"

ROWS = [
    ("空腹血糖", "6.8", "mmol/L", "3.9-6.1", "fasting_glucose"),
    ("总胆固醇", "4.72", "mmol/L", "2.8-5.2", "total_cholesterol"),
    ("高密度脂蛋白胆固醇", "1.28", "mmol/L", "1.0-2.0", "hdl_cholesterol"),
    ("低密度脂蛋白胆固醇", "2.61", "mmol/L", "0-3.4", "ldl_cholesterol"),
    ("甘油三酯", "1.36", "mmol/L", "0.3-1.7", "triglycerides"),
    ("肌酐", "78", "umol/L", "41-111", "creatinine"),
    ("尿酸", "420", "umol/L", "208-428", "uric_acid"),
    ("白细胞", "5.2", "×10^9/L", "3.5-9.5", "white_blood_cell_count"),
    ("血红蛋白", "142", "g/L", "115-150", "hemoglobin"),
    ("谷丙转氨酶", "32", "U/L", "7-40", "alanine_aminotransferase"),
    ("白蛋白", "46.1", "g/L", "40-55", "albumin"),
]


def _font(size: int) -> ImageFont.FreeTypeFont:
    if not FONT_PATH.is_file():
        raise RuntimeError("required local Chinese font is unavailable")
    return ImageFont.truetype(str(FONT_PATH), size=size)


def _base_report(sample_number: int) -> Image.Image:
    image = Image.new("RGB", (1800, 2400), "white")
    draw = ImageDraw.Draw(image)
    draw.text((90, 55), DISCLAIMER, font=_font(34), fill=(180, 0, 0))
    draw.text((565, 145), "体检检验报告（合成）", font=_font(58), fill="black")
    draw.text(
        (90, 255),
        f"样本标识：SYNTHETIC-CN-{sample_number:04d}    姓名：合成人物",
        font=_font(32),
        fill="black",
    )
    draw.text(
        (90, 315),
        "生成日期：2026-08-05    用途：本地工程管线测试",
        font=_font(30),
        fill="black",
    )
    columns = [90, 535, 830, 1110, 1510, 1710]
    top = 420
    row_height = 120
    headers = ["项目", "结果", "单位", "参考区间", "提示"]
    for index, header in enumerate(headers):
        draw.text((columns[index] + 18, top + 28), header, font=_font(30), fill="black")
    for row_index, (name, value, unit, reference, _) in enumerate(ROWS, start=1):
        y = top + row_index * row_height
        values = [name, value, unit, reference, "仅供确认"]
        for index, value_text in enumerate(values):
            draw.text((columns[index] + 18, y + 30), value_text, font=_font(27), fill="black")
    bottom = top + (len(ROWS) + 1) * row_height
    for x in columns:
        draw.line((x, top, x, bottom), fill=(45, 45, 45), width=3)
    for row_index in range(len(ROWS) + 2):
        y = top + row_index * row_height
        draw.line((columns[0], y, columns[-1], y), fill=(45, 45, 45), width=3)
    draw.text(
        (90, bottom + 80),
        "本页没有真实个人信息；数值为固定合成值，不代表医学建议。",
        font=_font(30),
        fill=(120, 0, 0),
    )
    return image


def _perspective(image: Image.Image) -> Image.Image:
    array = np.asarray(image)
    height, width = array.shape[:2]
    source = np.float32([[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]])
    destination = np.float32(
        [[60, 35], [width - 85, 0], [width - 20, height - 55], [20, height - 5]]
    )
    matrix = cv2.getPerspectiveTransform(source, destination)
    warped = cv2.warpPerspective(array, matrix, (width, height), borderValue=(242, 242, 242))
    return Image.fromarray(warped)


def _uneven_light(image: Image.Image) -> Image.Image:
    array = np.asarray(image).astype(np.float32)
    _, width = array.shape[:2]
    gradient = np.linspace(0.62, 1.05, width, dtype=np.float32)[None, :, None]
    return Image.fromarray(np.clip(array * gradient, 0, 255).astype(np.uint8))


def _write_pdf(images: list[Image.Image], target: Path) -> None:
    page_width, page_height = A4
    pdf = canvas.Canvas(str(target), pagesize=A4, pageCompression=1)
    for image in images:
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        buffer.seek(0)
        pdf.drawImage(ImageReader(buffer), 0, 0, width=page_width, height=page_height)
        pdf.showPage()
    pdf.save()


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> int:
    random.seed(SEED)
    np.random.seed(SEED)
    OUTPUT.mkdir(parents=True, exist_ok=True)
    base = _base_report(1)
    variants: dict[str, tuple[Image.Image, str]] = {
        "synthetic_clean.png": (base, "clean"),
        "synthetic_rotated.png": (
            base.rotate(1.7, resample=Image.Resampling.BICUBIC, expand=False, fillcolor="white"),
            "rotation_1.7_degrees",
        ),
        "synthetic_blurred.png": (
            base.filter(ImageFilter.GaussianBlur(radius=1.4)),
            "gaussian_blur_1.4",
        ),
        "synthetic_uneven_light.png": (_uneven_light(base), "horizontal_lighting_gradient"),
        "synthetic_perspective.png": (_perspective(base), "perspective_warp"),
    }
    artifacts: list[dict[str, object]] = []
    for filename, (image, transformation) in variants.items():
        target = OUTPUT / filename
        image.save(target, format="PNG", optimize=True)
        artifacts.append(
            {
                "path": target.relative_to(ROOT).as_posix(),
                "sha256": _sha256(target),
                "transformation": transformation,
                "synthetic_engineering_only": True,
            }
        )
    compressed = ImageEnhance.Contrast(base).enhance(0.92)
    compressed_target = OUTPUT / "synthetic_compressed.jpg"
    compressed.save(compressed_target, format="JPEG", quality=48, subsampling=2)
    artifacts.append(
        {
            "path": compressed_target.relative_to(ROOT).as_posix(),
            "sha256": _sha256(compressed_target),
            "transformation": "jpeg_quality_48",
            "synthetic_engineering_only": True,
        }
    )
    pdf_target = OUTPUT / "synthetic_multipage.pdf"
    _write_pdf([base, _base_report(2)], pdf_target)
    artifacts.append(
        {
            "path": pdf_target.relative_to(ROOT).as_posix(),
            "sha256": _sha256(pdf_target),
            "transformation": "two_page_raster_pdf",
            "synthetic_engineering_only": True,
        }
    )
    payload = {
        "schema_version": "1.0.0",
        "seed": SEED,
        "scope": "synthetic_engineering_only",
        "formal_training_allowed": False,
        "formal_evaluation_allowed": False,
        "source": "locally_generated_no_real_person_data",
        "font": {
            "local_path": str(FONT_PATH),
            "copied_or_redistributed": False,
            "license_review_status": "not_redistributed_engineering_render_only",
        },
        "indicators": [
            {
                "display_name": name,
                "raw_value": value,
                "raw_unit": unit,
                "reference_range_raw": reference,
                "standard_name": standard_name,
            }
            for name, value, unit, reference, standard_name in ROWS
        ],
        "artifacts": artifacts,
    }
    manifest = OUTPUT / "synthetic_ground_truth.json"
    manifest.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"artifacts": len(artifacts), "manifest": str(manifest)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
