"""Framing and handshake checks for the loopback WebSocket client."""

from __future__ import annotations

import base64
import hashlib
from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ra2yr_agent.engine.ra2yrcpp.websocket import (
    GUID,
    OP_BINARY,
    OP_CLOSE,
    OP_PING,
    OP_PONG,
    WebSocketConnection,
    WebSocketError,
    _mask,
)


class FakeSocket:
    def __init__(self, incoming=b""):
        self.incoming = bytearray(incoming)
        self.sent = bytearray()
        self.closed = False

    def recv(self, count):
        data = bytes(self.incoming[:count])
        del self.incoming[:count]
        return data

    def sendall(self, data):
        self.sent += data

    def settimeout(self, _timeout):
        pass

    def close(self):
        self.closed = True


def server_frame(opcode, payload, *, fin=True):
    """Server frames are never masked."""
    header = bytearray([(0x80 if fin else 0x00) | opcode])
    length = len(payload)
    if length < 126:
        header.append(length)
    elif length < 65536:
        header.append(126)
        header += struct.pack("!H", length)
    else:
        header.append(127)
        header += struct.pack("!Q", length)
    return bytes(header) + payload


def parse_client_frame(data):
    first, second = data[0], data[1]
    assert second & 0x80, "client frames must be masked"
    length = second & 0x7F
    offset = 2
    if length == 126:
        length = struct.unpack("!H", data[offset:offset + 2])[0]
        offset += 2
    elif length == 127:
        length = struct.unpack("!Q", data[offset:offset + 8])[0]
        offset += 8
    key = data[offset:offset + 4]
    offset += 4
    return first & 0x0F, _mask(data[offset:offset + length], key)


class FrameTests(unittest.TestCase):
    def test_client_frames_are_masked_and_round_trip(self):
        for payload in (b"", b"x", b"a" * 125, b"b" * 126, b"c" * 70000):
            with self.subTest(length=len(payload)):
                opcode, decoded = parse_client_frame(
                    WebSocketConnection._frame(OP_BINARY, payload))
                self.assertEqual(opcode, OP_BINARY)
                self.assertEqual(decoded, payload)

    def test_mask_is_symmetric(self):
        payload = b"hello bridge"
        key = b"\x01\x02\x03\x04"
        self.assertEqual(_mask(_mask(payload, key), key), payload)

    def test_recv_assembles_fragments(self):
        connection = WebSocketConnection("127.0.0.1", 1)
        connection._socket = FakeSocket(
            server_frame(OP_BINARY, b"hel", fin=False)
            + server_frame(0x0, b"lo", fin=True))
        self.assertEqual(connection.recv(), b"hello")

    def test_recv_answers_ping_before_the_message(self):
        connection = WebSocketConnection("127.0.0.1", 1)
        socket = FakeSocket(server_frame(OP_PING, b"ping")
                            + server_frame(OP_BINARY, b"payload"))
        connection._socket = socket
        self.assertEqual(connection.recv(), b"payload")
        self.assertEqual(socket.sent[0] & 0x0F, OP_PONG)

    def test_recv_reports_close(self):
        connection = WebSocketConnection("127.0.0.1", 1)
        connection._socket = FakeSocket(server_frame(OP_CLOSE, b""))
        with self.assertRaisesRegex(WebSocketError, "closed"):
            connection.recv()

    def test_recv_rejects_an_oversized_frame(self):
        connection = WebSocketConnection("127.0.0.1", 1)
        header = bytearray([0x80 | OP_BINARY, 127])
        header += struct.pack("!Q", 65 * 1024 * 1024)
        connection._socket = FakeSocket(bytes(header))
        with self.assertRaisesRegex(WebSocketError, "size limit"):
            connection.recv()

    def test_close_sends_a_close_frame(self):
        connection = WebSocketConnection("127.0.0.1", 1)
        socket = FakeSocket()
        connection._socket = socket
        connection.close()
        self.assertEqual(socket.sent[0] & 0x0F, OP_CLOSE)
        self.assertTrue(socket.closed)


class HandshakeTests(unittest.TestCase):
    @staticmethod
    def accept_for(key):
        return base64.b64encode(
            hashlib.sha1((key + GUID).encode("ascii")).digest()).decode("ascii")

    def test_correct_accept_key_is_accepted(self):
        key = "dGhlIHNhbXBsZSBub25jZQ=="
        header = ("HTTP/1.1 101 Switching Protocols\r\n"
                  f"Sec-WebSocket-Accept: {self.accept_for(key)}").encode()
        WebSocketConnection._check_handshake(header, key)

    def test_wrong_accept_key_is_rejected(self):
        header = (b"HTTP/1.1 101 Switching Protocols\r\n"
                  b"Sec-WebSocket-Accept: nonsense")
        with self.assertRaisesRegex(WebSocketError, "accept key"):
            WebSocketConnection._check_handshake(header, "abc")

    def test_refused_upgrade_is_rejected(self):
        with self.assertRaisesRegex(WebSocketError, "refused"):
            WebSocketConnection._check_handshake(b"HTTP/1.1 400 Bad Request", "abc")

    def test_short_handshake_reads_until_the_blank_line(self):
        socket = FakeSocket(b"HTTP/1.1 101 Switching")
        with self.assertRaises(WebSocketError):
            WebSocketConnection._read_headers(socket)
        socket = FakeSocket(b"HTTP/1.1 101 OK\r\nA: b\r\n\r\nrest")
        self.assertEqual(WebSocketConnection._read_headers(socket),
                         b"HTTP/1.1 101 OK\r\nA: b")


if __name__ == "__main__":
    unittest.main()
