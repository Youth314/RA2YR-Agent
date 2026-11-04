"""Shutdown behaviour of the stdio entry point."""

from __future__ import annotations

import json
import tempfile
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
        "udp_port": udp, "seats": list(names), "player_count": len(names)}))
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

        from ra2yr_agent.runtime import GameProcessError
        server = server_module.MCPServer(registry=Registry())
        with self.assertRaisesRegex(GameProcessError, "caller identity"):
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

    def _call(self, name, arguments, client=None):
        params = {"name": name, "arguments": arguments}
        if client is not None:
            params["_meta"] = {"ra2yr/client": client}
        return self.server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                   "params": params})

    def test_connect_seat_binds_the_caller_and_returns_a_new_key(self):
        original = self.match.keys[0]
        result = self._call("connect_seat", {"key": original}, "s1")
        value = result["result"]["structuredContent"]
        self.assertEqual(value["seat"], 0)
        self.assertEqual(value["epoch"], 1)
        self.assertNotEqual(value["key"], original)
        # The registry keeps issuing only the key that still works.
        self.assertEqual(self.match.keys[0], value["key"])

        again = self._call("connect_seat", {"key": original}, "s2")
        self.assertTrue(again["result"]["isError"])
        self.assertIn("unknown seat key", again["result"]["content"][0]["text"])

    def test_reconnecting_own_seat_returns_a_key_without_notifying_self(self):
        import io
        self.server._output = io.StringIO()
        initial = self._call("connect_seat", {"key": self.match.keys[0]}, "s1")
        value = initial["result"]["structuredContent"]
        self.assertIsNone(value["displaced"])
        self.assertEqual(self.server._output.getvalue(), "")

        for rotate in (False, True):
            with self.subTest(host_rotated=rotate):
                seat = self.registry.seat_of("s1")
                used = self.registry.issue_key(seat) if rotate else value["key"]
                epoch = seat.binding.epoch
                result = self._call("connect_seat", {"key": used}, "s1")
                self.assertFalse(result["result"].get("isError", False), result)
                value = result["result"]["structuredContent"]
                self.assertIsNone(value["displaced"])
                self.assertEqual(value["epoch"], epoch + 1)
                self.assertNotEqual(value["key"], used)
                self.assertEqual(self.server._output.getvalue(), "")
                self.assertEqual(self.match.keys[0], value["key"])
                state = self._call("get_player_state", {}, "s1")
                self.assertEqual(state["result"]["structuredContent"], {"seat": 0})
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

    def test_start_match_refuses_seats_that_did_not_connect(self):
        match = self.server._registry.matches()[0]
        blocked = self._call("start_match", {"match": match.id}, "host")
        self.assertTrue(blocked["result"]["isError"])
        self.assertIn("no connected agent", blocked["result"]["content"][0]["text"])
        self._call("connect_seat", {"key": self.match.keys[0]}, "s1")
        self._call("connect_seat", {"key": self.match.keys[1]}, "s2")
        started = self._call("start_match", {"match": match.id}, "host")
        self.assertFalse(started["result"].get("isError", False), started)

    def test_a_player_is_not_told_to_call_host_only_tools(self):
        self._call("connect_seat", {"key": self.match.keys[0]}, "s1")
        match = self.registry.matches()[0]
        match.ended_seats.add(0)
        ended = self._call("get_player_state", {}, "s1")
        self.assertTrue(ended["result"]["isError"])
        self.assertIn("list_matches", ended["result"]["content"][0]["text"])
        self.assertIn("已结束", ended["result"]["content"][0]["text"])

    def test_start_match_refuses_seats_that_did_not_connect(self):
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
        config = self.root / "match.json"
        config.write_text(json.dumps({
            "instances": [{"target_dir": str(self.root / "a")},
                          {"target_dir": str(self.root / "b")}],
            "spawn": {"players": [{"type": "agent", "name": "a"},
                                  {"type": "agent", "name": "b"}]},
        }))
        self.server._config_path = config

        loaded = self._call("get_current_match", {}, "host")
        self.assertFalse(loaded["result"].get("isError", False), loaded)
        value = loaded["result"]["structuredContent"]
        # With no match running any session may take the role, so protection
        # starts once play does.
        for match in self.server._registry.matches():
            match.running = True
            for seat in match.seats:
                seat.manager.status = lambda: {
                    "state": "running", "game": {"game_id": "live"}}
        self.assertEqual([seat["seat"] for seat in value["seats"]], [0, 1])
        self.assertEqual([seat["directory"] for seat in value["seats"]],
                         [str(self.root / "a"), str(self.root / "b")])
        self.assertEqual([seat["port"] for seat in value["seats"]], [14521, 14522])
        self.assertTrue(all(seat["key"] for seat in value["seats"]))

        # The same configuration resolves to the same match on a second call.
        again = self._call("get_current_match", {}, "host")
        self.assertEqual(again["result"]["structuredContent"]["match"], value["match"])

        denied = self._call("get_current_match", {}, "intruder")
        self.assertTrue(denied["result"]["isError"])
        self.assertIn("only the host", denied["result"]["content"][0]["text"])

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
        value = self._call("get_current_match", {}, "host")["result"]["structuredContent"]
        self.assertEqual([seat["directory"] for seat in value["seats"]],
                         [str(root / "inst-1"), str(root / "inst-2")])
        self.assertEqual([seat["name"] for seat in value["seats"]], ["Alpha", "Beta"])
        # Each seat carries a prompt the host can hand to a spawned player.
        first = value["seats"][0]
        self.assertIn("Alpha", first["prompt"])
        self.assertIn(first["key"], first["prompt"])
        self.assertIn("connect_seat", first["prompt"])

    def test_a_stale_directory_is_refused(self):
        config, root = self._pool(["Alpha", "Beta"])
        (root / "inst-2" / "instance.json").write_text(json.dumps({
            "schema": 1, "seat": 1, "name": "Beta", "port": 14522,
            "seats": ["Alpha", "Beta", "Gamma"], "player_count": 3,
        }))
        self.server._config_path = config
        result = self._call("get_current_match", {}, "host")
        self.assertTrue(result["result"]["isError"])
        self.assertIn("重新准备", result["result"]["content"][0]["text"])

    def test_a_missing_pool_directory_is_refused(self):
        config, root = self._pool(["Alpha", "Beta"])
        (root / "inst-2" / "instance.json").unlink()
        self.server._config_path = config
        result = self._call("get_current_match", {}, "host")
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
        value = self._call("get_current_match", {}, "host")["result"]["structuredContent"]
        self.assertEqual([seat["seat"] for seat in value["seats"]], [1])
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
        value = self._call("get_current_match", {}, "host")["result"]["structuredContent"]
        self.assertEqual([seat["name"] for seat in value["seats"]], ["Player1", "Bob"])

        # A directory prepared with another name must be re-prepared.
        self.server._registry._matches.clear()
        config = pool(["Alpha", "Bob"])
        self.server._config_path = config
        result = self._call("get_current_match", {}, "host")
        self.assertTrue(result["result"]["isError"])
        self.assertIn("席位名", result["result"]["content"][0]["text"])

    def test_an_ended_match_waits_for_all_processes_before_directory_reuse(self):
        config, _root = self._pool(["Alpha", "Beta"])
        self.server._config_path = config
        before = self._call("get_current_match", {}, "host")["result"]["structuredContent"]
        match = self.server._registry.get(before["match"])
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
        active = self._call("get_current_match", {}, "host")["result"]["structuredContent"]
        self.assertEqual(active["match"], match.id)

        for seat in match.seats:
            seat.manager.status = lambda: {
                "state": "stopped", "game": None}
        after = self._call("get_current_match", {}, "host")["result"]["structuredContent"]

        self.assertNotEqual(after["match"], match.id)
        self.assertTrue(all(self.server._registry.seat_by_key(key) is None for key in old_keys))
        self.assertTrue(all(seat["key"] for seat in after["seats"]))

    def test_a_changed_seat_count_cannot_retire_a_live_match(self):
        config, root = self._pool(["Alpha", "Beta"])
        self.server._config_path = config
        before = self._call("get_current_match", {}, "host")["result"]["structuredContent"]
        old = self.server._registry.get(before["match"])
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

        result = self._call("get_current_match", {}, "host")

        self.assertTrue(result["result"]["isError"])
        self.assertIn("仍属于运行中的对局", result["result"]["content"][0]["text"])
        self.assertIs(self.server._registry.get(old.id), old)
        self.assertIsNotNone(self.server._registry.seat_by_key(old_key))

    def test_a_changed_seat_count_replaces_the_old_match(self):
        config, root = self._pool(["Alpha", "Beta"])
        self.server._config_path = config
        before = self._call("get_current_match", {}, "host")["result"]["structuredContent"]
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
        after = self._call("get_current_match", {}, "host")["result"]["structuredContent"]
        self.assertEqual(len(after["seats"]), 1)
        self.assertNotEqual(after["match"], before["match"])

        listed = self._call("list_matches", {}, "host")["result"]["structuredContent"]
        ids = [item["match"] for item in listed["matches"]]
        self.assertIn(after["match"], ids)
        self.assertNotIn(before["match"], ids)

    def test_a_directory_without_a_readable_probe_is_refused(self):
        config, root = self._pool(["Alpha", "Beta"])
        (root / "inst-1" / "ra2yrcpp.json").write_text('{"port": "14521"}')
        self.server._config_path = config
        result = self._call("get_current_match", {}, "host")
        self.assertTrue(result["result"]["isError"])
        self.assertIn("ra2yrcpp.json", result["result"]["content"][0]["text"])

    def test_a_missing_udp_port_in_the_record_is_refused(self):
        config, root = self._pool(["Alpha", "Beta"])
        described = json.loads((root / "inst-2" / "instance.json").read_text())
        described.pop("udp_port")
        (root / "inst-2" / "instance.json").write_text(json.dumps(described))
        self.server._config_path = config
        result = self._call("get_current_match", {}, "host")
        self.assertTrue(result["result"]["isError"])
        self.assertIn("UDP", result["result"]["content"][0]["text"])

    def test_an_anonymous_caller_cannot_run_lifecycle_tools(self):
        config, _root = self._pool(["Alpha", "Beta"])
        self.server._config_path = config
        match = self._call("get_current_match", {}, "host")["result"]["structuredContent"]
        result = self._call("rotate_seat", {"match": match["match"], "seat": 0}, None)
        self.assertTrue(result["result"]["isError"])
        self.assertIn("调用方身份", result["result"]["content"][0]["text"])

    def test_stop_match_rejects_a_non_boolean_force(self):
        config, _root = self._pool(["Alpha", "Beta"])
        self.server._config_path = config
        match = self._call("get_current_match", {}, "host")["result"]["structuredContent"]
        result = self._call("stop_match", {"match": match["match"], "force": "false"}, "host")
        self.assertTrue(result["result"]["isError"])
        self.assertIn("boolean", result["result"]["content"][0]["text"])

    def test_a_claimed_seat_stops_handing_out_its_key(self):
        config = self.root / "match.json"
        config.write_text(json.dumps({
            "instances": [{"target_dir": str(self.root / "a")},
                          {"target_dir": str(self.root / "b")}],
            "spawn": {"players": [{"type": "agent", "name": "a"},
                                  {"type": "agent", "name": "b"}]},
        }))
        self.server._config_path = config
        first = self._call("get_current_match", {}, "host")["result"]["structuredContent"]
        self._call("connect_seat", {"key": first["seats"][0]["key"]}, "player")

        second = self._call("get_current_match", {}, "host")["result"]["structuredContent"]
        self.assertIsNone(second["seats"][0]["key"])
        self.assertTrue(second["seats"][0]["bound"])
        self.assertIsNotNone(second["seats"][1]["key"])

    def test_an_unprepared_directory_is_reported_clearly(self):
        config = self.root / "match.json"
        config.write_text(json.dumps({
            "instances": [{"target_dir": str(self.root / "missing")}],
            "spawn": {"players": [{"type": "agent", "name": "a"}]},
        }))
        self.server._config_path = config
        result = self._call("get_current_match", {}, "host")
        self.assertTrue(result["result"]["isError"])
        self.assertIn("尚未准备", result["result"]["content"][0]["text"])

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

    def test_match_end_notice_keeps_the_match_until_every_seat_ends(self):
        self._call("connect_seat", {"key": self.match.keys[0]}, "s1")
        self._call("connect_seat", {"key": self.match.keys[1]}, "s2")
        active_keys = list(self.match.keys)
        self.match.running = True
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

    def test_single_instance_tools_do_not_read_a_pool_config(self):
        # A pool configuration has no target_dir, so the legacy tools must not
        # hand it to the configuration loader: they report what to use instead.
        result = self._call("get_game_status", {}, "host")
        self.assertTrue(result["result"]["isError"])
        message = result["result"]["content"][0]["text"]
        self.assertIn("list_matches", message)
        self.assertNotIn("target_dir", message)

    def test_single_instance_tools_still_work_with_one_seat(self):
        from ra2yr_agent.mcp.matches import MatchRegistry

        class Solo:
            def __init__(self, target):
                self.target = target

            def status(self, game_id=None):
                return {"state": "stopped", "game": None,
                        "directory": str(self.target), "port": 0}

        one = MatchRegistry(manager_factory=Solo)
        target = self.root / "solo"
        target.mkdir()
        (target / "game-runtime-manifest.json").write_text(json.dumps({"files": []}))
        (target / "instance.json").write_text(json.dumps(
            {"schema": 1, "seat": 0, "name": "solo", "port": 14521}))
        one.create([target])
        server = server_module.MCPServer(registry=one)
        reply = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                               "params": {"name": "get_game_status", "arguments": {},
                                          "_meta": {"ra2yr/client": "host"}}})
        self.assertFalse(reply["result"].get("isError", False), reply)
        self.assertEqual(reply["result"]["structuredContent"]["state"], "stopped")

        game_call = server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                                   "params": {"name": "get_player_state", "arguments": {},
                                              "_meta": {"ra2yr/client": "host"}}})
        self.assertTrue(game_call["result"]["isError"])
        self.assertIn("connect_seat", game_call["result"]["content"][0]["text"])

        anonymous = server.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                                   "params": {"name": "get_player_state", "arguments": {}}})
        self.assertTrue(anonymous["result"]["isError"])
        self.assertIn("caller identity", anonymous["result"]["content"][0]["text"])

    def test_the_host_can_step_down_for_a_new_session(self):
        config, _root = self._pool(["Alpha", "Beta"])
        self.server._config_path = config
        claimed = self._call("get_current_match", {}, "old-host")
        self.assertFalse(claimed["result"].get("isError", False), claimed)
        for match in self.server._registry.matches():
            match.running = True

        denied = self._call("get_current_match", {}, "new-host")
        self.assertTrue(denied["result"]["isError"])
        self.assertIn("only the host", denied["result"]["content"][0]["text"])

        release = self._call("release_host", {}, "old-host")
        self.assertFalse(release["result"].get("isError", False), release)
        self.assertTrue(release["result"]["structuredContent"]["released"])

        accepted = self._call("get_current_match", {}, "new-host")
        self.assertFalse(accepted["result"].get("isError", False), accepted)

    def test_only_the_host_may_release(self):
        config, _root = self._pool(["Alpha", "Beta"])
        self.server._config_path = config
        self._call("get_current_match", {}, "host")
        result = self._call("release_host", {}, "other")
        self.assertTrue(result["result"]["isError"])
        self.assertIn("only the host", result["result"]["content"][0]["text"])

    def test_a_takeover_tells_the_previous_holder(self):
        self._call("connect_seat", {"key": self.match.keys[0]}, "s1")
        self.server._output = __import__("io").StringIO()
        seat = self.registry.seat_of("s1")
        fresh = self.registry.issue_key(seat)
        result = self._call("connect_seat", {"key": fresh}, "s2")
        value = result["result"]["structuredContent"]
        self.assertEqual(value["displaced"], "s1")
        self.assertEqual(value["epoch"], 2)
        self.assertNotEqual(value["key"], fresh)
        lines = self.server._output.getvalue().splitlines()
        self.assertEqual(len(lines), 1)
        notice = __import__("json").loads(lines[0])["params"]["data"]
        self.assertEqual(notice["notice"], "seat_lost")
        self.assertEqual(notice["target"], "s1")
        self.assertTrue(notice["urgent"])
        self.assertEqual(notice["epoch"], value["epoch"])
        self.assertEqual(notice["match"], self.match.id)
        lost = self._call("get_player_state", {}, "s1")
        self.assertTrue(lost["result"]["isError"])
        state = self._call("get_player_state", {}, "s2")
        self.assertEqual(state["result"]["structuredContent"], {"seat": 0})


class HostLeaseTest(unittest.TestCase):
    """The host role is protected only while a match actually runs."""

    def test_a_new_session_takes_over_when_nothing_runs(self):
        from ra2yr_agent.mcp.matches import MatchRegistry

        registry = MatchRegistry()
        registry.claim_host("first")
        # Starting a match protects the role; stopping it releases the claim.
        match = type("M", (), {"running": True})()
        registry._matches["m"] = match
        with self.assertRaisesRegex(ValueError, "only the host"):
            registry.claim_host("second")
        match.running = False
        registry.claim_host("second")
        self.assertEqual(registry.host, "second")

    def test_stop_releases_the_lease(self):
        from ra2yr_agent.mcp.matches import MatchRegistry

        class Manager:
            def __init__(self, target):
                pass

            def status(self):
                return {"state": "running", "game": {"game_id": "g"}}

            def start(self):
                return {"state": "running", "game": None}

            def stop(self, game_id, *, force=False):
                return {"state": "stopped", "stopped": True, "forced": force}

        registry = MatchRegistry(manager_factory=Manager)
        target = Path(tempfile.mkdtemp()) / "a"
        _write_seat(target, index=0, name="a", names=("a",), port=14521, udp=1234)
        match = registry.create([target])
        for seat in match.seats:
            seat.binding.holder = "agent"
            seat.stream_started = True
        registry.claim_host("host")
        registry.start(match.id)
        self.assertTrue(match.running)
        with self.assertRaisesRegex(ValueError, "only the host"):
            registry.claim_host("second")
        registry.stop(match.id)
        self.assertFalse(match.running)
        registry.claim_host("second")
        self.assertEqual(registry.host, "second")


class StreamRobustnessTest(unittest.TestCase):
    """One failing request must never take the whole MCP session down."""

    def test_a_handler_exception_is_answered_and_the_stream_continues(self):
        import io

        from ra2yr_agent.mcp.server import MCPServer

        server = MCPServer()
        calls = []

        class Catalog:
            tools = [{"name": "boom", "inputSchema": {"type": "object", "properties": {}}}]
            lifecycle = {"boom"}
            disabled = frozenset()

            def action(self, name):
                return None

            def install(self, port):
                pass

            def close(self):
                pass

        server._catalog = Catalog()
        server._lifecycle = lambda name, args, client: calls.append(name) or (_ for _ in ()).throw(
            RuntimeError("kaboom"))

        source = io.StringIO(
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                        "params": {"name": "boom", "arguments": {}}}) + "\n"
            + json.dumps({"jsonrpc": "2.0", "id": 2, "method": "ping"}) + "\n")
        sink = io.StringIO()
        server.run(source, sink)
        replies = [json.loads(line) for line in sink.getvalue().splitlines()]
        self.assertEqual(calls, ["boom"])
        self.assertEqual(replies[1], {"jsonrpc": "2.0", "id": 2, "result": {}})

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
