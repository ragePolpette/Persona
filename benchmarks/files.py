"""Document I/O used by the local benchmark suites."""

import base64
from pathlib import Path

DATA = Path(__file__).resolve().with_name("data")
PDF_EDIT = "Nota aggiunta dopo la mascheratura."


def input_file(name: str, data: bytes) -> dict:
    return {"name": name, "data": base64.b64encode(data).decode("ascii")}


def output_bytes(result: dict, suffix: str) -> bytes:
    if result.get("blocked") or Path(result["name"]).suffix != suffix:
        raise ValueError(f"Persona did not produce the expected {suffix} output.")
    if "data" in result:
        return base64.b64decode(result["data"])
    return result["text"].encode("utf-8")


def edit_pdf(data: bytes, note: str) -> bytes:
    """Add a visible note to the first page, as an AI tool or a PDF editor would."""
    import ctypes
    from io import BytesIO

    import pypdfium2 as pdfium
    import pypdfium2.raw as pdfium_c

    document = pdfium.PdfDocument(data)
    try:
        page = document[0]
        text = pdfium_c.FPDFPageObj_NewTextObj(document.raw, b"Helvetica", ctypes.c_float(11))
        buffer = ctypes.create_string_buffer((note + "\0").encode("utf-16-le"))
        pdfium_c.FPDFText_SetText(text, ctypes.cast(buffer, ctypes.POINTER(pdfium_c.FPDF_WCHAR)))
        pdfium_c.FPDFPageObj_Transform(text, 1, 0, 0, 1, 48, page.get_height() - 420)
        pdfium_c.FPDFPage_InsertObject(page.raw, text)
        page.gen_content()
        output = BytesIO()
        document.save(output)
        return output.getvalue()
    finally:
        document.close()
