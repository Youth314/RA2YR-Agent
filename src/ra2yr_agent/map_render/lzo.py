"""Minimal LZO1X version-0 stream decoder used for map preview blocks.

LZO1X is a public byte-stream format.  This module implements only the decoder
needed by PreviewPack; it does not link the LZO library or expose an encoder.
"""

from __future__ import annotations


class LzoError(ValueError):
    """The input is not a valid or complete LZO1X stream."""


def decompress(data: bytes, *, max_output: int) -> bytes:
    """Decode one version-0 LZO1X stream, rejecting output above ``max_output``."""
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise TypeError("LZO input must be bytes-like")
    if isinstance(max_output, bool) or not isinstance(max_output, int) \
            or max_output < 0:
        raise ValueError("max_output must be a nonnegative integer")
    if max_output > 64 * 1024 * 1024:
        raise LzoError("LZO output safety limit exceeded")
    raw = bytes(data)
    position = 0
    output = bytearray()

    def read_byte() -> int:
        nonlocal position
        if position >= len(raw):
            raise LzoError("LZO input overrun")
        value = raw[position]
        position += 1
        return value

    def read_length(low: int, bits: int) -> int:
        value = low & ((1 << bits) - 1)
        if value:
            return value
        zeros = 0
        byte = read_byte()
        while byte == 0:
            zeros += 1
            byte = read_byte()
        return (1 << bits) - 1 + 255 * zeros + byte

    def append_literals(count: int) -> None:
        nonlocal position
        if count < 0 or position + count > len(raw):
            raise LzoError("LZO input overrun")
        if len(output) + count > max_output:
            raise LzoError("LZO output exceeds its declared size")
        output.extend(raw[position:position + count])
        position += count

    state = 0
    if not raw:
        raise LzoError("LZO input is empty")
    if raw[0] > 17:
        position = 1
        count = raw[0] - 17
        append_literals(count)
        state = count if count < 4 else 4

    while True:
        token = read_byte()
        if token < 16 and state == 0:
            count = 3 + read_length(token, 4)
            append_literals(count)
            state = 4
            continue
        if token < 16:
            if state < 4:
                count = 2
                distance = 1 + (token >> 2) + (read_byte() << 2)
            else:
                count = 3
                distance = 2049 + (token >> 2) + (read_byte() << 2)
            literals = token & 3
        elif token >= 64:
            count = (token >> 5) + 1
            distance = 1 + ((token >> 2) & 7) + (read_byte() << 3)
            literals = token & 3
        elif token >= 32:
            count = 2 + read_length(token, 5)
            word = read_byte() | (read_byte() << 8)
            distance = 1 + (word >> 2)
            literals = word & 3
        else:
            count = 2 + read_length(token, 3)
            word = read_byte() | (read_byte() << 8)
            distance = ((token & 8) << 11) + (word >> 2)
            literals = word & 3
            if distance == 0:
                if count != 3:
                    raise LzoError("invalid LZO end marker")
                if position != len(raw):
                    raise LzoError("LZO input remains after the end marker")
                return bytes(output)
            distance += 16384
        if distance > len(output):
            raise LzoError("LZO copy reaches before the output")
        if len(output) + count + literals > max_output:
            raise LzoError("LZO output exceeds its declared size")
        remaining = count
        while remaining:
            start = len(output) - distance
            span = min(distance, remaining)
            output.extend(output[start:start + span])
            remaining -= span
        append_literals(literals)
        state = literals
