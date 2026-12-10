"""Unit commands acknowledge dispatch, without simulating mission outcomes."""
from __future__ import annotations

from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from test_current_state import Reader, unit
from ra2yr_agent.engine_port import ActionError, EnginePort
from ra2yr_agent.engine.ra2yrcpp.client import RA2YRCppError
from ra2yr_agent.engine.ra2yrcpp.commands import RA2YRCppGameCommands
from ra2yr_agent.mcp.catalog import build_catalog
from ra2yr_agent.mcp.server import MCPServer
from test_async_client import PROTO, requires_proto, FakeConnection, ack, poll
from ra2yr_agent.engine.ra2yrcpp.async_client import RA2YRCppAsyncClient


class Commands:
    def __init__(self):
        self.calls = []
        self.repairs = []
        self.primaries = []
        self.rallies = []
        self.error = None
        self.rejected = []

    def unit_order(self, **kwargs):
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return {"rejected": list(self.rejected)}

    def set_building_repair(self, **kwargs):
        self.repairs.append(kwargs)
        if self.error is not None:
            raise self.error

    def set_primary_factory(self, **kwargs):
        self.primaries.append(kwargs)
        if self.error is not None:
            raise self.error

    def set_rally_point(self, **kwargs):
        self.rallies.append(kwargs)
        if self.error is not None:
            raise self.error


class UnitOrderTests(unittest.TestCase):
    def setUp(self):
        self.reader = Reader()
        self.reader.state.objects = [
            unit(pointer_self=900),
            unit(pointer_self=901, pointer_house=200, coordinates=NS(x=513, y=513, z=0)),
            unit(pointer_self=902, object_type=6, pointer_house=200),
        ]
        self.commands = Commands()
        self.port = EnginePort(self.reader, self.commands)
        rows = self.port.query_units()["units"]
        self.own, self.enemy = [r["id"] for r in rows]
        self.building = self.port.query_buildings()["buildings"][0]["id"]

    def test_redeploy_needs_a_building_and_sends_the_cell(self):
        self.reader.state.objects.append(unit(pointer_self=910, object_type=6))
        self.reader.state.current_frame += 1
        building = self.port.query_buildings(owner="self")["buildings"][0]
        result = self.port.redeploy_building(building_id=building["id"], x=2, y=3)
        self.assertEqual(result, {"building_id": building["id"],
                                  "cell": {"x": 2, "y": 3}, "submitted": True})
        self.assertEqual(self.commands.calls[0]["cell"], (2, 3))
        with self.assertRaises(ValueError):
            self.port.redeploy_building(building_id=self.own, x=1, y=1)
        with self.assertRaises(ValueError):
            self.port.redeploy_building(building_id=building["id"], x=99, y=1)

    def test_attack_ground_is_a_cell_order_with_its_own_action(self):
        result = self.port.order_units_to_cell(unit_ids=[self.own], action="attack_ground",
                                               x=2, y=3)
        self.assertEqual(result["action"], "attack_ground")
        self.assertEqual(self.commands.calls[0]["cell"], (2, 3))
        with self.assertRaisesRegex(ValueError, "move, attack_move or attack_ground"):
            self.port.order_units_to_cell(unit_ids=[self.own], action="attack", x=2, y=3)
        self.assertEqual(len(self.commands.calls), 1)

    def test_cell_actions_share_a_signature_and_return_only_a_receipt(self):
        for action in ("move", "attack_move"):
            receipt = self.port.order_units_to_cell(unit_ids=[self.own], action=action, x=2, y=3)
            self.assertEqual(receipt, {"action": action, "unit_ids": [self.own],
                                       "submitted": True, "requested": 1, "skipped": []})
            self.assertEqual(self.commands.calls[-1], dict(
                pointers=[900], action=action, target_pointer=None, cell=(2, 3),
                allow_partial=True))

    def test_target_may_be_a_unit_or_a_building(self):
        for action in ("attack", "capture", "repair", "enter"):
            for target, pointer in ((self.enemy, 901), (self.building, 902)):
                self.port.order_units_to_target(unit_ids=[self.own], action=action, target_id=target)
                self.assertEqual(self.commands.calls[-1]["target_pointer"], pointer)
                self.assertEqual(self.commands.calls[-1]["action"], action)

    def test_targetless_actions_have_no_target(self):
        for action in ("stop", "deploy", "unload", "guard", "scatter"):
            self.port.order_units(unit_ids=[self.own], action=action)
            self.assertEqual(self.commands.calls[-1], dict(
                pointers=[900], action=action, target_pointer=None, cell=None,
                allow_partial=True))

    def test_does_not_enforce_unit_capabilities_or_current_mission(self):
        self.reader.state.objects[0].current_mission = -1
        self.assertTrue(self.port.order_units(unit_ids=[self.own], action="deploy")["submitted"])

    def test_batch_resolves_every_id_before_sending_once(self):
        other = unit(pointer_self=903)
        self.reader.state.objects.append(other)
        self.port.refresh_state(force=True)
        ids = [r["id"] for r in self.port.query_units(owner="self")["units"]]
        self.port.order_units(unit_ids=ids, action="stop")
        self.assertEqual(self.commands.calls[-1]["pointers"], [900, 903])
        count = len(self.commands.calls)
        receipt = self.port.order_units(unit_ids=[self.own, self.enemy], action="stop")
        self.assertEqual(len(self.commands.calls), count + 1)
        self.assertEqual(receipt["unit_ids"], [self.own])
        self.assertEqual(receipt["requested"], 2)
        self.assertEqual(receipt["skipped"],
                         [{"id": self.enemy, "state": "active", "reason": "not_owned"}])

    def test_engine_time_rejection_keeps_the_rest_of_the_batch(self):
        self.reader.state.objects.append(unit(pointer_self=903))
        self.port.refresh_state(force=True)
        ids = [r["id"] for r in self.port.query_units(owner="self")["units"]]
        self.assertEqual(len(ids), 2)
        self.commands.rejected = [903]
        receipt = self.port.order_units(unit_ids=ids, action="stop")
        self.assertTrue(self.commands.calls[-1]["allow_partial"])
        self.assertEqual(self.commands.calls[-1]["pointers"], [900, 903])
        self.assertEqual(receipt["unit_ids"], [ids[0]])
        self.assertEqual(receipt["requested"], 2)
        self.assertEqual(receipt["skipped"][-1]["id"], ids[1])
        self.assertEqual(receipt["skipped"][-1]["reason"], "unavailable")

    def test_all_engine_time_rejections_report_no_usable_units(self):
        self.reader.state.objects.append(unit(pointer_self=903))
        self.port.refresh_state(force=True)
        ids = [r["id"] for r in self.port.query_units(owner="self")["units"]]
        self.commands.rejected = [900, 903]
        with self.assertRaisesRegex(ActionError, "no unit in this batch") as caught:
            self.port.order_units(unit_ids=ids, action="stop")
        self.assertEqual(caught.exception.code, "no_usable_units")
        self.assertTrue(self.commands.calls[-1]["allow_partial"])

    def test_engine_time_rejection_keeps_a_session_group(self):
        self.reader.state.objects.append(unit(pointer_self=903))
        self.port.refresh_state(force=True)
        ids = [r["id"] for r in self.port.query_units(owner="self")["units"]]
        self.port.set_group(name="squad", unit_ids=ids)
        self.commands.rejected = [903]
        receipt = self.port.order_units(group="squad", action="stop")
        self.assertEqual(receipt["group"], "squad")
        self.assertEqual(receipt["unit_ids"], [ids[0]])
        self.assertEqual(receipt["skipped"][-1]["id"], ids[1])

    def test_a_batch_skips_lost_units_and_reports_why(self):
        receipt = self.port.order_units(unit_ids=[self.own, 999999, self.building],
                                        action="stop")
        self.assertEqual(receipt["unit_ids"], [self.own])
        self.assertEqual(receipt["requested"], 3)
        self.assertEqual([item["reason"] for item in receipt["skipped"]],
                         ["destroyed", "not_a_unit"])
        self.assertEqual(len(self.commands.calls), 1)
        with self.assertRaisesRegex(ValueError, "no unit in this batch"):
            self.port.order_units(unit_ids=[999999, self.building], action="stop")

    def test_rejects_invalid_ids_and_buildings_as_sources(self):
        for ids in ([], "12", [True], [-1], [1.5], [self.own, self.own],
                    [self.enemy], [self.building], [999999]):
            with self.subTest(ids=ids), self.assertRaises(ValueError):
                self.port.order_units(unit_ids=ids, action="stop")
        self.assertEqual(self.commands.calls, [])

    def test_death_limbo_off_map_and_owner_change_in_same_frame_are_revalidated(self):
        for change in ("removed", "in_limbo", "on_map", "pointer_house"):
            with self.subTest(change=change):
                self.setUp()
                source = self.reader.state.objects[0]
                if change == "removed":
                    self.reader.state.objects.remove(source)
                else:
                    setattr(source, change, {"in_limbo": True, "on_map": False,
                                             "pointer_house": 200}[change])
                with self.assertRaises(ValueError):
                    self.port.order_units(unit_ids=[self.own], action="stop")
                self.assertEqual(self.commands.calls, [])

    def test_hidden_historical_target_is_not_used_for_live_targeting(self):
        self.reader.map.cells[2 * 4 + 2].shrouded = True
        with self.assertRaisesRegex(ValueError, "not currently observed"):
            self.port.order_units_to_target(unit_ids=[self.own], action="attack", target_id=self.enemy)
        self.assertEqual(self.commands.calls, [])

    def test_map_bounds_and_argument_shapes(self):
        for x, y in ((-1, 1), (True, 1), (1, 1.2), (4, 1), (1, 4)):
            with self.subTest(cell=(x, y)), self.assertRaises(ValueError):
                self.port.order_units_to_cell(unit_ids=[self.own], action="move", x=x, y=y)
        with self.assertRaises(ValueError):
            self.port.order_units_to_target(unit_ids=[self.own], action="attack", target_id=True)
        for name, kwargs in (("order_units", {}), ("order_units_to_cell", dict(x=1, y=1)),
                             ("order_units_to_target", dict(target_id=self.enemy))):
            with self.assertRaises(ValueError):
                getattr(self.port, name)(unit_ids=[self.own], action="not_an_action", **kwargs)
        self.assertEqual(self.commands.calls, [])

    def test_outside_match_rejects_stale_ids(self):
        self.reader.state.stage = 0
        with self.assertRaisesRegex(ValueError, "no active match"):
            self.port.order_units(unit_ids=[self.own], action="stop")
        self.assertEqual(self.commands.calls, [])

    def test_transport_uncertainty_is_propagated_without_retry(self):
        self.commands.error = RA2YRCppError("submission unknown")
        with self.assertRaisesRegex(ActionError, "unknown") as caught:
            self.port.order_units(unit_ids=[self.own], action="stop")
        self.assertEqual(caught.exception.code, "command_failed")
        self.assertEqual(len(self.commands.calls), 1)

    def _own_building(self) -> int:
        self.reader.state.objects.append(unit(pointer_self=905, object_type=6))
        self.port.refresh_state(force=True)
        return self.port.query_buildings(owner="self")["buildings"][0]["id"]

    def test_sell_dispatches_owned_buildings_and_returns_only_a_receipt(self):
        mine = self._own_building()
        self.assertEqual(self.port.sell_buildings(building_ids=[mine]),
                         {"action": "sell", "building_ids": [mine], "submitted": True})
        self.assertEqual(self.commands.calls[-1], dict(pointers=[905], action="sell"))

    def test_sell_rejects_units_and_enemy_buildings(self):
        mine = self._own_building()
        for ids in ([], "905", [True], [-1], [1.5], [mine, mine],
                    [self.own], [self.building], [999999]):
            with self.subTest(ids=ids), self.assertRaises(ValueError):
                self.port.sell_buildings(building_ids=ids)
        self.assertEqual(self.commands.calls, [])

    def test_sell_revalidates_ownership_in_the_same_frame(self):
        mine = self._own_building()
        next(o for o in self.reader.state.objects if o.pointer_self == 905).pointer_house = 200
        with self.assertRaises(ValueError):
            self.port.sell_buildings(building_ids=[mine])
        self.assertEqual(self.commands.calls, [])

    def test_mcp_exposes_sell_buildings_as_its_own_tool(self):
        mine = self._own_building()
        server = MCPServer(self.port)
        result = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                "params": {"name": "sell_buildings",
                                           "arguments": {"building_ids": [mine]}}})
        self.assertTrue(result["result"]["structuredContent"]["submitted"])
        self.assertEqual(result["result"]["structuredContent"]["action"], "sell")

    def test_repair_state_is_explicit_never_a_toggle(self):
        mine = self._own_building()
        for on in (True, False, True):
            self.assertEqual(self.port.set_building_repair(building_ids=[mine], on=on),
                             {"on": on, "building_ids": [mine], "submitted": True})
        self.assertEqual(self.commands.repairs,
                         [dict(pointers=[905], on=True), dict(pointers=[905], on=False),
                          dict(pointers=[905], on=True)])
        for bad in ("true", 1, None, -1):
            with self.subTest(on=bad), self.assertRaises(ValueError):
                self.port.set_building_repair(building_ids=[mine], on=bad)

    def test_repair_rejects_units_and_enemy_buildings(self):
        mine = self._own_building()
        for ids in ([], [self.own], [self.building], [999999], [mine, mine]):
            with self.subTest(ids=ids), self.assertRaises(ValueError):
                self.port.set_building_repair(building_ids=ids, on=True)
        self.assertEqual(self.commands.repairs, [])

    def test_mcp_exposes_repair_with_an_explicit_state(self):
        mine = self._own_building()
        server = MCPServer(self.port)
        def call(**arguments):
            return server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                  "params": {"name": "set_building_repair",
                                             "arguments": arguments}})["result"]
        result = call(building_ids=[mine], on=True)
        self.assertEqual(result["structuredContent"],
                         {"on": True, "building_ids": [mine], "submitted": True})
        self.assertTrue(call(building_ids=[mine])["isError"])
        self.assertTrue(call(building_ids=[mine], on=True, action="toggle")["isError"])


    def test_primary_factory_targets_one_owned_building(self):
        mine = self._own_building()
        self.assertEqual(self.port.set_primary_factory(building_id=mine),
                         {"building_id": mine, "submitted": True, "changed": True})
        self.assertEqual(self.commands.primaries, [dict(pointer=905)])
        for bad in ([], True, -1, 1.5, self.own, self.building, 999999):
            with self.subTest(building_id=bad), self.assertRaises((ValueError, TypeError)):
                self.port.set_primary_factory(building_id=bad)
        self.assertEqual(len(self.commands.primaries), 1)

    def test_an_already_primary_factory_is_not_toggled_off(self):
        self.reader.state.objects.append(
            unit(pointer_self=906, object_type=6, is_primary_factory=True))
        self.port.refresh_state(force=True)
        rows = self.port.query_buildings(owner="self",
                                         fields=["id", "is_primary_factory"])["buildings"]
        mine = next(b["id"] for b in rows if b.get("is_primary_factory"))
        self.assertEqual(self.port.set_primary_factory(building_id=mine),
                         {"building_id": mine, "submitted": True, "changed": False})
        self.assertEqual(self.commands.primaries, [])

    def test_mcp_exposes_primary_factory(self):
        mine = self._own_building()
        server = MCPServer(self.port)
        result = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                "params": {"name": "set_primary_factory",
                                           "arguments": {"building_id": mine}}})["result"]
        self.assertTrue(result["structuredContent"]["submitted"])


    def test_rally_point_needs_an_owned_building_inside_the_map(self):
        mine = self._own_building()
        self.assertEqual(self.port.set_rally_point(building_id=mine, x=2, y=3),
                         {"building_id": mine, "cell": {"x": 2, "y": 3},
                          "submitted": True})
        self.assertEqual(self.commands.rallies, [dict(pointer=905, cell=(2, 3))])
        for kwargs in ({"building_id": self.own, "x": 1, "y": 1},
                       {"building_id": self.building, "x": 1, "y": 1},
                       {"building_id": mine, "x": -1, "y": 1},
                       {"building_id": mine, "x": 1, "y": 4},
                       {"building_id": True, "x": 1, "y": 1}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.port.set_rally_point(**kwargs)
        self.assertEqual(len(self.commands.rallies), 1)


    def test_a_refused_order_is_an_error_not_a_receipt(self):
        self.commands.error = RA2YRCppError("the engine refused to capture")
        for call in (lambda: self.port.order_units_to_target(
                         unit_ids=[self.own], action="capture", target_id=self.building),
                     lambda: self.port.order_units(
                         unit_ids=[self.own], action="scatter")):
            with self.subTest(call=call), self.assertRaisesRegex(ActionError, "refused") as caught:
                call()
            self.assertEqual(caught.exception.code, "command_failed")


    def test_unload_building_uses_a_building_as_the_source(self):
        mine = self._own_building()
        self.assertEqual(self.port.unload_building(building_id=mine),
                         {"building_id": mine, "submitted": True})
        self.assertEqual(self.commands.calls[-1], dict(pointers=[905], action="unload"))
        for bad in (self.own, self.building, 999999, True, -1):
            with self.subTest(building_id=bad), self.assertRaises(ValueError):
                self.port.unload_building(building_id=bad)

    def test_mcp_uses_the_same_port_methods_and_rejects_missing_or_extra_fields(self):
        server = MCPServer(self.port)
        def call(name, **args):
            return server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                  "params": {"name": name, "arguments": args}})["result"]
        result = call("order_units", unit_ids=[self.own], action="stop")
        self.assertTrue(result["structuredContent"]["submitted"])
        self.assertTrue(call("order_units", unit_ids=[self.own])["isError"])
        self.assertTrue(call("order_units", unit_ids=[self.own], action="stop", x=1)["isError"])
        self.assertTrue(call("order_units", unit_ids=[self.enemy], action="stop")["isError"])
        # Common receipt cautions defer to each tool's declared result semantics.
        instruction = server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                     "params": {"protocolVersion": "2025-06-18"}})
        self.assertIn("观测是快照", instruction["result"]["instructions"])
        self.assertIn("派发回执不代表效果已经发生", instruction["result"]["instructions"])
        for name in ("order_units", "order_units_to_target", "order_units_to_cell"):
            tool = next(t for t in build_catalog().tools if t["name"] == name)
            self.assertFalse(tool["inputSchema"]["additionalProperties"])
            self.assertNotIn("fire-and-forget", tool["description"])


@requires_proto
class WireTests(unittest.TestCase):
    def test_ack_and_empty_polls_do_not_acknowledge_game_loop_dispatch(self):
        answer = PROTO.commands_game.UnitOrder(submitted=True)
        connection = FakeConnection([ack(), poll([]), poll([(7, answer)])])
        async_client = RA2YRCppAsyncClient(connection=connection)
        commands = RA2YRCppGameCommands(NS(_proto=PROTO), async_client)
        commands.unit_order(pointers=[123, 456], action="move", cell=(2, 3))
        self.assertEqual(len(connection.sent), 3)
        envelope = PROTO.core.Command()
        envelope.ParseFromString(connection.sent[0])
        request = PROTO.commands_game.UnitOrder()
        self.assertTrue(envelope.command.Unpack(request))
        self.assertEqual(list(request.object_addresses), [123, 456])
        self.assertEqual(request.action, PROTO.ra2yr.UNIT_ACTION_MOVE)
        self.assertEqual((request.coordinates.x, request.coordinates.y), (640, 896))
        self.assertFalse(request.allow_partial)
        self.assertFalse(request.submitted)

    def test_partial_order_names_rejected_sources(self):
        answer = PROTO.commands_game.UnitOrder(
            submitted=True, rejected_addresses=[456])
        connection = FakeConnection([ack(), poll([(7, answer)])])
        async_client = RA2YRCppAsyncClient(connection=connection)
        commands = RA2YRCppGameCommands(NS(_proto=PROTO), async_client)
        receipt = commands.unit_order(pointers=[123, 456], action="stop",
                                      allow_partial=True)
        self.assertEqual(receipt, {"rejected": [456]})
        envelope = PROTO.core.Command()
        envelope.ParseFromString(connection.sent[0])
        request = PROTO.commands_game.UnitOrder()
        self.assertTrue(envelope.command.Unpack(request))
        self.assertTrue(request.allow_partial)

    def test_old_echo_without_dispatch_flag_cannot_report_success(self):
        class Async:
            def execute(self, request):
                return request
        commands = RA2YRCppGameCommands(NS(_proto=PROTO), Async())
        with self.assertRaisesRegex(RA2YRCppError, "missing game-loop receipt"):
            commands.unit_order(pointers=[123], action="stop")

    def test_repair_wire_carries_an_explicit_state_and_requires_a_receipt(self):
        class Async:
            def execute(self, request):
                self.request = request
                return PROTO.commands_game.BuildingRepair(submitted=True)

        async_client = Async()
        commands = RA2YRCppGameCommands(NS(_proto=PROTO), async_client)
        commands.set_building_repair(pointers=[123, 456], on=False)
        self.assertEqual(list(async_client.request.object_addresses), [123, 456])
        self.assertFalse(async_client.request.on)

        class NoReceipt:
            def execute(self, request):
                return PROTO.commands_game.BuildingRepair()

        with self.assertRaisesRegex(RA2YRCppError, "missing game-loop receipt"):
            RA2YRCppGameCommands(NS(_proto=PROTO), NoReceipt()).set_building_repair(
                pointers=[123], on=True)

    def test_primary_factory_wire_names_one_object_and_requires_a_receipt(self):
        class Async:
            def execute(self, request):
                self.request = request
                return PROTO.commands_game.SetPrimaryFactory(submitted=True)

        async_client = Async()
        commands = RA2YRCppGameCommands(NS(_proto=PROTO), async_client)
        commands.set_primary_factory(pointer=4242)
        self.assertEqual(async_client.request.object_address, 4242)

        class NoReceipt:
            def execute(self, request):
                return PROTO.commands_game.SetPrimaryFactory()

        with self.assertRaisesRegex(RA2YRCppError, "missing game-loop receipt"):
            RA2YRCppGameCommands(NS(_proto=PROTO), NoReceipt()).set_primary_factory(
                pointer=4242)

    def test_target_and_targetless_wire_shapes(self):
        class Async:
            def execute(self, request):
                self.request = request
                return PROTO.commands_game.UnitOrder(submitted=True)
        async_client = Async()
        commands = RA2YRCppGameCommands(NS(_proto=PROTO), async_client)
        commands.unit_order(pointers=[123], action="attack", target_pointer=456)
        self.assertEqual(async_client.request.target_object, 456)
        self.assertFalse(async_client.request.HasField("coordinates"))
        commands.unit_order(pointers=[123], action="deploy")
        self.assertEqual(async_client.request.target_object, 0)
        self.assertFalse(async_client.request.HasField("coordinates"))


if __name__ == "__main__":
    unittest.main()
