"""Filesystem boundary for the Windows app. Nothing here assumes a browser."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
from dataclasses import dataclass
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory

from persona.documents import SUPPORTED_SUFFIXES, Document, PdfExportDocument, TextDocument, decode_text, open_document
from persona.exceptions import InputError
from persona.review import group_spans
from persona.vault import Vault, validate_new_password
from persona.workflows import exclude_values, mask_document, restore_passive_document, review_document

MAX_INPUT = 20 * 1024 * 1024
_NEW_PROJECT = re.compile(r"[\w][\w .-]{0,79}", re.UNICODE)
_RESERVED_PROJECT = re.compile(r"(?:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(?:\..*)?", re.IGNORECASE)


class RequestError(InputError):
    def __init__(self, message: str, *, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True, slots=True)
class LocalInput:
    suffix: str
    data: bytes

    @classmethod
    def from_request(cls, payload: object) -> LocalInput:
        if not isinstance(payload, dict):
            raise RequestError("Inserisci del testo o scegli un file.")
        if isinstance(text := payload.get("text"), str) and text.strip():
            data = text.encode("utf-8")
            suffix = ".txt"
        elif isinstance(name := payload.get("name"), str) and isinstance(encoded := payload.get("data"), str):
            suffix = Path(name).suffix.lower()
            if suffix not in SUPPORTED_SUFFIXES:
                raise RequestError("Formato non supportato. Usa TXT, MD, DOCX, XLSX o un PDF con testo.", status=415)
            try:
                data = base64.b64decode(encoded, validate=True)
            except ValueError as exc:
                raise RequestError("Il file inviato è illeggibile.") from exc
        else:
            raise RequestError("Inserisci del testo o scegli un file.")
        if len(data) > MAX_INPUT:
            raise RequestError("Il limite per ogni documento è 20 MB.", status=413)
        return cls(suffix, data)

    def open(
        self, directory: Path, label: str, *, pdf_output: bool = False, pdf_restore: bool = False,
    ) -> Document:
        path = (directory / label).with_suffix(self.suffix)
        if self.suffix in (".txt", ".md"):
            text, bom = decode_text(self.data)
            suffix = ".txt" if pdf_restore else self.suffix
            return TextDocument(path, text, output_suffix=suffix, bom=bom)
        path.write_bytes(self.data)
        return open_document(path, pdf_output=pdf_output, pdf_restore=pdf_restore)


def _values(payload: dict, key: str, *, limit: int, width: int) -> list[str]:
    values = payload.get(key, [])
    if not isinstance(values, list) or len(values) > limit or any(
        not isinstance(value, str) or not value.strip() or len(value) > width for value in values
    ):
        raise RequestError("La selezione da rivedere non è valida.")
    return values


def _result(path: Path, text: str | None) -> dict:
    result = {"name": path.name, "text": text}
    with path.open("rb") as handle:
        prefix = handle.read(3)
        if text is None or prefix == b"\xef\xbb\xbf":
            result["data"] = base64.b64encode(prefix + handle.read()).decode("ascii")
    return result


class LocalPersona:
    def __init__(self, folder: Path) -> None:
        self.folder = folder.resolve()
        self._review_key = secrets.token_bytes(32)

    def projects(self) -> dict:
        pdf_output = find_spec("pymupdf") is not None
        portable = Path(__file__).resolve().parents[1].joinpath("enable_pdf.py").is_file()
        return {
            "projects": sorted(
                (path.stem for path in self.folder.glob("*.vault") if path.is_file() and not path.is_symlink()),
                key=str.casefold,
            ),
            "location": str(self.folder),
            "formats": [suffix[1:].upper() for suffix in SUPPORTED_SUFFIXES],
            "pdfOutput": pdf_output,
            "pdfSetup": "" if pdf_output else (
                "Per scaricare il PDF impaginato, esegui «Attiva PDF sperimentale.cmd» e riapri Persona."
                if portable else "Per scaricare il PDF impaginato, installa l’extra pdf-export e riapri Persona."
            ),
        }

    def _project(self, payload: dict, *, create: bool = False) -> tuple[Path, str]:
        project = payload.get("project")
        password = payload.get("password")
        if not isinstance(project, str) or not project or len(project) > 250 or any(
            character in project for character in '/\\:\0'
        ) or project in {".", ".."}:
            raise RequestError("Scegli un progetto.")
        if create and (
            not _NEW_PROJECT.fullmatch(project) or project.endswith((".", " ")) or _RESERVED_PROJECT.fullmatch(project)
        ):
            raise RequestError("Usa fino a 80 lettere, numeri, spazi, punti, trattini o underscore.")
        if not isinstance(password, str) or not password or len(password) > 1024:
            raise RequestError("Inserisci la password del vault.")
        path = self.folder / f"{project}.vault"
        if path.is_symlink():
            raise RequestError("Scegli un file vault nella cartella dei progetti.")
        return path, password

    def create(self, payload: dict) -> dict:
        path, password = self._project(payload, create=True)
        validate_new_password(password)
        if path.exists():
            raise RequestError("Esiste già un progetto con questo nome.", status=409)
        Vault.create(path, password)
        return self.projects()

    def review(self, payload: dict) -> dict:
        return self._mask(payload, confirm=False)

    def mask(self, payload: dict) -> dict:
        return self._mask(payload, confirm=True)

    def _mask(self, payload: dict, *, confirm: bool) -> dict:
        path, password = self._project(payload)
        source = LocalInput.from_request(payload.get("input"))
        pdf_output = payload.get("pdfOutput", False)
        if type(pdf_output) is not bool or (pdf_output and source.suffix != ".pdf"):
            raise RequestError("L’esportazione PDF richiede un documento PDF.")
        extra = _values(payload, "extra", limit=50, width=250)
        vault = Vault.open(path, password)
        with TemporaryDirectory(dir=self.folder, prefix=".persona-work-") as directory:
            workspace = Path(directory)
            document = source.open(workspace, "input", pdf_output=pdf_output)
            if confirm:
                return self._mask_result(payload, document, workspace, path, vault, source, extra)
            analysis = review_document(document, vault, extra_terms=extra)
            groups = group_spans(analysis)
            review = self._revision(path, source, extra, analysis, document.output_suffix)
            warnings = list(document.warnings)
            if isinstance(document, PdfExportDocument) and document.image_pages:
                pages = ", ".join(map(str, document.image_pages))
                warnings.append(f"Le immagini nelle seguenti pagine verranno rimosse dal PDF mascherato: {pages}.")
            return {
                "groups": [{"kind": g.kind, "text": g.text, "count": g.count, "contexts": g.contexts} for g in groups],
                "warnings": warnings,
                "review": review,
            }

    def _revision(self, path, source, extra, analysis, output_suffix) -> str:
        # Tie approval to the exact input and detection set, including location and categorisation.
        spans = [(s.segment, s.start, s.end, s.kind, s.text, s.case_sensitive) for s in analysis.spans]
        context = json.dumps([path.name, source.suffix, output_suffix, extra, spans], ensure_ascii=True).encode("ascii")
        digest = hashlib.sha256(source.data).digest()
        return hmac.digest(self._review_key, digest + context, "sha256").hex()

    def _mask_result(self, payload, document, workspace, path, vault, source, extra) -> dict:
        analysis = review_document(document, vault, extra_terms=extra)
        revision = payload.get("review")
        if not isinstance(revision, str) or not revision.isascii() or not hmac.compare_digest(
            revision, self._revision(path, source, extra, analysis, document.output_suffix)
        ):
            raise RequestError("Il progetto o il documento è cambiato. Analizzalo di nuovo.", status=409)

        # The browser sends indexes into this exact review, never edits or free-text allowances.
        groups = group_spans(analysis)
        indices = payload.get("exclude", [])
        if not isinstance(indices, list) or any(type(index) is not int or not 0 <= index < len(groups) for index in indices):
            raise RequestError("La selezione da rivedere non è valida.")
        excluded = {groups[index].text for index in indices}
        exclude_values(analysis, excluded)
        output = workspace / f"documento-mascherato{document.output_suffix}"
        masked = mask_document(document, analysis, vault, staging=output)
        if masked.leaks:
            return {
                "blocked": True,
                "leaks": list(dict.fromkeys(leak.text for leak in masked.leaks)),
                "warnings": masked.warnings,
            }
        if document.output_suffix == ".pdf" and output.stat().st_size > MAX_INPUT:
            raise RequestError("Il PDF esportato supera 20 MB. Scegli il formato TXT.", status=413)
        # Read the completed result before committing, and save the vault before returning it.
        result = _result(output, masked.text)
        vault.register_export(output, masked.changes.placeholders)
        if masked.text is not None:
            vault.register_export(masked.text.encode("utf-8"), masked.changes.placeholders)
        vault.save()
        return result | {
            "count": sum(masked.changes.placeholders.values()),
            "excluded": len(excluded),
            "warnings": masked.warnings,
        }

    def restore(self, payload: dict) -> dict:
        path, password = self._project(payload)
        source = LocalInput.from_request(payload.get("input"))
        sent = LocalInput.from_request(payload["sent"]) if payload.get("sent") is not None else source
        vault = Vault.open(path, password)
        expected = vault.expected_for_export(sent.data)
        with TemporaryDirectory(dir=self.folder, prefix=".persona-work-") as directory:
            workspace = Path(directory)
            document = source.open(workspace, "input", pdf_restore=True)
            edits, report = restore_passive_document(
                document, vault, expected=expected,
            )
            output = workspace / f"risposta-ripristinata{document.output_suffix}"
            if isinstance(document, TextDocument):
                text = document.render(edits)
                result = {"name": output.name, "text": text}
                if document.bom:
                    result["data"] = base64.b64encode(text.encode("utf-8-sig")).decode("ascii")
            else:
                document.write(output, edits)
                result = _result(output, None)
            return result | {
                "count": sum(report.restored.values()),
                "altered": report.altered,
                "unknown": report.invented,
                "unexpected": report.unexpected,
                "missing": report.missing,
                "compared": True,
                "warnings": document.warnings,
            }
