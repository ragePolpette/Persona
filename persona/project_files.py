"""Local project paths shared by the CLI and the desktop adapter."""

from __future__ import annotations

import os
from pathlib import Path


def projects_folder() -> Path:
    return Path(os.environ.get("PERSONA_HOME", Path.home() / ".persona")).expanduser() / "projects"
