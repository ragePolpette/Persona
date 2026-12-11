"""Install the optional, pinned Windows PDF dependency on this device."""

from __future__ import annotations

import hashlib
import sys
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from zipfile import ZipFile

WHEEL_URL = (
    "https://files.pythonhosted.org/packages/4a/61/d563bbccba262f9dd6d2d35ccb72593648184d886188efb12d9ce8f34dd6/"
    "pymupdf-1.28.2-cp310-abi3-win_amd64.whl"
)
WHEEL_SHA256 = "ebd244918798502d7b4504c90410d1711a4d7675a32584ca30f1bab419ecbffe"
WHEEL_SIZE = 19_826_532


def install(destination: Path) -> None:
    marker = destination / "pymupdf" / "__init__.py"
    if marker.is_file():
        return
    with urlopen(WHEEL_URL, timeout=30) as response:
        wheel = response.read(WHEEL_SIZE + 1)
    if len(wheel) != WHEEL_SIZE or hashlib.sha256(wheel).hexdigest() != WHEEL_SHA256:
        raise ValueError("Il pacchetto scaricato ha un hash diverso da quello atteso.")

    with TemporaryDirectory(prefix=".persona-pdf-", dir=destination.parent) as work:
        staging = Path(work) / "dependencies"
        with ZipFile(BytesIO(wheel)) as archive:
            archive.extractall(staging)
        try:
            staging.rename(destination)
        except OSError:
            if not marker.is_file():
                raise


def main() -> int:
    destination = Path(__file__).resolve().with_name("pdf-dependencies")
    print("Attivo il PDF sperimentale. Può servire un download di circa 20 MB da PyPI.", flush=True)
    try:
        install(destination)
    except (OSError, ValueError) as exc:
        print(f"Impossibile attivare il PDF sperimentale. {exc}", file=sys.stderr)
        return 1
    print("PDF sperimentale attivo. Chiudi e riapri Persona.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
