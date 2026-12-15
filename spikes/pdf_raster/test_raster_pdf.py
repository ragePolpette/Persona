"""Standalone spike tests: run with `pytest spikes/pdf_raster -q`.

Deliberately outside tests/ so they do not need the Anon Core wheel or the
vault fixtures. Input PDFs are generated with ReportLab, not PyMuPDF.
"""

from __future__ import annotations

from io import BytesIO

import pytest
from pdfminer.high_level import extract_text
from raster_pdf import RasterPdfSource, Replacement, SpikeError
from reportlab.pdfgen import canvas


def _synthetic_pdf() -> bytes:
    buffer = BytesIO()
    c = canvas.Canvas(buffer, pagesize=(440, 280))
    c.setAuthor("Mario Bianchi")
    c.rect(25, 170, 385, 80)
    c.line(25, 210, 410, 210)
    c.setFont("Helvetica", 12)
    c.drawString(40, 224, "Referente: Mario Bianchi")
    c.drawString(40, 189, "Preventivo valido per 30 giorni. Totale 820 euro")
    c.linkURL("mailto:privato@example.test", (30, 180, 45, 193))
    c.showPage()
    c.setPageSize((320, 200))
    c.setFont("Helvetica", 12)
    c.drawString(30, 156, "Contatto: mario.bianchi@example.test")
    c.showPage()
    c.save()
    return buffer.getvalue()


def test_mask_round_trip() -> None:
    document = RasterPdfSource(_synthetic_pdf())
    name, email = "Mario Bianchi", "mario.bianchi@example.test"
    name_start = document.pages[0].index(name)
    email_start = document.pages[1].index(email)
    result = document.render({
        0: [Replacement(name_start, name_start + len(name), "[PERSONA_1]")],
        1: [Replacement(email_start, email_start + len(email), "[EMAIL_1]")],
    })
    extracted = extract_text(BytesIO(result))
    assert "Referente: [PERSONA_1]" in extracted
    assert "Contatto: [EMAIL_1]" in extracted
    assert "820 euro" in extracted
    assert name not in extracted and email not in extracted
    assert b"privato@example.test" not in result
    assert b"Mario Bianchi" not in result


def test_restore_round_trip() -> None:
    document = RasterPdfSource(_synthetic_pdf())
    name = "Mario Bianchi"
    start = document.pages[0].index(name)
    masked = document.render({0: [Replacement(start, start + len(name), "[PERSONA_1]")]})
    restored_source = RasterPdfSource(masked, allow_raster_pages=True)
    mark = "[PERSONA_1]"
    mark_start = restored_source.pages[0].index(mark)
    restored = restored_source.render({0: [Replacement(mark_start, mark_start + len(mark), name)]})
    extracted = extract_text(BytesIO(restored))
    assert f"Referente: {name}" in extracted
    assert mark not in extracted


def test_rejects_replacement_without_position() -> None:
    document = RasterPdfSource(_synthetic_pdf())
    with pytest.raises(SpikeError, match="no matching text position"):
        document.render({0: [Replacement(10_000, 10_005, "X")]})


def test_rejects_rotated_page() -> None:
    buffer = BytesIO()
    c = canvas.Canvas(buffer, pagesize=(440, 280))
    c.setPageRotation(90)
    c.setFont("Helvetica", 12)
    c.drawString(40, 224, "Mario Bianchi")
    c.showPage()
    c.save()
    with pytest.raises(SpikeError, match="Rotated"):
        RasterPdfSource(buffer.getvalue())


def test_rejects_text_annotation() -> None:
    buffer = BytesIO()
    c = canvas.Canvas(buffer, pagesize=(440, 280))
    c.setFont("Helvetica", 12)
    c.drawString(40, 224, "Mario Bianchi")
    c.textAnnotation("nota privata", (40, 224, 60, 240))
    c.showPage()
    c.save()
    with pytest.raises(SpikeError, match="annotations"):
        RasterPdfSource(buffer.getvalue())


def test_restore_accented_value() -> None:
    document = RasterPdfSource(_synthetic_pdf())
    name = "Mario Bianchi"
    start = document.pages[0].index(name)
    masked = document.render({0: [Replacement(start, start + len(name), "[PERSONA_1]")]})
    source = RasterPdfSource(masked, allow_raster_pages=True)
    mark = "[PERSONA_1]"
    mark_start = source.pages[0].index(mark)
    restored = source.render({0: [Replacement(mark_start, mark_start + len(mark), "Anna Rosiè")]})
    assert "Anna Rosiè" in extract_text(BytesIO(restored))
