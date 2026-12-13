from __future__ import annotations

from io import BytesIO

import pytest
from pdfminer.high_level import extract_text

pymupdf = pytest.importorskip("pymupdf")

from persona_pdf import PdfExportError, PdfSource, Replacement  # noqa: E402
from persona_pdf.restore import PdfRestoreSource  # noqa: E402


def test_rebuild_keeps_page_geometry_replaces_text_and_discards_original_objects() -> None:
    with pymupdf.open() as original:
        first = original.new_page(width=440, height=280)
        first.draw_rect((25, 30, 410, 110))
        first.draw_line((25, 70), (410, 70))
        first.insert_text((40, 56), "Referente: Mario", fontsize=12)
        first.insert_text((40 + pymupdf.get_text_length("Referente: Mario ", fontsize=12), 56), "Bianchi", fontsize=12, fontname="hebo")
        first.insert_text((40, 91), "Preventivo valido per 30 giorni.", fontsize=12)
        first.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(30, 80, 45, 93), "uri": "mailto:privato@example.test"})
        second = original.new_page(width=320, height=200)
        second.insert_text((30, 44), "Contatto: mario.bianchi@example.test", fontsize=12)
        original.set_metadata({"author": "Mario Bianchi"})
        original.embfile_add("private.txt", b"Documento di Mario Bianchi")
        data = original.tobytes()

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
    with pymupdf.open(stream=result) as output, pymupdf.open(stream=data) as original:
        assert [page.rect for page in output] == [page.rect for page in original]
        assert output.metadata["author"] == ""
        assert output.embfile_names() == []
        assert output[0].get_links() == []
        # Rendering outside the replacement keeps the visible row and table rule.
        area = pymupdf.Rect(24, 68, 410, 110)
        before = original[0].get_pixmap(dpi=200, clip=area, annots=False)
        after = pymupdf.Pixmap(pymupdf.csRGB, before.irect, False)
        after.copy(pymupdf.Pixmap(output, output[0].get_images()[0][0]), before.irect)
        assert after.samples == before.samples
    assert b"private.txt" not in result and b"privato@example.test" not in result


def test_visual_page_matches_the_replacement_and_has_no_raw_source_text() -> None:
    with pymupdf.open() as original:
        page = original.new_page(width=250, height=110)
        page.insert_text((40, 50), "Mario Alessandro Bianchi", fontsize=12)
        data = original.tobytes()
    source = PdfSource(data)
    result = source.render({0: [Replacement(0, len(source.pages[0]), "[PERSONA_1]")]})
    with pymupdf.open(stream=result) as output:
        page = output[0]
        assert page.get_text().strip() == "[PERSONA_1]"
        assert all(span["type"] == 3 for span in page.get_texttrace())
        # Pixels should come from the edited page, independently of the invisible search layer.
        with pymupdf.open() as expected:
            reference = expected.new_page(width=250, height=110)
            reference.insert_text((40, 50), "[PERSONA_1]", fontsize=12)
            image = pymupdf.Pixmap(output, page.get_images()[0][0])
            assert image.samples == reference.get_pixmap(dpi=200).samples


@pytest.mark.parametrize("unsupported", ["large image", "overlapping image", "annotation", "hidden text", "outlined object"])
def test_blocks_unverifiable_page_content(unsupported: str) -> None:
    with pymupdf.open() as original:
        page = original.new_page()
        page.insert_text((40, 60), "Mario Bianchi", fontsize=12)
        if unsupported in {"large image", "overlapping image"}:
            pixmap = pymupdf.Pixmap(pymupdf.csRGB, (0, 0, 2, 2), 0)
            pixmap.clear_with(255)
            box = (40, 90, 480, 550) if unsupported == "large image" else (40, 50, 100, 70)
            page.insert_image(box, pixmap=pixmap, keep_proportion=False)
        elif unsupported == "annotation":
            page.add_text_annot((40, 60), "Mario Bianchi")
        elif unsupported == "hidden text":
            page.insert_text((40, 85), "Mario Bianchi", render_mode=3)
        else:
            page.draw_circle((40, 85), 12, color=(0, 0, 0))
        data = original.tobytes()
    with pytest.raises(PdfExportError, match="Page 1:"):
        PdfSource(data)


def test_rejects_replacements_that_cannot_be_placed() -> None:
    with pymupdf.open() as original:
        page = original.new_page()
        page.insert_text((40, 60), "AB", fontsize=12)
        page.insert_text((40, 85), "CD", fontsize=12)
        document = PdfSource(original.tobytes())
    with pytest.raises(PdfExportError, match="does not fit"):
        document.render({0: [Replacement(0, 2, "[PERSONA_123]")]})
    with pytest.raises(PdfExportError, match="no matching text position"):
        document.render({0: [Replacement(2, 5, "X")]})


def test_removes_a_separate_logo_even_when_the_pdf_has_trailing_padding() -> None:
    with pymupdf.open() as original:
        page = original.new_page(width=320, height=240)
        logo = pymupdf.Pixmap(pymupdf.csRGB, (0, 0, 10, 10), 0)
        logo.clear_with(0)
        page.insert_image((25, 20, 55, 50), pixmap=logo)
        page.insert_text((25, 90), "Referente: Mario Bianchi", fontsize=12)
        before = page.get_pixmap()
        data = original.tobytes() + b"\0" * 42_000
    document = PdfSource(data)
    assert document.image_pages == (1,)
    start = document.pages[0].index("Mario Bianchi")
    result = document.render({0: [Replacement(start, start + len("Mario Bianchi"), "[PERSONA_1]")]})
    with pymupdf.open(stream=result) as output:
        assert output[0].get_text().strip() == "Referente: [PERSONA_1]"
        assert before.pixel(40, 35) == (0, 0, 0)
        assert output[0].get_pixmap().pixel(40, 35) == (255, 255, 255)


def test_restoring_a_pdf_response_preserves_unedited_graphics_and_pages() -> None:
    with pymupdf.open() as original:
        first = original.new_page(width=400, height=230)
        first.draw_rect((25, 30, 365, 150))
        first.insert_text((40, 56), "Destinatario: [PERSONA_1], confermato.", fontsize=12)
        first.insert_text((40, 95), "Totale: 120,00 EUR", fontsize=12)
        second = original.new_page(width=300, height=200)
        second.insert_text((40, 80), "Seconda pagina modificata.", fontsize=12)
        data = original.tobytes()
    document = PdfRestoreSource(data)
    mark = "[PERSONA_1]"
    start = document.pages[0].index(mark)
    result = document.render({0: [Replacement(start, start + len(mark), "Anna Rosiè")]})
    with pymupdf.open(stream=result) as output, pymupdf.open(stream=data) as input_pdf:
        assert [page.rect for page in output] == [page.rect for page in input_pdf]
        assert "Anna Rosiè" in output[0].get_text()
        assert mark not in output[0].get_text()
        assert output[1].get_pixmap().samples == input_pdf[1].get_pixmap().samples
        other_area = pymupdf.Rect(24, 80, 366, 151)
        assert output[0].get_pixmap(clip=other_area).samples == input_pdf[0].get_pixmap(clip=other_area).samples
