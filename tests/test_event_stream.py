"""Offline checks for the push protocol, shutdown and MCP stream ownership."""

from io import StringIO
import json
from types import SimpleNamespace
import time
from threading import Event, Thread
import unittest
from unittest.mock import patch

from ra2yr_agent.engine.ra2yrcpp.events import EventStreamClient
from ra2yr_agent.engine.ra2yrcpp.protocol import load_protocol, ProtocolBootstrapError
from ra2yr_agent.engine.ra2yrcpp.websocket import WebSocketConnection, WebSocketError
from ra2yr_agent.engine_port import EnginePort
from ra2yr_agent.mcp.catalog import build_catalog
from ra2yr_agent.mcp.server import MCPServer

try:
    CORE = load_protocol().core
    if not hasattr(CORE, "EventStreamMessage"):
        CORE = None
except ProtocolBootstrapError:
    CORE = None


class StreamConnection:
    def __init__(self, messages):
        self.messages = iter(message.SerializeToString() for message in messages)
        self.timeout = "unchanged"

    def recv(self):
        return next(self.messages)

    def set_read_timeout(self, timeout):
        self.timeout = timeout


@unittest.skipUnless(CORE is not None, "event protocol bindings require an engine build")
class EventStreamTests(unittest.TestCase):
    def setUp(self):
        self.received = []
        self.client = EventStreamClient("127.0.0.1", 14521, self.received.append)

    def hello(self, sequence=0, stream="test"):
        message = CORE.EventStreamMessage(stream_id=stream, sequence=sequence)
        message.hello.protocol_version = 1
        return message

    def event(self, sequence=1, stream="test", frame=99):
        message = CORE.EventStreamMessage(stream_id=stream, sequence=sequence)
        message.event.event = "example"
        message.event.frame = frame
        message.event.data.fields["line"].string_value = "structures"
        return message

    def receive_all(self, messages):
        connection = StreamConnection(messages)
        with self.assertRaises(StopIteration):
            self.client._receive(connection, CORE)
        self.assertIsNone(connection.timeout)

    def test_event_arrives_without_query_and_keeps_source_frame(self):
        self.receive_all([self.hello(), self.event()])
        self.assertEqual(self.received, [{"event": "example", "frame": 99,
                                         "data": {"line": "structures"}, "interrupt": False}])

    def test_events_reach_the_model_through_the_catalog_handlers(self):
        cases = [
            ("building_ready_to_place", {"type_id": "GAPOWR", "type_name": "Test Building",
                                         "line": "structures", "house_id": 0}, False),
            ("building_ready_to_place", {"type_id": "GAPILL", "line": "defense"}, False),
            ("unit_lost", {"house_id": 0, "type_id": "MTNK",
                           "type_name": "Grizzly Tank", "kind": "unit"}, False),
            ("unit_lost", {"type_id": "MTNK"}, False),
            ("player_defeated", {"house_id": 0, "is_local": True}, True),
            ("player_defeated", {"house_id": 1, "is_local": False}, False),
        ]
        for name in ("match_loading", "match_started", "match_ended"):
            cases.append((name, {"match_id": 7, "stage": name, "house_id": 0,
                                 "result": "victory"}, name == "match_ended"))
        for name, payload, urgent in cases:
            with self.subTest(event=name, payload=payload):
                sent = []
                port = EnginePort(reader=SimpleNamespace(), notice_sink=sent.append)
                catalog = build_catalog()
                catalog.install(port)
                try:
                    self.client = EventStreamClient("127.0.0.1", 14521,
                                                    port._deliver_event)
                    message = self.event(frame=12345)
                    message.event.event = name
                    message.event.data.Clear()
                    message.event.data.update({**payload, "pointer_self": 123,
                                                "unrelated": "dropped"})
                    self.receive_all([self.hello(), message])
                finally:
                    catalog.close()
                    port.close()
                self.assertEqual(len(sent), 1)
                envelope = sent[0]
                self.assertEqual(envelope["notice"], name)
                self.assertEqual(envelope["frame"], 12345)
                self.assertIs(envelope["urgent"], urgent)
                self.assertEqual(envelope["data"], payload)
                for key in ("house_id", "match_id"):
                    if key in payload:
                        self.assertIsInstance(envelope["data"][key], int)
                self.assertEqual(port._frame, 0)

    def test_explicit_gap_is_not_reported_twice(self):
        gap = CORE.EventStreamMessage(stream_id="test", sequence=3)
        gap.gap.dropped = 3
        self.receive_all([self.hello(), gap, self.event(sequence=4)])
        self.assertEqual([e["event"] for e in self.received], ["event_stream_gap", "example"])
        self.assertEqual(self.received[0]["data"]["dropped"], 3)

    def test_sequence_hole_requires_resync(self):
        self.receive_all([self.hello(), self.event(sequence=3)])
        self.assertEqual(self.received[0]["data"]["dropped"], 2)

    def test_reconnect_reports_loss_of_continuity_without_replay(self):
        self.receive_all([self.hello(), self.event()])
        self.receive_all([self.hello(sequence=7, stream="next")])
        status = self.received[-1]
        self.assertEqual(status["event"], "event_stream_resync_required")
        self.assertEqual(status["data"]["previous_sequence"], 1)
        self.assertEqual(status["data"]["stream_id"], "next")

    def test_bad_version_identity_and_duplicate_sequence_are_rejected(self):
        bad = self.hello()
        bad.hello.protocol_version = 2
        cases = [[bad], [self.event()], [self.hello(), self.event(stream="other")],
                 [self.hello(), self.event(), self.event()]]
        for messages in cases:
            with self.subTest(messages=messages), self.assertRaises(WebSocketError):
                self.client._receive(StreamConnection(messages), CORE)

    def test_empty_and_oversized_records_are_rejected(self):
        for payload in (b"", b"x" * (65536 + 1), b"\xff"):
            with self.subTest(size=len(payload)), self.assertRaises(WebSocketError):
                self.client._decode(payload, CORE)

    def test_close_unblocks_idle_receiver_and_start_is_idempotent(self):
        ready, aborted = Event(), Event()
        hello = self.hello().SerializeToString()
        class IdleConnection:
            def __init__(self, *_args, **_kwargs):
                self.first = True
            def connect(self):
                pass
            def recv(self):
                if self.first:
                    self.first = False
                    return hello
                ready.set()
                if not aborted.wait(2):
                    raise AssertionError("receiver was not interrupted")
                raise WebSocketError("closed")
            def set_read_timeout(self, _timeout):
                pass
            def abort(self):
                aborted.set()
        with patch("ra2yr_agent.engine.ra2yrcpp.events.WebSocketConnection", IdleConnection), \
                patch("ra2yr_agent.engine.ra2yrcpp.events.port_open", return_value=True):
            try:
                self.client.start()
                original = self.client._thread
                self.client.start()
                self.assertIs(self.client._thread, original)
                self.assertTrue(ready.wait(1))
            finally:
                self.client.close()
            self.assertFalse(self.client._thread.is_alive())
            self.client.close()

    def test_receiver_waits_for_the_game_before_connecting(self):
        """A closed bridge means nothing to stream: no attempt, and no warning."""
        attempts = []

        class CountingConnection:
            def __init__(self, *_args, **_kwargs):
                attempts.append(1)

        with patch("ra2yr_agent.engine.ra2yrcpp.events.WebSocketConnection",
                   CountingConnection), \
                patch("ra2yr_agent.engine.ra2yrcpp.events.port_open", return_value=False):
            try:
                self.client.start()
                time.sleep(0.1)
            finally:
                self.client.close()
        self.assertEqual(attempts, [])
        self.assertFalse(self.client._thread.is_alive())

    def test_subscriber_failure_does_not_stop_delivery(self):
        self.client._sink = lambda _: (_ for _ in ()).throw(ValueError("bad sink"))
        with self.assertLogs("ra2yr_agent.engine.ra2yrcpp.events", level="ERROR"):
            self.receive_all([self.hello(), self.event()])
        self.assertEqual(self.client._previous_sequence, 1)


class EventPortTests(unittest.TestCase):
    def test_source_frame_does_not_change_observation_cache(self):
        events = []
        port = EnginePort(reader=SimpleNamespace(), notice_sink=events.append)
        port.notify_agent(notice="example", frame=812)
        self.assertEqual(events[0]["frame"], 812)
        self.assertEqual(port._frame, 0)
        self.assertEqual(port.notify_agent(notice="local")["frame"], 0)
        for value in (True, -1, 1.5, 1 << 64):
            with self.subTest(value=value), self.assertRaises(ValueError):
                port.notify_agent(notice="bad", frame=value)
        port.close()
        port.close()

    def test_mcp_starts_receiver_on_first_tool_use_and_closes_on_eof(self):
        calls = []

        def subscribe(_handler):
            calls.append("subscribe")
            return lambda: calls.append("unsubscribe")

        port = SimpleNamespace(set_notice_sink=lambda _sink: None,
                               subscribe_events=subscribe,
                               start_events=lambda: calls.append("start"),
                               close=lambda: calls.append("close"))
        server = MCPServer(engine_port=port)
        # Initialization alone no longer starts the receiver.
        server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"})
        self.assertNotIn("start", calls)
        server._port()
        event_actions = sum(action.handles_events for action in server._catalog.actions.values())
        self.assertEqual(calls, ["subscribe"] * event_actions + ["start"])
        server.run(StringIO(""), StringIO())
        self.assertEqual(calls, ["subscribe"] * event_actions + ["start", "close"]
                         + ["unsubscribe"] * event_actions)
        self.assertIsNone(server._output)

    def test_notifications_and_responses_share_one_writer(self):
        sink = StringIO()
        server = MCPServer(output=sink)
        def notify():
            for i in range(100):
                server._notify({"notice": "example", "frame": i})
        worker = Thread(target=notify)
        worker.start()
        for i in range(100):
            server._write({"jsonrpc": "2.0", "id": i, "result": {}})
        worker.join()
        messages = [json.loads(line) for line in sink.getvalue().splitlines()]
        self.assertEqual(len(messages), 200)
        self.assertEqual(sum("method" in message for message in messages), 100)

    def test_upgrade_preserves_first_pushed_frame(self):
        class Socket:
            def __init__(self):
                self.data = b"HTTP/1.1 101 OK\r\nA: b\r\n\r\n\x82\x05hello"
            def recv(self, count):
                result, self.data = self.data[:count], self.data[count:]
                return result
        sock = Socket()
        connection = WebSocketConnection("127.0.0.1", 1)
        header = connection._read_headers(sock, connection._incoming)
        connection._socket = sock
        self.assertEqual(header, b"HTTP/1.1 101 OK\r\nA: b")
        self.assertEqual(connection.recv(), b"hello")


if __name__ == "__main__":
    unittest.main()
