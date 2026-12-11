"""Application operations shared by the CLI and the local HTTP adapter.

The caller supplies documents, the open vault and any staging path. It owns
review interaction, persistence and delivery of the resulting document.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from dataclasses import dataclass
from pathlib import Path

from persona.documents import Document, PdfExportDocument, TextDocument, open_document
from persona.edits import Edit
from persona.engine import Analysis, AnonymizeResult, Leak, analyze, apply, verify
from persona.pdf_invoice import invoice_terms
from persona.restore import RestoreReport, placeholders_in, restore_segments
from persona.vault import GlossaryTerm, Vault


def review_document(
    document: Document, vault: Vault, *, extra_terms: Iterable[str] = ()
) -> Analysis:
    original = vault.glossary
    glossary = [*original, *(GlossaryTerm(term=term, kind="ALTRO") for term in extra_terms)]
    if document.path.suffix.lower() == ".pdf":
        seen = {form.casefold() for term in glossary for form in term.all_forms}
        for segment in document.segments:
            for term in invoice_terms(segment.text):
                key = term.term.casefold()
                if key not in seen:
                    glossary.append(term)
                    seen.add(key)
    vault.glossary = glossary
    try:
        return analyze(document.segments, vault)
    finally:
        vault.glossary = original


def exclude_values(analysis: Analysis, excluded: Collection[str]) -> None:
    for span in analysis.spans:
        if span.text in excluded:
            span.approved = False


@dataclass(slots=True)
class MaskResult:
    changes: AnonymizeResult
    leaks: list[Leak]
    warnings: list[str]
    text: str | None = None


def mask_document(
    document: Document, analysis: Analysis, vault: Vault, *, staging: Path | None = None
) -> MaskResult:
    accepted = {span.text for span in analysis.spans if not span.approved}
    result = apply(analysis, vault)
    if staging is None:
        if not isinstance(document, TextDocument):
            raise TypeError("Office output needs a staging path.")
        rendered = document.render(result.edits)
        return MaskResult(result, verify({"text": rendered}, vault, accepted=accepted), list(document.warnings), rendered)

    document.write(staging, result.edits)
    if isinstance(document, PdfExportDocument):
        rendered = document.readback(staging)
        return MaskResult(result, verify({"text": rendered}, vault, accepted=accepted), [])
    written = open_document(staging)
    leaks = verify({segment.id: segment.text for segment in written.segments}, vault, accepted=accepted)
    warnings = list(dict.fromkeys([*document.warnings, *written.warnings]))
    return MaskResult(result, leaks, warnings, written.text if isinstance(written, TextDocument) else None)


def restore_document(
    document: Document, vault: Vault, *, sent: Document | None = None
) -> tuple[dict[str, list[Edit]], RestoreReport]:
    expected = None if sent is None else {
        placeholder for segment in sent.segments for placeholder in placeholders_in(segment.text)
    }
    return restore_segments(document.segments, vault, expected=expected)
