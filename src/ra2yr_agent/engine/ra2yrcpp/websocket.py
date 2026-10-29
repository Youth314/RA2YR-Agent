"""Minimal RFC 6455 client for RA2YRCpp's local service.

Only what the loopback bridge needs: binary commands and pushed events with
masked client frames. Fragmentation, ping/pong and close are handled; text
messages and extensions are not.
"""

from __future__ import annotations

import base64
import hashlib
import os
import socket
import struct
import time

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MAX_MESSAGE_BYTES = 64 * 1024 * 1024

OP_CONTINUATION = 0x0
OP_TEXT = 0x1
OP_BINARY = 0x2
OP_CLOSE = 0x8
OP_PING = 0x9
OP_PONG = 0xA


class WebSocketError(RuntimeError):
    """The bridge connection failed or carried an unusable frame."""


def _mask(payload: bytes, key: bytes) -> bytes:
    if not payload:
        return b""
    repeated = (key * (len(payload) // len(key) + 1))[: len(payload)]
    return bytes(a ^ b for a, b in zip(payload, repeated))


class WebSocketConnection:
    def __init__(self, host: str, port: int, *, timeout: float = 5.0,
                 path: str = "/", max_message_bytes: int = MAX_MESSAGE_BYTES) -> None:
        self._host = host
        self._port = port
        self._timeout = timeout
        self._path = path
        self._max_message_bytes = max_message_bytes
        self._socket: socket.socket | None = None
        self._incoming = bytearray()

    # -- connection --------------------------------------------------------

    def connect(self) -> None:
        if self._socket is not None:
            return
        raw = socket.create_connection((self._host, self._port), self._timeout)
        # Publish the socket before the handshake so abort() can cancel a peer
        # that never finishes it.
        self._socket = raw
        try:
            raw.settimeout(self._timeout)
            key = base64.b64encode(os.urandom(16)).decode("ascii")
            request = (
                f"GET {self._path} HTTP/1.1\r\n"
                f"Host: {self._host}:{self._port}\r\n"
                "Upgrade: websocket\r\n"
                "Connection: Upgrade\r\n"
                f"Sec-WebSocket-Key: {key}\r\n"
                "Sec-WebSocket-Version: 13\r\n"
                "\r\n"
            )
            raw.sendall(request.encode("ascii"))
            self._incoming.clear()
            header = self._read_headers(raw, self._incoming)
            self._check_handshake(header, key)
        except BaseException:
            self._socket = None
            raw.close()
            raise

    @staticmethod
    def _read_headers(sock: socket.socket, remainder: bytearray | None = None) -> bytes:
        buffer = b""
        while b"\r\n\r\n" not in buffer:
            chunk = sock.recv(4096)
            if not chunk:
                raise WebSocketError("bridge closed during the handshake")
            buffer += chunk
            if len(buffer) > 65536:
                raise WebSocketError("bridge handshake response is too large")
        header, tail = buffer.split(b"\r\n\r\n", 1)
        if remainder is not None:
            remainder.extend(tail)
        return header

    @staticmethod
    def _check_handshake(header: bytes, key: str) -> None:
        try:
            lines = header.decode("latin-1").split("\r\n")
        except UnicodeDecodeError as exc:  # pragma: no cover - defensive
            raise WebSocketError("bridge handshake is not text") from exc
        status = lines[0].split(" ", 2)
        if len(status) < 2 or status[1] != "101":
            raise WebSocketError(f"bridge refused the upgrade: {lines[0]}")
        fields = {}
        for line in lines[1:]:
            name, _, value = line.partition(":")
            fields[name.strip().lower()] = value.strip()
        expected = base64.b64encode(
            hashlib.sha1((key + GUID).encode("ascii")).digest()).decode("ascii")
        if fields.get("sec-websocket-accept") != expected:
            raise WebSocketError("bridge handshake has an unexpected accept key")

    def close(self) -> None:
        sock, self._socket = self._socket, None
        if sock is None:
            return
        try:
            sock.sendall(self._frame(OP_CLOSE, b""))
        except OSError:
            pass
        finally:
            sock.close()

    def set_read_timeout(self, timeout: float | None) -> None:
        """Allow an idle event stream to wait without reconnecting on silence."""
        if self._socket is None:
            raise WebSocketError("bridge is not connected")
        self._socket.settimeout(timeout)

    def abort(self) -> None:
        """Unblock a receiver during shutdown without waiting for a close reply."""
        sock, self._socket = self._socket, None
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            finally:
                sock.close()

    # -- framing -----------------------------------------------------------

    @staticmethod
    def _frame(opcode: int, payload: bytes) -> bytes:
        header = bytearray([0x80 | opcode])
        length = len(payload)
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header += struct.pack("!H", length)
        else:
            header.append(0x80 | 127)
            header += struct.pack("!Q", length)
        key = os.urandom(4)
        header += key
        return bytes(header) + _mask(payload, key)

    def send(self, payload: bytes) -> None:
        if self._socket is None:
            raise WebSocketError("bridge is not connected")
        self._socket.sendall(self._frame(OP_BINARY, payload))

    def _read_exactly(self, count: int, deadline: float | None = None) -> bytes:
        if self._socket is None:
            raise WebSocketError("bridge is not connected")
        buffered = min(count, len(self._incoming))
        buffer = bytes(self._incoming[:buffered])
        del self._incoming[:buffered]
        sock = self._socket
        while len(buffer) < count:
            # Control frames keep arriving while the result never does, so the
            # budget is enforced per read rather than per message.
            if deadline is not None:
                left = deadline - time.monotonic()
                if left <= 0:
                    raise WebSocketError("bridge did not answer in time")
                sock.settimeout(left)
            try:
                chunk = sock.recv(count - len(buffer))
            except socket.timeout as exc:
                raise WebSocketError("bridge did not answer in time") from exc
            if not chunk:
                raise WebSocketError("bridge closed the connection")
            buffer += chunk
        return buffer

    def recv(self, deadline: float | None = None) -> bytes:
        """Read one complete binary message, optionally within a total budget."""
        message = bytearray()
        while True:
            first, second = self._read_exactly(2, deadline)
            fin = bool(first & 0x80)
            opcode = first & 0x0F
            masked = bool(second & 0x80)
            length = second & 0x7F
            if length == 126:
                length = struct.unpack("!H", self._read_exactly(2, deadline))[0]
            elif length == 127:
                length = struct.unpack("!Q", self._read_exactly(8, deadline))[0]
            if length > self._max_message_bytes:
                raise WebSocketError("bridge frame exceeds the size limit")
            key = self._read_exactly(4, deadline) if masked else b""
            payload = self._read_exactly(length, deadline) if length else b""
            if masked:
                payload = _mask(payload, key)

            if opcode == OP_CLOSE:
                raise WebSocketError("bridge closed the connection")
            if opcode == OP_PING:
                self.send_pong(payload)
                continue
            if opcode == OP_PONG:
                continue
            if opcode == OP_TEXT:
                raise WebSocketError("bridge sent text instead of a binary message")
            if opcode == OP_BINARY:
                message = bytearray(payload)
            elif opcode == OP_CONTINUATION:
                message += payload
            else:
                raise WebSocketError(f"unsupported bridge opcode {opcode:#x}")
            if len(message) > self._max_message_bytes:
                raise WebSocketError("bridge message exceeds the size limit")
            if fin:
                return bytes(message)

    def send_pong(self, payload: bytes) -> None:
        if self._socket is None:
            raise WebSocketError("bridge is not connected")
        self._socket.sendall(self._frame(OP_PONG, payload))

    def __enter__(self) -> "WebSocketConnection":
        self.connect()
        return self

    def __exit__(self, *_exc) -> None:
        self.close()
