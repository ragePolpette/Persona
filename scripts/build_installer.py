"""Build the per-user Windows installer with Inno Setup."""

from __future__ import annotations

import argparse
import subprocess
import tomllib
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from build_portable import ROOT, build


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iscc", type=Path, required=True, help="Path to ISCC.exe from Inno Setup 6.3 or later.")
    parser.add_argument("--core-wheel", type=Path, required=True, help="Approved compiled CPython 3.13 Windows x64 core.")
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    parser.add_argument("--cache", type=Path, default=ROOT / "build" / "portable-cache")
    parser.add_argument("--wheelhouse", type=Path, help="Use cached wheels instead of PyPI.")
    args = parser.parse_args()
    compiler = args.iscc.resolve()
    if not compiler.is_file():
        parser.error(f"Inno Setup compiler not found: {compiler}")
    output = args.out.resolve()
    output.mkdir(parents=True, exist_ok=True)
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    wheelhouse = args.wheelhouse.resolve() if args.wheelhouse else None

    with TemporaryDirectory(prefix="persona-installer-") as workdir:
        work = Path(workdir)
        build(work, args.cache.resolve(), core_wheel=args.core_wheel.resolve(), wheelhouse=wheelhouse)
        with ZipFile(work / "Persona-Windows-x64.zip") as archive:
            archive.extractall(work)
        subprocess.run(
            [
                str(compiler), f"-dPayloadDir={work / 'Persona'}", f"-dPersonaVersion={version}",
                f"-o{output}", str(ROOT / "scripts" / "installer" / "Persona.iss"),
            ],
            check=True,
        )


if __name__ == "__main__":
    main()
