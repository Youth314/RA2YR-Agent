"""Handoff records: one identity per running process, reusable after a restart."""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from ra2yr_agent.mcp.matches import MatchRegistry
from ra2yr_agent.runtime import handoff
from ra2yr_agent.runtime.instance import GameProcessError
from ra2yr_agent.runtime.manager import GameProcessManager


def _record(**overrides):
    data = {
        "schema": 1,
        "match_id": "match-" + "a" * 32,
        "seat_id": "seat-0123456789ab",
        "seat_index": 0,
        "pid": 100,
        "start_time": "2026-11-10T00:00:00Z",
        "port": 14521,
        "host": "127.0.0.1",
        "status": "ready",
    }
    data.update(overrides)
    return data


class HandoffFileTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.root, ignore_errors=True))

    def test_roundtrip_is_atomic_and_leaves_no_temporary(self):
        handoff.write(self.root, _record())
        self.assertEqual(handoff.read(self.root), _record())
        self.assertEqual([item.name for item in self.root.glob("*.tmp")], [])

    def test_concurrent_writes_never_collide_on_the_temporary(self):
        errors = []

        def writer():
            try:
                for _ in range(25):
                    handoff.write(self.root, _record())
            except Exception as exc:  # noqa: BLE001 - reported below
                errors.append(exc)

        threads = [threading.Thread(target=writer) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(5)
        self.assertEqual(errors, [])
        self.assertEqual(handoff.read(self.root), _record())
        self.assertEqual([item.name for item in self.root.glob("*.tmp")], [])

    def test_a_malformed_record_is_refused(self):
        (self.root / handoff.HANDOFF_NAME).write_text(json.dumps({"schema": 1}))
        with self.assertRaises(GameProcessError):
            handoff.read(self.root)

    def test_an_unknown_schema_is_refused(self):
        with self.assertRaises(GameProcessError):
            handoff.write(self.root, _record(schema=2))

    def test_a_stopped_record_is_not_live(self):
        handoff.write(self.root, _record(status="stopped"))
        self.assertIsNone(handoff.live(self.root))

    def test_live_matches_pid_and_creation_time(self):
        handoff.write(self.root, _record())
        with mock.patch.object(handoff, "target_directory", return_value=(self.root, "game.exe")), \
                mock.patch.object(handoff.process, "instance_processes",
                                  return_value=[(100, "2026-11-10T00:00:00Z")]):
            self.assertEqual(handoff.live(self.root)["seat_id"], "seat-0123456789ab")
        with mock.patch.object(handoff, "target_directory", return_value=(self.root, "game.exe")), \
                mock.patch.object(handoff.process, "instance_processes",
                                  return_value=[(100, "different")]):
            self.assertIsNone(handoff.live(self.root))


class ManagerIdentityTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.root, ignore_errors=True))
        self.manager = GameProcessManager(target=self.root)
        self.manager.match_id = "match-" + "b" * 32
        self.manager.seat_index = 2

    def test_same_process_keeps_its_identity_across_status_updates(self):
        self.manager._write_handoff(self.root, pid=100, start_time="t1", port=14521,
                                    status="starting")
        first = handoff.read(self.root)
        self.manager._write_handoff(self.root, pid=100, start_time="t1", port=14521,
                                    status="ready")
        second = handoff.read(self.root)
        self.assertEqual(first["seat_id"], second["seat_id"])
        self.assertEqual(first["match_id"], second["match_id"])
        self.assertEqual(second["status"], "ready")
        self.assertEqual(second["seat_index"], 2)

    def test_a_new_process_gets_a_new_seat_id(self):
        self.manager._write_handoff(self.root, pid=100, start_time="t1", port=14521,
                                    status="ready")
        first = handoff.read(self.root)
        self.manager._write_handoff(self.root, pid=200, start_time="t2", port=14521,
                                    status="ready")
        second = handoff.read(self.root)
        self.assertNotEqual(first["seat_id"], second["seat_id"])
        self.assertEqual(first["match_id"], second["match_id"])


class RegistryAdoptionTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.root, ignore_errors=True))

    def _directory(self, name="a", seat=0, port=14521):
        from tests.test_matches import FakeManager, _instance

        directory = _instance(self.root, name, seat, port)
        managers = []

        def factory(target):
            made = FakeManager(target)
            managers.append(made)
            return made

        return directory, managers, factory

    def test_a_live_handoff_is_reused_as_the_match_identity(self):
        directory, managers, factory = self._directory()
        record = _record(match_id="match-" + "c" * 32, seat_id="seat-ffeeddccbbaa")
        registry = MatchRegistry(manager_factory=factory, engine_factory=lambda seat: None)
        with mock.patch("ra2yr_agent.mcp.matches.handoff.live", return_value=record):
            match = registry.create([directory])
        self.assertEqual(match.id, "match-" + "c" * 32)
        self.assertEqual(managers[0].match_id, match.id)
        self.assertEqual(managers[0].seat_id, "seat-ffeeddccbbaa")
        self.assertEqual(match.seats[0].to_dict()["seat_id"], "seat-ffeeddccbbaa")

    def test_without_a_live_handoff_a_new_match_is_created(self):
        directory, managers, factory = self._directory()
        registry = MatchRegistry(manager_factory=factory, engine_factory=lambda seat: None)
        with mock.patch("ra2yr_agent.mcp.matches.handoff.live", return_value=None):
            match = registry.create([directory])
        self.assertTrue(match.id.startswith("match-"))
        self.assertEqual(managers[0].match_id, match.id)
        self.assertNotIn("seat_id", match.seats[0].to_dict())


if __name__ == "__main__":
    unittest.main()
