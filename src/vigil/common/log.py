"""Structured, leveled logging through the redaction choke point.

Every log line, loom entry, dream, receipt and report is redacted before it is
written. Use :func:`get_logger` for component loggers.
"""
from __future__ import annotations

import logging
import sys
from logging import Formatter, LogRecord
from logging.handlers import RotatingFileHandler
from pathlib import Path

from vigil.common.redact import redact

_FORMAT = "%(asctime)s %(levelname)-7s %(name)s %(message)s"


class RedactingFormatter(Formatter):
    """Redacts all log messages at formatting time."""

    def format(self, record: LogRecord) -> str:
        record.msg = redact(record.getMessage())
        record.args = ()
        return super().format(record)


def configure_logging(
    level: int = logging.INFO, *, log_file: Path | None = None
) -> None:
    """Configure redacted stderr logging and optionally a rotating local file."""
    root = logging.getLogger("vigil")
    root.setLevel(level)
    formatter = RedactingFormatter(_FORMAT)
    handler: logging.Handler
    if not root.handlers:
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(formatter)
        root.addHandler(handler)
    if log_file is not None:
        try:
            target = Path(log_file).expanduser().resolve()
            target.parent.mkdir(parents=True, exist_ok=True)
            target_name = str(target)
            if not any(
                getattr(handler, "baseFilename", None) == target_name
                for handler in root.handlers
            ):
                handler = RotatingFileHandler(
                    target, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"
                )
                handler.setFormatter(formatter)
                root.addHandler(handler)
        except OSError:
            root.exception("could not enable local VIGIL log file")
    root.propagate = False


def get_logger(name: str) -> logging.Logger:
    configure_logging()
    return logging.getLogger(f"vigil.{name}")
