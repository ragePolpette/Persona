"""Spike: raster-first PDF masking/restore without PyMuPDF.

Stack (all permissive): pdfminer.six for glyphs, pypdfium2 for rendering,
Pillow for raster coverage, ReportLab for rebuilding pages.

Pipeline per page:
  1. pdfminer.six extracts glyphs (text, bbox, baseline origin, size, color).
  2. pypdfium2 rasterizes the page at 200 DPI.
  3. Pillow paints over the sensitive glyph boxes with the sampled background.
  4. ReportLab builds an intermediate page: covered image + visible
     replacement text (Helvetica base14, horizontally scaled to fit).
  5. The intermediate page is rasterized again, so the replacement becomes
     pixels, exactly like the current PyMuPDF export.
  6. ReportLab builds the final page: image + invisible text layer
     (render mode 3) carrying the edited line text.
  7. Read-back verification with pdfminer.six: edited text present,
     replaced text absent.

This is a feasibility spike, not production code: safety checks are partial
(rotation, encryption, annotations, large images) and several production
guards of persona_pdf (texttrace cross-check, drawings whitelist, decorative
image removal) still need a permissive equivalent. See README.md.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from io import BytesIO

import pypdfium2 as pdfium
from pdfminer.high_level import extract_pages, extract_text
from pdfminer.layout import LTChar, LTTextLineHorizontal
from pdfminer.pdfdocument import PDFDocument, PDFPasswordIncorrect
from pdfminer.pdfparser import PDFParser
from PIL import Image, ImageDraw
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas

DPI = 200
SCALE = DPI / 72
MIN_TYPE_SIZE = 6


class SpikeError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Replacement:
    start: int
    end: int
    text: str


@dataclass(frozen=True, slots=True)
class Glyph:
    text: str
    # PDF points, bottom-left origin: (x0, y0, x1, y1)
    bounds: tuple[float, float, float, float]
    origin: tuple[float, float]  # baseline origin, bottom-left origin
    size: float
    color: tuple[float, float, float]


@dataclass(frozen=True, slots=True)
class Line:
    start: int
    glyphs: tuple[Glyph, ...]

    @property
    def end(self) -> int:
        return self.start + len(self.glyphs)

    @property
    def text(self) -> str:
        return "".join(g.text for g in self.glyphs)


def _color(ncolor: object) -> tuple[float, float, float]:
    if isinstance(ncolor, (int, float)):
        value = float(ncolor)
        return (value, value, value)
    if isinstance(ncolor, tuple) and len(ncolor) == 3:
        return tuple(float(v) for v in ncolor)  # type: ignore[return-value]
    if isinstance(ncolor, tuple) and len(ncolor) == 4:  # CMYK, naive conversion
        c, m, y, k = (float(v) for v in ncolor)
        return (1 - min(1, c + k), 1 - min(1, m + k), 1 - min(1, y + k))
    return (0.0, 0.0, 0.0)


def _lines(page_layout: object) -> list[Line]:
    found: list[tuple[float, float, tuple[Glyph, ...]]] = []

    def walk(obj: object) -> None:
        if isinstance(obj, LTTextLineHorizontal):
            glyphs = tuple(
                Glyph(
                    text=char.get_text(),
                    bounds=(char.x0, char.y0, char.x1, char.y1),
                    origin=(char.matrix[4], char.matrix[5]),
                    size=char.size,
                    color=_color(char.graphicstate.ncolor),
                )
                for char in obj
                if isinstance(char, LTChar)
            )
            if glyphs:
                found.append((-obj.y1, obj.x0, glyphs))
        elif hasattr(obj, "__iter__"):
            for child in obj:  # type: ignore[union-attr]
                walk(child)

    walk(page_layout)
    found.sort(key=lambda item: (item[0], item[1]))
    lines = []
    offset = 0
    for _, _, glyphs in found:
        lines.append(Line(offset, glyphs))
        offset += len(glyphs) + 1
    return lines


def _check_document(data: bytes) -> None:
    parser = PDFParser(BytesIO(data))
    try:
        document = PDFDocument(parser)
    except PDFPasswordIncorrect as exc:
        raise SpikeError("Encrypted PDF is outside the supported export.") from exc
    if document.encryption:
        raise SpikeError("Encrypted PDF is outside the supported export.")


def _check_page(page: pdfium.PdfPage, width: float, height: float, allow_raster_page: bool = False) -> None:
    if page.get_rotation():
        raise SpikeError("Rotated pages are outside the supported export.")
    # Link annotations are dropped by the raster rebuild, like production;
    # every other annotation subtype needs manual review.
    for annot_index in range(pdfium.raw.FPDFPage_GetAnnotCount(page.raw)):
        annot = pdfium.raw.FPDFPage_GetAnnot(page.raw, annot_index)
        subtype = pdfium.raw.FPDFAnnot_GetSubtype(annot)
        pdfium.raw.FPDFPage_CloseAnnot(annot)
        if subtype != pdfium.raw.FPDF_ANNOT_LINK:
            raise SpikeError("Pages with annotations require manual review.")
    for obj in page.get_objects():
        if obj.type == pdfium.raw.FPDF_PAGEOBJ_IMAGE:
            left, bottom, right, top = obj.get_bounds()
            area = abs(right - left) * abs(top - bottom)
            if area > width * height * 0.10 and not allow_raster_page:
                raise SpikeError("Scans or large images require manual review.")


def _group(lines: list[Line], edits: Sequence[Replacement]) -> dict[int, list[Replacement]]:
    """Same grouping contract as persona_pdf._group_replacements (simplified)."""
    groups: dict[int, list[Replacement]] = {}
    cursor = 0
    for edit in sorted(edits, key=lambda e: e.start):
        if edit.start < cursor or edit.end <= edit.start:
            raise SpikeError("Invalid or overlapping replacements.")
        containing = [line for line in lines if line.start < edit.end and edit.start < line.end]
        if not containing or containing[0].start > edit.start or containing[-1].end < edit.end:
            raise SpikeError("A replacement has no matching text position.")
        for line in containing:
            fragment = Replacement(
                max(edit.start, line.start),
                min(edit.end, line.end),
                edit.text if line is containing[0] else "",
            )
            groups.setdefault(line.start, []).append(fragment)
        cursor = edit.end
    return groups


def _edited_line(line: Line, edits: Sequence[Replacement]) -> str:
    pieces, cursor = [], 0
    for edit in edits:
        pieces.extend((line.text[cursor : edit.start - line.start], edit.text))
        cursor = edit.end - line.start
    pieces.append(line.text[cursor:])
    return "".join(pieces)


def _background(image: Image.Image, box_px: tuple[int, int, int, int]) -> tuple[int, int, int]:
    x0, y0, x1, y1 = box_px
    border: list[tuple[int, int, int]] = []
    for x in range(max(0, x0 - 2), min(image.width, x1 + 2)):
        for y in (max(0, y0 - 2), min(image.height - 1, y1 + 1)):
            border.append(image.getpixel((x, y)))  # type: ignore[arg-type]
    for y in range(max(0, y0), min(image.height, y1)):
        for x in (max(0, x0 - 2), min(image.width - 1, x1 + 1)):
            border.append(image.getpixel((x, y)))  # type: ignore[arg-type]
    if not border:
        return (255, 255, 255)
    return Counter(border).most_common(1)[0][0]


def _cover(image: Image.Image, glyphs: Sequence[Glyph], page_height: float) -> None:
    draw = ImageDraw.Draw(image)
    for glyph in glyphs:
        if glyph.text.isspace():
            continue
        x0, y0, x1, y1 = glyph.bounds
        # Pad a little: glyph bbox from pdfminer is the em box, ink can exceed it.
        pad_x, pad_y = (x1 - x0) * 0.15 + 0.5, (y1 - y0) * 0.15 + 0.5
        box = (
            math.floor((x0 - pad_x) * SCALE),
            math.floor((page_height - y1 - pad_y) * SCALE),
            math.ceil((x1 + pad_x) * SCALE),
            math.ceil((page_height - y0 + pad_y) * SCALE),
        )
        draw.rectangle(box, fill=_background(image, box))


def _draw_visible(c: canvas.Canvas, line: Line, edit: Replacement) -> None:
    if not edit.text:
        return
    glyphs = line.glyphs[edit.start - line.start : edit.end - line.start]
    first = glyphs[0]
    width = max(g.bounds[2] for g in glyphs) - first.origin[0]
    natural = stringWidth(edit.text, "Helvetica", first.size)
    scale = min(1.0, width / natural) if natural else 1.0
    if first.size * scale < min(MIN_TYPE_SIZE, first.size) and scale < 1.0:
        # Match production behaviour: shrink font instead of only squashing.
        size = first.size * scale
        if size < min(MIN_TYPE_SIZE, first.size):
            raise SpikeError("A replacement does not fit at a readable size.")
        scale = 1.0
    else:
        size = first.size
    text = c.beginText()
    text.setFont("Helvetica", size)
    text.setFillColorRGB(*first.color)
    text.setHorizScale(scale * 100)
    text.setTextOrigin(first.origin[0], first.origin[1])
    text.textOut(edit.text)
    c.drawText(text)


def _draw_invisible(c: canvas.Canvas, line: Line, text_value: str) -> None:
    if not text_value.strip():
        return
    first = line.glyphs[0]
    width = max(g.bounds[2] for g in line.glyphs) - first.origin[0]
    natural = stringWidth(text_value, "Helvetica", first.size)
    text = c.beginText()
    text.setFont("Helvetica", first.size)
    text.setTextRenderMode(3)
    if natural:
        text.setHorizScale(width / natural * 100)
    text.setTextOrigin(first.origin[0], first.origin[1])
    text.textOut(text_value)
    c.drawText(text)


def _render_page_image(pdf: pdfium.PdfDocument, index: int) -> Image.Image:
    return pdf[index].render(scale=SCALE).to_pil().convert("RGB")


def _build_pdf(pages: list[tuple[float, float, Image.Image, list[tuple[Line, str]], list[tuple[Line, Replacement]]]]) -> bytes:
    buffer = BytesIO()
    c = canvas.Canvas(buffer)
    c.setTitle("")
    c.setAuthor("")
    for width, height, image, invisible, visible in pages:
        c.setPageSize((width, height))
        c.drawImage(ImageReader(image), 0, 0, width=width, height=height)
        for line, edit in visible:
            _draw_visible(c, line, edit)
        for line, text_value in invisible:
            _draw_invisible(c, line, text_value)
        c.showPage()
    c.save()
    return buffer.getvalue()


class RasterPdfSource:
    """Drop-in spike equivalent of persona_pdf.PdfSource (mask) and restore."""

    def __init__(self, data: bytes, allow_raster_pages: bool = False) -> None:
        trimmed = data.rstrip(b"\x00\t\n\x0c\r ")
        self._data = trimmed if trimmed.endswith(b"%%EOF") else data
        _check_document(self._data)
        layouts = list(extract_pages(BytesIO(self._data)))
        pdf = pdfium.PdfDocument(self._data)
        if len(pdf) != len(layouts) or not layouts:
            raise SpikeError("Could not inspect the PDF.")
        self._pages: list[tuple[float, float, list[Line]]] = []
        for index, layout in enumerate(layouts):
            width, height = pdf[index].get_size()
            _check_page(pdf[index], width, height, allow_raster_pages)
            lines = _lines(layout)
            if not "".join(line.text for line in lines).strip():
                raise SpikeError(f"Page {index + 1}: no extractable text.")
            self._pages.append((width, height, lines))
        self.pages = tuple("\n".join(line.text for line in lines) for _, _, lines in self._pages)

    def render(self, replacements: Mapping[int, Sequence[Replacement]]) -> bytes:
        if set(replacements).difference(range(len(self.pages))):
            raise SpikeError("A replacement refers to an unknown page.")
        pdf = pdfium.PdfDocument(self._data)
        intermediate_pages = []
        expected: list[str] = []
        edited_lines: list[list[tuple[Line, str]]] = []
        for index, (width, height, lines) in enumerate(self._pages):
            groups = _group(lines, replacements.get(index, ()))
            image = _render_page_image(pdf, index)
            visible: list[tuple[Line, Replacement]] = []
            for line in lines:
                for edit in groups.get(line.start, []):
                    _cover(image, line.glyphs[edit.start - line.start : edit.end - line.start], height)
                    if edit.text:
                        visible.append((line, edit))
            intermediate_pages.append((width, height, image, [], visible))
            edited = [(line, _edited_line(line, groups.get(line.start, ()))) for line in lines]
            edited_lines.append(edited)
            expected.append("".join("".join(text.split()) for _, text in edited))
        # Rasterize the intermediate so visible replacements become pixels.
        intermediate = _build_pdf(intermediate_pages)
        intermediate_pdf = pdfium.PdfDocument(intermediate)
        final_pages = []
        for index, (width, height, _) in enumerate(self._pages):
            image = _render_page_image(intermediate_pdf, index)
            final_pages.append((width, height, image, edited_lines[index], []))
        data = _build_pdf(final_pages)
        extracted = extract_text(BytesIO(data))
        compact = "".join(extracted.split())
        for page_expected in expected:
            if page_expected not in compact:
                raise SpikeError("Read-back verification failed for the raster export.")
        return data
