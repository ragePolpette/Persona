"""Score the desktop workflow against independently annotated synthetic documents."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections import Counter
from collections.abc import Callable
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from files import DATA, PDF_EDIT, edit_pdf, input_file, output_bytes
from lxml import etree as ET

from persona.exceptions import InputError
from persona.local_app import LocalPersona

CORPUS = DATA / "quality.json"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"
DOCX_PART = "word/document.xml"
XLSX_PART = "xl/worksheets/sheet1.xml"


def normal(value: str) -> str:
    return " ".join(unicodedata.normalize("NFC", value).split())


def line(label: str, value: str | int | float) -> str:
    return f"{label}: {value}" if label else str(value)


def document_xml(template: str, part: str, update: Callable[[ET._Element], None]) -> bytes:
    output = BytesIO()
    with ZipFile(DATA / template) as source, ZipFile(output, "w", ZIP_DEFLATED) as target:
        for item in source.infolist():
            contents = source.read(item)
            if item.filename == part:
                root = ET.fromstring(contents)
                update(root)
                contents = ET.tostring(root, encoding="utf-8", xml_declaration=True)
            target.writestr(item, contents)
    return output.getvalue()


def make_docx(fields: list[list]) -> bytes:
    def replace_body(root: ET._Element) -> None:
        body = root.find(f"{W}body")
        for node in list(body):
            if node.tag != f"{W}sectPr":
                body.remove(node)
        for index, (label, value, *kind) in enumerate(fields):
            paragraph = ET.Element(f"{W}p")
            body.insert(index, paragraph)
            first, space, rest = str(value).partition(" ")
            chunks = (line(label, first) + space, rest) if kind and rest else (line(label, value),)
            for chunk in chunks:
                run = ET.SubElement(paragraph, f"{W}r")
                ET.SubElement(run, f"{W}t", {XML_SPACE: "preserve"}).text = chunk

    return document_xml("condizioni.docx", DOCX_PART, replace_body)


def make_xlsx(fields: list[list]) -> bytes:
    rows = [("Campo", "Valore"), *((label, value) for label, value, *_ in fields)]

    def replace_sheet(root: ET._Element) -> None:
        root.find(f"{S}dimension").set("ref", f"A1:B{len(rows)}")
        sheet = root.find(f"{S}sheetData")
        sheet.clear()
        for index, row in enumerate(rows, start=1):
            xml_row = ET.SubElement(sheet, f"{S}row", r=str(index))
            for column, value in zip("AB", row, strict=True):
                cell = ET.SubElement(xml_row, f"{S}c", r=f"{column}{index}")
                if isinstance(value, str):
                    cell.set("t", "inlineStr")
                    ET.SubElement(ET.SubElement(cell, f"{S}is"), f"{S}t").text = value
                else:
                    ET.SubElement(cell, f"{S}v").text = str(value)

    return document_xml("contatti.xlsx", XLSX_PART, replace_sheet)


def _base_font_text(value: str) -> str:
    # The base-14 Helvetica cannot draw characters outside WinAnsi, such as a combining accent:
    # they appear as a middle dot, exactly as with the PyMuPDF generator used before.
    return "".join(char if char.encode("cp1252", "ignore") else "\u00b7" for char in value)


def make_pdf(lines: list[str], *, scan: bool) -> bytes:
    import pypdfium2 as pdfium
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    width, height = 595, 842
    output = BytesIO()
    pdf = canvas.Canvas(output, pagesize=(width, height), invariant=1)
    for index, value in enumerate(lines):
        pdf.setFont("Helvetica", 11)
        pdf.drawString(48, height - (65 + index * 22), _base_font_text(value))
    pdf.showPage()
    pdf.save()
    if not scan:
        return output.getvalue()
    document = pdfium.PdfDocument(output.getvalue())
    try:
        page = document[0]
        image = page.render(scale=1, rev_byteorder=True).to_pil().convert("RGB")
    finally:
        document.close()
    scanned = BytesIO()
    pdf = canvas.Canvas(scanned, pagesize=(width, height), invariant=1)
    pdf.drawImage(ImageReader(image), 0, 0, width=width, height=height)
    pdf.showPage()
    pdf.save()
    return scanned.getvalue()


def make_document(fixture: dict) -> bytes:
    file_format = fixture["format"]
    fields = fixture["fields"]
    if file_format == "docx":
        return make_docx(fields)
    if file_format == "xlsx":
        return make_xlsx(fields)
    lines = [line(label, value) for label, value, *_ in fields]
    if file_format == "pdf":
        return make_pdf(lines, scan=fixture.get("policy") == "reject_scan")
    if file_format in {"txt", "md"}:
        return ("\n".join(lines) + "\n").encode()
    raise ValueError(f"Unknown fixture format: {file_format}")


def pdf_lines(data: bytes) -> list[str]:
    """Text lines of a single-page PDF, top to bottom and left to right."""
    from pdfminer.high_level import extract_pages
    from pdfminer.layout import LAParams, LTContainer, LTTextLineHorizontal

    pages = list(extract_pages(BytesIO(data), laparams=LAParams(all_texts=True)))
    if len(pages) != 1:
        raise ValueError("Expected a single-page PDF.")

    def walk(item):
        for child in item:
            if isinstance(child, LTTextLineHorizontal):
                yield child
            elif isinstance(child, LTContainer):
                yield from walk(child)

    found = sorted(walk(pages[0]), key=lambda line: (-round(line.y0, 1), line.x0))
    return [line.get_text().rstrip("\n") for line in found]


def read_lines(file_format: str, data: bytes) -> tuple[str, ...]:
    if file_format == "pdf":
        lines = pdf_lines(data)
    elif file_format == "docx":
        with ZipFile(BytesIO(data)) as package:
            root = ET.fromstring(package.read(DOCX_PART))
        lines = ["".join(node.text or "" for node in p.iter(f"{W}t")) for p in root.iter(f"{W}p")]
    elif file_format == "xlsx":
        with ZipFile(BytesIO(data)) as package:
            root = ET.fromstring(package.read(XLSX_PART))
        lines = [
            " | ".join(node.text or "" for node in row.iter() if node.tag in {f"{S}t", f"{S}v"})
            for row in root.iter(f"{S}row")
        ]
    else:
        lines = data.decode("utf-8").splitlines()
    return tuple(value for value in map(normal, lines) if value)


def counts(values: Counter[tuple[str, str]]) -> list[dict]:
    return [{"kind": kind, "value": value, "count": n} for (kind, value), n in sorted(values.items())]


def read_fields(file_format: str, fields: list[list], lines: tuple[str, ...]) -> list[tuple[str, str]]:
    if file_format == "xlsx":
        lines = lines[1:]  # The title row has no gold annotation.
    if len(lines) != len(fields):
        raise ValueError(f"Expected {len(fields)} rows, got {len(lines)}.")
    separator = " | " if file_format == "xlsx" else ": "
    values = []
    for row, (label, *_) in zip(lines, fields, strict=True):
        before, delimiter, after = row.partition(separator)
        values.append((before, after) if label and delimiter else ("", row))
    return values


def grade_output(file_format: str, fields: list[list], masked_lines: tuple[str, ...]) -> dict:
    residual: Counter[tuple[str, str]] = Counter()
    incomplete: Counter[tuple[str, str]] = Counter()
    controls = controls_preserved = labels = labels_preserved = annotated = 0
    for (label, value, *kind), (actual_label, actual_value) in zip(
        fields, read_fields(file_format, fields, masked_lines), strict=True,
    ):
        value = normal(str(value))
        if label:
            labels += 1
            labels_preserved += normal(label) == actual_label
        if kind:
            annotated += 1
            key = kind[0], value
            if value in actual_value:
                residual[key] += 1
            if not re.fullmatch(rf"\[{re.escape(kind[0])}_\d+\]", actual_value):
                incomplete[key] += 1
        else:
            controls += 1
            controls_preserved += value == actual_value
    return {
        "residual": counts(residual),
        "incomplete_or_wrong_kind": counts(incomplete),
        "annotated_occurrences": annotated,
        "controls_preserved": controls_preserved,
        "controls": controls,
        "labels_preserved": labels_preserved,
        "labels": labels,
    }


def judge(app: LocalPersona, fixture: dict) -> dict:
    file_format = fixture["format"]
    suffix = f".{file_format}"
    name = fixture["id"] + suffix
    data = make_document(fixture)
    policy = fixture.get("policy")
    project = {"project": fixture["id"], "password": "Synthetic benchmark vault"}
    app.create(project)
    payload = project | {"input": input_file(name, data), "pdfOutput": file_format == "pdf"}
    result = {"id": fixture["id"], "format": file_format}

    if policy == "reject_scan":
        try:
            app.review(payload)
        except InputError as exc:
            return result | {"policy": policy, "passed": "Scans, large images" in str(exc), "observed": str(exc)}
        return result | {"policy": policy, "passed": False, "observed": "Review accepted the scan."}

    fields = fixture["fields"]
    source_lines = read_lines(file_format, data)
    if read_fields(file_format, fields, source_lines) != [(normal(label), normal(str(value))) for label, value, *_ in fields]:
        raise ValueError(f"Fixture {name} has unexpected input content.")
    expected: Counter[tuple[str, str]] = Counter(
        (kind[0], normal(str(value))) for _, value, *kind in fields if kind
    )

    detected: Counter[tuple[str, str]] = Counter()
    result |= {"status": "ok", "round_trip": False}
    try:
        review = app.review(payload)
        result["warnings"] = review["warnings"]
        if policy == "warn_numeric":
            warnings = [warning for warning in review["warnings"] if "numeric cell" in warning]
            return {"id": fixture["id"], "format": file_format, "policy": policy,
                    "passed": bool(warnings), "observed": warnings}

        for group in review["groups"]:
            detected[group["kind"], normal(group["text"])] += group["count"]
        masked = app.mask(payload | {"review": review["review"]})
        if masked.get("blocked"):
            result |= {"status": "blocked", "diagnostic": masked["leaks"]}
        else:
            masked_bytes = output_bytes(masked, suffix)
            masked_lines = read_lines(file_format, masked_bytes)
            result["output"] = grade_output(file_format, fields, masked_lines)
            edited = edit_pdf(masked_bytes, PDF_EDIT) if file_format == "pdf" else masked_bytes
            restored = app.restore(project | {"input": input_file(name, edited),
                                              "sent": input_file(name, masked_bytes)})
            restored_suffix = ".txt" if file_format == "md" else suffix
            restored_lines = read_lines(file_format, output_bytes(restored, restored_suffix))
            target = source_lines + ((PDF_EDIT,) if file_format == "pdf" else ())
            result["round_trip"] = restored_lines == target and not restored["missing"]
            if not result["round_trip"]:
                result["round_trip_difference"] = {
                    "expected": target, "actual": restored_lines, "missing_placeholders": restored["missing"],
                }
    except (InputError, ValueError) as exc:
        if policy:
            return {"id": fixture["id"], "format": file_format, "policy": policy,
                    "passed": False, "observed": str(exc)}
        result |= {"status": "error", "diagnostic": str(exc)}

    return result | {"matched": counts(expected & detected), "missed": counts(expected - detected),
                     "unexpected": counts(detected - expected)}


def rate(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


def detection_summary(cases: list[dict]) -> dict:
    groups = {
        key: Counter(row["kind"] for case in cases for row in case[key] for _ in range(row["count"]))
        for key in ("matched", "missed", "unexpected")
    }

    def metrics(exact: int, missed: int, unexpected: int) -> dict:
        return {
            "tp": exact, "fn": missed, "fp": unexpected,
            "precision": rate(exact, exact + unexpected),
            "recall": rate(exact, exact + missed),
            "f1": rate(2 * exact, 2 * exact + missed + unexpected),
        }

    kinds = sorted({kind for group in groups.values() for kind in group})
    return {
        "overall": metrics(*(group.total() for group in groups.values())),
        "by_kind": {kind: metrics(*(group[kind] for group in groups.values())) for kind in kinds},
    }


def run_quality(corpus_path: Path = CORPUS) -> dict:
    corpus = corpus_path.read_bytes()
    fixtures = json.loads(corpus)
    with TemporaryDirectory(prefix="persona-quality-") as directory:
        app = LocalPersona(Path(directory))
        results = [judge(app, fixture) for fixture in fixtures]
    cases = [result for result in results if "policy" not in result]
    policies = [result for result in results if "policy" in result]
    outputs = [case["output"] for case in cases if "output" in case]
    return {
        "corpus_sha256": hashlib.sha256(corpus).hexdigest(),
        "detection": detection_summary(cases),
        "workflow": {
            "documents": len(cases),
            "masked_outputs": len(outputs),
            "annotated_occurrences_in_outputs": sum(output["annotated_occurrences"] for output in outputs),
            "intact_residual_occurrences": sum(row["count"] for output in outputs for row in output["residual"]),
            "incomplete_or_wrong_kind_occurrences": sum(
                row["count"] for output in outputs for row in output["incomplete_or_wrong_kind"]
            ),
            "control_occurrences_in_outputs": sum(output["controls"] for output in outputs),
            "control_occurrences_preserved": sum(output["controls_preserved"] for output in outputs),
            "field_labels_in_outputs": sum(output["labels"] for output in outputs),
            "field_labels_preserved": sum(output["labels_preserved"] for output in outputs),
            "exact_text_round_trips": sum(case["round_trip"] for case in cases),
        },
        "cases": cases,
        "policies": policies,
    }


def print_quality(report: dict) -> None:
    detection = report["detection"]
    print("| Categoria | Esatti | Mancati | In più | Precisione | Recall | F1 |")
    print("| --- | ---: | ---: | ---: | ---: | ---: | ---: |")
    for kind, row in {"Totale": detection["overall"], **detection["by_kind"]}.items():
        scores = [f"{row[key]:.1%}" if row[key] is not None else "—" for key in ("precision", "recall", "f1")]
        print(f"| {kind} | {row['tp']} | {row['fn']} | {row['fp']} | " + " | ".join(scores) + " |")
    workflow = report["workflow"]
    print(f"\n- {workflow['masked_outputs']}/{workflow['documents']} file mascherati.")
    print(f"- {workflow['intact_residual_occurrences']}/{workflow['annotated_occurrences_in_outputs']}"
          " occorrenze sensibili ancora integre.")
    print(f"- {workflow['incomplete_or_wrong_kind_occurrences']}/{workflow['annotated_occurrences_in_outputs']}"
          " occorrenze prive di sostituzione integrale del tipo atteso.")
    print(f"- {workflow['control_occurrences_preserved']}/{workflow['control_occurrences_in_outputs']}"
          " valori di controllo conservati.")
    print(f"- {workflow['field_labels_preserved']}/{workflow['field_labels_in_outputs']} etichette dei campi conservate.")
    print(f"- {workflow['exact_text_round_trips']}/{workflow['documents']} file con testo ripristinato come atteso.")
    for policy in report["policies"]:
        status = "superata" if policy["passed"] else "fallita"
        print(f"- Prova `{policy['id']}` {status}.")
