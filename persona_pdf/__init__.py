"""Local PDF rewriting with no dependency on Persona or its vault.

The export is raster-first and uses only permissively licensed components:

* pdfminer.six reads every glyph with its position, size and colour;
* PDFium (pypdfium2) cross-checks the page content and renders the pixels;
* Pillow removes the selected glyphs from the pixels and composes the replacements;
* ReportLab writes a new PDF from the page image and an invisible, searchable text layer.

Nothing of the source PDF other than its rendered pixels reaches the result: streams, fonts,
metadata, links, attachments and interactive data have no route into the new file.
"""

from __future__ import annotations

import ctypes
import math
import threading
import unicodedata
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from io import BytesIO

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
from pdfminer.converter import PDFPageAggregator
from pdfminer.layout import (
    LAParams,
    LTAnno,
    LTChar,
    LTContainer,
    LTItem,
    LTTextLineHorizontal,
    LTTextLineVertical,
)
from pdfminer.pdfdocument import PDFDocument, PDFXRefFallback
from pdfminer.pdfinterp import PDFPageInterpreter, PDFResourceManager
from pdfminer.pdfpage import PDFPage
from pdfminer.pdfparser import PDFParser
from pdfminer.pdftypes import PDFStream, resolve1
from pdfminer.psparser import PSLiteral
from PIL import Image, ImageChops, ImageDraw
from reportlab import rl_config
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas

_DPI = 200
_SCALE = _DPI / 72
_MAX_PIXELS = 160_000_000
_MAX_DECORATIVE_IMAGE_AREA = 0.10
_MIN_TYPE_SIZE = 6
_ORIGIN_TOLERANCE = 0.1
_FONT = "Helvetica"
_LAPARAMS = LAParams(all_texts=True)

# PDFium is not thread-safe: every call into it, from any document, goes through this lock.
_PDFIUM_LOCK = threading.RLock()
_REPORTLAB_LOCK = threading.Lock()


class PdfExportError(ValueError):
    """The input or a replacement could not be exported and verified."""


@dataclass(frozen=True, slots=True)
class Replacement:
    start: int
    end: int
    text: str


# Coordinates below are PDF points in "view" space: origin at the top-left corner of the
# visible page (crop box), y growing downwards, the same orientation as the rendered image.


@dataclass(frozen=True, slots=True)
class _Glyph:
    text: str
    bounds: tuple[float, float, float, float]
    origin: tuple[float, float]
    size: float
    color: tuple[float, float, float]


@dataclass(frozen=True, slots=True)
class _Line:
    start: int
    glyphs: tuple[_Glyph, ...]

    @property
    def end(self) -> int:
        return self.start + len(self.glyphs)

    @property
    def text(self) -> str:
        return "".join(glyph.text for glyph in self.glyphs)


@dataclass(frozen=True, slots=True)
class _PageLayout:
    width: float
    height: float
    crop: tuple[float, float, float, float]
    lines: list[_Line]
    images: tuple[tuple[float, float, float, float], ...]


@dataclass(frozen=True, slots=True)
class _TextRun:
    """A run of text to draw on a page, visible or as part of the invisible search layer."""

    x: float
    y: float
    text: str
    size: float
    scale: float = 1.0
    color: tuple[float, float, float] = (0.0, 0.0, 0.0)


@contextmanager
def _pdfium() -> Iterator[None]:
    with _PDFIUM_LOCK:
        yield


# --------------------------------------------------------------------------- document reading


def _trim(data: bytes) -> bytes:
    # Some producers pad the PDF with NUL bytes beyond the final end-of-file marker.
    trimmed = data.rstrip(b"\x00\t\n\x0c\r ")
    return trimmed if trimmed.endswith(b"%%EOF") else data


def _open_document(data: bytes, message: str) -> PDFDocument:
    """Parse with pdfminer and reject damaged or encrypted files."""
    try:
        document = PDFDocument(PDFParser(BytesIO(data)))
    except Exception as exc:  # pdfminer raises several unrelated parser and password exceptions
        raise PdfExportError(message) from exc
    if document.encryption is not None or any(isinstance(xref, PDFXRefFallback) for xref in document.xrefs):
        raise PdfExportError(message)
    return document


def _name(value: object) -> str | None:
    value = resolve1(value)
    return value.name if isinstance(value, PSLiteral) else None


def _catalog_flags(document: PDFDocument) -> tuple[bool, bool, bool]:
    """Whether the document has form fields, signatures, optional content layers."""
    catalog = document.catalog
    form = resolve1(catalog.get("AcroForm"))
    fields = signed = False
    if isinstance(form, dict):
        fields = bool(resolve1(form.get("Fields"))) or "XFA" in form
        flags = resolve1(form.get("SigFlags", 0))
        signed = isinstance(flags, int) and flags > 0
    return fields, signed, "OCProperties" in catalog


def _layouts(document: PDFDocument) -> Iterator[tuple[PDFPage, object]]:
    manager = PDFResourceManager()
    device = PDFPageAggregator(manager, laparams=_LAPARAMS)
    interpreter = PDFPageInterpreter(manager, device)
    for page in PDFPage.create_pages(document):
        interpreter.process_page(page)
        yield page, device.get_result()


def _color(char: LTChar) -> tuple[float, float, float]:
    state = char.graphicstate
    value, space = state.ncolor, getattr(getattr(state, "ncs", None), "name", None)
    try:
        if space == "DeviceGray" and isinstance(value, (int, float)):
            gray = float(value)
            return (gray, gray, gray)
        if space == "DeviceRGB" and isinstance(value, tuple) and len(value) == 3:
            return tuple(min(1.0, max(0.0, float(v))) for v in value)  # type: ignore[return-value]
        if space == "DeviceCMYK" and isinstance(value, tuple) and len(value) == 4:
            c, m, y, k = (float(v) for v in value)
            return (1 - min(1.0, c + k), 1 - min(1.0, m + k), 1 - min(1.0, y + k))
    except (TypeError, ValueError):
        pass
    # Spot, ICC or pattern colours: a replacement in black is always readable.
    return (0.0, 0.0, 0.0)


def _text_lines(item: LTItem) -> Iterator[LTTextLineHorizontal]:
    for child in item:  # type: ignore[attr-defined]
        if isinstance(child, LTTextLineVertical):
            raise PdfExportError("Rotated or vertical text is outside the supported PDF export.")
        if isinstance(child, LTTextLineHorizontal):
            yield child
        elif isinstance(child, LTChar):
            raise PdfExportError("The page contains characters without a reliable position.")
        elif isinstance(child, LTContainer):
            yield from _text_lines(child)


def _lines(layout: object, crop: tuple[float, float, float, float], *, split_ligatures: bool = False) -> list[_Line]:
    left, top = crop[0], crop[3]
    lines = []
    offset = 0
    for text_line in _text_lines(layout):  # type: ignore[arg-type]
        items = list(text_line)
        glyphs: list[_Glyph] = []
        for index, item in enumerate(items):
            if isinstance(item, LTChar):
                a, b, c, d, e, f = item.matrix
                if abs(b) > 1e-3 or abs(c) > 1e-3 or a <= 0 or d <= 0:
                    raise PdfExportError("Rotated or vertical text is outside the supported PDF export.")
                glyph = _Glyph(
                    item.get_text(),
                    (item.x0 - left, top - item.y1, item.x1 - left, top - item.y0),
                    (e - left, top - f),
                    item.size,
                    _color(item),
                )
                if split_ligatures and len(glyph.text) > 1:
                    glyphs.extend(_split(glyph))
                else:
                    glyphs.append(glyph)
            elif isinstance(item, LTAnno) and item.get_text() == " " and glyphs:
                # pdfminer reports word gaps without a character as virtual spaces.
                previous = glyphs[-1]
                following = next((other for other in items[index + 1 :] if isinstance(other, LTChar)), None)
                x0 = previous.bounds[2]
                x1 = max(x0, following.x0 - left) if following is not None else x0
                glyphs.append(_Glyph(" ", (x0, previous.bounds[1], x1, previous.bounds[3]), (x0, previous.origin[1]), previous.size, previous.color))
        while glyphs and glyphs[-1].text.isspace():
            glyphs.pop()
        if glyphs:
            lines.append(_Line(offset, tuple(glyphs)))
            offset += len(glyphs) + 1
    return lines


def _split(glyph: _Glyph) -> list[_Glyph]:
    """Spread a ligature such as "fi" over one glyph per character, so offsets stay per character."""
    x0, y0, x1, y1 = glyph.bounds
    step = (x1 - x0) / len(glyph.text)
    return [
        _Glyph(char, (x0 + step * i, y0, x0 + step * (i + 1), y1), (glyph.origin[0] + step * i, glyph.origin[1]), glyph.size, glyph.color)
        for i, char in enumerate(glyph.text)
    ]


def _glyph_key(glyph: _Glyph) -> tuple[str, float, float]:
    x, y = glyph.origin
    return glyph.text, round(x, 2), round(y, 2)


def _view_rect(bounds: Sequence[float], crop: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
    left, bottom, right, top = bounds
    return (left - crop[0], crop[3] - top, right - crop[0], crop[3] - bottom)


def _intersects(a: Sequence[float], b: Sequence[float]) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _area(rect: Sequence[float]) -> float:
    return max(0.0, rect[2] - rect[0]) * max(0.0, rect[3] - rect[1])


def _clip(rect: Sequence[float], width: float, height: float) -> tuple[float, float, float, float]:
    return (max(0.0, rect[0]), max(0.0, rect[1]), min(width, rect[2]), min(height, rect[3]))


# --------------------------------------------------------------------------- PDFium checks


@dataclass(frozen=True, slots=True)
class _PdfiumChar:
    text: str
    origin: tuple[float, float]
    render_mode: int


def _pdfium_chars(page: pdfium.PdfPage, crop: tuple[float, float, float, float]) -> list[_PdfiumChar]:
    """Characters PDFium finds on the page, independently of pdfminer."""
    chars = []
    textpage = page.get_textpage()
    try:
        for index in range(textpage.count_chars()):
            if pdfium_c.FPDFText_IsGenerated(textpage.raw, index) != 0:
                continue
            if pdfium_c.FPDFText_HasUnicodeMapError(textpage.raw, index) == 1:
                raise PdfExportError("The page contains characters without a reliable position.")
            text = chr(pdfium_c.FPDFText_GetUnicode(textpage.raw, index))
            if text.isspace() or text == "\0":
                continue
            x, y = ctypes.c_double(), ctypes.c_double()
            if not pdfium_c.FPDFText_GetCharOrigin(textpage.raw, index, ctypes.byref(x), ctypes.byref(y)):
                raise PdfExportError("The page contains characters without a reliable position.")
            textobj = pdfium_c.FPDFText_GetTextObject(textpage.raw, index)
            mode = pdfium_c.FPDFTextObj_GetTextRenderMode(textobj) if textobj else -1
            chars.append(_PdfiumChar(text, (x.value - crop[0], crop[3] - y.value), mode))
    finally:
        textpage.close()
    return chars


def _match_chars(lines: Sequence[_Line], chars: Sequence[_PdfiumChar]) -> dict[tuple[str, float, float], _PdfiumChar]:
    """Pair every pdfminer glyph with exactly one PDFium character at the same origin."""
    pending: dict[str, list[_PdfiumChar]] = {}
    for char in chars:
        pending.setdefault(char.text, []).append(char)
    matched = {}
    for line in lines:
        for glyph in line.glyphs:
            if glyph.text.isspace():
                continue
            candidates = pending.get(glyph.text, [])
            best = min(
                range(len(candidates)),
                key=lambda i: abs(candidates[i].origin[0] - glyph.origin[0]) + abs(candidates[i].origin[1] - glyph.origin[1]),
                default=None,
            )
            if best is None:
                raise PdfExportError("The page contains characters without a reliable position.")
            char = candidates[best]
            if abs(char.origin[0] - glyph.origin[0]) > _ORIGIN_TOLERANCE or abs(char.origin[1] - glyph.origin[1]) > _ORIGIN_TOLERANCE:
                raise PdfExportError("The page contains characters without a reliable position.")
            matched[_glyph_key(glyph)] = candidates.pop(best)
    if any(pending.values()):
        raise PdfExportError("The page contains characters without a reliable position.")
    return matched


def _annotation_subtypes(page: pdfium.PdfPage) -> list[int]:
    subtypes = []
    for index in range(pdfium_c.FPDFPage_GetAnnotCount(page.raw)):
        annot = pdfium_c.FPDFPage_GetAnnot(page.raw, index)
        try:
            subtypes.append(pdfium_c.FPDFAnnot_GetSubtype(annot))
        finally:
            pdfium_c.FPDFPage_CloseAnnot(annot)
    return subtypes


def _fill_alpha(obj: pdfium.PdfObject) -> int | None:
    r, g, b, a = (ctypes.c_uint() for _ in range(4))
    if not pdfium_c.FPDFPageObj_GetFillColor(obj.raw, *(ctypes.byref(v) for v in (r, g, b, a))):
        return None
    return a.value


def _simple_path(obj: pdfium.PdfObject) -> bool:
    """Straight stroked lines, or axis-aligned rectangles: table rules, boxes and cell shading."""
    fill, stroke = ctypes.c_int(), ctypes.c_int()
    if not pdfium_c.FPDFPath_GetDrawMode(obj.raw, ctypes.byref(fill), ctypes.byref(stroke)):
        return False
    segments = []
    for index in range(pdfium_c.FPDFPath_CountSegments(obj.raw)):
        segment = pdfium_c.FPDFPath_GetPathSegment(obj.raw, index)
        kind = pdfium_c.FPDFPathSegment_GetType(segment)
        if kind not in (pdfium_c.FPDF_SEGMENT_MOVETO, pdfium_c.FPDF_SEGMENT_LINETO):
            return False
        x, y = ctypes.c_float(), ctypes.c_float()
        if not pdfium_c.FPDFPathSegment_GetPoint(segment, ctypes.byref(x), ctypes.byref(y)):
            return False
        segments.append((kind, x.value, y.value, bool(pdfium_c.FPDFPathSegment_GetClose(segment))))
    if fill.value == pdfium_c.FPDF_FILLMODE_NONE:
        return True
    matrix = obj.get_matrix()
    if abs(matrix.b) > 1e-6 or abs(matrix.c) > 1e-6:
        return False
    subpaths: list[list[tuple[int, float, float, bool]]] = []
    for segment in segments:
        if segment[0] == pdfium_c.FPDF_SEGMENT_MOVETO or not subpaths:
            subpaths.append([])
        subpaths[-1].append(segment)
    return all(_is_rectangle(subpath) for subpath in subpaths)


def _is_rectangle(subpath: Sequence[tuple[int, float, float, bool]]) -> bool:
    points = [(x, y) for _, x, y, _ in subpath]
    if len(points) == 5 and math.isclose(points[0][0], points[4][0], abs_tol=1e-3) and math.isclose(points[0][1], points[4][1], abs_tol=1e-3):
        points = points[:4]
    elif not (len(points) == 4 and subpath[-1][3]):
        return False
    for (x0, y0), (x1, y1) in zip(points, points[1:] + points[:1], strict=True):
        if not (math.isclose(x0, x1, abs_tol=1e-3) or math.isclose(y0, y1, abs_tol=1e-3)):
            return False
    return True


def _resource_dict(page: PDFPage, key: str) -> dict:
    value = resolve1((page.resources or {}).get(key))
    return value if isinstance(value, dict) else {}


def _check_resources(page: PDFPage) -> None:
    for value in _resource_dict(page, "XObject").values():
        xobject = resolve1(value)
        if isinstance(xobject, PDFStream) and _name(xobject.attrs.get("Subtype")) != "Image":
            raise PdfExportError("Pages with nested graphics require manual review.")
    if _resource_dict(page, "Pattern") or _resource_dict(page, "Shading"):
        raise PdfExportError("Pages with shaded or patterned artwork require manual review.")


def _check_page(
    page: pdfium.PdfPage, layout: _PageLayout, chars: Sequence[_PdfiumChar]
) -> tuple[tuple[float, float, float, float], ...]:
    """Reject page content whose pixels could carry text that the extracted text does not show."""
    if page.get_rotation():
        raise PdfExportError("Rotated pages are outside the supported PDF export.")
    if any(subtype != pdfium_c.FPDF_ANNOT_LINK for subtype in _annotation_subtypes(page)):
        raise PdfExportError("Pages with annotations require manual review.")
    images = []
    for obj in page.get_objects(max_depth=0):
        if obj.type == pdfium_c.FPDF_PAGEOBJ_TEXT:
            mode = pdfium_c.FPDFTextObj_GetTextRenderMode(obj.raw)
            if mode != pdfium_c.FPDF_TEXTRENDERMODE_FILL or _fill_alpha(obj) != 255:
                raise PdfExportError("Pages with invisible or unusual text require manual review.")
        elif obj.type == pdfium_c.FPDF_PAGEOBJ_PATH:
            if not _simple_path(obj):
                raise PdfExportError("Pages with artwork beyond simple rules and boxes require manual review.")
        elif obj.type == pdfium_c.FPDF_PAGEOBJ_IMAGE:
            images.append(_clip(_view_rect(obj.get_bounds(), layout.crop), layout.width, layout.height))
        elif obj.type == pdfium_c.FPDF_PAGEOBJ_SHADING:
            raise PdfExportError("Pages with shaded artwork require manual review.")
        else:
            raise PdfExportError("Pages with nested graphics require manual review.")
    _match_chars(layout.lines, chars)
    glyphs = [glyph for line in layout.lines for glyph in line.glyphs if not glyph.text.isspace()]
    if any(not (0 <= glyph.origin[0] <= layout.width and 0 <= glyph.origin[1] <= layout.height) for glyph in glyphs):
        raise PdfExportError("The page contains text outside the visible page.")
    if images and (
        sum(_area(bounds) for bounds in images) > layout.width * layout.height * _MAX_DECORATIVE_IMAGE_AREA
        or any(_intersects(bounds, glyph.bounds) for bounds in images for glyph in glyphs)
    ):
        raise PdfExportError("Scans, large images, or images overlapping text require manual review.")
    return tuple(images)


# --------------------------------------------------------------------------- raster editing


def _render(page: pdfium.PdfPage, *, transparent: bool = False, annotations: bool = False) -> Image.Image:
    bitmap = page.render(
        scale=_SCALE,
        may_draw_forms=False,
        draw_annots=annotations,
        fill_color=(0, 0, 0, 0) if transparent else (255, 255, 255, 255),
        rev_byteorder=True,
    )
    try:
        return bitmap.to_pil().convert("RGBA" if transparent else "RGB")
    finally:
        bitmap.close()


def _remove_objects(page: pdfium.PdfPage, kind: int) -> None:
    for obj in list(page.get_objects(filter=[kind], max_depth=0)):
        page.remove_obj(obj)
        obj.close()
    page.gen_content()
    if any(True for _ in page.get_objects(filter=[kind], max_depth=0)):
        raise PdfExportError("The page still contains source objects after removal.")


def _pixels(rect: Sequence[float], image: Image.Image, width: float, height: float) -> tuple[int, int, int, int]:
    sx, sy = image.width / width, image.height / height
    return (
        max(0, math.floor(rect[0] * sx)),
        max(0, math.floor(rect[1] * sy)),
        min(image.width, math.ceil(rect[2] * sx)),
        min(image.height, math.ceil(rect[3] * sy)),
    )


def _cover(
    image: Image.Image, background: Image.Image, removed: Sequence[_Glyph], kept: Sequence[_Glyph], width: float, height: float,
) -> None:
    """Replace the pixels of the removed glyphs with the page rendered without text.

    The background still has every rule, box, shading and image of the page, so only glyph ink
    goes away. A small margin catches ink beyond the glyph box, but never reaches kept glyphs.
    """
    mask = Image.new("L", image.size, 0)
    draw = ImageDraw.Draw(mask)
    for glyph in removed:
        x0, y0, x1, y1 = glyph.bounds
        pad_x, pad_y = glyph.size * 0.1, glyph.size * 0.2
        draw.rectangle(_pixels((x0 - pad_x, y0 - pad_y, x1 + pad_x, y1 + pad_y), image, width, height), fill=255)
    for glyph in kept:
        draw.rectangle(_pixels(glyph.bounds, image, width, height), fill=0)
    for glyph in removed:
        draw.rectangle(_pixels(glyph.bounds, image, width, height), fill=255)
    image.paste(background, mask=mask)


def _nfc(text: str) -> str:
    # Text drawn by Persona uses composed characters: "e" plus a combining accent becomes "é".
    return unicodedata.normalize("NFC", text)


def _encodable(text: str) -> bool:
    """Whether the standard PDF font used for drawn and searchable text can write this text."""
    text = _nfc(text)
    try:
        text.encode("cp1252")
    except UnicodeEncodeError:
        return False
    return all(char.isprintable() for char in text)


def _canvas(buffer: BytesIO) -> canvas.Canvas:
    pdf = canvas.Canvas(buffer, pageCompression=1, invariant=1)
    pdf.setTitle("")
    pdf.setAuthor("")
    pdf.setSubject("")
    pdf.setCreator("")
    return pdf


def _draw_runs(pdf: canvas.Canvas, height: float, runs: Sequence[_TextRun], *, invisible: bool) -> None:
    for run in runs:
        if not run.text.strip():
            continue
        text = pdf.beginText()
        text.setFont(_FONT, run.size)
        if invisible:
            text.setTextRenderMode(3)
        else:
            text.setFillColorRGB(*run.color)
        text.setHorizScale(run.scale * 100)
        text.setTextOrigin(run.x, height - run.y)
        text.textOut(_nfc(run.text))
        pdf.drawText(text)


def _overlays(pages: Sequence[tuple[float, float, Sequence[_TextRun]]]) -> list[Image.Image | None]:
    """Render the visible replacement text of each page over a transparent background."""
    if not any(runs for _, _, runs in pages):
        return [None] * len(pages)
    buffer = BytesIO()
    with _REPORTLAB_LOCK:
        pdf = _canvas(buffer)
        for width, height, runs in pages:
            pdf.setPageSize((width, height))
            _draw_runs(pdf, height, runs, invisible=False)
            pdf.showPage()
        pdf.save()
    document = pdfium.PdfDocument(buffer.getvalue())
    try:
        return [_render(document[index], transparent=True) if runs else None for index, (_, _, runs) in enumerate(pages)]
    finally:
        document.close()


def _compose(image: Image.Image, overlay: Image.Image | None) -> Image.Image:
    if overlay is None:
        return image
    if overlay.size != image.size:
        overlay = overlay.resize(image.size)
    return Image.alpha_composite(image.convert("RGBA"), overlay).convert("RGB")


def _lossless(image: Image.Image) -> Image.Image:
    """The same pixels in one channel when the page has no colour: a third of the data to compress."""
    red, green, blue = image.split()
    if ImageChops.difference(red, green).getbbox() is None and ImageChops.difference(red, blue).getbbox() is None:
        return red
    return image


def _build(pages: Sequence[tuple[float, float, Image.Image, Sequence[_TextRun]]]) -> bytes:
    """A new PDF made only of page images and an invisible text layer."""
    buffer = BytesIO()
    with _REPORTLAB_LOCK:
        a85, rl_config.useA85 = rl_config.useA85, 0
        try:
            pdf = _canvas(buffer)
            for width, height, image, layer in pages:
                pdf.setPageSize((width, height))
                pdf.drawImage(ImageReader(_lossless(image)), 0, 0, width=width, height=height)
                _draw_runs(pdf, height, layer, invisible=True)
                pdf.showPage()
            pdf.save()
        finally:
            rl_config.useA85 = a85
    return buffer.getvalue()


def _search_run(line: _Line, text: str, right: float | None = None) -> _TextRun:
    """Invisible text for a line, scaled to the width of the line or of the space it may use."""
    first = line.glyphs[0]
    width = (right if right is not None else max(glyph.bounds[2] for glyph in line.glyphs)) - first.origin[0]
    natural = stringWidth(_nfc(text), _FONT, first.size)
    scale = width / natural if natural and width > 0 else 1.0
    if right is not None:
        scale = min(1.0, scale)
    return _TextRun(first.origin[0], first.origin[1], text, first.size, scale)


def _readback(data: bytes, expected: Mapping[int, Sequence[str]], message: str) -> None:
    """Independent extraction of the written PDF: the same characters, the same lines."""
    try:
        document = _open_document(data, message)
        pages = {index: layout for index, (_, layout) in enumerate(_layouts(document)) if index in expected}
    except PdfExportError:
        raise
    except Exception as exc:
        raise PdfExportError(message) from exc
    for index, lines in expected.items():
        layout = pages.get(index)
        if layout is None:
            raise PdfExportError(message)
        found = "".join(text_line.get_text() for text_line in _text_lines(layout))
        compact_found = _compact(_nfc(found))
        compact_lines = [_compact(_nfc(line)) for line in lines]
        if Counter(compact_found) != Counter("".join(compact_lines)) or any(line not in compact_found for line in compact_lines):
            raise PdfExportError(message)


# --------------------------------------------------------------------------- replacements


def _edited_line(line: _Line, edits: Sequence[Replacement]) -> str:
    pieces = []
    cursor = 0
    text = line.text
    for edit in edits:
        pieces.extend((text[cursor : edit.start - line.start], edit.text))
        cursor = edit.end - line.start
    pieces.append(text[cursor:])
    return "".join(pieces)


def _group_replacements(
    lines: list[_Line], edits: Sequence[Replacement], *, ascii_only: bool = False,
) -> dict[int, list[Replacement]]:
    ordered = sorted(edits, key=lambda edit: edit.start)
    groups: dict[int, list[Replacement]] = {}
    cursor = 0
    line_index = 0
    for edit in ordered:
        if edit.start < cursor or edit.end <= edit.start:
            raise PdfExportError("Invalid or overlapping PDF replacements.")
        while line_index < len(lines) and edit.start >= lines[line_index].end:
            line_index += 1
        if line_index == len(lines) or not lines[line_index].start <= edit.start < lines[line_index].end:
            raise PdfExportError("A replacement has no matching text position.")
        if edit.text and (
            not edit.text.strip()
            or not _encodable(edit.text)
            or (ascii_only and not edit.text.isascii())
        ):
            raise PdfExportError("A replacement contains unsupported characters.")
        first = lines[line_index]
        end_index = line_index
        while end_index < len(lines) and edit.end > lines[end_index].end:
            end_index += 1
        if end_index == len(lines) or edit.end <= lines[end_index].start:
            raise PdfExportError("A replacement has no matching text position.")
        last = lines[end_index]
        if first.glyphs[edit.start - first.start].text.isspace() or last.glyphs[edit.end - last.start - 1].text.isspace():
            raise PdfExportError("A replacement must start and end on visible text.")
        for line in lines[line_index : end_index + 1]:
            fragment = Replacement(max(edit.start, line.start), min(edit.end, line.end), edit.text if line is first else "")
            groups.setdefault(line.start, []).append(fragment)
        line_index = end_index
        cursor = edit.end
    return groups


def _replacement_run(line: _Line, edit: Replacement) -> _TextRun:
    glyphs = line.glyphs[edit.start - line.start : edit.end - line.start]
    first = glyphs[0]
    width = max(glyph.bounds[2] for glyph in glyphs) - first.origin[0]
    natural = stringWidth(_nfc(edit.text), _FONT, 1)
    size = min(first.size, width / natural) if natural else 0
    if size < min(_MIN_TYPE_SIZE, first.size):
        raise PdfExportError("A replacement does not fit in the original text at a readable size.")
    return _TextRun(first.origin[0], first.origin[1], edit.text, size, 1.0, first.color)


def _compact(text: str) -> str:
    return "".join(text.split())


# --------------------------------------------------------------------------- public API


class PdfSource:
    """An immutable input snapshot. Page offsets refer to the strings in pages, indexed from zero."""

    def __init__(self, data: bytes) -> None:
        self._data = _trim(data)
        try:
            self._layout = self._inspect()
        except PdfExportError:
            raise
        except Exception as exc:  # pdfminer and PDFium raise several unrelated exceptions
            raise PdfExportError("Could not inspect the PDF for export.") from exc
        self.pages = tuple("\n".join(line.text for line in page.lines) for page in self._layout)
        self.image_pages = tuple(index for index, page in enumerate(self._layout, start=1) if page.images)

    def _inspect(self) -> list[_PageLayout]:
        document = _open_document(self._data, "Export requires an intact, unlocked PDF.")
        if any(_catalog_flags(document)):
            raise PdfExportError("PDF forms, signatures and layers are outside the supported PDF export.")
        pages = []
        pixels = 0
        with _pdfium():
            pdf = pdfium.PdfDocument(self._data)
            try:
                for number, (miner_page, layout) in enumerate(_layouts(document), start=1):
                    try:
                        if number > len(pdf):
                            raise PdfExportError("The page structure is inconsistent.")
                        page = pdf[number - 1]
                        if page.get_rotation():
                            raise PdfExportError("Rotated pages are outside the supported PDF export.")
                        crop = tuple(page.get_cropbox())
                        width, height = crop[2] - crop[0], crop[3] - crop[1]
                        pixels += math.ceil(width * _SCALE) * math.ceil(height * _SCALE)
                        if pixels > _MAX_PIXELS:
                            raise PdfExportError("The PDF exceeds the PDF export size limit.")
                        _check_resources(miner_page)
                        lines = _lines(layout, crop)
                        text = "".join(line.text for line in lines)
                        if not text.strip() or "�" in text or any(len(glyph.text) != 1 for line in lines for glyph in line.glyphs):
                            raise PdfExportError("The page has no fully extractable text.")
                        draft = _PageLayout(width, height, crop, lines, ())
                        images = _check_page(page, draft, _pdfium_chars(page, crop))
                        pages.append(_PageLayout(width, height, crop, lines, images))
                    except PdfExportError as exc:
                        raise PdfExportError(f"Page {number}: {exc}") from exc
                if len(pages) != len(pdf) or not pages:
                    raise PdfExportError("Export requires an intact, unlocked PDF.")
            finally:
                pdf.close()
        return pages

    def render(self, replacements: Mapping[int, Sequence[Replacement]]) -> bytes:
        if set(replacements).difference(range(len(self.pages))):
            raise PdfExportError("A replacement refers to an unknown page.")
        try:
            return self._render(replacements)
        except PdfExportError:
            raise
        except Exception as exc:
            raise PdfExportError("Could not render and verify the PDF export.") from exc

    def _render(self, replacements: Mapping[int, Sequence[Replacement]]) -> bytes:
        images: list[Image.Image] = []
        visible: list[tuple[float, float, list[_TextRun]]] = []
        layers: list[list[_TextRun]] = []
        expected: dict[int, list[str]] = {}
        with _pdfium():
            pdf = pdfium.PdfDocument(self._data)
            try:
                for index, layout in enumerate(self._layout):
                    try:
                        groups = _group_replacements(layout.lines, replacements.get(index, ()), ascii_only=True)
                        runs = [
                            _replacement_run(line, edit)
                            for line in layout.lines for edit in groups.get(line.start, []) if edit.text
                        ]
                        page = pdf[index]
                        if layout.images:
                            _remove_objects(page, pdfium_c.FPDF_PAGEOBJ_IMAGE)
                        image = _render(page)
                        if groups:
                            removed, kept = [], []
                            for line in layout.lines:
                                edited = {
                                    position
                                    for edit in groups.get(line.start, [])
                                    for position in range(edit.start - line.start, edit.end - line.start)
                                }
                                for position, glyph in enumerate(line.glyphs):
                                    if not glyph.text.isspace():
                                        (removed if position in edited else kept).append(glyph)
                            _remove_objects(page, pdfium_c.FPDF_PAGEOBJ_TEXT)
                            _cover(image, _render(page), removed, kept, layout.width, layout.height)
                        edited_lines = [_edited_line(line, groups.get(line.start, ())) for line in layout.lines]
                        images.append(image)
                        visible.append((layout.width, layout.height, runs))
                        layers.append([_search_run(line, text) for line, text in zip(layout.lines, edited_lines, strict=True)])
                        expected[index] = edited_lines
                    except PdfExportError as exc:
                        raise PdfExportError(f"Page {index + 1}: {exc}") from exc
            finally:
                pdf.close()
            overlays = _overlays(visible)
        pages = [
            (layout.width, layout.height, _compose(image, overlay), layer)
            for layout, image, overlay, layer in zip(self._layout, images, overlays, layers, strict=True)
        ]
        data = _build(pages)
        _readback(data, expected, "The search text in the exported PDF did not pass read-back verification.")
        return data
