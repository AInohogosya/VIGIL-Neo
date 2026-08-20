"""Names, versioning, and identity primitives for VIGIL.

The product is named **VIGIL**, never with a version suffix, per Section 0.3.
"""

from __future__ import annotations

import itertools
import secrets
import uuid
from datetime import UTC, datetime

from vigil import VIGIL_NAME, __version__

BANNER = f"{VIGIL_NAME} — persistent cognitive architecture"

PRODUCT_NAME: str = VIGIL_NAME
PRODUCT_VERSION: str = __version__


def display_name() -> str:
    return VIGIL_NAME


def new_id(prefix: str, length: int = 5) -> str:
    """Generate a short random id like ``urge_88321``."""
    num = secrets.randbelow(10**length)
    return f"{prefix}_{num:0{length}d}"


def sequence_id(prefix: str, counter: itertools.count) -> str:
    return f"{prefix}_{next(counter)}"


_tick_counter = itertools.count(1)


def tick_id(when: datetime | None = None) -> str:
    """Tick ids use the canonical form ``tick_YYYYMMDD_HHMMSS_0001``."""
    when = when or datetime.now(UTC)
    n = _tick_counter.__next__()
    return f"tick_{when.strftime('%Y%m%d_%H%M%S')}_{n:04d}"


def uuid4() -> str:
    return str(uuid.uuid4())


def utcnow() -> datetime:
    return datetime.now(UTC)
