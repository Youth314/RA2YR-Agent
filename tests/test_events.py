"""Notices (Action -> host) and game events (engine -> Actions) stay separate."""
from __future__ import annotations

import io
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from test_current_state import Reader
from ra2yr_agent.actions.events import BUILDING_READY
from ra2yr_agent.engine_port import EnginePort
from ra2yr_agent.mcp.catalog import build_catalog
from ra2yr_agent.mcp.server import MCPServer


class NotifyAgentTests(unittest.TestCase):
    def port(self):
        self.sent = []
        return EnginePort(Reader(), notice_sink=self.sent.append)

    def test_the_host_receives_the_envelope(self):
        port = self.port()
        envelope = port.notify_agent(notice="building_ready", data={"type_id": "GAPOWR"})
        self.assertEqual(envelope["notice"], "building_ready")
        self.assertEqual(envelope["data"], {"type_id": "GAPOWR"})
        self.assertIs(envelope["urgent"], False)
        self.assertEqual(self.sent, [envelope])

    def test_without_a_host_sink_the_call_still_succeeds(self):
        port = EnginePort(Reader())
        self.assertEqual(port.notify_agent(notice="unit_lost")["data"], None)

    def test_the_frame_is_the_last_observed_one_not_a_new_probe(self):
        reader = Reader()
        sent = []
        port = EnginePort(reader, notice_sink=sent.append)
        self.assertEqual(port.notify_agent(notice="x")["frame"], 0)
        port.query_units()
        self.assertEqual(port.notify_agent(notice="x")["frame"], reader.state.current_frame)
        reads = reader.calls.count("game_state")
        port.notify_agent(notice="x")
        self.assertEqual(reader.calls.count("game_state"), reads)

    def test_an_explicit_frame_is_kept_without_touching_observations(self):
        port = self.port()
        self.assertEqual(port.notify_agent(notice="x", frame=812)["frame"], 812)
        self.assertEqual(port._frame, 0)

    def test_urgent_is_carried_through_as_the_callers_preference(self):
        port = self.port()
        self.assertIs(port.notify_agent(notice="x")["urgent"], False)
        self.assertIs(port.notify_agent(notice="x", urgent=True)["urgent"], True)
        self.assertEqual([item["urgent"] for item in self.sent], [False, True])

    def test_the_name_and_payload_are_the_caller_convention(self):
        port = self.port()
        for name in ("building_ready", "player_defeated", "something_else", "任意名字"):
            self.assertEqual(port.notify_agent(notice=name)["notice"], name)

    def test_the_payload_is_copied_on_the_way_out(self):
        port = self.port()
        payload = {"nested": {"value": 1}}
        envelope = port.notify_agent(notice="x", data=payload)
        payload["nested"]["value"] = 2
        self.sent[0]["data"]["nested"]["value"] = 3
        self.assertEqual(envelope["data"]["nested"]["value"], 1)

    def test_invalid_arguments_are_rejected_before_any_delivery(self):
        port = self.port()
        for arguments in ({"notice": ""}, {"notice": "   "}, {"notice": 3},
                          {"notice": "x" * 65}, {"notice": "x", "data": [1]},
                          {"notice": "x", "data": {"bad": object()}},
                          {"notice": "x", "urgent": "yes"},
                          {"notice": "x", "urgent": 1},
                          {"notice": "x", "frame": -1}):
            with self.subTest(arguments=arguments), self.assertRaises(ValueError):
                port.notify_agent(**arguments)
        self.assertEqual(self.sent, [])

    def test_a_non_callable_sink_is_refused(self):
        with self.assertRaisesRegex(ValueError, "callable"):
            EnginePort(Reader(), notice_sink="not-callable")


class SubscribeEventsTests(unittest.TestCase):
    def event(self, name="building_ready_to_place", frame=1234):
        return {"event": name, "frame": frame,
                "data": {"type_id": "GAPOWR", "line": "structures", "house_id": 0},
                "interrupt": False}

    def test_a_handler_receives_events_until_it_unsubscribes(self):
        port = EnginePort(Reader())
        seen = []
        unsubscribe = port.subscribe_events(seen.append)
        port._deliver_event(self.event())
        unsubscribe()
        port._deliver_event(self.event())
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0]["event"], "building_ready_to_place")
        unsubscribe()  # idempotent

    def test_one_failing_handler_does_not_stop_the_others(self):
        port = EnginePort(Reader())
        seen = []
        port.subscribe_events(lambda _event: (_ for _ in ()).throw(RuntimeError("boom")))
        port.subscribe_events(seen.append)
        with self.assertLogs("ra2yr_agent.engine_port.api", level="ERROR"):
            port._deliver_event(self.event())
        self.assertEqual(len(seen), 1)

    def test_each_handler_gets_its_own_copy(self):
        port = EnginePort(Reader())
        first, second = [], []
        port.subscribe_events(first.append)
        port.subscribe_events(second.append)
        port._deliver_event(self.event())
        first[0]["data"]["type_id"] = "changed"
        self.assertEqual(second[0]["data"]["type_id"], "GAPOWR")

    def test_a_non_callable_handler_is_refused(self):
        with self.assertRaisesRegex(ValueError, "callable"):
            EnginePort(Reader()).subscribe_events(None)

    def test_game_events_do_not_notify_the_model_by_themselves(self):
        sent = []
        port = EnginePort(Reader(), notice_sink=sent.append)
        port._deliver_event(self.event())
        self.assertEqual(sent, [])


class BuildingReadyActionTests(unittest.TestCase):
    def test_the_catalog_turns_a_game_event_into_a_notice(self):
        sent = []
        port = EnginePort(Reader(), notice_sink=sent.append)
        catalog = build_catalog()
        catalog.install(port)
        try:
            port._deliver_event({"event": BUILDING_READY, "frame": 4321,
                                 "data": {"type_id": "GAPOWR",
                                          "type_name": "Allied Power Plant",
                                          "line": "structures", "house_id": 0,
                                          "unrelated": "dropped"},
                                 "interrupt": False})
            port._deliver_event({"event": "something_else", "frame": 1,
                                 "data": {}, "interrupt": False})
        finally:
            catalog.close()
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0]["notice"], BUILDING_READY)
        self.assertEqual(sent[0]["frame"], 4321)
        self.assertEqual(sent[0]["data"]["type_id"], "GAPOWR")
        self.assertEqual(sent[0]["data"]["house_id"], 0)
        self.assertIsInstance(sent[0]["data"]["house_id"], int)
        self.assertNotIn("unrelated", sent[0]["data"])

    def test_after_close_no_further_notice_is_produced(self):
        sent = []
        port = EnginePort(Reader(), notice_sink=sent.append)
        catalog = build_catalog()
        catalog.install(port)
        catalog.close()
        port._deliver_event({"event": BUILDING_READY, "frame": 1, "data": {},
                             "interrupt": False})
        self.assertEqual(sent, [])


class McpNoticeTests(unittest.TestCase):
    def server(self):
        stream = io.StringIO()
        return MCPServer(EnginePort(Reader()), output=stream), stream

    def frames(self, stream):
        return [json.loads(line) for line in stream.getvalue().splitlines() if line]

    def test_an_action_notice_reaches_the_client(self):
        server, stream = self.server()
        port = server._port()
        port.notify_agent(notice="building_ready", data={"line": "structures"})
        frames = self.frames(stream)
        self.assertEqual([frame.get("method") for frame in frames],
                         ["notifications/message"])
        notification = frames[0]
        self.assertNotIn("id", notification)
        self.assertEqual(notification["params"]["logger"], "ra2yr.notices")
        self.assertEqual(notification["params"]["data"]["data"], {"line": "structures"})
        self.assertIs(notification["params"]["data"]["urgent"], False)

    def test_notify_agent_is_not_registered_as_a_model_tool(self):
        names = [tool["name"] for tool in build_catalog().tools]
        self.assertNotIn("notify_agent", names)
        self.assertNotIn("building_ready", names)

    def test_an_invalid_notice_raises_and_writes_nothing(self):
        server, stream = self.server()
        port = server._port()
        for arguments in ({"notice": ""}, {"notice": "x" * 65},
                          {"notice": "x", "data": [1]},
                          {"notice": "x", "urgent": "true"}):
            with self.subTest(arguments=arguments), self.assertRaises(ValueError):
                port.notify_agent(**arguments)
        self.assertEqual(stream.getvalue(), "")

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
