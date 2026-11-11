from __future__ import annotations

import io
from dataclasses import dataclass

import pypdfium2 as pdfium
from PIL import Image
from pypdf import PdfReader
from pypdf.generic import ArrayObject, DictionaryObject, IndirectObject

from health_ocr.image_io import FileSafetyError, sniff_kind

ACTIVE_PDF_MARKERS = (
    b"/JavaScript",
    b"/JS",
    b"/OpenAction",
    b"/AA",
    b"/Launch",
    b"/EmbeddedFile",
    b"/RichMedia",
)
ACTIVE_PDF_KEYS = {
    "/JavaScript",
    "/JS",
    "/OpenAction",
    "/AA",
    "/Launch",
    "/EmbeddedFile",
    "/EmbeddedFiles",
    "/RichMedia",
}


@dataclass(frozen=True)
class SafePdf:
    page_count: int
    pages: list[Image.Image]
    active_content_detected: bool = False


def _has_active_pdf_objects(reader: PdfReader) -> bool:
    pending: list[object] = [reader.trailer]
    visited_indirect: set[tuple[int, int]] = set()
    inspected = 0
    while pending:
        inspected += 1
        if inspected > 100_000:
            raise FileSafetyError("pdf_object_graph_limit_exceeded")
        current = pending.pop()
        if isinstance(current, IndirectObject):
            identity = (current.idnum, current.generation)
            if identity in visited_indirect:
                continue
            visited_indirect.add(identity)
            current = current.get_object()
        if isinstance(current, DictionaryObject):
            if any(str(key) in ACTIVE_PDF_KEYS for key in current):
                return True
            pending.extend(current.values())
        elif isinstance(current, ArrayObject):
            pending.extend(current)
    return False


def inspect_pdf(data: bytes, *, maximum_pages: int) -> int:
    if sniff_kind(data) != "pdf":
        raise FileSafetyError("not_a_pdf")
    try:
        reader = PdfReader(io.BytesIO(data), strict=True)
        if reader.is_encrypted:
            raise FileSafetyError("encrypted_pdf_not_supported")
        if _has_active_pdf_objects(reader):
            raise FileSafetyError("active_pdf_content_not_supported")
        page_count = len(reader.pages)
    except FileSafetyError:
        raise
    except Exception as exc:
        if any(marker in data for marker in ACTIVE_PDF_MARKERS):
            raise FileSafetyError("active_pdf_content_not_supported") from exc
        raise FileSafetyError("corrupt_or_unsupported_pdf") from exc
    if page_count < 1:
        raise FileSafetyError("pdf_has_no_pages")
    if page_count > maximum_pages:
        raise FileSafetyError("pdf_page_limit_exceeded")
    return page_count


def render_pdf(
    data: bytes,
    *,
    maximum_pages: int,
    maximum_pixels_per_page: int,
    scale: float = 2.0,
) -> SafePdf:
    page_count = inspect_pdf(data, maximum_pages=maximum_pages)
    pages: list[Image.Image] = []
    document = None
    try:
        document = pdfium.PdfDocument(data)
        if len(document) != page_count:
            raise FileSafetyError("pdf_parser_page_count_mismatch")
        for index in range(page_count):
            page = document[index]
            try:
                width, height = page.get_size()
                rendered_pixels = int(width * scale) * int(height * scale)
                if rendered_pixels > maximum_pixels_per_page:
                    raise FileSafetyError("rendered_pdf_page_pixel_limit_exceeded")
                bitmap = page.render(scale=scale, rotation=0)
                image = bitmap.to_pil().convert("RGB")
                image.load()
                pages.append(image)
            finally:
                page.close()
    except FileSafetyError:
        raise
    except Exception as exc:
        raise FileSafetyError("pdf_render_failed") from exc
    finally:
        if document is not None:
            document.close()
    return SafePdf(page_count=page_count, pages=pages)
