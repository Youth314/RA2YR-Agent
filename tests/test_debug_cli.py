"""Offline CLI checks: no EnginePort transport or game is constructed."""
from contextlib import contextmanager
import io
import json
import os
from pathlib import Path
import signal
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from ra2yr_agent import debug_cli as cli
from ra2yr_agent.engine_port.api import EnginePort


class FakePort:
    def __init__(self):
        self.calls = []
        self.closed = 0
        self.failure = None
        self.units = [{"id": 71, "type_name": "E1", "position": {"x": 1, "y": 2}}]
        self.buildings = [{"id": 82, "type_name": "GAPOWR"}]
        self.value = {"frame": 5}

    def close(self):
        self.closed += 1

    def get_game_info(self):
        self.calls.append(("get_game_info", {}))
        if self.failure:
            raise self.failure
        return self.value

    def query_units(self, **args):
        self.calls.append(("query_units", args))
        return {"units": self.units, "returned": len(self.units), "frame": 5}

    def query_buildings(self, **args):
        self.calls.append(("query_buildings", args))
        return {"buildings": self.buildings, "returned": len(self.buildings), "frame": 5}

    def order_units(self, **args):
        return self.write("order_units", args)

    def order_units_to_target(self, **args):
        return self.write("order_units_to_target", args)

    def set_primary_factory(self, **args):
        return self.write("set_primary_factory", args)

    def sell_buildings(self, **args):
        return self.write("sell_buildings", args)

    def query_groups(self):
        self.calls.append(("query_groups", {}))
        return {"groups": [{"group": "alpha", "count": 1, "active_count": 1,
                            "members": [{"id": 71, "state": "active"}]}]}

    def set_group(self, **args):
        return self.write("set_group", args)

    def clear_group(self, **args):
        return self.write("clear_group", args)

    def launch_superweapon(self, **args):
        return self.write("launch_superweapon", args)

    def launch_chronosphere(self, **args):
        return self.write("launch_chronosphere", args)

    def write(self, method, args):
        self.calls.append((method, args))
        if self.failure:
            raise self.failure
        return {"submitted": True}


class DebugCliTests(unittest.TestCase):
    def setUp(self):
        self.port = FakePort()
        self.output = io.StringIO()
        self.factory_calls = []
        self.now = 0.0
        self.sleeps = []
        self.records = []
        item = patch.object(cli, "record", side_effect=lambda *a, **kw: self.records.append((a, kw)))
        item.start()
        self.addCleanup(item.stop)
        # The signal primitive is tested separately; all command fixtures remain portable.
        @contextmanager
        def no_timer(seconds):
            yield
        for item in (patch.object(cli, "deadline", no_timer),
                     patch.object(cli, "deadline_supported", return_value=True)):
            item.start()
            self.addCleanup(item.stop)

    def factory(self, **args):
        self.factory_calls.append(args)
        return self.port

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds

    def run_cli(self, *args, prefix=None):
        code = cli.main([*(prefix if prefix is not None else ["--port", "14521"]), *args],
                        port_factory=self.factory, output=self.output,
                        clock=lambda: self.now, sleep=self.sleep)
        return code, [json.loads(line) for line in self.output.getvalue().splitlines()]

    def test_confirm_required_before_constructing_port(self):
        code, rows = self.run_cli("call", "order_units")
        self.assertEqual(code, 2)
        self.assertIn("--confirm", rows[0]["message"])
        self.assertFalse(rows[0]["completion_unknown"])
        self.assertEqual(self.factory_calls, [])

    def test_raw_ids_and_group_cannot_cross_cli_process(self):
        for args in ({"unit_ids": [1]}, {"group": "old"}, {"target_id": 1}):
            with self.subTest(args=args):
                self.output = io.StringIO()
                code, _ = self.run_cli("call", "order_units", "--confirm", "--args", json.dumps(args))
                self.assertEqual(code, 2)
        self.assertEqual(self.factory_calls, [])

    def test_selects_unit_and_submits_once_in_same_port(self):
        spec = {"unit_ids": {"kind": "units", "query": {"type_name": "E1"}}}
        code, rows = self.run_cli("call", "order_units", "--confirm", "--args", '{"action":"stop"}',
                                  "--select", json.dumps(spec))
        self.assertEqual(code, 0)
        self.assertTrue(rows[0]["result"]["submitted"])
        self.assertEqual(self.port.calls[0], ("query_units", {"type_name": "E1", "owner": "self", "visible": True, "fields": ["*"]}))
        self.assertEqual(self.port.calls[1], ("order_units", {"action": "stop", "unit_ids": [71]}))
        self.assertEqual(self.port.closed, 1)

    def test_building_single_and_batch_ids_use_real_envelopes(self):
        for method, key, expected in (("set_primary_factory", "building_id", 82),
                                      ("sell_buildings", "building_ids", [82])):
            with self.subTest(method=method):
                self.output = io.StringIO()
                self.port.calls.clear()
                spec = {key: {"kind": "buildings", "query": {"type_name": "GAPOWR"}}}
                code, _ = self.run_cli("call", method, "--confirm", "--select", json.dumps(spec))
                self.assertEqual(code, 0)
                self.assertEqual(self.port.calls[-1], (method, {key: expected}))

    def test_enemy_target_selection_is_visible_and_not_forced_self(self):
        spec = {"unit_ids": {"kind": "units"},
                "target_id": {"kind": "buildings", "query": {"owner": 3}}}
        code, _ = self.run_cli("call", "order_units_to_target", "--confirm", "--args", '{"action":"attack"}',
                               "--select", json.dumps(spec))
        self.assertEqual(code, 0)
        self.assertEqual(self.port.calls[-1][1]["target_id"], 82)
        self.assertEqual(self.port.calls[1][1]["owner"], 3)

    def test_group_and_superweapon_commands_use_the_same_guards(self):
        spec = {"unit_ids": {"kind": "units", "query": {"type_name": "E1"}}}
        code, _ = self.run_cli("call", "set_group", "--confirm", "--args", '{"name":"alpha"}',
                               "--select", json.dumps(spec))
        self.assertEqual(code, 0)
        self.assertEqual(self.port.calls[-1], ("set_group", {"name": "alpha", "unit_ids": [71]}))

        for method, args, expected in (
            ("clear_group", {"name": "alpha"}, {"name": "alpha"}),
            ("launch_superweapon", {"superweapon": 0, "x": 10, "y": 12},
             {"superweapon": 0, "x": 10, "y": 12}),
            ("launch_chronosphere", {"source_x": 1, "source_y": 2, "target_x": 3, "target_y": 4},
             {"source_x": 1, "source_y": 2, "target_x": 3, "target_y": 4}),
        ):
            with self.subTest(method=method):
                code, _ = self.run_cli("call", method, "--confirm", "--args", json.dumps(args))
                self.assertEqual(code, 0)
                self.assertEqual(self.port.calls[-1], (method, expected))

        self.output = io.StringIO()
        code, rows = self.run_cli("query", "query_groups")
        self.assertEqual(code, 0)
        self.assertEqual(rows[0]["result"]["groups"][0]["group"], "alpha")

    def test_empty_or_ambiguous_selection_never_submits(self):
        for rows in ([], self.port.units * 2):
            with self.subTest(rows=rows):
                self.port.units = rows
                self.port.calls.clear()
                self.output = io.StringIO()
                code, result = self.run_cli("call", "order_units", "--confirm", "--args", '{"action":"stop"}',
                                            "--select", '{"unit_ids":{"kind":"units"}}')
                self.assertEqual(code, 2)
                self.assertFalse(result[0]["completion_unknown"])
                self.assertEqual(len(self.port.calls), 1)
        self.assertEqual(self.port.closed, 2)

    def test_match_position_disambiguates_without_reusing_an_id(self):
        self.port.units.append({"id": 72, "position": {"x": 4, "y": 5}})
        spec = {"unit_ids": {"kind": "units", "match": {"position": {"x": 4, "y": 5}}}}
        code, _ = self.run_cli("call", "order_units", "--confirm", "--args", '{"action":"stop"}',
                               "--select", json.dumps(spec))
        self.assertEqual(code, 0)
        self.assertEqual(self.port.calls[-1][1]["unit_ids"], [72])

    def test_selection_rejects_old_ids_hidden_and_foreign_initiators(self):
        for value in ({"query": {"id": 71}}, {"match": {"id": 71}},
                      {"query": {"visible": False}}, {"query": {"owner": 2}}):
            with self.subTest(value=value):
                self.output = io.StringIO()
                spec = {"unit_ids": {"kind": "units", **value}}
                code, _ = self.run_cli("call", "order_units", "--confirm", "--select", json.dumps(spec))
                self.assertEqual(code, 2)
        self.assertEqual(self.factory_calls, [])

    def test_write_disconnect_is_unknown_and_never_retried(self):
        self.port.failure = ConnectionError("lost receipt")
        code, rows = self.run_cli("call", "order_units", "--confirm", "--args", '{"action":"stop"}',
                                  "--select", '{"unit_ids":{"kind":"units"}}')
        self.assertEqual(code, 2)
        self.assertTrue(rows[0]["completion_unknown"])
        self.assertFalse(rows[0]["retry"])
        self.assertEqual([name for name, _ in self.port.calls], ["query_units", "order_units"])
        self.assertEqual(self.port.closed, 1)

    def test_watch_count_duration_and_interval_are_bounded(self):
        code, rows = self.run_cli("watch", "get_game_info", "--duration", "0.25", "--interval", "0.1", "--count", "100")
        self.assertEqual(code, 0)
        self.assertEqual(len(rows), 3)
        self.assertAlmostEqual(self.now, 0.25)
        self.assertEqual(self.port.closed, 1)

    def test_watch_deadline_includes_bootstrap_and_remaining_time(self):
        timers = []

        @contextmanager
        def capture_timer(seconds):
            timers.append(seconds)
            yield

        def bootstrap(**args):
            self.now += 0.2
            return self.port

        with patch.object(cli, "deadline", capture_timer):
            code = cli.main(["--port", "14521", "watch", "get_game_info", "--duration", "0.25"],
                            port_factory=bootstrap, output=self.output,
                            clock=lambda: self.now, sleep=self.sleep)
        self.assertEqual(code, 0)
        self.assertAlmostEqual(timers[0], 0.25)
        self.assertAlmostEqual(timers[1], 0.05)
        self.assertEqual(len(self.port.calls), 1)
        self.assertEqual(self.port.closed, 1)

    def test_write_timeout_or_interrupt_is_unknown_and_closed_without_replay(self):
        for failure in (TimeoutError("expired"), KeyboardInterrupt()):
            with self.subTest(failure=type(failure).__name__):
                self.port.failure = failure
                self.port.calls.clear()
                self.output = io.StringIO()
                code, rows = self.run_cli("call", "order_units", "--confirm", "--args", '{"action":"stop"}',
                                          "--select", '{"unit_ids":{"kind":"units"}}')
                self.assertEqual(code, 2)
                self.assertTrue(rows[0]["completion_unknown"])
                self.assertEqual(len(self.port.calls), 2)
        self.assertEqual(self.port.closed, 2)

    def test_watch_read_failure_stops_without_replay(self):
        self.port.failure = ConnectionError("offline")
        code, rows = self.run_cli("watch", "get_game_info")
        self.assertEqual(code, 2)
        self.assertFalse(rows[0]["completion_unknown"])
        self.assertEqual(len(self.port.calls), 1)
        self.assertEqual(self.sleeps, [])
        self.assertEqual(self.port.closed, 1)

    def test_watch_bounds_and_nan_fail_before_port(self):
        for option, value in (("--count", "0"), ("--count", "10001"), ("--duration", "nan"),
                              ("--interval", "0"), ("--duration", "3601")):
            with self.subTest(option=option, value=value):
                self.output = io.StringIO()
                code, _ = self.run_cli("watch", "get_game_info", option, value)
                self.assertEqual(code, 2)
        self.assertEqual(self.factory_calls, [])

    def test_output_byte_budget_never_truncates_json(self):
        self.port.value = {"large": "汉" * 10000}
        code, rows = self.run_cli("query", "get_game_info", prefix=["--port", "14521", "--max-bytes", "1024"])
        self.assertEqual(code, 2)
        self.assertEqual(rows[0]["error"], "OutputLimit")
        self.assertLessEqual(len(self.output.getvalue().encode("utf-8")), 1024)
        self.assertEqual(self.port.closed, 1)

    def test_watch_output_budget_is_cumulative(self):
        self.port.value = {"text": "x" * 150}
        code, rows = self.run_cli("watch", "get_game_info", "--count", "10", prefix=["--port", "14521", "--max-bytes", "1024"])
        self.assertEqual(code, 2)
        self.assertTrue(rows[0]["ok"])
        self.assertFalse(rows[-1]["ok"])
        self.assertLessEqual(len(self.output.getvalue().encode("utf-8")), 1024)

    def test_port_is_explicit_and_config_selects_zero_based_seat(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "config.json"
            config.write_text(json.dumps({"instances": [{"target_dir": "/game/one", "port": 15551},
                                                        {"target_dir": "/game/two", "port": 15552}]}))
            code, _ = self.run_cli("query", "get_game_info", prefix=["--config", str(config), "--seat", "1"])
        self.assertEqual(code, 0)
        self.assertEqual(self.factory_calls[0]["port"], 15552)
        self.output = io.StringIO()
        code, _ = self.run_cli("query", "get_game_info", prefix=[])
        self.assertEqual(code, 2)
        self.assertEqual(len(self.factory_calls), 1)

    def test_query_has_no_default_home_write_and_closes(self):
        with patch.dict(os.environ, {}, clear=True):
            code, rows = self.run_cli("query", "get_game_info")
        self.assertEqual(code, 0)
        self.assertTrue(rows[0]["trace_id"])
        self.assertEqual(self.port.closed, 1)

    def test_dispatch_whitelist_matches_public_engine_port(self):
        for name in (*cli.READS, *cli.WRITES):
            self.assertTrue(callable(EnginePort.__dict__[name]))

    def test_unsupported_platform_refuses_before_port(self):
        with patch.object(cli, "deadline_supported", return_value=False):
            code, rows = self.run_cli("query", "get_game_info")
        self.assertEqual(code, 2)
        self.assertIn("Unix", rows[0]["message"])
        self.assertEqual(self.factory_calls, [])


class DeadlineTests(unittest.TestCase):
    @unittest.skipUnless(cli.deadline_supported(), "Unix main-thread timer required")
    def test_signal_deadline_interrupts_and_restores_handler(self):
        old = signal.getsignal(signal.SIGALRM)
        with self.assertRaises(TimeoutError):
            with cli.deadline(0.01):
                signal.pause()
        self.assertEqual(signal.getsignal(signal.SIGALRM), old)
        self.assertEqual(signal.getitimer(signal.ITIMER_REAL)[0], 0)

    @unittest.skipUnless(cli.deadline_supported(), "Unix main-thread timer required")
    def test_existing_alarm_is_not_replaced(self):
        signal.setitimer(signal.ITIMER_REAL, 60)
        try:
            with self.assertRaisesRegex(ValueError, "existing process alarm"):
                with cli.deadline(0.01):
                    self.fail("must not enter")
            self.assertGreater(signal.getitimer(signal.ITIMER_REAL)[0], 0)
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)


if __name__ == "__main__":
    unittest.main()
