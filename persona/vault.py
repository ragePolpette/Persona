"""Per-project encrypted vault: placeholder <-> original value, plus the user's glossary.

One vault per project/client, so the same value gets the same placeholder in every
document of that project. The whole file is AES-256-GCM encrypted with an Argon2id-derived key;
from format version 2 the version, KDF parameters and salt are authenticated as associated data.
"""

from __future__ import annotations

import base64
import binascii
import json
import os
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
from typing import Any

from argon2.low_level import Type, hash_secret_raw
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from persona.exceptions import InputError, VaultError, WrongPasswordError
from persona.placeholders import KINDS, format_placeholder
from persona.textnorm import fold

VAULT_VERSION = 2
SUPPORTED_VERSIONS = (1, 2)
_LEGACY_AAD = b"persona-vault-v1"
BACKUPS = 3

# Upper bounds for parameters read from a vault file: a crafted file must not make opening it
# allocate gigabytes or run for minutes before the password is even checked.
MAX_TIME_COST = 10
MAX_MEMORY_KIB = 1024 * 1024
MAX_PARALLELISM = 8
KEY_LENGTH = 32


@dataclass(slots=True, frozen=True)
class Argon2Params:
    time_cost: int = 3
    memory_cost_kib: int = 65536
    parallelism: int = 4
    hash_len: int = KEY_LENGTH


DEFAULT_PARAMS = Argon2Params()


@dataclass(slots=True)
class VaultEntry:
    kind: str
    number: int
    value: str
    case_sensitive: bool = False  # set for bare surname/first-name aliases

    @property
    def placeholder(self) -> str:
        return format_placeholder(self.kind, self.number)


@dataclass(slots=True)
class GlossaryTerm:
    term: str
    kind: str
    aliases: list[str] = field(default_factory=list)

    @property
    def all_forms(self) -> list[str]:
        return [self.term, *self.aliases]


class Vault:
    def __init__(self, path: Path, key: bytes, salt: bytes, params: Argon2Params) -> None:
        self.path = path
        self._key = key
        self._salt = salt
        self._params = params
        self._revision: bytes | None = None
        self._by_value: dict[str, VaultEntry] = {}
        self._by_ref: dict[tuple[str, int], VaultEntry] = {}
        self._counters: dict[str, int] = {}
        self.glossary: list[GlossaryTerm] = []
        self.allowlist: list[str] = []  # values that must never be masked (false positives)

    # -- lifecycle -----------------------------------------------------------------

    @classmethod
    def create(cls, path: Path, password: str, params: Argon2Params | None = None) -> Vault:
        path = Path(path)
        if path.exists():
            raise VaultError(f"Vault already exists: {path}")
        params = _checked(params or DEFAULT_PARAMS)
        salt = os.urandom(16)
        vault = cls(path, _derive_key(password, salt, params), salt, params)
        vault.save()
        return vault

    @classmethod
    def open(cls, path: Path, password: str) -> Vault:
        path = Path(path)
        try:
            data = path.read_bytes()
            envelope = json.loads(data.decode("utf-8"))
        except FileNotFoundError as exc:
            raise VaultError(f"Vault not found: {path}") from exc
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise VaultError(f"Unreadable vault file: {path}") from exc
        try:
            version = envelope["version"]
            if not isinstance(version, int) or isinstance(version, bool) or version not in SUPPORTED_VERSIONS:
                raise VaultError(f"Unsupported vault version: {version!r}")
            params = Argon2Params(**envelope["kdf"]["params"])
            salt = _b64d(envelope["kdf"]["salt"])
            nonce = _b64d(envelope["nonce"])
            ciphertext = _b64d(envelope["ciphertext"])
        except (KeyError, TypeError, ValueError, binascii.Error) as exc:
            raise VaultError("Malformed vault envelope.") from exc
        _checked(params)
        key = _derive_key(password, salt, params)
        try:
            plaintext = AESGCM(key).decrypt(nonce, ciphertext, _aad(version, params, salt))
        except InvalidTag as exc:
            raise WrongPasswordError("Wrong password, or the vault file was modified.") from exc
        vault = cls(path, key, salt, params)
        vault._load(plaintext)
        vault._revision = sha256(data).digest()
        return vault

    def save(self, *, backup: bool = True) -> None:
        """Write the vault atomically, always in the current format.

        The previous file is kept as `<name>.bak` (older ones as `.bak.1`, `.bak.2`), because a
        lost vault means anonymized documents that can never be restored.
        """
        with _write_lock(self.path):
            self._save(backup=backup)

    def _save(self, *, backup: bool) -> None:
        try:
            previous = self.path.read_bytes()
        except FileNotFoundError:
            previous = None
        except OSError as exc:
            raise VaultError(f"Cannot read vault before saving: {self.path}") from exc
        current = sha256(previous).digest() if previous is not None else None
        if current != self._revision:
            if self._revision is None:
                raise VaultError(f"Vault already exists: {self.path}")
            raise VaultError(f"Vault changed since it was opened: {self.path}. Reopen it and retry.")

        nonce = os.urandom(12)
        aad = _aad(VAULT_VERSION, self._params, self._salt)
        ciphertext = AESGCM(self._key).encrypt(nonce, self._dump(), aad)
        envelope = {
            "version": VAULT_VERSION,
            "kdf": {"params": vars_of(self._params), "salt": _b64e(self._salt)},
            "nonce": _b64e(nonce),
            "ciphertext": _b64e(ciphertext),
        }
        if backup and previous is not None:
            self._rotate_backups(previous)
        data = json.dumps(envelope).encode("utf-8")
        _atomic_write(self.path, data)
        self._revision = sha256(data).digest()

    def backup_paths(self) -> list[Path]:
        """Newest first."""
        first = self.path.with_name(f"{self.path.name}.bak")
        return [first, *(first.with_name(f"{first.name}.{n}") for n in range(1, BACKUPS))]

    def _rotate_backups(self, previous: bytes) -> None:
        paths = self.backup_paths()
        for older, newer in zip(reversed(paths[1:]), reversed(paths[:-1]), strict=True):
            if newer.exists():
                os.replace(newer, older)
        _atomic_write(paths[0], previous)

    def rekey(self, new_password: str, params: Argon2Params | None = None) -> list[Path]:
        """Re-encrypt under a new password (fresh salt). Returns the backups that were deleted.

        Backups are copies encrypted with the old password, so they are removed: otherwise the
        old password would keep opening the vault's contents.
        """
        params = _checked(params or DEFAULT_PARAMS)
        salt = os.urandom(16)
        key = _derive_key(new_password, salt, params)
        with _write_lock(self.path):
            old_key, old_salt, old_params = self._key, self._salt, self._params
            self._key, self._salt, self._params = key, salt, params
            try:
                self._save(backup=False)
            except Exception:
                self._key, self._salt, self._params = old_key, old_salt, old_params
                raise
            removed = [path for path in self.backup_paths() if path.exists()]
            for path in removed:
                path.unlink()
            return removed

    # -- entries -------------------------------------------------------------------

    @property
    def entries(self) -> list[VaultEntry]:
        return sorted(self._by_ref.values(), key=lambda e: (e.kind, e.number))

    def placeholder_for(self, kind: str, value: str, *, case_sensitive: bool = False) -> str:
        """Placeholder for `value`, creating it if new. The caller is responsible for `save()`.

        Identity is the exact surface string: "ACME S.R.L." and "Acme S.r.l." get separate
        placeholders, so restoring gives back exactly what was in the document.
        """
        existing = self._by_value.get(value)
        if existing is not None:
            return existing.placeholder
        if kind not in KINDS:
            raise InputError(f"Unknown kind '{kind}'. Valid kinds: {', '.join(KINDS)}.")
        number = self._counters.get(kind, 0) + 1
        entry = VaultEntry(kind=kind, number=number, value=value, case_sensitive=case_sensitive)
        self._register(entry)
        return entry.placeholder

    def lookup(self, kind: str, number: int) -> VaultEntry | None:
        return self._by_ref.get((kind, number))

    def add_glossary(self, term: str, kind: str, aliases: list[str] | None = None) -> GlossaryTerm:
        if kind not in KINDS:
            raise InputError(f"Unknown kind '{kind}'. Valid kinds: {', '.join(KINDS)}.")
        term = term.strip()
        if not term:
            raise InputError("Glossary term cannot be empty.")
        clean_aliases = [a.strip() for a in (aliases or []) if a.strip()]
        for item in self.glossary:
            if item.term == term:
                item.kind = kind
                item.aliases = sorted(set(item.aliases) | set(clean_aliases))
                return item
        item = GlossaryTerm(term=term, kind=kind, aliases=sorted(set(clean_aliases)))
        self.glossary.append(item)
        return item

    def remove_glossary(self, term: str) -> bool:
        before = len(self.glossary)
        self.glossary = [item for item in self.glossary if item.term != term.strip()]
        return len(self.glossary) < before

    def allow(self, value: str) -> None:
        """Never mask `value` again (case/accent-insensitive, whole text)."""
        value = value.strip()
        if not value:
            raise InputError("Allowlist value cannot be empty.")
        if not self.is_allowed(value):
            self.allowlist.append(value)

    def disallow(self, value: str) -> bool:
        key = fold(value.strip())
        before = len(self.allowlist)
        self.allowlist = [item for item in self.allowlist if fold(item) != key]
        return len(self.allowlist) < before

    def is_allowed(self, text: str) -> bool:
        key = fold(text.strip())
        return any(fold(item) == key for item in self.allowlist)

    # -- serialization ---------------------------------------------------------------

    def _register(self, entry: VaultEntry) -> None:
        self._by_value[entry.value] = entry
        self._by_ref[(entry.kind, entry.number)] = entry
        self._counters[entry.kind] = max(self._counters.get(entry.kind, 0), entry.number)

    def _dump(self) -> bytes:
        payload: dict[str, Any] = {
            "entries": [
                {"kind": e.kind, "number": e.number, "value": e.value}
                | ({"case_sensitive": True} if e.case_sensitive else {})
                for e in self.entries
            ],
            "glossary": [
                {"term": g.term, "kind": g.kind, "aliases": g.aliases} for g in self.glossary
            ],
            "allowlist": self.allowlist,
        }
        return json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def _load(self, plaintext: bytes) -> None:
        try:
            payload = json.loads(plaintext.decode("utf-8"))
            for item in payload["entries"]:
                self._register(
                    VaultEntry(
                        kind=item["kind"],
                        number=int(item["number"]),
                        value=item["value"],
                        case_sensitive=bool(item.get("case_sensitive", False)),
                    )
                )
            for item in payload["glossary"]:
                self.glossary.append(
                    GlossaryTerm(term=item["term"], kind=item["kind"], aliases=list(item["aliases"]))
                )
            self.allowlist = [str(item) for item in payload.get("allowlist", [])]
        except (KeyError, TypeError, ValueError) as exc:
            raise VaultError("Vault payload is malformed.") from exc


def vars_of(params: Argon2Params) -> dict[str, int]:
    return {
        "time_cost": params.time_cost,
        "memory_cost_kib": params.memory_cost_kib,
        "parallelism": params.parallelism,
        "hash_len": params.hash_len,
    }


def _checked(params: Argon2Params) -> Argon2Params:
    values = vars_of(params)
    if not all(isinstance(value, int) and not isinstance(value, bool) for value in values.values()):
        raise VaultError(f"Vault KDF parameters must be integers: {values}")
    problems = []
    if not 1 <= params.time_cost <= MAX_TIME_COST:
        problems.append(f"time_cost must be 1..{MAX_TIME_COST}")
    if not 1 <= params.parallelism <= MAX_PARALLELISM:
        problems.append(f"parallelism must be 1..{MAX_PARALLELISM}")
    if not 8 * max(params.parallelism, 1) <= params.memory_cost_kib <= MAX_MEMORY_KIB:
        problems.append(f"memory_cost_kib must be 8*parallelism..{MAX_MEMORY_KIB} (1 GiB)")
    if params.hash_len != KEY_LENGTH:
        problems.append(f"hash_len must be {KEY_LENGTH}")
    if problems:
        raise VaultError(f"Vault KDF parameters out of range ({'; '.join(problems)}): {values}")
    return params


def _aad(version: int, params: Argon2Params, salt: bytes) -> bytes:
    """Associated data. Version 1 used a constant; version 2 binds the whole envelope header."""
    if version == 1:
        return _LEGACY_AAD
    header = {"version": version, "kdf": {"params": vars_of(params), "salt": _b64e(salt)}}
    return b"persona-vault-v2:" + json.dumps(header, sort_keys=True, separators=(",", ":")).encode("ascii")


@contextmanager
def _write_lock(path: Path) -> Iterator[None]:
    """Lock a stable companion file across atomic vault replacements."""
    lock_path = path.with_name(f".{path.name}.lock")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        lock_file = lock_path.open("a+b")
    except OSError as exc:
        raise VaultError(f"Cannot open the vault write lock: {lock_path}") from exc
    with lock_file:
        try:
            if os.name == "nt":
                import msvcrt

                lock_file.seek(0)
                msvcrt.locking(lock_file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise VaultError(f"Cannot lock vault for writing: {path}. Retry after the other write finishes.") from exc
        yield


def _atomic_write(path: Path, data: bytes) -> None:
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=".vault-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, path)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def _derive_key(password: str, salt: bytes, params: Argon2Params) -> bytes:
    return hash_secret_raw(
        secret=password.encode("utf-8"),
        salt=salt,
        time_cost=params.time_cost,
        memory_cost=params.memory_cost_kib,
        parallelism=params.parallelism,
        hash_len=params.hash_len,
        type=Type.ID,
    )


def _b64e(value: bytes) -> str:
    return base64.b64encode(value).decode("ascii")


def _b64d(value: str) -> bytes:
    return base64.b64decode(value.encode("ascii"), validate=True)
