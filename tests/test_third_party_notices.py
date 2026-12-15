from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from third_party_notices import notices


def _dist(site: Path, name: str, version: str, *, license_text: str | None = "MIT License text") -> None:
    info = site / f"{name}-{version}.dist-info"
    info.mkdir(parents=True)
    (info / "METADATA").write_text(f"Metadata-Version: 2.4\nName: {name}\nVersion: {version}\nLicense-Expression: MIT\n", encoding="utf-8")
    if license_text is not None:
        (info / "licenses").mkdir()
        (info / "licenses" / "LICENSE").write_text(license_text, encoding="utf-8")


def test_notices_carry_every_installed_licence(tmp_path: Path) -> None:
    _dist(tmp_path, "pypdfium2", "5.15.2", license_text="PDFium BSD-3-Clause")
    _dist(tmp_path, "persona_anon_core", "0.1.0", license_text="MIT License, Gianmarco Bastianelli")
    runtime = tmp_path / "LICENSE.txt"
    runtime.write_text("PSF LICENSE AGREEMENT", encoding="utf-8")
    text = notices(tmp_path, runtime)
    assert "pypdfium2 5.15.2 - MIT" in text and "PDFium BSD-3-Clause" in text
    assert "PSF LICENSE AGREEMENT" in text
    assert "persona_anon_core 0.1.0 - MIT" in text


@pytest.mark.parametrize("name", ["PyMuPDF", "pymupdf", "fitz"])
def test_notices_refuse_pymupdf(tmp_path: Path, name: str) -> None:
    _dist(tmp_path, name, "1.28.2")
    with pytest.raises(SystemExit, match="PyMuPDF"):
        notices(tmp_path)


def test_notices_refuse_a_package_without_licence_files(tmp_path: Path) -> None:
    _dist(tmp_path, "mystery", "1.0", license_text=None)
    with pytest.raises(SystemExit, match="no licence file"):
        notices(tmp_path)
