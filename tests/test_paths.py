"""Application writes use explicit HOME; lookup is side-effect free."""
from pathlib import Path
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from ra2yr_agent.paths import AgentHome, StorageError, config_path, validate_application_write


class AgentHomeTests(unittest.TestCase):
    def test_missing_home_never_chooses_a_user_directory(self):
        with self.assertRaisesRegex(StorageError, "RA2YR_AGENT_HOME"):
            AgentHome.from_env({})
        self.assertIsNone(AgentHome.from_env({}, required=False))

    def test_relative_traversal_and_native_incompatible_paths_are_rejected(self):
        for value in ("relative", "~/agent", "C:\\agent" if os.name != "nt" else "C:agent", "/tmp/../agent"):
            with self.subTest(value=value), self.assertRaises(StorageError):
                AgentHome.from_env({"RA2YR_AGENT_HOME": value})

    def test_lookup_is_lazy_and_creation_is_per_area(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "home"
            home = AgentHome(root)
            self.assertEqual(home.file("config", "game-runtime.local.json"),
                             root / "config/game-runtime.local.json")
            self.assertFalse(root.exists())
            self.assertEqual(home.directory("logs", create=True), root / "logs")
            self.assertFalse((root / "cache").exists())

    def test_names_cannot_escape_their_area(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = AgentHome(Path(tmp))
            for name in ("", ".", "..", "../secret", "/secret", "x\\secret", "x\x00"):
                with self.subTest(name=name), self.assertRaises(StorageError):
                    home.file("logs", name)
            with self.assertRaises(StorageError):
                home.directory("../outside")

    def test_symlink_roots_children_and_output_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "actual").mkdir()
            (base / "alias").symlink_to(base / "actual", target_is_directory=True)
            with self.assertRaises(StorageError):
                AgentHome(base / "alias/home")
            home = AgentHome(base / "home")
            home.root.mkdir()
            (home.root / "logs").symlink_to(base / "actual", target_is_directory=True)
            with self.assertRaises(StorageError):
                home.directory("logs", create=True)
            with self.assertRaises(StorageError):
                validate_application_write(base / "alias/out", repo_root=base / "repo", env={})

    def test_unwritable_creation_reports_storage_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(Path, "mkdir", side_effect=PermissionError("denied")):
                with self.assertRaisesRegex(StorageError, "cannot create"):
                    AgentHome(Path(tmp)).directory("logs", create=True)

    def test_file_is_not_a_home_or_storage_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "file").touch()
            with self.assertRaises(StorageError):
                AgentHome(root / "file")
            (root / "logs").touch()
            with self.assertRaises(StorageError):
                AgentHome(root).directory("logs")

    def test_external_output_requires_home_and_stays_within_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            repo = base / "repo"
            self.assertEqual(validate_application_write(repo / "build/out", repo_root=repo, env={}),
                             repo / "build/out")
            with self.assertRaises(StorageError):
                validate_application_write(base / "other/out", repo_root=repo, env={})
            env = {"RA2YR_AGENT_HOME": str(base / "home")}
            self.assertEqual(validate_application_write(base / "home/cache/out", repo_root=repo, env=env),
                             base / "home/cache/out")
            with self.assertRaises(StorageError):
                validate_application_write(base / "other/out", repo_root=repo, env=env)

    def test_subprocess_temporary_environment_and_wsl_translation(self):
        from ra2yr_agent.paths import subprocess_environment
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            with patch.dict(os.environ, {"RA2YR_AGENT_HOME": str(home),
                                        "WSLENV": "EXISTING/u:TEMP/u"}, clear=True):
                env = subprocess_environment(windows=True)
                self.assertEqual(env["TMPDIR"], str(home / "tmp"))
                self.assertEqual(env["TEMP"], str(home / "tmp"))
                if os.name != "nt":
                    self.assertIn("RA2YR_AGENT_HOME/p", env["WSLENV"].split(":"))
                    self.assertIn("TEMP/p", env["WSLENV"].split(":"))
                    self.assertNotIn("TEMP/u", env["WSLENV"].split(":"))
                self.assertNotIn("TMPDIR", os.environ)

    def test_correlation_variables_reach_a_windows_tool(self):
        from ra2yr_agent.paths import subprocess_environment
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            env_in = {"RA2YR_AGENT_HOME": str(home), "RA2YR_RUN_ID": "run-1",
                      "RA2YR_SEAT": "p1", "RA2YR_BUILD_ID": "abc123",
                      "RA2YR_DIAGNOSTIC_LOG": "1", "UNRELATED": "x"}
            with patch.dict(os.environ, env_in, clear=True):
                entries = subprocess_environment(windows=True)["WSLENV"].split(":")
            self.assertIn("RA2YR_AGENT_HOME/p", entries)
            for name in ("RA2YR_RUN_ID", "RA2YR_SEAT", "RA2YR_BUILD_ID",
                         "RA2YR_DIAGNOSTIC_LOG"):
                self.assertIn(name, entries)
            self.assertNotIn("UNRELATED", entries)
            self.assertEqual(len(entries), len(set(entries)))

    def test_config_home_precedence_without_creation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "home"
            self.assertEqual(config_path("actions.local.json", env={"RA2YR_AGENT_HOME": str(root)}),
                             root / "config/actions.local.json")
            self.assertFalse(root.exists())
            self.assertEqual(config_path("actions.local.json", env={}).parent.name, "config")


class ConfigDiscoveryTests(unittest.TestCase):
    def test_home_defaults_and_explicit_config_override(self):
        from ra2yr_agent.runtime.instance import default_config_path
        from ra2yr_agent.mcp.config import load_settings
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            with patch.dict(os.environ, {"RA2YR_AGENT_HOME": str(home)}, clear=True):
                self.assertEqual(default_config_path(), home / "config/game-runtime.local.json")
                self.assertIsNone(load_settings().source)
                self.assertFalse(home.exists())
                (home / "config").mkdir(parents=True)
                actions = home / "config/actions.local.json"
                actions.write_text('{"default": false}', encoding="utf-8")
                self.assertEqual(load_settings().source, str(actions))
                self.assertFalse(load_settings().enabled)
                with patch.dict(os.environ, {"RA2YR_GAME_CONFIG": str(home / "explicit.json")}):
                    self.assertEqual(default_config_path(), home / "explicit.json")


if __name__ == "__main__":
    unittest.main()
