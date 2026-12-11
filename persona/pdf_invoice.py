"""Use the labels in Italian PDF invoices to propose values for review."""

from __future__ import annotations

import re
from collections.abc import Iterator

from persona.vault import GlossaryTerm

_TAX_LABEL = re.compile(
    r"(?<!\w)(?:(?P<vat>p\.?[ \t]*iva|partita[ \t]+iva|vat)|(?P<cf>c\.?[ \t]*f\.?|codice[ \t]+fiscale))(?!\w)",
    re.IGNORECASE,
)
_ID_AFTER_LABEL = re.compile(r"[ \t]*[:.]?[ \t]*(?P<value>[A-Z0-9]{8,18})(?![\w/.,-])", re.IGNORECASE)
_STREET = re.compile(
    r"(?:via|viale|piazza|piazzale|corso|largo|vicolo|strada|località)[ \t]+[^\W\d_][\w .,'’/\-]{1,82}",
    re.IGNORECASE,
)
_POSTCODE = re.compile(r"\d{5}[ \t]+[^\W\d_][^\d:]{1,60}")
_RECIPIENT = re.compile(r"^(?:spett\.?le|destinatario|cliente|fornitore)\b[ \t]*[:.]?[ \t]*", re.IGNORECASE)
_LABELED_IBAN = re.compile(r"\biban(?:[ \t]*:[ \t]*|[ \t]+)([A-Z0-9]{8,34})(?!\w)", re.IGNORECASE)
_RECIPIENT_CODE = re.compile(r"\bcod(?:ice)?\.?[ \t]*destinatario[ \t]*:[ \t]*([A-Z0-9]{7})(?!\w)", re.IGNORECASE)
_SITE_ADDRESS = re.compile(
    r"^[ \t]*(?:immobile|cantiere)[ \t]+sito[ \t]+in[ \t]+"
    r"([^:\n]{1,60}?\b(?:via|viale|piazza|corso|strada)[ \t]+[^\d\n:;]{1,60}"
    r"(?:\n[^\d\n:;]{1,50})?[ \t]*\d{1,5}(?:[A-Z]|/[A-Z0-9]{1,5})?\.?)(?=[\n,;]|$)",
    re.IGNORECASE | re.MULTILINE,
)


def invoice_terms(text: str) -> Iterator[GlossaryTerm]:
    for match in _LABELED_IBAN.finditer(text):
        if any(char.isdigit() for char in match[1]):
            yield GlossaryTerm(match[1], "IBAN")
    for match in _RECIPIENT_CODE.finditer(text):
        yield GlossaryTerm(match[1], "ALTRO")
    for match in _SITE_ADDRESS.finditer(text):
        yield GlossaryTerm(match[1], "INDIRIZZO")
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    for index, line in enumerate(lines):
        has_identifiers = False
        for label in _TAX_LABEL.finditer(line):
            match = _ID_AFTER_LABEL.match(line, label.end())
            if match and any(char.isdigit() for char in match["value"]):
                yield GlossaryTerm(match["value"], "PIVA" if label["vat"] else "CF")
                has_identifiers = True
        if not has_identifiers or index < 3:
            continue
        company, street, city = lines[index - 3 : index]
        if not (_POSTCODE.fullmatch(city) and _STREET.fullmatch(street)):
            continue
        company = _RECIPIENT.sub("", company, count=1)
        if company and len(company) <= 100:
            yield GlossaryTerm(company, "AZIENDA")
        yield GlossaryTerm(street, "INDIRIZZO")
        yield GlossaryTerm(city, "INDIRIZZO")
