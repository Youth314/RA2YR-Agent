"""Match registration reads prepared directories and re-attaches connections."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from ra2yr_agent.mcp.matches import MatchError, MatchRegistry, read_instance


def _instance(root: Path, name: str, seat: int, port: int) -> Path:
    target = root / name
    target.mkdir()
    (target / "game-runtime-manifest.json").write_text(json.dumps({"files": []}))
    (target / "instance.json").write_text(json.dumps({
        "schema": 1, "seat": seat, "name": name, "port": port,
        "udp_port": 1234 + seat, "seats": ["a", "b"], "player_count": 2,
    }))
    return target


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
