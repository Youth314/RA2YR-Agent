"""Offline learning repository ownership, seeding and Git regression tests."""
from __future__ import annotations

import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from ra2yr_agent.learning.workspace import MARKER, initialize_learning
from ra2yr_agent.paths import AgentHome
from scripts import setup


def snapshot(root):
    """Record directory entries without following development reference links."""
    result = {}
    if not root.exists():
        return result
    for parent, directories, files in os.walk(root, followlinks=False):
        for name in directories + files:
            path = Path(parent) / name
            key = path.relative_to(root).as_posix()
            result[key] = ("link", os.readlink(path)) if path.is_symlink() else (
                ("directory",) if path.is_dir() else ("file", path.read_bytes()))
    return result


@unittest.skipUnless(shutil.which("git"), "real Git is required (temporary repositories only)")
class LearningWorkspaceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="learning-workspace-")
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.home = AgentHome(self.base / "home")
        self.root = self.home.root / "learning"
        self.repo = self.base / "project"
        environment = {key: value for key, value in os.environ.items()
                       if not key.startswith(("GIT_", "RA2YR_", "PYTHON"))}
        environment.update(HOME=str(self.base / "user"), XDG_CONFIG_HOME=str(self.base / "xdg"),
                           RA2YR_AGENT_HOME=str(self.home.root), PYTHONDONTWRITEBYTECODE="1",
                           GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        environment_patch = patch.dict(os.environ, environment, clear=True)
        environment_patch.start()
        self.addCleanup(environment_patch.stop)
        for relative, text in {
            "src/ra2yr_agent/learning/templates/workspace-instructions.md": "# Instructions\n",
            "src/ra2yr_agent/learning/templates/README.md": "# Learning\n",
            "scripts/new_action.py": "# reference only\n",
            "scripts/check_learning.py": "# reference only\n",
            ".agents/skills/ra2yr-learning-action/SKILL.md": "# Skill\n",
            "docs/example.md": "# Project documentation\n",
            "game-knowledge/README.md": "[local](entities/unit.md) [project](../docs/example.md#topic) [web](https://example.org/)\n",
            "game-knowledge/entities/unit.md": "# 单位\n",
            "game-knowledge/tools/inspect.py": "VALUE = 1\n",
            "game-knowledge/ignored.bin": "not a seed\n",
        }.items():
            path = self.repo / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")

    def initialize(self):
        return initialize_learning(self.home, repo=self.repo)

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.root), *args], capture_output=True,
                              text=True, check=True, timeout=20).stdout.strip()

    def setup_main(self, *args):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            return setup.main(["--home", str(self.home.root), *args])

    def assert_rejected_unchanged(self):
        before = snapshot(self.base)
        with self.assertRaises((ValueError, OSError)):
            self.initialize()
        self.assertEqual(snapshot(self.base), before)

    def managed_root(self):
        self.root.mkdir(parents=True)
        (self.root / MARKER).write_text('{"schema": 1}\n')

    def test_nested_file_ancestor_conflict_is_rejected_before_any_write(self):
        self.managed_root()
        knowledge = self.root / "knowledge"
        knowledge.mkdir()
        (knowledge / "entities").write_text("keep this existing file\n")
        self.assert_rejected_unchanged()

    def test_setup_init_creates_empty_learning_area_without_git(self):
        self.assertEqual(self.setup_main("init"), 0)
        self.assertTrue(self.root.is_dir())
        self.assertEqual(list(self.root.iterdir()), [])
        self.assertFalse((self.root / ".git").exists())

    def test_explicit_setup_init_learning_initializes_git_without_deployment(self):
        self.assertEqual(self.setup_main("init"), 0)
        configs = snapshot(self.home.root / "config")
        with patch("ra2yr_agent.learning.workspace.initialize_learning", side_effect=lambda home: initialize_learning(home, repo=self.repo)):
            self.assertEqual(self.setup_main("init-learning"), 0)
        self.assertTrue((self.root / ".git").is_dir())
        self.assertTrue((self.root / "actions" / "default").is_dir())
        self.assertEqual(snapshot(self.home.root / "config"), configs)

    def test_setup_init_learning_requires_initialized_home_without_writes(self):
        self.assertNotEqual(self.setup_main("init-learning"), 0)
        self.assertFalse(self.home.root.exists())

    def test_fresh_repository_seed_manifest_links_and_no_commit(self):
        source = snapshot(self.repo)
        self.initialize()
        self.assertEqual(json.loads((self.root / MARKER).read_text()), {"schema": 1})
        self.assertEqual(json.loads((self.root / "actions.json").read_text()),
                         {"default": True, "modules": [], "tools": {}})
        self.assertEqual(self.git("rev-parse", "--show-toplevel"), str(self.root))
        self.assertEqual(self.git("ls-files"), "")
        head = subprocess.run(["git", "-C", str(self.root), "rev-parse", "--verify", "HEAD"],
                              capture_output=True, timeout=20)
        self.assertNotEqual(head.returncode, 0)
        for relative, target in {"dev/project": self.repo,
                                 "dev/new_action.py": self.repo / "scripts/new_action.py",
                                 "dev/check_actions.py": self.repo / "scripts/check_learning.py",
                                 ".agents/skills/ra2yr-learning-action": self.repo / ".agents/skills/ra2yr-learning-action"}.items():
            self.assertTrue((self.root / relative).is_symlink())
            self.assertEqual((self.root / relative).resolve(), target)
        for relative in ("actions", "knowledge", "tests"):
            self.assertTrue((self.root / relative).is_dir())
        self.assertTrue((self.root / "actions/__init__.py").is_file())
        self.assertTrue((self.root / "knowledge/tools/inspect.py").is_file())
        self.assertFalse((self.root / "knowledge/ignored.bin").exists())
        self.assertEqual(snapshot(self.repo), source)

    def test_external_project_markdown_links_are_rewritten_through_dev_project(self):
        self.initialize()
        data = (self.root / "knowledge/README.md").read_text()
        self.assertIn("[local](entities/unit.md)", data)
        self.assertIn("[project](../dev/project/docs/example.md#topic)", data)
        self.assertIn("[web](https://example.org/)", data)

    def test_repeated_initialization_preserves_custom_files_and_git_commit(self):
        self.initialize()
        for relative in ("README.md", "knowledge/entities/unit.md", "actions/custom.py"):
            (self.root / relative).write_text("# 用户自改\n", encoding="utf-8")
        self.git("add", ".")
        self.git("-c", "user.name=Offline Test", "-c", "user.email=offline@example.invalid",
                 "-c", "commit.gpgsign=false", "commit", "-m", "temporary learning seed")
        before, head = snapshot(self.root), self.git("rev-parse", "HEAD")
        self.initialize()
        self.initialize()
        self.assertEqual(snapshot(self.root), before)
        self.assertEqual(self.git("rev-parse", "HEAD"), head)
        tracked = self.git("ls-files").splitlines()
        self.assertFalse(any(name.startswith(("dev/", ".agents/skills/")) for name in tracked))
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_unknown_nonempty_directory_rejected_before_writes(self):
        self.root.mkdir(parents=True)
        (self.root / "mine.txt").write_text("preserve")
        self.assert_rejected_unchanged()

    def test_unknown_git_repository_rejected_before_writes(self):
        self.root.mkdir(parents=True)
        self.git("init", "--initial-branch=main")
        self.assert_rejected_unchanged()

    def test_worktree_git_file_rejected_before_writes(self):
        self.managed_root()
        (self.root / ".git").write_text("gitdir: /must/not/be/used\n")
        self.assert_rejected_unchanged()

    def test_bad_marker_rejected_without_partial_payload(self):
        for data in ('{"schema": 2}', 'not json'):
            with self.subTest(data=data):
                self.root.mkdir(parents=True, exist_ok=True)
                (self.root / MARKER).write_text(data)
                self.assert_rejected_unchanged()

    def test_symlink_root_and_home_ancestor_rejected(self):
        outside = self.base / "outside"
        outside.mkdir()
        self.home.root.mkdir()
        self.root.symlink_to(outside, target_is_directory=True)
        self.assert_rejected_unchanged()
        alias = self.base / "alias"
        alias.symlink_to(outside, target_is_directory=True)
        with self.assertRaises(ValueError):
            AgentHome(alias / "child")
        self.assertEqual(list(outside.iterdir()), [])

    def test_symlink_marker_directory_payload_and_git_rejected_before_writes(self):
        outside = self.base / "outside"
        outside.mkdir()
        for relative in (MARKER, "actions", "knowledge", "tests", "dev", ".agents", ".git", "README.md", "actions.json"):
            with self.subTest(relative=relative):
                case = self.base / relative.replace("/", "-").replace(".", "dot") / "home"
                self.home = AgentHome(case)
                self.root = case / "learning"
                self.managed_root()
                path = self.root / relative
                if relative == MARKER:
                    path.unlink()
                path.symlink_to(outside, target_is_directory=True)
                self.assert_rejected_unchanged()

    def test_replaced_development_link_or_regular_entry_rejected_before_writes(self):
        for link in (True, False):
            with self.subTest(link=link):
                self.home = AgentHome(self.base / str(link) / "home")
                self.root = self.home.root / "learning"
                self.managed_root()
                (self.root / "dev").mkdir()
                path = self.root / "dev/project"
                if link:
                    path.symlink_to(self.base, target_is_directory=True)
                else:
                    path.mkdir()
                self.assert_rejected_unchanged()

    def test_seed_symlinks_and_missing_reference_fail_before_writes(self):
        seed_link = self.repo / "game-knowledge/bad.md"
        seed_link.symlink_to(self.repo / "docs/example.md")
        self.assert_rejected_unchanged()
        seed_link.unlink()
        reference = self.repo / "scripts/new_action.py"
        reference.unlink()
        self.assert_rejected_unchanged()

    def test_inherited_git_repository_overrides_do_not_redirect_init(self):
        foreign = self.base / "foreign"
        foreign.mkdir()
        before = snapshot(foreign)
        with patch.dict(os.environ, {"GIT_DIR": str(foreign / "git"),
                                     "GIT_WORK_TREE": str(foreign),
                                     "GIT_INDEX_FILE": str(foreign / "index"),
                                     "GIT_COMMON_DIR": str(foreign / "common")}):
            self.initialize()
        self.assertTrue((self.root / ".git/HEAD").is_file())
        self.assertEqual(snapshot(foreign), before)
        self.assertEqual(self.git("rev-parse", "--show-toplevel"), str(self.root))

    def test_missing_git_fails_without_creating_home(self):
        with patch("ra2yr_agent.learning.workspace.shutil.which", return_value=None):
            self.assert_rejected_unchanged()
        self.assertFalse(self.home.root.exists())


if __name__ == "__main__":
    unittest.main()
