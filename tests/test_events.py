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
        self.assertIs(envelope["interrupt"], False)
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

    def test_interrupt_is_carried_through_as_the_callers_preference(self):
        port = EnginePort(Reader())
        received = []
        port.subscribe_events(received.append)
        self.assertIs(port.emit_event(event="x")["interrupt"], False)
        self.assertIs(port.emit_event(event="x", interrupt=True)["interrupt"], True)
        self.assertEqual([item["interrupt"] for item in received], [False, True])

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
                          {"event": "x", "data": {"bad": object()}},
                          {"event": "x", "interrupt": "yes"},
                          {"event": "x", "interrupt": 1}):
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

    def test_an_action_emitting_through_the_port_reaches_the_client(self):
        # emit_event is an Action-side API, not a tool: nothing here is a tool call.
        server, stream = self.server()
        port = server._port()
        port.emit_event(event="building_ready", data={"line": "structures"})
        frames = self.frames(stream)
        self.assertEqual([frame.get("method") for frame in frames],
                         ["notifications/message"])
        notification = frames[0]
        self.assertEqual(notification["jsonrpc"], "2.0")
        self.assertNotIn("id", notification)
        self.assertEqual(notification["params"]["logger"], "ra2yr.events")
        self.assertEqual(notification["params"]["data"]["data"], {"line": "structures"})
        self.assertIs(notification["params"]["data"]["interrupt"], False)

    def test_emit_event_is_not_registered_as_a_model_tool(self):
        from ra2yr_agent.mcp.server import TOOLS

        self.assertNotIn("emit_event", [tool["name"] for tool in TOOLS])

    def test_an_invalid_event_raises_to_the_action_and_writes_nothing(self):
        server, stream = self.server()
        port = server._port()
        for arguments in ({"event": ""}, {"event": "x" * 65},
                          {"event": "x", "data": [1]},
                          {"event": "x", "interrupt": "true"}):
            with self.subTest(arguments=arguments), self.assertRaises(ValueError):
                port.emit_event(**arguments)
        self.assertEqual(stream.getvalue(), "")

    def test_without_an_output_stream_the_action_still_succeeds(self):
        server = MCPServer(EnginePort(Reader()))
        envelope = server._port().emit_event(event="x")
        self.assertEqual(envelope["event"], "x")

    def test_initialize_declares_logging_and_accepts_set_level(self):
        server, _ = self.server()
        initialized = server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                     "params": {"protocolVersion": "2025-11-25"}})
        self.assertIn("logging", initialized["result"]["capabilities"])
        level = server.handle({"jsonrpc": "2.0", "id": 2, "method": "logging/setLevel",
                               "params": {"level": "debug"}})
        self.assertEqual(level["result"], {})

    def test_a_notification_shares_the_stream_with_responses(self):
        server = MCPServer(EnginePort(Reader()), output=io.StringIO())
        def source():
            yield json.dumps({
                "jsonrpc": "2.0", "id": 7, "method": "tools/list",
            }) + "\n"
            server._port().emit_event(event="x")
        sink = io.StringIO()
        server.run(source(), sink)
        frames = [json.loads(line) for line in sink.getvalue().splitlines() if line]
        self.assertEqual(frames[0]["id"], 7)
        self.assertEqual(frames[1]["method"], "notifications/message")

if __name__ == "__main__":
    unittest.main()
