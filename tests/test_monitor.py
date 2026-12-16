"""The seat monitor owns process state: polling, transitions and control."""

from __future__ import annotations

import copy
import time
import unittest

from ra2yr_agent.mcp.monitor import SeatMonitor
from ra2yr_agent.runtime import GameProcessError


class FakeManager:
    def __init__(self, status=None):
        self.status_value = status or {
            "state": "stopped", "game": None,
            "directory": "/seats/a", "port": 14521}
        self.error = None
        self.status_calls = 0
        self.started = 0
        self.stopped = []

    def status(self):
        self.status_calls += 1
        if self.error is not None:
            raise self.error
        return copy.deepcopy(self.status_value)

    def start(self):
        self.started += 1
        self.status_value = {
            "state": "running", "game": {"game_id": "g1"},
            "directory": "/seats/a", "port": 14521}
        return {"state": "running", "game": {"game_id": "g1"}}

    def stop(self, game_id, *, force=False):
        self.stopped.append((game_id, force))
        self.status_value = {
            "state": "stopped", "game": None,
            "directory": "/seats/a", "port": 14521}
        return {"game_id": game_id, "state": "stopped", "forced": force}


class Seat:
    def __init__(self, manager, name="a"):
        self.name = name
        self.manager = manager


class FakeRegistry:
    def __init__(self, seats=()):
        self.seat_list = list(seats)
        self.fail = None
        self.seats_calls = 0

    def seats(self):
        self.seats_calls += 1
        if self.fail is not None:
            raise self.fail
        return list(self.seat_list)


class MonitorTransitionTest(unittest.TestCase):
    def setUp(self):
        self.manager = FakeManager()
        self.seat = Seat(self.manager)
        self.registry = FakeRegistry([self.seat])
        self.monitor = SeatMonitor(self.registry)

    def test_a_change_notifies_with_old_and_new_and_updates_since(self):
        seen = []
        self.monitor.subscribe(lambda seat, old, new: seen.append((seat, old, new)))
        first = self.monitor.refresh(self.seat)
        self.assertEqual(first["state"], "stopped")
        self.assertEqual(seen[0][1], None)
        self.assertEqual(seen[0][2]["state"], "stopped")
        self.assertEqual(seen[0][0], self.seat)

        first_since = self.monitor.status(self.seat)["since"]
        time.sleep(0.01)
        self.manager.status_value = {
            "state": "running", "game": {"game_id": "g1"},
            "directory": "/seats/a", "port": 14521}
        self.monitor.refresh(self.seat)

        self.assertEqual(len(seen), 2)
        old, new = seen[1][1], seen[1][2]
        self.assertEqual(old["state"], "stopped")
        self.assertEqual(new["state"], "running")
        self.assertNotIn("since", new)
        current = self.monitor.status(self.seat)
        self.assertGreater(current["since"], first_since)
        self.assertGreater(current["checked_at"], current["since"] - 1)

    def test_an_unchanged_status_does_not_notify(self):
        seen = []
        self.monitor.subscribe(lambda seat, old, new: seen.append((old, new)))
        self.monitor.refresh(self.seat)
        self.monitor.refresh(self.seat)
        self.monitor.refresh(self.seat)
        self.assertEqual(len(seen), 1)
        self.assertEqual(self.monitor.status(self.seat)["state"], "stopped")

    def test_unsubscribe_stops_notifications(self):
        seen = []

        def listener(seat, old, new):
            seen.append(new["state"])

        unsubscribe = self.monitor.subscribe(listener)
        self.monitor.refresh(self.seat)
        unsubscribe()
        self.manager.status_value = {
            "state": "running", "game": {"game_id": "g1"},
            "directory": "/seats/a", "port": 14521}
        self.monitor.refresh(self.seat)
        unsubscribe()
        self.assertEqual(seen, ["stopped"])

    def test_a_raising_manager_becomes_an_error_status_and_recovers(self):
        self.manager.error = RuntimeError("boom")
        first = self.monitor.refresh(self.seat)
        self.assertEqual(first["state"], "error")
        self.assertIsNone(first["game"])
        self.assertEqual(first["message"], "RuntimeError: boom")
        self.monitor.subscribe(lambda seat, old, new: None)
        self.manager.error = None

        seen = []
        self.monitor.subscribe(lambda seat, old, new: seen.append((old, new)))
        self.monitor.refresh(self.seat)
        self.assertEqual(seen[0][0]["state"], "error")
        self.assertEqual(seen[0][1]["state"], "stopped")

    def test_listener_exceptions_are_swallowed(self):
        def broken(seat, old, new):
            raise RuntimeError("listener failed")

        self.monitor.subscribe(broken)
        with self.assertLogs("ra2yr_agent.mcp.monitor", level="ERROR"):
            result = self.monitor.refresh(self.seat)
        self.assertEqual(result["state"], "stopped")
        self.assertEqual(self.monitor.status(self.seat)["state"], "stopped")

    def test_refresh_polls_again_and_forget_drops_the_cache(self):
        self.monitor.refresh(self.seat)
        calls = self.manager.status_calls
        self.monitor.refresh(self.seat)
        self.assertEqual(self.manager.status_calls, calls + 1)

        self.monitor.forget(self.seat)
        self.monitor.forget(self.seat)
        # status() refreshes an unknown seat again, then reuses its entry.
        self.monitor.status(self.seat)
        self.assertEqual(self.manager.status_calls, calls + 2)
        self.monitor.status(self.seat)
        self.assertEqual(self.manager.status_calls, calls + 2)


class MonitorControlTest(unittest.TestCase):
    def setUp(self):
        self.manager = FakeManager()
        self.seat = Seat(self.manager)
        self.monitor = SeatMonitor(FakeRegistry([self.seat]))

    def test_start_seat_starts_the_manager_and_caches_the_new_status(self):
        self.monitor.refresh(self.seat)
        outcome = self.monitor.start_seat(self.seat)
        self.assertEqual(outcome["state"], "running")
        self.assertEqual(self.manager.started, 1)
        status = self.monitor.status(self.seat)
        self.assertEqual(status["state"], "running")
        self.assertEqual(status["game"], {"game_id": "g1"})

    def test_stop_seat_passes_the_game_and_force_and_caches_stopped(self):
        self.monitor.start_seat(self.seat)
        outcome = self.monitor.stop_seat(self.seat, force=True)
        self.assertEqual(self.manager.stopped, [("g1", True)])
        self.assertEqual(outcome["forced"], True)
        status = self.monitor.status(self.seat)
        self.assertEqual(status["state"], "stopped")
        self.assertIsNone(status["game"])

    def test_stop_seat_without_a_game_reports_stopped_without_calling_manager(self):
        result = self.monitor.stop_seat(self.seat)
        self.assertEqual(result, {"state": "stopped"})
        self.assertEqual(self.manager.stopped, [])

    def test_stop_seat_accepts_a_confirmed_exit_during_the_stop_race(self):
        self.monitor.start_seat(self.seat)

        def stop(game_id, *, force=False):
            raise GameProcessError(f"unknown game_id {game_id}")

        def status():
            self.manager.status_value = {
                "state": "stopped", "game": None,
                "directory": "/seats/a", "port": 14521}
            return FakeManager.status(self.manager)

        self.manager.stop = stop
        self.manager.status = status
        result = self.monitor.stop_seat(self.seat)
        self.assertEqual(result, {"state": "stopped"})
        self.assertEqual(self.monitor.status(self.seat)["state"], "stopped")


class MonitorThreadTest(unittest.TestCase):
    def test_start_polls_once_and_close_stops_the_thread(self):
        manager = FakeManager()
        seat = Seat(manager)
        monitor = SeatMonitor(FakeRegistry([seat]), interval_s=0.01)
        self.assertFalse(monitor.closed)
        monitor.start()
        monitor.start()
        deadline = time.monotonic() + 2
        while manager.status_calls == 0 and time.monotonic() < deadline:
            time.sleep(0.005)
        self.assertGreaterEqual(manager.status_calls, 1)
        self.assertTrue(monitor._thread.is_alive())

        monitor.close()
        self.assertTrue(monitor.closed)
        self.assertFalse(monitor._thread.is_alive())
        monitor.close()
        self.assertTrue(monitor.closed)

    def test_a_failing_registry_iteration_is_survived(self):
        manager = FakeManager()
        seat = Seat(manager)
        registry = FakeRegistry([seat])
        original = registry.seats
        calls = {"count": 0}

        def flaky():
            calls["count"] += 1
            if calls["count"] == 1:
                raise RuntimeError("no registry")
            return original()

        registry.seats = flaky
        monitor = SeatMonitor(registry, interval_s=0.01)
        with self.assertLogs("ra2yr_agent.mcp.monitor", level="ERROR"):
            monitor.start()
            try:
                deadline = time.monotonic() + 2
                while manager.status_calls == 0 and time.monotonic() < deadline:
                    time.sleep(0.005)
                self.assertTrue(monitor._thread.is_alive())
            finally:
                monitor.close()
        self.assertGreaterEqual(manager.status_calls, 1)
        self.assertFalse(monitor._thread.is_alive())


if __name__ == "__main__":
    unittest.main()
