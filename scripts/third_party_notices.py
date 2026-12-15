"""Write THIRD_PARTY_NOTICES.txt from the packages actually installed in a portable build.

The file is generated from the real inventory of the site-packages folder, so it cannot drift
from what is distributed: every installed distribution contributes its name, version, declared
licence and the full text of every licence file it ships, including the licences of native
libraries bundled in its wheel (PDFium and its dependencies, the image libraries in Pillow,
OpenSSL in cryptography, libxml2 and libxslt in lxml).

The build fails if a distribution ships no licence file, or if a package that must not be
distributed with Persona (PyMuPDF/MuPDF, AGPL) is present.
"""

from __future__ import annotations

import argparse
from email.parser import HeaderParser
from pathlib import Path

# Persona's own engine is covered by its own terms, not by a third-party notice.
OWN_DISTRIBUTIONS = frozenset({"persona-anon-core"})
FORBIDDEN = frozenset({"pymupdf", "pymupdfb", "pymupdf-layout", "pymupdf4llm", "fitz"})
LICENSE_NAMES = ("LICENSE", "LICENCE", "COPYING", "NOTICE", "AUTHORS")
RULE = "=" * 78


def _normalize(name: str) -> str:
    return name.replace("_", "-").replace(".", "-").lower()


def _license_files(dist_info: Path) -> list[Path]:
    files = [path for path in sorted((dist_info / "licenses").rglob("*")) if path.is_file()]
    files += [
        path for path in sorted(dist_info.iterdir())
        if path.is_file() and path.name.upper().startswith(LICENSE_NAMES)
    ]
    return files


def _declared(metadata) -> str:
    expression = metadata.get("License-Expression")
    if expression:
        return expression.strip()
    license_field = (metadata.get("License") or "").strip().splitlines()
    classifiers = [value.split("::")[-1].strip() for value in metadata.get_all("Classifier") or [] if value.startswith("License ::")]
    return "; ".join(filter(None, [license_field[0] if license_field else "", *classifiers])) or "see licence files"


def check_forbidden(site_packages: Path) -> None:
    for entry in site_packages.iterdir():
        name = _normalize(entry.name.split("-")[0] if entry.name.endswith(".dist-info") else entry.name)
        if name in FORBIDDEN:
            raise SystemExit(f"Refusing to package {entry.name}: PyMuPDF/MuPDF must not be distributed with Persona.")


def notices(site_packages: Path, runtime_license: Path | None = None) -> str:
    check_forbidden(site_packages)
    sections = [
        "Persona - third-party notices",
        "",
        "Persona is distributed under the MIT licence (LICENSE.txt). Its detection engine, Anon Core,",
        "is proprietary and distributed in compiled form. This file lists every other component",
        "included in this package, with the full text of the licences it is distributed under.",
        "",
    ]
    if runtime_license is not None:
        sections += [RULE, "CPython (embeddable runtime) - PSF-2.0", RULE, "", runtime_license.read_text(encoding="utf-8", errors="replace"), ""]
    for dist_info in sorted(site_packages.glob("*.dist-info"), key=lambda path: path.name.lower()):
        metadata = HeaderParser().parsestr((dist_info / "METADATA").read_text(encoding="utf-8", errors="replace"))
        name, version = metadata["Name"], metadata["Version"]
        if _normalize(name) in OWN_DISTRIBUTIONS:
            continue
        files = _license_files(dist_info)
        if not files:
            raise SystemExit(f"{name} {version} ships no licence file: add its notice before distributing it.")
        sections += [RULE, f"{name} {version} - {_declared(metadata)}", RULE]
        for path in files:
            sections += ["", f"--- {path.relative_to(dist_info).as_posix()} ---", "", path.read_text(encoding="utf-8", errors="replace").rstrip(), ""]
    return "\n".join(sections).rstrip() + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("site_packages", type=Path)
    parser.add_argument("--runtime-license", type=Path, help="LICENSE.txt of the bundled CPython runtime.")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.write_text(notices(args.site_packages, args.runtime_license), encoding="utf-8", newline="\r\n")


if __name__ == "__main__":
    main()
