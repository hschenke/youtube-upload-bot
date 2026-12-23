"""Validierte Inline-CID-Bilder für E-Mail-Benachrichtigungen (Resend & SMTP)."""

from __future__ import annotations

import base64
import binascii
import re
from dataclasses import dataclass, field

from src.config.constants import MAX_THUMBNAIL_BYTES

UPLOAD_THUMBNAIL_CID = "upload-thumbnail"
_SAFE_CID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_JPEG_MAGIC = b"\xff\xd8\xff"
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


@dataclass(frozen=True)
class InlineEmailImage:
    """Validiertes Inline-Bild zur Einbettung über `cid:` in HTML-E-Mails."""

    content_id: str
    filename: str
    content_type: str
    subtype: str
    raw_bytes: bytes = field(repr=False)

    def to_base64(self) -> str:
        """Liefert die bereinigte Base64-Kodierung für JSON-APIs wie Resend."""
        return base64.b64encode(self.raw_bytes).decode("ascii")

    def to_resend_attachment(self) -> dict[str, str]:
        """Erzeugt ein Resend-Inline-Attachment-Objekt mit passender `content_id`."""
        return {
            "filename": self.filename,
            "content": self.to_base64(),
            "content_type": self.content_type,
            "content_id": self.content_id,
        }


def sanitize_content_id(raw_cid: str) -> str:
    """Prüft eine Content-ID strikt auf sichere ASCII-Zeichen ohne Header-Injection."""
    clean = (raw_cid or "").strip()
    return clean if _SAFE_CID_RE.match(clean) else ""


def _detect_image_format(raw: bytes) -> tuple[str, str, str] | None:
    """Erkennt sichere Rasterbild-Formate anhand der Magic Bytes."""
    if raw.startswith(_JPEG_MAGIC):
        return "image/jpeg", "jpeg", "thumbnail.jpg"
    if raw.startswith(_PNG_MAGIC):
        return "image/png", "png", "thumbnail.png"
    if len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "image/webp", "webp", "thumbnail.webp"
    return None


def build_inline_thumbnail(
    thumbnail_b64: str | None,
    *,
    content_id: str = UPLOAD_THUMBNAIL_CID,
) -> InlineEmailImage | None:
    """Validiert ein Base64-Thumbnail und baut ein Inline-E-Mail-Bild oder `None`."""
    safe_cid = sanitize_content_id(content_id)
    cleaned = "".join((thumbnail_b64 or "").split())
    if not safe_cid or not cleaned:
        return None
    try:
        raw_bytes = base64.b64decode(cleaned, validate=True)
    except (binascii.Error, ValueError):
        return None
    if not raw_bytes or len(raw_bytes) > MAX_THUMBNAIL_BYTES:
        return None
    detected = _detect_image_format(raw_bytes)
    if detected is None:
        return None
    content_type, subtype, filename = detected
    return InlineEmailImage(
        content_id=safe_cid,
        filename=filename,
        content_type=content_type,
        subtype=subtype,
        raw_bytes=raw_bytes,
    )
