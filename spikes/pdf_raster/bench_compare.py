"""Compare spike raster stack vs current PyMuPDF persona_pdf on synthetic input.

Run from repo root: python spikes/pdf_raster/bench_compare.py
Requires both stacks installed (pymupdf only for the baseline comparison).
"""

from __future__ import annotations

import statistics
import sys
import time
from io import BytesIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parents[2]))

from pdfminer.high_level import extract_text
from raster_pdf import RasterPdfSource
from raster_pdf import Replacement as SpikeReplacement
from reportlab.pdfgen import canvas

from persona_pdf import PdfSource
from persona_pdf import Replacement as CurrentReplacement

PAGES = 10
RUNS = 5


def synthetic(pages: int = PAGES) -> bytes:
    buffer = BytesIO()
    c = canvas.Canvas(buffer, pagesize=(595, 842))
    for page in range(pages):
        c.setFont("Helvetica-Bold", 14)
        c.drawString(40, 790, f"Preventivo numero {page + 1}")
        c.setFont("Helvetica", 11)
        c.drawString(40, 760, "Referente: Mario Bianchi, Officina Cedro S.r.l.")
        c.drawString(40, 740, "Contatto: mario.bianchi@example.test, telefono +39 333 1234567")
        c.drawString(40, 720, "Totale: 820 euro, valido 30 giorni.")
        for row in range(20):
            c.drawString(40, 690 - row * 18, f"Riga {row + 1}: descrizione del servizio e importo parziale.")
        c.rect(35, 300, 520, 520)
        c.showPage()
    c.save()
    return buffer.getvalue()


def replacements(pages_text: tuple[str, ...], cls: type) -> dict[int, list]:
    result = {}
    for index, text in enumerate(pages_text):
        edits = []
        for value, mark in (("Mario Bianchi", "[PERSONA_1]"), ("mario.bianchi@example.test", "[EMAIL_1]")):
            start = text.index(value)
            edits.append(cls(start, start + len(value), mark))
        result[index] = edits
    return result


def timed(fn) -> tuple[bytes, float]:
    times = []
    output = b""
    for _ in range(RUNS):
        start = time.perf_counter()
        output = fn()
        times.append(time.perf_counter() - start)
    return output, statistics.median(times)


def main() -> None:
    data = synthetic()
    print(f"input: {PAGES} pages, {len(data)} bytes")

    def current() -> bytes:
        doc = PdfSource(data)
        return doc.render(replacements(doc.pages, CurrentReplacement))

    def spike() -> bytes:
        doc = RasterPdfSource(data)
        return doc.render(replacements(doc.pages, SpikeReplacement))

    current_out, current_time = timed(current)
    spike_out, spike_time = timed(spike)
    for name, output, elapsed in (("pymupdf", current_out, current_time), ("spike", spike_out, spike_time)):
        text = extract_text(BytesIO(output))
        ok = "[PERSONA_1]" in text and "[EMAIL_1]" in text and "Mario Bianchi" not in text
        print(f"{name}: {len(output)} bytes, median {elapsed:.3f}s over {RUNS} runs, text-ok={ok}")


if __name__ == "__main__":
    main()
