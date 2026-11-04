"""The spawn.ini declaration `get_current_match` reports is read off disk."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from ra2yr_agent.runtime.instance import spawn_declaration


def _seat(root: Path, index: int, names) -> Path:
    target = root / f"seat{index}"
    target.mkdir()
    lines = ["[Settings]", f"Name={names[index]}", "PlayerCount=2",
             "Side=3", "Color=1", "Credits=15000", "GameSpeed=2",
             "TechLevel=8", "ShortGame=False", "FogOfWar=Yes"]
    lines.append("[SpawnLocations]")
    lines.extend(f"Multi{position + 1}={position + 4}" for position in range(len(names)))
    (target / "spawn.ini").write_text("\r\n".join(lines) + "\r\n", encoding="latin-1")
    return target


class SpawnDeclarationTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.root, ignore_errors=True))
        self.players = [{"type": "agent"}, {"type": "agent"}]

    def test_reads_the_settings_and_the_local_waypoint(self):
        target = _seat(self.root, 1, ("Alpha", "Beta"))
        value = spawn_declaration(target, 1, self.players)
        self.assertEqual(value["source"], "spawn.ini")
        self.assertEqual(value["player_count"], 2)
        self.assertEqual(value["side"], 3)
        self.assertEqual(value["color"], 1)
        self.assertEqual(value["credits"], 15000)
        self.assertEqual(value["game_speed"], 2)
        self.assertEqual(value["tech_level"], 8)
        self.assertFalse(value["short_game"])
        self.assertTrue(value["fog_of_war"])
        # Seat 1 is the second agent: slot index 2, so Multi2.
        self.assertEqual(value["start_waypoint"], 5)

    def test_missing_file_is_not_a_declaration(self):
        self.assertIsNone(spawn_declaration(self.root / "missing", 0, self.players))


if __name__ == "__main__":
    unittest.main()
