"""Agent notices: an Action-side primitive, not a match watcher."""
from __future__ import annotations

import io
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from test_current_state import Reader
from ra2yr_agent.engine_port import EnginePort
from ra2yr_agent.mcp.catalog import build_catalog
from ra2yr_agent.mcp.server import MCPServer


class NotifyAgentTests(unittest.TestCase):
    def test_returns_the_envelope_and_notifies_every_subscriber(self):
        port = EnginePort(Reader())
        first, second = [], []
        port.subscribe_notices(first.append)
        port.subscribe_notices(second.append)
        envelope = port.notify_agent(notice="building_ready", data={"type_id": "GAPOWR"})
        self.assertEqual(envelope["notice"], "building_ready")
        self.assertEqual(envelope["data"], {"type_id": "GAPOWR"})
        self.assertIs(envelope["urgent"], False)
        self.assertEqual(first, [envelope])
        self.assertEqual(second, [envelope])

    def test_without_a_subscriber_the_call_still_succeeds(self):
        port = EnginePort(Reader())
        self.assertEqual(port.notify_agent(notice="unit_lost")["data"], None)

    def test_the_frame_is_the_last_observed_one_not_a_new_probe(self):
        reader = Reader()
        port = EnginePort(reader)
        self.assertEqual(port.notify_agent(notice="x")["frame"], 0)
        port.query_units()
        self.assertEqual(port.notify_agent(notice="x")["frame"], reader.state.current_frame)
        reads = reader.calls.count("game_state")
        port.notify_agent(notice="x")
        self.assertEqual(reader.calls.count("game_state"), reads)

    def test_an_explicit_frame_is_kept_without_touching_observations(self):
        port = EnginePort(Reader())
        self.assertEqual(port.notify_agent(notice="x", frame=812)["frame"], 812)
        self.assertEqual(port._frame, 0)

    def test_urgent_is_carried_through_as_the_callers_preference(self):
        port = EnginePort(Reader())
        received = []
        port.subscribe_notices(received.append)
        self.assertIs(port.notify_agent(notice="x")["urgent"], False)
        self.assertIs(port.notify_agent(notice="x", urgent=True)["urgent"], True)
        self.assertEqual([item["urgent"] for item in received], [False, True])

    def test_the_name_and_payload_are_the_caller_convention(self):
        port = EnginePort(Reader())
        for name in ("building_ready", "player_defeated", "something_else", "任意名字"):
            self.assertEqual(port.notify_agent(notice=name)["notice"], name)

    def test_the_payload_is_copied_on_the_way_out(self):
        port = EnginePort(Reader())
        received = []
        port.subscribe_notices(received.append)
        payload = {"nested": {"value": 1}}
        envelope = port.notify_agent(notice="x", data=payload)
        payload["nested"]["value"] = 2
        received[0]["data"]["nested"]["value"] = 3
        self.assertEqual(envelope["data"]["nested"]["value"], 1)
        self.assertEqual(received[0]["data"]["nested"]["value"], 3)

    def test_invalid_arguments_are_rejected_before_any_delivery(self):
        port = EnginePort(Reader())
        received = []
        port.subscribe_notices(received.append)
        for arguments in ({"notice": ""}, {"notice": "   "}, {"notice": 3},
                          {"notice": "x" * 65}, {"notice": "x", "data": [1]},
                          {"notice": "x", "data": {"bad": object()}},
                          {"notice": "x", "urgent": "yes"},
                          {"notice": "x", "urgent": 1},
                          {"notice": "x", "frame": -1}):
            with self.subTest(arguments=arguments), self.assertRaises(ValueError):
                port.notify_agent(**arguments)
        self.assertEqual(received, [])

    def test_a_non_callable_subscriber_is_refused(self):
        with self.assertRaisesRegex(ValueError, "callable"):
            EnginePort(Reader()).subscribe_notices(None)


class McpNoticeTests(unittest.TestCase):
    def server(self, reader=None):
        stream = io.StringIO()
        return MCPServer(EnginePort(reader or Reader()), output=stream), stream

    def frames(self, stream):
        return [json.loads(line) for line in stream.getvalue().splitlines() if line]

    def test_an_action_notice_reaches_the_client(self):
        # notify_agent is an Action-side API, not a tool: nothing here is a tool call.
        server, stream = self.server()
        port = server._port()
        port.notify_agent(notice="building_ready", data={"line": "structures"})
        frames = self.frames(stream)
        self.assertEqual([frame.get("method") for frame in frames],
                         ["notifications/message"])
        notification = frames[0]
        self.assertEqual(notification["jsonrpc"], "2.0")
        self.assertNotIn("id", notification)
        self.assertEqual(notification["params"]["logger"], "ra2yr.notices")
        self.assertEqual(notification["params"]["data"]["data"], {"line": "structures"})
        self.assertIs(notification["params"]["data"]["urgent"], False)

    def test_notify_agent_is_not_registered_as_a_model_tool(self):
        names = [tool["name"] for tool in build_catalog().tools]
        self.assertNotIn("notify_agent", names)
        self.assertNotIn("emit_event", names)

    def test_an_invalid_notice_raises_to_the_action_and_writes_nothing(self):
        server, stream = self.server()
        port = server._port()
        for arguments in ({"notice": ""}, {"notice": "x" * 65},
                          {"notice": "x", "data": [1]},
                          {"notice": "x", "urgent": "true"}):
            with self.subTest(arguments=arguments), self.assertRaises(ValueError):
                port.notify_agent(**arguments)
        self.assertEqual(stream.getvalue(), "")

    def test_without_an_output_stream_the_action_still_succeeds(self):
        server = MCPServer(EnginePort(Reader()))
        envelope = server._port().notify_agent(notice="x")
        self.assertEqual(envelope["notice"], "x")

    def test_initialize_declares_logging_and_accepts_set_level(self):
        server, _ = self.server()
        initialized = server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                     "params": {"protocolVersion": "2025-11-25"}})
        self.assertIn("logging", initialized["result"]["capabilities"])
        level = server.handle({"jsonrpc": "2.0", "id": 2, "method": "logging/setLevel",
                               "params": {"level": "debug"}})
        self.assertEqual(level["result"], {})

    def test_a_notice_shares_the_stream_with_responses(self):
        server = MCPServer(EnginePort(Reader()), output=io.StringIO())
        def source():
            yield json.dumps({
                "jsonrpc": "2.0", "id": 7, "method": "tools/list",
            }) + "\n"
            server._port().notify_agent(notice="x")
        sink = io.StringIO()
        server.run(source(), sink)
        frames = [json.loads(line) for line in sink.getvalue().splitlines() if line]
        self.assertEqual(frames[0]["id"], 7)
        self.assertEqual(frames[1]["method"], "notifications/message")


if __name__ == "__main__":
    unittest.main()
