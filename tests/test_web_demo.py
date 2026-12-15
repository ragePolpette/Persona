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


def test_api_accepts_only_fixed_examples_and_review_choices(api):
    status, headers, catalog = request(api, "/api/examples")
    assert status == 200
    assert {item["id"] for item in catalog["examples"]} == {"email", "excel"}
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
    page = (tmp_path / "index.html").read_text()
    assert 'src="demo.js"' in page and 'href="app.css"' in page
    assert "connect-src https://api.example.test" in page
    assert 'href="https://example.test/Persona.zip"' in page
    assert "Scarica Persona per Windows" in page
    assert "<textarea" not in page and 'type="file"' not in page and "@" not in page
    with pytest.raises(ValueError):
        build("http://api.example.test", tmp_path)


def test_pages_build_without_windows_download_points_to_source_code(tmp_path):
    build("https://api.example.test", tmp_path)
    page = (tmp_path / "index.html").read_text()
    assert "Codice sorgente e istruzioni" in page
    assert "La versione Windows non è ancora scaricabile da qui" in page
    assert 'href="https://github.com/ragePolpette/Persona"' in page
    assert "Vai al repository su GitHub" in page
    assert "Scarica Persona per Windows" not in page
    assert "Prima di dare un documento a un'AI" in page
    assert "Rivedi i dati rilevati" in page
    assert "Gli importi restano visibili per scelta" in page
    assert "Questa demo gira su un server con dati fittizi" in page
    assert "@" not in page
