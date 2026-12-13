from __future__ import annotations

from pathlib import Path

import pytest

from persona import vault as vault_module
from persona.vault import Argon2Params, Vault

FAST_KDF = Argon2Params(time_cost=1, memory_cost_kib=8, parallelism=1)


@pytest.fixture
def fast_kdf(monkeypatch: pytest.MonkeyPatch) -> Argon2Params:
    """Cheap Argon2 for every vault created without explicit parameters (CLI tests)."""
    monkeypatch.setattr(vault_module, "DEFAULT_PARAMS", FAST_KDF)
    return FAST_KDF


@pytest.fixture
def cli_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fast_kdf: Argon2Params) -> Path:
    """An isolated PERSONA_HOME and a password in the environment, for CLI tests."""
    home = tmp_path / "home"
    monkeypatch.setenv("PERSONA_HOME", str(home))
    from persona import cli

    monkeypatch.setattr(cli, "_read_secret", lambda _: "prova con frase lunga")
    monkeypatch.setattr(cli, "_terminal_available", lambda: True)
    return home


@pytest.fixture
def vault(tmp_path: Path) -> Vault:
    return Vault.create(tmp_path / "test.vault", "pw", params=FAST_KDF)
