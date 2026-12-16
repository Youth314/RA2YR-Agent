"""The workspace initializer and its portable, match-independent template."""

from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "new_workspace.py"


def _load():
    spec = importlib.util.spec_from_file_location("ra2yr_new_workspace", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class WorkspaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.script = _load()

    def test_initializes_an_empty_directory(self):
        with tempfile.TemporaryDirectory() as root:
            target = Path(root) / "player-a"
            result = self.script.initialize(target)
            self.assertEqual(result, target)
            self.assertTrue((target / "AGENTS.md").is_file())
            self.assertTrue((target / "notes").is_dir())
            self.assertTrue((target / "helpers").is_dir())
            marker = json.loads((target / ".ra2yr-workspace.json").read_text())
            self.assertEqual(marker["schema"], 1)
            text = (target / "AGENTS.md").read_text(encoding="utf-8")
            self.assertIn("长期工作区", text)
            self.assertIn("game.docs.read", text)
            self.assertIn("notes/", text)
            entry = (target / "on_connect_seat.py").read_text(encoding="utf-8")
            self.assertNotIn("game.events.subscribe", entry)
            self.assertIn("connect_seat 前", entry)
            self.assertIn("MCP 重启", entry)
            self.assertIn("事件订阅与回调应在", text)
            self.assertIn("MCP 重启", text)

    def test_refuses_a_nonempty_directory(self):
        with tempfile.TemporaryDirectory() as root:
            target = Path(root)
            (target / "notes.md").write_text("mine")
            with self.assertRaises(ValueError):
                self.script.initialize(target)
            self.assertEqual((target / "notes.md").read_text(), "mine")

    def test_update_keeps_agent_authored_files(self):
        with tempfile.TemporaryDirectory() as root:
            target = Path(root) / "player-a"
            self.script.initialize(target)
            (target / "AGENTS.md").write_text("# 我自己的约定\n")
            (target / "on_connect_seat.py").write_text("# mine\n")
            self.script.initialize(target, update=True)
            self.assertEqual((target / "AGENTS.md").read_text(), "# 我自己的约定\n")
            self.assertEqual((target / "on_connect_seat.py").read_text(), "# mine\n")
            marker = json.loads((target / ".ra2yr-workspace.json").read_text())
            self.assertEqual(marker["template"], self.script.TEMPLATE_VERSION)

    def test_refuses_an_unmanaged_nonempty_directory_on_update(self):
        with tempfile.TemporaryDirectory() as root:
            target = Path(root)
            (target / "AGENTS.md").write_text("# unmanaged\n")
            with self.assertRaises(ValueError):
                self.script.initialize(target, update=True)

    def test_generated_files_do_not_embed_absolute_paths(self):
        with tempfile.TemporaryDirectory() as root:
            target = Path(root) / "player-a"
            self.script.initialize(target)
            for path in target.rglob("*"):
                if path.is_file():
                    text = path.read_text(encoding="utf-8")
                    self.assertNotIn("/home/", text, path.name)
                    self.assertNotIn(root, text, path.name)


if __name__ == "__main__":
    unittest.main()
