"""Windows integration used by the portable share command."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from persona.exceptions import InputError


def _powershell(command: str, values: dict[str, str], error: str) -> None:
    if sys.platform != "win32":
        raise InputError("Questa operazione richiede Windows.")
    executable = Path(os.environ["SYSTEMROOT"]) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    try:
        subprocess.run(
            [str(executable), "-NoProfile", "-NonInteractive", "-STA", "-Command", command],
            env=os.environ | values, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            check=True, timeout=15,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise InputError(error) from exc


def copy_path_to_clipboard(path: Path) -> None:
    _powershell(
        "$ErrorActionPreference = 'Stop'; Set-Clipboard -Value $env:PERSONA_CLIPBOARD_PATH",
        {"PERSONA_CLIPBOARD_PATH": str(path)},
        "Impossibile usare gli appunti. Puoi copiare il percorso mostrato sopra.",
    )


def install_send_to(launcher: Path) -> None:
    # Explorer appends the selected path directly to Python's arguments.
    _powershell(
        """
        $ErrorActionPreference = 'Stop'
        $folder = [Environment]::GetFolderPath([Environment+SpecialFolder]::SendTo)
        if (-not $folder) { throw 'Cartella Invia a non disponibile.' }
        $shell = New-Object -ComObject WScript.Shell
        $shortcut = $shell.CreateShortcut((Join-Path $folder 'Persona per AI.lnk'))
        $shortcut.TargetPath = $env:PERSONA_SEND_TO_PYTHON
        $shortcut.Arguments = '-B ' + [char]34 + $env:PERSONA_SEND_TO_LAUNCHER + [char]34 + ' share'
        $shortcut.WorkingDirectory = Split-Path -LiteralPath $env:PERSONA_SEND_TO_LAUNCHER
        $shortcut.Save()
        """,
        {"PERSONA_SEND_TO_PYTHON": sys.executable, "PERSONA_SEND_TO_LAUNCHER": str(launcher)},
        'Impossibile aggiungere "Persona per AI" al menu Invia a.',
    )
