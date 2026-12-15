"""Find interactive or embedded content that a restored PDF must not carry over."""

from __future__ import annotations

from io import BytesIO

from pdfminer.pdfdocument import PDFDocument
from pdfminer.pdfparser import PDFParser
from pdfminer.pdftypes import PDFObjRef, PDFStream

from persona_pdf import PdfExportError

ACTIVE_KEYS = frozenset({
    "A", "AA", "OpenAction", "AcroForm", "JavaScript", "JS", "EmbeddedFiles", "EF", "AF",
    "RichMediaContent", "XFA", "Collection",
})


def _keys(value: object, depth: int = 0) -> set[str]:
    """Dictionary keys of an object, including dictionaries nested directly inside it."""
    if depth > 32:
        raise PdfExportError("The PDF structure is too deeply nested to verify.")
    if isinstance(value, PDFStream):
        value = value.attrs
    keys: set[str] = set()
    if isinstance(value, dict):
        for key, item in value.items():
            keys.add(key if isinstance(key, str) else str(key))
            if not isinstance(item, PDFObjRef):
                keys |= _keys(item, depth + 1)
    elif isinstance(value, list):
        for item in value:
            if not isinstance(item, PDFObjRef):
                keys |= _keys(item, depth + 1)
    return keys


def active_content(data: bytes) -> str | None:
    """Return "names" for a catalog name tree, "active" for actions, forms or attachments, else None.

    Every object of the file is inspected, including objects that no page refers to.
    """
    try:
        document = PDFDocument(PDFParser(BytesIO(data)))
        if "Names" in document.catalog:
            return "names"
        seen: set[int] = set()
        for xref in document.xrefs:
            for objid in xref.get_objids():
                if objid in seen:
                    continue
                seen.add(objid)
                try:
                    obj = document.getobj(objid)
                except Exception:
                    raise PdfExportError("The PDF has objects that cannot be read.") from None
                if ACTIVE_KEYS & _keys(obj):
                    return "active"
        if ACTIVE_KEYS & _keys(document.catalog):
            return "active"
    except PdfExportError:
        raise
    except Exception as exc:  # pdfminer raises several unrelated parser exceptions
        raise PdfExportError("The PDF content cannot be verified.") from exc
    return None
