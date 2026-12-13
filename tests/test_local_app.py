import base64

import pytest

from persona import desktop, workflows
from persona.exceptions import InputError
from persona.local_app import LocalPersona, RequestError
from persona.vault import Vault


def test_local_review_round_trip_uses_existing_vault(tmp_path):
    password = "test"
    path = tmp_path / "existing.vault"
    vault = Vault.create(path, password)
    vault.placeholder_for("PERSONA", "Lucia Serra")
    vault.placeholder_for("EMAIL", "altra@example.test")
    vault.save()

    app = LocalPersona(tmp_path)
    assert app.projects()["projects"] == ["existing"]
    access = {"project": "existing", "password": password}
    source = {"text": "Lucia Serra, rispondi a lucia@example.test. Progetto Girasole."}
    draft = access | {"input": source, "extra": ["Progetto Girasole"]}
    review = app.review(draft)
    exclude = [i for i, group in enumerate(review["groups"]) if group["text"] == "Lucia Serra"]
    assert len(exclude) == 1
    with pytest.raises(RequestError, match="Analizzalo di nuovo"):
        app.mask(draft | {"review": review["review"], "input": {"text": "Un documento diverso"}})
    masked = app.mask(draft | {"review": review["review"], "exclude": exclude})
    assert masked["excluded"] == 1
    assert masked["text"] == "Lucia Serra, rispondi a [EMAIL_2]. [ALTRO_1]."

    app = LocalPersona(tmp_path)
    result = app.restore(access | {
        "input": {"name": "risposta.md", "data": base64.b64encode(b"Scrivi a [email_2]. [EMAIL_99] [EMAIL_1]").decode()},
        "sent": {"text": masked["text"]},
    })
    assert result["name"] == "risposta-ripristinata.txt"
    assert result["text"] == "Scrivi a lucia@example.test. [EMAIL_99] [EMAIL_1]"
    assert result["altered"] == [("[email_2]", "[EMAIL_2]")]
    assert result["unknown"] == ["[EMAIL_99]"]
    assert result["unexpected"] == ["[EMAIL_1]"]
    assert result["missing"] == ["[ALTRO_1]"]
    assert Vault.open(path, password).glossary == []


def test_blocked_mask_leaves_the_vault_unchanged(tmp_path, monkeypatch):
    app = LocalPersona(tmp_path)
    access = {"project": "demo", "password": "prova con frase lunga"}
    app.create(access)
    vault_file = tmp_path / "demo.vault"
    before = vault_file.read_bytes()
    draft = access | {"input": {"text": "Persona: mario@example.test"}}
    review = app.review(draft)
    real_apply = workflows.apply

    def leave_sensitive_text(analysis, vault):
        for span in analysis.spans:
            span.approved = False
        return real_apply(analysis, vault)

    monkeypatch.setattr(workflows, "apply", leave_sensitive_text)
    assert app.mask(draft | {"review": review["review"]}) == {
        "blocked": True, "leaks": ["mario@example.test"], "warnings": [],
    }
    assert vault_file.read_bytes() == before


def test_mask_rejects_written_file_that_loses_an_approved_placeholder(tmp_path, monkeypatch):
    app = LocalPersona(tmp_path)
    access = {"project": "demo", "password": "prova con frase lunga"}
    app.create(access)
    vault_file = tmp_path / "demo.vault"
    before = vault_file.read_bytes()
    draft = access | {"input": {"text": "Scrivere a contatto@example.test."}}
    review = app.review(draft)

    def drop_edited_content(self, output, edits):
        output.write_text("Testo rimasto.", encoding="utf-8")

    monkeypatch.setattr(workflows.TextDocument, "write", drop_edited_content)
    assert app.mask(draft | {"review": review["review"]}) == {
        "blocked": True, "leaks": ["[EMAIL_1]"], "warnings": [],
    }
    assert vault_file.read_bytes() == before


def test_restore_needs_the_registered_reference(tmp_path):
    app = LocalPersona(tmp_path)
    access = {"project": "demo", "password": "prova con frase lunga"}
    app.create(access)
    draft = access | {"input": {"text": "Scrivere a contatto@example.test."}}
    review = app.review(draft)
    masked = app.mask(draft | {"review": review["review"]})
    reply = access | {"input": {"text": "Contatto: [EMAIL_1]"}}
    with pytest.raises(InputError, match="export registrato"):
        app.restore(reply)
    with pytest.raises(InputError, match="export registrato"):
        app.restore(reply | {"sent": {"text": masked["text"] + " "}})
    assert app.restore(reply | {"sent": {"text": masked["text"]}})["text"] == "Contatto: contatto@example.test"


def test_new_desktop_projects_require_a_passphrase(tmp_path):
    app = LocalPersona(tmp_path)
    with pytest.raises(InputError, match="15"):
        app.create({"project": "demo", "password": "breve"})
    assert not list(tmp_path.iterdir())


def test_local_session_expires_and_can_be_revoked(tmp_path, monkeypatch):
    now = 100
    monkeypatch.setattr(desktop, "monotonic", lambda: now)
    with desktop.LocalServer(LocalPersona(tmp_path)) as server:
        headers = {"Host": server.host, "Origin": server.origin, "Authorization": f"Bearer {server.token}"}
        assert server.authorize(headers)
        now += desktop.SESSION_IDLE_SECONDS
        assert not server.authorize(headers)
    with desktop.LocalServer(LocalPersona(tmp_path)) as server:
        monkeypatch.setattr(server, "shutdown", lambda: None)
        headers = {"Host": server.host, "Origin": server.origin, "Authorization": f"Bearer {server.token}"}
        assert server.authorize(headers)
        server.close_from_request({})
        assert not server.authorize(headers)


def test_local_pdf_export_requires_review_for_the_selected_format(tmp_path, fast_kdf):
    pdf = pytest.importorskip("pymupdf")
    with pdf.open() as original:
        original.new_page().insert_text((40, 55), "Scrivi a contatto@example.test", fontsize=12)
        data = base64.b64encode(original.tobytes()).decode("ascii")
    app = LocalPersona(tmp_path)
    access = {"project": "demo", "password": "prova con frase lunga"}
    assert app.create(access)["pdfOutput"] is True
    draft = access | {"input": {"name": "documento.pdf", "data": data}}
    txt_review = app.review(draft)
    with pytest.raises(RequestError, match="Analizzalo di nuovo"):
        app.mask(draft | {"pdfOutput": True, "review": txt_review["review"]})

    draft["pdfOutput"] = True
    review = app.review(draft)
    result = app.mask(draft | {"review": review["review"]})
    assert result["name"] == "documento-mascherato.pdf"
    assert result["text"] is None and not result["warnings"]
    with pdf.open(stream=base64.b64decode(result["data"])) as exported:
        assert exported[0].get_text().strip() == "Scrivi a [EMAIL_1]"
        exported[0].insert_text((40, 100), "Nota aggiunta dopo la mascheratura.", fontsize=12)
        modified = base64.b64encode(exported.tobytes()).decode("ascii")
        rectangle = exported[0].rect

    restored = app.restore(access | {
        "input": {"name": "modificato.pdf", "data": modified},
        "sent": {"name": result["name"], "data": result["data"]},
    })
    assert restored["name"] == "risposta-ripristinata.pdf"
    assert restored["text"] is None and restored["count"] == 1
    with pdf.open(stream=base64.b64decode(restored["data"])) as output:
        assert output[0].rect == rectangle
        text = output[0].get_text()
        assert "Scrivi a contatto@example.test" in text
        assert "Nota aggiunta dopo la mascheratura." in text
        assert "[EMAIL_1]" not in text
