"""Synthetic PDFs for the PDF export tests, built with permissively licensed tools only."""

from __future__ import annotations

import ctypes
import zlib
from collections.abc import Callable
from io import BytesIO

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
from PIL import Image
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

Draw = Callable[[canvas.Canvas, float], None]


def build(*pages: tuple[float, float, Draw], **options) -> bytes:
    """One PDF page per (width, height, draw). draw receives the canvas and the page height.

    Coordinates passed to the helpers below are top-left based, like the rendered image.
    """
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, invariant=1, **options)
    for width, height, draw in pages:
        pdf.setPageSize((width, height))
        draw(pdf, height)
        pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def text(pdf: canvas.Canvas, height: float, x: float, y: float, value: str, *, size: float = 12, font: str = "Helvetica", mode: int = 0) -> None:
    obj = pdf.beginText()
    obj.setFont(font, size)
    obj.setTextRenderMode(mode)
    obj.setTextOrigin(x, height - y)
    obj.textOut(value)
    pdf.drawText(obj)


def image(pdf: canvas.Canvas, height: float, box: tuple[float, float, float, float], color: tuple[int, int, int]) -> None:
    x0, y0, x1, y1 = box
    pdf.drawImage(ImageReader(Image.new("RGB", (10, 10), color)), x0, height - y1, width=x1 - x0, height=y1 - y0)


def render(data: bytes, index: int = 0, scale: float = 200 / 72) -> Image.Image:
    document = pdfium.PdfDocument(data)
    try:
        page = document[index]
        return page.render(scale=scale, may_draw_forms=False, draw_annots=False, rev_byteorder=True).to_pil().convert("RGB")
    finally:
        document.close()


def page_image(data: bytes, index: int = 0) -> Image.Image:
    """The single image a raster export page is made of, at its own resolution."""
    document = pdfium.PdfDocument(data)
    try:
        page = document[index]
        (obj,) = list(page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_IMAGE]))
        return obj.get_bitmap(render=False).to_pil().convert("RGB")
    finally:
        document.close()


def page_sizes(data: bytes) -> list[tuple[float, float]]:
    document = pdfium.PdfDocument(data)
    try:
        return [tuple(round(v, 2) for v in page.get_size()) for page in document]
    finally:
        document.close()


def render_modes(data: bytes, index: int = 0) -> set[int]:
    document = pdfium.PdfDocument(data)
    try:
        page = document[index]
        return {pdfium_c.FPDFTextObj_GetTextRenderMode(obj.raw) for obj in page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_TEXT])}
    finally:
        document.close()


def annotation_count(data: bytes, index: int = 0) -> int:
    document = pdfium.PdfDocument(data)
    try:
        page = document[index]
        return pdfium_c.FPDFPage_GetAnnotCount(page.raw)
    finally:
        document.close()


def add_text(data: bytes, index: int, x: float, y: float, value: str, size: float = 12) -> bytes:
    """Add visible Helvetica text to an existing page, as an AI tool or editor would."""
    document = pdfium.PdfDocument(data)
    try:
        page = document[index]
        obj = pdfium_c.FPDFPageObj_NewTextObj(document.raw, b"Helvetica", ctypes.c_float(size))
        encoded = (value + "\0").encode("utf-16-le")
        buffer = ctypes.create_string_buffer(encoded)
        pdfium_c.FPDFText_SetText(obj, ctypes.cast(buffer, ctypes.POINTER(pdfium_c.FPDF_WCHAR)))
        pdfium_c.FPDFPageObj_Transform(obj, 1, 0, 0, 1, x, page.get_height() - y)
        pdfium_c.FPDFPage_InsertObject(page.raw, obj)
        page.gen_content()
        out = BytesIO()
        document.save(out)
        return out.getvalue()
    finally:
        document.close()


def raw_pdf(catalog: str = "", page: str = "", content: bytes = b"BT /F1 12 Tf 40 700 Td (Mario Bianchi) Tj ET", extra: list[str] | None = None) -> bytes:
    """A minimal hand-written PDF, for catalog and object features ReportLab cannot produce."""
    stream = zlib.compress(content)
    objects = [
        f"<< /Type /Catalog /Pages 2 0 R {catalog} >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
        f"/Resources << /Font << /F1 5 0 R >> >> {page} >>",
        None,
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        *(extra or []),
    ]
    out = BytesIO()
    out.write(b"%PDF-1.7\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(f"{number} 0 obj\n".encode())
        if body is None:
            out.write(f"<< /Length {len(stream)} /Filter /FlateDecode >>\nstream\n".encode() + stream + b"\nendstream")
        else:
            out.write(body.encode())
        out.write(b"\nendobj\n")
    xref = out.tell()
    out.write(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        out.write(f"{offset:010d} 00000 n \n".encode())
    out.write(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return out.getvalue()
