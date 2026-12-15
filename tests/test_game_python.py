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
    def refresh_state(self, force=False):
        return {}

    def _require_in_game(self):
        return None

    def query_units(self, **filters):
        return {"units": [{"id": 3, "type_name": "GI"}]}

    def query_buildings(self, **filters):
        return {"buildings": []}

    def get_game_info(self):
        return {"stage": 2}

    def get_player_state(self):
        return {"player": {"house_id": 1}}

    def wait_frames(self, count, timeout=None):
        waits = getattr(self, "wait_calls", None)
        if waits is None:
            waits = self.wait_calls = []
        waits.append(count)
        return {"waited": count}

    def ui_right_click(self):
        self.right_clicks = getattr(self, "right_clicks", 0) + 1
        self.last_ui = ("right_click",)
        return {"submitted": True}

    def list_buildable(self, **filters):
        return {"items": []}

    def get_production_state(self):
        return {"lines": []}

    def get_map_cells(self, *, x, y, width=1, height=1, fields=None):
        return {"cells": [{"x": x, "y": y}]}

    def redeploy_building(self, *, building_id, x, y):
        return {"building_id": building_id}

    def unload_building(self, *, building_id):
        return {"building_id": building_id}

    def set_primary_factory(self, *, building_id):
        return {"building_id": building_id}

    def set_rally_point(self, *, building_id, x, y):
        return {"building_id": building_id}

    def launch_superweapon(self, *, superweapon, x, y):
        return {"fired": superweapon}

    def launch_chronosphere(self, *, source_x, source_y, target_x, target_y):
        return {"fired": True}

    def ui_sequence(self, *, operations):
        self.last_sequence = operations
        return {"submitted": True, "outcome": "ok", "failed_step": -1,
                "completed_steps": len(operations), "error": ""}

    def order_units_to_cell(self, *, unit_ids, action, x, y):
        self.last_order = (unit_ids, action, x, y)
        return {"order": action}

    def group_unit_ids(self, name):
        self.group_calls = getattr(self, "group_calls", []) + [name]
        groups = getattr(self, "groups", {})
        if name not in groups:
            raise ValueError(f"unknown group: {name}")
        return list(groups[name])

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

    class _Pool:
        def resolve_address(self, object_id, **kwargs):
            return 0x1000 + int(object_id)

        def resolve_unique_id(self, object_id, **kwargs):
            return 0x2000 + int(object_id)

        def kind_of(self, object_id):
            return "units" if int(object_id) < 100 else "buildings"

        def rows(self, kind, visible=True):
            return [{"id": 1, "position": {"cell_x": 5, "cell_y": 6}}]

    _pool = _Pool()

    def _game_commands(self):
        return self

    def ui_sequence(self, operations=None, **kwargs):
        operations = operations if operations is not None else kwargs.get("operations")
        self.last_ui = ("sequence", operations)
        return {"submitted": True, "outcome": "ok", "failed_step": -1,
                "completed_steps": len(operations), "error": ""}

    def ui_select(self, *object_ids):
        self.last_ui = ("select", object_ids)
        return {"submitted": True}

    def ui_click_cell(self, *, x, y):
        self.last_ui = ("click_cell", x, y)
        return {"submitted": True}

    def ui_click_object(self, *, object_id, cell):
        self.last_ui = ("click_object", object_id, cell)
        return {"submitted": True}

    place_ok = True

    def ui_place_building(self, *, type, cell):
        self.last_ui = ("place", type, cell)
        return {"placed": self.place_ok}

    def ui_command(self, *, name, wwkey=0):
        self.last_ui = ("command", name, wwkey)
        return {"submitted": True, "command": name}

    def ui_set_mode(self, *, mode, on):
        self.last_ui = ("mode", mode, on)
        return {"submitted": True}


class SidebarPort(FakePort):
    def __init__(self):
        self.produced = 0
        self.cameo_clicks = []
        self.ready = True
        self.place_ok = True

    def _resolve_type(self, type_name):
        return {"type_id": "MTNK", "type_name": "MTNK", "line": "vehicles",
                "abstract_type": 1, "array_index": 2}

    def ui_sidebar_cameos(self, *, tab, all_pages=False):
        return ["1:2"] if tab == 3 else []

    def production_status(self, *, type):
        return {"type_id": type, "line": "vehicles", "has_factory": True,
                "total": self.produced, "paused": False,
                "ready_to_place": self.ready}

    def ui_right_click(self):
        return super().ui_right_click()

    def place_query(self, *, type, cells):
        cell = {"x": int(cells[0][0]), "y": int(cells[0][1])}
        return {"legal": [cell] if self.place_ok else [],
                "verdicts": [{"cell": cell, "proximity": self.place_ok,
                              "proximity_extra": self.place_ok,
                              "can_place": self.place_ok}]}

    def ui_sidebar_cameo(self, *, tab, item_type, item_index,
                         right_click=False, shift=False):
        self.cameo_clicks.append((tab, item_type, item_index, right_click, shift))
        if not right_click:
            self.produced += 1
            if self.place_ok:
                self.ready = False
        return {"submitted": True}

    def get_production_state(self):
        current = {"type_id": "MTNK", "type_name": "MTNK"} if self.produced else None
        queue = ([{"type_id": "MTNK", "type_name": "MTNK",
                   "count": self.produced - 1}] if self.produced > 1 else [])
        return {"lines": [{"line": "vehicles", "has_factory": True,
                           "current": current, "queue": queue,
                           "paused": False, "ready_to_place": False}]}


class RunnerTests(unittest.TestCase):
    def test_code_calls_read_only_api(self):
        with tempfile.TemporaryDirectory() as home:
            runner = GamePythonRunner(FakePort(), Path(home))
            result = runner.run(code="print(game.observe.units())", file=None,
                                timeout_s=10)
            self.assertEqual(result["status"], "ok")
            self.assertIn("'id': 3", result["stdout"])

    def test_docs_are_listed_and_read_only(self):
        with tempfile.TemporaryDirectory() as home:
            result = GamePythonRunner(FakePort(), Path(home)).run(
                code=("print(game.docs.list())\n"
                      "page = game.docs.read('game-python-api')\n"
                      "print(page['title'], len(page['text']) > 100)\n"
                      "print(hasattr(game.docs, 'write'))\n"),
                file=None, timeout_s=10)
            self.assertEqual(result["status"], "ok")
            self.assertIn("game-python-api", result["stdout"])
            self.assertIn("game_python API True", result["stdout"])
            self.assertIn("False", result["stdout"])

    def test_session_workspace_helpers_are_importable(self):
        with tempfile.TemporaryDirectory() as home:
            workspace = Path(home)
            (workspace / "helpers").mkdir()
            (workspace / "helpers" / "helper.py").write_text("VALUE = 42\n")
            runner = GamePythonRunner(FakePort(), workspace, prepare_layout=False)
            result = runner.run(code="from helper import VALUE\nprint(VALUE)",
                                file=None, timeout_s=10)
            self.assertEqual(result["status"], "ok")
            self.assertIn("42", result["stdout"])
            # A caller-owned workspace is not given the application scratch dirs.
            self.assertFalse((workspace / "lib").exists())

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

    def test_old_orders_namespace_is_hidden(self):
        with tempfile.TemporaryDirectory() as home:
            result = GamePythonRunner(FakePort(), Path(home)).run(
                code="print(game.commands.move([1, 2], (10, 20)))",
                file=None, timeout_s=10)
            self.assertEqual(result["status"], "ok")
            self.assertIn("completed_steps", result["stdout"])

    def test_notify_through_worker(self):
        from ra2yr_agent.mcp.events import EventHub
        sent = []
        with tempfile.TemporaryDirectory() as home:
            runner = GamePythonRunner(
                FakePort(), Path(home),
                events=EventHub(lambda c, e: sent.append((c, e))), client="x")
            self.addCleanup(runner.close)
            result = runner.run(code='print(game.notify("hello", {"x": 1}))',
                                file=None, timeout_s=10)
            self.assertEqual(result["status"], "ok")
            self.assertEqual(sent[0][1]["message"], "hello")

    def test_event_poll_reads_the_ledger_without_waking(self):
        from ra2yr_agent.mcp.events import EventHub
        sent = []
        with tempfile.TemporaryDirectory() as home:
            hub = EventHub(lambda c, e: sent.append((c, e)))
            hub.handle("x", {"event": "unit_seen", "frame": 3,
                             "data": {"owner": 1}})
            runner = GamePythonRunner(
                FakePort(), Path(home), events=hub, client="x")
            self.addCleanup(runner.close)
            result = runner.run(
                code="print(game.events.poll(after_id=0, limit=10))",
                file=None, timeout_s=10)
            self.assertEqual(result["status"], "ok")
            self.assertIn("unit_seen", result["stdout"])
            self.assertEqual(sent, [])

    def test_event_mute_through_worker(self):
        from ra2yr_agent.mcp.events import EventHub
        with tempfile.TemporaryDirectory() as home:
            hub = EventHub(lambda client, envelope: None)
            runner = GamePythonRunner(
                FakePort(), Path(home), events=hub, client="x")
            self.addCleanup(runner.close)
            result = runner.run(
                code=("print(game.events.mute('unit_seen'))\n"
                      "print(game.events.list_mutes())"),
                file=None, timeout_s=10)
            self.assertEqual(result["status"], "ok")
            self.assertIn("unit_seen", result["stdout"])

    def test_ui_facade(self):
        port = FakePort()
        with tempfile.TemporaryDirectory() as home:
            result = GamePythonRunner(port, Path(home)).run(
                code=("game.ui.select(1, 2)\n"
                      "game.ui.click((10, 20), object_id=2)\n"
                      "game.ui.set_mode('repair', True)\n"),
                file=None, timeout_s=10)
            self.assertEqual(result["status"], "ok")
            self.assertEqual(port.last_ui, ("sequence", [
                {"op": "set_mode", "mode": "repair", "on": True},
            ]))

    def test_produce_uses_sidebar_cameos_and_reports_the_delta(self):
        port = SidebarPort()
        with tempfile.TemporaryDirectory() as home:
            result = GamePythonRunner(port, Path(home)).run(
                code="print(game.commands.produce('MTNK', 2))",
                file=None, timeout_s=10)
            self.assertEqual(result["status"], "ok")
            self.assertIn("'submitted': 'all'", result["stdout"])
            self.assertIn("'requested': 2", result["stdout"])
            self.assertEqual(len(port.cameo_clicks), 2)

    def test_place_reports_the_engine_decision(self):
        port = SidebarPort()
        with tempfile.TemporaryDirectory() as home:
            result = GamePythonRunner(port, Path(home)).run(
                code="print(game.commands.place('GADEPT', (1, 2)))",
                file=None, timeout_s=10)
            self.assertEqual(result["status"], "ok")
            self.assertIn("'submitted': 'all'", result["stdout"])
            self.assertIn("'cell': {'x': 1, 'y': 2}", result["stdout"])
            self.assertEqual(port.right_clicks, 1)

    def test_unit_order_accepts_a_session_group(self):
        port = FakePort()
        port.groups = {"alpha": [7, 8]}
        with tempfile.TemporaryDirectory() as home:
            result = GamePythonRunner(port, Path(home)).run(
                code="print(game.commands.move(group='alpha', cell=(10, 20)))",
                file=None, timeout_s=10)
            self.assertEqual(result["status"], "ok")
            self.assertIn("'submitted': 'all'", result["stdout"])
            self.assertEqual(port.group_calls, ["alpha"])

    def test_unit_order_rejects_both_sources_at_once(self):
        port = FakePort()
        with tempfile.TemporaryDirectory() as home:
            result = GamePythonRunner(port, Path(home)).run(
                code="print(game.commands.move([1], (10, 20), group='alpha'))",
                file=None, timeout_s=10)
            self.assertEqual(result["status"], "error")
            self.assertIn("exactly one of unit_ids or group",
                          result["exception"]["message"])

    def test_exclusive_block_holds_and_releases_the_gate(self):
        from ra2yr_agent.seat_lease import SeatWriteGate
        gate = SeatWriteGate()
        runner = GamePythonRunner(FakePort(), Path(tempfile.mkdtemp()), gate=gate)
        result = runner.run(
            code="with game.exclusive():\n    print(len(game.observe.units()['units']))",
            file=None, timeout_s=10)
        self.assertEqual(result["status"], "ok")
        self.assertIn("1", result["stdout"])
        self.assertIsNone(gate.snapshot()["owner"])

    def test_exclusive_block_raises_seat_busy_when_held(self):
        from ra2yr_agent.seat_lease import SeatWriteGate
        gate = SeatWriteGate()
        gate.acquire("handler:x")
        runner = GamePythonRunner(FakePort(), Path(tempfile.mkdtemp()), gate=gate)
        result = runner.run(
            code=("try:\n"
                  "    with game.exclusive(timeout=0.05):\n"
                  "        pass\n"
                  "except Exception as error:\n"
                  "    print(type(error).__name__)"),
            file=None, timeout_s=10)
        self.assertEqual(result["status"], "ok")
        self.assertIn("SeatBusy", result["stdout"])
        gate.release_all("handler:x")

    def test_writes_return_seat_busy_while_reads_run(self):
        from ra2yr_agent.seat_lease import SeatWriteGate
        gate = SeatWriteGate()
        gate.acquire("handler:x")
        runner = GamePythonRunner(FakePort(), Path(tempfile.mkdtemp()), gate=gate)
        read = runner.run(code="print(len(game.observe.units()['units']))",
                          file=None, timeout_s=10)
        self.assertEqual(read["status"], "ok")
        self.assertIn("1", read["stdout"])
        write = runner.run(code="print(game.commands.move([1], (1, 2)))",
                           file=None, timeout_s=10)
        self.assertEqual(write["status"], "ok")
        self.assertIn("'reason': 'seat_busy'", write["stdout"])
        gate.release_all("handler:x")

    def test_write_receipt_has_five_fields(self):
        port = FakePort()
        with tempfile.TemporaryDirectory() as home:
            result = GamePythonRunner(port, Path(home)).run(
                code="print(game.commands.move([1], (10, 20)))",
                file=None, timeout_s=10)
            self.assertEqual(result["status"], "ok")
            for key in ("'submitted'", "'executed'", "'changed'",
                        "'reason'", "'dropped'", "'details'"):
                self.assertIn(key, result["stdout"])

    def test_commands_reset_before_dispatch(self):
        port = FakePort()
        with tempfile.TemporaryDirectory() as home:
            result = GamePythonRunner(port, Path(home)).run(
                code="print(game.commands.move([1], (10, 20)))",
                file=None, timeout_s=10)
            self.assertEqual(result["status"], "ok")
            self.assertEqual(port.right_clicks, 1)
            self.assertEqual(port.wait_calls, [5])
            self.assertEqual(port.last_ui[0], "sequence")

    def test_produce_does_not_reset(self):
        port = SidebarPort()
        with tempfile.TemporaryDirectory() as home:
            result = GamePythonRunner(port, Path(home)).run(
                code="print(game.commands.produce('MTNK', 1))",
                file=None, timeout_s=10)
            self.assertEqual(result["status"], "ok")
            self.assertEqual(getattr(port, "right_clicks", 0), 0)

    def test_beacon_text_does_not_reset(self):
        port = FakePort()
        with tempfile.TemporaryDirectory() as home:
            result = GamePythonRunner(port, Path(home)).run(
                code="print(game.commands.beacon_text('hello', slot=0))",
                file=None, timeout_s=10)
            self.assertEqual(result["status"], "ok")
            self.assertEqual(getattr(port, "right_clicks", 0), 0)

    def test_reset_scope_excludes_sidebar_and_primitives(self):
        self.assertIn("commands.fire", GamePythonRunner._RESET_BEFORE)
        self.assertIn("commands.chronosphere", GamePythonRunner._RESET_BEFORE)
        self.assertIn("commands.primary", GamePythonRunner._RESET_BEFORE)
        self.assertNotIn("commands.produce", GamePythonRunner._RESET_BEFORE)
        self.assertNotIn("commands.beacon_text", GamePythonRunner._RESET_BEFORE)
        self.assertNotIn("ui.click", GamePythonRunner._RESET_BEFORE)

    def test_commands_stop_uses_the_ui_command(self):
        port = FakePort()
        with tempfile.TemporaryDirectory() as home:
            result = GamePythonRunner(port, Path(home)).run(
                code="print(game.commands.stop([1]))", file=None, timeout_s=10)
            self.assertEqual(result["status"], "ok")
            self.assertIn("StopObject", result["stdout"])
            self.assertEqual(port.last_ui, ("command", "StopObject", 0))

    def test_debug_namespace_is_opt_in(self):
        with tempfile.TemporaryDirectory() as home:
            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop("RA2YR_DEBUG_API", None)
                result = GamePythonRunner(FakePort(), Path(home)).run(
                    code="print(hasattr(game, 'debug'))", file=None, timeout_s=10)
                self.assertEqual(result["stdout"].strip(), "False")
            with patch.dict(os.environ, {"RA2YR_DEBUG_API": "1"}):
                result = GamePythonRunner(FakePort(), Path(home)).run(
                    code="print(hasattr(game, 'debug'))", file=None, timeout_s=10)
                self.assertEqual(result["stdout"].strip(), "True")

    def test_expanded_observation_and_buildings(self):
        with tempfile.TemporaryDirectory() as home:
            result = GamePythonRunner(FakePort(), Path(home)).run(
                code=("print(game.observe.production_state())\n"
                      "print(game.observe.map_cells(1, 2))\n"
                      "print(game.observe.player_state())\n"),
                file=None, timeout_s=10)
            self.assertEqual(result["status"], "ok")
            self.assertIn("lines", result["stdout"])

    def test_commands_facade(self):
        with tempfile.TemporaryDirectory() as home:
            result = GamePythonRunner(FakePort(), Path(home)).run(
                code="print(game.commands.move([1], (10, 20)))",
                file=None, timeout_s=10)
            self.assertEqual(result["status"], "ok")
            self.assertIn("completed_steps", result["stdout"])

    def test_exception_is_structured(self):
        with tempfile.TemporaryDirectory() as home:
            result = GamePythonRunner(FakePort(), Path(home)).run(
                code="raise ValueError('bad')", file=None, timeout_s=10)
            self.assertEqual(result["status"], "error")
            self.assertEqual(result["exception"]["type"], "ValueError")

    def test_namespace_persists_between_calls(self):
        with tempfile.TemporaryDirectory() as home:
            runner = GamePythonRunner(FakePort(), Path(home))
            self.addCleanup(runner.close)
            runner.run(code="value = 41", file=None, timeout_s=10)
            result = runner.run(code="print(value + 1)", file=None, timeout_s=10)
            self.assertEqual(result["stdout"], "42\n")

    def test_reset_clears_namespace(self):
        with tempfile.TemporaryDirectory() as home:
            runner = GamePythonRunner(FakePort(), Path(home))
            self.addCleanup(runner.close)
            runner.run(code="value = 41", file=None, timeout_s=10)
            result = runner.run(code="print('value' in globals())", file=None,
                                timeout_s=10, reset=True)
            self.assertEqual(result["stdout"], "False\n")

    def test_timeout_then_restart(self):
        with tempfile.TemporaryDirectory() as home:
            runner = GamePythonRunner(FakePort(), Path(home))
            self.addCleanup(runner.close)
            first = runner.run(code="import time; time.sleep(5)", file=None,
                               timeout_s=1)
            self.assertEqual(first["status"], "timeout")
            second = runner.run(code="print('alive')", file=None, timeout_s=10)
            self.assertEqual(second["status"], "ok")
            self.assertIn("alive", second["stdout"])

    def test_crash_then_restart(self):
        with tempfile.TemporaryDirectory() as home:
            runner = GamePythonRunner(FakePort(), Path(home))
            self.addCleanup(runner.close)
            first = runner.run(code="import os; os._exit(3)", file=None,
                               timeout_s=10)
            self.assertEqual(first["status"], "error")
            self.assertEqual(first["exception"]["type"], "WorkerExited")
            second = runner.run(code="print('alive')", file=None, timeout_s=10)
            self.assertEqual(second["status"], "ok")

    def test_timeout_is_reported(self):
        with tempfile.TemporaryDirectory() as home:
            result = GamePythonRunner(FakePort(), Path(home)).run(
                code="import time; time.sleep(5)", file=None, timeout_s=1)
            self.assertEqual(result["status"], "timeout")
            self.assertTrue(result["last_call_may_have_submitted"])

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
        self.assertIn("commands.stop", names)
        self.assertIn("commands.produce", names)
        self.assertIn("commands.primary", names)
        self.assertIn("commands.beacon_place", names)
        self.assertIn("commands.set_rally", names)
        self.assertIn("commands.fire", names)
        self.assertIn("ui.command", names)
        self.assertNotIn("orders.move", names)
        self.assertNotIn("buildings.rally", names)
        self.assertIn("game: _Game", stub_text())


class SeatParallelTests(unittest.TestCase):
    def test_different_seats_overlap(self):
        import threading
        from ra2yr_agent.mcp.server import MCPServer
        class SlowPort(FakePort):
            def get_game_info(self):
                import time as _time
                _time.sleep(0.3)
                return {"stage": 2}
        with tempfile.TemporaryDirectory() as home, patch.dict(
                os.environ, {"RA2YR_AGENT_HOME": home}):
            server = MCPServer()
            port = SlowPort()
            server._port = lambda client=None: port
            threads = [threading.Thread(target=lambda c=c: server._game_python(
                {"code": "print(game.observe.game_info())"}, c)) for c in ("a", "b")]
            start = __import__("time").monotonic()
            for t in threads: t.start()
            for t in threads: t.join()
            elapsed = __import__("time").monotonic() - start
            self.assertLess(elapsed, 0.55)

    def test_same_seat_is_serialized(self):
        import threading
        from ra2yr_agent.mcp.server import MCPServer
        class SlowPort(FakePort):
            def get_game_info(self):
                import time as _time
                _time.sleep(0.3)
                return {"stage": 2}
        with tempfile.TemporaryDirectory() as home, patch.dict(
                os.environ, {"RA2YR_AGENT_HOME": home}):
            server = MCPServer()
            port = SlowPort()
            server._port = lambda client=None: port
            threads = [threading.Thread(target=lambda: server._game_python(
                {"code": "print(game.observe.game_info())"}, "same")) for _ in range(2)]
            start = __import__("time").monotonic()
            for t in threads: t.start()
            for t in threads: t.join()
            elapsed = __import__("time").monotonic() - start
            self.assertGreaterEqual(elapsed, 0.55)

class ToolTests(unittest.TestCase):
    def test_game_python_keeps_worker_between_calls(self):
        from ra2yr_agent.mcp.server import MCPServer
        with tempfile.TemporaryDirectory() as home, patch.dict(
                os.environ, {"RA2YR_AGENT_HOME": home}):
            server = MCPServer()
            port = FakePort()
            server._port = lambda client=None: port
            server._game_python({"code": "value = 41"}, "same")
            result = server._game_python(
                {"code": "print(value + 1)"}, "same")
            self.assertEqual(result["stdout"], "42\n")
            server.close()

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
