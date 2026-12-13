"""Documents as lists of text segments that can be edited in place.

`open_document(path)` returns an object with `segments` (what the engine analyses) and
`write(out, edits)` (what gets changed). Text files and PDFs (read as text) are one segment;
Office files (DOCX, XLSX) are edited at the XML level inside the package; see `ooxml.py`.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import Protocol

from persona.edits import Edit, apply_edits
from persona.engine import Segment
from persona.exceptions import InputError
from persona.office_docx import DocxDocument
from persona.office_xlsx import XlsxDocument

TEXT_SUFFIXES = (".txt", ".md")
SUPPORTED_SUFFIXES = (*TEXT_SUFFIXES, ".pdf", ".docx", ".xlsx")

__all__ = ["Document", "DocxDocument", "TextDocument", "XlsxDocument", "decode_text", "open_document"]


class Document(Protocol):
    path: Path
    segments: list[Segment]
    warnings: list[str]
    output_suffix: str

    def write(self, out: Path, edits: Mapping[str, Sequence[Edit]]) -> None: ...


def open_document(path: Path | str, *, pdf_output: bool = False, pdf_restore: bool = False) -> Document:
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix in TEXT_SUFFIXES:
        text, bom = _read_text_file(path)
        return TextDocument(path, text, output_suffix=path.suffix, bom=bom)
    if suffix == ".pdf":
        if pdf_output or pdf_restore:
            return PdfExportDocument(path, restoring=pdf_restore)
        text, warnings = _read_pdf(path)
        document = TextDocument(path, text, output_suffix=".txt")
        document.warnings = warnings
        return document
    if suffix == ".docx":
        return DocxDocument(path)
    if suffix == ".xlsx":
        return XlsxDocument(path)
    raise InputError(
        f"Unsupported file type '{path.suffix}'. For now: {', '.join(SUPPORTED_SUFFIXES)} (.doc/.xls are not supported: save as .docx/.xlsx)."
    )


class PdfExportDocument:
    output_suffix = ".pdf"

    def __init__(self, path: Path, *, restoring: bool = False) -> None:
        try:
            from persona_pdf import PdfExportError, PdfSource
            from persona_pdf.restore import PdfRestoreSource
        except ImportError as exc:
            raise InputError('Experimental PDF export requires pip install ".[pdf-export]".') from exc
        self.path = path
        self._restoring = restoring
        self.warnings: list[str] = []
        try:
            source_type = PdfRestoreSource if restoring else PdfSource
            self._source = source_type(path.read_bytes())
        except (OSError, PdfExportError) as exc:
            if restoring:
                raise InputError(f"Cannot read PDF for restoration: {exc}") from exc
            raise InputError(f"Cannot prepare PDF export: {exc} Choose TXT output for this file.") from exc
        self.segments = [Segment(f"page:{index}", text) for index, text in enumerate(self._source.pages)]
        self.image_pages = self._source.image_pages

    def write(self, out: Path, edits: Mapping[str, Sequence[Edit]]) -> None:
        from persona_pdf import PdfExportError, Replacement

        try:
            out.write_bytes(self._source.render({
                index: [Replacement(edit.start, edit.end, edit.text) for edit in edits.get(segment.id, ())]
                for index, segment in enumerate(self.segments)
            }))
        except (OSError, PdfExportError) as exc:
            if self._restoring:
                raise InputError(f"Cannot restore the PDF: {exc}") from exc
            raise InputError(f"Cannot complete PDF export: {exc} Choose TXT output for this file.") from exc

    def readback(self, path: Path) -> dict[str, str]:
        # This writer always creates exactly one verified page image plus a new text layer.
        pages, warnings = _read_pdf_pages(path, warn_about_images=False)
        if warnings:
            raise InputError("The PDF export failed independent text extraction. Choose TXT output for this file.")
        return {f"page:{index}": text for index, text in enumerate(pages)}

    def require_passive_restore(self) -> None:
        import pymupdf

        try:
            with pymupdf.open(self.path) as document:
                active_keys = {
                    "A", "AA", "OpenAction", "AcroForm", "JavaScript", "JS", "EmbeddedFiles", "EF", "AF",
                    "RichMediaContent", "XFA", "Collection",
                }
                if "Names" in document.xref_get_keys(document.pdf_catalog()):
                    raise InputError("Ripristino PDF bloccato: la rubrica interna del PDF richiede la conversione in una copia passiva.")
                for xref in range(1, document.xref_length()):
                    if active_keys.intersection(document.xref_get_keys(xref)):
                        raise InputError("Ripristino PDF bloccato: salva una copia senza azioni, moduli o allegati.")
        except (OSError, ValueError, RuntimeError) as exc:
            raise InputError("Il contenuto del PDF non è verificabile per il ripristino.") from exc


# --------------------------------------------------------------------------- text / PDF


class TextDocument:
    """Line endings are kept as they are (no newline translation) and a UTF-8 BOM is written back."""

    def __init__(self, path: Path, text: str, *, output_suffix: str, bom: bool = False) -> None:
        self.path = path
        self.text = text
        self.output_suffix = output_suffix
        self.bom = bom
        self.segments = [Segment("text", text)]
        self.warnings: list[str] = []

    def render(self, edits: Mapping[str, Sequence[Edit]]) -> str:
        return apply_edits(self.text, list(edits.get("text", [])))

    def write(self, out: Path, edits: Mapping[str, Sequence[Edit]]) -> None:
        with open(out, "w", encoding="utf-8-sig" if self.bom else "utf-8", newline="") as handle:
            handle.write(self.render(edits))


_UTF_BOMS = (
    (b"\xff\xfe\x00\x00", "utf-32-le"),
    (b"\x00\x00\xfe\xff", "utf-32-be"),
    (b"\xff\xfe", "utf-16-le"),
    (b"\xfe\xff", "utf-16-be"),
)


def decode_text(data: bytes) -> tuple[str, bool]:
    """(text, had a UTF-8 BOM). UTF-16/32 are honoured by their BOM (Notepad "Unicode" files are UTF-16);
    then UTF-8, then Windows-1252, the usual encoding of legacy Italian files.
    """
    for mark, encoding in _UTF_BOMS:
        if data.startswith(mark):
            try:
                return data[len(mark) :].decode(encoding), False
            except UnicodeDecodeError as exc:
                raise InputError(f"Corrupt {encoding.upper()} file (the BOM is there, the content is broken): {exc}") from exc
    bom = data.startswith(b"\xef\xbb\xbf")
    try:
        return data.decode("utf-8-sig"), bom
    except UnicodeDecodeError:
        pass
    try:
        return data.decode("cp1252"), False
    except UnicodeDecodeError as exc:
        raise InputError(f"Unknown text encoding (not UTF-8, UTF-16/32 or Windows-1252): {exc}") from exc


def _read_text_file(path: Path) -> tuple[str, bool]:
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise InputError(f"Cannot read {path}: {exc}") from exc
    try:
        return decode_text(data)
    except InputError as exc:
        raise InputError(f"Cannot read {path}: {exc}") from exc


def _read_pdf(path: Path, *, warn_about_images: bool = True) -> tuple[str, list[str]]:
    pages, warnings = _read_pdf_pages(path, warn_about_images=warn_about_images)
    return "\n\n".join(filter(None, pages)), warnings


def _read_pdf_pages(path: Path, *, warn_about_images: bool = True) -> tuple[list[str], list[str]]:
    try:
        from pdfminer.high_level import extract_pages
        from pdfminer.layout import LAParams, LTContainer, LTImage, LTItem, LTTextContainer
    except ImportError as exc:
        raise InputError('PDF support needs the pdf extra. From the Persona source directory, run: python -m pip install ".[pdf]"') from exc

    def page_content(items: Iterable[LTItem]) -> Iterator[LTTextContainer | LTImage]:
        for item in items:
            if isinstance(item, (LTTextContainer, LTImage)):
                yield item
            elif isinstance(item, LTContainer):
                yield from page_content(item)

    pages: list[str] = []
    skipped_pages: list[int] = []
    image_pages: list[int] = []
    try:
        for number, page in enumerate(extract_pages(path, laparams=LAParams(all_texts=True)), 1):
            content = list(page_content(page))
            text = "".join(item.get_text() for item in content if isinstance(item, LTTextContainer)).strip()
            pages.append(text)
            if not text:
                skipped_pages.append(number)
            if warn_about_images and any(isinstance(item, LTImage) for item in content):
                image_pages.append(number)
    except Exception as exc:  # pdfminer raises several unrelated parser exceptions
        raise InputError(f"Cannot read PDF {path}: {exc}") from exc
    if not any(pages):
        raise InputError("This PDF has no extractable text (scanned?). OCR is not supported.")
    warnings = []
    if skipped_pages:
        warnings.append(f"{len(skipped_pages)} PDF page(s) have no extractable text, starting at page {skipped_pages[0]}.")
    if image_pages:
        warnings.append(f"{len(image_pages)} PDF page(s) contain images without OCR, starting at page {image_pages[0]}.")
    return pages, warnings
