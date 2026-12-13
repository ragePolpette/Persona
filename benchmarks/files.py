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
    import pymupdf

    with pymupdf.open(stream=data, filetype="pdf") as document:
        document[0].insert_text((48, 420), note, fontsize=11)
        return document.tobytes(deflate=True)
