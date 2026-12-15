"""Benchmark the speed and quality of Persona's local desktop workflow."""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import math
import os
import platform
import statistics
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib.metadata import version
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from xml.etree import ElementTree
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
# Embedded CPython on Windows uses a fixed search path from python313._pth.
if str(ROOT / "benchmarks") not in sys.path:
    sys.path.insert(0, str(ROOT / "benchmarks"))

from files import DATA, PDF_EDIT, edit_pdf, input_file, output_bytes  # noqa: E402

STAGES = ("review", "mask", "restore", "total")


@dataclass(frozen=True)
class Fixture:
    name: str
    shape: str
    email_count: int
    pages: int = 0


FIXTURES = (
    Fixture("contatti.txt", "20 righe", 20),
    Fixture("condizioni.docx", "30 paragrafi + titolo", 30),
    Fixture("contatti.xlsx", "200 righe + intestazione", 200),
    Fixture("preventivo-01.pdf", "1 pag.", 8, 1),
    Fixture("preventivo-08.pdf", "8 pag.", 64, 8),
)


def inspect_document(suffix: str, data: bytes, pages: int) -> str:
    if suffix == ".txt":
        return data.decode("utf-8")
    if suffix in (".docx", ".xlsx"):
        part = "word/document.xml" if suffix == ".docx" else "xl/worksheets/sheet1.xml"
        with ZipFile(BytesIO(data)) as package:
            xml = ElementTree.fromstring(package.read(part))
            return "\n".join(node.text or "" for node in xml.iterfind(".//{*}t"))

    from pdfminer.high_level import extract_pages, extract_text
    from pdfminer.layout import LAParams

    found = sum(1 for _ in extract_pages(BytesIO(data), laparams=LAParams(all_texts=True)))
    if found != pages:
        raise ValueError(f"Expected {pages} pages, got {found}.")
    return extract_text(BytesIO(data), laparams=LAParams(all_texts=True))


def time_call(operation: Callable[[dict], dict], payload: dict) -> tuple[dict, float]:
    start = perf_counter_ns()
    result = operation(payload)
    return result, (perf_counter_ns() - start) / 1_000_000


def measure(app, fixture: Fixture, data: bytes, emails: tuple[str, ...], run_number: int) -> dict:
    project = {"project": f"benchmark-{run_number}", "password": "Synthetic benchmark vault"}
    app.create(project)
    suffix = Path(fixture.name).suffix
    payload = project | {"input": input_file(fixture.name, data), "pdfOutput": bool(fixture.pages)}
    review, review_ms = time_call(app.review, payload)
    masked, mask_ms = time_call(app.mask, payload | {"review": review["review"]})

    masked_bytes = output_bytes(masked, suffix)
    masked_text = inspect_document(suffix, masked_bytes, fixture.pages)
    if masked["count"] < fixture.email_count or any(address in masked_text for address in emails):
        raise ValueError("A synthetic email survived masking or expected replacements are missing.")

    # Simulate the edited document returned to the user. Fixture editing is outside Persona's timings.
    received = edit_pdf(masked_bytes, PDF_EDIT) if fixture.pages else masked_bytes
    restored, restore_ms = time_call(app.restore, project | {
        "input": input_file(fixture.name, received),
        "sent": input_file(fixture.name, masked_bytes),
    })
    restored_bytes = output_bytes(restored, suffix)
    restored_text = inspect_document(suffix, restored_bytes, fixture.pages)
    if restored["count"] != masked["count"] or restored["missing"] or any(
        address not in restored_text for address in emails
    ):
        raise ValueError("The restored file is missing expected values.")
    if fixture.pages and PDF_EDIT not in restored_text:
        raise ValueError("The note added after masking disappeared from the restored PDF.")

    return {
        "review": review_ms,
        "mask": mask_ms,
        "restore": restore_ms,
        "total": review_ms + mask_ms + restore_ms,
    }


def run_case(app, fixture: Fixture, iterations: int, warmups: int) -> dict:
    data = (DATA / fixture.name).read_bytes()
    emails = tuple(f"referente-{index:04}@example.test" for index in range(1, fixture.email_count + 1))
    samples = []
    for run_number in range(iterations + warmups):
        sample = measure(app, fixture, data, emails, run_number)
        if run_number >= warmups:
            samples.append(sample)

    stats = {}
    for stage in STAGES:
        values = sorted(sample[stage] for sample in samples)
        stats[stage] = {
            "p50": round(statistics.median(values), 2),
            "p95": round(values[math.ceil(0.95 * len(values)) - 1], 2),
        }
    return {
        "file": fixture.name,
        "shape": fixture.shape,
        "bytes": len(data),
        "fixture_sha256": hashlib.sha256(data).hexdigest(),
        "expected_emails": fixture.email_count,
        "latency_ms": stats,
        "samples_ms": [{stage: round(sample[stage], 3) for stage in STAGES} for sample in samples],
    }


def environment() -> dict:
    import anon_core.engine

    import persona

    try:
        cpu = next(
            line.split(":", 1)[1].strip()
            for line in Path("/proc/cpuinfo").read_text().splitlines()
            if line.startswith("model name")
        )
    except (OSError, StopIteration):
        cpu = os.environ.get("PROCESSOR_IDENTIFIER") or platform.processor() or platform.machine()

    revision = None
    if Path(persona.__file__).resolve().parent == ROOT / "persona":
        with contextlib.suppress(OSError, subprocess.CalledProcessError):
            revision = subprocess.check_output(
                ["git", "log", "-1", "--format=%H", "--", "persona", "persona_pdf"],
                cwd=ROOT, stderr=subprocess.DEVNULL, text=True,
            ).strip()

    return {
        "utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "system": platform.platform(),
        "cpu": cpu,
        "logical_cpus_reported": os.cpu_count(),
        "python": platform.python_version(),
        "persona_version": persona.__version__,
        "persona_git_commit": revision,
        "core_engine_sha256": hashlib.sha256(Path(anon_core.engine.__file__).read_bytes()).hexdigest(),
        "packages": {name: version(name) for name in (
            "persona-anon-core", "pypdfium2", "pillow", "reportlab", "pdfminer.six", "argon2-cffi", "argon2-cffi-bindings", "cryptography", "lxml",
        )},
    }


def print_table(results: list[dict]) -> None:
    print("| File | Dimensione | Byte | Email | Revisione | Mascheramento | Ripristino | Totale |")
    print("| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for case in results:
        latencies = case["latency_ms"]
        cells = [f'{latencies[stage]["p50"]:.2f} / {latencies[stage]["p95"]:.2f}' for stage in STAGES]
        print("| " + " | ".join([
            case["file"], case["shape"], str(case["bytes"]), str(case["expected_emails"]), *cells,
        ]) + " |")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", choices=("all", "speed", "quality"), default="all",
                        help="Benchmark to run (default: all).")
    parser.add_argument("--case", action="append", choices=[fixture.name for fixture in FIXTURES],
                        help="Measure the speed of this file; repeat to select multiple files.")
    parser.add_argument("--iterations", type=int, default=20, help="Timed round trips per case (default: 20).")
    parser.add_argument("--warmups", type=int, default=2, help="Untimed round trips per case (default: 2).")
    parser.add_argument("--quality-corpus", type=Path, help="Run quality against a different annotated JSON corpus.")
    parser.add_argument("--json", type=Path, help="Write metadata and raw samples to this file.")
    parser.add_argument(
        "--check",
        action="store_true",
        help="Fail unless quality is exactly 100%% and the core build is in benchmarks/core-compat.json.",
    )
    args = parser.parse_args()
    if args.iterations < 1 or args.warmups < 0:
        parser.error("--iterations must be positive and --warmups must be non-negative.")
    if args.suite == "quality" and args.case:
        parser.error("--case selects speed fixtures. Use --quality-corpus for the quality suite.")
    if args.check and args.suite == "speed":
        parser.error("--check applies to the quality suite, not to speed alone.")

    try:
        import pypdfium2  # noqa: F401 - early dependency check for the packaged app
        import reportlab  # noqa: F401

        from persona.local_app import LocalPersona
        from persona.vault import DEFAULT_PARAMS
    except ImportError as exc:
        parser.exit(2, f"{exc}\nSee benchmarks/README.md for the compiled core and benchmark dependencies.\n")

    report = {
        "environment": environment(),
        "vault_argon2id": {
            "memory_kib": DEFAULT_PARAMS.memory_cost_kib,
            "time_cost": DEFAULT_PARAMS.time_cost,
            "parallelism": DEFAULT_PARAMS.parallelism,
        },
    }
    if args.suite != "quality":
        results = []
        for fixture in FIXTURES:
            if args.case and fixture.name not in args.case:
                continue
            with TemporaryDirectory(prefix="persona-benchmark-") as directory:
                try:
                    results.append(run_case(LocalPersona(Path(directory)), fixture, args.iterations, args.warmups))
                except ValueError as exc:
                    parser.exit(1, f"{fixture.name}: {exc}\n")
        print_table(results)
        report |= {
            "iterations": args.iterations,
            "warmups": args.warmups,
            "cases": results,
        }
    if args.suite != "speed":
        from quality import CORPUS, print_quality, run_quality

        report["quality"] = run_quality(args.quality_corpus or CORPUS)
        if args.suite == "all":
            print()
        print_quality(report["quality"])
    if args.json:
        args.json.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if args.check:
        from gate import core_compat_failures, quality_failures

        failures = quality_failures(report["quality"]) + core_compat_failures(report["environment"])
        if failures:
            parser.exit(1, "Quality gate failed:\n" + "\n".join(f"- {failure}" for failure in failures) + "\n")
        print("\nQuality gate passed: 100% on the measured corpus with an approved core build.")


if __name__ == "__main__":
    main()
