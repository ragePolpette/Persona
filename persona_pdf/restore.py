"""Replace placeholders in the loaded PDF, including raster exports made by Persona."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import pymupdf as pdf

from persona_pdf import (
    _DPI,
    PdfExportError,
    Replacement,
    _edited_line,
    _Glyph,
    _glyph_key,
    _group_replacements,
    _Line,
    _lines,
    _remove_text,
)


@dataclass(frozen=True, slots=True)
class _Placement:
    first: _Glyph
    text: str
    scale: float


def _bounds(line: _Line) -> pdf.Rect:
    bounds = pdf.Rect(line.glyphs[0].bounds)
    for glyph in line.glyphs[1:]:
        bounds.include_rect(glyph.bounds)
    return bounds


def _full_page_image(page: pdf.Page) -> bool:
    images = page.get_image_info()
    return len(images) == 1 and all(abs(a - b) < 0.5 for a, b in zip(images[0]["bbox"], page.rect, strict=True))


def _background(page: pdf.Page, box: pdf.Rect) -> tuple[float, ...]:
    # Persona exports use a lossless page image. Sample the affected row before erasing its pixels.
    region = page.get_pixmap(dpi=_DPI, clip=box, colorspace=pdf.csRGB, annots=False)
    samples = region.samples
    colors = Counter(zip(samples[::3], samples[1::3], samples[2::3], strict=True)).most_common(1)
    if not colors or colors[0][1] * 2 < region.width * region.height:
        raise PdfExportError("Cannot safely restore a row on this image background.")
    color, _ = colors[0]
    return tuple(value / 255 for value in color)


def _right_boundary(page: pdf.Page, line: _Line, box: pdf.Rect, other_boxes: Sequence[pdf.Rect]) -> float:
    # Use free space up to the next column on the same row. The original box is always available.
    row_y = line.glyphs[0].origin[1]
    edge = max(box.x1, page.rect.x1 - 4)
    stops = (max(box.x1, other.x0 - 2) for other in other_boxes if other.x0 >= box.x1 - 0.5 and other.y0 < row_y < other.y1)
    return min(stops, default=edge)


def _line_counts(lines: Sequence[_Line], edited: Mapping[int, str] | None = None) -> Counter[tuple[int, str]]:
    changes = edited or {}
    return Counter(
        (round(line.glyphs[0].origin[1]), char)
        for line in lines
        for char in changes.get(line.start, line.text)
        if not char.isspace()
    )


def _placement(first: _Glyph, text: str, right: float, font: pdf.Font) -> _Placement:
    length = font.text_length(text, fontsize=first.size)
    if length <= 0:
        raise PdfExportError("A restored value has no printable width.")
    return _Placement(first, text, min(1.0, (right - first.origin[0]) / length))


def _place_text(page: pdf.Page, placement: _Placement, font: pdf.Font) -> None:
    if placement.scale < 0.5:
        raise PdfExportError("A restored line does not fit at a readable width.")
    first = placement.first
    anchor = pdf.Point(first.origin)
    writer = pdf.TextWriter(page.rect)
    writer.append(anchor, placement.text, font=font, fontsize=first.size)
    writer.write_text(page, color=pdf.sRGB_to_pdf(first.color), morph=(anchor, pdf.Matrix(placement.scale, 1)))


def _image_rows(page: pdf.Page, affected: Sequence[tuple[_Line, pdf.Rect]]) -> set[int]:
    hidden = {
        (chr(codepoint), round(origin[0], 2), round(origin[1], 2))
        for span in page.get_texttrace() if span["type"] == 3
        for codepoint, _, origin, _ in span["chars"]
    }
    image_rows = set()
    for line, _ in affected:
        glyphs = {_glyph_key(glyph) for glyph in line.glyphs if not glyph.text.isspace()}
        if glyphs & hidden:
            if not glyphs.issubset(hidden):
                raise PdfExportError("A placeholder row mixes visible text and an invisible text layer.")
            image_rows.add(line.start)
    if image_rows and not _full_page_image(page):
        raise PdfExportError("Cannot safely locate placeholders in this PDF's invisible text layer.")
    return image_rows


def _restore_page(page: pdf.Page, lines: list[_Line], edits: Sequence[Replacement]) -> Counter[tuple[int, str]]:
    if page.rotation:
        raise PdfExportError("Cannot restore text on a rotated page.")
    groups = _group_replacements(lines, edits)
    rows = {line.start: _edited_line(line, groups[line.start]) for line in lines if line.start in groups}
    boxes = [_bounds(line) for line in lines]
    affected = [(line, box) for line, box in zip(lines, boxes, strict=True) if line.start in rows]
    image_rows = _image_rows(page, affected)
    if any(box.is_empty or not page.rect.contains(box) for _, box in affected):
        raise PdfExportError("A placeholder line lies outside the visible page.")

    font = pdf.Font("helv")
    redraws, removals = [], {}
    for line, box in affected:
        right = _right_boundary(page, line, box, boxes)
        if line.start not in image_rows:
            local = []
            for edit in groups[line.start]:
                if edit.text:
                    first = line.glyphs[edit.start - line.start]
                    stop = line.glyphs[edit.end - line.start].origin[0] if edit.end < line.end else right
                    local.append(_placement(first, edit.text, stop, font))
            if all(item.scale >= 0.5 for item in local):
                redraws.extend(local)
                removals[line.start] = groups[line.start]
                continue
        removals[line.start] = [Replacement(line.start, line.end, "")]
        if rows[line.start].strip():
            first = line.glyphs[0]
            row = _placement(first, rows[line.start], box.x1, font)
            redraws.append(row if row.scale >= 0.5 else _placement(first, rows[line.start], right, font))

    backgrounds = [(box, _background(page, box)) for line, box in affected if line.start in image_rows]
    _remove_text(page, lines, removals)
    if backgrounds:
        for box, color in backgrounds:
            page.add_redact_annot(box, fill=color, cross_out=False)
        page.apply_redactions(
            images=pdf.PDF_REDACT_IMAGE_PIXELS,
            graphics=pdf.PDF_REDACT_LINE_ART_NONE,
            text=pdf.PDF_REDACT_TEXT_NONE,
        )

    for placement in redraws:
        _place_text(page, placement, font)
    return _line_counts(lines, rows)


class PdfRestoreSource:
    """Extract editable page text and write replacements onto the same loaded document."""

    def __init__(self, data: bytes) -> None:
        self._data = data
        try:
            with pdf.open(stream=data, filetype="pdf") as source:
                if not source.is_pdf or source.is_repaired or not source.page_count or source.xref_get_key(-1, "Encrypt")[0] != "null":
                    raise PdfExportError("Restoration requires an intact, unlocked PDF.")
                if source.get_sigflags() > 0:
                    raise PdfExportError("Cannot restore a digitally signed PDF.")
                self._lines = tuple(_lines(page) for page in source)
        except PdfExportError:
            raise
        except (RuntimeError, ValueError, OverflowError) as exc:
            raise PdfExportError("Could not read the PDF for restoration.") from exc
        self.pages = tuple("\n".join(line.text for line in lines) for lines in self._lines)
        self.image_pages = ()
        if not any(text.strip() for text in self.pages):
            raise PdfExportError("This PDF has no text to restore.")

    def render(self, replacements: Mapping[int, Sequence[Replacement]]) -> bytes:
        if set(replacements).difference(range(len(self.pages))):
            raise PdfExportError("A replacement refers to an unknown page.")
        if not any(replacements.values()):
            return self._data
        expected = {}
        try:
            with pdf.open(stream=self._data, filetype="pdf") as source:
                for index, edits in replacements.items():
                    if not edits:
                        continue
                    try:
                        # A value captured across several display lines may need to fit on one restored row.
                        single_line = [
                            Replacement(edit.start, edit.end, "".join(" " if char.isspace() else char for char in edit.text))
                            for edit in edits
                        ]
                        expected[index] = _restore_page(source[index], self._lines[index], single_line)
                    except PdfExportError as exc:
                        raise PdfExportError(f"Page {index + 1}: {exc}") from exc
                data = source.tobytes(garbage=4, deflate=True)
            with pdf.open(stream=data, filetype="pdf") as restored:
                for index, counts in expected.items():
                    if _line_counts(_lines(restored[index])) != counts:
                        raise PdfExportError(f"Page {index + 1}: restored text did not pass read-back verification.")
            return data
        except PdfExportError:
            raise
        except (RuntimeError, ValueError, OverflowError) as exc:
            raise PdfExportError("Could not restore the loaded PDF.") from exc
