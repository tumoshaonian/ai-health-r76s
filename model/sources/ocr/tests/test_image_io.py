from __future__ import annotations

import io
import struct
import zlib

import pytest
from PIL import Image

from health_ocr.image_io import FileSafetyError, decode_image, sniff_kind, validate_upload_size


def png_bytes(width: int = 64, height: int = 64) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), "white").save(buffer, format="PNG")
    return buffer.getvalue()


def test_signature_detection_does_not_trust_filename() -> None:
    assert sniff_kind(png_bytes()) == "png"
    with pytest.raises(FileSafetyError, match="unsupported_or_spoofed"):
        sniff_kind(b"not a png despite .png name")


def test_upload_size_rejects_empty_and_large() -> None:
    with pytest.raises(FileSafetyError, match="empty_file"):
        validate_upload_size(b"", maximum_bytes=10)
    with pytest.raises(FileSafetyError, match="file_too_large"):
        validate_upload_size(b"1" * 11, maximum_bytes=10)


def test_image_decode_checks_pixel_limit_and_corruption() -> None:
    result = decode_image(png_bytes(), maximum_pixels=5000)
    assert result.image.size == (64, 64)
    with pytest.raises(FileSafetyError, match="image_pixel_limit_exceeded"):
        decode_image(png_bytes(100, 100), maximum_pixels=5000)
    with pytest.raises(FileSafetyError, match="corrupt_image"):
        decode_image(b"\x89PNG\r\n\x1a\ntruncated", maximum_pixels=5000)


def test_true_png_decompression_bomb_header_fails_closed_before_decode() -> None:
    data = bytearray(png_bytes(1, 1))
    data[16:20] = struct.pack(">I", 50_000)
    data[20:24] = struct.pack(">I", 50_000)
    data[29:33] = struct.pack(">I", zlib.crc32(data[12:29]) & 0xFFFFFFFF)
    with pytest.raises(
        FileSafetyError,
        match="image_decompression_bomb|image_pixel_limit_exceeded",
    ):
        decode_image(bytes(data), maximum_pixels=40_000_000)


def test_pillow_decompression_bomb_warning_is_rejected(tmp_path, monkeypatch) -> None:
    del tmp_path
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 1000)
    with pytest.raises(FileSafetyError, match="image_decompression_bomb"):
        decode_image(png_bytes(50, 50), maximum_pixels=10_000)
