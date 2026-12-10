"""Persona: reversible anonymization for the "share with an AI, get the result back" loop."""

try:
    from persona.engine import anonymize_text, verify
except ModuleNotFoundError as exc:
    if exc.name == "anon_core":
        raise ModuleNotFoundError(
            "Persona requires the approved compiled persona-anon-core wheel. See README.md.",
            name=exc.name,
        ) from exc
    raise
from persona.restore import restore_text
from persona.vault import Vault

__version__ = "0.2.0"
__all__ = ["Vault", "__version__", "anonymize_text", "restore_text", "verify"]
