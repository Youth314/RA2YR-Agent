"""Session groups keep unit numbers while a unit is off the map."""

from pathlib import Path
import sys
from unittest import TestCase, main

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from test_current_state import Reader, unit
from ra2yr_agent.engine_port import EnginePort
from ra2yr_agent.mcp.server import MCPServer


class Commands:
    def __init__(self):
        self.calls = []

    def unit_order(self, **kwargs):
        self.calls.append(kwargs)


class GroupTests(TestCase):
    def setUp(self):
        self.reader = Reader()
        self.reader.state.objects = [unit(pointer_self=900 + index) for index in range(3)]
        self.commands = Commands()
        self.port = EnginePort(self.reader, commands=self.commands)
        self.ids = [row["id"] for row in
                    self.port.query_units(owner="self", fields=["type_name"])["units"]]
        self.assertEqual(len(self.ids), 3)

    def advance(self):
        self.reader.state.current_frame += 1

    def test_group_orders_reuse_the_same_units(self):
        self.port.set_group(name="tanks", unit_ids=self.ids[:2])
        receipt = self.port.order_units(group="tanks", action="guard")
        self.assertEqual(receipt["group"], "tanks")
        self.assertEqual(receipt["unit_ids"], self.ids[:2])
        self.assertEqual(receipt["requested"], 2)
        self.assertEqual(receipt["skipped"], [])
        self.assertEqual(len(self.commands.calls), 1)
        self.assertEqual(len(self.commands.calls[0]["pointers"]), 2)

    def test_a_unit_riding_in_a_transport_keeps_its_number_and_group_slot(self):
        self.port.set_group(name="tanks", unit_ids=self.ids)
        self.reader.state.objects[2].on_map = False
        self.advance()
        groups = self.port.query_groups()["groups"]
        self.assertEqual([row["state"] for row in groups[0]["members"]],
                         ["active", "active", "unobserved"])
        self.assertEqual(groups[0]["active_count"], 2)
        receipt = self.port.order_units(group="tanks", action="guard")
        self.assertEqual(receipt["unit_ids"], self.ids[:2])
        self.assertEqual(receipt["requested"], 3)
        self.assertEqual(receipt["skipped"],
                         [{"id": self.ids[2], "state": "unobserved",
                           "reason": "out_of_sight"}])
        # The member keeps its place, so it returns to the group once it unloads.
        self.reader.state.objects[2].on_map = True
        self.advance()
        self.assertEqual(self.port.query_groups()["groups"][0]["active_count"], 3)

    def test_a_retired_unit_reports_gone_and_stops_authorizing_orders(self):
        self.port.set_group(name="tanks", unit_ids=self.ids)
        del self.reader.state.objects[1]
        self.advance()
        rows = self.port.query_groups()["groups"][0]["members"]
        self.assertEqual(rows[1]["state"], "gone")
        receipt = self.port.order_units(group="tanks", action="stop")
        self.assertEqual(receipt["skipped"],
                         [{"id": self.ids[1], "state": "gone", "reason": "destroyed"}])
        self.assertEqual(len(self.commands.calls[0]["pointers"]), 2)

    def test_a_group_without_usable_units_cannot_be_ordered(self):
        self.port.set_group(name="tanks", unit_ids=self.ids)
        for row in self.reader.state.objects:
            row.on_map = False
        self.advance()
        with self.assertRaisesRegex(ValueError, "no unit that can take an order"):
            self.port.order_units(group="tanks", action="guard")
        self.assertEqual(self.commands.calls, [])

    def test_selection_requires_exactly_one_source(self):
        self.port.set_group(name="tanks", unit_ids=self.ids)
        with self.assertRaisesRegex(ValueError, "exactly one of unit_ids or group"):
            self.port.order_units(action="guard")
        with self.assertRaisesRegex(ValueError, "exactly one of unit_ids or group"):
            self.port.order_units(unit_ids=self.ids, group="tanks", action="guard")
        self.assertEqual(self.commands.calls, [])

    def test_unknown_and_malformed_group_names_are_rejected(self):
        for name in ("", "   ", "a b", "x" * 33, 7, None):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.port.set_group(name=name, unit_ids=self.ids)
        with self.assertRaisesRegex(ValueError, "unknown group"):
            self.port.order_units(group="missing", action="guard")
        self.assertEqual(self.commands.calls, [])

    def test_set_group_rejects_units_the_player_does_not_own(self):
        enemy = self.port.query_units(owner=1, fields=["type_name"])["units"]
        if not enemy:
            self.reader.state.objects.append(unit(pointer_self=999, pointer_house=200))
            self.advance()
            enemy = self.port.query_units(owner=1, fields=["type_name"])["units"]
        with self.assertRaises(ValueError):
            self.port.set_group(name="theirs", unit_ids=[enemy[0]["id"]])
        self.assertEqual(self.port.query_groups()["groups"], [])

    def test_replacing_and_clearing_a_group(self):
        self.port.set_group(name="tanks", unit_ids=self.ids[:2])
        self.port.set_group(name="tanks", unit_ids=self.ids[1:])
        self.assertEqual(self.port.query_groups()["groups"][0]["count"], 2)
        self.assertTrue(self.port.clear_group(name="tanks")["cleared"])
        self.assertFalse(self.port.clear_group(name="tanks")["cleared"])
        self.assertEqual(self.port.query_groups()["groups"], [])

    def test_mcp_tool_requires_one_of_ids_or_group(self):
        server = MCPServer(self.port)
        def call(tool, **arguments):
            return server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                  "params": {"name": tool, "arguments": arguments}})["result"]
        self.assertTrue(call("order_units", action="guard")["isError"])
        self.assertTrue(call("order_units", unit_ids=self.ids,
                             group="tanks", action="guard")["isError"])
        self.assertFalse(call("set_group", name="tanks", unit_ids=self.ids)["isError"])
        self.assertFalse(call("order_units", group="tanks", action="guard")["isError"])
        self.assertEqual(call("query_groups")["structuredContent"]["groups"][0]["count"], 3)
        self.assertFalse(call("clear_group", name="tanks")["isError"])


if __name__ == "__main__":
    main()
