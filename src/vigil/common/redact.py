"""Central redaction choke point (Section 28).

Every text writer in VIGIL — the loom, dream logs, receipts, structured logs,
audit records, setup reports — MUST pass its payload through :meth:`Redactor.redact`
before persisting. This module is the single mandatory choke point and is tested
by an attempt to leak a synthetic secret through every writer.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Mapping

from vigil.common.errors import SecretDetectionError

_MASK = "[REDACTED]"

# Secrets shorter than this are ignored: registering degenerate values (e.g. a
# probe value like "ok") would mask innocuous substrings everywhere.
MIN_SECRET_LENGTH = 8

_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("openai", re.compile(r"sk-[A-Za-z0-9_-]{20,}")),
    ("anthropic", re.compile(r"sk-ant-[A-Za-z0-9_-]{40,}")),
    ("anthropic_alt", re.compile(r"sk-[A-Za-z0-9]{40,}")),
    ("telegram", re.compile(r"\b\d{8,10}:AA[A-Za-z0-9_\-]{30,}\b")),
    ("discord", re.compile(r"\b[Mm][Oo][Nn][Gg][Oo][Ee]\w*\.\.\.\b")),
    ("whatsapp_wa", re.compile(r"EAAG[A-Za-z0-9\-_]{80,}")),
    ("bearer", re.compile(r"(?i)bearer\s+[A-Za-z0-9\-._~+/]+=*")),
    ("wechat_aes", re.compile(r"(?i)(AESKey|EncodingAESKey)[=: ]\s*[A-Za-z0-9+/=]{20,}")),
    ("wechat_token", re.compile(r"(?i)(Token|token)[=:]\s*[A-Za-z0-9_]{10,}")),
    ("aws", re.compile(r"(?i)AKIA[0-9A-Z]{16}")),
    ("github", re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}")),
    (
        "generic_token",
        re.compile(
            r"(?i)(api[_-]?key|apikey|secret|passwd|password|token)\s*[:=]\s*[^\s,;'\"}]{6,}"
        ),
    ),
]


class Redactor:
    """Thread-safe redaction engine.

    Use the module-level ``redactor`` instance everywhere.  ``finalize()``
    disables further secret registration at the end of tests so that a
    registry can never be poisoned after capture.
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._secrets: set[str] = set()
        self._finalized = False

    def register_secret(self, secret: str | None) -> None:
        """Register a known secret value so any occurrence is masked."""
        if not secret:
            return
        with self._lock:
            if self._finalized:
                raise SecretDetectionError(
                    "redactor is finalized; refusing late secret registration"
                )
            if len(secret) < MIN_SECRET_LENGTH:
                return
            self._secrets.add(secret)

    def register_secrets(self, secrets: Mapping[str, str] | None) -> None:
        for value in (secrets or {}).values():
            self.register_secret(value)

    def finalize(self) -> None:
        with self._lock:
            self._finalized = True

    def redact(self, text: str) -> str:
        """Redact any known secret material from ``text``."""
        if not text:
            return text
        out = text
        with self._lock:
            for value in self._secrets:
                if value and value in out:
                    out = out.replace(value, _MASK)
        for _name, pattern in _PATTERNS:
            out = pattern.sub(_MASK, out)
        return out

    def assert_clean(self, text: str, *, context: str = "writer") -> None:
        """Raise if any known secret remains in ``text``."""
        with self._lock:
            leaked = [s for s in self._secrets if s and len(s) >= 4 and s in text]
        for name, pattern in _PATTERNS:
            if pattern.search(text):
                leaked.append(name)
        if leaked:
            raise SecretDetectionError(
                f"secret material leaked through {context}: {sorted(set(leaked))[:5]}"
            )


_instance: Redactor | None = None
_instance_lock = threading.Lock()


def redactor() -> Redactor:
    global _instance
    with _instance_lock:
        if _instance is None:
            _instance = Redactor()
        return _instance


def redact(text: str) -> str:
    return redactor().redact(text)
