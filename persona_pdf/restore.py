"""Replace placeholders in the loaded PDF, including raster exports made by Persona.

Pages without placeholders are copied unchanged into the result, with their vector graphics.
Each page with placeholders is rendered, edited in its pixels and rebuilt as an image with an
invisible, searchable text layer, the same way as the export.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from io import BytesIO

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
from PIL import Image, ImageDraw
from reportlab.pdfbase.pdfmetrics import stringWidth

from persona_pdf import (
    _FONT,
    PdfExportError,
    Replacement,
    _build,
    _catalog_flags,
    _compose,
    _cover,
    _edited_line,
    _Glyph,
    _glyph_key,
    _group_replacements,
    _layouts,
    _Line,
    _lines,
    _match_chars,
    _nfc,
    _open_document,
    _overlays,
    _pdfium,
    _pdfium_chars,
    _pixels,
    _readback,
    _remove_objects,
    _render,
    _search_run,
    _TextRun,
    _view_rect,
)

_Rect = tuple[float, float, float, float]


@dataclass(frozen=True, slots=True)
class _RestorePage:
    width: float
    height: float
    crop: _Rect
    lines: list[_Line]


@dataclass(frozen=True, slots=True)
class _Placement:
    first: _Glyph
    text: str
    scale: float


def _bounds(line: _Line) -> _Rect:
    return (
        min(glyph.bounds[0] for glyph in line.glyphs),
        min(glyph.bounds[1] for glyph in line.glyphs),
        max(glyph.bounds[2] for glyph in line.glyphs),
        max(glyph.bounds[3] for glyph in line.glyphs),
    )


def _full_page_image(page: pdfium.PdfPage, layout: _RestorePage) -> bool:
    images = list(page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_IMAGE], max_depth=0))
    if len(images) != 1:
        return False
    bounds = _view_rect(images[0].get_bounds(), layout.crop)
    return all(abs(a - b) < 0.5 for a, b in zip(bounds, (0, 0, layout.width, layout.height), strict=True))


def _background(image: Image.Image, box: tuple[int, int, int, int]) -> tuple[int, int, int]:
    # Persona exports use a lossless page image. Sample the affected row before erasing its pixels.
    region = image.crop(box)
    pixels = getattr(region, "get_flattened_data", region.getdata)()
    colors = Counter(pixels).most_common(1)
    if not colors or colors[0][1] * 2 < region.width * region.height:
        raise PdfExportError("Cannot safely restore a row on this image background.")
    return colors[0][0]


def _right_boundary(layout: _RestorePage, line: _Line, box: _Rect, other_boxes: Sequence[_Rect]) -> float:
    # Use free space up to the next column on the same row. The original box is always available.
    row_y = line.glyphs[0].origin[1]
    edge = max(box[2], layout.width - 4)
    stops = (max(box[2], other[0] - 2) for other in other_boxes if other[0] >= box[2] - 0.5 and other[1] < row_y < other[3])
    return min(stops, default=edge)


def _placement(first: _Glyph, text: str, right: float) -> _Placement:
    length = stringWidth(_nfc(text), _FONT, first.size)
    if length <= 0:
        raise PdfExportError("A restored value has no printable width.")
    return _Placement(first, text, min(1.0, (right - first.origin[0]) / length))


def _run(placement: _Placement) -> _TextRun:
    if placement.scale < 0.5:
        raise PdfExportError("A restored line does not fit at a readable width.")
    first = placement.first
    return _TextRun(first.origin[0], first.origin[1], placement.text, first.size, placement.scale, first.color)


def _image_rows(page: pdfium.PdfPage, layout: _RestorePage, affected: Sequence[tuple[_Line, _Rect]]) -> set[int]:
    matched = _match_chars(layout.lines, _pdfium_chars(page, layout.crop))
    hidden = {key for key, char in matched.items() if char.render_mode == pdfium_c.FPDF_TEXTRENDERMODE_INVISIBLE}
    image_rows = set()
    for line, _ in affected:
        glyphs = {_glyph_key(glyph) for glyph in line.glyphs if not glyph.text.isspace()}
        if glyphs & hidden:
            if not glyphs.issubset(hidden):
                raise PdfExportError("A placeholder row mixes visible text and an invisible text layer.")
            image_rows.add(line.start)
    if image_rows and not _full_page_image(page, layout):
        raise PdfExportError("Cannot safely locate placeholders in this PDF's invisible text layer.")
    return image_rows


def _restore_page(
    page: pdfium.PdfPage, layout: _RestorePage, edits: Sequence[Replacement],
) -> tuple[Image.Image, list[_TextRun], list[_TextRun], list[str]]:
    if page.get_rotation():
        raise PdfExportError("Cannot restore text on a rotated page.")
    lines = layout.lines
    groups = _group_replacements(lines, edits)
    rows = {line.start: _edited_line(line, groups[line.start]) for line in lines if line.start in groups}
    boxes = [_bounds(line) for line in lines]
    affected = [(line, box) for line, box in zip(lines, boxes, strict=True) if line.start in rows]
    if any(box[2] <= box[0] or box[3] <= box[1] or box[0] < 0 or box[1] < 0 or box[2] > layout.width or box[3] > layout.height for _, box in affected):
        raise PdfExportError("A placeholder line lies outside the visible page.")
    image_rows = _image_rows(page, layout, affected)

    redraws: list[_TextRun] = []
    removals: dict[int, list[Replacement]] = {}
    rights: dict[int, float] = {}
    for line, box in affected:
        right = rights[line.start] = _right_boundary(layout, line, box, boxes)
        if line.start not in image_rows:
            local = []
            for edit in groups[line.start]:
                if edit.text:
                    first = line.glyphs[edit.start - line.start]
                    stop = line.glyphs[edit.end - line.start].origin[0] if edit.end < line.end else right
                    local.append(_placement(first, edit.text, stop))
            if all(item.scale >= 0.5 for item in local):
                redraws.extend(_run(item) for item in local)
                removals[line.start] = groups[line.start]
                continue
        removals[line.start] = [Replacement(line.start, line.end, "")]
        if rows[line.start].strip():
            first = line.glyphs[0]
            row = _placement(first, rows[line.start], box[2])
            redraws.append(_run(row if row.scale >= 0.5 else _placement(first, rows[line.start], right)))

    image = _render(page, annotations=True)
    # Image rows: the placeholder is part of the page image, painted over with the row background.
    fills = [
        (_pixels(box, image, layout.width, layout.height), line)
        for line, box in affected if line.start in image_rows
    ]
    colors = [(box, _background(image, box)) for box, _ in fills]
    removed, kept = [], []
    for line in lines:
        if line.start in image_rows:
            continue
        positions = {
            position
            for edit in removals.get(line.start, [])
            for position in range(edit.start - line.start, edit.end - line.start)
        }
        for position, glyph in enumerate(line.glyphs):
            if not glyph.text.isspace():
                (removed if position in positions else kept).append(glyph)
    if removed:
        _remove_objects(page, pdfium_c.FPDF_PAGEOBJ_TEXT)
        _cover(image, _render(page, annotations=True), removed, kept, layout.width, layout.height)
    draw = ImageDraw.Draw(image)
    for box, color in colors:
        draw.rectangle((box[0], box[1], box[2] - 1, box[3] - 1), fill=color)

    edited = [rows.get(line.start, line.text) for line in lines]
    layer = [
        _search_run(line, text, rights[line.start] if line.start in rows else None)
        for line, text in zip(lines, edited, strict=True)
    ]
    return image, redraws, layer, edited


class PdfRestoreSource:
    """Extract editable page text and write replacements into a copy of the loaded document."""

    def __init__(self, data: bytes) -> None:
        self._data = data
        try:
            document = _open_document(data, "Restoration requires an intact, unlocked PDF.")
            if _catalog_flags(document)[1]:
                raise PdfExportError("Cannot restore a digitally signed PDF.")
            with _pdfium():
                pdf = pdfium.PdfDocument(data)
                try:
                    pages = []
                    for index, (_, layout) in enumerate(_layouts(document)):
                        if index >= len(pdf):
                            raise PdfExportError("Restoration requires an intact, unlocked PDF.")
                        crop = tuple(pdf[index].get_cropbox())
                        pages.append(_RestorePage(crop[2] - crop[0], crop[3] - crop[1], crop, _lines(layout, crop, split_ligatures=True)))
                    if not pages or len(pages) != len(pdf):
                        raise PdfExportError("Restoration requires an intact, unlocked PDF.")
                finally:
                    pdf.close()
        except PdfExportError:
            raise
        except Exception as exc:  # pdfminer and PDFium raise several unrelated exceptions
            raise PdfExportError("Could not read the PDF for restoration.") from exc
        self._pages = pages
        self.pages = tuple("\n".join(line.text for line in page.lines) for page in pages)
        self.image_pages = ()
        if not any(text.strip() for text in self.pages):
            raise PdfExportError("This PDF has no text to restore.")

    def render(self, replacements: Mapping[int, Sequence[Replacement]]) -> bytes:
        if set(replacements).difference(range(len(self.pages))):
            raise PdfExportError("A replacement refers to an unknown page.")
        if not any(replacements.values()):
            return self._data
        try:
            return self._render(replacements)
        except PdfExportError:
            raise
        except Exception as exc:
            raise PdfExportError("Could not restore the loaded PDF.") from exc

    def _render(self, replacements: Mapping[int, Sequence[Replacement]]) -> bytes:
        edited_pages = sorted(index for index, edits in replacements.items() if edits)
        expected = {}
        images, visible, layers = [], [], []
        with _pdfium():
            source = pdfium.PdfDocument(self._data)
            try:
                for index in edited_pages:
                    layout = self._pages[index]
                    # A value captured across several display lines may need to fit on one restored row.
                    single_line = [
                        Replacement(edit.start, edit.end, "".join(" " if char.isspace() else char for char in edit.text))
                        for edit in replacements[index]
                    ]
                    try:
                        image, runs, layer, lines = _restore_page(source[index], layout, single_line)
                    except PdfExportError as exc:
                        raise PdfExportError(f"Page {index + 1}: {exc}") from exc
                    images.append(image)
                    visible.append((layout.width, layout.height, runs))
                    layers.append(layer)
                    expected[index] = lines
                overlays = _overlays(visible)
                rebuilt = _build([
                    (self._pages[index].width, self._pages[index].height, _compose(image, overlay), layer)
                    for index, image, overlay, layer in zip(edited_pages, images, overlays, layers, strict=True)
                ])
                # Reload the source: the pages above were edited in memory to render their background.
                source.close()
                source = pdfium.PdfDocument(self._data)
                raster = pdfium.PdfDocument(rebuilt)
                output = pdfium.PdfDocument.new()
                try:
                    for index in range(len(self._pages)):
                        if index in expected:
                            output.import_pages(raster, [edited_pages.index(index)])
                        else:
                            output.import_pages(source, [index])
                    buffer = BytesIO()
                    output.save(buffer)
                finally:
                    output.close()
                    raster.close()
            finally:
                source.close()
        data = buffer.getvalue()
        unchanged = {index: page.split("\n") for index, page in enumerate(self.pages) if index not in expected}
        _readback(data, {**unchanged, **expected}, "Restored text did not pass read-back verification.")
        return data
