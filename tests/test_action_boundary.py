"""Stable boundary codes for write commands."""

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



if __name__ == "__main__":
    unittest.main()
