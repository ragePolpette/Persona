"""Set up or run the Explorer Send to shortcut."""

import sys
from contextlib import suppress
from pathlib import Path

from persona.exceptions import PersonaError
from persona.windows import install_send_to


def main(args: list[str]) -> int:
    if args == ["install"]:
        try:
            install_send_to(Path(__file__).resolve())
        except PersonaError as exc:
            print(exc, file=sys.stderr)
            return 1
        print("Collegamento aggiunto a Invia a > Persona per AI.")
        return 0

    if len(args) != 2 or args[0] != "share":
        print("Seleziona un singolo file da inviare a Persona.", file=sys.stderr)
        return 1

    from persona.cli import app

    try:
        app(["share", "--copy-path", "--", args[1]], prog_name="Persona per AI")
    except SystemExit as exc:
        return int(exc.code or 0)
    return 0


if __name__ == "__main__":
    arguments = sys.argv[1:]
    status = main(arguments)
    if status or arguments == ["install"]:
        with suppress(EOFError, KeyboardInterrupt):
            input("Premi Invio per chiudere. ")
    sys.exit(status)
