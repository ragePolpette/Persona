from __future__ import annotations

from io import BytesIO

import pypdfium2 as pdfium
import pytest
from pdfminer.high_level import extract_text
from pdfminer.pdfdocument import PDFDocument
from pdfminer.pdfparser import PDFParser
from PIL import ImageChops
from reportlab.lib.colors import black, white
from reportlab.pdfbase.pdfmetrics import stringWidth

from persona_pdf import PdfExportError, PdfSource, Replacement, _Glyph, _Line, _match_chars, _PdfiumChar
from persona_pdf.passive import active_content
from persona_pdf.restore import PdfRestoreSource
from tests.pdf_fixtures import (
    add_text,
    annotation_count,
    build,
    image,
    page_image,
    page_sizes,
    raw_pdf,
    render,
    render_modes,
    text,
)

SCALE = 200 / 72


def _box(rect: tuple[float, float, float, float]) -> tuple[int, int, int, int]:
    return tuple(round(v * SCALE) for v in rect)  # type: ignore[return-value]


def _same(a, b) -> bool:
    return ImageChops.difference(a, b).getbbox() is None


def _info(data: bytes) -> dict:
    document = PDFDocument(PDFParser(BytesIO(data)))
    return {key: value for info in document.info for key, value in info.items()}


# --------------------------------------------------------------------------- export


def test_rebuild_keeps_page_geometry_replaces_text_and_discards_original_objects() -> None:
    def first(pdf, height):
        pdf.rect(25, height - 110, 385, 80)
        pdf.line(25, height - 70, 410, height - 70)
        text(pdf, height, 40, 56, "Referente: Mario")
        # No space character between the two words: the gap alone separates them.
        text(pdf, height, 40 + stringWidth("Referente: Mario ", "Helvetica", 12), 56, "Bianchi", font="Helvetica-Bold")
        text(pdf, height, 40, 91, "Preventivo valido per 30 giorni.")
        pdf.linkURL("mailto:privato@example.test", (30, height - 93, 45, height - 80))
        pdf.setAuthor("Mario Bianchi")

    def second(pdf, height):
        text(pdf, height, 30, 44, "Contatto: mario.bianchi@example.test")

    plain = build((440, 280, first), (320, 200, second))
    with_attachment = pdfium.PdfDocument(plain)
    with_attachment.new_attachment("private.txt").set_data(b"Documento di Mario Bianchi")
    buffer = BytesIO()
    with_attachment.save(buffer)
    with_attachment.close()
    data = buffer.getvalue()

    document = PdfSource(data)
    name = "Mario Bianchi"
    email = "mario.bianchi@example.test"
    name_start = document.pages[0].index(name)
    email_start = document.pages[1].index(email)
    result = document.render({
        0: [Replacement(name_start, name_start + len(name), "[PERSONA_1]")],
        1: [Replacement(email_start, email_start + len(email), "[EMAIL_1]")],
    })
    extracted = extract_text(BytesIO(result))
    assert "Referente: [PERSONA_1]" in extracted
    assert "Contatto: [EMAIL_1]" in extracted
    assert "Preventivo valido per 30 giorni." in extracted
    assert name not in extracted and email not in extracted
    assert page_sizes(result) == page_sizes(data)
    assert not _info(result).get("Author")
    output = pdfium.PdfDocument(result)
    assert output.count_attachments() == 0
    output.close()
    assert annotation_count(result) == 0
    # Outside the replacement, the page image is the source page rendered at 200 dpi, pixel for pixel.
    area = _box((24, 68, 410, 110))
    assert _same(page_image(result).crop(area), render(data).crop(area))
    assert b"private.txt" not in result and b"privato@example.test" not in result and b"Mario" not in result


def test_visual_page_matches_the_replacement_and_has_no_raw_source_text() -> None:
    data = build((250, 110, lambda pdf, h: text(pdf, h, 40, 50, "Mario Alessandro Bianchi")))
    source = PdfSource(data)
    result = source.render({0: [Replacement(0, len(source.pages[0]), "[PERSONA_1]")]})
    assert extract_text(BytesIO(result)).strip() == "[PERSONA_1]"
    # The only text left is the invisible search layer.
    assert render_modes(result) == {3}
    # Pixels come from the edited page, independently of the invisible search layer.
    reference = render(build((250, 110, lambda pdf, h: text(pdf, h, 40, 50, "[PERSONA_1]"))))
    difference = ImageChops.difference(page_image(result), reference)
    # Anti-aliased edges composed over a transparent layer may differ by a few levels.
    assert max(high for _, high in difference.getextrema()) <= 8


def test_masking_keeps_the_rules_and_shading_under_the_removed_text() -> None:
    def draw(pdf, height):
        pdf.setFillColorRGB(0.85, 0.9, 1)
        pdf.rect(30, height - 70, 260, 30, stroke=0, fill=1)
        pdf.setFillColor(black)
        text(pdf, height, 40, 60, "Cliente: Mario Bianchi")
        pdf.line(30, height - 56, 290, height - 56)

    data = build((320, 120, draw))
    source = PdfSource(data)
    start = source.pages[0].index("Mario Bianchi")
    result = source.render({0: [Replacement(start, start + len("Mario Bianchi"), "[PERSONA_1]")]})
    before, after = render(data), page_image(result)
    # The rule crossing the name and the cell shading survive where the name was.
    x = round(250 * SCALE)
    assert after.getpixel((x, round(56 * SCALE))) == before.getpixel((x, round(56 * SCALE)))
    assert after.getpixel((x, round(66 * SCALE))) == before.getpixel((x, round(66 * SCALE)))
    assert "Mario" not in extract_text(BytesIO(result))


def _rotated_text(pdf, height):
    pdf.saveState()
    pdf.translate(100, 400)
    pdf.rotate(30)
    pdf.drawString(0, 0, "Mario Bianchi")
    pdf.restoreState()


def _form(pdf, height):
    pdf.beginForm("logo")
    pdf.drawString(0, 0, "Mario Bianchi")
    pdf.endForm()
    pdf.doForm("logo")


def _translucent(pdf, height):
    pdf.setFillAlpha(0.4)
    text(pdf, height, 40, 85, "Mario Bianchi")


def _triangle(pdf, height):
    path = pdf.beginPath()
    path.moveTo(40, 300)
    path.lineTo(80, 300)
    path.lineTo(60, 340)
    path.close()
    pdf.drawPath(path, fill=1, stroke=0)


UNVERIFIABLE = {
    "large image": lambda pdf, h: image(pdf, h, (40, 90, 480, 550), (255, 255, 255)),
    "overlapping image": lambda pdf, h: image(pdf, h, (40, 50, 100, 70), (255, 255, 255)),
    "annotation": lambda pdf, h: pdf.textAnnotation("Mario Bianchi", Rect=(40, h - 70, 60, h - 50)),
    "hidden text": lambda pdf, h: text(pdf, h, 40, 85, "Mario Bianchi", mode=3),
    "stroked text": lambda pdf, h: text(pdf, h, 40, 85, "Mario Bianchi", mode=1),
    "translucent text": _translucent,
    "outlined object": lambda pdf, h: pdf.circle(40, h - 85, 12),
    "filled polygon": _triangle,
    "nested graphics": _form,
    "shading": lambda pdf, h: pdf.linearGradient(40, 100, 200, 300, (black, white)),
    "rotated page": lambda pdf, h: pdf.setPageRotation(90),
    "rotated text": _rotated_text,
    "text outside the page": lambda pdf, h: text(pdf, h, 700, 85, "Mario Bianchi"),
}


@pytest.mark.parametrize("unsupported", list(UNVERIFIABLE))
def test_blocks_unverifiable_page_content(unsupported: str) -> None:
    def draw(pdf, height):
        text(pdf, height, 40, 60, "Mario Bianchi")
        UNVERIFIABLE[unsupported](pdf, height)

    with pytest.raises(PdfExportError, match="Page 1:"):
        PdfSource(build((595, 842, draw)))


def _damaged() -> bytes:
    data = build((300, 200, lambda pdf, h: text(pdf, h, 40, 60, "Mario Bianchi")))
    position = data.rindex(b"startxref")
    return data[:position] + b"startxref\n12\n%%EOF\n"


def _form_field() -> bytes:
    def draw(pdf, height):
        text(pdf, height, 40, 60, "Mario Bianchi")
        pdf.acroForm.textfield(name="nome", x=40, y=height - 120, value="Mario")

    return build((300, 200, draw))


@pytest.mark.parametrize(
    ("label", "factory", "message"),
    [
        ("encrypted", lambda: build((300, 200, lambda pdf, h: text(pdf, h, 40, 60, "Mario Bianchi")), encrypt="segreta"), "intact, unlocked"),
        ("damaged", _damaged, "intact, unlocked"),
        ("form", _form_field, "forms, signatures and layers"),
        ("signature", lambda: raw_pdf(catalog="/AcroForm << /Fields [] /SigFlags 3 >>"), "forms, signatures and layers"),
        ("layers", lambda: raw_pdf(catalog="/OCProperties << /OCGs [] /D << >> >>"), "forms, signatures and layers"),
    ],
)
def test_blocks_unverifiable_documents(label: str, factory, message: str) -> None:
    with pytest.raises(PdfExportError, match=message):
        PdfSource(factory())


def test_cross_check_rejects_characters_that_the_two_readers_place_differently() -> None:
    glyph = _Glyph("M", (40, 50, 50, 62), (40, 60), 12, (0, 0, 0))
    lines = [_Line(0, (glyph,))]
    assert _match_chars(lines, [_PdfiumChar("M", (40.02, 60.01), 0)])
    for chars in ([], [_PdfiumChar("M", (41, 60), 0)], [_PdfiumChar("N", (40, 60), 0)], [_PdfiumChar("M", (40, 60), 0)] * 2):
        with pytest.raises(PdfExportError, match="reliable position"):
            _match_chars(lines, chars)


def test_rejects_replacements_that_cannot_be_placed() -> None:
    def draw(pdf, height):
        text(pdf, height, 40, 60, "AB")
        text(pdf, height, 40, 85, "CD")

    document = PdfSource(build((595, 842, draw)))
    with pytest.raises(PdfExportError, match="does not fit"):
        document.render({0: [Replacement(0, 2, "[PERSONA_123]")]})
    with pytest.raises(PdfExportError, match="no matching text position"):
        document.render({0: [Replacement(2, 5, "X")]})
    with pytest.raises(PdfExportError, match="unsupported characters"):
        document.render({0: [Replacement(0, 2, "Ä")]})


def test_removes_a_separate_logo_even_when_the_pdf_has_trailing_padding() -> None:
    def draw(pdf, height):
        image(pdf, height, (25, 20, 55, 50), (0, 0, 0))
        text(pdf, height, 25, 90, "Referente: Mario Bianchi")

    data = build((320, 240, draw)) + b"\0" * 42_000
    document = PdfSource(data)
    assert document.image_pages == (1,)
    start = document.pages[0].index("Mario Bianchi")
    result = document.render({0: [Replacement(start, start + len("Mario Bianchi"), "[PERSONA_1]")]})
    assert extract_text(BytesIO(result)).strip() == "Referente: [PERSONA_1]"
    point = (round(40 * SCALE), round(35 * SCALE))
    assert render(data).getpixel(point) == (0, 0, 0)
    assert page_image(result).getpixel(point) == (255, 255, 255)


# --------------------------------------------------------------------------- restore


def _response() -> bytes:
    def first(pdf, height):
        pdf.rect(25, height - 150, 340, 120)
        text(pdf, height, 40, 56, "Destinatario: [PERSONA_1], confermato.")
        text(pdf, height, 40, 95, "Totale: 120,00 EUR")

    return build((400, 230, first), (300, 200, lambda pdf, h: text(pdf, h, 40, 80, "Seconda pagina modificata.")))


def test_restoring_a_pdf_response_keeps_unedited_pages_and_pixels() -> None:
    data = _response()
    document = PdfRestoreSource(data)
    mark = "[PERSONA_1]"
    start = document.pages[0].index(mark)
    result = document.render({0: [Replacement(start, start + len(mark), "Anna Rosiè")]})
    assert page_sizes(result) == page_sizes(data)
    first_page = extract_text(BytesIO(result), page_numbers=[0])
    assert "Destinatario: Anna Rosiè, confermato." in first_page and mark not in first_page
    # Pages without placeholders are copied as they are, still vector text.
    assert _same(render(result, 1), render(data, 1))
    assert render_modes(result, 1) == {0}
    # The edited page is rebuilt from its pixels: outside the edited row nothing changes.
    other_area = _box((24, 80, 366, 151))
    assert _same(page_image(result).crop(other_area), render(data).crop(other_area))


def test_restoring_without_replacements_returns_the_input() -> None:
    data = _response()
    assert PdfRestoreSource(data).render({0: []}) == data


def test_export_and_restore_round_trip_through_the_image_layer() -> None:
    def draw(pdf, height):
        text(pdf, height, 40, 50, "Gentile Mario Bianchi,")
        text(pdf, height, 40, 75, "scriva a mario.bianchi@example.test per conferma.")

    source = PdfSource(build((420, 140, draw)))
    name, email = "Mario Bianchi", "mario.bianchi@example.test"
    page = source.pages[0]
    exported = source.render({0: [
        Replacement(page.index(name), page.index(name) + len(name), "[PERSONA_1]"),
        Replacement(page.index(email), page.index(email) + len(email), "[EMAIL_1]"),
    ]})
    # The AI tool adds a visible note to the masked export.
    answered = add_text(exported, 0, 40, 115, "Nota aggiunta dopo la mascheratura.")

    restoring = PdfRestoreSource(answered)
    text_layer = restoring.pages[0]
    edits = [
        Replacement(text_layer.index(mark), text_layer.index(mark) + len(mark), value)
        for mark, value in (("[PERSONA_1]", name), ("[EMAIL_1]", email))
    ]
    restored = restoring.render({0: sorted(edits, key=lambda edit: edit.start)})
    final = extract_text(BytesIO(restored))
    assert "Gentile Mario Bianchi," in final
    assert "mario.bianchi@example.test" in final
    assert "Nota aggiunta dopo la mascheratura." in final
    assert "[PERSONA_1]" not in final and "[EMAIL_1]" not in final


def test_restore_rejects_unsupported_values_and_rows() -> None:
    data = _response()
    document = PdfRestoreSource(data)
    start = document.pages[0].index("[PERSONA_1]")
    with pytest.raises(PdfExportError, match="unsupported characters"):
        document.render({0: [Replacement(start, start + 11, "Ελένη")]})
    with pytest.raises(PdfExportError, match="readable width"):
        document.render({0: [Replacement(start, start + 11, "Anna " * 60 + "Rossi")]})

    def mixed(pdf, height):
        text(pdf, height, 40, 56, "Caro ")
        text(pdf, height, 40 + stringWidth("Caro ", "Helvetica", 12), 56, "[PERSONA_1]", mode=3)

    mixed_source = PdfRestoreSource(build((300, 120, mixed)))
    start = mixed_source.pages[0].index("[PERSONA_1]")
    with pytest.raises(PdfExportError, match="mixes visible text"):
        mixed_source.render({0: [Replacement(start, start + 11, "Anna")]})

    hidden = PdfRestoreSource(build((300, 120, lambda pdf, h: text(pdf, h, 40, 56, "[PERSONA_1]", mode=3))))
    with pytest.raises(PdfExportError, match="invisible text layer"):
        hidden.render({0: [Replacement(0, 11, "Anna")]})


@pytest.mark.parametrize(
    ("factory", "message"),
    [
        (lambda: build((300, 200, lambda pdf, h: text(pdf, h, 40, 60, "[PERSONA_1]")), encrypt="segreta"), "intact, unlocked"),
        (lambda: raw_pdf(catalog="/AcroForm << /Fields [] /SigFlags 3 >>"), "digitally signed"),
    ],
)
def test_restore_rejects_locked_or_signed_pdfs(factory, message: str) -> None:
    with pytest.raises(PdfExportError, match=message):
        PdfRestoreSource(factory())


# --------------------------------------------------------------------------- passive copies


@pytest.mark.parametrize(
    ("pdf", "found"),
    [
        (raw_pdf(), None),
        (raw_pdf(catalog="/OpenAction << /S /JavaScript /JS (app.alert(1)) >>"), "active"),
        (raw_pdf(catalog="/Names << /EmbeddedFiles << /Names [] >> >>"), "names"),
        (raw_pdf(page="/Annots [6 0 R]", extra=["<< /Type /Annot /Subtype /Link /Rect [0 0 10 10] /A << /S /URI /URI (x) >> >>"]), "active"),
        # An action nested directly inside a page dictionary, not as an object of its own.
        (raw_pdf(page="/Annots [<< /Type /Annot /Subtype /Link /Rect [0 0 10 10] /A << /S /URI /URI (x) >> >>]"), "active"),
        (raw_pdf(extra=["<< /Type /Filespec /EF << /F 4 0 R >> >>"]), "active"),
    ],
)
def test_finds_active_content_anywhere_in_the_file(pdf: bytes, found: str | None) -> None:
    assert active_content(pdf) == found


def test_active_content_scan_refuses_unreadable_files() -> None:
    with pytest.raises(PdfExportError):
        active_content(b"not a pdf")
