"""Bound decoders for map packed sections (Format5/LZO and Format80/LCW)."""

from __future__ import annotations

import struct

from .lzo import LzoError, decompress as _decompress_lzo


MAX_CHUNK_OUTPUT = 64 * 1024 * 1024
MAX_SECTION_OUTPUT = 64 * 1024 * 1024


class PackedError(ValueError):
    """A packed map section is malformed or exceeds the safety limits."""


def _read_u16(data: bytes, position: int) -> tuple[int, int]:
    if position + 2 > len(data):
        raise PackedError("packed section ends inside a chunk header")
    return struct.unpack_from("<H", data, position)[0], position + 2


def _lcw_chunk(data: bytes, expected: int) -> bytes:
    """Decode one Format80/LCW chunk into at most ``expected`` bytes."""
    output = bytearray()
    position = 0

    def byte() -> int:
        nonlocal position
        if position >= len(data):
            raise PackedError("Format80 input overrun")
        value = data[position]
        position += 1
        return value

    def word() -> int:
        nonlocal position
        if position + 2 > len(data):
            raise PackedError("Format80 input overrun")
        value = data[position] | (data[position + 1] << 8)
        position += 2
        return value

    while True:
        command = byte()
        if not command & 0x80:
            second = byte()
            count = ((command & 0x70) >> 4) + 3
            distance = ((command & 0x0F) << 8) + second
            if distance < 1 or distance > len(output):
                raise PackedError("Format80 back-reference is outside the output")
            if len(output) + count > expected:
                raise PackedError("Format80 output exceeds its chunk size")
            for _ in range(count):
                output.append(output[-distance])
        elif not command & 0x40:
            count = command & 0x3F
            if count == 0:
                break
            if position + count > len(data):
                raise PackedError("Format80 literal run overruns its input")
            if len(output) + count > expected:
                raise PackedError("Format80 output exceeds its chunk size")
            output.extend(data[position:position + count])
            position += count
        else:
            count_code = command & 0x3F
            if count_code == 0x3E:
                count = word()
                color = byte()
                if len(output) + count > expected:
                    raise PackedError("Format80 run exceeds its chunk size")
                output.extend(bytes((color,)) * count)
            else:
                count = word() if count_code == 0x3F else count_code + 3
                source = word()
                if source >= len(output):
                    raise PackedError("Format80 copy source is outside the output")
                if len(output) + count > expected:
                    raise PackedError("Format80 copy exceeds its chunk size")
                for _ in range(count):
                    output.append(output[source])
                    source += 1
    return bytes(output)


def _chunks(data: bytes, decoder, *, max_output: int) -> bytes:
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise TypeError("packed section must be bytes-like")
    raw = bytes(data)
    if max_output < 0:
        raise ValueError("max_output must be nonnegative")
    output = bytearray()
    position = 0
    while position < len(raw):
        compressed, position = _read_u16(raw, position)
        uncompressed, position = _read_u16(raw, position)
        if compressed == 0 or uncompressed == 0:
            break
        if uncompressed > MAX_CHUNK_OUTPUT:
            raise PackedError("packed chunk output exceeds the per-chunk limit")
        if position + compressed > len(raw):
            raise PackedError("packed chunk payload overruns the section")
        if len(output) + uncompressed > max_output:
            raise PackedError("packed section output exceeds its limit")
        block = raw[position:position + compressed]
        position += compressed
        if decoder is _lcw_chunk:
            decoded = _lcw_chunk(block, uncompressed)
        else:
            try:
                decoded = _decompress_lzo(block, max_output=uncompressed)
            except (LzoError, ValueError) as error:
                raise PackedError(f"LZO chunk is invalid: {error}") from error
            if len(decoded) != uncompressed:
                raise PackedError("LZO chunk length does not match its header")
        if len(decoded) != uncompressed:
            raise PackedError("Format80 chunk length does not match its header")
        output.extend(decoded)
    return bytes(output)


def decode_format5_lzo(data: bytes, *, max_output: int = MAX_SECTION_OUTPUT) -> bytes:
    """Decode the chunked Format5/LZO stream used by map tile/preview data."""
    return _chunks(data, None, max_output=min(MAX_SECTION_OUTPUT, max_output))


def decode_format80_lcw(data: bytes, *, max_output: int = MAX_SECTION_OUTPUT) -> bytes:
    """Decode the chunked Format80/LCW stream used by overlay data."""
    return _chunks(data, _lcw_chunk, max_output=min(MAX_SECTION_OUTPUT, max_output))
