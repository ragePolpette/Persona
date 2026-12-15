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

WHY_NO_UPLOAD = (
    "Questa demo gira su un server pubblico e usa solo dati fittizi. Non puoi caricare un tuo documento "
    "perché un server che non controlli è proprio il posto in cui i dati sensibili non devono finire: "
    "Persona esiste per evitarlo. Il vero Persona elabora i documenti in locale, sul tuo computer."
)


def https_url(value: str, label: str) -> str:
    parsed = urlsplit(value)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError(f"The {label} download link must use HTTPS.")
    return value


def build(
    api_origin: str, out: Path, windows_url: str | None = None, linux_url: str | None = None
) -> None:
    origin = validate_origin(api_origin)
    downloads = []
    if windows_url:
        downloads.append(("Portable Windows", https_url(windows_url, "Windows")))
    if linux_url:
        downloads.append(("Linux (Ubuntu 24.04)", https_url(linux_url, "Linux")))
    if downloads:
        privacy_text = WHY_NO_UPLOAD
        project_title = "Scarica Persona e usala sul tuo computer"
        project_text = "I tuoi documenti restano sul tuo computer: non passano da nessun server."
        actions = "".join(
            f'<a class="secondary demo-link" href="{html.escape(url, quote=True)}" rel="noopener">{label}</a>'
            for label, url in downloads
        )
        # The end of the flow is where a convinced visitor needs the next step.
        result_cta = (
            '<h2 class="demo-section">Vuoi usarlo sui tuoi documenti?</h2>'
            "<p>Persona gira sul tuo computer: i documenti non passano da nessun server.</p>"
            f'<div class="demo-actions">{actions}</div>'
        )
    else:
        # Without a published download the section must not promise one: it points to the source code.
        privacy_text = WHY_NO_UPLOAD + " Codice e istruzioni sono su GitHub."
        project_title = "Codice sorgente e istruzioni"
        project_text = (
            "Le versioni da scaricare non sono ancora disponibili da qui: su GitHub trovi "
            "il codice sorgente di Persona e le istruzioni per usarlo in locale "
            "con i tuoi documenti."
        )
        actions = f'<a class="secondary demo-link" href="{PERSONA_REPO}">Vai al repository su GitHub</a>'
        result_cta = ""
    out.mkdir(parents=True, exist_ok=True)
    index = (SITE / "index.html").read_text(encoding="utf-8")
    index = index.replace("@API_ORIGIN@", html.escape(origin, quote=True))
    index = index.replace("@WHY_NO_UPLOAD@", html.escape(WHY_NO_UPLOAD))
    index = index.replace("@PRIVACY_TEXT@", html.escape(privacy_text))
    index = index.replace("@PROJECT_TITLE@", project_title)
    index = index.replace("@PROJECT_TEXT@", project_text)
    index = index.replace("@PROJECT_ACTIONS@", actions)
    index = index.replace("@RESULT_CTA@", result_cta)
    (out / "index.html").write_text(index, encoding="utf-8")
    for folder, files in ((APP_ASSETS, ("app.css", "mark.svg")), (SITE, ("demo.css", "demo.js"))):
        for file in files:
            shutil.copyfile(folder / file, out / file)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-origin", required=True, help="Origin of the public demo API.")
    parser.add_argument("--windows-url", help="Optional HTTPS URL of the Windows portable download.")
    parser.add_argument("--linux-url", help="Optional HTTPS URL of the Linux portable download.")
    parser.add_argument("--out", type=Path, default=ROOT / "dist" / "web-demo")
    args = parser.parse_args()
    try:
        build(args.api_origin, args.out, args.windows_url, args.linux_url)
    except ValueError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
