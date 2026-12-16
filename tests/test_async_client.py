"""Submit-and-poll behaviour of the async RA2YRCpp client."""

from __future__ import annotations

from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ra2yr_agent.engine.ra2yrcpp import async_client as ac_module
from ra2yr_agent.engine.ra2yrcpp.async_client import RA2YRCppAsyncClient
from ra2yr_agent.engine.ra2yrcpp.client import RA2YRCppError
from ra2yr_agent.engine.ra2yrcpp.protocol import ProtocolBootstrapError, load_protocol

try:
    PROTO = load_protocol()
except ProtocolBootstrapError:  # noqa: BLE001 - the engine build is optional here
    PROTO = None

requires_proto = unittest.skipUnless(PROTO is not None, "engine build is required")


class FakeConnection:
    def __init__(self, replies):
        self.replies = list(replies)
        self.sent = []
        self.connected = False
        self.closed = False

    def connect(self):
        self.connected = True

    def send(self, payload):
        self.sent.append(payload)

    def recv(self, deadline=None):
        if not self.replies:
            raise AssertionError("the client read more replies than the test provided")
        return self.replies.pop(0)

    def close(self):
        self.closed = True


def response(body):
    envelope = PROTO.core.Response(code=PROTO.core.OK)
    if body is not None:
        envelope.body.Pack(body)
    return envelope.SerializeToString()


def ack(command_id=7, queue_id=3):
    return response(PROTO.core.RunCommandAck(id=command_id, queue_id=queue_id))


def poll(results):
    body = PROTO.core.PollResults()
    for command_id, payload in results:
        item = body.result.results.add()
        item.command_id = command_id
        item.result_code = PROTO.core.OK
        if payload is not None:
            item.result.Pack(payload)
    return response(body)


@requires_proto
class AsyncClientTests(unittest.TestCase):
    def build(self, replies, *, timeout=5.0):
        connection = FakeConnection(replies)
        client = RA2YRCppAsyncClient(host="127.0.0.1", port=1, timeout=timeout,
                                     connection=connection)
        return client, connection

    def request(self, **kwargs):
        return PROTO.list_buildable.ListBuildable(**kwargs)

    def test_result_is_matched_by_command_id(self):
        answer = self.request(include_unavailable=True)
        client, connection = self.build([
            ack(command_id=7, queue_id=3),
            poll([(99, None)]),
            poll([(7, answer)]),
        ])
        returned = client.execute(answer)
        self.assertTrue(returned.include_unavailable)
        self.assertEqual(len(connection.sent), 3)
        self.assertFalse(client.retired)

    def test_empty_polls_are_retried_without_resending_the_command(self):
        answer = self.request()
        client, connection = self.build([
            ack(),
            poll([]),
            poll([]),
            poll([(7, answer)]),
        ])
        client.execute(answer)
        # one submit plus three polls; the command itself is sent exactly once
        self.assertEqual(len(connection.sent), 4)
        submitted = PROTO.core.Command()
        submitted.ParseFromString(connection.sent[0])
        self.assertEqual(submitted.command_type, PROTO.core.CLIENT_COMMAND)
        self.assertFalse(submitted.blocking)

    def test_failed_command_raises_the_engine_message(self):
        body = PROTO.core.PollResults()
        item = body.result.results.add()
        item.command_id = 7
        item.result_code = PROTO.core.ERROR
        item.error_message = "no factory"
        client, _ = self.build([ack(), response(body)])
        with self.assertRaisesRegex(RA2YRCppError, "no factory"):
            client.execute(self.request())

    def test_unknown_completion_retires_the_connection(self):
        client, _ = self.build([ack()], timeout=5.0)
        # The patch is process-wide, so background threads (the log writer
        # samples it) must not consume the scripted values; only this thread's
        # calls decide whether the deadline passed.
        main = threading.get_ident()
        clock = iter([0.0] + [999.0] * 8)  # deadline passes before the first poll
        monotonic = lambda: next(clock) if threading.get_ident() == main else 999.0
        with patch.object(ac_module.time, "monotonic", side_effect=monotonic):
            with self.assertRaisesRegex(RA2YRCppError, "completion is unknown"):
                client.execute(self.request())
        self.assertTrue(client.retired)
        with self.assertRaisesRegex(RA2YRCppError, "was retired"):
            client.execute(self.request())

    def assert_unknown_submission(self, client, connection, *, sends):
        """A send attempt without a trusted completion must never be retried."""
        with self.assertRaises(RA2YRCppError) as caught:
            client.execute(PROTO.commands_game.UnitOrder())
        self.assertIn("unknown", str(caught.exception))
        self.assertIn("retry", str(caught.exception))
        self.assertTrue(client.retired)
        self.assertEqual(len(connection.sent), sends)
        with self.assertRaisesRegex(RA2YRCppError, "was retired"):
            client.execute(PROTO.commands_game.UnitOrder())
        self.assertEqual(len(connection.sent), sends)

    def test_connect_failure_leaves_the_client_reusable(self):
        client, connection = self.build([])
        with patch.object(connection, "connect", side_effect=OSError("handshake failed")):
            with self.assertRaisesRegex(RA2YRCppError, "handshake failed"):
                client.execute(self.request())
        self.assertFalse(client.retired)
        self.assertEqual(connection.sent, [])
        # The failed handshake did not submit anything; a fresh connection may
        # carry a subsequent, distinct request without replaying the old one.
        connection.replies.extend([ack(), poll([(7, self.request())])])
        client.execute(self.request())
        self.assertEqual(len(connection.sent), 2)

    def test_send_failure_is_unknown_and_retires_the_connection(self):
        client, connection = self.build([])
        send = connection.send

        def partial_send(payload):
            send(payload)
            raise OSError("sendall failed after partial write")

        with patch.object(connection, "send", side_effect=partial_send):
            self.assert_unknown_submission(client, connection, sends=1)

    def test_lost_ack_after_send_is_unknown_and_retires(self):
        client, connection = self.build([])
        with patch.object(connection, "recv", side_effect=TimeoutError("RunCommandAck lost")):
            self.assert_unknown_submission(client, connection, sends=1)

    def test_bad_ack_payload_is_unknown_and_retires(self):
        for payload in (b"\xff", response(PROTO.commands_game.UnitOrder())):
            with self.subTest(payload=payload):
                client, connection = self.build([payload])
                self.assert_unknown_submission(client, connection, sends=1)

    def test_lost_poll_reply_is_unknown_and_retires(self):
        client, connection = self.build([])
        calls = iter([ack(), TimeoutError("poll result lost")])

        def recv(deadline=None):
            reply = next(calls)
            if isinstance(reply, Exception):
                raise reply
            return reply

        with patch.object(connection, "recv", side_effect=recv):
            self.assert_unknown_submission(client, connection, sends=2)

    def test_bad_poll_payload_or_matching_result_is_unknown_and_retires(self):
        cases = [
            [ack(), b"\xff"],
            [ack(), response(PROTO.commands_game.UnitOrder())],
            [ack(), poll([(7, PROTO.list_buildable.ListBuildable())])],
        ]
        for replies in cases:
            with self.subTest(replies=replies):
                client, connection = self.build(replies)
                self.assert_unknown_submission(client, connection, sends=2)

    def test_known_engine_error_finishes_the_request_and_allows_a_distinct_order(self):
        body = PROTO.core.PollResults()
        item = body.result.results.add()
        item.command_id = 7
        item.result_code = PROTO.core.ERROR
        item.error_message = "target is no longer on the map"
        next_order = PROTO.commands_game.UnitOrder(submitted=True)
        client, connection = self.build([
            ack(), response(body), ack(command_id=8), poll([(8, next_order)]),
        ])
        with self.assertRaisesRegex(RA2YRCppError, "target is no longer on the map"):
            client.execute(PROTO.commands_game.UnitOrder())
        self.assertFalse(client.retired)
        result = client.execute(PROTO.commands_game.UnitOrder())
        self.assertTrue(result.submitted)
        self.assertEqual(len(connection.sent), 4)
        submits = []
        for payload in connection.sent:
            envelope = PROTO.core.Command()
            envelope.ParseFromString(payload)
            submits.append(envelope.command_type)
        self.assertEqual(submits, [PROTO.core.CLIENT_COMMAND, PROTO.core.POLL_BLOCKING,
                                   PROTO.core.CLIENT_COMMAND, PROTO.core.POLL_BLOCKING])

    def test_non_allowlisted_command_is_refused_before_connecting(self):
        client, connection = self.build([])
        with self.assertRaisesRegex(RA2YRCppError, "not an allowed"):
            client.execute(PROTO.commands_yr.GetGameState())
        self.assertFalse(connection.connected)
        self.assertEqual(connection.sent, [])


if __name__ == "__main__":
    unittest.main()
