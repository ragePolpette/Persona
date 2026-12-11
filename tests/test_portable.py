"""Smoke test of the extracted Windows distribution, using its own Python."""

import base64
import hashlib
import json
import os
import subprocess
from io import BytesIO
from pathlib import Path
from urllib.request import Request, urlopen
from zipfile import ZipFile

import pytest
from docx import Document
from openpyxl import Workbook, load_workbook

from scripts.portable.app import enable_pdf


def test_optional_pdf_installer_checks_hash_and_can_be_repeated(tmp_path, monkeypatch):
    with BytesIO() as buffer:
        with ZipFile(buffer, "w") as archive:
            archive.writestr("pymupdf/__init__.py", "")
        wheel = buffer.getvalue()
    monkeypatch.setattr(enable_pdf, "WHEEL_SIZE", len(wheel))
    monkeypatch.setattr(enable_pdf, "WHEEL_SHA256", hashlib.sha256(wheel).hexdigest())
    destination = tmp_path / "pdf-dependencies"
    monkeypatch.setattr(enable_pdf, "urlopen", lambda *args, **kwargs: BytesIO(b"0" * len(wheel)))
    with pytest.raises(ValueError, match="hash"):
        enable_pdf.install(destination)
    assert not destination.exists()

    monkeypatch.setattr(enable_pdf, "urlopen", lambda *args, **kwargs: BytesIO(wheel))
    enable_pdf.install(destination)
    assert (destination / "pymupdf" / "__init__.py").is_file()
    monkeypatch.setattr(enable_pdf, "urlopen", lambda *args, **kwargs: pytest.fail("Unexpected second download"))
    enable_pdf.install(destination)


@pytest.mark.skipif(
    os.name != "nt" or not os.environ.get("PERSONA_PORTABLE_ZIP"),
    reason="requires Windows and PERSONA_PORTABLE_ZIP",
)
def test_portable_zip(tmp_path):
    with ZipFile(os.environ["PERSONA_PORTABLE_ZIP"]) as archive:
        archive.extractall(tmp_path / "Cartella con spazi")
    folder = tmp_path / "Cartella con spazi" / "Persona"
    python = folder / "runtime" / "python.exe"
    password = "password di prova"
    environment = os.environ | {"PERSONA_HOME": str(tmp_path / "vaults"), "PERSONA_PASSWORD": password}
    subprocess.run(
        ["cmd.exe", "/d", "/c", "persona.cmd", "init", "-p", "prova"],
        env=environment, check=True, timeout=30, cwd=folder,
    )

    process = subprocess.Popen(
        [str(python), "-B", "-c", "from persona.desktop import main; main(launch_browser=False)"],
        env=environment, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=tmp_path,
    )
    try:
        assert process.stdout is not None
        address = process.stdout.readline().strip()
        origin, marker, token = address.partition("/#")
        assert origin.startswith("http://127.0.0.1:") and marker and token

        def post(operation, **body):
            request = Request(
                f"{origin}/api/{operation}", method="POST",
                data=json.dumps(body).encode("utf-8"),
                headers={"Content-Type": "application/json", "Origin": origin, "Authorization": f"Bearer {token}"},
            )
            with urlopen(request, timeout=20) as response:
                return json.load(response)

        def upload(path: Path):
            return {"name": path.name, "data": base64.b64encode(path.read_bytes()).decode("ascii")}

        with urlopen(origin, timeout=5) as response:
            assert b"Maschera" in response.read()
        assert post("projects")["projects"] == ["prova"]
        sources = tmp_path / "Input"
        sources.mkdir()
        email = "mario.rossi@example.test"
        for name in ("documento.txt", "documento.md"):
            (sources / name).write_text(f"Contatto: {email}", encoding="utf-8")
        document = Document()
        document.add_paragraph(f"Contatto: {email}")
        document.save(sources / "documento.docx")
        spreadsheet = Workbook()
        spreadsheet.active.append(["Email"])
        spreadsheet.active.append([email])
        spreadsheet.save(sources / "documento.xlsx")

        access = {"project": "prova", "password": password}
        sent = None
        for path in sorted(sources.iterdir()):
            input_data = access | {"input": upload(path)}
            review = post("review", **input_data)
            assert any(row["text"] == email for row in review["groups"])
            masked = post("mask", **input_data, review=review["review"], exclude=[])
            assert masked["name"].endswith(path.suffix)
            if path.suffix == ".docx":
                output = tmp_path / masked["name"]
                output.write_bytes(base64.b64decode(masked["data"]))
                assert "[EMAIL_1]" in Document(output).paragraphs[0].text
            elif path.suffix == ".xlsx":
                output = tmp_path / masked["name"]
                output.write_bytes(base64.b64decode(masked["data"]))
                assert load_workbook(output).active["A2"].value == "[EMAIL_1]"
            else:
                assert masked["text"] == "Contatto: [EMAIL_1]"
                sent = {"text": masked["text"]}

        response = upload(folder / "Esempi" / "risposta-ai.md")
        result = post("restore", **access, input=response, sent=sent)
        assert result["name"] == "risposta-ripristinata.md"
        assert email in result["text"]
        assert result["altered"] == [["[email_1]", "[EMAIL_1]"]]
        post("close")
        assert process.wait(timeout=10) == 0
    finally:
        if process.poll() is None:
            process.kill()
        process.communicate(timeout=10)
