"""Server-initiated events: a transport primitive, not a match watcher."""
from __future__ import annotations

import io
import json
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from test_current_state import Reader
from ra2yr_agent.engine_port import EnginePort
from ra2yr_agent.mcp.server import MCPServer


def call(server, name, **arguments):
    response = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                              "params": {"name": name, "arguments": arguments}})
    return response["result"]


class EmitEventTests(unittest.TestCase):
    def test_returns_the_envelope_and_notifies_every_subscriber(self):
        port = EnginePort(Reader())
        first, second = [], []
        port.subscribe_events(first.append)
        port.subscribe_events(second.append)
        envelope = port.emit_event(event="building_ready", data={"type_id": "GAPOWR"})
        self.assertEqual(envelope["event"], "building_ready")
        self.assertEqual(envelope["data"], {"type_id": "GAPOWR"})
        self.assertEqual(first, [envelope])
        self.assertEqual(second, [envelope])

    def test_without_a_subscriber_the_call_still_succeeds(self):
        port = EnginePort(Reader())
        self.assertEqual(port.emit_event(event="unit_lost")["data"], None)

    def test_the_frame_is_the_last_observed_one_not_a_new_probe(self):
        reader = Reader()
        port = EnginePort(reader)
        self.assertEqual(port.emit_event(event="x")["frame"], 0)
        port.query_units()
        self.assertEqual(port.emit_event(event="x")["frame"], reader.state.current_frame)
        reads = reader.calls.count("game_state")
        port.emit_event(event="x")
        self.assertEqual(reader.calls.count("game_state"), reads)

    def test_the_name_and_payload_are_the_caller_convention(self):
        port = EnginePort(Reader())
        for name in ("building_ready", "player_defeated", "something_else", "任意名字"):
            self.assertEqual(port.emit_event(event=name)["event"], name)

    def test_the_payload_is_copied_on_the_way_out(self):
        port = EnginePort(Reader())
        received = []
        port.subscribe_events(received.append)
        payload = {"nested": {"value": 1}}
        envelope = port.emit_event(event="x", data=payload)
        payload["nested"]["value"] = 2
        received[0]["data"]["nested"]["value"] = 3
        self.assertEqual(envelope["data"]["nested"]["value"], 1)
        self.assertEqual(received[0]["data"]["nested"]["value"], 3)

    def test_invalid_arguments_are_rejected_before_any_delivery(self):
        port = EnginePort(Reader())
        received = []
        port.subscribe_events(received.append)
        for arguments in ({"event": ""}, {"event": "   "}, {"event": 3},
                          {"event": "x" * 65}, {"event": "x", "data": [1]},
                          {"event": "x", "data": {"bad": object()}}):
            with self.subTest(arguments=arguments), self.assertRaises(ValueError):
                port.emit_event(**arguments)
        self.assertEqual(received, [])

    def test_a_non_callable_subscriber_is_refused(self):
        with self.assertRaisesRegex(ValueError, "callable"):
            EnginePort(Reader()).subscribe_events(None)


class McpNotificationTests(unittest.TestCase):
    def server(self, reader=None):
        stream = io.StringIO()
        return MCPServer(EnginePort(reader or Reader()), output=stream), stream

    def frames(self, stream):
        return [json.loads(line) for line in stream.getvalue().splitlines() if line]

    def test_the_tool_writes_a_notification_and_then_a_response(self):
        server, stream = self.server()
        result = call(server, "emit_event", event="building_ready",
                      data={"line": "structures"})
        self.assertFalse(result["isError"])
        self.assertEqual(result["structuredContent"]["event"], "building_ready")
        frames = self.frames(stream)
        self.assertEqual([frame.get("method") for frame in frames],
                         ["notifications/message"])
        notification = frames[0]
        self.assertEqual(notification["jsonrpc"], "2.0")
        self.assertNotIn("id", notification)
        self.assertEqual(notification["params"]["logger"], "ra2yr.events")
        self.assertEqual(notification["params"]["data"]["data"], {"line": "structures"})

    def test_emit_event_is_dispatched_to_the_port_not_the_process_manager(self):
        server, stream = self.server()
        call(server, "emit_event", event="x")
        self.assertIn("notifications/message", stream.getvalue())

    def test_invalid_arguments_become_tool_errors_without_a_notification(self):
        server, stream = self.server()
        for arguments in ({"event": ""}, {"event": "x" * 65},
                          {"event": "x", "data": [1]}, {}):
            with self.subTest(arguments=arguments):
                self.assertTrue(call(server, "emit_event", **arguments)["isError"])
        self.assertEqual(stream.getvalue(), "")

    def test_unknown_arguments_and_missing_payload_are_rejected(self):
        server, _ = self.server()
        self.assertTrue(call(server, "emit_event", event="x", extra=1)["isError"])
        self.assertTrue(call(server, "emit_event")["isError"])

    def test_without_an_output_stream_nothing_is_written_and_nothing_raises(self):
        server = MCPServer(EnginePort(Reader()))
        self.assertFalse(call(server, "emit_event", event="x")["isError"])

    def test_initialize_declares_logging_and_accepts_set_level(self):
        server, _ = self.server()
        initialized = server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                     "params": {"protocolVersion": "2025-11-25"}})
        self.assertIn("logging", initialized["result"]["capabilities"])
        level = server.handle({"jsonrpc": "2.0", "id": 2, "method": "logging/setLevel",
                               "params": {"level": "debug"}})
        self.assertEqual(level["result"], {})

    def test_notifications_are_written_before_the_matching_response(self):
        server = MCPServer(EnginePort(Reader()), output=io.StringIO())
        source = io.StringIO(json.dumps({
            "jsonrpc": "2.0", "id": 7, "method": "tools/call",
            "params": {"name": "emit_event", "arguments": {"event": "x"}},
        }) + "\n")
        sink = io.StringIO()
        server.run(source, sink)
        frames = [json.loads(line) for line in sink.getvalue().splitlines() if line]
        self.assertEqual(frames[0]["method"], "notifications/message")
        self.assertEqual(frames[1]["id"], 7)


if __name__ == "__main__":
    unittest.main()
