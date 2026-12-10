"""Setup orchestration and storage safety without builds or DSH installation."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import call, patch

from scripts import release, setup
from ra2yr_agent.actions import ACTION_NAMES
from ra2yr_agent.mcp.config import load_settings
from ra2yr_agent.paths import AREAS, AgentHome, HOME_ENV


class SetupTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.home = AgentHome(self.base / "home")
        environment = patch.dict(os.environ, {HOME_ENV: str(self.home.root)})
        environment.start()
        self.addCleanup(environment.stop)

    def main(self, *args):
        self.stdout, self.stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(self.stdout), redirect_stderr(self.stderr):
            return setup.main(list(args))

    def config(self, name):
        return self.home.file("config", name)

    def import_sources(self):
        game = self.base / "game.json"
        game.write_text(json.dumps({
            "source_dir": str(self.base / "source"),
            "instances_root": str(self.base / "instances"),
            "spawner_archive": str(self.base / "spawner.zip"),
            "map_file": str(self.base / "map.map"),
            "artifacts_dir": str(self.base / "artifacts"),
            "windows_python": "python.exe",
        }), encoding="utf-8")
        actions = self.base / "actions.json"
        actions.write_text('{"default": false, "tools": {}}\n', encoding="utf-8")
        return game, actions

    def test_init_creates_all_areas_and_templates(self):
        self.assertFalse(self.home.root.exists())
        self.assertEqual(self.main("init"), 0)
        self.assertEqual({p.name for p in self.home.root.iterdir()}, AREAS)
        self.assertTrue(all(self.home.directory(area).is_dir() for area in AREAS))
        game = json.loads(self.config("game-runtime.local.json").read_text())
        self.assertNotIn("target_dir", game)
        self.assertEqual(game["instances_root"], "")
        self.assertEqual(game["artifacts_dir"], str(setup.ROOT / "build/game-runtime/artifacts"))
        self.assertEqual(game["windows_python"], "python.exe")
        for key in ("source_dir", "spawner_archive", "map_file"):
            self.assertIn(key, game)
        self.assertEqual(json.loads(self.config("actions.local.json").read_text()),
                         {"default": True, "tools": {}})

    def test_init_enables_every_builtin_action(self):
        self.assertEqual(self.main("init"), 0)
        settings = load_settings(self.config("actions.local.json"))
        self.assertTrue(ACTION_NAMES)
        self.assertEqual(settings.enabled, ACTION_NAMES)
        self.assertEqual(settings.disabled, frozenset())

    def test_second_init_preserves_existing_configuration_bytes(self):
        self.assertEqual(self.main("init"), 0)
        expected = {"game-runtime.local.json": b"user-owned game data\n",
                    "actions.local.json": b'{"default":false}\n'}
        for name, data in expected.items():
            self.config(name).write_bytes(data)
        self.assertEqual(self.main("init"), 0)
        self.assertEqual(self.stdout.getvalue().count("preserved "), 2)
        for name, data in expected.items():
            self.assertEqual(self.config(name).read_bytes(), data)

    def test_invalid_or_missing_home_rejected_without_writes(self):
        marker = self.base / "file"
        marker.write_bytes(b"keep")
        for value in ("relative", "~/agent", "C:\\agent", str(self.base / "x/../bad"), str(marker)):
            with self.subTest(home=value):
                self.assertNotEqual(self.main("--home", value, "init"), 0)
                self.assertEqual(set(self.base.iterdir()), {marker})
                self.assertEqual(marker.read_bytes(), b"keep")
        for value in (None, ""):
            with self.subTest(home=value), patch.dict(os.environ):
                os.environ.pop(HOME_ENV, None)
                if value is not None:
                    os.environ[HOME_ENV] = value
                self.assertNotEqual(self.main("init"), 0)
                self.assertEqual(set(self.base.iterdir()), {marker})

    def test_symlink_home_or_ancestor_rejected_without_writes(self):
        outside = self.base / "outside"
        outside.mkdir()
        alias = self.base / "alias"
        alias.symlink_to(outside, target_is_directory=True)
        for target in (alias, alias / "nested"):
            with self.subTest(target=target):
                self.assertNotEqual(self.main("--home", str(target), "init"), 0)
                self.assertEqual(list(outside.iterdir()), [])
                self.assertFalse(self.home.root.exists())

    def test_symlink_storage_areas_rejected_before_creating_other_areas(self):
        self.home.root.mkdir()
        outside = self.base / "outside"
        outside.mkdir()
        for area in sorted(AREAS):
            with self.subTest(area=area):
                alias = self.home.root / area
                alias.symlink_to(outside, target_is_directory=True)
                try:
                    self.assertNotEqual(self.main("init"), 0)
                    self.assertEqual(list(self.home.root.iterdir()), [alias])
                    self.assertEqual(list(outside.iterdir()), [])
                finally:
                    alias.unlink()

    def test_symlink_config_files_rejected_and_targets_preserved(self):
        self.home.directory("config", create=True)
        outside = self.base / "keep.json"
        outside.write_bytes(b"keep")
        for name in ("game-runtime.local.json", "actions.local.json"):
            with self.subTest(name=name):
                alias = self.home.root / "config" / name
                alias.symlink_to(outside)
                try:
                    self.assertNotEqual(self.main("init"), 0)
                    self.assertEqual(outside.read_bytes(), b"keep")
                    self.assertEqual(list(self.home.root.iterdir()), [self.home.root / "config"])
                    self.assertEqual(list(alias.parent.iterdir()), [alias])
                finally:
                    alias.unlink()

    def test_import_requires_explicit_confirmation(self):
        game, actions = self.import_sources()
        before = {p: p.read_bytes() for p in (game, actions)}
        for option, source in (("--import-config", game), ("--import-actions", actions)):
            with self.subTest(option=option):
                self.assertNotEqual(self.main("init", option, str(source)), 0)
                self.assertIn("--confirm-import", self.stderr.getvalue())
                self.assertFalse(self.home.root.exists())
        self.assertEqual({p: p.read_bytes() for p in before}, before)

    def test_confirmed_import_copies_exact_bytes_and_preserves_sources(self):
        game, actions = self.import_sources()
        before = {p: p.read_bytes() for p in (game, actions)}
        self.assertEqual(self.main("init", "--import-config", str(game),
                                   "--import-actions", str(actions), "--confirm-import"), 0)
        for source, name in ((game, "game-runtime.local.json"), (actions, "actions.local.json")):
            self.assertEqual(self.config(name).read_bytes(), before[source])
            self.assertEqual(source.read_bytes(), before[source])

    def test_import_actions_validates_against_packaged_actions_only(self):
        # A stray home learning tree must never be loaded by the importer.
        other = self.base / "unrelated-home" / "learning" / "actions"
        other.mkdir(parents=True)
        (other / "broken.py").write_text("raise RuntimeError('unrelated HOME must not be loaded')\n")
        actions = self.base / "actions.json"
        actions.write_text('{"default": true, "tools": {}}')
        with patch.dict(os.environ, {HOME_ENV: str(other.parents[1])}):
            self.assertEqual(self.main("--home", str(self.home.root), "init", "--import-actions",
                                       str(actions), "--confirm-import"), 0)
        self.assertEqual(self.config("actions.local.json").read_bytes(), actions.read_bytes())

    def test_import_never_overwrites_existing_files(self):
        game, actions = self.import_sources()
        for name, option, source in (("game-runtime.local.json", "--import-config", game),
                                     ("actions.local.json", "--import-actions", actions)):
            with self.subTest(name=name):
                home = AgentHome(self.base / name)
                destination = home.file("config", name, create_parent=True)
                destination.write_bytes(b"user data")
                self.assertNotEqual(self.main("--home", str(home.root), "init", option,
                                              str(source), "--confirm-import"), 0)
                self.assertEqual(destination.read_bytes(), b"user data")
                self.assertEqual(list(home.root.iterdir()), [destination.parent])
                self.assertEqual(list(destination.parent.iterdir()), [destination])

    def test_invalid_imports_do_not_partially_initialize(self):
        game, actions = self.import_sources()
        valid_game = game.read_bytes()
        cases = ((game, b"{"), (game, b"[]"), (game, b"{}"),
                 (actions, b"{"), (actions, b"[]"),
                 (actions, b'{"default":"yes"}'),
                 (actions, b'{"tools":{"not-a-real-action":true}}'))
        for source, data in cases:
            with self.subTest(source=source.name, data=data):
                game.write_bytes(valid_game)
                actions.write_bytes(b'{"default":true}')
                source.write_bytes(data)
                self.assertNotEqual(self.main("init", "--import-config", str(game),
                                              "--import-actions", str(actions), "--confirm-import"), 0)
                self.assertFalse(self.home.root.exists())
                self.assertEqual(source.read_bytes(), data)
        self.assertNotEqual(self.main("init", "--import-config", str(self.base / "missing"),
                                      "--confirm-import"), 0)
        self.assertFalse(self.home.root.exists())

    def test_environment_pins_paths_and_preserves_unrelated_variables(self):
        expected = {HOME_ENV: str(self.home.root),
                    "RA2YR_GAME_CONFIG": str(self.config("game-runtime.local.json")),
                    "RA2YR_ACTIONS_CONFIG": str(self.config("actions.local.json")),
                    "RA2YR_AGENT_ROOT": str(setup.ROOT), "RA2YR_PYTHON": sys.executable}
        inherited = {key: "stale" for key in expected}
        inherited.update(UNRELATED="keep", PATH="custom-path", HOME="user-home")
        with patch.dict(os.environ, inherited, clear=True):
            self.assertEqual(setup.environment(self.home), {**inherited, **expected})
            self.assertEqual(dict(os.environ), inherited)
        self.assertFalse(self.home.root.exists())

    def test_env_exports_round_trip_through_shell_without_injection(self):
        root = self.base / "space ' $(touch INJECTED) home"
        self.assertEqual(self.main("--home", str(root), "init"), 0)
        self.assertEqual(self.main("--home", str(root), "env"), 0)
        exports = self.stdout.getvalue()
        script = exports + '\nexec "$RA2YR_PYTHON" -c \'import json,os; print(json.dumps(dict(os.environ)))\'\n'
        result = subprocess.run(["/bin/sh", "-c", script], cwd=self.base,
                                capture_output=True, text=True, check=True)
        actual = json.loads(result.stdout)
        expected = setup.environment(AgentHome(root))
        for key in (HOME_ENV, "RA2YR_GAME_CONFIG", "RA2YR_ACTIONS_CONFIG", "RA2YR_AGENT_ROOT", "RA2YR_PYTHON"):
            self.assertEqual(actual[key], expected[key])
        self.assertFalse((self.base / "INJECTED").exists())

    def test_run_real_child_inherits_environment_cwd_and_failure_status(self):
        self.assertEqual(self.main("init"), 0)
        output = self.base / "child.json"
        code = ("import json,os,pathlib,sys; "
                "pathlib.Path(sys.argv[1]).write_text(json.dumps({'cwd':os.getcwd(),"
                "'env':dict(os.environ),'args':sys.argv[2:]})); sys.exit(23)")
        with patch.dict(os.environ, {"SETUP_TEST_KEEP": "inherited"}):
            self.assertEqual(self.main("run", "--", sys.executable, "-c", code,
                                       str(output), "literal space ' ; $(false)"), 23)
            expected = setup.environment(self.home)
        child = json.loads(output.read_text())
        self.assertEqual(child["cwd"], str(setup.ROOT))
        for key in (HOME_ENV, "RA2YR_GAME_CONFIG", "RA2YR_ACTIONS_CONFIG", "RA2YR_AGENT_ROOT", "RA2YR_PYTHON", "SETUP_TEST_KEEP"):
            self.assertEqual(child["env"][key], expected[key])
        self.assertEqual(child["args"], ["literal space ' ; $(false)"])

    def test_build_and_prepare_construct_argv_and_propagate_failure(self):
        self.assertEqual(self.main("init"), 0)
        cases = ((["build"], [sys.executable, str(setup.ROOT / "scripts/build_engine.py"), "--jobs", "4"]),
                 (["build", "--jobs", "2", "--reuse"], [sys.executable, str(setup.ROOT / "scripts/build_engine.py"), "--jobs", "2", "--reuse"]),
                 (["build", "--component", "ddraw", "--jobs", "3"], [sys.executable, str(setup.ROOT / "scripts/build_ddraw.py"), "--jobs", "3"]),
                 (["prepare"], [sys.executable, str(setup.ROOT / "scripts/prepare_game.py"), "--config", str(self.config("game-runtime.local.json"))]),
                 (["prepare", "--update", "--only", "spawn.ini,instance.json"], [sys.executable, str(setup.ROOT / "scripts/prepare_game.py"), "--config", str(self.config("game-runtime.local.json")), "--update", "--only", "spawn.ini,instance.json"]))
        for args, expected in cases:
            with self.subTest(args=args), patch.object(setup, "run", return_value=17) as run:
                self.assertEqual(self.main(*args), 17)
                run.assert_called_once_with(expected, self.home)

    def test_invalid_stage_options_do_not_run_commands(self):
        self.assertEqual(self.main("init"), 0)
        for args in (("build", "--jobs", "0"), ("build", "--jobs", "-1"),
                     ("build", "--component", "ddraw", "--reuse"),
                     ("prepare", "--only", "spawn.ini"), ("run", "--")):
            with self.subTest(args=args), patch.object(setup, "run") as run:
                self.assertNotEqual(self.main(*args), 0)
                run.assert_not_called()

    def test_plugin_build_install_argv_and_failure_short_circuit(self):
        self.assertEqual(self.main("init"), 0)
        dsh_root = self.base / "DSH checkout"
        build = ["node", str(setup.PLUGIN / "build.mjs"), "build", "--dsh-root", str(dsh_root)]
        install = ["dsh", "plugin", "add", str(setup.PLUGIN), "--profile", "test-profile"]
        args = ["plugin", "--dsh-root", str(dsh_root)]
        with patch.object(setup, "run", return_value=0) as run:
            self.assertEqual(self.main(*args), 0)
            run.assert_called_once_with(build, self.home)
        for codes, expected in (([19], 19), ([0, 7], 7), ([0, 0], 0)):
            with self.subTest(codes=codes), patch.object(setup, "run", side_effect=codes) as run:
                self.assertEqual(self.main(*args, "--install", "--profile", "test-profile"), expected)
                calls = [call(build, self.home)]
                if len(codes) == 2:
                    calls.append(call(install, self.home))
                self.assertEqual(run.call_args_list, calls)

    def test_build_checks_versions_and_target_libraries(self):
        library = self.base / "target-library.a"
        library.write_bytes(b"fixture")
        def probe(argv, **_):
            value = "libprotoc 3.21.12" if argv[0] == "protoc" else str(library)
            return subprocess.CompletedProcess(argv, 0, value + "\n", "")
        with patch.object(setup.platform, "system", return_value="Linux"), \
                patch.object(setup.platform, "release", return_value="microsoft-WSL2"), \
                patch.object(setup.shutil, "which", side_effect=lambda name: "/tools/" + name), \
                patch.object(setup.subprocess, "run", side_effect=probe):
            checks = setup.check(self.home, "build")
            # The platform's fixed zlib header path is deliberately checked for real.
            self.assertTrue(all(ok for ok, name in checks if name != "MinGW zlib headers"))
            with patch.object(setup.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "wrong\n", "")):
                failures = [name for ok, name in setup.check(self.home, "build") if not ok]
                self.assertIn("protoc must be 3.21.12", failures)
                self.assertIn("MinGW target library: libz.a", failures)
        self.assertFalse(self.home.root.exists())

    def test_windows_python_absolute_paths_translate_without_execution(self):
        executable = self.base / "Python with spaces" / "python.exe"
        executable.parent.mkdir()
        executable.write_bytes(b"fixture")
        for value in (r"D:\Python with spaces\python.exe", r"D:/Python with spaces/python.exe",
                      r"\\server\share\Python with spaces\python.exe"):
            with self.subTest(value=value), patch.object(setup.subprocess, "run",
                    return_value=subprocess.CompletedProcess([], 0, str(executable) + "\n", "")) as run:
                self.assertTrue(setup.windows_python_exists(value))
                run.assert_called_once_with(["wslpath", "-u", value], capture_output=True,
                                            text=True, timeout=15, check=False)

    def test_windows_python_translation_failures_and_missing_files_are_rejected(self):
        value = r"D:\Python\python.exe"
        for code, output in ((1, str(self.base)), (0, ""), (0, "relative/python.exe"),
                             (0, str(self.base)), (0, str(self.base / "missing.exe"))):
            with self.subTest(code=code, output=output), patch.object(setup.subprocess, "run",
                    return_value=subprocess.CompletedProcess([], code, output, "")):
                self.assertFalse(setup.windows_python_exists(value))
        for error in (FileNotFoundError("wslpath"), subprocess.TimeoutExpired("wslpath", 15)):
            with self.subTest(error=error), patch.object(setup.subprocess, "run", side_effect=error):
                self.assertFalse(setup.windows_python_exists(value))

    def test_windows_python_native_file_and_command_lookup_do_not_translate(self):
        executable = self.base / "python.exe"
        executable.write_bytes(b"fixture")
        with patch.object(setup.subprocess, "run") as run, \
                patch.object(setup.shutil, "which", return_value="/tools/python.exe"):
            self.assertTrue(setup.windows_python_exists(str(executable)))
            self.assertTrue(setup.windows_python_exists("python.exe"))
            run.assert_not_called()
        with patch.object(setup.shutil, "which", return_value=None):
            self.assertFalse(setup.windows_python_exists("missing-python.exe"))

    def test_prepare_checks_game_archive_map_and_artifact_inputs(self):
        game, _ = self.import_sources()
        document = json.loads(game.read_text())
        source = Path(document["source_dir"])
        source.mkdir()
        for name in ("gamemd.exe", "BINKW32.DLL", "Blowfish.dll", "RA2MD.INI", "resources.mix"):
            (source / name).write_bytes(b"fixture")
        archive = Path(document["spawner_archive"])
        archive.write_bytes(b"archive fixture")
        Path(document["map_file"]).write_bytes(b"[Map]\n[Basic]\n")
        artifacts = Path(document["artifacts_dir"])
        artifacts.mkdir()
        import hashlib
        entries = {}
        for name in ("libra2yrcpp.dll", "ra2yrcppcli.exe", "addscn.exe"):
            data = b"fixture"
            (artifacts / name).write_bytes(data)
            entries[name] = {"sha256": hashlib.sha256(data).hexdigest(), "size_bytes": len(data)}
        (artifacts / "manifest.json").write_text(json.dumps({
            "source_revision": "revision", "source_fingerprint": "fingerprint",
            "files": entries}))
        windows = self.base / "python.exe"
        windows.write_bytes(b"fixture")
        document["windows_python"] = str(windows)
        game.write_text(json.dumps(document))
        self.assertEqual(self.main("init", "--import-config", str(game), "--confirm-import"), 0)
        with patch.object(setup.platform, "system", return_value="Linux"), \
                patch.object(setup.platform, "release", return_value="microsoft-WSL2"), \
                patch.object(setup.shutil, "which", return_value="/tools/wslpath"), \
                patch.object(setup.runtime_platform, "powershell_available", return_value=True), \
                patch.object(setup, "iced_x86_available", return_value=True), \
                patch.object(setup.prepare_game, "SPAWNER_ARCHIVE_SHA256", hashlib.sha256(archive.read_bytes()).hexdigest()):
            self.assertTrue(all(ok for ok, _ in setup.check(self.home, "prepare")))
            config = self.config("game-runtime.local.json")
            document["windows_python"] = r"D:\Python with spaces\python.exe"
            config.write_text(json.dumps(document))
            with patch.object(setup.subprocess, "run", return_value=subprocess.CompletedProcess(
                    [], 0, str(windows) + "\n", "")) as translate:
                self.assertTrue(all(ok for ok, _ in setup.check(self.home, "prepare")))
                self.assertEqual(translate.call_args.args[0], ["wslpath", "-u", document["windows_python"]])
            self.assertEqual(json.loads(config.read_text())["windows_python"], document["windows_python"])
            document["windows_python"] = str(windows)
            config.write_text(json.dumps(document))
            archive.write_bytes(b"changed")
            Path(document["map_file"]).write_bytes(b"container\0")
            failures = [name for ok, name in setup.check(self.home, "prepare") if not ok]
            self.assertIn("validated input: spawner_archive", failures)
            self.assertIn("validated input: map_file", failures)

    def test_iced_x86_probe_uses_the_configured_windows_python(self):
        with patch.object(setup.runtime_platform, "is_windows", return_value=True), \
                patch.object(setup.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as run:
            self.assertTrue(setup.iced_x86_available(r"D:\Python\python.exe"))
        self.assertEqual(run.call_args.args[0],
                         [r"D:\Python\python.exe", "-B", "-c", "import iced_x86"])
        with patch.object(setup.runtime_platform, "is_windows", return_value=True), \
                patch.object(setup.subprocess, "run", return_value=subprocess.CompletedProcess([], 1)):
            self.assertFalse(setup.iced_x86_available("python.exe"))

    def test_artifacts_install_updates_config_and_doctor_verifies(self):
        self.assertEqual(self.main("init"), 0)
        artifacts = self.base / "built"
        artifacts.mkdir()
        entries = {}
        for name in release.ENGINE_FILES:
            data = b"MZ" + name.encode()
            (artifacts / name).write_bytes(data)
            entries[name] = {"sha256": __import__("hashlib").sha256(data).hexdigest()}
        (artifacts / "manifest.json").write_text(json.dumps({
            "source_revision": "revision", "source_fingerprint": "fingerprint",
            "files": entries}))
        archive = self.base / "release.zip"
        release.package(artifacts, archive, "0.1.0", without_ddraw=True)
        destination = self.base / "release-install"
        self.assertEqual(self.main("artifacts", "install", "--archive", str(archive),
                                   "--dest", str(destination), "--json"), 0)
        config = json.loads(self.config("game-runtime.local.json").read_text())
        self.assertEqual(config["artifacts_dir"], str(destination))
        self.assertEqual(self.main("artifacts", "verify", "--dir", str(destination), "--json"), 0)
        with patch.object(setup.platform, "system", return_value="Linux"), \
                patch.object(setup.platform, "release", return_value="microsoft-WSL2"):
            code = self.main("doctor", "--stage", "artifacts", "--json")
        self.assertEqual(code, 0, self.stdout.getvalue())

    def test_doctor_target_checks_reject_overlap_and_cross_device(self):
        source = self.base / "source"
        source.mkdir()
        artifacts = self.base / "artifacts"
        artifacts.mkdir()
        checks = setup._target_checks({"target_dir": str(source)}, self.home, source, artifacts)
        self.assertTrue(any(not ok and "overlap" in message for ok, message in checks))
        with patch.object(setup, "_same_device", return_value=False):
            checks = setup._target_checks({"target_dir": str(self.base / "target")},
                                          self.home, source, artifacts)
        self.assertTrue(any(not ok and "filesystem" in message for ok, message in checks))

    def test_workspace_init_creates_updates_and_preserves_agent_files(self):
        root = self.base / "agents"
        self.assertEqual(self.main("workspace", "init", "--root", str(root),
                                   "--name", "player-a", "--json"), 0)
        target = root / "player-a"
        self.assertTrue((target / "AGENTS.md").is_file())
        self.assertTrue((target / "notes").is_dir())
        self.assertTrue((target / "helpers").is_dir())
        payload = json.loads(self.stdout.getvalue())
        self.assertEqual(payload["action"], "created")
        self.assertEqual(payload["workspace"], str(target.resolve()))
        (target / "AGENTS.md").write_text("# 我自己的约定\n", encoding="utf-8")
        self.assertEqual(self.main("workspace", "init", "--root", str(root),
                                   "--name", "player-a", "--update", "--json"), 0)
        self.assertEqual((target / "AGENTS.md").read_text(encoding="utf-8"),
                         "# 我自己的约定\n")
        self.assertEqual(json.loads(self.stdout.getvalue())["action"], "updated")

    def test_workspace_rejects_unsafe_paths_and_nonempty_directories(self):
        self.assertNotEqual(self.main("workspace", "init", "--root", "relative",
                                      "--name", "player-a", "--json"), 0)
        self.assertIn("absolute", self.stdout.getvalue())
        self.assertNotEqual(self.main("workspace", "init", "--root", str(self.base),
                                      "--name", "../evil", "--json"), 0)
        self.assertIn("single directory", self.stdout.getvalue())
        target = self.base / "unmanaged"
        target.mkdir()
        (target / "notes.md").write_text("mine")
        self.assertNotEqual(self.main("workspace", "init", "--root", str(self.base),
                                      "--name", "unmanaged", "--json"), 0)
        self.assertIn("not empty", self.stdout.getvalue())
        self.assertEqual((target / "notes.md").read_text(), "mine")

    def test_workspace_does_not_require_agent_home(self):
        with patch.dict(os.environ, {HOME_ENV: ""}):
            self.assertEqual(self.main("workspace", "init", "--root", str(self.base / "agents"),
                                       "--name", "player-a", "--json"), 0)
        self.assertTrue((self.base / "agents" / "player-a" / "AGENTS.md").is_file())

    def test_relative_plugin_root_rejected_before_changing_cwd(self):
        self.assertEqual(self.main("init"), 0)
        with patch.object(setup, "run") as run:
            self.assertNotEqual(self.main("plugin", "--dsh-root", "relative-checkout"), 0)
            self.assertIn("absolute", self.stderr.getvalue())
            run.assert_not_called()

    def test_plugin_install_without_profile_rejects_before_build(self):
        self.assertEqual(self.main("init"), 0)
        with patch.object(setup, "run") as run:
            self.assertNotEqual(self.main("plugin", "--dsh-root", str(self.base), "--install"), 0)
            self.assertIn("--profile", self.stderr.getvalue())
            run.assert_not_called()

    def test_uninitialized_stages_rejected_without_running_or_creating_home(self):
        for args in (("env",), ("verify",), ("run", "--", sys.executable), ("build",), ("prepare",),
                     ("plugin", "--dsh-root", str(self.base))):
            with self.subTest(args=args), patch.object(setup, "run") as run:
                self.assertNotEqual(self.main(*args), 0)
                run.assert_not_called()
                self.assertFalse(self.home.root.exists())

    def test_read_only_checks_report_missing_dependencies_without_creating_home(self):
        for stage in ("build", "prepare", "dsh"):
            with self.subTest(stage=stage), patch.object(setup.shutil, "which", return_value=None), \
                    patch.object(setup.subprocess, "run") as run:
                self.assertNotEqual(self.main("check", "--stage", stage), 0)
                self.assertIn("MISSING:", self.stdout.getvalue())
                self.assertFalse(self.home.root.exists())
                self.assertEqual(list(self.base.iterdir()), [])
                run.assert_not_called()

    def test_init_path_settings_fill_config_and_json(self):
        source = self.base / "source"
        target = self.base / "target"
        archive = self.base / "spawner.zip"
        map_file = self.base / "map.map"
        maps_dir = self.base / "maps"
        artifacts = self.base / "artifacts"
        self.assertEqual(self.main("init", "--source-dir", str(source), "--target-dir", str(target),
                                   "--spawner-archive", str(archive), "--map-file", str(map_file),
                                   "--maps-dir", str(maps_dir),
                                   "--artifacts-dir", str(artifacts), "--windows-python", "python.exe",
                                   "--json"), 0)
        document = json.loads(self.config("game-runtime.local.json").read_text())
        self.assertEqual(document["source_dir"], str(source))
        self.assertEqual(document["target_dir"], str(target))
        self.assertEqual(document["spawner_archive"], str(archive))
        self.assertEqual(document["map_file"], str(map_file))
        self.assertEqual(document["maps_dir"], str(maps_dir))
        self.assertEqual(document["artifacts_dir"], str(artifacts))
        self.assertEqual(document["windows_python"], "python.exe")
        self.assertNotIn("instances_root", document)
        payload = json.loads(self.stdout.getvalue())
        self.assertTrue(payload["ok"])
        self.assertEqual([item["action"] for item in payload["messages"]], ["created", "created"])

    def test_init_rejects_relative_and_conflicting_settings_before_writing(self):
        self.assertNotEqual(self.main("init", "--source-dir", "relative"), 0)
        self.assertIn("absolute path", self.stderr.getvalue())
        self.assertFalse(self.home.root.exists())
        with self.assertRaises(ValueError):
            setup._apply_settings({}, {"target_dir": str(self.base / "a"),
                                      "instances_root": str(self.base / "b")})
        game, _ = self.import_sources()
        self.assertNotEqual(self.main("init", "--import-config", str(game), "--confirm-import",
                                      "--source-dir", str(self.base / "source")), 0)
        self.assertIn("cannot be combined", self.stderr.getvalue())
        self.assertFalse(self.home.root.exists())

    def test_env_outputs_posix_powershell_and_json(self):
        self.assertEqual(self.main("init"), 0)
        self.assertEqual(self.main("env", "--format", "powershell"), 0)
        self.assertIn("$env:RA2YR_AGENT_HOME = '", self.stdout.getvalue())
        self.assertEqual(self.main("env", "--format", "json"), 0)
        payload = json.loads(self.stdout.getvalue())
        self.assertEqual(set(payload), set(setup.ENV_KEYS))
        self.assertEqual(payload[HOME_ENV], str(self.home.root))

    def test_doctor_and_check_json_report_stage_and_ok(self):
        with patch.object(setup, "check", return_value=[(True, "first"), (False, "second")]) as check:
            self.assertNotEqual(self.main("doctor", "--json"), 0)
            payload = json.loads(self.stdout.getvalue())
            self.assertEqual(payload["stage"], "prepare")
            self.assertFalse(payload["ok"])
            self.assertEqual(payload["checks"], [{"ok": True, "message": "first"},
                                                 {"ok": False, "message": "second"}])
            check.assert_called_once_with(self.home, "prepare")
        with patch.object(setup, "check", return_value=[(True, "ok")]):
            self.assertEqual(self.main("check", "--stage", "build", "--json"), 0)
            self.assertEqual(json.loads(self.stdout.getvalue())["stage"], "build")

    def test_verify_runs_dry_run_and_optional_game_query(self):
        self.assertEqual(self.main("init"), 0)
        success = subprocess.CompletedProcess([], 0, "PASS handshake\n", "")
        with patch.object(setup, "run_capture", return_value=success) as capture:
            self.assertEqual(self.main("verify", "--json"), 0)
            payload = json.loads(self.stdout.getvalue())
            self.assertTrue(payload["ok"])
            self.assertEqual([item["name"] for item in payload["checks"]], ["mcp-dry-run"])
            self.assertEqual(capture.call_count, 1)
        failure = subprocess.CompletedProcess([], 1, "", "connection refused\n")
        with patch.object(setup, "run_capture", side_effect=[success, failure]) as capture:
            self.assertNotEqual(self.main("verify", "--game", "--port", "14522", "--json"), 0)
            payload = json.loads(self.stdout.getvalue())
            self.assertEqual([item["name"] for item in payload["checks"]],
                             ["mcp-dry-run", "game-read"])
            self.assertIn("connection refused", payload["checks"][1]["stderr"])
            self.assertEqual(capture.call_count, 2)

    def test_verify_rejects_invalid_port_without_running_children(self):
        self.assertEqual(self.main("init"), 0)
        with patch.object(setup, "run_capture") as capture:
            self.assertNotEqual(self.main("verify", "--port", "0"), 0)
            self.assertIn("--port", self.stderr.getvalue())
            capture.assert_not_called()


if __name__ == "__main__":
    unittest.main()
