from __future__ import annotations

import base64
import io
import json

import pytest
from openpyxl import load_workbook

from demo.build import build
from demo.server import MAX_BODY, create_app

ORIGIN = "https://demo.example.test"


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setenv("PERSONA_DEMO_ORIGIN", ORIGIN)
    return create_app()


def request(api, path, *, payload=None, raw=None, origin=ORIGIN, method=None, content_type="application/json"):
    if raw is None:
        raw = json.dumps(payload).encode() if payload is not None else b""
    env = {
        "REQUEST_METHOD": method or ("POST" if raw else "GET"),
        "PATH_INFO": path,
        "HTTP_ORIGIN": origin,
        "CONTENT_TYPE": content_type,
        "CONTENT_LENGTH": str(len(raw)),
        "wsgi.input": io.BytesIO(raw),
    }
    response = []

    def start_response(status, headers):
        response.extend([int(status.split()[0]), dict(headers)])

    data = b"".join(api(env, start_response))
    return *response, json.loads(data) if data else None


@pytest.mark.parametrize("example", ["email", "excel"])
def test_real_review_mask_and_restore(api, example):
    status, _, review = request(api, "/api/review", payload={"example": example})
    assert status == 200 and len(review["groups"]) >= 3
    skip = next(i for i, g in enumerate(review["groups"]) if g["text"] == "lucia@example.test")
    params = {"example": example, "revision": review["revision"], "exclude": [skip]}

    # A different worker can process the same review and reconstruct its mapping.
    status, _, result = request(api, "/api/mask", payload=params)
    assert status == 200 and result["count"] > 0 and result["excluded"] == 1
    assert "lucia@example.test" in str(result["preview"])
    assert "Officina Cedro S.r.l." not in str(result["preview"])
    assert "[AZIENDA_" in str(result["preview"])
    assert result["warnings"] == []
    binary = base64.b64decode(result["download"]["data"])
    if example == "excel":
        workbook = load_workbook(io.BytesIO(binary), read_only=True)
        try:
            assert workbook.active["C2"].value == "lucia@example.test"
            assert workbook.active["D2"].value == 820
            assert workbook.active["A2"].value.startswith("[AZIENDA_")
        finally:
            workbook.close()
    else:
        assert binary.decode() == result["preview"]["text"]

    status, _, restored = request(create_app(), "/api/restore", payload=params)
    assert status == 200 and restored["count"] > 0
    assert restored["altered"] and restored["missing"]
    assert restored["unknown"] == []
    assert "Officina Cedro S.r.l." in restored["text"]
    assert "lucia@example.test" not in restored["answer"]


def test_scheda_example_detects_codes_and_leaves_the_amount_visible(api):
    _, _, review = request(api, "/api/review", payload={"example": "scheda"})
    found = {(g["kind"], g["text"]) for g in review["groups"]}
    assert found == {
        ("AZIENDA", "Officina Cedro S.r.l."), ("CF", "RSSMRA80A01H501U"), ("EMAIL", "mario.rossi@example.test"),
        ("IBAN", "IT60X0542811101000000123456"), ("INDIRIZZO", "Via dei Tigli 14, 10121 Torino"),
        ("PERSONA", "Mario Rossi"), ("PIVA", "12345678903"), ("TELEFONO", "333 1234567"),
    }
    params = {"example": "scheda", "revision": review["revision"], "exclude": []}
    _, _, masked = request(api, "/api/mask", payload=params)
    text = masked["preview"]["text"]
    assert masked["count"] == 8 and "2.400 euro" in text
    for _, value in found:
        assert value not in text
    status, _, restored = request(create_app(), "/api/restore", payload=params)
    assert status == 200 and restored["unknown"] == [] and restored["count"] > 0


def test_api_accepts_only_fixed_examples_and_review_choices(api):
    status, headers, catalog = request(api, "/api/examples")
    assert status == 200
    assert [item["id"] for item in catalog["examples"]] == ["email", "scheda", "excel"]
    assert headers["Access-Control-Allow-Origin"] == ORIGIN and headers["Cache-Control"] == "no-store"
    status, headers, _ = request(api, "/api/examples", origin="https://other.example.test")
    assert status == 403 and "Access-Control-Allow-Origin" not in headers
    status, headers, _ = request(api, "/api/mask", method="OPTIONS")
    assert status == 204 and "POST" in headers["Access-Control-Allow-Methods"]
    assert request(api, "/api/projects", method="POST")[0] == 404
    assert request(api, "/api/review", payload={"example": "uploaded.txt"})[0] == 404
    assert request(api, "/api/review", payload={"example": "email", "text": "my private content"})[0] == 400
    assert request(api, "/api/review", raw=b"{}", content_type="multipart/form-data")[0] == 415
    assert request(api, "/api/review", raw=b" " * (MAX_BODY + 1))[0] == 413
    assert request(api, "/api/review", raw=b"{")[0] == 400
    _, _, review = request(api, "/api/review", payload={"example": "email"})
    params = {"example": "email", "revision": review["revision"], "exclude": []}
    assert request(api, "/api/mask", payload={**params, "revision": "stale"})[0] == 409
    assert request(api, "/api/mask", payload={**params, "exclude": [True]})[0] == 400
    assert request(api, "/api/restore", payload={**params, "answer": "my own AI answer"})[0] == 400


def test_pages_build_is_static_and_uses_project_relative_assets(tmp_path):
    build("https://api.example.test", tmp_path, "https://example.test/Persona.zip")
    assert {file.name for file in tmp_path.iterdir()} == {"index.html", "app.css", "mark.svg", "demo.css", "demo.js"}
    page = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert 'src="demo.js"' in page and 'href="app.css"' in page
    assert "connect-src https://api.example.test" in page
    assert 'href="https://example.test/Persona.zip"' in page
    assert "Portable Windows" in page and "Linux (Ubuntu 24.04)" not in page
    assert "<textarea" not in page and 'type="file"' not in page and "@" not in page
    with pytest.raises(ValueError):
        build("http://api.example.test", tmp_path)


def test_pages_build_without_windows_download_points_to_source_code(tmp_path):
    build("https://api.example.test", tmp_path)
    page = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert "Codice sorgente e istruzioni" in page
    assert "Le versioni da scaricare non sono ancora disponibili da qui" in page
    assert 'href="https://github.com/ragePolpette/Persona"' in page
    assert "Vai al repository su GitHub" in page
    assert "Portable Windows" not in page and "Linux (Ubuntu 24.04)" not in page
    assert "Vuoi usarlo sui tuoi documenti?" not in page and '<div class="cta"></div>' in page
    assert "Prima di dare un documento a un'AI" in page
    assert "Rivedi i dati rilevati" in page
    assert "Gli importi restano visibili per scelta" in page
    assert "Questa demo gira su un server pubblico e usa solo dati fittizi" in page
    assert "Codice e istruzioni sono su GitHub." in page
    assert "@" not in page


def test_pages_build_with_both_portables_and_the_reason_for_no_upload(tmp_path):
    base = "https://demo.example.test/dl"
    build("https://api.example.test", tmp_path, f"{base}/windows", f"{base}/linux")
    page = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert f'href="{base}/windows" rel="noopener">Portable Windows</a>' in page
    assert f'href="{base}/linux" rel="noopener">Linux (Ubuntu 24.04)</a>' in page
    assert "Codice sorgente e istruzioni" not in page
    assert page.count("Vuoi usarlo sui tuoi documenti?") == 1
    assert page.count('rel="noopener">Portable Windows</a>') == 2 and page.count('rel="noopener">Linux (Ubuntu 24.04)</a>') == 2
    assert page.count("Perché non posso caricare un mio documento?") == 1
    assert page.count("Non puoi caricare un tuo documento") == 2  # the explanation, and the aside
    assert "<textarea" not in page and 'type="file"' not in page and "@" not in page
    only_linux = tmp_path / "linux"
    build("https://api.example.test", only_linux, None, f"{base}/linux")
    page = (only_linux / "index.html").read_text(encoding="utf-8")
    assert "Linux (Ubuntu 24.04)" in page and "Portable Windows" not in page


@pytest.mark.parametrize("windows, linux", [("http://d.example.test/w", None), (None, "ftp://d.example.test/l"),
                                            ("https://user:pw@d.example.test/w", None), ("https:///w", None)])
def test_pages_build_rejects_unsafe_download_links(tmp_path, windows, linux):
    with pytest.raises(ValueError):
        build("https://api.example.test", tmp_path, windows, linux)
