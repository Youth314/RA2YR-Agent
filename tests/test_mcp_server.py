"""Shutdown behaviour of the stdio entry point."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from ra2yr_agent.mcp import server as server_module


class MainTest(unittest.TestCase):
    def _run_with(self, error: BaseException) -> None:
        class Failing:
            def run(self, *_args, **_kwargs):
                raise error

        with patch.object(server_module, "MCPServer", Failing):
            server_module.main()

    def test_keyboard_interrupt_is_a_clean_exit(self):
        self._run_with(KeyboardInterrupt())

    def test_broken_pipe_is_a_clean_exit(self):
        self._run_with(BrokenPipeError())


if __name__ == "__main__":
    unittest.main()


class ConfigBindingTest(unittest.TestCase):
    """One config file names the instance; its ra2yrcpp.json names the port."""

    def test_server_for_config_uses_the_recorded_service_port(self):
        import json
        import tempfile
        from pathlib import Path

        created = {}

        class Recorder:
            def __init__(self, **kwargs):
                created.update(kwargs)

        with tempfile.TemporaryDirectory() as root:
            target = Path(root) / "target"
            target.mkdir()
            (target / "ra2yrcpp.json").write_text(json.dumps({"port": 14522}))
            config = Path(root) / "config.json"
            config.write_text(json.dumps({"target_dir": str(target)}))

            with patch.object(server_module, "MCPServer", Recorder), \
                    patch("ra2yr_agent.runtime.load_config",
                          return_value={"target_dir": str(target)}), \
                    patch("ra2yr_agent.runtime.target_directory",
                          return_value=(target, {})), \
                    patch("ra2yr_agent.engine_port.EnginePort",
                          side_effect=lambda **kwargs: created.update(engine=kwargs) or object()), \
                    patch("ra2yr_agent.runtime.GameProcessManager", return_value=object()):
                server_module.server_for_config(config)

        self.assertEqual(created.get("engine"), {"port": 14522})


class RegistryBindingTest(unittest.TestCase):
    """A prepared directory that describes itself becomes a one-seat match."""

    def test_server_for_config_registers_the_instance(self):
        import json
        import tempfile
        from pathlib import Path

        registered = {}

        class FakeRegistry:
            def __init__(self):
                registered["registry"] = self
                self.created = []

            def create(self, targets):
                self.created.append(list(targets))
                return object()

        class Recorder:
            def __init__(self, **kwargs):
                registered.update(kwargs)

        with tempfile.TemporaryDirectory() as root:
            target = Path(root) / "target"
            target.mkdir()
            (target / "game-runtime-manifest.json").write_text(json.dumps({"files": []}))
            (target / "gamemd-spawn-ra2yrcpp.exe").write_bytes(b"launcher")
            (target / "instance.json").write_text(json.dumps({"schema": 1, "seat": 0, "port": 1}))
            config = Path(root) / "config.json"
            config.write_text(json.dumps({"target_dir": str(target)}))

            with patch.object(server_module, "MCPServer", Recorder), \
                    patch("ra2yr_agent.runtime.load_config",
                          return_value={"target_dir": str(target)}), \
                    patch("ra2yr_agent.mcp.matches.MatchRegistry", FakeRegistry):
                server_module.server_for_config(config)

        registry = registered["registry"]
        self.assertEqual(registry.created, [[target]])
        self.assertIs(registered["registry"], registry)

    def test_several_seats_require_a_binding(self):
        class Registry:
            @staticmethod
            def seats():
                return [object(), object()]

        from ra2yr_agent.runtime import GameProcessError
        server = server_module.MCPServer(registry=Registry())
        with self.assertRaisesRegex(GameProcessError, "seats are registered"):
            server._port()


class SeatRoutingTest(unittest.TestCase):
    """Tools run on the caller's seat, and events carry that seat's target."""

    def setUp(self):
        import json
        import tempfile
        from pathlib import Path
        from ra2yr_agent.mcp.matches import MatchRegistry

        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.root, ignore_errors=True))

        class Manager:
            def __init__(self, target):
                self.target = target

            def status(self):
                return {"state": "stopped", "game": None, "directory": str(self.target), "port": 0}

        class Engine:
            def __init__(self, seat):
                self.seat = seat
                self.calls = []
                self.sink = None

            def set_notice_sink(self, sink):
                self.sink = sink

            def subscribe_events(self, handler):
                return lambda: None

            def get_player_state(self):
                return {"seat": self.seat.index}

            def close(self):
                pass

        self.engines = []

        def engine_factory(seat):
            made = Engine(seat)
            self.engines.append(made)
            return made

        for name, index, port in (("a", 0, 14521), ("b", 1, 14522)):
            target = self.root / name
            target.mkdir()
            (target / "game-runtime-manifest.json").write_text(json.dumps({"files": []}))
            (target / "instance.json").write_text(json.dumps(
                {"schema": 1, "seat": index, "name": name, "port": port}))
        self.registry = MatchRegistry(manager_factory=Manager, engine_factory=engine_factory)
        self.match = self.registry.create([self.root / "a", self.root / "b"])
        self.server = server_module.MCPServer(registry=self.registry)

    def _call(self, name, arguments, client=None):
        params = {"name": name, "arguments": arguments}
        if client is not None:
            params["_meta"] = {"ra2yr/client": client}
        return self.server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                   "params": params})

    def test_connect_seat_binds_the_caller_and_returns_a_new_key(self):
        result = self._call("connect_seat", {"key": self.match.keys[0]}, "s1")
        value = result["result"]["structuredContent"]
        self.assertEqual(value["seat"], 0)
        self.assertEqual(value["epoch"], 1)
        self.assertNotEqual(value["key"], self.match.keys[0])

        again = self._call("connect_seat", {"key": self.match.keys[0]}, "s2")
        self.assertTrue(again["result"]["isError"])
        self.assertIn("unknown seat key", again["result"]["content"][0]["text"])

    def test_connect_seat_needs_the_caller_identity(self):
        result = self._call("connect_seat", {"key": self.match.keys[0]})
        self.assertTrue(result["result"]["isError"])
        self.assertIn("caller identity", result["result"]["content"][0]["text"])

    def test_tools_run_on_the_bound_seat_only(self):
        self._call("connect_seat", {"key": self.match.keys[0]}, "s1")
        self._call("connect_seat", {"key": self.match.keys[1]}, "s2")

        first = self._call("get_player_state", {}, "s1")
        second = self._call("get_player_state", {}, "s2")
        self.assertEqual(first["result"]["structuredContent"], {"seat": 0})
        self.assertEqual(second["result"]["structuredContent"], {"seat": 1})

        unbound = self._call("get_player_state", {}, "s3")
        self.assertTrue(unbound["result"]["isError"])
        self.assertIn("does not control a seat", unbound["result"]["content"][0]["text"])

    def test_the_first_lifecycle_caller_becomes_host(self):
        second = self.root / "c"
        second.mkdir()
        (second / "game-runtime-manifest.json").write_text("{\"files\": []}")
        (second / "instance.json").write_text('{"schema": 1, "seat": 0, "name": "c", "port": 14523}')

        created = self._call("create_match", {"targets": [str(second)], "name": "other"}, "host")
        self.assertFalse(created["result"].get("isError", False), created)
        value = created["result"]["structuredContent"]
        self.assertEqual(len(value["keys"]), 1)

        denied = self._call("start_match", {"match": value["match"]}, "intruder")
        self.assertTrue(denied["result"]["isError"])
        self.assertIn("only the host", denied["result"]["content"][0]["text"])

        listed = self._call("list_matches", {}, "intruder")
        self.assertFalse(listed["result"]["isError"])
        self.assertEqual(len(listed["result"]["structuredContent"]["matches"]), 2)

    def test_rotate_seat_returns_a_working_key(self):
        rotated = self._call("rotate_seat",
                             {"match": self.registry.match_of(self.match.seats[0]), "seat": 0},
                             "host")
        self.assertFalse(rotated["result"].get("isError", False), rotated)
        key = rotated["result"]["structuredContent"]["key"]
        claimed = self._call("connect_seat", {"key": key}, "s1")
        self.assertFalse(claimed["result"].get("isError", False), claimed)
        self.assertEqual(claimed["result"]["structuredContent"]["seat"], 0)

    def test_notices_carry_the_holder_and_stop_after_a_transfer(self):
        self._call("connect_seat", {"key": self.match.keys[0]}, "s1")
        # The connection is created on first use, not on the claim itself.
        self._call("get_player_state", {}, "s1")
        engine = self.engines[0]
        self.server._output = __import__("io").StringIO()
        engine.sink({"event": "unit_ready"})
        line = self.server._output.getvalue()
        self.assertIn('"target":"s1"', line)
        self.assertIn('"epoch":1', line)

        self.server._output = __import__("io").StringIO()
        # The key s1 holds was retired by its own claim, so a takeover goes
        # through the host rotation path.
        seat = self.registry.seat_of("s1")
        fresh = self.registry.issue_key(seat)
        self.registry.claim(fresh, "s2")
        engine.sink({"event": "unit_ready"})
        line = self.server._output.getvalue()
        self.assertIn('"target":"s2"', line)
        self.assertIn('"epoch":2', line)

    def test_a_takeover_tells_the_previous_holder(self):
        self._call("connect_seat", {"key": self.match.keys[0]}, "s1")
        self.server._output = __import__("io").StringIO()
        seat = self.registry.seat_of("s1")
        fresh = self.registry.issue_key(seat)
        self._call("connect_seat", {"key": fresh}, "s2")
        line = self.server._output.getvalue()
        self.assertIn('"notice":"seat_lost"', line)
        self.assertIn('"target":"s1"', line)
        lost = self._call("get_player_state", {}, "s1")
        self.assertTrue(lost["result"]["isError"])
