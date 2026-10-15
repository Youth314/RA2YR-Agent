"""Offline checks for the game process entry; no Windows or game is involved."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import run_game


class GameEntryTests(unittest.TestCase):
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
        self.assertEqual(run_game.parse_instances(text, "D:\\Games\\ra2yr-agent\\" + run_game.EXE),
                         [1234, 4321])
        self.assertEqual(run_game.parse_instances("", "D:\\anywhere"), [])
        self.assertEqual(run_game.parse_instances(None, "D:\\anywhere"), [])

    def test_normalize_ignores_separators_trailing_slashes_and_case(self):
        self.assertEqual(run_game.normalize("/mnt/d/Games/x.EXE"), "\\mnt\\d\\games\\x.exe")
        self.assertEqual(run_game.normalize("D:\\Games\\x.EXE\\"), run_game.normalize("d:/games/x.exe"))

    def _prepared_target(self, base):
        target = base / "target"
        target.mkdir()
        (target / "game-runtime-manifest.json").write_text(json.dumps({"files": []}))
        (target / run_game.EXE).write_bytes(b"launcher")
        (target / "ra2yrcpp.json").write_text(json.dumps({"port": 14521}))
        return target

    def test_target_directory_requires_a_prepared_directory(self):
        with tempfile.TemporaryDirectory() as root:
            base = Path(root)
            unprepared = base / "unprepared"
            unprepared.mkdir()
            unlaunchable = base / "unlaunchable"
            unlaunchable.mkdir()
            (unlaunchable / "game-runtime-manifest.json").write_text(json.dumps({"files": []}))
            for target in (base / "missing", unprepared, unlaunchable):
                with self.subTest(target=target.name), self.assertRaises(ValueError):
                    run_game.target_directory({"target_dir": str(target)})
            prepared = self._prepared_target(base)
            self.assertEqual(run_game.target_directory({"target_dir": str(prepared)}),
                             (prepared, prepared / run_game.EXE))

    def test_service_port_comes_from_the_prepared_configuration(self):
        with tempfile.TemporaryDirectory() as root:
            target = self._prepared_target(Path(root))
            self.assertEqual(run_game.service_port(target), 14521)
            (target / "ra2yrcpp.json").write_text(json.dumps({"logFilename": "ra2yrcpp.log"}))
            with self.assertRaisesRegex(ValueError, "Missing service port"):
                run_game.service_port(target)

    def test_start_refuses_a_second_instance(self):
        with tempfile.TemporaryDirectory() as root:
            target = self._prepared_target(Path(root))
            with patch.object(run_game, "instance_pids", return_value=[123]), \
                    patch.object(run_game, "powershell") as shell:
                with self.assertRaisesRegex(ValueError, "already running"):
                    run_game.start({"target_dir": str(target)})
            shell.assert_not_called()

    def test_wait_for_service_returns_on_the_first_open_port(self):
        self.assertTrue(run_game.wait_for_service(
            14521, probe=lambda port: port == 14521,
            sleep=lambda _: self.fail("the deadline was not reached"),
            report=lambda _: None))

    def test_wait_for_service_gives_up_at_the_deadline(self):
        clock = [0.0]
        probes = []

        def probe(port):
            probes.append(port)
            return False

        def sleep(seconds):
            clock[0] += seconds

        self.assertFalse(run_game.wait_for_service(
            14521, grace=5.0, interval=2.0, probe=probe, sleep=sleep,
            now=lambda: clock[0], report=lambda _: None))
        self.assertEqual(len(probes), 4)

    def test_focus_requires_a_running_instance(self):
        with tempfile.TemporaryDirectory() as root:
            target = self._prepared_target(Path(root))
            with patch.object(run_game, "instance_pids", return_value=[]), \
                    patch.object(run_game, "powershell") as shell:
                with self.assertRaisesRegex(ValueError, "No game process"):
                    run_game.focus({"target_dir": str(target)})
            shell.assert_not_called()

    def test_stop_reports_when_nothing_is_running(self):
        with tempfile.TemporaryDirectory() as root:
            target = self._prepared_target(Path(root))
            with patch.object(run_game, "instance_pids", return_value=[]), \
                    patch.object(run_game, "print") as output:
                run_game.stop({"target_dir": str(target)})
            output.assert_called_once_with("No game process is running")


if __name__ == "__main__":
    unittest.main()
