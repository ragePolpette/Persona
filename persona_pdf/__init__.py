"""Experimental, local PDF rewriting with no dependency on Persona or its vault."""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import pymupdf as pdf

_DPI = 200
_MAX_PIXELS = 160_000_000
_MIN_TYPE_SIZE = 6
_TEXT_FLAGS = pdf.TEXTFLAGS_RAWDICT & ~(pdf.TEXT_PRESERVE_IMAGES | pdf.TEXT_USE_CID_FOR_UNKNOWN_UNICODE)


class PdfExportError(ValueError):
    """The input or a replacement could not be exported and verified."""


@dataclass(frozen=True, slots=True)
class Replacement:
    start: int
    end: int
    text: str


@dataclass(frozen=True, slots=True)
class _Glyph:
    text: str
    bounds: tuple[float, float, float, float]
    origin: tuple[float, float]
    size: float
    color: int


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


def _lines(page: pdf.Page) -> list[_Line]:
    lines = []
    offset = 0
    for block in page.get_text("rawdict", flags=_TEXT_FLAGS)["blocks"]:
        for line in block["lines"]:
            if line["wmode"] != 0 or any(abs(a - b) > 0.001 for a, b in zip(line["dir"], (1, 0), strict=True)):
                raise PdfExportError("Rotated or vertical text is outside the experimental PDF export.")
            glyphs = tuple(
                _Glyph(char["c"], char["bbox"], char["origin"], span["size"], span["color"])
                for span in line["spans"]
                for char in span["chars"]
            )
            if glyphs:
                lines.append(_Line(offset, glyphs))
                offset += len(glyphs) + 1
    return lines


def _check_page(page: pdf.Page, lines: list[_Line]) -> None:
    if page.rotation:
        raise PdfExportError("Rotated pages are outside the experimental PDF export.")
    if page.get_image_info() or page.get_xobjects():
        raise PdfExportError("Pages with images or nested graphics require manual review.")
    if page.first_annot is not None:
        raise PdfExportError("Pages with annotations require manual review.")
    traced = Counter()
    for span in page.get_texttrace():
        if span["type"] != 0 or span["opacity"] < 1:
            raise PdfExportError("Pages with invisible or unusual text require manual review.")
        traced.update(
            (chr(codepoint), round(origin[0], 2), round(origin[1], 2))
            for codepoint, _, origin, _ in span["chars"]
            if not chr(codepoint).isspace()
        )
    extracted = Counter(
        _glyph_key(glyph) for line in lines for glyph in line.glyphs if not glyph.text.isspace()
    )
    if extracted != traced:
        raise PdfExportError("The page contains characters without a reliable position.")
    if any(entry[0] == "fill-shade" for entry in page.get_bboxlog()):
        raise PdfExportError("Pages with shaded artwork require manual review.")
    for drawing in page.get_drawings():
        items = drawing["items"]
        if not (all(item[0] == "re" for item in items) or (drawing["type"] == "s" and all(item[0] == "l" for item in items))):
            raise PdfExportError("Pages with artwork beyond simple rules and boxes require manual review.")


def _glyph_key(glyph: _Glyph) -> tuple[str, float, float]:
    x, y = glyph.origin
    return glyph.text, round(x, 2), round(y, 2)


def _remove_text(page: pdf.Page, lines: list[_Line], replacements: Mapping[int, list[Replacement]]) -> None:
    retained = Counter()
    for line in lines:
        cursor = 0
        for edit in replacements.get(line.start, []):
            start, end = edit.start - line.start, edit.end - line.start
            retained.update(_glyph_key(glyph) for glyph in line.glyphs[cursor:start] if not glyph.text.isspace())
            for glyph in line.glyphs[start:end]:
                if glyph.text.isspace():
                    continue
                x0, y0, x1, y1 = glyph.bounds
                # A rectangle inside each glyph avoids removing adjacent text and table borders.
                dx, dy = (x1 - x0) / 4, (y1 - y0) / 4
                page.add_redact_annot((x0 + dx, y0 + dy, x1 - dx, y1 - dy), fill=False, cross_out=False)
            cursor = end
        retained.update(_glyph_key(glyph) for glyph in line.glyphs[cursor:] if not glyph.text.isspace())
    page.apply_redactions(images=pdf.PDF_REDACT_IMAGE_NONE, graphics=pdf.PDF_REDACT_LINE_ART_NONE)
    actual = Counter(_glyph_key(glyph) for line in _lines(page) for glyph in line.glyphs if not glyph.text.isspace())
    if actual != retained:
        raise PdfExportError("Could not verify removal of exactly the selected characters.")


def _draw_replacement(page: pdf.Page, line: _Line, edit: Replacement, font: pdf.Font) -> None:
    if not edit.text:
        return
    glyphs = line.glyphs[edit.start - line.start : edit.end - line.start]
    first = glyphs[0]
    width = max(glyph.bounds[2] for glyph in glyphs) - first.origin[0]
    size = min(first.size, width / font.text_length(edit.text, fontsize=1))
    if size < min(_MIN_TYPE_SIZE, first.size):
        raise PdfExportError("A replacement does not fit in the original text at a readable size.")
    if page.insert_text(first.origin, edit.text, fontsize=size, color=pdf.sRGB_to_pdf(first.color)) != 1:
        raise PdfExportError("A replacement could not be placed on the page.")


def _edited_line(line: _Line, edits: Sequence[Replacement]) -> str:
    pieces = []
    cursor = 0
    text = line.text
    for edit in edits:
        pieces.extend((text[cursor : edit.start - line.start], edit.text))
        cursor = edit.end - line.start
    pieces.append(text[cursor:])
    return "".join(pieces)


def _group_replacements(lines: list[_Line], edits: Sequence[Replacement], font: pdf.Font) -> dict[int, list[Replacement]]:
    ordered = sorted(edits, key=lambda edit: edit.start)
    groups: dict[int, list[Replacement]] = {}
    cursor = 0
    line_index = 0
    for edit in ordered:
        if edit.start < cursor or edit.end <= edit.start:
            raise PdfExportError("Invalid or overlapping PDF replacements.")
        while line_index < len(lines) and edit.start >= lines[line_index].end:
            line_index += 1
        if line_index == len(lines) or not lines[line_index].start <= edit.start < edit.end <= lines[line_index].end:
            raise PdfExportError("A replacement spans lines or has no matching text position.")
        if edit.text and (not edit.text.strip() or any(not 32 <= ord(char) <= 126 or not font.has_glyph(ord(char)) for char in edit.text)):
            raise PdfExportError("A replacement contains unsupported characters.")
        selected = lines[line_index].text[edit.start - lines[line_index].start : edit.end - lines[line_index].start]
        if not selected.strip() or selected != selected.strip():
            raise PdfExportError("A replacement must start and end on visible text.")
        groups.setdefault(lines[line_index].start, []).append(edit)
        cursor = edit.end
    return groups


def _add_searchable_line(page: pdf.Page, line: _Line, text: str, font: pdf.Font) -> None:
    if not text.strip():
        return
    first = line.glyphs[0]
    width = max(glyph.bounds[2] for glyph in line.glyphs) - first.origin[0]
    length = font.text_length(text, fontsize=first.size)
    point = pdf.Point(first.origin)
    writer = pdf.TextWriter(page.rect)
    writer.append(point, text, font=font, fontsize=first.size)
    writer.write_text(page, render_mode=3, morph=(point, pdf.Matrix(width / length, 1)))


def _compact(text: str) -> str:
    return "".join(text.split())


class PdfSource:
    """An immutable input snapshot. Page offsets refer to the strings in pages, indexed from zero."""

    def __init__(self, data: bytes) -> None:
        self._data = data
        try:
            self._lines = self._inspect()
        except (RuntimeError, ValueError, OverflowError) as exc:
            if isinstance(exc, PdfExportError):
                raise
            raise PdfExportError("Could not inspect the PDF for export.") from exc
        self.pages = tuple("\n".join(line.text for line in lines) for lines in self._lines)

    def _inspect(self) -> list[list[_Line]]:
        pages = []
        pixels = 0
        with pdf.open(stream=self._data, filetype="pdf") as source:
            if not source.is_pdf or source.is_repaired or not source.page_count or source.xref_get_key(-1, "Encrypt")[0] != "null":
                raise PdfExportError("Export requires an intact, unlocked PDF.")
            if source.is_form_pdf or source.get_sigflags() > 0 or source.get_ocgs():
                raise PdfExportError("PDF forms, signatures and layers are outside the experimental export.")
            for page in source:
                try:
                    pixels += math.ceil(page.rect.width * _DPI / 72) * math.ceil(page.rect.height * _DPI / 72)
                    if pixels > _MAX_PIXELS:
                        raise PdfExportError("The PDF exceeds the experimental export size limit.")
                    lines = _lines(page)
                    _check_page(page, lines)
                    text = "".join(line.text for line in lines)
                    if not text.strip() or "\ufffd" in text or any(len(glyph.text) != 1 for line in lines for glyph in line.glyphs):
                        raise PdfExportError("The page has no fully extractable text.")
                    pages.append(lines)
                except PdfExportError as exc:
                    raise PdfExportError(f"Page {page.number + 1}: {exc}") from exc
        return pages

    def render(self, replacements: Mapping[int, Sequence[Replacement]]) -> bytes:
        if set(replacements).difference(range(len(self.pages))):
            raise PdfExportError("A replacement refers to an unknown page.")
        try:
            return self._render(replacements)
        except (RuntimeError, ValueError, OverflowError) as exc:
            if isinstance(exc, PdfExportError):
                raise
            raise PdfExportError("Could not render and verify the PDF export.") from exc

    def _render(self, replacements: Mapping[int, Sequence[Replacement]]) -> bytes:
        font = pdf.Font("helv")
        expected = []
        with pdf.open(stream=self._data, filetype="pdf") as source, pdf.open() as output:
            for page, lines in zip(source, self._lines, strict=True):
                try:
                    groups = _group_replacements(lines, replacements.get(page.number, ()), font)
                    if groups:
                        _remove_text(page, lines, groups)
                    for line in lines:
                        for edit in groups.get(line.start, []):
                            _draw_replacement(page, line, edit, font)
                    # Build a new PDF from the redacted pixels. Old streams, metadata, attachments
                    # and interactive data have no route into the result.
                    image = page.get_pixmap(dpi=_DPI, colorspace=pdf.csRGB, annots=False)
                    written = output.new_page(width=page.rect.width, height=page.rect.height)
                    written.insert_image(written.rect, pixmap=image, keep_proportion=False)
                    text = []
                    for line in lines:
                        edited = _edited_line(line, groups.get(line.start, ()))
                        _add_searchable_line(written, line, edited, font)
                        text.append(edited)
                    expected.append(_compact("".join(text)))
                except PdfExportError as exc:
                    raise PdfExportError(f"Page {page.number + 1}: {exc}") from exc
            data = output.tobytes(garbage=4, deflate=True)
        with pdf.open(stream=data, filetype="pdf") as result:
            if [_compact(page.get_text()) for page in result] != expected:
                raise PdfExportError("The search text in the exported PDF did not pass read-back verification.")
        return data
