"""Match registration reads prepared directories and re-attaches connections."""

from __future__ import annotations

import json
import tempfile
import time
import unittest
from pathlib import Path

from ra2yr_agent.mcp.matches import MatchError, MatchRegistry, read_instance
from ra2yr_agent.runtime.instance import GameProcessError
from ra2yr_agent.seat_lease import SeatWriteGate


def _instance(root: Path, name: str, seat: int, port: int,
              match: tuple[str, ...] | None = None) -> Path:
    """One prepared seat; `match` is the seat name order of the whole match."""
    names = match or (name,)
    target = root / name
    target.mkdir()
    (target / "game-runtime-manifest.json").write_text(json.dumps({"files": []}))
    (target / "instance.json").write_text(json.dumps({
        "schema": 1, "seat": seat, "name": name, "port": port,
        "udp_port": 1234 + seat, "seats": list(names), "player_count": len(names),
    }))
    (target / "ra2yrcpp.json").write_text(json.dumps({"port": port}))
    (target / "spawnmap.ini").write_bytes(b"map")
    (target / "libra2yrcpp.dll").write_bytes(b"dll")
    lines = ["[Settings]", f"Name={name}", f"Port={1234 + seat}", "Scenario=spawnmap.ini",
             f"PlayerCount={len(names)}", "Seed=1", "Protocol=0"]
    node = 0
    for position, other in enumerate(names):
        if other == name:
            continue
        node += 1
        lines.extend([f"[Other{node}]", f"Name={other}",
                      f"Port={1234 + position}", "Ip=127.0.0.1"])
    (target / "spawn.ini").write_text("\r\n".join(lines) + "\r\n", encoding="latin-1")
    return target


def _ready(match):
    """Pretend every agent connected: start_match requires it."""
    for seat in match.seats:
        seat.binding.holder = "agent"
        seat.stream_started = True


class FakeManager:
    def __init__(self, target):
        self.target = Path(target)
        self.calls = []

    def status(self):
        self.calls.append("status")
        return {"state": "stopped", "game": None, "directory": str(self.target), "port": 0}


class FakeEngine:
    def __init__(self, seat):
        self.seat = seat
        self.attached = 0
        self.closed = False

    def attach_game(self):
        self.attached += 1
        return {"connection": "ok"}

    def close(self):
        self.closed = True


class MatchRegistryTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.root, ignore_errors=True))
        self.engines = []
        self.managers = []

        def manager(target):
            made = FakeManager(target)
            self.managers.append(made)
            return made

        def engine(seat):
            made = FakeEngine(seat)
            self.engines.append(made)
            return made

        self.registry = MatchRegistry(manager_factory=manager, engine_factory=engine)

    def test_a_match_keeps_seats_in_order_with_their_own_ports(self):
        first = _instance(self.root, "a", 0, 14521)
        second = _instance(self.root, "b", 1, 14522)
        match = self.registry.create([second, first], name="duel")

        self.assertEqual([seat.index for seat in match.seats], [0, 1])
        self.assertEqual([seat.port for seat in match.seats], [14521, 14522])
        self.assertEqual([seat.name for seat in match.seats], ["a", "b"])
        self.assertEqual(self.registry.seats(match.id)[0].target, first)

    def test_duplicate_ports_or_seats_are_refused(self):
        _instance(self.root, "a", 0, 14521)
        _instance(self.root, "b", 1, 14521)
        with self.assertRaisesRegex(MatchError, "share service port"):
            self.registry.create([self.root / "a", self.root / "b"])

        _instance(self.root, "c", 0, 14523)
        with self.assertRaisesRegex(MatchError, "same seat"):
            self.registry.create([self.root / "a", self.root / "c"])

    def test_an_unprepared_directory_is_refused(self):
        empty = self.root / "empty"
        empty.mkdir()
        with self.assertRaisesRegex(MatchError, "instance.json is missing"):
            read_instance(empty)
        (empty / "instance.json").write_text("{}")
        with self.assertRaisesRegex(MatchError, "not a prepared game directory"):
            read_instance(empty)

    def test_legacy_match_info_game_speed_is_normalized_on_read(self):
        target = _instance(self.root, "legacy", 0, 14521)
        path = target / "instance.json"
        record = json.loads(path.read_text())
        record["match_info"] = {"options": {"game_speed": 1}}
        path.write_text(json.dumps(record))
        info = read_instance(target)
        self.assertEqual(info["match_info"]["options"],
                         {"game_speed": 5, "game_speed_raw": 1})

    def test_the_engine_is_created_once_and_reused_after_a_restart(self):
        _instance(self.root, "a", 0, 14521)
        match = self.registry.create([self.root / "a"])
        seat = match.seats[0]

        self.registry.attach(seat)
        self.registry.attach(seat)
        self.assertEqual(len(self.engines), 1)
        self.assertEqual(self.engines[0].attached, 2)

    def test_status_reports_every_match_and_closes_connections(self):
        _instance(self.root, "a", 0, 14521)
        _instance(self.root, "b", 1, 14522)
        self.registry.create([self.root / "a", self.root / "b"])
        report = self.registry.status()
        self.assertEqual(len(report["matches"]), 1)
        self.assertEqual(len(report["matches"][0]["seats"]), 2)

        self.registry.attach(self.registry.seats()[0])
        self.registry.close()
        self.assertTrue(self.engines[0].closed)
        self.assertEqual(self.registry.seats(), [])


if __name__ == "__main__":
    unittest.main()


class BindingTest(unittest.TestCase):
    """A seat key buys exactly one claim; the claim returns a replacement."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.root, ignore_errors=True))
        self.registry = MatchRegistry(manager_factory=FakeManager,
                                      engine_factory=lambda seat: FakeEngine(seat))
        _instance(self.root, "a", 0, 14521)
        _instance(self.root, "b", 1, 14522)
        self.match = self.registry.create([self.root / "a", self.root / "b"])

    def test_a_claim_retires_the_key_it_used(self):
        first = self.match.keys[0]
        seat, fresh, displaced = self.registry.claim(first, "session-1")

        self.assertEqual(seat.index, 0)
        self.assertIsNone(displaced)
        self.assertEqual(seat.binding.holder, "session-1")
        self.assertNotEqual(fresh, first)
        self.assertIsNone(self.registry.seat_by_key(first))
        self.assertIs(self.registry.seat_by_key(fresh), seat)
        self.assertIs(self.registry.seat_of("session-1"), seat)

    def test_a_transfer_displaces_the_previous_holder(self):
        _, first, _ = self.registry.claim(self.match.keys[0], "session-1")
        seat, second, displaced = self.registry.claim(first, "session-2")

        self.assertEqual(displaced, "session-1")
        self.assertEqual(seat.binding.holder, "session-2")
        self.assertIsNone(self.registry.seat_by_key(first))
        self.assertIsNone(self.registry.seat_of("session-1"))
        self.assertIs(self.registry.seat_of("session-2"), seat)
        self.assertIsNotNone(self.registry.seat_by_key(second))
        self.assertEqual(self.registry.displaced("session-1")["reason"], "seat_taken_over")
        self.assertEqual(self.registry.displaced("session-1")["seat_index"], 0)

    def test_reclaiming_own_seat_rotates_the_key_without_displacement(self):
        seat, first, _ = self.registry.claim(self.match.keys[0], "session-1")
        reclaimed, fresh, displaced = self.registry.claim(first, "session-1")

        self.assertIs(reclaimed, seat)
        self.assertIsNone(displaced)
        self.assertEqual(seat.binding.holder, "session-1")
        self.assertNotEqual(fresh, first)
        self.assertIsNone(self.registry.seat_by_key(first))
        self.assertIs(self.registry.seat_by_key(fresh), seat)
        self.assertEqual(self.match.keys[0], fresh)
        with self.assertRaisesRegex(MatchError, "unknown seat key"):
            self.registry.claim(first, "session-2")

    def test_unknown_keys_are_rejected(self):
        with self.assertRaisesRegex(MatchError, "unknown seat key"):
            self.registry.claim("not-a-key", "session-1")
        with self.assertRaisesRegex(MatchError, "caller identity"):
            self.registry.claim(self.match.keys[0], "")

    def test_claiming_another_seat_releases_the_previous_one(self):
        seat_a, _, _ = self.registry.claim(self.match.keys[0], "session-1")
        seat_b, _, _ = self.registry.claim(self.match.keys[1], "session-1")

        self.assertIsNone(seat_a.binding.holder)
        self.assertEqual(seat_b.binding.holder, "session-1")
        self.assertIs(self.registry.seat_of("session-1"), seat_b)

    def test_a_successful_claim_clears_an_earlier_displacement(self):
        _, first, _ = self.registry.claim(self.match.keys[0], "session-1")
        self.registry.claim(first, "session-2")
        self.assertIsNotNone(self.registry.displaced("session-1"))

        self.registry.claim(self.match.keys[1], "session-1")
        self.assertIsNone(self.registry.displaced("session-1"))


class MatchLifecycleTest(unittest.TestCase):
    """One seat failing must not stop the others from starting or stopping."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.root, ignore_errors=True))
        _instance(self.root, "a", 0, 14521, match=("a", "b"))
        _instance(self.root, "b", 1, 14522, match=("a", "b"))

    def test_start_does_not_require_connected_agents(self):
        class Manager:
            def __init__(self, target):
                self.target = target

            def start(self):
                return {"state": "running", "game": None}

            def status(self):
                return {"state": "stopped", "game": None}

        registry = MatchRegistry(manager_factory=Manager)
        match = registry.create([self.root / "a", self.root / "b"])
        result = registry.start(match.id)
        self.assertEqual(result["state"], "running")
        self.assertTrue(result["running"])
        self.assertEqual([seat["process"]["state"] for seat in result["seats"]],
                         ["running", "running"])
        self.assertTrue(all(set(seat) == {"seat", "process"} for seat in result["seats"]))

    def test_status_reports_processes_not_bindings(self):
        class Manager:
            def __init__(self, target):
                self.running = Path(target).name == "a"

            def status(self):
                return ({"state": "running", "game": {"game_id": "g"}}
                        if self.running else {"state": "stopped", "game": None})

        registry = MatchRegistry(manager_factory=Manager)
        match = registry.create([self.root / "a", self.root / "b"])
        status = registry.status(match.id)["matches"][0]
        self.assertEqual(status["state"], "partial")
        self.assertEqual([seat["process"]["state"] for seat in status["seats"]],
                         ["running", "stopped"])
        self.assertEqual(status["seats"][0]["bound"], False)

    def test_start_reports_each_seat_and_survives_one_failure(self):
        class Manager:
            def __init__(self, target):
                self.target = Path(target)
                self.fails = target.name == "b"

            def start(self):
                if self.fails:
                    raise RuntimeError("boom")
                return {"state": "running", "game": None}

            def status(self):
                return {"state": "stopped", "game": None}

        registry = MatchRegistry(manager_factory=Manager)
        match = registry.create([self.root / "a", self.root / "b"])
        _ready(match)
        result = registry.start(match.id)
        states = [seat["process"]["state"] for seat in result["seats"]]
        self.assertEqual(states, ["running", "error"])
        self.assertIn("boom", result["seats"][1]["process"]["message"])

    def test_stop_reports_each_seat_and_survives_one_failure(self):
        class Manager:
            def __init__(self, target):
                self.fails = Path(target).name == "a"

            def status(self):
                return {"state": "running", "game": {"game_id": "g"}}

            def stop(self, game_id, *, force=False):
                if self.fails:
                    raise RuntimeError("boom")
                return {"game_id": game_id, "state": "stopped", "stopped": True, "forced": force}

        registry = MatchRegistry(manager_factory=Manager)
        match = registry.create([self.root / "a", self.root / "b"])
        key = match.keys[0]
        result = registry.stop(match.id, force=True)
        self.assertEqual([seat["state"] for seat in result["seats"]], ["error", "stopped"])
        self.assertTrue(result["seats"][1]["forced"])
        self.assertIs(registry.get(match.id), match)
        self.assertIsNotNone(registry.seat_by_key(key))

    def test_stop_accepts_a_confirmed_exit_during_stop_race(self):
        class Manager:
            def __init__(self, _target):
                self.status_calls = 0

            def status(self):
                self.status_calls += 1
                if self.status_calls == 1:
                    return {"state": "running", "game": {"game_id": "g"}}
                return {"state": "stopped", "game": None}

            def stop(self, game_id, *, force=False):
                raise GameProcessError(f"unknown game_id {game_id}")

        registry = MatchRegistry(manager_factory=Manager)
        match = registry.create([self.root / "a", self.root / "b"])

        result = registry.stop(match.id)

        self.assertEqual([seat["state"] for seat in result["seats"]],
                         ["stopped", "stopped"])
        self.assertEqual(registry.matches(), [])

    def test_a_successful_stop_retires_the_match(self):
        registry = MatchRegistry(manager_factory=FakeManager)
        match = registry.create([self.root / "a", self.root / "b"])
        keys = list(match.keys)

        result = registry.stop(match.id)

        self.assertEqual([seat["state"] for seat in result["seats"]], ["stopped", "stopped"])
        self.assertEqual(registry.matches(), [])
        self.assertEqual(match.keys, [])
        self.assertTrue(all(registry.seat_by_key(key) is None for key in keys))

    def test_stop_keeps_credentials_when_process_status_is_unknown(self):
        registry = MatchRegistry(manager_factory=FakeManager)
        match = registry.create([self.root / "a", self.root / "b"])
        keys = list(match.keys)
        match.running = True
        for seat in match.seats:
            seat.manager.status = lambda: {"state": "unknown", "game": None}

        result = registry.stop(match.id)

        self.assertEqual([seat["state"] for seat in result["seats"]], ["error", "error"])
        self.assertIs(registry.get(match.id), match)
        self.assertTrue(match.running)
        self.assertTrue(all(registry.seat_by_key(key) is not None for key in keys))

    def test_end_notifications_retire_only_after_every_seat(self):
        registry = MatchRegistry(manager_factory=FakeManager)
        match = registry.create([self.root / "a", self.root / "b"])
        first_key = match.keys[0]
        second_key = match.keys[1]
        registry.claim(first_key, "session-a")
        registry.claim(second_key, "session-b")
        current_keys = list(match.keys)
        match.running = True

        self.assertFalse(registry.mark_ended(match.seats[0]))
        self.assertIs(registry.get(match.id), match)
        self.assertTrue(match.running)
        self.assertIs(registry.seat_of("session-a"), match.seats[0])
        self.assertIsNotNone(registry.seat_by_key(match.keys[0]))

        self.assertTrue(registry.mark_ended(match.seats[1]))
        self.assertEqual(registry.matches(), [])
        self.assertEqual(match.keys, [])
        self.assertEqual(match.ended_seats, set())
        self.assertIsNone(registry.seat_of("session-a"))
        self.assertIsNone(registry.seat_of("session-b"))
        self.assertTrue(all(registry.seat_by_key(key) is None for key in current_keys))
        self.assertTrue(all(registry.seat_by_key(key) is None
                            for key in (first_key, second_key)))
        self.assertTrue(all(seat.binding.holder is None and not seat.binding.key_hash
                            and not seat.binding.revoked
                            and not seat.binding.acquired_at for seat in match.seats))


class SeatWriteGateLifecycleTests(unittest.TestCase):
    """The per-seat write gate is created with the seat and closed by retire."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.root, ignore_errors=True))
        _instance(self.root, "a", 0, 14521)

    def test_a_seat_owns_a_write_gate(self):
        registry = MatchRegistry(manager_factory=lambda target: None)
        match = registry.create([self.root / "a"])
        gate = match.seats[0].write_gate
        self.assertIsInstance(gate, SeatWriteGate)
        self.assertFalse(gate.snapshot()["closed"])
        gate.acquire("run:x")
        self.assertEqual(gate.snapshot()["owner"], "run:x")

    def test_retire_closes_each_seats_gate(self):
        registry = MatchRegistry(manager_factory=lambda target: None)
        match = registry.create([self.root / "a"])
        gate = match.seats[0].write_gate
        gate.acquire("run:x")
        registry.retire(match)
        self.assertTrue(gate.snapshot()["closed"])
        self.assertEqual(gate.snapshot()["owner"], "run:x")
        gate.release_all("run:x")
        with self.assertRaises(Exception):
            gate.acquire("run:y")

    def test_stop_with_uncertain_processes_keeps_the_gate_open(self):
        class UnknownManager(FakeManager):
            def status(self):
                return {"state": "unknown", "game": None}

        registry = MatchRegistry(manager_factory=UnknownManager)
        match = registry.create([self.root / "a"])
        match.running = True
        gate = match.seats[0].write_gate
        result = registry.stop(match.id)
        self.assertEqual(result["seats"][0]["state"], "error")
        self.assertIs(registry.get(match.id), match)
        self.assertFalse(gate.snapshot()["closed"])

    def test_replacing_a_match_creates_a_fresh_gate(self):
        registry = MatchRegistry(manager_factory=lambda target: None)
        old = registry.create([self.root / "a"])
        old_gate = old.seats[0].write_gate
        registry.retire(old)
        new = registry.create([self.root / "a"])
        self.assertIsNot(new.seats[0].write_gate, old_gate)
        self.assertTrue(old_gate.snapshot()["closed"])
        self.assertFalse(new.seats[0].write_gate.snapshot()["closed"])


class KeyLifecycleTest(unittest.TestCase):
    """The plaintext keys a host hands out always open a live seat."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.root, ignore_errors=True))
        _instance(self.root, "a", 0, 14521)

    def test_claim_updates_the_handed_out_key(self):
        registry = MatchRegistry(manager_factory=lambda target: None)
        match = registry.create([self.root / "a"])
        stale = match.key_of(match.seats[0])
        registry.claim(stale, "session-a")
        fresh = match.key_of(match.seats[0])
        self.assertNotEqual(stale, fresh)
        self.assertIs(registry.seat_by_key(fresh), match.seats[0])
        self.assertIsNone(registry.seat_by_key(stale))

    def test_a_retired_match_releases_its_directories(self):
        registry = MatchRegistry(manager_factory=lambda target: None)
        match = registry.create([self.root / "a"])
        key = match.key_of(match.seats[0])
        registry.retire(match)
        self.assertEqual(registry.matches(), [])
        self.assertIsNone(registry.seat_by_key(key))
        again = registry.create([self.root / "a"])
        self.assertEqual(len(again.seats), 1)

    def test_refresh_picks_up_a_rewritten_description(self):
        registry = MatchRegistry(manager_factory=lambda target: None)
        match = registry.create([self.root / "a"])
        (self.root / "a" / "instance.json").write_text(json.dumps({
            "schema": 1, "seat": 0, "name": "Renamed", "port": 15000,
            "udp_port": 1234, "seats": ["a"], "player_count": 1,
        }))
        self.assertTrue(registry.refresh(match))
        self.assertEqual(match.seats[0].name, "Renamed")
        self.assertEqual(match.seats[0].port, 15000)

    def test_reconcile_reports_a_configuration_change_without_mutating_keys(self):
        manifest = self.root / "a" / "game-runtime-manifest.json"
        manifest.write_text(json.dumps({
            "files": [], "prepare_state": {"fingerprint": "old"}}))
        registry = MatchRegistry(manager_factory=lambda target: None)
        match = registry.create([self.root / "a"])
        key = match.keys[0]
        manifest.write_text(json.dumps({
            "files": [], "prepare_state": {"fingerprint": "new"}}))
        change = registry.reconcile(match)
        self.assertTrue(change.changed)
        self.assertTrue(change.configuration)
        self.assertEqual(match.keys, [key])

    def test_reconcile_keeps_keys_when_only_the_seat_port_moves(self):
        registry = MatchRegistry(manager_factory=lambda target: None)
        match = registry.create([self.root / "a"])
        key = match.keys[0]
        instance = self.root / "a" / "instance.json"
        data = json.loads(instance.read_text())
        data["port"] = 15000
        instance.write_text(json.dumps(data))
        change = registry.reconcile(match)
        self.assertTrue(change.changed)
        self.assertTrue(change.seats)
        self.assertFalse(change.configuration)
        self.assertEqual(match.seats[0].port, 15000)
        self.assertEqual(match.keys, [key])

    def test_a_modified_generated_file_is_refused_at_registration(self):
        manifest = self.root / "a" / "game-runtime-manifest.json"
        manifest.write_text(json.dumps({
            "files": [{"file": "spawn.ini", "sha256": "0" * 64}]}))
        registry = MatchRegistry(manager_factory=lambda target: None)
        with self.assertRaisesRegex(MatchError, "modified after preparation"):
            registry.create([self.root / "a"])

    def test_reconcile_reports_a_player_list_change_as_configuration(self):
        registry = MatchRegistry(manager_factory=lambda target: None)
        match = registry.create([self.root / "a"])
        instance = self.root / "a" / "instance.json"
        data = json.loads(instance.read_text())
        data["seats"] = ["a", "b"]
        data["player_count"] = 2
        instance.write_text(json.dumps(data))
        change = registry.reconcile(match)
        self.assertTrue(change.configuration)
        self.assertEqual(len(match.seats), 1)


class ConcurrentStartTest(unittest.TestCase):
    """Seats launch together: one boot wait must not delay the next window."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.root, ignore_errors=True))
        for index, name in enumerate(("a", "b", "c")):
            _instance(self.root, name, index, 14521 + index, match=("a", "b", "c"))

    def test_all_seats_start_before_any_waits(self):
        barrier = __import__("threading").Barrier(3, timeout=2)

        class Manager:
            def __init__(self, target):
                self.target = target

            def start(self):
                # Serial launching would time the barrier out.
                barrier.wait()
                return {"state": "running", "game": None}

            def status(self):
                return {"state": "stopped", "game": None}

        registry = MatchRegistry(manager_factory=Manager)
        match = registry.create([self.root / "a", self.root / "b", self.root / "c"])
        _ready(match)
        result = registry.start(match.id)
        self.assertEqual([seat["process"]["state"] for seat in result["seats"]],
                         ["running", "running", "running"])

    def test_one_failed_launch_does_not_cancel_the_others(self):
        class Manager:
            def __init__(self, target):
                self.fails = Path(target).name == "b"

            def start(self):
                if self.fails:
                    raise RuntimeError("boom")
                return {"state": "running", "game": None}

            def status(self):
                return {"state": "stopped", "game": None}

        registry = MatchRegistry(manager_factory=Manager)
        match = registry.create([self.root / "a", self.root / "b", self.root / "c"])
        _ready(match)
        result = registry.start(match.id)
        self.assertEqual([seat["process"]["state"] for seat in result["seats"]],
                         ["running", "error", "running"])


class MonitorIntegrationTest(unittest.TestCase):
    """Registry status reads the shared monitor and lifecycle controls it."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.root, ignore_errors=True))
        _instance(self.root, "a", 0, 14521)

    def test_list_status_reflects_a_process_change_after_refresh(self):
        class Manager:
            def __init__(self, target):
                self.target = Path(target)
                self.running = False

            def status(self):
                return ({"state": "running", "game": {"game_id": "g"},
                         "directory": str(self.target), "port": 14521}
                        if self.running else
                        {"state": "stopped", "game": None,
                         "directory": str(self.target), "port": 14521})

        registry = MatchRegistry(manager_factory=Manager, monitor_interval_s=0.05)
        self.addCleanup(registry.close)
        match = registry.create([self.root / "a"])
        seat = match.seats[0]
        first = registry.list_status()[0]["seats"][0]["process"]
        self.assertEqual(first["state"], "stopped")
        self.assertNotIn("since", first)
        self.assertNotIn("checked_at", first)

        seat.manager.running = True
        registry.monitor.refresh(seat)
        second = registry.list_status()[0]["seats"][0]["process"]
        self.assertEqual(second["state"], "running")
        self.assertEqual(second["game"], {"game_id": "g"})

    def test_the_monitor_thread_picks_up_a_change_for_list_status(self):
        class Manager:
            def __init__(self, target):
                self.target = Path(target)
                self.running = False

            def status(self):
                return ({"state": "running", "game": {"game_id": "g"},
                         "directory": str(self.target), "port": 14521}
                        if self.running else
                        {"state": "stopped", "game": None,
                         "directory": str(self.target), "port": 14521})

        registry = MatchRegistry(manager_factory=Manager, monitor_interval_s=0.02)
        self.addCleanup(registry.close)
        match = registry.create([self.root / "a"])
        match.seats[0].manager.running = True
        deadline = time.monotonic() + 2
        state = None
        while time.monotonic() < deadline:
            state = registry.list_status()[0]["seats"][0]["process"]["state"]
            if state == "running":
                break
            time.sleep(0.01)
        self.assertEqual(state, "running")

    def test_retire_forgets_the_seat_from_the_monitor(self):
        class Manager(FakeManager):
            def __init__(self, target):
                super().__init__(target)
                self.state = "stopped"

            def status(self):
                self.calls.append("status")
                return {"state": self.state, "game": None,
                        "directory": str(self.target), "port": 14521}

        registry = MatchRegistry(manager_factory=Manager, monitor_interval_s=60.0)
        self.addCleanup(registry.close)
        match = registry.create([self.root / "a"])
        seat = match.seats[0]
        registry.monitor.close()
        registry.monitor.refresh(seat)
        self.assertIn(id(seat), registry.monitor._cache)
        seat.manager.state = "running"

        registry.retire(match)

        self.assertNotIn(id(seat), registry.monitor._cache)
        self.assertEqual(registry.monitor.status(seat)["state"], "running")

    def test_close_stops_the_monitor_thread_and_is_idempotent(self):
        registry = MatchRegistry(manager_factory=FakeManager)
        registry.create([self.root / "a"])
        monitor = registry.monitor
        self.assertIsNotNone(monitor._thread)
        self.assertTrue(monitor._thread.is_alive())

        registry.close()
        self.assertFalse(monitor._thread.is_alive())
        self.assertEqual(registry.seats(), [])
        registry.close()
        self.assertFalse(monitor._thread.is_alive())
