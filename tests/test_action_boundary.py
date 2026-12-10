"""Stable boundary codes for write commands and their MCP mapping."""

from __future__ import annotations

import sys
from pathlib import Path
import unittest
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from test_current_state import Reader, unit
from test_unit_orders import Commands
from ra2yr_agent.engine.ra2yrcpp.client import RA2YRCppError
from ra2yr_agent.engine_port import ActionError, EnginePort
from ra2yr_agent.mcp.server import MCPServer


class BoundaryTests(unittest.TestCase):
    def setUp(self):
        self.reader = Reader()
        self.reader.state.objects = [
            unit(pointer_self=900),
            unit(pointer_self=901, pointer_house=200, coordinates=NS(x=513, y=513, z=0)),
        ]
        self.commands = Commands()
        self.port = EnginePort(self.reader, self.commands)
        rows = self.port.query_units()["units"]
        self.own, self.enemy = [row["id"] for row in rows]

    def server_call(self, name, **arguments):
        server = MCPServer(engine_port=self.port)
        return server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                              "params": {"name": name, "arguments": arguments}})["result"]

    def test_write_before_in_game_has_a_stable_code(self):
        self.reader.state.stage = 0
        with self.assertRaises(ActionError) as caught:
            self.port.order_units(unit_ids=[self.own], action="stop")
        self.assertEqual(caught.exception.code, "not_in_game")
        self.assertTrue(caught.exception.retryable)

    def test_a_disappeared_target_is_retryable(self):
        self.reader.state.objects = [item for item in self.reader.state.objects
                                     if item.pointer_self != 901]
        with self.assertRaises(ActionError) as caught:
            self.port.order_units_to_target(unit_ids=[self.own], action="attack",
                                            target_id=self.enemy)
        self.assertEqual(caught.exception.code, "target_unavailable")
        self.assertTrue(caught.exception.retryable)

    def test_a_cell_outside_the_map_is_reported(self):
        with self.assertRaises(ActionError) as caught:
            self.port.order_units_to_cell(unit_ids=[self.own], action="move", x=99, y=0)
        self.assertEqual(caught.exception.code, "cell_unavailable")
        self.assertTrue(caught.exception.retryable)

    def test_no_usable_units_is_distinct_from_bad_arguments(self):
        with self.assertRaises(ActionError) as caught:
            self.port.order_units(unit_ids=[self.enemy], action="stop")
        self.assertEqual(caught.exception.code, "no_usable_units")

    def test_schema_rejections_use_invalid_arguments(self):
        server = MCPServer(engine_port=self.port)
        missing = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                 "params": {"name": "order_units",
                                            "arguments": {"unit_ids": [self.own]}}})["result"]
        self.assertTrue(missing["isError"])
        self.assertEqual(missing["structuredContent"]["code"], "invalid_arguments")
        extra = server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                               "params": {"name": "order_units",
                                          "arguments": {"unit_ids": [self.own],
                                                        "action": "stop", "extra": 1}}})["result"]
        self.assertTrue(extra["isError"])
        self.assertEqual(extra["structuredContent"]["code"], "invalid_arguments")

    def test_the_server_maps_boundary_errors_to_structured_content(self):
        self.reader.state.stage = 0
        result = self.server_call("order_units", unit_ids=[self.own], action="stop")
        self.assertTrue(result["isError"])
        self.assertEqual(result["structuredContent"]["code"], "not_in_game")
        self.assertTrue(result["structuredContent"]["retryable"])
        self.assertEqual(result["structuredContent"]["action"], "wait_for_start")

    def test_native_command_failure_maps_to_command_failed(self):
        self.commands.error = RA2YRCppError("submission unknown")
        result = self.server_call("order_units", unit_ids=[self.own], action="stop")
        self.assertTrue(result["isError"])
        self.assertEqual(result["structuredContent"]["code"], "command_failed")
        self.assertFalse(result["structuredContent"]["retryable"])

    def test_target_race_maps_to_target_unavailable(self):
        self.reader.state.objects = [item for item in self.reader.state.objects
                                     if item.pointer_self != 901]
        result = self.server_call("order_units_to_target", unit_ids=[self.own],
                                  action="attack", target_id=self.enemy)
        self.assertTrue(result["isError"])
        self.assertEqual(result["structuredContent"]["code"], "target_unavailable")
        self.assertTrue(result["structuredContent"]["retryable"])


if __name__ == "__main__":
    unittest.main()
