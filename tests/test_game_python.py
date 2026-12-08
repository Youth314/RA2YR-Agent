import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ra2yr_agent.mcp.game_python import GamePythonRunner
from ra2yr_agent.mcp.game_python_spec import method_table, stub_text


class FakePort:
    def query_units(self, **filters):
        return {"units": [{"id": 3, "type_name": "GI"}]}

    def query_buildings(self, **filters):
        return {"buildings": []}

    def get_game_info(self):
        return {"stage": 2}

    def get_player_state(self):
        return {"player": {"house_id": 1}}

    def wait_frames(self, count, timeout=None):
        return {"waited": count}

    def order_units_to_cell(self, *, unit_ids, action, x, y):
        self.last_order = (unit_ids, action, x, y)
        return {"order": action}

    def order_units_to_target(self, *, unit_ids, action, target_id):
        self.last_order = (unit_ids, action, target_id)
        return {"order": action}

    def order_units(self, *, unit_ids, action):
        self.last_order = (unit_ids, action)
        return {"order": action}

    def produce(self, *, type, count=1):
        return {"type": type, "count": count}

    def control_production(self, *, action, line):
        return {"action": action, "line": line}

    def place_building(self, *, type, x, y):
        return {"placed": type}

    def place_query(self, *, type, cells):
        return {"type": type, "cells": cells}

    def set_group(self, *, name, unit_ids):
        return {"group": name}

    def query_groups(self):
        return {"groups": []}

    def clear_group(self, *, name):
        return {"cleared": name}

    def place_beacon(self, *, cell_x, cell_y):
        return {"slot": 0}

    def remove_beacon(self, *, slot=None, cell_x=None, cell_y=None):
        return {"removed": True}

    def set_beacon_text(self, *, text, slot=None, cell_x=None, cell_y=None):
        return {"text": text}


class RunnerTests(unittest.TestCase):
    def test_code_calls_read_only_api(self):
        with tempfile.TemporaryDirectory() as home:
            runner = GamePythonRunner(FakePort(), Path(home))
            result = runner.run(code="print(game.observe.units())", file=None,
                                timeout_s=10)
            self.assertEqual(result["status"], "ok")
            self.assertIn("'id': 3", result["stdout"])

    def test_file_can_import_workspace_lib(self):
        with tempfile.TemporaryDirectory() as home:
            (Path(home) / "lib").mkdir()
            (Path(home) / "lib" / "helper.py").write_text("VALUE = 42\n")
            (Path(home) / "scripts").mkdir()
            (Path(home) / "scripts" / "run.py").write_text(
                "from helper import VALUE\nprint(VALUE)\n")
            result = GamePythonRunner(FakePort(), Path(home)).run(
                code=None, file="scripts/run.py", timeout_s=10)
            self.assertEqual(result["status"], "ok")
            self.assertIn("42", result["stdout"])

    def test_orders_facade(self):
        with tempfile.TemporaryDirectory() as home:
            result = GamePythonRunner(FakePort(), Path(home)).run(
                code="print(game.orders.move([1, 2], 10, 20))",
                file=None, timeout_s=10)
            self.assertEqual(result["status"], "ok")
            self.assertIn("move", result["stdout"])

    def test_exception_is_structured(self):
        with tempfile.TemporaryDirectory() as home:
            result = GamePythonRunner(FakePort(), Path(home)).run(
                code="raise ValueError('bad')", file=None, timeout_s=10)
            self.assertEqual(result["status"], "error")
            self.assertEqual(result["exception"]["type"], "ValueError")

    def test_file_outside_workspace_rejected(self):
        with tempfile.TemporaryDirectory() as home:
            with self.assertRaises(ValueError):
                GamePythonRunner(FakePort(), Path(home)).run(
                    code=None, file="../outside.py", timeout_s=10)


class SpecTests(unittest.TestCase):
    def test_spec_has_observe_and_clock(self):
        names = {item["name"] for item in method_table()}
        self.assertIn("observe.units", names)
        self.assertIn("clock.wait_frames", names)
        self.assertIn("orders.move", names)
        self.assertIn("beacons.place", names)
        self.assertIn("game: _Game", stub_text())


class ToolTests(unittest.TestCase):
    def test_game_python_tool_runs_code(self):
        from ra2yr_agent.mcp.server import MCPServer
        with tempfile.TemporaryDirectory() as home, patch.dict(
                os.environ, {"RA2YR_AGENT_HOME": home}):
            server = MCPServer()
            fake = FakePort()
            server._port = lambda client=None: fake
            result = server._call_tool({
                "name": "game_python",
                "arguments": {"code": "print(game.observe.game_info())"},
            })
            self.assertFalse(result.get("isError"))
            self.assertIn("stage", result["content"][0]["text"])


if __name__ == "__main__":
    unittest.main()
