from __future__ import annotations

import functools
import getpass
import json
import os
import shutil
import sys
import tempfile
import warnings
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path
from uuid import uuid4

import typer

from persona.documents import SUPPORTED_SUFFIXES, Document, PdfExportDocument, TextDocument, decode_text, open_document
from persona.engine import Leak, verify
from persona.exceptions import InputError, PersonaError
from persona.placeholders import KINDS
from persona.project_files import projects_folder
from persona.review import run_review
from persona.vault import Vault, validate_new_password
from persona.windows import copy_path_to_clipboard
from persona.workflows import exclude_values, mask_document, restore_passive_document, review_document

app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="Anonymize a document, share it with an AI, restore what comes back.",
)
glossary_app = typer.Typer(no_args_is_help=True, help="Names to always mask in a project.")
app.add_typer(glossary_app, name="glossary")
allow_app = typer.Typer(no_args_is_help=True, help="Values that must never be masked (false positives).")
app.add_typer(allow_app, name="allow")

ProjectOption = typer.Option(None, "--project", "-p", help="Project name (vault in ~/.persona/projects).")
VaultOption = typer.Option(None, "--vault", help="Explicit vault path (overrides --project).")


def _vault_path(project: str | None, vault: Path | None) -> Path:
    if vault is not None:
        return vault
    if not project:
        raise InputError("Specify --project NAME (or --vault PATH).")
    if any(char in project for char in "/\\:\0") or project in {".", ".."}:
        raise InputError("Use a project name. Use --vault for an explicit path.")
    return projects_folder() / f"{project}.vault"


def _read_secret(prompt: str) -> str:
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            return getpass.getpass(prompt + ": ")
        except (getpass.GetPassWarning, EOFError) as exc:
            raise InputError("An interactive terminal is required to enter the vault password.") from exc


def _new_password(prompt: str) -> str:
    password = _read_secret(prompt)
    validate_new_password(password)
    if _read_secret("Confirm vault passphrase") != password:
        raise InputError("The passphrases do not match.")
    return password


def _open(project: str | None, vault: Path | None) -> Vault:
    return Vault.open(_vault_path(project, vault), _read_secret("Vault password"))


def _guard(action):
    @functools.wraps(action)
    def wrapper(*args, **kwargs):
        try:
            return action(*args, **kwargs)
        except PersonaError as exc:
            typer.secho(f"Error: {exc}", fg=typer.colors.RED, err=True)
            raise typer.Exit(code=1) from exc

    return wrapper


@app.command()
@_guard
def init(project: str | None = ProjectOption, vault: Path | None = VaultOption) -> None:
    """Create an encrypted vault for a project."""
    path = _vault_path(project, vault)
    Vault.create(path, _new_password("Vault passphrase"))
    typer.echo(f"Vault created: {path}")


@glossary_app.command("add")
@_guard
def glossary_add(
    term: str = typer.Argument(..., help="Name to always mask, e.g. 'Tessitura Valdarno S.r.l.'"),
    kind: str = typer.Option("ALTRO", "--kind", "-k", help=f"One of: {', '.join(KINDS)}"),
    alias: list[str] = typer.Option([], "--alias", "-a", help="Other ways the name is written."),
    project: str | None = ProjectOption,
    vault: Path | None = VaultOption,
) -> None:
    """Add a name (and aliases) to the project glossary."""
    opened = _open(project, vault)
    item = opened.add_glossary(term, kind.upper(), alias)
    opened.save()
    typer.echo(f"{item.kind}: {', '.join(item.all_forms)}")


@glossary_app.command("list")
@_guard
def glossary_list(project: str | None = ProjectOption, vault: Path | None = VaultOption) -> None:
    """Show the project glossary."""
    for item in _open(project, vault).glossary:
        typer.echo(f"{item.kind:10} {', '.join(item.all_forms)}")


@glossary_app.command("remove")
@_guard
def glossary_remove(
    term: str = typer.Argument(...),
    project: str | None = ProjectOption,
    vault: Path | None = VaultOption,
) -> None:
    """Remove a name from the project glossary."""
    opened = _open(project, vault)
    if not opened.remove_glossary(term):
        raise InputError(f"'{term}' is not in the glossary.")
    opened.save()
    typer.echo(f"Removed: {term}")


@allow_app.command("add")
@_guard
def allow_add(
    value: str = typer.Argument(..., help="Text that must never be masked, e.g. 'Aurora Borealis'"),
    project: str | None = ProjectOption,
    vault: Path | None = VaultOption,
) -> None:
    """Never mask this value (case/accent-insensitive)."""
    opened = _open(project, vault)
    opened.allow(value)
    opened.save()
    typer.echo(f"Allowed: {value}")


@allow_app.command("list")
@_guard
def allow_list(project: str | None = ProjectOption, vault: Path | None = VaultOption) -> None:
    """Show the values that are never masked."""
    for value in _open(project, vault).allowlist:
        typer.echo(value)


@allow_app.command("remove")
@_guard
def allow_remove(
    value: str = typer.Argument(...),
    project: str | None = ProjectOption,
    vault: Path | None = VaultOption,
) -> None:
    """Mask this value again."""
    opened = _open(project, vault)
    if not opened.disallow(value):
        raise InputError(f"'{value}' is not in the allowlist.")
    opened.save()
    typer.echo(f"No longer allowed: {value}")


@app.command()
@_guard
def rekey(project: str | None = ProjectOption, vault: Path | None = VaultOption) -> None:
    """Re-encrypt the vault with a new password (fresh salt, current KDF settings)."""
    opened = _open(project, vault)
    new_password = _new_password("New vault passphrase")
    removed = opened.rekey(new_password)
    typer.echo(f"Vault re-encrypted: {opened.path}")
    if removed:
        typer.echo(f"Removed {len(removed)} backup(s) encrypted with the old password.")


@app.command("recover")
@_guard
def recover(backup: Path = typer.Argument(..., exists=True, dir_okay=False), project: str = typer.Option(..., "-p", "--project")) -> None:
    """Recover a vault backup into a new project."""
    saved = Vault.open_backup(backup, _read_secret("Backup vault password"))
    recovered = saved.recover_to(_vault_path(project, None), _new_password("Recovered vault passphrase"))
    typer.echo(f"Recovered vault: {recovered.path}")


@dataclass(slots=True)
class FileReport:
    source: str
    status: str  # written | blocked | incomplete | dry-run | skipped | error
    output: str | None = None
    masked: int = 0
    distinct: int = 0
    leaks: int = 0
    detections: dict[str, int] = field(default_factory=dict)
    warnings: int = 0
    warning_details: list[str] = field(default_factory=list)
    error: str | None = None

    def as_json(self) -> dict:
        return {key: value for key, value in asdict(self).items() if value is not None}


_STATUS_ORDER = ("written", "dry-run", "blocked", "incomplete", "skipped", "error")
_STATUS_EXIT = {"blocked": 2, "incomplete": 4, "error": 1}


@app.command()
@_guard
def anonymize(
    path: Path | None = typer.Argument(None, exists=True, help="File, or directory of files, to anonymize."),
    out: Path | None = typer.Option(
        None, "--out", "-o", help="Default: a neutral .anon filename. A directory for a directory input."
    ),
    dry_run: bool = typer.Option(False, "--dry-run", help="Only show what would be masked."),
    force: bool = typer.Option(False, "--force", help="Write the file despite leaks or incomplete verification."),
    pdf_output: bool | None = typer.Option(
        None,
        "--pdf-output/--txt-output",
        help="PDF inputs keep a searchable PDF by default; use --txt-output to export text instead.",
    ),
    review: bool = typer.Option(False, "--review", help="Go through each detection before masking."),
    exclude: list[str] = typer.Option([], "--exclude", "-x", help="Do not mask this exact text (this time only)."),
    recursive: bool = typer.Option(False, "--recursive", "-r", help="With a directory: include subdirectories."),
    stdin: bool = typer.Option(False, "--stdin", help="Read text from standard input (written to standard output)."),
    stdout: bool = typer.Option(False, "--stdout", help="Write the anonymized text to standard output."),
    json_report: bool = typer.Option(
        False, "--json", help="Print a JSON report on standard output (counts only, never the masked values)."
    ),
    project: str | None = ProjectOption,
    vault: Path | None = VaultOption,
) -> None:
    """Mask sensitive data and re-check the result before writing the final file."""
    if stdin == (path is not None):
        raise InputError("Give either a FILE/DIRECTORY or --stdin.")
    if stdin and not _terminal_available():
        raise InputError("With --stdin, enter the vault password in an interactive terminal.")
    is_dir = path is not None and path.is_dir()
    if pdf_output and (stdin or stdout or force or (not is_dir and path.suffix.lower() != ".pdf")):
        raise InputError("--pdf-output requires a PDF file or directory and cannot be combined with --stdin, --stdout or --force.")
    if review and (stdin or json_report):
        raise InputError("--review is interactive: it cannot be combined with --stdin or --json.")
    if json_report and (stdout or (stdin and out is None)):
        raise InputError("--json uses standard output: write the text with --out instead.")
    if is_dir and stdout:
        raise InputError("--stdout works with a single text input, not a directory.")
    if recursive and not is_dir:
        raise InputError("--recursive needs a directory.")
    if review and dry_run:
        typer.secho("Warning: --review is ignored with --dry-run.", fg=typer.colors.YELLOW, err=True)
        review = False
    to_stdout = stdout or (stdin and out is None)
    say = (lambda message, err=False: None) if json_report else _say(to_stdout)
    excluded = {value.strip() for value in exclude}

    if stdin:
        text, _ = decode_text(typer.get_binary_stream("stdin").read())
        jobs: list[tuple[Path, Path | None]] = [(Path("<stdin>"), out)]
        loaded: dict[Path, Document] = {jobs[0][0]: TextDocument(jobs[0][0], text, output_suffix=".txt")}
    elif is_dir:
        jobs, loaded = _directory_jobs(path, out, recursive=recursive), {}
    else:
        jobs, loaded = [(path, out)], {}
    opened = _open(project, vault)

    reports: list[FileReport] = []
    for source, target in jobs:
        if is_dir and source.suffix.lower() not in SUPPORTED_SUFFIXES:
            reports.append(FileReport(str(source), "skipped", error=f"unsupported file type '{source.suffix}'"))
            continue
        try:
            effective_pdf_output = (
                source.suffix.lower() == ".pdf" and pdf_output is not False and not to_stdout and not force
            )
            document = loaded.get(source) or open_document(source, pdf_output=effective_pdf_output)
        except InputError as exc:
            if not is_dir:
                raise
            reports.append(FileReport(str(source), "error", error=str(exc)))
            say(f"Error in {source}: {exc}", err=True)
            continue
        if to_stdout and not isinstance(document, TextDocument):
            raise InputError("--stdout works only with text input (.txt, .md, .pdf).")
        if is_dir:
            say(f"== {source}")
        try:
            report = _anonymize_document(
                source,
                document,
                target,
                opened,
                dry_run=dry_run,
                force=force,
                review=review,
                excluded=excluded,
                to_stdout=to_stdout,
                into_directory=is_dir,
                say=say,
            )
            reports.append(report)
        except PersonaError as exc:
            if not is_dir:
                raise
            reports.append(FileReport(str(source), "error", error=str(exc)))
            say(f"Error in {source}: {exc}", err=True)

    if json_report:
        summary = {status: sum(r.status == status for r in reports) for status in _STATUS_ORDER}
        typer.echo(json.dumps({"files": [r.as_json() for r in reports], "summary": summary}, indent=2))
    elif is_dir:
        counts = ", ".join(f"{n} {status}" for status in _STATUS_ORDER if (n := sum(r.status == status for r in reports)))
        say(f"{len(reports)} file(s): {counts or 'nothing to do'}.", err=to_stdout)
    codes = {_STATUS_EXIT.get(report.status, 0) for report in reports}
    for code in (2, 4, 1):
        if code in codes:
            raise typer.Exit(code=code)


def _terminal_available() -> bool:
    """True if an interactive password prompt can reach a terminal even while stdin is a pipe."""
    if sys.stdin.isatty() or os.name == "nt":
        return True
    try:
        os.close(os.open("/dev/tty", os.O_RDONLY))
    except OSError:
        return False
    return True


def _say(to_stdout: bool):
    def say(message: str, err: bool = False) -> None:
        typer.echo(message, err=err or to_stdout)

    return say


def _directory_jobs(root: Path, out: Path | None, *, recursive: bool) -> list[tuple[Path, Path | None]]:
    """Files under `root`, skipping hidden files and earlier outputs (*.anon.*, *.restored.*)."""
    candidates = root.rglob("*") if recursive else root.glob("*")
    jobs: list[tuple[Path, Path | None]] = []
    resolved_out = out.resolve() if out is not None else None
    nested_output = resolved_out if resolved_out is not None and root.resolve() in resolved_out.parents else None
    for file in sorted(candidates):
        relative = file.relative_to(root)
        if not file.is_file() or any(part.startswith(".") for part in relative.parts):
            continue
        if file.stem.endswith((".anon", ".restored")):
            continue
        if nested_output is not None and nested_output in file.resolve().parents:
            continue
        jobs.append((file, out))
    return jobs


def _anonymize_document(
    source: Path,
    document: Document,
    target: Path | None,
    opened: Vault,
    *,
    dry_run: bool,
    force: bool,
    review: bool,
    excluded: set[str],
    to_stdout: bool,
    into_directory: bool,
    say,
) -> FileReport:
    if review:
        analysis = run_review(
            lambda: review_document(document, opened),
            opened,
            lambda prompt, default: typer.prompt(prompt, default=default, show_default=False),
            typer.echo,
        )
        opened.save()  # glossary and allowlist decisions are worth keeping even if the run fails later
    else:
        analysis = review_document(document, opened)
    exclude_values(analysis, excluded)
    report = FileReport(
        str(source), "dry-run", warnings=len(document.warnings), warning_details=list(document.warnings)
    )

    if dry_run:
        grouped: dict[tuple[str, str], list[str]] = defaultdict(list)
        for span in analysis.spans:
            if span.approved:
                grouped[(span.kind, span.text)].append(span.source)
        for (kind, value), sources in sorted(grouped.items()):
            say(f"{kind:10} x{len(sources)}  {value!r}  ({sources[0]})")
            report.detections[kind] = report.detections.get(kind, 0) + len(sources)
        say(f"{len(analysis.spans)} occurrence(s), {len(grouped)} distinct value(s). Nothing written.")
        _print_warnings(document.warnings, say)
        return report

    if not _passes_coverage_check(report, force, say):
        return report

    if to_stdout:
        masked = mask_document(document, analysis, opened)
        leaks = masked.leaks
        report.masked = sum(masked.changes.placeholders.values())
        report.distinct = len(masked.changes.placeholders)
        if not _passes_safety_check(leaks, force, say, report):
            return report
        if not leaks:
            opened.register_export(masked.text.encode("utf-8"), masked.changes.placeholders)
        opened.save()  # the mapping and reference must exist before the text leaves this process
        typer.echo(masked.text, nl=False)
        report.status = "written"
        say(f"Written to standard output  ({report.masked} masked, {report.distinct} distinct)", err=True)
    else:
        if target is None or into_directory:
            folder = target if target is not None else source.parent
            target = folder / f"persona-{uuid4().hex}.anon{document.output_suffix}"
        if isinstance(document, PdfExportDocument) and (target.suffix.lower() != ".pdf" or target.resolve() == source.resolve()):
            raise InputError("Choose a .pdf output path different from the source PDF.")
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target.parent, prefix=".persona-staging-") as workdir:
            staging = Path(workdir) / target.name
            masked = mask_document(document, analysis, opened, staging=staging)
            leaks = masked.leaks
            report.warning_details = masked.warnings
            report.warnings = len(masked.warnings)
            report.masked = sum(masked.changes.placeholders.values())
            report.distinct = len(masked.changes.placeholders)
            if not _passes_safety_check(leaks, force, say, report):
                _print_warnings(report.warning_details, say)
                return report
            if not _passes_coverage_check(report, force, say):
                return report
            if not leaks:
                opened.register_export(staging, masked.changes.placeholders)
                if masked.text is not None:
                    opened.register_export(masked.text.encode("utf-8"), masked.changes.placeholders)
            opened.save()  # the mapping and reference must exist before the file appears
            os.replace(staging, target)
        report.status, report.output = "written", str(target)
        say(f"Written: {target}  ({report.masked} masked, {report.distinct} distinct)")
    _print_warnings(report.warning_details, say)
    if report.warnings:
        report.status = "incomplete"
        say("Verification INCOMPLETE. Output written because of --force. Review it before sharing.", err=True)
    if leaks:
        say(f"Warning: {len(leaks)} leak(s) ignored because of --force.", err=True)
    return report


def _passes_coverage_check(report: FileReport, force: bool, say) -> bool:
    if not report.warnings or force:
        return True
    _print_warnings(report.warning_details, say)
    say("Verification INCOMPLETE. No output written. Review the warnings before continuing.", err=True)
    report.status = "incomplete"
    return False


def _passes_safety_check(leaks: list[Leak], force: bool, say, report: FileReport) -> bool:
    report.leaks = len(leaks)
    if not leaks or force:
        return True
    report.status = "blocked"
    say("Safety check FAILED: sensitive data still present. Nothing written.", err=True)
    for leak in leaks:
        say(f"  {leak.text!r}  ({leak.reason})", err=True)
    say("Add the names to the glossary (persona glossary add) and retry, or use --force.", err=True)
    return False


@app.command()
@_guard
def share(
    path: Path = typer.Argument(..., exists=True, dir_okay=False, help="Local file to prepare for an AI."),
    out_dir: Path | None = typer.Option(None, "--out-dir", file_okay=False, help="Folder visible to the agent."),
    copy_path: bool = typer.Option(False, "--copy-path", help="Copy only the export path to the Windows clipboard."),
    txt_output: bool = typer.Option(False, "--txt-output", help="Share a PDF as extracted text."),
    project: str | None = ProjectOption,
    vault: Path | None = VaultOption,
) -> None:
    """Prepare a verified, reversible copy and print its path."""
    if txt_output and path.suffix.lower() != ".pdf":
        raise InputError("--txt-output requires a PDF file.")
    document = open_document(path, pdf_output=path.suffix.lower() == ".pdf" and not txt_output)
    if project is None and vault is None:
        project = typer.prompt("Progetto Persona")
    opened = _open(project, vault)
    if out_dir is None:
        local_data = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share")
        out_dir = local_data / "Persona" / "AI"
    out_dir = out_dir.resolve()

    try:
        # Verification may reject the first render. Keep it out of the agent's folder.
        with tempfile.TemporaryDirectory(prefix="persona-share-") as private:
            target = Path(private) / f"persona-{uuid4().hex}.anon{document.output_suffix}"
            report = _anonymize_document(
                path, document, target, opened, dry_run=False, force=False,
                review=False, excluded=set(), to_stdout=False, into_directory=False,
                say=lambda *_args, **_kwargs: None,
            )
            if report.status != "written":
                typer.echo("Export bloccato. Apri il file in Persona per verificare le segnalazioni.", err=True)
                raise typer.Exit(code=_STATUS_EXIT[report.status])

            out_dir.mkdir(parents=True, exist_ok=True)
            export = out_dir / target.name
            with tempfile.TemporaryDirectory(dir=out_dir, prefix=".persona-publish-") as publish:
                ready = shutil.copyfile(target, Path(publish) / target.name)
                os.replace(ready, export)
    except OSError as exc:
        raise InputError("Impossibile scrivere la copia da condividere.") from exc

    typer.echo(str(export))
    if copy_path:
        copy_path_to_clipboard(export)


@app.command("verify")
@_guard
def verify_cmd(
    file: Path = typer.Argument(..., exists=True, dir_okay=False),
    project: str | None = ProjectOption,
    vault: Path | None = VaultOption,
) -> None:
    """Check a file for sensitive data before sharing it."""
    document = open_document(file)
    leaks = verify({segment.id: segment.text for segment in document.segments}, _open(project, vault))
    for leak in leaks:
        typer.echo(f"{leak.text!r}  ({leak.reason})")
    _print_warnings(document.warnings)
    if leaks:
        raise typer.Exit(code=2)
    if document.warnings:
        typer.echo("Verification INCOMPLETE. Review the warnings before sharing.", err=True)
        raise typer.Exit(code=4)
    typer.echo("No sensitive values detected in the inspected content. Review the file before sharing.")


@app.command()
@_guard
def restore(
    file: Path = typer.Argument(..., exists=True, dir_okay=False, help="The AI's output."),
    sent: Path | None = typer.Option(None, "--sent", help="Exact masked export registered in this vault."),
    out: Path | None = typer.Option(None, "--out", "-o", help="Default: <name>.restored<ext>"),
    project: str | None = ProjectOption,
    vault: Path | None = VaultOption,
) -> None:
    """Put the original values back into the AI's output."""
    opened = _open(project, vault)
    expected = opened.expected_for_export(sent or file)
    document = open_document(file, pdf_restore=True)
    edits, report = restore_passive_document(document, opened, expected=expected)
    suffix = ".txt" if isinstance(document, TextDocument) else document.output_suffix
    target = out or file.with_name(f"{file.stem}.restored{suffix}")
    if isinstance(document, TextDocument) and target.suffix.lower() != ".txt":
        raise InputError("Restored text must be written to a .txt file.")
    document.write(target, edits)
    typer.echo(f"Written: {target}  ({sum(report.restored.values())} placeholder(s) restored)")
    for raw, canonical in report.altered:
        typer.secho(f"Note: '{raw}' was altered, read as {canonical}", fg=typer.colors.YELLOW)
    for raw in report.invented:
        typer.secho(f"Warning: '{raw}' is not in the vault (invented by the AI?). Left as is.", fg=typer.colors.YELLOW)
    for raw in report.unexpected:
        typer.secho(f"Warning: '{raw}' was absent from the sent file. Left as is.", fg=typer.colors.YELLOW)
    for placeholder in report.missing:
        typer.secho(f"Warning: {placeholder} was sent but is missing from the output.", fg=typer.colors.YELLOW)
    if not report.clean:
        raise typer.Exit(code=3)


def _print_warnings(warnings: list[str], say=None) -> None:
    for warning in warnings:
        if say is None:
            typer.secho(f"Warning: {warning}", fg=typer.colors.YELLOW, err=True)
        else:
            say(f"Warning: {warning}", err=True)


def main() -> None:
    app()


if __name__ == "__main__":
    main()
