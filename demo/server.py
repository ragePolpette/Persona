"""WSGI entrypoint for the public demo. The desktop server is independent."""

from __future__ import annotations

import json
import os
from http import HTTPStatus
from wsgiref.simple_server import make_server

from demo.config import validate_origin
from demo.service import DemoError, DemoService

MAX_BODY = 2048
ROUTES = {"/api/review": "review", "/api/mask": "mask", "/api/restore": "restore"}


def create_app():
    origin = validate_origin(os.environ["PERSONA_DEMO_ORIGIN"])
    service = DemoService()

    def app(env, start_response):
        request_origin = env.get("HTTP_ORIGIN")
        method, path = env["REQUEST_METHOD"], env["PATH_INFO"]
        try:
            if path not in ROUTES and path != "/api/examples":
                raise DemoError("Pagina non disponibile.", status=404)
            if request_origin != origin:
                raise DemoError("Origine non abilitata.", status=403)
            if method == "OPTIONS":
                status, result = 204, None
            elif path == "/api/examples" and method == "GET":
                status, result = 200, service.catalog()
            elif path in ROUTES and method == "POST":
                if env.get("CONTENT_TYPE", "").split(";", 1)[0].strip().lower() != "application/json":
                    raise DemoError("Sono accettate soltanto richieste JSON.", status=415)
                length = env.get("CONTENT_LENGTH", "")
                if not length.isascii() or not length.isdigit() or len(length) > 4 or not 1 <= int(length) <= MAX_BODY:
                    raise DemoError("Dimensione della richiesta non valida.", status=413)
                body = json.loads(env["wsgi.input"].read(int(length)))
                if not isinstance(body, dict):
                    raise DemoError("Richiesta non valida.")
                status, result = 200, service.run(ROUTES[path], body)
            else:
                raise DemoError("Metodo non disponibile.", status=405)
        except DemoError as exc:
            status, result = exc.status, {"error": str(exc)}
        except (ValueError, RecursionError):
            status, result = 400, {"error": "Richiesta non valida."}
        payload = b"" if result is None else json.dumps(result, ensure_ascii=False).encode("utf-8")
        headers = [
            ("Content-Type", "application/json; charset=utf-8"),
            ("Content-Length", str(len(payload))),
            ("Cache-Control", "no-store"),
            ("Vary", "Origin"),
            ("X-Content-Type-Options", "nosniff"),
        ]
        if request_origin == origin:
            headers.extend([
                ("Access-Control-Allow-Origin", origin),
                ("Access-Control-Allow-Headers", "Content-Type"),
                ("Access-Control-Allow-Methods", "GET, POST, OPTIONS"),
            ])
        start_response(f"{status} {HTTPStatus(status).phrase}", headers)
        return [payload]

    return app


if __name__ == "__main__":
    with make_server("127.0.0.1", int(os.environ.get("PERSONA_DEMO_PORT", "8081")), create_app()) as server:
        server.serve_forever()
