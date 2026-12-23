import io
import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from ra2yr_agent.mcp.game_python import (GamePythonRunner, RunLimitError,
                                        RunUnknownError)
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

    waypoint_check = {
        "max_points": 15,
        "planning_path_limit": 12,
        "used_paths": 0,
        "free_paths": 12,
        "selected_path_index": -1,
        "selected_path_points": 0,
        "selected_path_current_index": -1,
        "selected_can_add": False,
        "can_start_path": True,
    }

    def ui_waypoint_check(self):
        return dict(self.waypoint_check)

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

    def test_match_info_works_without_a_port(self):
        with tempfile.TemporaryDirectory() as home:
            info = {"schema": 1, "match_id": "m", "players": [{"slot": 0}]}
            runner = GamePythonRunner(None, Path(home), match_info=lambda: info)
            self.addCleanup(runner.close)
            result = runner.run(
                code="import json; print(json.dumps(game.match_info(), sort_keys=True))",
                file=None, timeout_s=10)
            self.assertEqual(result["status"], "ok", result)
            self.assertEqual(json.loads(result["stdout"]), info)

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
            result = runner.run(
                code='print(game.notify("hello", {"x": 1}))\n'
                     'print(game.notify("urgent", {"x": 2}, urgent=True))',
                file=None, timeout_s=10)
            self.assertEqual(result["status"], "ok")
            self.assertEqual(sent[0][1]["message"], "hello")
            self.assertIs(sent[0][1]["urgent"], False)
            self.assertEqual(sent[1][1]["message"], "urgent")
            self.assertIs(sent[1][1]["urgent"], True)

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
        self.assertEqual(result["status"], "ok", result)
        self.assertIn("1", result["stdout"], result)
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

    def test_path_receipt_includes_native_waypoint_check(self):
        port = FakePort()
        with tempfile.TemporaryDirectory() as home:
            result = GamePythonRunner(port, Path(home)).run(
                code="print(game.commands.path([1], [(1, 2), (3, 4)]))",
                file=None, timeout_s=10)
            self.assertEqual(result["status"], "ok")
            self.assertIn("'waypoint_check'", result["stdout"])
            self.assertIn("'max_points': 15", result["stdout"])
            self.assertIn("'requested_points': 2", result["stdout"])

    def test_path_native_limit_rejection_is_a_receipt(self):
        port = FakePort()
        port.waypoint_check = {**port.waypoint_check, "max_points": 1}
        with tempfile.TemporaryDirectory() as home:
            result = GamePythonRunner(port, Path(home)).run(
                code="print(game.commands.path([1], [(1, 2), (3, 4)]))",
                file=None, timeout_s=10)
            self.assertEqual(result["status"], "ok")
            self.assertIn("'submitted': 'none'", result["stdout"])
            self.assertIn("'changed': False", result["stdout"])
            self.assertIn("'reason': 'waypoint_limit'", result["stdout"])
            self.assertIn("'waypoint_check'", result["stdout"])
            self.assertNotEqual(getattr(port, "last_ui", (None,))[0], "sequence")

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

    def test_rpc_error_exposes_submission_fields_to_the_script(self):
        from ra2yr_agent.engine.ra2yrcpp.client import RA2YRCppError

        class TimeoutPort(FakePort):
            def ui_sidebar_cameo(self, *, tab, item_type, item_index,
                                 right_click=False, shift=False):
                raise RA2YRCppError("RA2YRCpp connection timed out")

        with tempfile.TemporaryDirectory() as home:
            result = GamePythonRunner(TimeoutPort(), Path(home)).run(
                code=("try:\n"
                      "    game.ui.sidebar_cameo('vehicles', 1, 2)\n"
                      "except Exception as error:\n"
                      "    print(type(error).__name__)\n"
                      "    print(error.method, error.rpc_id, error.code, error.phase,\n"
                      "          error.may_have_submitted, error.retryable)\n"
                      "    print(error)\n"),
                file=None, timeout_s=10)
            self.assertEqual(result["status"], "ok", result)
            stdout = result["stdout"]
            self.assertIn("RpcCallError", stdout)
            self.assertIn("ui.sidebar_cameo 1 timeout sent_unknown True False",
                          stdout)
            self.assertIn("may_have_submitted=true", stdout)

    def test_namespace_does_not_persist_between_runs(self):
        with tempfile.TemporaryDirectory() as home:
            runner = GamePythonRunner(FakePort(), Path(home))
            self.addCleanup(runner.close)
            runner.run(code="value = 41", file=None, timeout_s=10)
            result = runner.run(code="print('value' in globals())", file=None,
                                timeout_s=10)
            self.assertEqual(result["stdout"], "False\n")

    def test_each_run_has_its_own_worker(self):
        with tempfile.TemporaryDirectory() as home:
            runner = GamePythonRunner(FakePort(), Path(home))
            self.addCleanup(runner.close)
            first = runner.start(code="import time; time.sleep(5)", file=None)
            second = runner.start(code="import time; time.sleep(5)", file=None)
            try:
                pids = {runner._lookup(first["run_id"]).worker.proc.pid,
                        runner._lookup(second["run_id"]).worker.proc.pid}
                self.assertEqual(len(pids), 2)
            finally:
                runner.cancel_all("test done")
                for run in (first, second):
                    runner._lookup(run["run_id"]).terminal_event.wait(5)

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
        self.assertIn("match_info", names)
        self.assertNotIn("orders.move", names)
        self.assertNotIn("buildings.rally", names)
        self.assertIn("game: _Game", stub_text())
        self.assertIn("notify(message, data=None, urgent=False) -> dict",
                      {item["signature"] for item in method_table()})
        self.assertIn("def notify(self, message, data=None, urgent=False)",
                      stub_text())
        self.assertIn("def match_info(self) -> dict", stub_text())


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

    def test_same_seat_reads_overlap(self):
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
            self.assertLess(elapsed, 0.55)
            server.close()

class ToolTests(unittest.TestCase):
    def test_game_python_tool_uses_a_fresh_worker(self):
        from ra2yr_agent.mcp.server import MCPServer
        with tempfile.TemporaryDirectory() as home, patch.dict(
                os.environ, {"RA2YR_AGENT_HOME": home}):
            server = MCPServer()
            port = FakePort()
            server._port = lambda client=None: port
            server._game_python({"code": "value = 41"}, "same")
            result = server._game_python(
                {"code": "print('value' in globals())"}, "same")
            self.assertEqual(result["stdout"], "False\n")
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


class AsyncRunnerTests(unittest.TestCase):
    def _drain(self, runner, run_id, timeout=5.0):
        cursor = 0
        chunks = []
        deadline = time.monotonic() + timeout
        last = None
        while time.monotonic() < deadline:
            last = runner.read(run_id, cursor)
            chunks.extend(last["chunks"])
            cursor = last["next_cursor"]
            if last["eof"] and not last["chunks"]:
                return chunks, last
            time.sleep(0.01)
        self.fail(f"run {run_id} did not finish: {last!r}")

    def _wait_for_text(self, runner, run_id, needle, timeout=3.0):
        cursor = 0
        text = ""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            data = runner.read(run_id, cursor)
            text += "".join(chunk["text"] for chunk in data["chunks"])
            cursor = data["next_cursor"]
            if needle in text:
                return text
            if data["eof"]:
                break
            time.sleep(0.01)
        self.fail(f"never saw {needle!r} in {text!r}")

    def test_events_can_be_registered_without_a_seat(self):
        from ra2yr_agent.mcp.events import EventHub
        hub = EventHub(lambda client, envelope: None)
        with tempfile.TemporaryDirectory() as home:
            runner = GamePythonRunner(None, Path(home), events=hub, client="s1")
            self.addCleanup(runner.close)
            result = runner.run(
                code="game.events.subscribe('early', types=['unit_ready'], wake=False)\n"
                     "print(game.events.list())",
                file=None, timeout_s=15)
            self.assertEqual(result["status"], "ok", result)
            self.assertEqual([spec["name"] for spec in hub.list("s1")], ["early"])
            self.assertIn("'early'", result["stdout"])

    def test_stdlib_imports_work_and_outside_reads_are_blocked(self):
        with tempfile.TemporaryDirectory() as home, \
                tempfile.TemporaryDirectory() as outside:
            secret = Path(outside) / "secret.txt"
            secret.write_text("x")
            runner = GamePythonRunner(FakePort(), Path(home))
            self.addCleanup(runner.close)
            result = runner.run(
                code="import collections, statistics\n"
                     "print(len(collections.Counter('aab')), statistics.mean([1, 2, 3]))",
                file=None, timeout_s=15)
            self.assertEqual(result["status"], "ok", result)
            self.assertIn("2 2", result["stdout"])
            blocked = runner.run(code=f"open({str(secret)!r})",
                                 file=None, timeout_s=15)
            self.assertEqual(blocked["status"], "error", blocked)
            self.assertEqual(blocked["exception"]["type"], "PermissionError")

    def test_a_dead_game_is_named_apart_from_a_missing_seat(self):
        from ra2yr_agent.engine.ra2yrcpp.client import RA2YRCppError

        class DeadPort(FakePort):
            def refresh_state(self, force=False):
                raise RA2YRCppError("[Errno 111] Connection refused")

            def query_units(self, **filters):
                raise RA2YRCppError("[Errno 111] Connection refused")

        with tempfile.TemporaryDirectory() as home:
            runner = GamePythonRunner(DeadPort(), Path(home))
            self.addCleanup(runner.close)
            read = runner.run(code="game.observe.units()", file=None, timeout_s=15)
            self.assertEqual(read["status"], "error", read)
            self.assertIn("game process is not running",
                          read["exception"]["message"])
            write = runner.run(code="print(game.commands.stop([3]))",
                               file=None, timeout_s=15)
            self.assertEqual(write["status"], "ok", write)
            self.assertIn("'game_not_running'", write["stdout"])

    def test_start_can_use_the_workspace_and_worker_uses_no_lease_for_reads(self):
        from ra2yr_agent.seat_lease import SeatWriteGate
        gate = SeatWriteGate()
        with tempfile.TemporaryDirectory() as home:
            runner = GamePythonRunner(FakePort(), Path(home), gate=gate)
            self.addCleanup(runner.close)
            started = runner.start(
                code=("game.observe.units()\n"
                      "print('after-read')\n"
                      "import time; time.sleep(0.4)"),
                file=None)
            self.assertEqual(started["status"], "running")
            self.assertEqual(started["workspace"], str(Path(home)))
            self.assertEqual(started["kind"], "model")
            self._wait_for_text(runner, started["run_id"], "after-read")
            self.assertIsNone(gate.snapshot()["owner"])
            chunks, final = self._drain(runner, started["run_id"])
            self.assertEqual(final["status"], "ok")
            self.assertIn("after-read", "".join(c["text"] for c in chunks))

    def test_streams_output_in_order_and_read_is_idempotent(self):
        with tempfile.TemporaryDirectory() as home:
            runner = GamePythonRunner(FakePort(), Path(home))
            self.addCleanup(runner.close)
            started = runner.start(
                code=("import sys\n"
                      "print('one')\n"
                      "sys.stderr.write('err\\n')\n"
                      "print('two')\n"),
                file=None)
            run_id = started["run_id"]
            chunks, final = self._drain(runner, run_id)
            seqs = [chunk["seq"] for chunk in chunks]
            self.assertEqual(seqs, list(range(1, len(chunks) + 1)))
            self.assertEqual(final["status"], "ok")
            self.assertTrue(final["eof"])
            stdout = "".join(c["text"] for c in chunks if c["stream"] == "stdout")
            stderr = "".join(c["text"] for c in chunks if c["stream"] == "stderr")
            self.assertEqual(stdout, "one\ntwo\n")
            self.assertEqual(stderr, "err\n")
            # Reading from zero again returns the same retained chunks and is
            # idempotent; nothing was consumed.
            again = runner.read(run_id, 0)
            self.assertEqual([c["seq"] for c in again["chunks"]], seqs)
            self.assertFalse(again["lost"])
            tail = runner.read(run_id, final["next_cursor"])
            self.assertEqual(tail["chunks"], [])
            self.assertTrue(tail["eof"])
            self.assertEqual(tail["next_cursor"], final["next_cursor"])

    def test_read_respects_max_bytes_and_cursor_tail(self):
        with tempfile.TemporaryDirectory() as home:
            runner = GamePythonRunner(FakePort(), Path(home))
            self.addCleanup(runner.close)
            code = "\n".join(f"print('{i:02d}' + 'x' * 20)" for i in range(6))
            started = runner.start(code=code, file=None)
            _, final = self._drain(runner, started["run_id"])
            run_id = started["run_id"]
            first = runner.read(run_id, 0, max_bytes=30)
            self.assertTrue(first["chunks"])
            self.assertLessEqual(sum(len(c["text"]) for c in first["chunks"]), 30)
            self.assertGreater(first["next_cursor"], 1)
            second = runner.read(run_id, first["next_cursor"], max_bytes=30)
            self.assertTrue(second["chunks"])
            self.assertGreaterEqual(second["chunks"][0]["seq"], first["next_cursor"])
            beyond = runner.read(run_id, 100000)
            self.assertEqual(beyond["chunks"], [])
            self.assertEqual(beyond["next_cursor"], final["next_cursor"])

    def test_lost_marks_evicted_chunks(self):
        with tempfile.TemporaryDirectory() as home:
            runner = GamePythonRunner(FakePort(), Path(home),
                                      max_output_chars=256)
            self.addCleanup(runner.close)
            started = runner.start(
                code="\n".join(f"print('{i:02d}' + 'y' * 12)" for i in range(80)),
                file=None)
            run_id = started["run_id"]
            # Wait for the run to finish without reading its output.
            deadline = time.monotonic() + 5
            final = None
            while time.monotonic() < deadline:
                final = runner.read(run_id, 0, max_bytes=262144)
                if final["eof"]:
                    break
                time.sleep(0.02)
            self.assertTrue(final["eof"])
            self.assertTrue(final["lost"])
            self.assertGreater(final["chunks"][0]["seq"], 1)
            self.assertEqual(final["next_cursor"], final["chunks"][-1]["seq"] + 1)
            later = runner.read(run_id, final["next_cursor"])
            self.assertFalse(later["lost"])
            self.assertEqual(later["next_cursor"], final["next_cursor"])

    def test_terminal_records_expire_and_are_bounded(self):
        with tempfile.TemporaryDirectory() as home:
            runner = GamePythonRunner(FakePort(), Path(home),
                                      terminal_ttl_s=0.15, max_terminal_runs=1)
            self.addCleanup(runner.close)
            started = runner.start(code="print('first')", file=None,
                                   request_id="first")
            run_id = started["run_id"]
            self._drain(runner, run_id)
            self.assertEqual(runner.read(run_id, 0)["status"], "ok")
            self.assertEqual(runner.current(request_id="first")["status"], "ok")
            # A second terminal run evicts the first retained record.
            second = runner.start(code="print('second')", file=None,
                                  request_id="second")
            self._drain(runner, second["run_id"])
            with self.assertRaises(RunUnknownError):
                runner.read(run_id, 0)
            self.assertIsNone(runner.current(request_id="first")["run_id"])
            # The latest record expires after the terminal TTL.
            time.sleep(0.25)
            self.assertEqual(runner.current(request_id="second")["status"],
                             "missing")
            self.assertEqual(runner.current(), {"runs": []})

    def test_request_id_is_idempotent_and_runs_overlap(self):
        with tempfile.TemporaryDirectory() as home:
            runner = GamePythonRunner(FakePort(), Path(home))
            self.addCleanup(runner.close)
            started = runner.start(
                code="import time; time.sleep(10)", file=None,
                request_id="req-1")
            run_id = started["run_id"]
            duplicate = runner.start(code="print('never')", file=None,
                                     request_id="req-1")
            self.assertEqual(duplicate["run_id"], run_id)
            self.assertEqual(duplicate["status"], "running")
            other = runner.start(code="import time; time.sleep(10)", file=None)
            current = runner.current()
            self.assertEqual({item["run_id"] for item in current["runs"]},
                             {run_id, other["run_id"]})
            found = runner.current(request_id="req-1")
            self.assertEqual(found["run_id"], run_id)
            self.assertEqual(found["status"], "running")
            cancelled = runner.cancel(run_id, "test")
            self.assertEqual(cancelled["outcome"], "cancellation-requested")
            self._drain(runner, run_id)
            again = runner.cancel(run_id, "test")
            self.assertEqual(again["outcome"], "already-finished")
            self.assertEqual(again["status"], "cancelled")
            next_run = runner.start(code="print('next')", file=None)
            chunks, final = self._drain(runner, next_run["run_id"])
            self.assertEqual(final["status"], "ok")
            self.assertIn("next", "".join(c["text"] for c in chunks))
            self.assertEqual(runner.current(request_id="req-1")["status"],
                             "cancelled")
            runner.cancel_all("test done")
            self._drain(runner, other["run_id"])
            self._drain(runner, next_run["run_id"])

    def test_model_run_limit_rejects_without_queueing(self):
        with tempfile.TemporaryDirectory() as home:
            runner = GamePythonRunner(FakePort(), Path(home))
            self.addCleanup(runner.close)
            runs = []
            try:
                runs = [runner.start(code="import time; time.sleep(5)",
                                     file=None) for _ in range(4)]
                with self.assertRaises(RunLimitError) as caught:
                    runner.start(code="print('no')", file=None)
                self.assertEqual(caught.exception.kind, "model")
                self.assertEqual(caught.exception.limit, 4)
                self.assertEqual(set(caught.exception.active),
                                 {run["run_id"] for run in runs})
            finally:
                runner.cancel_all("test done")
                for run in runs:
                    self._drain(runner, run["run_id"])

    def test_callback_runs_use_their_own_slots(self):
        with tempfile.TemporaryDirectory() as home:
            workspace = Path(home)
            (workspace / "echo.py").write_text(
                "import time; time.sleep(5)\nprint(callback, event['event'])\n")
            runner = GamePythonRunner(FakePort(), workspace)
            self.addCleanup(runner.close)
            runs = []
            try:
                runs = [runner.start(code="import time; time.sleep(5)",
                                     file=None) for _ in range(4)]
                callbacks = [
                    runner.start(code=None, file="echo.py", kind="callback",
                                 callback="c1",
                                 event={"event": "unit_ready", "frame": 1,
                                        "data": {}, "interrupt": False})
                    for _ in range(2)]
                with self.assertRaises(RunLimitError) as caught:
                    runner.start(code=None, file="echo.py", kind="callback",
                                 callback="c3",
                                 event={"event": "unit_ready", "frame": 2,
                                        "data": {}, "interrupt": False})
                self.assertEqual(caught.exception.kind, "callback")
                for run in callbacks:
                    chunks, final = self._drain(runner, run["run_id"])
                    self.assertEqual(final["status"], "ok", final)
                    self.assertIn("c1 unit_ready",
                                  "".join(chunk["text"] for chunk in chunks))
            finally:
                runner.cancel_all("test done")
                for run in runs:
                    self._drain(runner, run["run_id"])

    def test_cancel_kills_the_worker_process_group(self):
        with tempfile.TemporaryDirectory() as home:
            runner = GamePythonRunner(FakePort(), Path(home))
            self.addCleanup(runner.close)
            started = runner.start(code="import time; time.sleep(30)", file=None)
            run_id = started["run_id"]
            pid = runner._lookup(run_id).worker.proc.pid
            result = runner.cancel(run_id, "stop now")
            self.assertEqual(result["outcome"], "cancellation-requested")
            _, final = self._drain(runner, run_id)
            self.assertEqual(final["status"], "cancelled")
            self.assertEqual(final["exception"]["type"], "Cancelled")
            self.assertIn("stop now", final["exception"]["message"])
            with self.assertRaises(ProcessLookupError):
                os.kill(pid, 0)
            # The worker died, so the namespace is gone on the next run.
            next_run = runner.start(code="print('x' in globals())", file=None)
            chunks, final_next = self._drain(runner, next_run["run_id"])
            self.assertEqual(final_next["status"], "ok")
            self.assertEqual("".join(c["text"] for c in chunks), "False\n")

    def test_max_runtime_hard_cap_kills_the_worker(self):
        with tempfile.TemporaryDirectory() as home:
            runner = GamePythonRunner(FakePort(), Path(home),
                                      max_runtime_s=0.3, rpc_grace_s=0.2)
            self.addCleanup(runner.close)
            started = runner.start(code="import time; time.sleep(10)", file=None)
            pid = runner._lookup(started["run_id"]).worker.proc.pid
            _, final = self._drain(runner, started["run_id"], timeout=4)
            self.assertEqual(final["status"], "timeout")
            self.assertEqual(final["exception"]["type"], "Timeout")
            with self.assertRaises(ProcessLookupError):
                os.kill(pid, 0)
            next_run = runner.start(code="print('alive')", file=None)
            chunks, final_next = self._drain(runner, next_run["run_id"])
            self.assertEqual(final_next["status"], "ok")
            self.assertIn("alive", "".join(c["text"] for c in chunks))

    def test_worker_crash_reports_worker_exited_with_stderr(self):
        with tempfile.TemporaryDirectory() as home:
            runner = GamePythonRunner(FakePort(), Path(home))
            self.addCleanup(runner.close)
            started = runner.start(
                code="import os; os.write(2, b'boom-stderr'); os._exit(9)",
                file=None)
            _, final = self._drain(runner, started["run_id"])
            self.assertEqual(final["status"], "error")
            self.assertEqual(final["exception"]["type"], "WorkerExited")
            self.assertIn("boom-stderr", final["exception"]["message"])
            self.assertIn("9", final["exception"]["message"])

    def test_non_json_worker_line_is_a_protocol_error(self):
        with tempfile.TemporaryDirectory() as home:
            runner = GamePythonRunner(FakePort(), Path(home))
            self.addCleanup(runner.close)
            started = runner.start(
                code="import sys; sys.__stdout__.write('not json\\n')",
                file=None)
            _, final = self._drain(runner, started["run_id"], timeout=4)
            self.assertEqual(final["status"], "error")
            self.assertEqual(final["exception"]["type"], "ProtocolError")
            # A protocol failure killed the worker; the next run restarts it.
            next_run = runner.start(code="print('fresh')", file=None)
            chunks, final_next = self._drain(runner, next_run["run_id"])
            self.assertEqual(final_next["status"], "ok")
            self.assertIn("fresh", "".join(c["text"] for c in chunks))

    def test_back_to_back_rpc_calls_are_not_rejected_as_concurrent(self):
        with tempfile.TemporaryDirectory() as home:
            runner = GamePythonRunner(FakePort(), Path(home))
            self.addCleanup(runner.close)
            original_send = runner._send_frame

            def slow_send(worker, frame):
                sent = original_send(worker, frame)
                # Let the worker consume the reply and issue its next RPC while
                # the old cleanup would still have marked this one active.
                if isinstance(frame, dict) and "ok" in frame:
                    time.sleep(0.02)
                return sent

            runner._send_frame = slow_send
            try:
                result = runner.run(
                    code=("for _ in range(20):\n"
                          "    game.observe.game_info()\n"
                          "print('done')\n"),
                    file=None, timeout_s=10)
            finally:
                runner._send_frame = original_send
            self.assertEqual(result["status"], "ok", result)
            self.assertIn("done", result["stdout"])

    def test_parallel_runs_do_not_overlap_seat_state_calls(self):
        class SerializedPort(FakePort):
            def __init__(self):
                self._state_lock = threading.RLock()
                self._probe = threading.Lock()
                self.active = 0
                self.overlap = False

            def get_game_info(self):
                with self._probe:
                    self.active += 1
                    if self.active > 1:
                        self.overlap = True
                time.sleep(0.05)
                with self._probe:
                    self.active -= 1
                return {"stage": 2}

        port = SerializedPort()
        with tempfile.TemporaryDirectory() as home:
            runner = GamePythonRunner(port, Path(home))
            self.addCleanup(runner.close)
            first = runner.start(code="game.observe.game_info()", file=None)
            second = runner.start(code="game.observe.game_info()", file=None)
            _, final_first = self._drain(runner, first["run_id"])
            _, final_second = self._drain(runner, second["run_id"])
            self.assertEqual(final_first["status"], "ok")
            self.assertEqual(final_second["status"], "ok")
            self.assertFalse(port.overlap)

    def test_clock_wait_does_not_hold_the_seat_state_lock(self):
        class WaitingPort(FakePort):
            def __init__(self):
                self._state_lock = threading.RLock()
                self.wait_started = threading.Event()
                self.release = threading.Event()

            def wait_frames(self, count, timeout=None):
                self.wait_started.set()
                self.release.wait(5)
                return count

        port = WaitingPort()
        with tempfile.TemporaryDirectory() as home:
            runner = GamePythonRunner(port, Path(home))
            self.addCleanup(runner.close)
            self.addCleanup(port.release.set)
            waiting = runner.start(
                code="game.clock.wait_frames(1, timeout=5)", file=None)
            self.assertTrue(port.wait_started.wait(2))
            reading = runner.start(code="game.observe.game_info()", file=None)
            _, final_read = self._drain(runner, reading["run_id"], timeout=3)
            self.assertEqual(final_read["status"], "ok")
            port.release.set()
            _, final_wait = self._drain(runner, waiting["run_id"])
            self.assertEqual(final_wait["status"], "ok")

    def test_cancelling_a_blocked_read_does_not_poison_the_seat(self):
        from ra2yr_agent.seat_lease import SeatWriteGate

        class BlockingReadPort(FakePort):
            def __init__(self):
                self.started = threading.Event()
                self.release = threading.Event()

            def get_game_info(self):
                self.started.set()
                self.release.wait(5)
                return {"stage": 2}

        gate = SeatWriteGate()
        port = BlockingReadPort()
        with tempfile.TemporaryDirectory() as home:
            runner = GamePythonRunner(port, Path(home), gate=gate,
                                      rpc_grace_s=0.2)
            self.addCleanup(runner.close)
            self.addCleanup(port.release.set)
            started = runner.start(code="game.observe.game_info()\nprint('done')",
                                   file=None)
            self.assertTrue(port.started.wait(2))
            runner.cancel(started["run_id"], "stop")
            _, final = self._drain(runner, started["run_id"], timeout=4)
            self.assertEqual(final["status"], "cancelled")
            snapshot = gate.snapshot()
            self.assertFalse(snapshot["closed"])
            self.assertIsNone(snapshot["owner"])
            next_run = runner.start(code="print('ok')", file=None)
            _, final_next = self._drain(runner, next_run["run_id"])
            self.assertEqual(final_next["status"], "ok")

    def test_rpc_timeout_poisons_an_in_flight_write_after_grace(self):
        from ra2yr_agent.seat_lease import SeatWriteGate

        class BlockPort(FakePort):
            def __init__(self):
                self.release = threading.Event()
                self.started = threading.Event()

            def ui_sidebar_cameo(self, *, tab, item_type, item_index,
                                 right_click=False, shift=False):
                self.started.set()
                self.release.wait(5)
                return {"submitted": True}

        gate = SeatWriteGate()
        port = BlockPort()
        with tempfile.TemporaryDirectory() as home:
            runner = GamePythonRunner(port, Path(home), gate=gate,
                                      rpc_timeout_s=0.2, rpc_grace_s=0.2)
            self.addCleanup(runner.close)
            self.addCleanup(port.release.set)
            started = runner.start(
                code="game.ui.sidebar_cameo('vehicles', 1, 2)\nprint('after')",
                file=None)
            self.assertTrue(port.started.wait(2))
            _, final = self._drain(runner, started["run_id"], timeout=4)
            self.assertEqual(final["status"], "error")
            self.assertEqual(final["exception"]["type"], "RpcTimeout")
            self.assertIn("seat write lease poisoned",
                          final["exception"]["message"])
            snapshot = gate.snapshot()
            self.assertTrue(snapshot["closed"])
            self.assertEqual(snapshot["reason"], "in-flight write")
            self.assertEqual(snapshot["owner"], f"run:{started['run_id']}")
            read = runner.start(code="game.observe.game_info()", file=None)
            _, final_read = self._drain(runner, read["run_id"])
            self.assertEqual(final_read["status"], "ok")
            write = runner.start(
                code="print(game.commands.move([1], (10, 20)))", file=None)
            chunks, final_write = self._drain(runner, write["run_id"])
            self.assertEqual(final_write["status"], "ok")
            self.assertIn("seat_closed",
                          "".join(chunk["text"] for chunk in chunks))

    def test_cancelling_an_in_flight_write_waits_for_it(self):
        from ra2yr_agent.seat_lease import SeatWriteGate

        class BlockingWritePort(FakePort):
            def __init__(self):
                self.started = threading.Event()
                self.release = threading.Event()

            def ui_sidebar_cameo(self, *, tab, item_type, item_index,
                                 right_click=False, shift=False):
                self.started.set()
                self.release.wait(5)
                return {"submitted": True}

        gate = SeatWriteGate()
        port = BlockingWritePort()
        with tempfile.TemporaryDirectory() as home:
            runner = GamePythonRunner(port, Path(home), gate=gate,
                                      rpc_timeout_s=2.0, rpc_grace_s=0.2)
            self.addCleanup(runner.close)
            self.addCleanup(port.release.set)
            started = runner.start(
                code="game.ui.sidebar_cameo('vehicles', 1, 2)", file=None)
            self.assertTrue(port.started.wait(2))
            runner.cancel(started["run_id"], "stop")
            threading.Timer(0.5, port.release.set).start()
            _, final = self._drain(runner, started["run_id"], timeout=5)
            self.assertEqual(final["status"], "cancelled")
            snapshot = gate.snapshot()
            self.assertFalse(snapshot["closed"])
            self.assertIsNone(snapshot["owner"])
            read = runner.start(code="game.observe.game_info()", file=None)
            _, final_read = self._drain(runner, read["run_id"])
            self.assertEqual(final_read["status"], "ok")

    def test_in_flight_rpc_finishing_within_grace_releases_the_gate(self):
        from ra2yr_agent.seat_lease import SeatWriteGate

        class BlockPort(FakePort):
            def __init__(self):
                self.release = threading.Event()
                self.started = threading.Event()

            def ui_sidebar_cameo(self, *, tab, item_type, item_index,
                                 right_click=False, shift=False):
                self.started.set()
                self.release.wait(5)
                return {"submitted": True}

        gate = SeatWriteGate()
        port = BlockPort()
        with tempfile.TemporaryDirectory() as home:
            runner = GamePythonRunner(port, Path(home), gate=gate,
                                      rpc_timeout_s=0.2, rpc_grace_s=1.0)
            self.addCleanup(runner.close)
            self.addCleanup(port.release.set)
            started = runner.start(
                code="game.ui.sidebar_cameo('vehicles', 1, 2)",
                file=None)
            self.assertTrue(port.started.wait(2))
            threading.Timer(0.3, port.release.set).start()
            _, final = self._drain(runner, started["run_id"], timeout=4)
            self.assertEqual(final["status"], "error")
            self.assertEqual(final["exception"]["type"], "RpcTimeout")
            self.assertEqual(final["exception"]["method"], "ui.sidebar_cameo")
            self.assertTrue(final["exception"]["may_have_submitted"])
            self.assertEqual(final["exception"]["phase"], "sent_unknown")
            snapshot = gate.snapshot()
            self.assertFalse(snapshot["closed"])
            self.assertIsNone(snapshot["owner"])
            next_run = runner.start(code="print('ok')", file=None)
            _, final_next = self._drain(runner, next_run["run_id"])
            self.assertEqual(final_next["status"], "ok")

    def test_exclusive_flags_control_how_long_the_lease_is_held(self):
        from ra2yr_agent.seat_lease import SeatWriteGate

        class WritePort(FakePort):
            def ui_sidebar_cameo(self, *, tab, item_type, item_index,
                                 right_click=False, shift=False):
                return {"submitted": True}

        def script():
            return ("game.ui.sidebar_cameo('vehicles', 1, 2)\n"
                    "print('after-write')\n"
                    "import os, time\n"
                    "while not os.path.exists('go'):\n"
                    "    time.sleep(0.01)\n")

        with tempfile.TemporaryDirectory() as home:
            gate = SeatWriteGate()
            runner = GamePythonRunner(WritePort(), Path(home), gate=gate)
            self.addCleanup(runner.close)
            started = runner.start(code=script(), file=None, exclusive=True)
            self._wait_for_text(runner, started["run_id"], "after-write")
            self.assertEqual(gate.snapshot()["owner"],
                             f"run:{started['run_id']}")
            (Path(home) / "go").write_text("go")
            self._drain(runner, started["run_id"])
            self.assertIsNone(gate.snapshot()["owner"])

            (Path(home) / "go").unlink()
            started = runner.start(code=script(), file=None, exclusive=False)
            self._wait_for_text(runner, started["run_id"], "after-write")
            self.assertIsNone(gate.snapshot()["owner"])
            (Path(home) / "go").write_text("go")
            self._drain(runner, started["run_id"])
            self.assertIsNone(gate.snapshot()["owner"])

    def test_sync_wrapper_keeps_its_fields_and_maps_cancelled_to_timeout(self):
        with tempfile.TemporaryDirectory() as home:
            runner = GamePythonRunner(FakePort(), Path(home))
            self.addCleanup(runner.close)
            result = runner.run(code="print('ok')", file=None, timeout_s=5)
            self.assertEqual(set(result), {
                "status", "stdout", "stderr", "exception",
                "last_call_may_have_submitted", "workspace"})
            self.assertEqual(result["status"], "ok")
            self.assertEqual(result["stdout"], "ok\n")
            self.assertFalse(result["last_call_may_have_submitted"])
            self.assertEqual(result["workspace"], str(Path(home)))
            error = runner.run(code="raise ValueError('bad')", file=None,
                               timeout_s=5)
            self.assertEqual(error["status"], "error")
            self.assertFalse(error["last_call_may_have_submitted"])
            timeout = runner.run(code="import time; time.sleep(5)", file=None,
                                 timeout_s=1)
            self.assertEqual(timeout["status"], "timeout")
            self.assertTrue(timeout["last_call_may_have_submitted"])
            self.assertEqual(timeout["exception"]["type"], "Timeout")


if __name__ == "__main__":
    unittest.main()
