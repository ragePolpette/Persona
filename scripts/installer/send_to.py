"""Handle the Persona per AI shortcut created by Windows Setup."""

import sys
from contextlib import suppress

from persona.cli import app


def main(args: list[str]) -> int:
    if len(args) != 1:
        print("Seleziona un singolo file da inviare a Persona.", file=sys.stderr)
        return 1
    try:
        app(["share", "--copy-path", "--", args[0]], prog_name="Persona per AI")
    except SystemExit as exc:
        return int(exc.code or 0)
    return 0


if __name__ == "__main__":
    status = main(sys.argv[1:])
    if status:
        with suppress(EOFError, KeyboardInterrupt):
            input("Premi Invio per chiudere. ")
    sys.exit(status)
