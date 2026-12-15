"""Run Persona on fixed synthetic samples with a fresh mapping for each request."""

from __future__ import annotations

import base64
import hashlib
import io
import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from openpyxl import Workbook, load_workbook

from persona.documents import TextDocument, open_document
from persona.edits import apply_edits
from persona.engine import analyze
from persona.restore import placeholders_in
from persona.review import group_spans
from persona.vault import VaultEntry
from persona.workflows import exclude_values, mask_document, restore_document

EMAIL = """Oggetto: conferma del preventivo

Buongiorno Lucia Serra,

il preventivo per Officina Cedro S.r.l. è pronto. Per organizzare la consegna,
scrivi a lucia@example.test entro venerdì. L'importo concordato è di 820 euro.
"""
SCHEDA = """Pratica 2026/114 - Scheda cliente

Referente: Mario Rossi
Codice fiscale: RSSMRA80A01H501U
Residenza: Via dei Tigli 14, 10121 Torino
Telefono: 333 1234567
Email: mario.rossi@example.test

Azienda: Officina Cedro S.r.l.
Partita IVA: 12345678903
IBAN: IT60X0542811101000000123456

Importo del contratto: 2.400 euro, da saldare entro 30 giorni.
"""
ROWS = (
    ("Cliente", "Nome", "Email", "Importo"),
    ("Officina Cedro S.r.l.", "Lucia Serra", "lucia@example.test", 820),
    ("Studio Betulla S.r.l.", "Marco Galli", "marco@example.test", 460),
)
EXAMPLES = {
    "email": {"title": "Email con un preventivo", "format": "TXT"},
    "scheda": {"title": "Scheda cliente con codici e IBAN", "format": "TXT"},
    "excel": {"title": "Foglio Excel con clienti", "format": "XLSX"},
}


class DemoError(ValueError):
    def __init__(self, message: str, *, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Sample:
    name: str
    data: bytes


def samples() -> dict[str, Sample]:
    book = Workbook()
    sheet = book.active
    sheet.title = "Contatti"
    for row in ROWS:
        sheet.append(row)
    buffer = io.BytesIO()
    book.save(buffer)
    return {
        "email": Sample("preventivo.txt", EMAIL.encode("utf-8")),
        "scheda": Sample("scheda.txt", SCHEDA.encode("utf-8")),
        "excel": Sample("contatti.xlsx", buffer.getvalue()),
    }


class SampleMapping:
    """The core's mapping contract backed by request-local memory."""

    def __init__(self) -> None:
        self.glossary = ()
        self.allowlist = ()
        self._by_value: dict[str, VaultEntry] = {}
        self._by_ref: dict[tuple[str, int], VaultEntry] = {}
        self._counters: Counter[str] = Counter()

    @property
    def entries(self) -> tuple[VaultEntry, ...]:
        return tuple(self._by_ref.values())

    def is_allowed(self, _value: str) -> bool:
        return False

    def placeholder_for(self, kind: str, value: str, *, case_sensitive: bool = False) -> str:
        entry = self._by_value.get(value)
        if entry is None:
            self._counters[kind] += 1
            entry = VaultEntry(kind, self._counters[kind], value, case_sensitive)
            self._by_value[value] = self._by_ref[kind, entry.number] = entry
        return entry.placeholder

    def lookup(self, kind: str, number: int) -> VaultEntry | None:
        return self._by_ref.get((kind, number))


def preview(path: Path) -> dict:
    if path.suffix == ".txt":
        return {"text": path.read_text(encoding="utf-8")}
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        return {"rows": [list(row) for row in workbook.active.values]}
    finally:
        workbook.close()


def simulated_answer(expected: set[str]) -> str:
    references = sorted(expected)
    if not references:
        return "Ho ricevuto il documento e preparo il riepilogo."
    # Demonstrate two common AI edits, a change in case and one omitted reference.
    kept = references[:-1] if len(references) > 1 else references
    return "Ho ricevuto il documento. Questi sono i riferimenti da verificare: " + ", ".join(
        [kept[0].lower(), *kept[1:]]
    ) + "."


class DemoService:
    def __init__(self) -> None:
        self._samples = samples()

    def catalog(self) -> dict:
        return {"examples": [{"id": key, **example} for key, example in EXAMPLES.items()]}

    def run(self, action: str, body: dict) -> dict:
        expected_keys = {"example"} if action == "review" else {"example", "revision", "exclude"}
        if body.keys() != expected_keys:
            raise DemoError("La demo accetta solo esempi e scelte di revisione.")
        example_id = body["example"]
        if not isinstance(example_id, str) or example_id not in self._samples:
            raise DemoError("Scegli un documento di esempio.", status=404)
        sample = self._samples[example_id]
        mapping = SampleMapping()

        with TemporaryDirectory(prefix="persona-demo-") as workdir:
            source = Path(workdir) / sample.name
            source.write_bytes(sample.data)
            document = open_document(source)
            analysis = analyze(document.segments, mapping)
            groups = group_spans(analysis)
            # Hash the visible sample and groups. XLSX ZIP metadata can vary per worker.
            source_preview = preview(source)
            review_groups = [
                {"kind": g.kind, "text": g.text, "count": g.count, "contexts": g.contexts} for g in groups
            ]
            revision_data = json.dumps([example_id, source_preview, review_groups], sort_keys=True)
            revision = hashlib.sha256(revision_data.encode()).hexdigest()

            if action == "review":
                return {
                    "revision": revision,
                    "source": source_preview,
                    "warnings": document.warnings,
                    "groups": review_groups,
                }

            if not isinstance(body["revision"], str) or body["revision"] != revision:
                raise DemoError("L'esempio è cambiato. Analizzalo di nuovo.", status=409)
            excluded = body["exclude"]
            if not isinstance(excluded, list) or len(excluded) > len(groups) or any(
                type(index) is not int or not 0 <= index < len(groups) for index in excluded
            ):
                raise DemoError("Le scelte di revisione non sono valide.")
            skipped = {groups[index].text for index in excluded}
            exclude_values(analysis, skipped)
            masked_path = source.with_stem("esempio-mascherato")
            masked = mask_document(document, analysis, mapping, staging=masked_path)
            if masked.leaks:
                raise DemoError("I controlli hanno bloccato il risultato. Rivedi le scelte.", status=422)
            if action == "mask":
                return {
                    "count": sum(masked.changes.placeholders.values()),
                    "excluded": len(skipped),
                    "warnings": masked.warnings,
                    "preview": preview(masked_path),
                    "download": {
                        "name": masked_path.name,
                        "data": base64.b64encode(masked_path.read_bytes()).decode("ascii"),
                    },
                }

            sent = open_document(masked_path)
            expected = {ref for segment in sent.segments for ref in placeholders_in(segment.text)}
            answer = simulated_answer(expected)
            reply = TextDocument(source.with_name("risposta.txt"), answer, output_suffix=".txt")
            edits, report = restore_document(reply, mapping, sent=sent)
            return {
                "answer": answer,
                "text": apply_edits(answer, edits["text"]),
                "count": sum(report.restored.values()),
                "altered": report.altered,
                "missing": report.missing,
                "unknown": [*report.invented, *report.unexpected],
            }
