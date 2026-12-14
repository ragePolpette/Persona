"""Windows integration used by the portable share command."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from persona.exceptions import InputError


def copy_path_to_clipboard(path: Path) -> None:
    if sys.platform != "win32":
        raise InputError("Questa operazione richiede Windows.")
    executable = Path(os.environ["SYSTEMROOT"]) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    try:
        subprocess.run(
            [
                str(executable), "-NoProfile", "-NonInteractive", "-STA", "-Command",
                "$ErrorActionPreference = 'Stop'; Set-Clipboard -Value $env:PERSONA_CLIPBOARD_PATH",
            ],
            env=os.environ | {"PERSONA_CLIPBOARD_PATH": str(path)}, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            check=True, timeout=15,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise InputError("Impossibile usare gli appunti. Puoi copiare il percorso mostrato sopra.") from exc
