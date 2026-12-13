"""Application operations shared by the CLI and the local HTTP adapter.

The caller supplies documents, the open vault and any staging path. It owns
review interaction, persistence and delivery of the resulting document.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from persona.documents import Document, DocxDocument, PdfExportDocument, TextDocument, XlsxDocument, open_document
from persona.edits import Edit
from persona.engine import Analysis, AnonymizeResult, Leak, analyze, apply, verify
from persona.pdf_invoice import invoice_terms
from persona.placeholders import find_placeholders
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
    approved = analysis.approved()
    result = apply(analysis, vault)
    warnings = list(document.warnings)
    rendered = None
    if staging is None:
        if not isinstance(document, TextDocument):
            raise TypeError("Office output needs a staging path.")
        rendered = document.render(result.edits)
        observed = {"text": rendered}
    else:
        document.write(staging, result.edits)
        if isinstance(document, PdfExportDocument):
            observed = document.readback(staging)
        else:
            written = open_document(staging)
            observed = {segment.id: segment.text for segment in written.segments}
            warnings = list(dict.fromkeys([*document.warnings, *written.warnings]))
            rendered = written.text if isinstance(written, TextDocument) else None
    leaks = verify(observed, vault, accepted=accepted)
    if not leaks:
        positions = {(segment, edit.start, edit.end) for segment, edits in result.edits.items() for edit in edits}
        leaks = [
            Leak(span.segment, span.start, span.end, span.text, "Approved replacement was not applied.")
            for span in approved if (span.segment, span.start, span.end) not in positions
        ]
    return MaskResult(result, leaks or _verify_written(document, result, observed), warnings, rendered)


def _verify_written(document: Document, result: AnonymizeResult, observed: Mapping[str, str]) -> list[Leak]:
    """Compare the written placeholders and labels with the plan, independently of detection."""
    leaks: list[Leak] = []
    for segment, edits in result.edits.items():
        if not edits:
            continue
        if isinstance(document, XlsxDocument) and segment.endswith(":ph") and (
            segment not in observed and result.edits.get(segment.removesuffix(":ph"))
        ):
            continue  # Editing the main string intentionally removes the obsolete phonetic guide.
        planned = Counter(ref.canonical for ref in find_placeholders(result.texts[segment]))
        written = Counter(ref.canonical for ref in find_placeholders(observed.get(segment, "")))
        for missing in planned - written:
            leaks.append(Leak(segment, 0, 0, missing, "An approved placeholder is missing from the written file."))
    if isinstance(document, XlsxDocument):
        for segment in document.structural_labels:
            if not result.edits.get(segment) and observed.get(segment) != result.texts[segment]:
                leaks.append(Leak(segment, 0, 0, result.texts[segment], "A spreadsheet label changed during the write."))
    return leaks


def restore_document(
    document: Document, vault: Vault, *, sent: Document | None = None
) -> tuple[dict[str, list[Edit]], RestoreReport]:
    expected = None if sent is None else {
        placeholder for segment in sent.segments for placeholder in placeholders_in(segment.text)
    }
    return restore_segments(document.segments, vault, expected=expected)


def restore_passive_document(
    document: Document, vault: Vault, *, expected: Collection[str],
) -> tuple[dict[str, list[Edit]], RestoreReport]:
    if isinstance(document, (DocxDocument, XlsxDocument, PdfExportDocument)):
        document.require_passive_restore()
    return restore_segments(document.segments, vault, expected=expected)
