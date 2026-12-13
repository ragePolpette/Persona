from __future__ import annotations

import json
import re
import zipfile
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook
from typer.testing import CliRunner

from persona import cli
from persona.documents import XlsxDocument, open_document
from persona.engine import analyze, apply, verify
from persona.exceptions import InputError
from persona.restore import placeholders_in, restore_segments
from persona.vault import Vault
from tests.xlsx_fixtures import SENSITIVE, all_xml_text, build_xlsx


@pytest.fixture
def source(tmp_path: Path) -> Path:
    return build_xlsx(tmp_path / "clienti.xlsx")


def strip(placeholder: str) -> str:
    return placeholder.replace("[", "").replace("]", "")


def anonymize(source: Path, vault: Vault, out: Path) -> Path:
    document = open_document(source)
    result = apply(analyze(document.segments, vault), vault)
    document.write(out, result.edits)
    return out


def test_segments_reach_every_hiding_place(source: Path) -> None:
    ids = {s.id: s.text for s in open_document(source).segments}
    joined = "\n".join(ids.values())
    assert "Mario Rossi" in [t for i, t in ids.items() if "sharedStrings" in i]  # rich text over two runs
    assert "Contratto Giulia Marchetti" in ids.values()
    assert "ジュリア" in ids.values()  # phonetic guide
    assert "Acme S.r.l." in [t for i, t in ids.items() if i.endswith("#A2")]  # cell
    assert "Acme S.r.l." in [t for i, t in ids.items() if "workbook.xml#sheet" in i]  # sheet name
    assert any(i.endswith(":f") and "'Acme S.r.l.'!E2*2" in t for i, t in ids.items())  # formula
    assert any("comments" in i and "Chiamare Mario Rossi" in t for i, t in ids.items())
    assert any("rels" in i and "mailto:mario.rossi@example.test" in t for i, t in ids.items())  # hyperlink target
    assert "Riservato - Mario Rossi" in joined  # sheet header
    assert "Scegli Acme S.r.l." in joined  # validation prompt
    assert '"Acme S.r.l.,Beta S.p.A."' in joined  # validation list
    assert any("workbook.xml#name" in i and "Acme S.r.l." in t for i, t in ids.items())  # defined name
    assert "Referente Giulia Marchetti" in joined  # inline string
    assert "Sentire Mario Rossi" in joined  # threaded comment
    assert "Fatture Acme S.r.l." in joined  # title property


def test_nothing_sensitive_survives_anywhere_in_the_package(source: Path, vault: Vault, tmp_path: Path) -> None:
    before = all_xml_text(source)
    assert all(item in before for item in SENSITIVE)
    out = anonymize(source, vault, tmp_path / "out.xlsx")
    package = all_xml_text(out)
    for item in SENSITIVE:
        assert item not in package, f"leaked: {item!r}"
    for fragment in ("Mario", "Rossi", "Marchetti", "Acme", "Beta S.p.A.", "ジュリア"):
        assert fragment not in package, f"leaked fragment: {fragment!r}"
    assert verify({s.id: s.text for s in open_document(out).segments}, vault) == []


def test_sheet_names_and_formulas_stay_consistent_and_valid(source: Path, vault: Vault, tmp_path: Path) -> None:
    out = anonymize(source, vault, tmp_path / "out.xlsx")
    workbook = load_workbook(str(out))  # still a readable workbook
    first, second = workbook.sheetnames
    renamed = strip(vault.placeholder_for("AZIENDA", "Acme S.r.l."))
    assert first == renamed and re.fullmatch(r"AZIENDA_\d+", first)
    assert second == "Riepilogo"
    assert workbook["Riepilogo"]["B1"].value == f"='{renamed}'!E2*2"  # still points at the renamed sheet
    assert workbook.defined_names["Cliente1"].attr_text == f"'{renamed}'!$A$2"


def test_values_types_and_layout_are_preserved(source: Path, vault: Vault, tmp_path: Path) -> None:
    out = anonymize(source, vault, tmp_path / "out.xlsx")
    sheet = load_workbook(str(out)).worksheets[0]
    assert sheet["E2"].value == 12500 and sheet["F2"].value == 3384567890  # numbers stay numbers
    assert sheet["A2"].value.startswith("[AZIENDA_")
    assert sheet.column_dimensions["A"].width == 33
    assert load_workbook(str(out))["Riepilogo"]["B2"].value == "30 giorni"


def test_restore_gives_back_the_original(source: Path, vault: Vault, tmp_path: Path) -> None:
    out = anonymize(source, vault, tmp_path / "out.xlsx")
    censored = open_document(out)
    expected = set().union(*(placeholders_in(s.text) for s in censored.segments))
    edits, report = restore_segments(censored.segments, vault, expected=expected)
    restored = tmp_path / "restored.xlsx"
    censored.write(restored, edits)
    assert report.clean
    # phonetic guides of masked strings are dropped on purpose and not restored
    keep = lambda s: "docProps" not in s.id and not s.id.endswith(":ph")  # noqa: E731
    original = {s.id: s.text for s in open_document(source).segments if keep(s)}
    back = {s.id: s.text for s in open_document(restored).segments if keep(s)}
    assert back == original
    assert load_workbook(str(restored)).sheetnames == ["Acme S.r.l.", "Riepilogo"]


def test_identity_traces_are_scrubbed(source: Path, vault: Vault, tmp_path: Path) -> None:
    out = anonymize(source, vault, tmp_path / "out.xlsx")
    with zipfile.ZipFile(out) as archive:
        assert "docProps/thumbnail.jpeg" not in archive.namelist()
        assert b"thumbnail" not in archive.read("_rels/.rels")
        assert b"<author>Author</author>" in archive.read("xl/comments/comment1.xml")
        person = archive.read("xl/persons/person.xml")
        assert b'displayName="Author"' in person and b"mario" not in person
    assert load_workbook(str(out)).properties.creator in (None, "")


def test_numeric_identifiers_and_unreadable_content_are_flagged(tmp_path: Path) -> None:
    plain = open_document(build_xlsx(tmp_path / "a.xlsx"))
    assert any("numeric cell" in w and "sheet 1!F2" in w for w in plain.warnings)
    rich = open_document(build_xlsx(tmp_path / "b.xlsx", with_chart_and_drawing=True))
    assert any("chart" in w and "NOT anonymized" in w for w in rich.warnings)
    assert any("drawings" in w for w in rich.warnings)


def test_invalid_files_are_clean_errors(tmp_path: Path) -> None:
    bad = tmp_path / "bad.xlsx"
    bad.write_bytes(b"not a zip")
    with pytest.raises(InputError, match="not a valid XLSX"):
        open_document(bad)
    empty = tmp_path / "empty.xlsx"
    with zipfile.ZipFile(empty, "w") as archive:
        archive.writestr("hello.txt", "x")
    with pytest.raises(InputError, match=r"no xl/workbook\.xml"):
        XlsxDocument(empty)


def test_ai_generated_workbooks_with_inline_strings_and_mangled_placeholders(vault: Vault, tmp_path: Path) -> None:
    vault.placeholder_for("AZIENDA", "Acme S.r.l.")
    vault.placeholder_for("PERSONA", "Mario Rossi")
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "AZIENDA_1"
    ws["A1"] = "Cliente: [azienda 1]"
    ws["A2"] = r"\[PERSONA\_1\]"
    ws["A3"] = "=\"x\"&'AZIENDA_1'!A1"
    path = tmp_path / "ai.xlsx"
    wb.save(str(path))
    document = open_document(path)
    edits, report = restore_segments(document.segments, vault)
    out = tmp_path / "ai.restored.xlsx"
    document.write(out, edits)
    restored = load_workbook(str(out))
    assert restored.sheetnames == ["Acme S.r.l."]
    sheet = restored["Acme S.r.l."]
    assert sheet["A1"].value == "Cliente: Acme S.r.l."
    assert sheet["A2"].value == "Mario Rossi"
    assert sheet["A3"].value == "=\"x\"&'Acme S.r.l.'!A1"
    assert report.clean


def test_xlsx_through_the_cli(source: Path, tmp_path: Path, cli_env: Path) -> None:
    runner = CliRunner()
    assert runner.invoke(cli.app, ["init", "-p", "x"]).exit_code == 0
    blocked = runner.invoke(cli.app, ["anonymize", str(source), "-p", "x", "--json"])
    assert blocked.exit_code == 4, blocked.output
    report = json.loads(blocked.stdout)["files"][0]
    assert report["status"] == "incomplete" and "output" not in report
    assert any("numeric cell" in warning for warning in report["warning_details"])
    assert "Acme" not in blocked.stdout
    assert not list(tmp_path.glob("*.anon.xlsx"))

    done = runner.invoke(cli.app, ["anonymize", str(source), "-p", "x", "--force"])
    assert done.exit_code == 4, done.output
    assert "numeric cell" in done.output and "written because of --force" in done.output
    (anon,) = tmp_path.glob("persona-*.anon.xlsx")
    assert "Acme" not in all_xml_text(anon)
    verification = runner.invoke(cli.app, ["verify", str(anon), "-p", "x"])
    assert verification.exit_code == 4 and "INCOMPLETE" in verification.output
    back = runner.invoke(cli.app, ["restore", str(anon), "--sent", str(anon), "-p", "x"])
    assert back.exit_code == 1 and "Ripristino Office bloccato" in back.output
    assert not anon.with_suffix(".restored.xlsx").exists()


def test_rich_text_keeps_the_formatting_of_its_first_run(source: Path, vault: Vault, tmp_path: Path) -> None:
    out = anonymize(source, vault, tmp_path / "out.xlsx")
    shared = zipfile.ZipFile(out).read("xl/sharedStrings.xml").decode("utf-8")
    first = re.search(r"<si>(.*?)</si>", shared, re.S).group(1)
    assert "<b/>" in first and "[PERSONA_" in first and "Rossi" not in first


def test_columns_with_known_headers_are_masked_whole(tmp_path: Path, vault: Vault) -> None:
    from openpyxl import Workbook

    wb = Workbook()
    sheet = wb.active
    sheet.append(["Elenco iscritti"])
    sheet.append(["Nome", "Cognome", "P.IVA", "Indirizzo", "Importo", "Note"])
    sheet.append(["Zeno", "Cosini", "IT-0412-x", "Strada Bassa 4", 120, "pagato"])
    sheet.append(["Ada", "Zanardelli", "", "Contrada Alta", 90, "da sollecitare"])
    source = tmp_path / "iscritti.xlsx"
    wb.save(str(source))
    out = anonymize(source, vault, tmp_path / "out.xlsx")
    rows = [[cell.value for cell in row] for row in load_workbook(str(out)).active.iter_rows()]
    assert rows[0][0] == "Elenco iscritti"
    assert rows[1] == ["Nome", "Cognome", "P.IVA", "Indirizzo", "Importo", "Note"]
    for row in rows[2:]:
        assert row[0].startswith("[PERSONA_") and row[1].startswith("[PERSONA_") and row[3].startswith("[INDIRIZZO_")
    assert rows[2][2].startswith("[PIVA_") and rows[3][2] is None
    assert rows[2][4] == 120 and rows[2][5] == "pagato" and rows[3][5] == "da sollecitare"


def test_cached_formula_strings_join_column_detection(tmp_path: Path, vault: Vault) -> None:
    path = tmp_path / "calc.xlsx"
    workbook = Workbook()
    workbook.active["A1"] = "Nome"
    workbook.save(str(path))
    with zipfile.ZipFile(path) as source_zip:
        order = source_zip.namelist()
        entries = {name: source_zip.read(name) for name in order}
    sheet_xml = entries["xl/worksheets/sheet1.xml"].decode("utf-8").replace(
        "</sheetData>",
        '<row r="2"><c r="A2" t="str"><f>UPPER("x")</f><v>Rosario Verdi</v></c></row></sheetData>',
        1,
    )
    entries["xl/worksheets/sheet1.xml"] = sheet_xml.encode("utf-8")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as target:
        for name in order:
            target.writestr(name, entries[name])
    document = open_document(path)
    segment = next(s for s in document.segments if s.id.endswith("#A2:v"))
    assert segment.column_kind == "PERSONA"
    out = anonymize(path, vault, tmp_path / "out.xlsx")
    assert "Rosario" not in all_xml_text(out)


def test_explicit_table_context_stays_inside_its_range(tmp_path: Path, vault: Vault) -> None:
    from openpyxl import Workbook
    from openpyxl.worksheet.table import Table

    path = tmp_path / "iscritti.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet["A3"] = "Nome"
    sheet["A4"] = "Cosini"
    sheet["A5"] = "Fine elenco"
    sheet.add_table(Table(displayName="Iscritti", ref="A3:A4"))
    workbook.save(path)

    document = open_document(path)
    segments = {segment.id.rsplit("#", 1)[-1]: segment for segment in document.segments}
    assert segments["A4"].column_kind == "PERSONA"
    assert segments["A5"].column_kind is None
    output = anonymize(path, vault, tmp_path / "out.xlsx")
    assert load_workbook(output).active["A5"].value == "Fine elenco"


def test_campo_valore_form_labels_are_not_masked_as_values(tmp_path: Path, vault: Vault) -> None:
    """Regression for the quality benchmark: form labels are structure, not data.

    Before context-aware masking, labels such as "Email primaria" and
    "Telefono" were proposed as AZIENDA values, which cost precision and
    destroyed the field labels in the masked workbook.
    """
    workbook = Workbook()
    sheet = workbook.active
    rows = [
        ["Campo", "Valore"],
        ["Cliente", "Erika Lombardi"],
        ["Email primaria", "erika.lombardi@example.test"],
        ["Telefono", "+39 06 0000 0202"],
        ["Partita IVA", "12345678903"],
        ["Quantita", 750],
        ["Rif. magazzino", "MAG-00019"],
    ]
    for row in rows:
        sheet.append(row)
    source = tmp_path / "anagrafica.xlsx"
    workbook.save(str(source))

    document = open_document(source)
    analysis = analyze(document.segments, vault)
    proposed = {(span.kind, span.text) for span in analysis.spans}
    labels = {row[0] for row in rows}
    assert not {text for _, text in proposed} & labels

    out = anonymize(source, vault, tmp_path / "out.xlsx")
    masked = [[cell.value for cell in row] for row in load_workbook(str(out)).active.iter_rows()]
    assert [row[0] for row in masked] == [row[0] for row in rows]
    assert masked[1][1].startswith("[PERSONA_")
    assert masked[2][1].startswith("[EMAIL_")
    assert masked[3][1].startswith("[TELEFONO_")
    assert masked[4][1].startswith("[PIVA_")
    assert masked[5][1] == 750
    assert masked[6][1] == "MAG-00019"
