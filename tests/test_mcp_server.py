"""Shutdown behaviour of the stdio entry point."""

from __future__ import annotations

import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from ra2yr_agent.mcp import server as server_module


def _write_seat(target: Path, *, index: int, name: str, names, port: int,
                udp: int) -> None:
    """A prepared seat whose spawn.ini points at the other seats of `names`."""
    target.mkdir(exist_ok=True)
    (target / "game-runtime-manifest.json").write_text(json.dumps({"files": []}))
    (target / "instance.json").write_text(json.dumps({
        "schema": 1, "seat": index, "name": name, "port": port,
        "udp_port": udp, "seats": list(names), "player_count": len(names),
        "match_info": {"schema": 1, "source": "prepared", "local_seat": index,
                       "options": {}, "players": [], "map": {}}}))
    (target / "ra2yrcpp.json").write_text(json.dumps({"port": port}))
    (target / "spawnmap.ini").write_bytes(b"map")
    (target / "libra2yrcpp.dll").write_bytes(b"dll")
    lines = ["[Settings]", f"Name={name}", f"Port={udp}", "Scenario=spawnmap.ini",
             f"PlayerCount={len(names)}", "Seed=1", "Protocol=0",
             "Side=2", "Color=2", "Credits=10000", "GameSpeed=1",
             "TechLevel=10", "ShortGame=True", "FogOfWar=No"]
    node = 0
    for position, other in enumerate(names):
        if other == name:
            continue
        node += 1
        lines.extend([f"[Other{node}]", f"Name={other}",
                      f"Port={1234 + position}", "Ip=127.0.0.1"])
    (target / "spawn.ini").write_text("\r\n".join(lines) + "\r\n", encoding="latin-1")


class MainTest(unittest.TestCase):
    def _run_with(self, error: BaseException) -> None:
        class Failing:
            def __init__(self, *_args, **_kwargs):
                pass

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
    """Start-up always leaves a match registry behind."""

    def test_a_missing_target_still_serves_match_tools(self):
        created = {}

        class Recorder:
            def __init__(self, **kwargs):
                created.update(kwargs)

        with patch.object(server_module, "MCPServer", Recorder), \
                patch("ra2yr_agent.runtime.load_config",
                      side_effect=ValueError("no config")):
            server_module.server_for_config("/missing/config.json")

        registry = created.get("registry")
        self.assertIsNotNone(registry)
        self.assertEqual(registry.seats(), [])

    def test_no_config_keeps_an_empty_registry(self):
        created = {}

        class Recorder:
            def __init__(self, **kwargs):
                created.update(kwargs)

        with patch.object(server_module, "MCPServer", Recorder):
            server_module.server_for_config(None)

        self.assertEqual(created["registry"].seats(), [])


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

        from ra2yr_agent.mcp.errors import ToolError
        server = server_module.MCPServer(registry=Registry())
        with self.assertRaisesRegex(ToolError, "caller identity"):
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

            def start(self):
                return {"state": "running", "game": None}

            def status(self):
                return {"state": "running", "game": {"game_id": "fake", "engine_ready": True},
                        "directory": str(self.target), "port": 0}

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

            def start_events(self):
                self.started = getattr(self, "started", 0) + 1

            def close(self):
                pass

        self.engines = []

        def engine_factory(seat):
            made = Engine(seat)
            self.engines.append(made)
            return made

        for name, index, port in (("a", 0, 14521), ("b", 1, 14522)):
            _write_seat(self.root / name, index=index, name=name, names=("a", "b"),
                        port=port, udp=1234 + index)
        self.registry = MatchRegistry(manager_factory=Manager, engine_factory=engine_factory)
        self.match = self.registry.create([self.root / "a", self.root / "b"])
        self.server = server_module.MCPServer(registry=self.registry)

    def _call(self, name, arguments, client=None, workspace=None):
        params = {"name": name, "arguments": arguments}
        meta = {}
        if client is not None:
            meta["ra2yr/client"] = client
        if workspace is not None:
            meta["ra2yr/workspace"] = workspace
        if meta:
            params["_meta"] = meta
        return self.server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                   "params": params})

    def _game(self, code, client=None):
        return self._call("game_python", {"code": code}, client)

    def _state(self, client):
        return self._game("import json; print(json.dumps(game.observe.player_state()))", client)

    def test_connect_seat_binds_the_caller_without_returning_the_key(self):
        original = self.match.keys[0]
        result = self._call("connect_seat", {"key": original}, "s1")
        value = result["result"]["structuredContent"]
        self.assertEqual(value["seat_index"], 0)
        self.assertEqual(value["match_id"], self.match.id)
        self.assertNotIn("key", value)
        self.assertNotIn("epoch", value)
        # The registry keeps the replacement; the caller must ask the host.
        self.assertNotEqual(self.match.keys[0], original)

        again = self._call("connect_seat", {"key": original}, "s2")
        self.assertTrue(again["result"]["isError"])
        self.assertIn("unknown seat key", again["result"]["content"][0]["text"])

    def test_static_map_render_is_available_before_the_game_starts(self):
        import hashlib
        import tempfile
        from pathlib import Path

        preview = ("EAAMAB0AAP8A/wD/AAD///8RAAA=")
        data = (
            "[Basic]\r\nName=Preview Map\r\n"
            "[Map]\r\nSize=0,0,3,2\r\n"
            "[Preview]\r\nSize=0,0,2,2\r\n"
            "[PreviewPack]\r\n1=" + preview + "\r\n"
        ).encode("latin-1")
        sha = hashlib.sha256(data).hexdigest()
        seat_dir = self.root / "a"
        (seat_dir / "spawnmap.ini").write_bytes(data)
        instance = json.loads((seat_dir / "instance.json").read_text())
        instance["match_info"]["map"] = {"sha256": sha}
        (seat_dir / "instance.json").write_text(json.dumps(instance))
        self._call("connect_seat", {"key": self.match.keys[0]}, "s1")
        with tempfile.TemporaryDirectory() as workspace:
            response = self._call(
                "game_python",
                {"code": "import json; print(json.dumps(game.map.render(mode='static')))"},
                "s1", workspace)
            self.assertFalse(response["result"].get("isError"), response)
            body = response["result"]["structuredContent"]
            self.assertEqual(body["status"], "ok", body.get("exception"))
            payload = json.loads(body["stdout"])
            self.assertEqual(payload["mode"], "static")
            self.assertEqual((payload["width"], payload["height"]), (2, 2))
            self.assertTrue((Path(workspace) / payload["path"]).is_file())
            self.assertEqual((Path(workspace) / payload["map"]["path"]).read_bytes(),
                             data)

    def test_match_info_is_available_before_the_game_starts(self):
        self._call("connect_seat", {"key": self.match.keys[0]}, "s1")
        result = self._game(
            "import json; print(json.dumps(game.match_info()))", "s1")
        self.assertFalse(result["result"].get("isError", False), result)
        payload = json.loads(result["result"]["structuredContent"]["stdout"])
        self.assertEqual(payload["match_id"], self.match.id)
        self.assertEqual(payload["local_seat"], 0)
        self.assertEqual(payload["source"], "prepared")

    def test_match_info_requires_a_bound_seat(self):
        result = self._game("print(game.match_info())", "unknown")
        self.assertTrue(result["result"]["isError"])
        self.assertIn("connect_seat", result["result"]["content"][0]["text"])

    def test_reconnecting_own_seat_rotates_the_key_silently(self):
        import io
        self.server._output = io.StringIO()
        initial = self._call("connect_seat", {"key": self.match.keys[0]}, "s1")
        self.assertEqual(initial["result"]["structuredContent"]["seat_index"], 0)
        self.assertEqual(self.server._output.getvalue(), "")

        seat = self.registry.seat_of("s1")
        used = self.match.keys[0]
        result = self._call("connect_seat", {"key": used}, "s1")
        self.assertFalse(result["result"].get("isError", False), result)
        self.assertEqual(result["result"]["structuredContent"]["seat_index"], 0)
        self.assertNotEqual(self.match.keys[0], used)
        self.assertEqual(self.server._output.getvalue(), "")
        state = self._state("s1")
        self.assertFalse(state["result"].get("isError", False), state)
        self.assertEqual(json.loads(state["result"]["structuredContent"]["stdout"]),
                         {"seat": 0})
        stale = self._call("connect_seat", {"key": used}, "s2")
        self.assertTrue(stale["result"]["isError"])
        self.assertIs(self.registry.seat_of("s1"), seat)

    def test_connect_seat_starts_the_stream_and_reports_identity(self):
        result = self._call("connect_seat", {"key": self.match.keys[0]}, "s1")
        seat = self.registry.seat_of("s1")
        self.assertTrue(seat.stream_started)
        self.assertEqual(seat.engine.started, 1)
        value = result["result"]["structuredContent"]
        self.assertIsNone(value["house_id"])
        self.assertIn("not reached in_game", value["identity_note"])

        # The game answers once it is in game; a reconnect reports who we are.
        seat.engine.get_player_state = lambda: {
            "player": {"house_id": 3, "country_id": 2}}
        again = self._call("connect_seat", {"key": self.match.keys[0]}, "s1")
        value = again["result"]["structuredContent"]
        self.assertEqual((value["house_id"], value["country"]), (3, 2))
        self.assertIsNone(value["identity_note"])

    def test_docs_are_readable_before_the_game_starts(self):
        for seat in self.match.seats:
            seat.manager.status = lambda: {"state": "stopped", "game": None}
        self._call("connect_seat", {"key": self.match.keys[0]}, "s1")
        result = self._game("print(game.docs.list())", "s1")["result"]
        self.assertFalse(result.get("isError", False), result)
        self.assertEqual(result["structuredContent"]["status"], "ok")
        self.assertIn("game-python-api", result["structuredContent"]["stdout"])
        game_call = self._game("print(game.observe.units())", "s1")["result"]
        self.assertEqual(game_call["structuredContent"]["status"], "error")

    def test_connect_seat_runs_the_workspace_entry_file(self):
        import tempfile
        with tempfile.TemporaryDirectory() as workspace:
            (Path(workspace) / "on_connect_seat.py").write_text(
                "game.events.subscribe('entry', types=['unit_ready'], wake=False)\n",
                encoding="utf-8")
            result = self._call("connect_seat", {"key": self.match.keys[0]},
                                "s1", workspace=workspace)["result"]
            self.assertFalse(result.get("isError", False), result)
            entry = result["structuredContent"]["on_connect_seat"]
            self.assertEqual(entry, {"ran": True, "status": "ok"}, entry)
            self.assertEqual(
                [spec["name"] for spec in self.server._events.list("s1")], ["entry"])

    def test_connect_seat_runs_an_entry_file_that_registers_callbacks(self):
        import tempfile
        with tempfile.TemporaryDirectory() as workspace:
            (Path(workspace) / "cb.py").write_text("print('cb')\n",
                                                   encoding="utf-8")
            (Path(workspace) / "on_connect_seat.py").write_text(
                "game.callbacks.register('entry', 'cb.py', "
                "types=['unit_ready'])\n", encoding="utf-8")
            result = self._call("connect_seat", {"key": self.match.keys[0]},
                                "s1", workspace=workspace)["result"]
            self.assertFalse(result.get("isError", False), result)
            self.assertEqual(result["structuredContent"]["on_connect_seat"],
                             {"ran": True, "status": "ok"})
            self.assertEqual(
                [spec["name"] for spec in self.server._callbacks.list("s1")],
                ["entry"])

    def test_callbacks_registered_before_connect_survive_binding(self):
        import tempfile
        with tempfile.TemporaryDirectory() as workspace:
            (Path(workspace) / "cb.py").write_text("print('cb')\n", encoding="utf-8")
            self.assertIsNone(self.registry.seat_of("s1"))
            result = self._call(
                "game_python",
                {"code": "game.callbacks.register('early', 'cb.py', "
                         "types=['unit_ready'])"},
                "s1", workspace=workspace)["result"]
            self.assertFalse(result.get("isError", False), result)
            self.assertEqual(result["structuredContent"]["status"], "ok", result)
            self.assertEqual(
                [spec["name"] for spec in self.server._callbacks.list("s1")],
                ["early"])
            connected = self._call(
                "connect_seat", {"key": self.match.keys[0]}, "s1",
                workspace=workspace)["result"]
            self.assertFalse(connected.get("isError", False), connected)
            self.assertEqual(
                [spec["name"] for spec in self.server._callbacks.list("s1")],
                ["early"])

    def test_connect_seat_reports_a_missing_entry_file(self):
        result = self._call("connect_seat", {"key": self.match.keys[0]},
                            "s1")["result"]
        self.assertEqual(result["structuredContent"]["on_connect_seat"],
                         {"ran": False})

    def test_a_failing_entry_file_does_not_block_connect_seat(self):
        import tempfile
        with tempfile.TemporaryDirectory() as workspace:
            (Path(workspace) / "on_connect_seat.py").write_text(
                "raise RuntimeError('entry boom')\n", encoding="utf-8")
            result = self._call("connect_seat", {"key": self.match.keys[0]},
                                "s1", workspace=workspace)["result"]
            self.assertFalse(result.get("isError", False), result)
            entry = result["structuredContent"]["on_connect_seat"]
            self.assertEqual(entry["ran"], True)
            self.assertEqual(entry["status"], "error")
            self.assertIn("entry boom", entry["error"])

    def test_connect_seat_keeps_subscriptions_but_clears_the_ledger(self):
        self.server._events.subscribe("s1", name="keep", types=["unit_ready"])
        self.server._events.handle(
            "s1", {"event": "unit_ready", "frame": 1, "data": {}})
        self.assertNotEqual(self.server._events.poll("s1")["events"], [])
        self._call("connect_seat", {"key": self.match.keys[0]}, "s1")
        self.assertEqual(self.server._events.poll("s1")["events"], [])
        self.assertEqual(
            [spec["name"] for spec in self.server._events.list("s1")], ["keep"])

    def test_connect_seat_skips_the_identity_probe_before_start(self):
        for seat in self.match.seats:
            seat.manager.status = lambda: {"state": "stopped", "game": None}
        result = self._call("connect_seat", {"key": self.match.keys[0]}, "s1")
        value = result["result"]["structuredContent"]
        self.assertIsNone(value["house_id"])
        self.assertIn("not reached in_game", value["identity_note"])

    def test_unbound_session_can_read_docs_but_not_the_game(self):
        result = self._game("print(game.docs.list())", "nobody")["result"]
        self.assertFalse(result.get("isError", False), result)
        self.assertEqual(result["structuredContent"]["status"], "ok")
        self.assertIn("game-python-api", result["structuredContent"]["stdout"])
        blocked = self._game("print(game.observe.units())", "nobody")["result"]
        self.assertEqual(blocked["structuredContent"]["status"], "error")
        self.assertIn("no game seat is bound",
                      blocked["structuredContent"]["exception"]["message"])

    def test_a_missing_match_still_allows_docs(self):
        from ra2yr_agent.mcp.matches import MatchRegistry

        server = server_module.MCPServer(registry=MatchRegistry())
        result = server.handle({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "game_python",
                       "arguments": {"code": "print(game.docs.list())"}},
        })["result"]
        self.assertFalse(result.get("isError", False), result)
        self.assertEqual(result["structuredContent"]["status"], "ok")
        self.assertIn("game-python-api", result["structuredContent"]["stdout"])

    def test_stopping_the_game_cancels_an_active_run(self):
        self._call("connect_seat", {"key": self.match.keys[0]}, "s1")
        started = self._call("game_python_start",
                             {"code": "import time\ntime.sleep(10)"}, "s1")["result"]
        self.assertFalse(started.get("isError"), started)
        run_id = started["structuredContent"]["run_id"]
        runner = self.server._control_runner("s1")
        self.assertIsNotNone(runner)
        stopped_at = time.monotonic()
        for seat in self.match.seats:
            seat.manager.status = lambda: {"state": "stopped", "game": None}
        deadline = stopped_at + 5
        value = None
        while time.monotonic() < deadline:
            value = self._call("game_python_read",
                               {"run_id": run_id, "cursor": 0}, "s1")["result"]
            if value.get("isError", False):
                break
            value = value["structuredContent"]
            if value["eof"]:
                break
            time.sleep(0.02)
        self.assertFalse(value.get("isError", False), value)
        self.assertEqual(value["status"], "cancelled")
        self.assertIn("game stopped", value["exception"]["message"])
        # The transition is noticed by the monitor poll, not by the runner.
        self.assertLess(time.monotonic() - stopped_at, 2.5)
        self.assertIsNotNone(self.server._control_runner("s1"))
        # Cancelling kills the worker; the seat itself stays usable.
        again = self._game("print('usable')", "s1")["result"]
        self.assertFalse(again.get("isError"), again)
        self.assertEqual(again["structuredContent"]["status"], "ok")
        self.assertIn("usable", again["structuredContent"]["stdout"])

    def test_an_error_status_does_not_cancel_the_run(self):
        self._call("connect_seat", {"key": self.match.keys[0]}, "s1")
        self._game("print(1)", "s1")
        runner = self.server._control_runner("s1")
        self.assertIsNotNone(runner)
        seat = self.registry.seat_of("s1")
        self.server._on_seat_status(
            seat, {"state": "running", "game": {"game_id": "x"}},
            {"state": "error", "game": None, "message": "unreadable"})
        self.assertIs(self.server._control_runner("s1"), runner)
        self.assertFalse(runner._closing)

    def test_stale_key_returns_structured_seat_key_invalid(self):
        key = self.match.keys[0]
        self._call("connect_seat", {"key": key}, "s1")
        result = self._call("connect_seat", {"key": key}, "s2")["result"]
        self.assertEqual(result["structuredContent"]["code"], "seat_key_invalid")
        self.assertEqual(result["structuredContent"]["action"], "request_new_key")
        self.assertFalse(result["structuredContent"]["retryable"])

    def test_ended_seat_returns_structured_match_ended(self):
        self._call("connect_seat", {"key": self.match.keys[0]}, "s1")
        self.match.ended_seats.add(0)
        result = self._game("print(1)", "s1")["result"]
        self.assertEqual(result["structuredContent"]["code"], "match_ended")
        self.assertEqual(result["structuredContent"]["match_id"], self.match.id)
        self.assertEqual(result["structuredContent"]["seat_index"], 0)
        self.assertIn("设置页", result["content"][0]["text"])

    def test_disconnected_game_is_reported_as_a_failed_script(self):
        from ra2yr_agent.engine.ra2yrcpp.client import RA2YRCppError

        self._call("connect_seat", {"key": self.match.keys[0]}, "s1")
        engine = self.engines[0]

        def refused():
            raise RA2YRCppError("connection refused") from ConnectionRefusedError("refused")

        engine.get_player_state = refused
        result = self._state("s1")["result"]
        self.assertTrue(result["isError"])
        self.assertEqual(result["structuredContent"]["status"], "error")
        self.assertIn("game process is not running",
                      result["content"][0]["text"])

    def test_start_match_does_not_need_connected_seats(self):
        match = self.server._registry.matches()[0]
        started = self._call("start_match", {"match": match.id}, "host")
        self.assertFalse(started["result"].get("isError", False), started)
        self.assertEqual(started["result"]["structuredContent"]["state"], "running")

    def test_a_player_is_not_told_to_call_host_only_tools(self):
        self._call("connect_seat", {"key": self.match.keys[0]}, "s1")
        match = self.registry.matches()[0]
        match.ended_seats.add(0)
        ended = self._game("print(1)", "s1")
        self.assertTrue(ended["result"]["isError"])
        text = ended["result"]["content"][0]["text"]
        self.assertIn("设置页", text)
        self.assertIn("已结束", text)
        self.assertNotIn("list_matches", text)
        self.assertNotIn("register_match", text)

    def test_connect_seat_needs_caller_identity(self):
        result = self._call("connect_seat", {"key": self.match.keys[0]})
        self.assertTrue(result["result"]["isError"])
        self.assertIn("caller identity", result["result"]["content"][0]["text"])

    def test_tools_run_on_the_bound_seat_only(self):
        self._call("connect_seat", {"key": self.match.keys[0]}, "s1")
        self._call("connect_seat", {"key": self.match.keys[1]}, "s2")

        first = self._state("s1")
        second = self._state("s2")
        self.assertEqual(json.loads(first["result"]["structuredContent"]["stdout"]),
                         {"seat": 0})
        self.assertEqual(json.loads(second["result"]["structuredContent"]["stdout"]),
                         {"seat": 1})

        unbound = self._game("print(game.docs.list())", "s3")
        self.assertFalse(unbound["result"].get("isError", False), unbound)
        blocked = self._game("print(game.observe.player_state())", "s3")
        self.assertEqual(blocked["result"]["structuredContent"]["status"], "error")

    def test_register_match_is_idempotent_and_returns_no_keys(self):
        config = self.root / "match.json"
        config.write_text(json.dumps({
            "instances": [{"target_dir": str(self.root / "a")},
                          {"target_dir": str(self.root / "b")}],
            "spawn": {"players": [{"type": "agent", "name": "a"},
                                  {"type": "agent", "name": "b"}]},
        }))
        self.server._config_path = config

        loaded = self._call("register_match", {}, "any")
        self.assertFalse(loaded["result"].get("isError", False), loaded)
        value = loaded["result"]["structuredContent"]
        self.assertEqual([seat["seat_index"] for seat in value["seats"]], [0, 1])
        self.assertEqual([seat["directory"] for seat in value["seats"]],
                         [str(self.root / "a"), str(self.root / "b")])
        self.assertEqual([seat["port"] for seat in value["seats"]], [14521, 14522])
        self.assertNotIn("key", value["seats"][0])
        self.assertNotIn("prompt", value["seats"][0])
        self.assertFalse(value["changed"])
        self.assertFalse(value["keys_rotated"])

        # The same configuration resolves to the same match on a second call.
        again = self._call("register_match", {}, "another")
        repeated = again["result"]["structuredContent"]
        self.assertEqual(repeated["match_id"], value["match_id"])
        self.assertFalse(repeated["changed"])
        self.assertFalse(repeated["keys_rotated"])

        keys = self._call("get_seat_keys", {}, "host")
        key_seats = keys["result"]["structuredContent"]["seats"]
        self.assertEqual([seat["seat_index"] for seat in key_seats], [0, 1])
        self.assertTrue(all(seat["key"] for seat in key_seats))

    def test_register_match_updates_a_changed_seat_without_rotating_keys(self):
        config = self.root / "match.json"
        config.write_text(json.dumps({
            "instances": [{"target_dir": str(self.root / "a")},
                          {"target_dir": str(self.root / "b")}],
            "spawn": {"players": [{"type": "agent", "name": "a"},
                                  {"type": "agent", "name": "b"}]},
        }))
        self.server._config_path = config
        with patch.object(self.registry, "has_running_instances", return_value=False):
            first = self._call("register_match", {}, "host")["result"]["structuredContent"]
        key = self._call("get_seat_keys", {}, "host")["result"]["structuredContent"]["seats"][0]["key"]
        instance = self.root / "a" / "instance.json"
        data = json.loads(instance.read_text())
        data["port"] = 15021
        instance.write_text(json.dumps(data))
        (self.root / "a" / "ra2yrcpp.json").write_text(json.dumps({"port": 15021}))
        config.write_text(json.dumps({
            "instances": [{"target_dir": str(self.root / "a"), "port": 15021},
                          {"target_dir": str(self.root / "b")}],
            "spawn": {"players": [{"type": "agent", "name": "a"},
                                  {"type": "agent", "name": "b"}]},
        }))
        with patch.object(self.registry, "has_running_instances", return_value=False):
            changed = self._call("register_match", {}, "host")["result"]["structuredContent"]
        self.assertTrue(changed["changed"])
        self.assertFalse(changed["keys_rotated"])
        self.assertEqual(changed["match_id"], first["match_id"])
        self.assertEqual(changed["seats"][0]["port"], 15021)
        keys = self._call("get_seat_keys", {}, "host")["result"]["structuredContent"]["seats"]
        self.assertEqual(keys[0]["key"], key)

    def test_register_match_refuses_changes_while_the_match_is_running(self):
        config = self.root / "match.json"
        config.write_text(json.dumps({
            "instances": [{"target_dir": str(self.root / "a")},
                          {"target_dir": str(self.root / "b")}],
            "spawn": {"players": [{"type": "agent", "name": "a"},
                                  {"type": "agent", "name": "b"}]},
        }))
        self.server._config_path = config
        instance = self.root / "a" / "instance.json"
        data = json.loads(instance.read_text())
        data["port"] = 15021
        instance.write_text(json.dumps(data))
        (self.root / "a" / "ra2yrcpp.json").write_text(json.dumps({"port": 15021}))
        config.write_text(json.dumps({
            "instances": [{"target_dir": str(self.root / "a"), "port": 15021},
                          {"target_dir": str(self.root / "b")}],
            "spawn": {"players": [{"type": "agent", "name": "a"},
                                  {"type": "agent", "name": "b"}]},
        }))
        with patch.object(self.registry, "has_running_instances", return_value=True):
            result = self._call("register_match", {}, "host")
        self.assertTrue(result["result"]["isError"])
        self.assertIn("stop_match", result["result"]["content"][0]["text"])

    def test_register_match_rotates_keys_for_a_new_configuration(self):
        config = self.root / "match.json"
        config.write_text(json.dumps({
            "instances": [{"target_dir": str(self.root / "a")},
                          {"target_dir": str(self.root / "b")}],
            "spawn": {"players": [{"type": "agent", "name": "a"},
                                  {"type": "agent", "name": "b"}]},
        }))
        self.server._config_path = config
        first = self._call("register_match", {}, "host")["result"]["structuredContent"]
        manifest = self.root / "a" / "game-runtime-manifest.json"
        manifest.write_text(json.dumps({
            "files": [], "prepare_state": {"fingerprint": "new-config"}}))
        with patch.object(self.registry, "has_running_instances", return_value=False):
            changed = self._call("register_match", {}, "host")["result"]["structuredContent"]
        self.assertTrue(changed["changed"])
        self.assertTrue(changed["keys_rotated"])
        self.assertNotEqual(changed["match_id"], first["match_id"])

    def _pool(self, names):
        root = self.root / "pool"
        root.mkdir(exist_ok=True)
        for index, name in enumerate(names):
            _write_seat(root / f"inst-{index + 1}", index=index, name=name, names=names,
                        port=14521 + index, udp=1234 + index)
        config = self.root / "pool.json"
        config.write_text(json.dumps({
            "instances_root": str(root),
            "spawn": {"players": [{"type": "agent", "name": name} for name in names]},
        }))
        return config, root

    def test_a_pool_root_resolves_one_seat_per_agent(self):
        config, root = self._pool(["Alpha", "Beta"])
        self.server._config_path = config
        value = self._call("register_match", {}, "host")["result"]["structuredContent"]
        self.assertEqual([seat["directory"] for seat in value["seats"]],
                         [str(root / "inst-1"), str(root / "inst-2")])
        self.assertEqual([seat["name"] for seat in value["seats"]], ["Alpha", "Beta"])
        first = value["seats"][0]
        self.assertNotIn("key", first)
        self.assertNotIn("prompt", first)
        self.assertEqual(first["seat_index"], 0)

    def test_a_stale_directory_is_refused(self):
        config, root = self._pool(["Alpha", "Beta"])
        (root / "inst-2" / "instance.json").write_text(json.dumps({
            "schema": 1, "seat": 1, "name": "Beta", "port": 14522,
            "seats": ["Alpha", "Beta", "Gamma"], "player_count": 3,
        }))
        self.server._config_path = config
        result = self._call("register_match", {}, "host")
        self.assertTrue(result["result"]["isError"])
        self.assertIn("重新准备", result["result"]["content"][0]["text"])

    def test_a_missing_pool_directory_is_refused(self):
        config, root = self._pool(["Alpha", "Beta"])
        (root / "inst-2" / "instance.json").unlink()
        self.server._config_path = config
        result = self._call("register_match", {}, "host")
        self.assertTrue(result["result"]["isError"])
        self.assertIn("尚未准备", result["result"]["content"][0]["text"])

    def test_a_standalone_directory_keeps_its_declared_seat(self):
        target = self.root / "solo-seat-1"
        target.mkdir()
        (target / "game-runtime-manifest.json").write_text(json.dumps({"files": []}))
        (target / "instance.json").write_text(json.dumps({
            "schema": 1, "seat": 1, "name": "Beta", "port": 14521, "udp_port": 1235,
            "seats": ["Alpha", "Beta"], "player_count": 2,
        }))
        (target / "ra2yrcpp.json").write_text(json.dumps({"port": 14521}))
        config = self.root / "solo.json"
        config.write_text(json.dumps({
            "target_dir": str(target), "seat": 1,
            "spawn": {"players": [{"type": "agent", "name": "Alpha"},
                                  {"type": "agent", "name": "Beta"}]},
        }))
        self.server._config_path = config
        value = self._call("register_match", {}, "host")["result"]["structuredContent"]
        self.assertEqual([seat["seat_index"] for seat in value["seats"]], [1])
        self.assertEqual(value["seats"][0]["name"], "Beta")

    def test_unnamed_seats_are_checked_against_their_default_name(self):
        def pool(names):
            root = self.root / "named"
            root.mkdir(exist_ok=True)
            for index, name in enumerate(names):
                target = root / f"inst-{index + 1}"
                target.mkdir(exist_ok=True)
                (target / "game-runtime-manifest.json").write_text(json.dumps({"files": []}))
                (target / "instance.json").write_text(json.dumps({
                    "schema": 1, "seat": index, "name": name, "port": 14521 + index,
                    "udp_port": 1234 + index, "seats": names, "player_count": 2,
                }))
                (target / "ra2yrcpp.json").write_text(json.dumps({"port": 14521 + index}))
            config = self.root / "named.json"
            config.write_text(json.dumps({
                "instances_root": str(root),
                "spawn": {"players": [{"type": "agent", "name": ""},
                                      {"type": "agent", "name": "Bob"}]},
            }))
            return config

        # An unnamed slot is named after its seat, exactly as preparation does.
        config = pool(["Player1", "Bob"])
        self.server._config_path = config
        value = self._call("register_match", {}, "host")["result"]["structuredContent"]
        self.assertEqual([seat["name"] for seat in value["seats"]], ["Player1", "Bob"])

        # A directory prepared with another name must be re-prepared.
        self.server._registry._matches.clear()
        config = pool(["Alpha", "Bob"])
        self.server._config_path = config
        result = self._call("register_match", {}, "host")
        self.assertTrue(result["result"]["isError"])
        self.assertIn("席位名", result["result"]["content"][0]["text"])

    def test_an_ended_match_waits_for_all_processes_before_directory_reuse(self):
        config, _root = self._pool(["Alpha", "Beta"])
        self.server._config_path = config
        before = self._call("register_match", {}, "host")["result"]["structuredContent"]
        match = self.server._registry.get(before["match_id"])
        old_keys = list(match.keys)
        match.running = True
        for seat in match.seats:
            seat.manager.status = lambda: {
                "state": "running", "game": {"game_id": "live"}}

        for seat in match.seats:
            self.server._notify_seat(seat, {"notice": "match_ended", "data": {}})
        self.assertIs(self.server._registry.get(match.id), match)
        self.assertTrue(all(self.server._registry.seat_by_key(key) is not None
                            for key in old_keys))
        active = self._call("register_match", {}, "host")["result"]["structuredContent"]
        self.assertEqual(active["match_id"], match.id)

        for seat in match.seats:
            seat.manager.status = lambda: {
                "state": "stopped", "game": None}
        after = self._call("register_match", {}, "host")["result"]["structuredContent"]

        self.assertNotEqual(after["match_id"], match.id)
        self.assertTrue(all(self.server._registry.seat_by_key(key) is None for key in old_keys))
        after_keys = self._call("get_seat_keys", {"match": after["match_id"]}, "host")["result"]["structuredContent"]
        self.assertTrue(all(seat["key"] for seat in after_keys["seats"]))

    def test_a_changed_seat_count_cannot_retire_a_live_match(self):
        config, root = self._pool(["Alpha", "Beta"])
        self.server._config_path = config
        before = self._call("register_match", {}, "host")["result"]["structuredContent"]
        old = self.server._registry.get(before["match_id"])
        old.running = True
        old_key = old.keys[0]
        old.seats[0].manager.status = lambda: {
            "state": "running", "game": {"game_id": "live"}}

        (root / "inst-2" / "instance.json").unlink()
        (root / "inst-1" / "instance.json").write_text(json.dumps({
            "schema": 1, "seat": 0, "name": "Alpha", "port": 14521,
            "udp_port": 1234, "seats": ["Alpha"], "player_count": 1,
        }))
        config.write_text(json.dumps({
            "instances_root": str(root),
            "spawn": {"players": [{"type": "agent", "name": "Alpha"}]},
        }))

        result = self._call("register_match", {}, "host")

        self.assertTrue(result["result"]["isError"])
        self.assertIn("仍属于运行中的对局", result["result"]["content"][0]["text"])
        self.assertIs(self.server._registry.get(old.id), old)
        self.assertIsNotNone(self.server._registry.seat_by_key(old_key))

    def test_a_changed_seat_count_replaces_the_old_match(self):
        config, root = self._pool(["Alpha", "Beta"])
        self.server._config_path = config
        before = self._call("register_match", {}, "host")["result"]["structuredContent"]
        self.assertEqual(len(before["seats"]), 2)

        # One player now: only inst-1 is part of the match, and the old
        # registration must not keep owning it.
        (root / "inst-2" / "instance.json").unlink()
        # A shrinking match re-prepares the remaining directories.
        (root / "inst-1" / "instance.json").write_text(json.dumps({
            "schema": 1, "seat": 0, "name": "Alpha", "port": 14521,
            "udp_port": 1234, "seats": ["Alpha"], "player_count": 1,
        }))
        config.write_text(json.dumps({
            "instances_root": str(root),
            "spawn": {"players": [{"type": "agent", "name": "Alpha"}]},
        }))
        with patch.object(self.registry, "has_running_instances", return_value=False):
            after = self._call("register_match", {}, "host")["result"]["structuredContent"]
        self.assertEqual(len(after["seats"]), 1)
        self.assertNotEqual(after["match_id"], before["match_id"])

        listed = self._call("list_matches", {}, "host")["result"]["structuredContent"]
        ids = [item["match"] for item in listed["matches"]]
        self.assertIn(after["match_id"], ids)
        self.assertNotIn(before["match_id"], ids)

    def test_a_directory_without_a_readable_probe_is_refused(self):
        config, root = self._pool(["Alpha", "Beta"])
        (root / "inst-1" / "ra2yrcpp.json").write_text('{"port": "14521"}')
        self.server._config_path = config
        result = self._call("register_match", {}, "host")
        self.assertTrue(result["result"]["isError"])
        self.assertIn("ra2yrcpp.json", result["result"]["content"][0]["text"])

    def test_a_missing_udp_port_in_the_record_is_refused(self):
        config, root = self._pool(["Alpha", "Beta"])
        described = json.loads((root / "inst-2" / "instance.json").read_text())
        described.pop("udp_port")
        (root / "inst-2" / "instance.json").write_text(json.dumps(described))
        self.server._config_path = config
        result = self._call("register_match", {}, "host")
        self.assertTrue(result["result"]["isError"])
        self.assertIn("UDP", result["result"]["content"][0]["text"])

    def test_stop_match_rejects_a_non_boolean_force(self):
        config, _root = self._pool(["Alpha", "Beta"])
        self.server._config_path = config
        match = self._call("register_match", {}, "host")["result"]["structuredContent"]
        result = self._call("stop_match", {"match": match["match_id"], "force": "false"}, "host")
        self.assertTrue(result["result"]["isError"])
        self.assertIn("boolean", result["result"]["content"][0]["text"])

    def test_a_claimed_seat_rotates_its_key_and_register_never_returns_one(self):
        config = self.root / "match.json"
        config.write_text(json.dumps({
            "instances": [{"target_dir": str(self.root / "a")},
                          {"target_dir": str(self.root / "b")}],
            "spawn": {"players": [{"type": "agent", "name": "a"},
                                  {"type": "agent", "name": "b"}]},
        }))
        self.server._config_path = config
        first = self._call("register_match", {}, "host")["result"]["structuredContent"]
        self.assertNotIn("key", first["seats"][0])
        keys_before = self._call("get_seat_keys", {}, "host")["result"]["structuredContent"]
        claimed = self._call("connect_seat", {"key": keys_before["seats"][0]["key"]}, "player")
        self.assertFalse(claimed["result"].get("isError", False), claimed)

        second = self._call("register_match", {}, "host")["result"]["structuredContent"]
        self.assertTrue(second["seats"][0]["bound"])
        keys_after = self._call("get_seat_keys", {}, "host")["result"]["structuredContent"]
        self.assertNotEqual(keys_after["seats"][0]["key"], keys_before["seats"][0]["key"])
        self.assertEqual(keys_after["seats"][1]["key"], keys_before["seats"][1]["key"])

        stale = self._call("connect_seat", {"key": keys_before["seats"][0]["key"]}, "other")
        self.assertTrue(stale["result"]["isError"])
        self.assertIn("unknown seat key", stale["result"]["content"][0]["text"])

    def test_an_unprepared_directory_is_reported_clearly(self):
        config = self.root / "match.json"
        config.write_text(json.dumps({
            "instances": [{"target_dir": str(self.root / "missing")}],
            "spawn": {"players": [{"type": "agent", "name": "a"}]},
        }))
        self.server._config_path = config
        result = self._call("register_match", {}, "host")
        self.assertTrue(result["result"]["isError"])
        self.assertIn("尚未准备", result["result"]["content"][0]["text"])

    def test_notices_carry_the_holder_and_stop_after_a_transfer(self):
        self._call("connect_seat", {"key": self.match.keys[0]}, "s1")
        # The connection is created on first use, not on the claim itself.
        self._game("print(1)", "s1")
        engine = self.engines[0]
        self.server._output = __import__("io").StringIO()
        engine.sink({"event": "unit_ready"})
        line = self.server._output.getvalue()
        self.assertIn('"target":"s1"', line)
        self.assertNotIn('"epoch"', line)

        self.server._output = __import__("io").StringIO()
        # The key s1 holds is the current one; a new session claims it.
        fresh = self.match.keys[0]
        self.registry.claim(fresh, "s2")
        engine.sink({"event": "unit_ready"})
        line = self.server._output.getvalue()
        self.assertIn('"target":"s2"', line)
        self.assertNotIn('"epoch"', line)

    def test_match_end_notice_keeps_the_match_until_every_seat_ends(self):
        self._call("connect_seat", {"key": self.match.keys[0]}, "s1")
        self._call("connect_seat", {"key": self.match.keys[1]}, "s2")
        active_keys = list(self.match.keys)
        self.match.running = True
        for seat in self.match.seats:
            seat.manager.status = lambda: {"state": "stopped", "game": None}
        self.server._output = __import__("io").StringIO()

        self.server._notify_seat(self.match.seats[0], {
            "notice": "match_ended", "urgent": True, "data": {"result": "lost"}})
        self.assertIs(self.registry.get(self.match.id), self.match)
        self.assertIs(self.registry.seat_of("s1"), self.match.seats[0])
        self.assertTrue(self.match.running)
        first_notice = self.server._output.getvalue()
        self.assertIn(f'"target":"s1"', first_notice)
        self.assertIn(f'"match":"{self.match.id}"', first_notice)
        self.assertTrue(all(self.registry.seat_by_key(key) is not None for key in active_keys))

        self.server._notify_seat(self.match.seats[1], {
            "notice": "match_ended", "urgent": True, "data": {"result": "won"}})
        self.assertEqual(self.registry.matches(), [])
        self.assertEqual(self.match.keys, [])
        self.assertTrue(all(self.registry.seat_by_key(key) is None for key in active_keys))
        notices = self.server._output.getvalue()
        self.assertIn(f'"target":"s2"', notices)
        self.assertIn(f'"match":"{self.match.id}"', notices)

        next_match = self.registry.create([seat.target for seat in self.match.seats])
        self.assertNotEqual(next_match.id, self.match.id)
        self.assertTrue(all(key and key not in active_keys for key in next_match.keys))
        self.registry.claim(next_match.keys[0], "s1")
        self.assertIs(self.registry.seat_of("s1"), next_match.seats[0])

    def test_a_takeover_is_reported_to_the_previous_holder_on_its_next_call(self):
        self._call("connect_seat", {"key": self.match.keys[0]}, "s1")
        self.server._output = __import__("io").StringIO()
        fresh = self.match.keys[0]
        result = self._call("connect_seat", {"key": fresh}, "s2")
        value = result["result"]["structuredContent"]
        self.assertEqual(value["seat_index"], 0)
        self.assertNotIn("displaced", value)
        self.assertNotIn("epoch", value)
        # No notice is broadcast; the displaced session learns from its next call.
        self.assertEqual(self.server._output.getvalue(), "")
        lost = self._game("print(1)", "s1")
        self.assertTrue(lost["result"]["isError"])
        self.assertIn("seat_taken_over", lost["result"]["content"][0]["text"])
        self.assertIn("用户", lost["result"]["content"][0]["text"])
        self.assertEqual(lost["result"]["structuredContent"]["action"],
                         "stop_and_notify_user")
        state = self._state("s2")
        self.assertEqual(json.loads(state["result"]["structuredContent"]["stdout"]),
                         {"seat": 0})


    def test_connect_seat_rebind_closes_the_runner(self):
        self._call("connect_seat", {"key": self.match.keys[0]}, "s1")
        self._game("print(1)", "s1")
        runner = self.server._game_runners["s1"][2]
        self._call("connect_seat", {"key": self.match.keys[0]}, "s1")
        self.assertTrue(runner._closing)
        self.assertNotIn("s1", self.server._game_runners)

    def test_match_ended_notice_closes_the_holder_runner(self):
        self._call("connect_seat", {"key": self.match.keys[0]}, "s1")
        self._game("print(1)", "s1")
        runner = self.server._game_runners["s1"][2]
        self.server._notify_seat(self.match.seats[0], {
            "notice": "match_ended", "data": {}})
        self.assertTrue(runner._closing)
        self.assertNotIn("s1", self.server._game_runners)

    def test_stop_match_closes_the_runner_before_stopping_processes(self):
        self._call("connect_seat", {"key": self.match.keys[0]}, "s1")
        self._game("print(1)", "s1")
        runner = self.server._game_runners["s1"][2]
        result = self._call("stop_match",
                            {"match": self.match.id, "force": False}, "host")
        self.assertFalse(result["result"].get("isError", False), result)
        self.assertTrue(runner._closing)
        self.assertNotIn("s1", self.server._game_runners)

    def test_server_close_closes_seat_gates_and_runners(self):
        self._call("connect_seat", {"key": self.match.keys[0]}, "s1")
        self._game("print(1)", "s1")
        runner = self.server._game_runners["s1"][2]
        seat = self.registry.seat_of("s1")
        self.server.close()
        self.assertTrue(runner._closing)
        self.assertTrue(seat.write_gate.snapshot()["closed"])


class GamePythonControlTest(unittest.TestCase):
    """The internal run-handle tools and their lifecycle cleanup."""

    def setUp(self):
        import tempfile as _tempfile
        self.home = _tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.home.cleanup)
        self.env = patch.dict(os.environ, {"RA2YR_AGENT_HOME": self.home.name})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.server = server_module.MCPServer()
        self.addCleanup(self.server.close)
        self.port = object()
        self.server._port = lambda client=None: self.port

    def _call(self, name, arguments, client="s1", workspace=None):
        meta = {}
        if client is not None:
            meta["ra2yr/client"] = client
        if workspace is not None:
            meta["ra2yr/workspace"] = workspace
        params = {"name": name, "arguments": arguments}
        if meta:
            params["_meta"] = meta
        response = self.server.handle({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": params,
        })
        return response["result"]

    def _call_raw(self, name, arguments, *, client="s1", workspace=None):
        params = {"name": name, "arguments": arguments}
        meta = {}
        if client is not None:
            meta["ra2yr/client"] = client
        if workspace is not None:
            meta["ra2yr/workspace"] = workspace
        if meta:
            params["_meta"] = meta
        return self.server.handle({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": params,
        })["result"]

    def _start(self, code, **extra):
        result = self._call("game_python_start", {"code": code, **extra})
        self.assertFalse(result.get("isError"), result)
        return result["structuredContent"]["run_id"]

    def _wait_eof(self, run_id, client="s1", timeout=5.0):
        cursor = 0
        chunks = []
        deadline = time.monotonic() + timeout
        last = None
        while time.monotonic() < deadline:
            result = self._call("game_python_read",
                                {"run_id": run_id, "cursor": cursor}, client)
            self.assertFalse(result.get("isError"), result)
            last = result["structuredContent"]
            chunks.extend(last["chunks"])
            cursor = last["next_cursor"]
            if last["eof"] and not last["chunks"]:
                return chunks, last
            time.sleep(0.02)
        self.fail(f"run {run_id} did not finish: {last!r}")

    def test_control_tools_dispatch_and_terminal_error_is_data(self):
        started = self._call("game_python_start",
                             {"code": "raise ValueError('bad')",
                              "request_id": "req-1"})
        self.assertFalse(started.get("isError"), started)
        value = started["structuredContent"]
        self.assertEqual(value["status"], "running")
        self.assertEqual(value["workspace"],
                         str(Path(self.home.name) / "state" / "game_python" /
                             "seats" / "default"))
        run_id = value["run_id"]
        chunks, final = self._wait_eof(run_id)
        self.assertEqual(final["status"], "error")
        self.assertEqual(final["exception"]["type"], "ValueError")
        self.assertFalse(final["lost"])
        current = self._call("game_python_current",
                             {"request_id": value["request_id"]})
        self.assertFalse(current.get("isError"))
        self.assertEqual(current["structuredContent"]["run_id"], run_id)
        self.assertEqual(current["structuredContent"]["status"], "error")

        unknown = self._call("game_python_read", {"run_id": "missing"})
        self.assertTrue(unknown.get("isError"))
        self.assertEqual(unknown["structuredContent"]["code"], "run_unknown")
        self.assertEqual(unknown["structuredContent"]["action"], "stop")
        missing_current = self._call("game_python_current", {},
                                     client="another")
        self.assertFalse(missing_current.get("isError"))
        self.assertEqual(missing_current["structuredContent"], {"runs": []})

        # The synchronous compatibility tool still reports a script error as
        # a failed tool call, unlike the background read.
        sync = self._call("game_python",
                          {"code": "raise ValueError('sync-bad')"})
        self.assertTrue(sync.get("isError"))
        self.assertEqual(sync["structuredContent"]["status"], "error")

        invalid = self._call("game_python_read",
                             {"run_id": run_id, "cursor": -1})
        self.assertTrue(invalid.get("isError"))
        self.assertEqual(invalid["structuredContent"]["code"],
                         "invalid_arguments")

    def test_runs_overlap_and_the_run_limit_rejects_the_fifth(self):
        run_ids = [self._start("import time; time.sleep(30)") for _ in range(4)]
        fifth = self._call("game_python_start", {"code": "print('no')"})
        self.assertTrue(fifth.get("isError"))
        structured = fifth["structuredContent"]
        self.assertEqual(structured["code"], "run_limit")
        self.assertTrue(structured["retryable"])
        self.assertEqual(structured["action"], "wait_or_cancel")
        self.assertEqual(set(structured["active_runs"]), set(run_ids))
        self.assertIn(run_ids[0], fifth["content"][0]["text"])

        cancelled = self._call("game_python_cancel",
                               {"run_id": run_ids[0], "reason": "stop"})
        self.assertFalse(cancelled.get("isError"))
        self.assertEqual(cancelled["structuredContent"]["outcome"],
                         "cancellation-requested")
        _, final = self._wait_eof(run_ids[0])
        self.assertEqual(final["status"], "cancelled")
        self.assertEqual(final["exception"]["type"], "Cancelled")
        again = self._call("game_python_cancel", {"run_id": run_ids[0]})
        self.assertFalse(again.get("isError"))
        self.assertEqual(again["structuredContent"]["outcome"],
                         "already-finished")
        self.assertEqual(again["structuredContent"]["status"], "cancelled")

        # A freed slot accepts another run while the others keep running.
        next_id = self._start("print('next')")
        chunks, final_next = self._wait_eof(next_id)
        self.assertEqual(final_next["status"], "ok")
        self.assertIn("next", "".join(c["text"] for c in chunks))
        for run_id in run_ids[1:]:
            self._call("game_python_cancel", {"run_id": run_id})
            self._wait_eof(run_id)

    def test_seat_closed_uses_the_fallback_gate_for_writes(self):
        run_id = self._start("print('hold')")
        self._wait_eof(run_id)
        runner = self.server._game_runners["s1"][2]
        self.assertIs(runner._seat_gate, self.server._fallback_gate)
        self.server._fallback_gate.poison("in-flight write")
        blocked = self._call(
            "game_python_start",
            {"code": "print(game.commands.move([1], (2, 3)))"})
        self.assertFalse(blocked.get("isError"), blocked)
        chunks, final = self._wait_eof(
            blocked["structuredContent"]["run_id"])
        self.assertEqual(final["status"], "ok")
        self.assertIn("seat_closed",
                      "".join(chunk["text"] for chunk in chunks))

    def test_close_cancels_the_active_run_and_closes_the_fallback_gate(self):
        started = self._call("game_python_start",
                             {"code": "import time; time.sleep(30)",
                              "request_id": "close-me"})
        run_id = started["structuredContent"]["run_id"]
        runner = self.server._game_runners["s1"][2]
        self.server.close()
        self.assertEqual(runner.current()["runs"], [])
        current = runner.current(request_id="close-me")
        self.assertEqual(current["run_id"], run_id)
        self.assertEqual(current["status"], "cancelled")
        self.assertTrue(runner._closing)
        self.assertEqual(self.server._game_runners, {})
        self.assertTrue(self.server._fallback_gate.snapshot()["closed"])

    def test_runner_is_rebuilt_when_the_workspace_changes(self):
        first_dir = Path(self.home.name) / "first"
        second_dir = Path(self.home.name) / "second"
        first_dir.mkdir()
        second_dir.mkdir()
        params = {"name": "game_python_start",
                  "arguments": {"code": "print('first')"},
                  "_meta": {"ra2yr/client": "s1",
                            "ra2yr/workspace": str(first_dir)}}
        first = self.server.handle({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": params})["result"]
        self.assertFalse(first.get("isError"), first)
        old = self.server._game_runners["s1"][2]
        self._wait_eof(first["structuredContent"]["run_id"])
        params["arguments"] = {"code": "print('second')"}
        params["_meta"]["ra2yr/workspace"] = str(second_dir)
        second = self.server.handle({
            "jsonrpc": "2.0", "id": 2, "method": "tools/call",
            "params": params})["result"]
        self.assertFalse(second.get("isError"), second)
        new = self.server._game_runners["s1"][2]
        self.assertIsNot(old, new)
        self.assertTrue(old._closing)
        self.assertEqual(second["structuredContent"]["workspace"],
                         str(second_dir))
        self._wait_eof(second["structuredContent"]["run_id"])

    def test_gate_closed_while_no_runner_yet_still_allows_a_run(self):
        server = server_module.MCPServer()
        self.addCleanup(server.close)
        server._port = lambda client=None: object()
        server._fallback_gate.close()
        result = server.handle({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "game_python_start",
                       "arguments": {"code": "print('read')"},
                       "_meta": {"ra2yr/client": "s1"}},
        })["result"]
        self.assertFalse(result.get("isError"), result)
        run_id = result["structuredContent"]["run_id"]
        while True:
            read = server.handle({
                "jsonrpc": "2.0", "id": 2, "method": "tools/call",
                "params": {"name": "game_python_read",
                           "arguments": {"run_id": run_id},
                           "_meta": {"ra2yr/client": "s1"}},
            })["result"]["structuredContent"]
            if read["eof"]:
                self.assertEqual(read["status"], "ok")
                break
            time.sleep(0.02)


class StreamRobustnessTest(unittest.TestCase):
    """One failing request must never take the whole MCP session down."""

    def test_notifications_produce_no_reply(self):
        import io

        from ra2yr_agent.mcp.server import MCPServer

        server = MCPServer()
        source = io.StringIO(
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n"
            + json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}) + "\n")
        sink = io.StringIO()
        server.run(source, sink)
        lines = [line for line in sink.getvalue().splitlines() if line]
        self.assertEqual(len(lines), 1)
        self.assertEqual(json.loads(lines[0])["id"], 1)

    def test_a_handler_exception_is_answered_and_the_stream_continues(self):
        import io

        from ra2yr_agent.mcp.server import MCPServer

        server = MCPServer()
        calls = []

        class Catalog:
            tools = [{"name": "boom", "inputSchema": {"type": "object", "properties": {}}}]
            lifecycle = {"boom"}
            system = frozenset()

        server._catalog = Catalog()
        server._lifecycle = lambda name, args, client, workspace=None: calls.append(name) or (_ for _ in ()).throw(
            RuntimeError("kaboom"))

        source = io.StringIO(
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                        "params": {"name": "boom", "arguments": {}}}) + "\n"
            + json.dumps({"jsonrpc": "2.0", "id": 2, "method": "ping"}) + "\n")
        sink = io.StringIO()
        server.run(source, sink)
        replies = [json.loads(line) for line in sink.getvalue().splitlines()]
        self.assertEqual(calls, ["boom"])
        by_id = {reply["id"]: reply for reply in replies}
        self.assertEqual(by_id[2], {"jsonrpc": "2.0", "id": 2, "result": {}})

    def test_a_malformed_line_does_not_stop_later_requests(self):
        import io

        from ra2yr_agent.mcp.server import MCPServer

        server = MCPServer()
        source = io.StringIO("{not json\n" + json.dumps(
            {"jsonrpc": "2.0", "id": 7, "method": "ping"}) + "\n")
        sink = io.StringIO()
        server.run(source, sink)
        replies = [json.loads(line) for line in sink.getvalue().splitlines()]
        self.assertEqual(replies[0]["error"]["code"], -32700)
        self.assertEqual(replies[1]["id"], 7)


class ProtocolStreamTest(unittest.TestCase):
    """The protocol stream survives what the outside world may hand it."""

    def test_the_wait_for_service_reports_nowhere_by_default(self):
        from ra2yr_agent.runtime import process

        reports = []
        assert process.wait_for_service(
            1, grace=0, interval=0, probe=lambda port: False,
            sleep=lambda seconds: None, now=lambda: 0.0,
            report=None) is False
        assert reports == []

    def test_an_unencodable_reply_is_escaped_instead_of_crashing(self):
        import io

        from ra2yr_agent.mcp.server import MCPServer

        server = MCPServer()
        sink = io.StringIO()
        server._output = sink
        server._write({"jsonrpc": "2.0", "id": "\ud800",
                       "result": {"text": "\ud800"}})
        reply = json.loads(sink.getvalue())
        self.assertEqual(reply["result"]["text"], "\ud800")
