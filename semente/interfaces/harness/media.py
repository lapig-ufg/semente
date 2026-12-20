"""Base64 <-> Semente media conversion for the base HTTP API."""

from __future__ import annotations

import base64
import binascii
from pathlib import Path

from semente.interfaces.harness.schemas import MediaInput, MediaOutput
from semente.tools.types import Audio, File, Image, Video


def decode_media(items: list[MediaInput] | None, kind: str) -> list:
    """Decode a request media list into Semente media objects."""
    decoded = []
    for index, item in enumerate(items or []):
        content = _decode_b64(item.data, f"{kind}[{index}].data")
        mime_type = item.mime_type
        if kind == "images":
            decoded.append(Image(content=content, mime_type=mime_type))
        elif kind == "videos":
            decoded.append(Video(content=content, mime_type=mime_type))
        elif kind == "audio":
            decoded.append(Audio(content=content, mime_type=mime_type))
        elif kind == "files":
            decoded.append(
                File(
                    content=content,
                    mime_type=mime_type,
                    name=item.name,
                    filename=item.name,
                )
            )
        else:  # pragma: no cover - internal misuse
            raise ValueError(f"unsupported media kind: {kind}")
    return decoded


def encode_media(items: list | None) -> list[MediaOutput]:
    """Encode StepOutput media items (base64 when bytes are available)."""
    return [_encode_item(item) for item in (items or [])]


def _decode_b64(value: str, field: str) -> bytes:
    raw = (value or "").strip()
    if raw.startswith("data:") and "," in raw:
        raw = raw.split(",", 1)[1]
    try:
        return base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError(f"{field} must be valid base64") from exc


def _encode_item(item) -> MediaOutput:
    content = getattr(item, "content", None)
    if content is None:
        filepath = getattr(item, "filepath", None)
        if filepath:
            try:
                content = Path(filepath).read_bytes()
            except OSError:
                content = None
    data = base64.b64encode(content).decode("ascii") if content else None
    return MediaOutput(
        data=data,
        url=getattr(item, "url", None),
        mime_type=getattr(item, "mime_type", None),
        name=getattr(item, "name", None) or getattr(item, "filename", None),
        transcript=getattr(item, "transcript", None),
    )
