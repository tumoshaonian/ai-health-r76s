from __future__ import annotations

import io
import warnings
from dataclasses import dataclass

from PIL import Image, ImageOps

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
JPEG_SIGNATURE = b"\xff\xd8\xff"
PDF_SIGNATURE = b"%PDF-"


class FileSafetyError(ValueError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class SafeImage:
    image: Image.Image
    detected_format: str
    animated: bool


def sniff_kind(data: bytes) -> str:
    if data.startswith(PNG_SIGNATURE):
        return "png"
    if data.startswith(JPEG_SIGNATURE):
        return "jpeg"
    if data.startswith(PDF_SIGNATURE):
        return "pdf"
    raise FileSafetyError("unsupported_or_spoofed_file_type")


def validate_upload_size(data: bytes, *, maximum_bytes: int) -> None:
    if not data:
        raise FileSafetyError("empty_file")
    if len(data) > maximum_bytes:
        raise FileSafetyError("file_too_large")


def decode_image(data: bytes, *, maximum_pixels: int) -> SafeImage:
    kind = sniff_kind(data)
    if kind == "pdf":
        raise FileSafetyError("pdf_must_use_pdf_pipeline")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as probe:
                if probe.format not in {"PNG", "JPEG"}:
                    raise FileSafetyError("decoded_format_not_allowlisted")
                if probe.width <= 0 or probe.height <= 0:
                    raise FileSafetyError("invalid_image_dimensions")
                if probe.width * probe.height > maximum_pixels:
                    raise FileSafetyError("image_pixel_limit_exceeded")
                animated = bool(getattr(probe, "n_frames", 1) > 1)
                if animated:
                    raise FileSafetyError("animated_image_not_supported")
                probe.verify()
            with Image.open(io.BytesIO(data)) as decoded:
                image = ImageOps.exif_transpose(decoded).convert("RGB")
                image.load()
    except FileSafetyError:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise FileSafetyError("image_decompression_bomb") from exc
    except (OSError, ValueError) as exc:
        raise FileSafetyError("corrupt_image") from exc
    return SafeImage(image=image, detected_format=kind, animated=False)

