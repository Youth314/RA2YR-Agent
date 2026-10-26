"""Chronosphere stage receipts, coordinates and failure boundaries without a game."""

from types import SimpleNamespace as NS
import unittest

from test_current_state import Reader
from test_async_client import PROTO, requires_proto
from ra2yr_agent.engine_port import EnginePort, GameStage
from ra2yr_agent.engine.ra2yrcpp.client import RA2YRCppError
from ra2yr_agent.engine.ra2yrcpp.commands import RA2YRCppGameCommands
from ra2yr_agent.mcp.server import MCPServer


class Commands:
    def __init__(self):
        self.calls = []
        self.error = None

    def launch_chronosphere(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return {"source_activated": True, "destination_dispatched": True}

    def launch_superweapon(self, **kwargs):
        self.calls.append(kwargs)
        return True


class ChronospherePortTests(unittest.TestCase):
    def setUp(self):
        self.reader = Reader()
        self.reader.state.houses[0].superweapons = [NS(
            type=3, id="ChronoSphereSpecial", granted=True, charged=True,
            on_hold=False, charge_remaining_frames=0, recharge_frames=6300)]
        self.commands = Commands()
        self.port = EnginePort(self.reader, commands=self.commands)
        self.args = dict(source_x=1, source_y=1, target_x=2, target_y=3)

    def test_both_cells_are_submitted_once_with_stage_receipts(self):
        result = self.port.launch_chronosphere(**self.args)
        self.assertEqual(self.commands.calls, [{"source": (1, 1), "destination": (2, 3)}])
        self.assertEqual(result, {"source": {"x": 1, "y": 1},
                                  "target": {"x": 2, "y": 3}, "submitted": True,
                                  "source_activated": True, "destination_dispatched": True})
        self.assertNotIn("launched", result)
        self.assertFalse(self.port._pool_ready)

    def test_bad_coordinates_are_rejected_before_reading_game(self):
        for name in self.args:
            for value in (True, -1, 32768, 1.5, "1", None):
                with self.subTest(name=name, value=value), self.assertRaises(ValueError):
                    self.port.launch_chronosphere(**{**self.args, name: value})
        self.assertEqual(self.reader.calls, [])
        self.assertEqual(self.commands.calls, [])

    def test_both_cells_must_be_in_map_bounds(self):
        for name in self.args:
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "outside the map"):
                self.port.launch_chronosphere(**{**self.args, name: 4})
        self.assertEqual(self.commands.calls, [])

    def test_match_and_current_grant_are_required(self):
        self.reader.state.houses[0].superweapons = []
        with self.assertRaisesRegex(ValueError, "does not hold"):
            self.port.launch_chronosphere(**self.args)
        self.reader.state.stage = GameStage.EXIT_GAME
        with self.assertRaisesRegex(ValueError, "no active match"):
            self.port.launch_chronosphere(**self.args)
        self.assertEqual(self.commands.calls, [])

    def test_native_state_is_rechecked_instead_of_gating_on_cached_ready_flag(self):
        self.reader.state.houses[0].superweapons[0].charged = False
        self.assertTrue(self.port.launch_chronosphere(**self.args)["submitted"])

    def test_partial_or_unknown_failure_invalidates_cache_without_retry(self):
        self.commands.error = RA2YRCppError("partial or unknown submission")
        with self.assertRaisesRegex(RA2YRCppError, "partial or unknown"):
            self.port.launch_chronosphere(**self.args)
        self.assertEqual(len(self.commands.calls), 1)
        self.assertFalse(self.port._pool_ready)

    def test_generic_launch_refuses_either_chrono_phase_before_reading(self):
        for kind in (3, 4):
            with self.subTest(kind=kind), self.assertRaisesRegex(ValueError, "launch_chronosphere"):
                self.port.launch_superweapon(superweapon=kind, x=1, y=1)
        self.assertEqual(self.reader.calls, [])
        self.assertEqual(self.commands.calls, [])

    def test_generic_receipt_only_confirms_dispatch(self):
        self.reader.state.houses[0].superweapons[0].type = 10
        self.reader.state.houses[0].superweapons[0].id = "ForceShieldSpecial"
        result = self.port.launch_superweapon(superweapon=10, x=1, y=1)
        self.assertTrue(result["dispatched"])
        self.assertNotIn("launched", result)

    def test_tool_uses_same_port_and_rejects_missing_or_extra_coordinates(self):
        server = MCPServer(self.port)
        def call(arguments):
            return server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                  "params": {"name": "launch_chronosphere", "arguments": arguments}})["result"]
        result = call(self.args)
        self.assertTrue(result["structuredContent"]["destination_dispatched"])
        self.assertTrue(call({"source_x": 1})["isError"])
        self.assertTrue(call({**self.args, "superweapon": 3})["isError"])
        self.assertEqual(len(self.commands.calls), 1)


@requires_proto
class ChronosphereWireTests(unittest.TestCase):
    def test_world_cell_centres_and_both_stages_are_required(self):
        class Async:
            def __init__(self):
                self.count = 0
                self.result = PROTO.commands_game.LaunchChronosphere(
                    submitted=True, source_activated=True, destination_dispatched=True)
            def execute(self, request):
                self.count += 1
                self.request = request
                return self.result
        transport = Async()
        commands = RA2YRCppGameCommands(NS(_proto=PROTO), transport)
        self.assertEqual(commands.launch_chronosphere(source=(1, 2), destination=(3, 4)),
                         {"source_activated": True, "destination_dispatched": True})
        self.assertEqual((transport.request.source.x, transport.request.source.y), (384, 640))
        self.assertEqual((transport.request.destination.x, transport.request.destination.y), (896, 1152))
        for missing in ("submitted", "source_activated", "destination_dispatched"):
            transport.result = PROTO.commands_game.LaunchChronosphere(
                submitted=True, source_activated=True, destination_dispatched=True)
            setattr(transport.result, missing, False)
            with self.subTest(missing=missing), self.assertRaisesRegex(RA2YRCppError, "partial or unknown"):
                commands.launch_chronosphere(source=(1, 2), destination=(3, 4))
        self.assertEqual(transport.count, 4)
