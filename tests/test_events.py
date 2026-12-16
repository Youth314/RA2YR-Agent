"""Engine notices and raw game events stay separate."""
from __future__ import annotations

import io
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from test_current_state import Reader
from ra2yr_agent.engine.ra2yrcpp.events import RADAR_EVENT_NAMES, RadarEventFilter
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


class RadarEventTests(unittest.TestCase):
    """The native hook fires before the engine suppresses repeats, so the decode
    layer names each type and collapses the burst the player never saw."""

    def decode(self, data, frame=100, **kwargs):
        return RadarEventFilter(**kwargs).decode(data, frame)

    def test_every_published_type_gets_its_readable_name(self):
        expected = {
            5: "enemy_sensed", 8: "unit_repaired", 9: "building_infiltrated",
            10: "building_captured", 11: "beacon_placed",
            12: "superweapon_detected", 13: "superweapon_activated",
            14: "bridge_repaired", 15: "garrison_abandoned",
            16: "ally_base_attacked",
        }
        self.assertEqual(RADAR_EVENT_NAMES, expected)
        for kind, name in expected.items():
            with self.subTest(type=kind):
                payload = RadarEventFilter().decode(
                    {"type": float(kind), "cell_x": 12.0, "cell_y": 30.0}, 100)
                self.assertEqual(payload, {"type": kind, "cell_x": 12,
                                           "cell_y": 30, "name": name})

    def test_struct_doubles_become_integers(self):
        payload = RadarEventFilter().decode(
            {"type": 13.0, "cell_x": 41.0, "cell_y": 7.0}, 100)
        self.assertIsInstance(payload["type"], int)
        self.assertIsInstance(payload["cell_x"], int)
        self.assertIsInstance(payload["cell_y"], int)

    def test_a_repeat_around_the_same_cell_is_dropped(self):
        radar = RadarEventFilter()
        first = {"type": 10.0, "cell_x": 12.0, "cell_y": 30.0}
        self.assertIsNotNone(radar.decode(first, 100))
        self.assertIsNone(radar.decode(first, 101))
        self.assertIsNone(radar.decode(first, 108))

    def test_a_distant_cell_or_another_type_still_arrives(self):
        radar = RadarEventFilter()
        first = {"type": 10.0, "cell_x": 12.0, "cell_y": 30.0}
        self.assertIsNotNone(radar.decode(first, 100))
        far = {"type": 10.0, "cell_x": 20.0, "cell_y": 30.0}
        self.assertIsNotNone(radar.decode(far, 101))
        other = {"type": 9.0, "cell_x": 12.0, "cell_y": 30.0}
        self.assertIsNotNone(radar.decode(other, 102))

    def test_a_burst_that_stops_is_reported_again_after_the_window(self):
        radar = RadarEventFilter()
        payload = {"type": 13.0, "cell_x": 40.0, "cell_y": 60.0}
        self.assertIsNotNone(radar.decode(payload, 100))
        self.assertIsNone(radar.decode(payload, 103))
        self.assertIsNone(radar.decode(payload, 108))
        self.assertIsNotNone(radar.decode(payload, 117))

    def test_the_quiet_window_is_configurable(self):
        radar = RadarEventFilter(quiet_frames=0, quiet_cells=0)
        payload = {"type": 13.0, "cell_x": 4.0, "cell_y": 4.0}
        self.assertIsNotNone(radar.decode(payload, 100))
        self.assertIsNone(radar.decode(payload, 100))
        neighbour = {"type": 13.0, "cell_x": 5.0, "cell_y": 4.0}
        self.assertIsNotNone(radar.decode(neighbour, 100))

    def test_reset_forgets_the_previous_stream(self):
        radar = RadarEventFilter()
        payload = {"type": 10.0, "cell_x": 12.0, "cell_y": 30.0}
        self.assertIsNotNone(radar.decode(payload, 100))
        radar.reset()
        self.assertIsNotNone(radar.decode(payload, 100))

    def test_an_unusable_record_is_dropped_instead_of_guessed(self):
        radar = RadarEventFilter()
        for payload in ({"cell_x": 1.0, "cell_y": 2.0},
                        {"type": 10.0, "cell_y": 2.0},
                        {"type": "10", "cell_x": 1.0, "cell_y": 2.0},
                        {"type": 10.5, "cell_x": 1.0, "cell_y": 2.0},
                        {"type": True, "cell_x": 1.0, "cell_y": 2.0}):
            with self.subTest(payload=payload):
                self.assertIsNone(radar.decode(payload, 100))

    def test_an_unknown_type_is_kept_without_a_name(self):
        payload = self.decode({"type": 3.0, "cell_x": 1.0, "cell_y": 2.0})
        self.assertEqual(payload, {"type": 3, "cell_x": 1, "cell_y": 2})


class McpNoticeTests(unittest.TestCase):
    def server(self):
        stream = io.StringIO()
        return MCPServer(EnginePort(Reader()), output=stream), stream

    def frames(self, stream):
        return [json.loads(line) for line in stream.getvalue().splitlines() if line]

    def test_a_game_notice_reaches_the_client(self):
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
