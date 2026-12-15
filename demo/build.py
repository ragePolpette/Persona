"""Generate the static, project-path-safe GitHub Pages site."""

from __future__ import annotations

import argparse
import html
import shutil
from pathlib import Path
from urllib.parse import urlsplit

from demo.config import validate_origin

ROOT = Path(__file__).resolve().parents[1]
SITE = Path(__file__).with_name("web")
APP_ASSETS = ROOT / "persona" / "web"
PERSONA_REPO = "https://github.com/ragePolpette/Persona"


def build(api_origin: str, out: Path, windows_url: str | None = None) -> None:
    origin = validate_origin(api_origin)
    # Without a published Windows download the section must not promise one:
    # it points to the source code and instructions on GitHub instead.
    privacy_text = (
        "Questa demo gira su un server con dati fittizi. Persona vero elabora "
        "i documenti in locale, sul tuo PC: codice e istruzioni sono su GitHub."
    )
    project_title = "Codice sorgente e istruzioni"
    project_text = (
        "La versione Windows non è ancora scaricabile da qui: su GitHub trovi "
        "il codice sorgente di Persona e le istruzioni per usarlo in locale "
        "con i tuoi documenti."
    )
    project_label = "Vai al repository su GitHub"
    if windows_url:
        parsed = urlsplit(windows_url)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("The Windows download link must use HTTPS.")
        privacy_text = (
            "Questa demo gira su un server con dati fittizi. Persona vero elabora "
            "i documenti in locale, sul tuo PC, con la versione Windows."
        )
        project_title = "Persona per Windows"
        project_text = "Usa Persona in locale con i tuoi documenti."
        project_label = "Scarica Persona per Windows"
    out.mkdir(parents=True, exist_ok=True)
    index = (SITE / "index.html").read_text(encoding="utf-8")
    index = index.replace("@API_ORIGIN@", html.escape(origin, quote=True))
    index = index.replace("@PRIVACY_TEXT@", privacy_text)
    index = index.replace("@PROJECT_TITLE@", project_title)
    index = index.replace("@PROJECT_TEXT@", project_text)
    index = index.replace("@PROJECT_LABEL@", project_label)
    index = index.replace("@PROJECT_URL@", html.escape(windows_url or PERSONA_REPO, quote=True))
    (out / "index.html").write_text(index, encoding="utf-8")
    for folder, files in ((APP_ASSETS, ("app.css", "mark.svg")), (SITE, ("demo.css", "demo.js"))):
        for file in files:
            shutil.copyfile(folder / file, out / file)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-origin", required=True, help="Origin of the public demo API.")
    parser.add_argument("--windows-url", help="Optional HTTPS URL of the published Windows download.")
    parser.add_argument("--out", type=Path, default=ROOT / "dist" / "web-demo")
    args = parser.parse_args()
    try:
        build(args.api_origin, args.out, args.windows_url)
    except ValueError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
