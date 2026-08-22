"""Shared image-attachment rules for chat surfaces.

Attachments ride through the pipeline as files under
``<demesne>/hearth/web_uploads/`` plus lightweight metadata in event
payloads; raw bytes never enter payloads, the loom, or persisted state.
"""

from __future__ import annotations

import base64
import binascii
import re

MAX_CHAT_ATTACHMENTS = 4
MAX_ATTACHMENT_BYTES = 5 * 1024 * 1024
MAX_TOTAL_ATTACHMENT_BYTES = 12 * 1024 * 1024

IMAGE_MEDIA_TYPES = frozenset({"image/png", "image/jpeg", "image/webp", "image/gif"})
IMAGE_EXTENSIONS = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/webp": "webp",
    "image/gif": "gif",
}
EXTENSION_MEDIA_TYPES = {ext: media for media, ext in IMAGE_EXTENSIONS.items()}

WEB_UPLOADS_DIR = ("hearth", "web_uploads")
_ATTACHMENT_NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")


def safe_attachment_name(attachment_id: str) -> str | None:
    """Return ``attachment_id`` when it is safe as a filename component."""
    candidate = str(attachment_id or "").strip()
    if not _ATTACHMENT_NAME_RE.match(candidate):
        return None
    return candidate


def attachment_media_type(filename: str) -> str | None:
    """Map a stored attachment filename back to its media type.

    Returns None for anything that is not a strictly well-formed
    ``<id>.<ext>`` upload name, so request paths can never escape the
    uploads directory.
    """
    stem, _, extension = str(filename or "").rpartition(".")
    if not stem or not extension:
        return None
    if safe_attachment_name(stem) is None:
        return None
    return EXTENSION_MEDIA_TYPES.get(extension.lower())


def normalize_data_url(data_url: str) -> tuple[str, bytes] | None:
    """Decode a ``data:<media>;base64,<payload>`` URL into media type + bytes.

    Returns ``(media_type, raw_bytes)`` for supported image types, else None.
    """
    raw = str(data_url or "").strip()
    if not raw.startswith("data:"):
        return None
    header, _, payload = raw.partition(",")
    media_type = header[len("data:"):].split(";", 1)[0].lower().strip()
    if media_type not in IMAGE_MEDIA_TYPES:
        return None
    try:
        blob = base64.b64decode(payload.strip(), validate=True)
    except (binascii.Error, ValueError):
        return None
    if not blob:
        return None
    return media_type, blob
