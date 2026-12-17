"""Extract the embedded BGR888 PreviewPack image as PNG."""

from __future__ import annotations

import base64
import binascii
import io
import struct
from dataclasses import dataclass

from .lzo import LzoError, decompress
from .mapfile import map_sections


#: Value used by the game/community tools for an intentionally hidden preview.
HIDDEN_PREVIEW = (
    "yAsAIAXQ5PDQ5PDQ6JQATAEE6PDQ4PDI4JgBTAFEAkgAJyAATAG0AydEAEABpAJIA0wBVA"
)
MAX_PREVIEW_SIDE = 2048
MAX_PREVIEW_PIXELS = 2048 * 2048


class PreviewError(ValueError):
    """The embedded preview is malformed or exceeds the safe limits."""


@dataclass(frozen=True)
class PreviewImage:
    width: int
    height: int
    png: bytes


def _size(map_bytes: bytes) -> tuple[int, int] | None:
    sections = map_sections(map_bytes)
    values = dict(sections.get("preview", ()))
    size = values.get("size")
    if not isinstance(size, str):
        return None
    pieces = [piece.strip() for piece in size.split(",")]
    if len(pieces) < 4:
        return None
    try:
        width, height = int(pieces[2]), int(pieces[3])
    except ValueError:
        return None
    if width <= 0 or height <= 0:
        return None
    return width, height


def _decode_pack(map_bytes: bytes) -> bytes | None:
    sections = map_sections(map_bytes)
    entries = sections.get("previewpack")
    if not entries:
        return None
    values = [value for _key, value in entries]
    if any(value == HIDDEN_PREVIEW for value in values):
        return None
    text = "".join("".join(value.split()) for value in values)
    if not text:
        return None
    try:
        return base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError) as error:
        raise PreviewError("PreviewPack is not valid base64") from error


def _blocks(raw: bytes, expected: int) -> bytes:
    output = bytearray()
    position = 0
    while position < len(raw):
        if len(raw) - position < 4:
            raise PreviewError("PreviewPack ends inside a block header")
        compressed, uncompressed = struct.unpack_from("<HH", raw, position)
        position += 4
        if compressed == 0 or uncompressed == 0:
            break
        if position + compressed > len(raw):
            raise PreviewError("PreviewPack block extends past the data")
        if uncompressed > expected - len(output):
            raise PreviewError("PreviewPack expands beyond the declared image")
        block = raw[position:position + compressed]
        position += compressed
        try:
            decoded = decompress(block, max_output=uncompressed)
        except LzoError as error:
            raise PreviewError(f"PreviewPack LZO block is invalid: {error}") from error
        if len(decoded) != uncompressed:
            raise PreviewError("PreviewPack block length does not match its header")
        output.extend(decoded)
    if len(output) != expected:
        raise PreviewError("PreviewPack does not cover the declared preview size")
    return bytes(output)


def extract_preview(map_bytes: bytes) -> PreviewImage | None:
    """Return the embedded preview as PNG, or None when it is absent/hidden."""
    if not isinstance(map_bytes, (bytes, bytearray)):
        raise TypeError("map bytes must be bytes-like")
    data = bytes(map_bytes)
    raw = _decode_pack(data)
    if raw is None:
        return None
    size = _size(data)
    if size is None:
        raise PreviewError("PreviewPack has no valid [Preview] Size")
    width, height = size
    if width > MAX_PREVIEW_SIDE or height > MAX_PREVIEW_SIDE:
        raise PreviewError(f"preview dimensions exceed {MAX_PREVIEW_SIDE} pixels")
    if width * height > MAX_PREVIEW_PIXELS:
        raise PreviewError(f"preview exceeds {MAX_PREVIEW_PIXELS} pixels")
    expected = width * height * 3
    bgr = _blocks(raw, expected)
    rgb = bytearray(len(bgr))
    rgb[0::3] = bgr[2::3]
    rgb[1::3] = bgr[1::3]
    rgb[2::3] = bgr[0::3]
    try:
        from PIL import Image
    except ImportError as error:  # pragma: no cover - exercised by packaged installs
        raise PreviewError(
            "Pillow is required for map previews; install the project dependencies") from error
    image = Image.frombytes("RGB", (width, height), bytes(rgb))
    output = io.BytesIO()
    image.save(output, format="PNG", optimize=False, compress_level=6)
    return PreviewImage(width=width, height=height, png=output.getvalue())
