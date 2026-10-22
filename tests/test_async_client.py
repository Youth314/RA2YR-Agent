"""Submit-and-poll behaviour of the async RA2YRCpp client."""

from __future__ import annotations

from pathlib import Path
import sys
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

    def recv(self):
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
        self.assertFalse(client.poisoned)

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

    def test_unknown_completion_poisons_the_connection(self):
        client, _ = self.build([ack()], timeout=5.0)
        clock = iter([0.0] + [999.0] * 8)  # deadline passes before the first poll
        with patch.object(ac_module.time, "monotonic", side_effect=lambda: next(clock)):
            with self.assertRaisesRegex(RA2YRCppError, "completion is unknown"):
                client.execute(self.request())
        self.assertTrue(client.poisoned)
        with self.assertRaisesRegex(RA2YRCppError, "never reported completion"):
            client.execute(self.request())

    def test_non_allowlisted_command_is_refused_before_connecting(self):
        client, connection = self.build([])
        with self.assertRaisesRegex(RA2YRCppError, "not an allowed"):
            client.execute(PROTO.commands_yr.GetGameState())
        self.assertFalse(connection.connected)
        self.assertEqual(connection.sent, [])


if __name__ == "__main__":
    unittest.main()
