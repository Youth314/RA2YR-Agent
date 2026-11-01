"""Offline checks for the game process lifecycle; no Windows or game is involved."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ra2yr_agent.mcp.server import MCPServer  # noqa: E402
from ra2yr_agent.runtime import (  # noqa: E402
    GameProcessError,
    GameProcessManager,
    instance,
    manager as manager_module,
    process,
)


def prepared_target(base):
    target = base / "target"
    target.mkdir()
    (target / instance.MANIFEST_NAME).write_text(json.dumps({"files": []}))
    (target / process.EXE).write_bytes(b"launcher")
    (target / "ra2yrcpp.json").write_text(json.dumps({"port": 14521}))
    return target


class ParsingTests(unittest.TestCase):
    def test_only_the_configured_executable_path_is_attributed(self):
        text = "\n".join([
            "1234|D:\\Games\\ra2yr-agent\\gamemd-spawn-ra2yrcpp.exe",
            "5678|D:\\Games\\other\\gamemd-spawn-ra2yrcpp.exe",
            "9012|D:\\Games\\ra2yr-agent\\gamemd-spawn.exe",
            "no separator here",
            "notanumber|D:\\Games\\ra2yr-agent\\gamemd-spawn-ra2yrcpp.exe",
            "4321|d:/games/RA2YR-AGENT/gamemd-spawn-ra2yrcpp.exe",
            "",
        ])
        executable = "D:\\Games\\ra2yr-agent\\" + process.EXE
        self.assertEqual(process.parse_instances(text, executable), [1234, 4321])
        self.assertEqual(process.parse_instances("", "D:\\anywhere"), [])
        self.assertEqual(process.parse_instances(None, "D:\\anywhere"), [])

    def test_process_creation_time_is_parsed_and_optional(self):
        executable = "D:\\Games\\ra2yr-agent\\" + process.EXE
        text = "\n".join([
            "1234|D:\\Games\\ra2yr-agent\\gamemd-spawn-ra2yrcpp.exe|2026-10-23T01:00:00.0000000+08:00",
            "5678|D:\\Games\\ra2yr-agent\\gamemd-spawn-ra2yrcpp.exe",
        ])
        self.assertEqual(process.parse_processes(text, executable), [
            (1234, "2026-10-23T01:00:00.0000000+08:00"),
            (5678, ""),
        ])

    def test_powershell_pins_a_windows_visible_working_directory(self):
        """WSL cannot start Windows tools from an unshared directory such as /tmp."""
        completed = __import__("subprocess").CompletedProcess([], 0, "", "")
        with patch.object(process.subprocess, "run", return_value=completed) as run:
            process.powershell("Get-Date")
        _, kwargs = run.call_args
        self.assertEqual(kwargs["cwd"], process.WORKDIR)
        self.assertTrue(process.WORKDIR.is_dir())
        self.assertFalse(str(process.WORKDIR).startswith("/tmp"))

    def test_normalize_ignores_separators_trailing_slashes_and_case(self):
        self.assertEqual(process.normalize("/mnt/d/Games/x.EXE"), "\\mnt\\d\\games\\x.exe")
        self.assertEqual(process.normalize("D:\\Games\\x.EXE\\"),
                         process.normalize("d:/games/x.exe"))


class PreparedDirectoryTests(unittest.TestCase):
    def test_target_directory_requires_a_prepared_directory(self):
        with tempfile.TemporaryDirectory() as root:
            base = Path(root)
            unprepared = base / "unprepared"
            unprepared.mkdir()
            unlaunchable = base / "unlaunchable"
            unlaunchable.mkdir()
            (unlaunchable / instance.MANIFEST_NAME).write_text(json.dumps({"files": []}))
            for target in (base / "missing", unprepared, unlaunchable):
                with self.subTest(target=target.name), self.assertRaises(GameProcessError):
                    instance.target_directory({"target_dir": str(target)})
            prepared = prepared_target(base)
            self.assertEqual(instance.target_directory({"target_dir": str(prepared)}),
                             (prepared, prepared / process.EXE))

    def test_service_port_comes_from_the_prepared_configuration(self):
        with tempfile.TemporaryDirectory() as root:
            target = prepared_target(Path(root))
            self.assertEqual(process.service_port(target), 14521)
            (target / "ra2yrcpp.json").write_text(json.dumps({"logFilename": "ra2yrcpp.log"}))
            with self.assertRaisesRegex(ValueError, "Missing service port"):
                process.service_port(target)


class ManagerTest(unittest.TestCase):
    """A manager over a prepared directory with every Windows call replaced."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.target = prepared_target(Path(self._tmp.name))
        self.config = Path(self._tmp.name) / "config.json"
        self.config.write_text(json.dumps({"target_dir": str(self.target)}))
        self.executable = self.target / process.EXE
        self.running = []
        self.launched = []
        self.quit = []
        self.closed = []
        self.terminated = []
        self.polite_exit = True
        self.patches = [
            patch.object(manager_module.process, "instance_processes",
                         side_effect=lambda exe: list(self.running)),
            patch.object(manager_module.process, "probe_port", return_value=True),
            patch.object(manager_module.process, "wait_for_service", return_value=True),
            patch.object(manager_module.process, "launch", side_effect=self._launch),
            patch.object(manager_module.process, "request_quit",
                         side_effect=lambda pid: self.quit.append(pid)),
            patch.object(manager_module.process, "request_close",
                         side_effect=lambda pid: self.closed.append(pid)),
            patch.object(manager_module.process, "terminate",
                         side_effect=lambda pid: self.terminated.append(pid)),
            patch.object(manager_module.process, "focus_window", return_value=None),
            # A polite close either finishes on its own or is followed by a kill.
            patch.object(manager_module.process, "wait_for_exit",
                         side_effect=lambda pid, timeout: self.polite_exit),
        ]
        for item in self.patches:
            item.start()
            self.addCleanup(item.stop)
        self.manager = GameProcessManager(self.config)

    def _launch(self, executable, target):
        """A real launch makes the process appear, which the discovery step then sees."""
        self.launched.append(executable)
        self.running.append((4321, "2026-10-23T01:00:00"))

    def test_status_reports_stopped_when_nothing_runs(self):
        report = self.manager.status()
        self.assertEqual(report["state"], "stopped")
        self.assertIsNone(report["game"])
        self.assertEqual(report["port"], 14521)

    def test_start_launches_once_and_returns_a_game_id(self):
        report = self.manager.start()
        self.assertEqual(self.launched, [self.executable])
        game = report["game"]
        self.assertTrue(game["game_id"].startswith("game-"))
        self.assertEqual(game["pid"], 4321)
        self.assertTrue(game["engine_ready"])
        self.assertEqual(game["state"], "running")
        again = self.manager.start()
        self.assertEqual(self.launched, [self.executable])
        self.assertEqual(again["game"]["game_id"], game["game_id"])

    def test_game_id_is_stable_while_the_same_process_runs(self):
        self.running.append((4321, "2026-10-23T01:00:00"))
        first = self.manager.status()["game"]["game_id"]
        second = self.manager.status()["game"]["game_id"]
        self.assertEqual(first, second)

    def test_recycled_pid_is_not_treated_as_the_same_game(self):
        self.running.append((4321, "2026-10-23T01:00:00"))
        game_id = self.manager.status()["game"]["game_id"]
        self.running[:] = [(4321, "2026-10-24T09:00:00")]
        self.assertNotEqual(self.manager.status()["game"]["game_id"], game_id)

    def test_stop_refuses_a_recycled_pid(self):
        self.running.append((4321, "2026-10-23T01:00:00"))
        game_id = self.manager.status()["game"]["game_id"]
        self.running[:] = [(4321, "2026-10-24T09:00:00")]
        with self.assertRaisesRegex(GameProcessError, "different process"):
            self.manager.stop(game_id)
        self.assertEqual(self.closed, [])

    def test_stop_asks_the_window_manager_to_quit_first(self):
        self.running.append((4321, "2026-10-23T01:00:00"))
        game_id = self.manager.status()["game"]["game_id"]
        report = self.manager.stop(game_id)
        # SC_CLOSE is what the display wrapper ends the process on; a plain
        # WM_CLOSE would only destroy the window.
        self.assertEqual(self.quit, [4321])
        self.assertEqual(self.closed, [])
        self.assertEqual(self.terminated, [])
        self.assertTrue(report["stopped"])
        self.assertFalse(report["forced"])
        self.assertEqual(report["state"], "stopped")

    def test_stop_never_destroys_the_window_while_the_process_lives(self):
        # WM_CLOSE only destroys the window: the process keeps running and can
        # no longer be asked to quit, so it must never be used as a fallback.
        self.running.append((4321, "2026-10-23T01:00:00"))
        game_id = self.manager.status()["game"]["game_id"]
        self.polite_exit = False
        self.manager.stop(game_id)
        self.assertEqual(self.quit, [4321])
        self.assertEqual(self.closed, [])

    def test_stop_terminates_when_the_polite_close_does_not_finish(self):
        self.running.append((4321, "2026-10-23T01:00:00"))
        game_id = self.manager.status()["game"]["game_id"]
        self.polite_exit = False
        report = self.manager.stop(game_id)
        self.assertEqual(self.quit, [4321])
        self.assertEqual(self.closed, [])
        self.assertEqual(self.terminated, [4321])
        self.assertTrue(report["forced"])
        self.assertFalse(report["stopped"])
        self.assertIn("survived termination", report["message"])

    def test_stop_reports_stopped_after_a_successful_termination(self):
        self.running.append((4321, "2026-10-23T01:00:00"))
        game_id = self.manager.status()["game"]["game_id"]
        self.polite_exit = False
        self.manager.stop(game_id)
        self.assertEqual(self.terminated, [4321])

    def test_stop_force_terminates_the_recorded_pid(self):
        self.running.append((4321, "2026-10-23T01:00:00"))
        game_id = self.manager.status()["game"]["game_id"]
        report = self.manager.stop(game_id, force=True)
        self.assertEqual(self.terminated, [4321])
        self.assertTrue(report["forced"])
        self.assertTrue(report["stopped"])

    def test_stop_of_an_already_gone_process_reports_stopped(self):
        self.running.append((4321, "2026-10-23T01:00:00"))
        game_id = self.manager.status()["game"]["game_id"]
        self.running.clear()
        report = self.manager.stop(game_id)
        self.assertTrue(report["stopped"])
        self.assertEqual(self.closed, [])

    def test_stop_racing_with_status_cleanup_is_idempotent(self):
        from threading import Event, Thread, current_thread

        self.running.append((4321, "2026-10-23T01:00:00"))
        game_id = self.manager.status()["game"]["game_id"]
        self.running.clear()
        stop_scanning = Event()
        finish_stop_scan = Event()
        outcomes = []
        errors = []

        def enumerate_processes(_executable):
            if current_thread().name == "process-stop":
                stop_scanning.set()
                if not finish_stop_scan.wait(timeout=2):
                    raise AssertionError("status cleanup did not run during stop")
            elif not stop_scanning.wait(timeout=2):
                raise AssertionError("stop did not reach process discovery")
            return []

        def stop():
            try:
                outcomes.append(self.manager.stop(game_id))
            except Exception as error:  # noqa: BLE001 - surface worker failures
                errors.append(error)

        with patch.object(manager_module.process, "instance_processes",
                          side_effect=enumerate_processes):
            worker = Thread(target=stop, name="process-stop")
            worker.start()
            self.assertTrue(stop_scanning.wait(timeout=2))
            try:
                status = self.manager.status()
            finally:
                finish_stop_scan.set()
                worker.join(timeout=2)

        self.assertFalse(worker.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(status["state"], "stopped")
        self.assertEqual(outcomes[0]["state"], "stopped")
        self.assertTrue(outcomes[0]["stopped"])

    def test_unknown_game_id_is_rejected(self):
        self.running.append((4321, "2026-10-23T01:00:00"))
        self.manager.status()
        with self.assertRaisesRegex(GameProcessError, "unknown game_id"):
            self.manager.stop("game-does-not-exist")

    def test_ambiguous_processes_are_refused(self):
        self.running.extend([(4321, "a"), (4322, "b")])
        with self.assertRaisesRegex(GameProcessError, "expected at most one"):
            self.manager.status()

    def test_start_waits_for_the_launcher_process(self):
        report = self.manager.start()
        self.assertEqual(report["game"]["pid"], 4321)
        self.assertEqual(len(self.launched), 1)


class ServerLifecycleTests(unittest.TestCase):
    class FakeManager:
        def __init__(self):
            self.calls = []

        def start(self):
            self.calls.append(("start",))
            return {"state": "running", "game": {"game_id": "g1", "pid": 1}}

        def status(self, game_id=None):
            self.calls.append(("status", game_id))
            return {"state": "running", "game": {"game_id": "g1", "pid": 1},
                    "directory": "/tmp/x", "port": 14521}

        def stop(self, game_id, *, force=False):
            self.calls.append(("stop", game_id, force))
            return {"game_id": game_id, "state": "stopped", "stopped": True,
                    "forced": force}

    def test_lifecycle_tools_are_listed(self):
        server = MCPServer(engine_port=object(), game_manager=self.FakeManager())
        listed = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        names = [tool["name"] for tool in listed["result"]["tools"]]
        self.assertEqual(names[-5:],
                         ["start_game", "get_game_status", "connect_seat",
                          "connect_game", "stop_game"])

    def test_lifecycle_calls_reach_the_manager(self):
        fake = self.FakeManager()
        server = MCPServer(engine_port=object(), game_manager=fake)
        started = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                 "params": {"name": "start_game", "arguments": {}}})
        self.assertFalse(started["result"]["isError"])
        status = server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                                "params": {"name": "get_game_status",
                                           "arguments": {"game_id": "g1"}}})
        self.assertEqual(status["result"]["structuredContent"]["port"], 14521)
        stopped = server.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                                 "params": {"name": "stop_game",
                                            "arguments": {"game_id": "g1", "force": True}}})
        self.assertTrue(stopped["result"]["structuredContent"]["forced"])
        self.assertEqual(fake.calls, [("start",), ("status", "g1"), ("stop", "g1", True)])

    def test_stop_game_requires_a_game_id_and_a_boolean_force(self):
        server = MCPServer(engine_port=object(), game_manager=self.FakeManager())
        missing = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                 "params": {"name": "stop_game", "arguments": {}}})
        self.assertTrue(missing["result"]["isError"])
        wrong = server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                               "params": {"name": "stop_game",
                                          "arguments": {"game_id": "g1", "force": "yes"}}})
        self.assertTrue(wrong["result"]["isError"])


if __name__ == "__main__":
    unittest.main()


class PoolConfigTest(unittest.TestCase):
    def test_a_pool_config_points_at_the_match_tools(self):
        with tempfile.TemporaryDirectory() as root:
            config = Path(root) / "pool.json"
            config.write_text(json.dumps({"instances_root": "/mnt/d/Games/pool"}))
            with self.assertRaisesRegex(GameProcessError, "directory pool"):
                instance.load_config(config)
