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
