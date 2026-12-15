"""Cross-build the same Windows x64 ZIP from Linux, macOS or Windows."""

from __future__ import annotations

import argparse
import hashlib
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from third_party_notices import check_forbidden, notices

ROOT = Path(__file__).resolve().parents[1]
PYTHON_VERSION = "3.13.14"
RUNTIME_NAME = f"python-{PYTHON_VERSION}-embed-amd64.zip"
RUNTIME_HASH = "90b4e5b9898b72d744650524bff92377c367f44bd5fbd09e3148656c080ad907"
CORE_WHEEL_NAME = "persona_anon_core-0.1.0-cp313-cp313-win_amd64.whl"
CORE_PACKAGE_FILES = frozenset({"anon_core/__init__.py", "anon_core/detect/__init__.py"})
CORE_EXTENSIONS = frozenset({
    "anon_core/contracts", "anon_core/edits", "anon_core/engine", "anon_core/placeholders",
    "anon_core/restore", "anon_core/textnorm", "anon_core/detect/base", "anon_core/detect/columns",
    "anon_core/detect/glossary", "anon_core/detect/names", "anon_core/detect/rules",
    "anon_core/detect/validators", "anon_core/detect/vocabulary",
})



def runtime_archive(cache: Path) -> Path:
    archive = cache / RUNTIME_NAME
    if not archive.is_file():
        url = f"https://www.python.org/ftp/python/{PYTHON_VERSION}/{RUNTIME_NAME}"
        with urllib.request.urlopen(url, timeout=60) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != RUNTIME_HASH:
            raise SystemExit("Unexpected SHA-256 for the downloaded Windows runtime.")
        cache.mkdir(parents=True, exist_ok=True)
        archive.write_bytes(data)
    if hashlib.sha256(archive.read_bytes()).hexdigest() != RUNTIME_HASH:
        raise SystemExit(f"Unexpected SHA-256 for {archive}.")
    return archive


def validate_core_wheel(wheel: Path) -> None:
    if wheel.name != CORE_WHEEL_NAME or not wheel.is_file():
        raise SystemExit(f"Provide the approved Windows x64 wheel: {CORE_WHEEL_NAME}")
    suffix = ".cp313-win_amd64.pyd"
    with ZipFile(wheel) as archive:
        package_files = {name for name in archive.namelist() if name.startswith("anon_core/")}
        expected = CORE_PACKAGE_FILES | {module + suffix for module in CORE_EXTENSIONS}
        if package_files != expected:
            raise SystemExit("The core wheel contains unexpected files or is missing compiled modules.")
        for path in package_files - CORE_PACKAGE_FILES:
            with archive.open(path) as binary:
                if binary.read(2) != b"MZ":
                    raise SystemExit(f"Expected a Windows binary: {path}")
        metadata = {name for name in archive.namelist() if not name.startswith("anon_core/")}
        if any(not name.startswith("persona_anon_core-0.1.0.dist-info/") for name in metadata):
            raise SystemExit("The core wheel contains unexpected package directories.")
        if any(Path(name).suffix in {".py", ".pyc", ".pyx", ".pxd", ".c", ".cpp", ".pdb"} for name in metadata):
            raise SystemExit("The core wheel contains unexpected source or debug files.")


def build(destination: Path, cache: Path, *, core_wheel: Path, wheelhouse: Path | None) -> None:
    validate_core_wheel(core_wheel)
    with TemporaryDirectory(prefix="persona-build-") as work:
        staging = Path(work) / "Persona"
        runtime = staging / "runtime"
        runtime.mkdir(parents=True)
        with ZipFile(runtime_archive(cache)) as distribution:
            distribution.extractall(runtime)
        (runtime / "python313._pth").write_text(
            "python313.zip\n.\n../app\n../app/site-packages\n", encoding="ascii"
        )

        app = staging / "app"
        for package in ("persona", "persona_pdf"):
            shutil.copytree(ROOT / package, app / package, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        pip = [
            sys.executable, "-m", "pip", "--disable-pip-version-check", "install",
            "--no-compile", "--no-deps", "--only-binary=:all:",
            "--platform", "win_amd64", "--implementation", "cp", "--python-version", "3.13", "--abi", "cp313",
            "--target", str(app / "site-packages"),
        ]
        dependencies = [*pip, "--require-hashes", "-r", str(ROOT / "scripts" / "portable-windows.lock")]
        if wheelhouse is not None:
            dependencies.extend(["--no-index", "--find-links", str(wheelhouse)])
        subprocess.run(dependencies, check=True, cwd=ROOT)
        # Install the exact approved wheel. The core is never resolved by name from an index.
        subprocess.run([*pip, "--no-index", str(core_wheel)], check=True, cwd=ROOT)
        check_forbidden(app / "site-packages")
        # pip generates wrappers for the build host. The portable CLI uses the bundled Python.
        shutil.rmtree(app / "site-packages" / "bin", ignore_errors=True)
        shutil.rmtree(app / "site-packages" / "Scripts", ignore_errors=True)

        shutil.copytree(
            ROOT / "scripts" / "portable", staging, dirs_exist_ok=True,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        shutil.copyfile(ROOT / "LICENSE", staging / "LICENSE.txt")
        # Generated from what was actually installed; also refuses PyMuPDF/MuPDF in the payload.
        (staging / "THIRD_PARTY_NOTICES.txt").write_text(
            notices(app / "site-packages", runtime / "LICENSE.txt"), encoding="utf-8", newline="\r\n"
        )
        (staging / "Avvia Persona.cmd").write_bytes(
            b'@echo off\r\nsetlocal\r\nstart "" "%~dp0runtime\\pythonw.exe" -B "%~dp0app\\launch.pyw"\r\n'
        )
        (staging / "persona.cmd").write_bytes(
            b'@echo off\r\nsetlocal\r\n"%~dp0runtime\\python.exe" -B -m persona.cli %*\r\n'
        )
        destination.mkdir(parents=True, exist_ok=True)
        output = destination / "Persona-Windows-x64.zip"
        with ZipFile(output, "w", compression=ZIP_DEFLATED, compresslevel=8) as archive:
            for path in sorted(staging.rglob("*")):
                if path.is_file():
                    member = ZipInfo(path.relative_to(staging.parent).as_posix(), date_time=(2026, 1, 1, 0, 0, 0))
                    archive.writestr(member, path.read_bytes(), compress_type=ZIP_DEFLATED, compresslevel=8)
        with ZipFile(output) as archive:
            names = archive.namelist()
            if "Persona/THIRD_PARTY_NOTICES.txt" not in names or any(
                part.lower() in {"fitz", "pymupdf"} for name in names for part in name.split("/")
            ):
                raise SystemExit("The ZIP must carry THIRD_PARTY_NOTICES.txt and no PyMuPDF/MuPDF files.")
            bad = archive.testzip()
            if bad is not None:
                raise SystemExit(f"Corrupt ZIP member: {bad}")
        print(f"{output}  SHA-256 {hashlib.sha256(output.read_bytes()).hexdigest()}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    parser.add_argument("--cache", type=Path, default=ROOT / "build" / "portable-cache")
    parser.add_argument("--core-wheel", type=Path, required=True, help="Approved compiled CPython 3.13 Windows x64 core.")
    parser.add_argument("--wheelhouse", type=Path, help="Use cached wheels instead of PyPI.")
    args = parser.parse_args()
    build(args.out.resolve(), args.cache.resolve(), core_wheel=args.core_wheel.resolve(), wheelhouse=args.wheelhouse)


if __name__ == "__main__":
    main()
