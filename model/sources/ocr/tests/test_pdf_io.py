from __future__ import annotations

import io

import pytest
from pypdf import PdfReader, PdfWriter
from reportlab.pdfgen import canvas

from health_ocr.image_io import FileSafetyError
from health_ocr.pdf_io import inspect_pdf, render_pdf


def simple_pdf() -> bytes:
    buffer = io.BytesIO()
    document = canvas.Canvas(buffer, pagesize=(300, 200))
    document.drawString(20, 150, "SYNTHETIC ENGINEERING PDF")
    document.showPage()
    document.save()
    return buffer.getvalue()


def test_safe_pdf_page_count_and_render() -> None:
    data = simple_pdf()
    assert inspect_pdf(data, maximum_pages=2) == 1
    rendered = render_pdf(data, maximum_pages=2, maximum_pixels_per_page=2_000_000)
    assert rendered.page_count == 1
    assert rendered.pages[0].width > 0


def test_pdf_active_content_and_limits_fail_closed() -> None:
    with pytest.raises(FileSafetyError, match="active_pdf_content"):
        inspect_pdf(b"%PDF-1.4\n/JavaScript\n%%EOF", maximum_pages=2)
    with pytest.raises(FileSafetyError, match="pdf_page_limit_exceeded"):
        inspect_pdf(simple_pdf(), maximum_pages=0)


def test_encrypted_pdf_fails_closed() -> None:
    source = PdfReader(io.BytesIO(simple_pdf()))
    writer = PdfWriter()
    writer.append_pages_from_reader(source)
    writer.encrypt("engineering-test-password")
    encrypted = io.BytesIO()
    writer.write(encrypted)
    with pytest.raises(FileSafetyError, match="encrypted_pdf_not_supported"):
        inspect_pdf(encrypted.getvalue(), maximum_pages=2)
