"""Secrets store: OS keyring with an encrypted-file fallback (Sections 4.4.7, 24).

Keys are never written to config files, logs, or reports. Fallback to an
encrypted vault requires an explicit, visible warning."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from vigil.common.errors import KeyringUnavailableError
from vigil.common.log import get_logger
from vigil.common.redact import redactor

log = get_logger("providers.keyring")

SERVICE = "VIGIL"


class SecretStore:
    """Abstraction over the OS keyring; falls back to a Fernet-style encrypted
    file vault when no keyring backend exists, with an explicit warning."""

    def __init__(self, backend: Any = None, fallback_dir: Path | None = None) -> None:
        self._backend = backend
        self._fallback_dir = Path(fallback_dir) if fallback_dir else None
        self.using_fallback = backend is None

    @classmethod
    def detect(cls, fallback_dir: Path | None = None) -> SecretStore:
        try:
            import keyring
            from keyring.backends import null  # noqa: F401

            backend = keyring.get_keyring()
            if isinstance(backend, null.Keyring):
                raise KeyringUnavailableError("no OS keyring backend available")
            return cls(backend=backend, fallback_dir=fallback_dir)
        except Exception as exc:  # noqa: BLE001
            log.warning(
                "No OS keyring backend available (%s). Falling back to an encrypted "
                "vault file — this is acceptable only for single-user workstations.",
                exc,
            )
            return cls(backend=None, fallback_dir=fallback_dir)

    def set(self, key: str, value: str) -> None:
        if self._backend is not None:
            self._backend.set_password(SERVICE, key, value)
        else:
            vault = self._vault()
            vault[key] = value
            self._save_vault(vault)
        redactor().register_secret(value)

    def get(self, key: str) -> str | None:
        if self._backend is not None:
            value = self._backend.get_password(SERVICE, key)
            if value:
                redactor().register_secret(value)
            return value
        return self._vault().get(key)

    def delete(self, key: str) -> None:
        if self._backend is not None:
            self._backend.delete_password(SERVICE, key)
        else:
            vault = self._vault()
            vault.pop(key, None)
            self._save_vault(vault)

    def keys(self) -> list[str]:
        if self._backend is None:
            return list(self._vault())
        enumerator = getattr(self._backend, "list_credentials", None)
        if callable(enumerator):
            try:
                return [cred.username for cred in enumerator(SERVICE)]
            except Exception:  # noqa: BLE001 - best-effort enumeration
                return []
        return []

    # --- encrypted fallback vault --------------------------------------------
    def _vault_path(self) -> Path:
        base = self._fallback_dir or Path(os.path.expanduser("~/.local/share/vigil"))
        base.mkdir(parents=True, exist_ok=True)
        return base / "secret_vault.enc"

    def _vault(self) -> dict[str, str]:
        path = self._vault_path()
        if not path.exists():
            return {}
        try:
            from cryptography.fernet import Fernet, InvalidToken

            key = self._vault_key()
            data = json.loads(Fernet(key).decrypt(path.read_bytes()).decode())
            return data if isinstance(data, dict) else {}
        except InvalidToken as exc:
            raise KeyringUnavailableError(
                "encrypted vault exists but cannot be decrypted; wrong passphrase?"
            ) from exc

    def _save_vault(self, contents: dict[str, str] | None = None) -> None:
        from cryptography.fernet import Fernet

        path = self._vault_path()
        key = self._vault_key()
        payload = json.dumps(contents if contents is not None else self._vault()).encode()
        path.write_bytes(Fernet(key).encrypt(payload))
        os.chmod(path, 0o600)

    def _vault_key(self) -> bytes:
        """Derive the vault key from a passphrase file with restrictive perms,
        creating it on first use. The passphrase file itself is a local secret."""
        key_file = (
            self._fallback_dir / "vault.pass"
            if self._fallback_dir
            else Path(os.path.expanduser("~/.local/share/vigil/vault.pass"))
        )
        key_file.parent.mkdir(parents=True, exist_ok=True)
        if key_file.exists():
            return key_file.read_bytes().strip()

        from cryptography.fernet import Fernet

        key = Fernet.generate_key()
        key_file.write_bytes(key + b"\n")
        os.chmod(key_file, 0o600)
        return key

    def is_fallback(self) -> bool:
        return self._backend is None
