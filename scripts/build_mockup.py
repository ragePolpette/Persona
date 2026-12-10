"""Generate the standalone mockup from the Windows app's frontend and a synthetic transport."""

from __future__ import annotations

import argparse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "persona" / "web"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "dist" / "Persona-mockup.html")
    args = parser.parse_args()
    html = (WEB / "index.html").read_text(encoding="utf-8")
    css = (WEB / "app.css").read_text(encoding="utf-8")
    script = (WEB / "app.js").read_text(encoding="utf-8")
    demo = (ROOT / "scripts" / "demo.js").read_text(encoding="utf-8")
    html = html.replace('  <link rel="icon" href="/mark.svg" type="image/svg+xml">\n', "")
    html = html.replace('<link rel="stylesheet" href="/app.css">', f"<style>\n{css}</style>")
    html = html.replace('<script defer src="/app.js"></script>', "")
    html = html.replace("</body>", f"<script>\n{demo}\n{script}</script>\n</body>")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(html, encoding="utf-8")


if __name__ == "__main__":
    main()
