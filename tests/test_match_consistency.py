"""Cross-seat checks for one match's prepared directories."""
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ra2yr_agent.mcp.matches import MatchError, MatchRegistry  # noqa: E402
from ra2yr_agent.runtime.match_check import check_match
from scripts import verify_match


class MatchConsistencyTests(unittest.TestCase):
    def setUp(self):
        self._root = tempfile.TemporaryDirectory()
        self.root = Path(self._root.name)

    def tearDown(self):
        self._root.cleanup()

    def seat(self, index, *, name, udp, port, total, names, others,
             map_bytes=b"map", dll=b"dll"):
        directory = self.root / f"inst-{index + 1}"
        directory.mkdir(exist_ok=True)
        (directory / "game-runtime-manifest.json").write_text(json.dumps({"files": []}))
        (directory / "instance.json").write_text(json.dumps({
            "schema": 1, "seat": index, "name": name, "port": port,
            "udp_port": udp, "seats": names, "player_count": total}))
        (directory / "ra2yrcpp.json").write_text(json.dumps({"port": port}))
        (directory / "spawnmap.ini").write_bytes(map_bytes)
        (directory / "libra2yrcpp.dll").write_bytes(dll)
        lines = ["[Settings]", f"Name={name}", f"Port={udp}", "Scenario=spawnmap.ini",
                 f"PlayerCount={total}", "Seed=1", "Protocol=0"]
        for position, (other_name, other_udp) in enumerate(others):
            lines.extend([f"[Other{position + 1}]", f"Name={other_name}",
                          f"Port={other_udp}", "Ip=127.0.0.1"])
        (directory / "spawn.ini").write_text("\r\n".join(lines) + "\r\n", encoding="latin-1")
        return directory

    def match(self, first=None, second=None):
        names = ["Alpha", "Beta"]
        directories = [
            self.seat(0, name="Alpha", udp=1234, port=14521, total=2, names=names,
                      others=[("Beta", "1235")], **(first or {})),
            self.seat(1, name="Beta", udp=1235, port=14522, total=2, names=names,
                      others=[("Alpha", "1234")], **(second or {})),
        ]
        return directories

    def test_consistent_directories_pass(self):
        self.assertEqual(check_match(self.match()), [])

    def test_the_map_and_engine_must_be_the_same_bytes(self):
        directories = self.match(second={"map_bytes": b"another map"})
        self.assertTrue(any("spawnmap.ini" in problem for problem in check_match(directories)))
        directories = self.match(second={"dll": b"another build"})
        self.assertTrue(any("libra2yrcpp.dll" in problem for problem in check_match(directories)))

    def test_shared_match_settings_must_agree(self):
        directories = self.match()
        spawn = directories[1] / "spawn.ini"
        spawn.write_bytes(spawn.read_bytes().replace(b"Seed=1", b"Seed=2"))
        problems = check_match(directories)
        self.assertTrue(any("match settings" in problem for problem in problems), problems)

    def test_each_seat_must_point_at_the_other_seats(self):
        directories = self.match()
        spawn = directories[1] / "spawn.ini"
        spawn.write_bytes(spawn.read_bytes().replace(b"Port=1234", b"Port=9999"))
        self.assertTrue(any("[OtherN]" in problem for problem in check_match(directories)))

    def test_seat_descriptions_must_agree(self):
        directory = self.match()[1]
        (directory / "instance.json").write_text(json.dumps({
            "schema": 1, "seat": 1, "name": "Beta", "port": 14522, "udp_port": 1235,
            "seats": ["Alpha", "Beta"], "player_count": 3}))
        self.assertTrue(any("player_count" in problem for problem in check_match(
            [self.root / "inst-1", directory])))

    def test_registry_refuses_to_start_an_inconsistent_match(self):
        started = []

        class FakeManager:
            def __init__(self, target):
                self.target = target

            def start(self):
                started.append(self.target)
                return {"state": "running", "directory": str(self.target)}

        directories = self.match()
        registry = MatchRegistry(manager_factory=FakeManager)
        match = registry.create(directories)
        for seat in match.seats:
            seat.binding.holder = "agent"
            seat.stream_started = True
        (directories[1] / "spawnmap.ini").write_bytes(b"a different map")
        with self.assertRaisesRegex(MatchError, "same match"):
            registry.start(match.id)
        self.assertEqual(started, [])

    def test_the_cli_reports_a_clean_and_a_broken_match(self):
        directories = self.match()
        config = self.root / "config.json"
        config.write_text(json.dumps({"instances": [
            {"target_dir": str(directory)} for directory in directories]}))
        with patch.object(verify_match.sys, "argv", ["verify_match.py", "--config", str(config)]), \
                redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()):
            self.assertEqual(verify_match.main(), 0)
        self.assertIn("PASS", output.getvalue())

        (directories[0] / "spawnmap.ini").write_bytes(b"a different map")
        errors = io.StringIO()
        with patch.object(verify_match.sys, "argv", ["verify_match.py", "--config", str(config)]), \
                redirect_stdout(io.StringIO()), redirect_stderr(errors):
            self.assertEqual(verify_match.main(), 1)
        self.assertIn("spawnmap.ini", errors.getvalue())


if __name__ == "__main__":
    unittest.main()
