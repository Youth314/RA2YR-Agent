"""Event callbacks: matching, latest-wins, dispatch, timeouts and lifecycle."""

from __future__ import annotations

import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from ra2yr_agent.mcp.callbacks import (CALLBACK_MAX_TIMEOUT_S, CallbackRegistry)
from ra2yr_agent.mcp.game_python import RunLimitError

from tests.test_game_python import FakePort


class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.workspace = Path(self.tmp.name)
        (self.workspace / "cb.py").write_text("print('cb')\n")
        self.started = []
        self.finished = threading.Event()

        def start_run(client, name, file, workspace, event, timeout_s):
            self.started.append({"client": client, "name": name,
                                 "file": file, "workspace": workspace,
                                 "event": event, "timeout_s": timeout_s})
            return f"run-{len(self.started)}"

        self.registry = CallbackRegistry(start_run)
        self.addCleanup(self.registry.close)

    def wait_started(self, count, timeout=2.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if len(self.started) >= count:
                return
            time.sleep(0.01)
        self.fail(f"only {len(self.started)} callbacks started")

    def fire(self, frame, name="unit_ready", **data):
        self.registry.handle("s1", {"event": name, "frame": frame,
                                    "data": data, "interrupt": False})

    def test_registration_validates_file_and_clamps_timeout(self):
        with self.assertRaises(ValueError):
            self.registry.register("s1", name="", file="cb.py",
                                   workspace=self.workspace)
        with self.assertRaises(ValueError):
            self.registry.register("s1", name="c", file="../cb.py",
                                   workspace=self.workspace)
        with self.assertRaises(ValueError):
            self.registry.register("s1", name="c", file="missing.py",
                                   workspace=self.workspace)
        spec = self.registry.register("s1", name="c", file="cb.py",
                                      workspace=self.workspace,
                                      timeout_s=10_000)
        self.assertEqual(spec["timeout_s"], CALLBACK_MAX_TIMEOUT_S)
        self.assertEqual(spec["file"], "cb.py")
        self.assertTrue(self.registry.unregister("s1", "c")["removed"])
        self.assertFalse(self.registry.unregister("s1", "c")["removed"])

    def test_latest_wins_and_one_pending_event_per_callback(self):
        self.registry.register("s1", name="c", file="cb.py",
                               workspace=self.workspace)
        self.fire(1)
        self.wait_started(1)
        # Wait until the start call has returned and the callback is running.
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            if self.registry.last("s1", "c")["last"]["status"] == "running":
                break
            time.sleep(0.01)
        self.fire(2)
        self.fire(3)
        row = self.registry.list("s1")[0]
        self.assertTrue(row["running"])
        self.assertTrue(row["pending"])
        self.assertEqual(row["replaced"], 1)
        self.assertEqual(self.started[0]["event"]["frame"], 1)
        self.registry.run_finished("s1", "c", "run-1", "ok")
        self.wait_started(2)
        self.assertEqual(self.started[1]["event"]["frame"], 3)
        self.assertEqual(self.registry.list("s1")[0]["replaced"], 1)
        self.registry.run_finished("s1", "c", "run-2", "ok")
        time.sleep(0.05)
        self.assertEqual(len(self.started), 2)

    def test_run_finished_keeps_bounded_output_tails(self):
        self.registry.register("s1", name="c", file="cb.py",
                               workspace=self.workspace)
        self.fire(1)
        self.wait_started(1)
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            if self.registry.last("s1", "c")["last"]["status"] == "running":
                break
            time.sleep(0.01)
        output = "x" * 5000 + "tail"
        self.registry.run_finished(
            "s1", "c", "run-1", "timeout", {"type": "Timeout"},
            stdout_tail=output, stderr_tail="stderr-tail", duration_ms=12.5)
        last = self.registry.last("s1", "c")["last"]
        self.assertEqual(len(last["stdout_tail"]), 4096)
        self.assertTrue(last["stdout_tail"].endswith("tail"))
        self.assertEqual(last["stderr_tail"], "stderr-tail")
        self.assertEqual(last["duration_ms"], 12.5)

    def test_pending_limit_drops_events_and_counts_them(self):
        release = threading.Event()
        started_count = []

        def block_start(client, name, file, workspace, event, timeout_s):
            started_count.append(name)
            release.wait(5)
            return "blocked"

        registry = CallbackRegistry(block_start, pending_limit=8)
        self.addCleanup(registry.close)
        self.addCleanup(release.set)
        for index in range(10):
            (self.workspace / f"cb{index}.py").write_text("print('cb')\n")
            registry.register("s1", name=f"c{index}", file=f"cb{index}.py",
                              workspace=self.workspace,
                              types=[f"ev{index}"])
        for index in range(10):
            registry.handle("s1", {"event": f"ev{index}", "frame": index,
                                   "data": {}, "interrupt": False})
        deadline = time.monotonic() + 2
        while not started_count and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertEqual(len(started_count), 1)
        rows = registry.list("s1")
        pending = sum(1 for row in rows if row["pending"])
        dropped = sum(row["dropped"] for row in rows)
        self.assertLessEqual(pending, 8)
        self.assertGreaterEqual(dropped, 1)
        self.assertEqual(pending + dropped + len(started_count), 10)

    def test_matching_honors_types_where_and_cooldown(self):
        self.registry.register("s1", name="typed", file="cb.py",
                               workspace=self.workspace,
                               types=["unit_ready"],
                               where={"line": "structures"},
                               cooldown_frames=10)
        self.fire(1, name="unit_lost")
        self.fire(2, line="vehicles")
        self.fire(3, line="structures")
        self.wait_started(1)
        self.assertEqual(self.started[0]["name"], "typed")
        self.registry.run_finished("s1", "typed", "run-1", "ok")
        self.fire(5, line="structures")
        self.fire(13, line="structures")
        self.wait_started(2)
        self.assertEqual(self.started[1]["event"]["frame"], 13)
        self.registry.run_finished("s1", "typed", "run-2", "ok")

    def test_clear_pending_keeps_registrations(self):
        self.registry.register("s1", name="c", file="cb.py",
                               workspace=self.workspace)
        # Not dispatched yet: hold the lock while queueing, then clear before
        # the dispatcher can start a run.
        with self.registry._lock:
            self.registry.handle("s1", {"event": "unit_ready", "frame": 1,
                                        "data": {}, "interrupt": False})
            self.assertEqual(self.registry.clear_pending("s1"), 1)
        self.assertEqual([row["name"] for row in self.registry.list("s1")], ["c"])
        self.assertFalse(self.registry.list("s1")[0]["pending"])
        self.assertEqual(len(self.started), 0)


class ServerCallbackTests(unittest.TestCase):
    def setUp(self):
        from ra2yr_agent.mcp.server import MCPServer
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        self.env = patch.dict(os.environ, {"RA2YR_AGENT_HOME": str(self.home)})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.workspace = self.home / "ws"
        self.workspace.mkdir()
        self.server = MCPServer()
        self.addCleanup(self.server.close)
        self.notifications = []
        self.server._notify = self.notifications.append
        self.port = FakePort()
        self.server._port = lambda client=None: self.port

    def register(self, script, **kwargs):
        arguments = {"name": "c", "file": script, **kwargs}
        code = ("print(game.callbacks.register("
                + ", ".join(f"{key}={value!r}" for key, value in arguments.items())
                + "))")
        result = self.server._game_python({"code": code}, "s1", str(self.workspace))
        self.assertEqual(result["status"], "ok", result)
        return result

    def wait_last(self, name="c", timeout=5.0):
        deadline = time.monotonic() + timeout
        last = None
        while time.monotonic() < deadline:
            last = self.server._callbacks.last("s1", name)
            if last["found"] and last["last"] is not None \
                    and last["last"]["status"] != "running":
                return last
            time.sleep(0.02)
        self.fail(f"callback did not settle: {last!r}")

    def test_callback_runs_with_event_and_notify(self):
        (self.workspace / "cb.py").write_text(
            "print('cb', callback, event['event'], event['frame'], "
            "event['data'].get('line'))\n"
            "open('seen.txt', 'a').write(event['event'] + '\\n')\n"
            "game.notify('callback ran', {'callback': callback}, urgent=True)\n")
        self.register("cb.py", types=["unit_ready"])
        self.server._callbacks.handle("s1", {
            "event": "unit_ready", "frame": 7,
            "data": {"line": "structures"}, "interrupt": False})
        last = self.wait_last()
        self.assertEqual(last["last"]["status"], "ok", last)
        self.assertEqual(last["last"]["event"], "unit_ready")
        self.assertEqual(last["last"]["frame"], 7)
        self.assertIn("unit_ready", last["last"]["stdout_tail"])
        self.assertEqual(last["last"]["stderr_tail"], "")
        self.assertIsInstance(last["last"]["duration_ms"], float)
        seen = (self.workspace / "seen.txt").read_text()
        self.assertEqual(seen, "unit_ready\n")
        notices = [item for item in self.notifications
                   if item.get("notice") == "model_notify"]
        self.assertEqual(notices[0]["message"], "callback ran")
        self.assertIs(notices[0]["urgent"], True)
        listed = self.server._game_python(
            {"code": "print(game.callbacks.list())"}, "s1",
            str(self.workspace))
        self.assertEqual(listed["status"], "ok", listed)
        self.assertIn("'name': 'c'", listed["stdout"])
        self.assertIn("'dropped': 0", listed["stdout"])

    def test_callback_error_is_visible_and_other_runs_continue(self):
        (self.workspace / "bad.py").write_text("raise ValueError('bad callback')\n")
        self.register("bad.py")
        self.server._callbacks.handle("s1", {
            "event": "unit_ready", "frame": 1, "data": {},
            "interrupt": False})
        last = self.wait_last()
        self.assertEqual(last["last"]["status"], "error", last)
        self.assertEqual(last["last"]["exception"]["type"], "ValueError")
        fast = self.server._game_python({"code": "print('fast')"}, "s1",
                                        str(self.workspace))
        self.assertEqual(fast["status"], "ok", fast)
        self.assertIn("fast", fast["stdout"])

    def test_callback_timeout_does_not_block_other_runs(self):
        (self.workspace / "slow.py").write_text(
            "print('before-sleep', flush=True)\n"
            "import time; time.sleep(5)\n")
        self.register("slow.py", timeout_s=0.5)
        self.server._callbacks.handle("s1", {
            "event": "unit_ready", "frame": 1, "data": {},
            "interrupt": False})
        fast = self.server._game_python({"code": "print('fast')"}, "s1",
                                        str(self.workspace))
        self.assertEqual(fast["status"], "ok", fast)
        last = self.wait_last()
        self.assertEqual(last["last"]["status"], "timeout", last)
        self.assertEqual(last["last"]["exception"]["type"], "Timeout")
        self.assertIn("before-sleep", last["last"]["stdout_tail"])
        self.assertGreaterEqual(last["last"]["duration_ms"], 0.0)

    def test_drop_keeps_registrations_and_clears_pending(self):
        (self.workspace / "cb.py").write_text("print('cb')\n")
        self.register("cb.py")
        with self.server._callbacks._lock:
            self.server._callbacks.handle("s1", {
                "event": "unit_ready", "frame": 1, "data": {},
                "interrupt": False})
        self.server._drop_game_python("s1")
        self.assertEqual([row["name"] for row in
                          self.server._callbacks.list("s1")], ["c"])
        self.assertFalse(self.server._callbacks.list("s1")[0]["pending"])


if __name__ == "__main__":
    unittest.main()
