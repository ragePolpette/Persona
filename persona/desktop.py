"""Local-only HTTP and process entry point for the portable app."""

from __future__ import annotations

import json
import secrets
import threading
import webbrowser
from collections.abc import Callable
from contextlib import suppress
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from time import monotonic

from persona.exceptions import PersonaError, VaultError, WrongPasswordError
from persona.local_app import MAX_INPUT, LocalPersona, RequestError
from persona.project_files import projects_folder

ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/mark.svg": ("mark.svg", "image/svg+xml"),
}
MAX_BODY = (MAX_INPUT * 4 // 3 + 4) * 2 + 1024 * 1024
SESSION_IDLE_SECONDS = 300
CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
    "base-uri 'none'; frame-ancestors 'none'; form-action 'none'"
)


class LocalServer(ThreadingHTTPServer):
    def __init__(self, application: LocalPersona) -> None:
        super().__init__(("127.0.0.1", 0), LocalHandler)
        self.host = f"127.0.0.1:{self.server_port}"
        self.origin = f"http://{self.host}"
        self.token = secrets.token_urlsafe(32)
        self.deadline = monotonic() + SESSION_IDLE_SECONDS
        self.session_lock = threading.Lock()
        self.operations = threading.BoundedSemaphore(2)
        self.routes: dict[str, Callable] = {
            "/api/projects": lambda _: application.projects(),
            "/api/create": application.create,
            "/api/review": application.review,
            "/api/mask": application.mask,
            "/api/restore": application.restore,
            "/api/close": self.close_from_request,
        }

    def close_from_request(self, _: dict) -> dict:
        with self.session_lock:
            if self.token is None:
                return {}
            self.token = None
        threading.Thread(target=self.shutdown, daemon=True).start()
        return {}

    def authorize(self, headers) -> bool:
        auth = headers.get("Authorization", "")
        with self.session_lock:
            if (
                self.token is None or monotonic() >= self.deadline
                or headers.get("Host") != self.host or headers.get("Origin") != self.origin
                or not auth.isascii() or not secrets.compare_digest(auth, f"Bearer {self.token}")
            ):
                return False
            self.deadline = monotonic() + SESSION_IDLE_SECONDS
            return True

    def service_actions(self) -> None:
        with self.session_lock:
            expired = monotonic() >= self.deadline
        if expired:
            self.close_from_request({})


class LocalHandler(BaseHTTPRequestHandler):
    server: LocalServer

    def setup(self) -> None:
        self.request.settimeout(8)
        super().setup()

    def log_message(self, *_: object) -> None:
        # Browser addresses, names of documents and requests never go to logs.
        pass

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, payload: dict) -> None:
        self._send(status, json.dumps(payload, ensure_ascii=True).encode("utf-8"), "application/json; charset=utf-8")

    def do_GET(self) -> None:
        if self.headers.get("Host") != self.server.host:
            self._json(HTTPStatus.FORBIDDEN, {"error": "Indirizzo locale non valido."})
            return
        asset = ASSETS.get(self.path)
        if asset is None:
            self._json(HTTPStatus.NOT_FOUND, {"error": "Pagina non disponibile."})
            return
        name, content_type = asset
        self._send(HTTPStatus.OK, (Path(__file__).with_name("web") / name).read_bytes(), content_type)

    def do_POST(self) -> None:
        if not self.server.authorize(self.headers):
            self._json(HTTPStatus.FORBIDDEN, {"error": "Sessione locale scaduta. Riapri Persona."})
            return
        route = self.server.routes.get(self.path)
        if route is None:
            self._json(HTTPStatus.NOT_FOUND, {"error": "Operazione non disponibile."})
            return
        limited = self.path != "/api/close"
        if limited and not self.server.operations.acquire(blocking=False):
            self._json(HTTPStatus.TOO_MANY_REQUESTS, {"error": "Troppe operazioni locali in corso. Riprova tra poco."})
            return
        try:
            if self.headers.get_content_type() != "application/json" or self.headers.get("Transfer-Encoding"):
                raise RequestError("Richiesta non supportata.", status=415)
            raw_length = self.headers.get("Content-Length", "")
            if not raw_length.isascii() or not raw_length.isdigit():
                raise RequestError("Dimensione della richiesta non valida.")
            length = int(raw_length)
            if not 0 < length <= MAX_BODY:
                raise RequestError("La richiesta supera il limite consentito.", status=413)
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise RequestError("Richiesta non valida.")
            result = route(data)
        except RequestError as exc:
            self._json(exc.status, {"error": str(exc)})
        except WrongPasswordError:
            self._json(HTTPStatus.UNPROCESSABLE_ENTITY, {"error": "Password errata o vault modificato."})
        except VaultError:
            self._json(HTTPStatus.UNPROCESSABLE_ENTITY, {"error": "Vault non disponibile. Controlla il progetto e riprova."})
        except PersonaError as exc:
            self._json(HTTPStatus.UNPROCESSABLE_ENTITY, {"error": str(exc)})
        except (ValueError, RecursionError):
            self._json(HTTPStatus.BAD_REQUEST, {"error": "Il file o la richiesta non sono validi."})
        except OSError:
            self._json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "Errore di accesso ai file locali."})
        else:
            if limited and not self.server.authorize(self.headers):
                self._json(HTTPStatus.FORBIDDEN, {"error": "Sessione locale scaduta. Riapri Persona."})
            else:
                self._json(HTTPStatus.OK, result)
        finally:
            if limited:
                self.server.operations.release()


def main(*, launch_browser: bool = True) -> None:
    with LocalServer(LocalPersona(projects_folder())) as server:
        url = f"{server.origin}/#{server.token}"
        if launch_browser:
            if not webbrowser.open(url):
                raise OSError("Non riesco ad aprire il browser predefinito.")
        else:
            print(url, flush=True)
        with suppress(KeyboardInterrupt):
            server.serve_forever()


if __name__ == "__main__":
    main()
