"""Exercise learning CLI entry points offline, with exclusively temporary HOME data."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from ra2yr_agent.actions import ACTION_NAMES
from ra2yr_agent.learning.actions import load_learning_actions
from ra2yr_agent.learning.workspace import initialize_learning
from ra2yr_agent.mcp.catalog import LIFECYCLE_NAMES
from ra2yr_agent.paths import AgentHome


def tree_bytes(root):
    result = {}
    for parent, directories, files in os.walk(root, followlinks=False):
        for name in directories + files:
            path = Path(parent) / name
            result[path.relative_to(root).as_posix()] = (
                ("link", os.readlink(path)) if path.is_symlink() else
                ("directory",) if path.is_dir() else ("file", path.read_bytes()))
    return result


@unittest.skipUnless(shutil.which("git"), "learning initialization requires temporary Git")
class LearningScaffoldTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="learning-scaffold-")
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.home = AgentHome(self.base / "home")
        self.root = self.home.root / "learning"
        environment = {key: value for key, value in os.environ.items()
                       if not key.startswith(("RA2YR_", "GIT_", "PYTHON"))}
        environment.update(HOME=str(self.base / "user"), XDG_CONFIG_HOME=str(self.base / "xdg"),
                           RA2YR_AGENT_HOME=str(self.home.root), PYTHONDONTWRITEBYTECODE="1",
                           GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        environment_patch = patch.dict(os.environ, environment, clear=True)
        environment_patch.start()
        self.addCleanup(environment_patch.stop)
        initialize_learning(self.home)
        self.cwd = self.base / "unrelated-cwd"
        self.cwd.mkdir()
        config = self.home.root / "config"
        config.mkdir()
        self.config = config / "actions.local.json"
        self.config.write_text('{"default": true, "tools": {}}\n')
        self.protected = {str(path): path.read_bytes()
                          for directory in (ROOT / "scripts", ROOT / "src", ROOT / "game-knowledge")
                          for path in directory.rglob("*") if path.is_file() and not path.is_symlink()}
        self.addCleanup(self.assert_project_unchanged)

    def assert_project_unchanged(self):
        current = {str(path): path.read_bytes()
                   for directory in (ROOT / "scripts", ROOT / "src", ROOT / "game-knowledge")
                   for path in directory.rglob("*") if path.is_file() and not path.is_symlink()}
        self.assertEqual(current, self.protected, "learning commands modified project sources or bytecode")

    def cli(self, script, *args, linked=False, env=None):
        path = self.root / "dev" / script if linked else ROOT / "scripts" / script
        return subprocess.run([sys.executable, "-B", str(path), *args], cwd=self.cwd,
                              env={**os.environ, **(env or {})}, capture_output=True,
                              text=True, timeout=30)

    def generate(self, name="offline_probe", description="离线动作", *args, linked=False):
        return self.cli("new_action.py", "--learning-root", str(self.root), "--name", name,
                        "--description", description, *args, linked=linked)

    def check(self, *args, linked=False, env=None):
        return self.cli("check_actions.py" if linked else "check_learning.py",
                        "--learning-root", str(self.root), *args, linked=linked, env=env)

    def assert_success(self, result):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def manifest(self):
        return json.loads((self.home.root / "learning" / "actions.json").read_text())

    def save_manifest(self, manifest):
        target = self.home.root / "learning" / "actions.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")

    def test_failed_manifest_update_rolls_back_only_unchanged_new_module(self):
        from scripts import new_action
        self.assert_success(self.generate("seed_probe", "种子动作。"))
        before = (self.home.root / "learning" / "actions.json").read_bytes()
        with patch.object(new_action.os, "replace", side_effect=OSError("simulated manifest failure")):
            with self.assertRaisesRegex(OSError, "manifest failure"):
                new_action.generate(self.root, "retry_probe", "重试测试动作。", [], [])
        self.assertFalse((self.home.root / "learning/actions/retry_probe.py").exists())
        self.assertEqual((self.home.root / "learning" / "actions.json").read_bytes(), before)
        self.assertFalse(list(self.root.glob(".actions-*.json")))
        target = new_action.generate(self.root, "retry_probe", "重试测试动作。", [], [])
        self.assertTrue(target.is_file())
        def edited_module_then_fail(*_):
            (self.home.root / "learning/actions/edited_probe.py").write_text("# externally edited\n")
            raise OSError("simulated manifest failure")
        with patch.object(new_action.os, "replace", side_effect=edited_module_then_fail):
            with self.assertRaises(OSError):
                new_action.generate(self.root, "edited_probe", "保留外部修改。", [], [])
        self.assertEqual((self.home.root / "learning/actions/edited_probe.py").read_text(), "# externally edited\n")

    def test_explicit_absolute_root_required_without_any_writes(self):
        before = tree_bytes(self.home.root)
        for args in ((), ("--learning-root", "learning", "--name", "probe", "--description", "测试"),
                     ("--learning-root", str(self.home.root), "--name", "probe", "--description", "测试")):
            with self.subTest(args=args):
                result = self.cli("new_action.py", *args)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(tree_bytes(self.home.root), before)

    def test_linked_generator_and_checker_work_from_unrelated_cwd(self):
        self.assert_success(self.generate(linked=True))
        self.assert_success(self.check(linked=True))
        self.assertEqual(list(self.cwd.iterdir()), [])

    def test_generated_unicode_quoted_descriptions_and_complete_parameter_schema(self):
        description = '中文“描述”与单引号\' 双引号"、换行\n结束'
        result = self.generate("quoted_probe", description,
                               "--param", 'text:str=中文"文字\'说明',
                               "--param", "count:int=数量", "--param", "ratio:number=比例",
                               "--param", "active:boolean=启用", "--param", "ids:int[]=编号",
                               "--param", "labels:str[]=标签", "--param", "mode:enum:进攻|防守=模式",
                               "--optional", "labels")
        self.assert_success(result)
        loaded = load_learning_actions(home=self.home.root)
        action = next(item for item in loaded.actions if item.name == "quoted_probe")
        self.assertEqual(action.description, description)
        schema = action.input_schema
        self.assertEqual(schema["type"], "object")
        self.assertIs(schema["additionalProperties"], False)
        self.assertEqual(schema["required"], ["text", "count", "ratio", "active", "ids", "mode"])
        properties = schema["properties"]
        self.assertEqual(properties["text"], {"type": "string", "description": '中文"文字\'说明'})
        self.assertEqual(properties["count"]["type"], "integer")
        self.assertEqual(properties["ratio"]["type"], "number")
        self.assertEqual(properties["active"]["type"], "boolean")
        self.assertEqual(properties["ids"], {"type": "array", "minItems": 1, "uniqueItems": True,
                                             "items": {"type": "integer"}, "description": "编号"})
        self.assertEqual(properties["labels"]["items"], {"type": "string"})
        self.assertEqual(properties["mode"]["enum"], ["进攻", "防守"])
        self.assertNotIn("quoted_probe", loaded.enabled)
        self.assertIn("quoted_probe", loaded.disabled)
        self.assertIn("quoted_probe.py", self.manifest()["modules"])
        self.assertIs(self.manifest()["tools"]["quoted_probe"], False)
        with self.assertRaises(NotImplementedError):
            action.invoke(object(), {})
        self.assert_success(self.check())

    def test_duplicate_builtin_and_lifecycle_names_rejected_without_writes(self):
        self.assert_success(self.generate())
        for name in ("offline_probe", *sorted(ACTION_NAMES), *sorted(LIFECYCLE_NAMES)):
            with self.subTest(name=name):
                before = tree_bytes(self.home.root)
                result = self.generate(name)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(tree_bytes(self.home.root), before)

    def test_invalid_arguments_fail_without_partial_module_or_manifest(self):
        cases = [("--param", "bad"), ("--param", "x:unknown=描述"),
                 ("--param", "x:enum:a|a=描述"), ("--param", "x:enum:=描述"),
                 ("--param", "x:int=描述", "--param", "x:str=重复"),
                 ("--optional", "missing"), ("--unknown",)]
        for args in cases:
            with self.subTest(args=args):
                before = tree_bytes(self.home.root)
                self.assertNotEqual(self.generate("bad_probe", "测试动作", *args).returncode, 0)
                self.assertEqual(tree_bytes(self.home.root), before)
        for name, description in (("../outside", "描述"), ("BadName", "描述"), ("ok", " ")):
            with self.subTest(name=name, description=description):
                before = tree_bytes(self.home.root)
                self.assertNotEqual(self.generate(name, description).returncode, 0)
                self.assertEqual(tree_bytes(self.home.root), before)

    def test_invalid_action_description_does_not_create_invalid_scaffold(self):
        before = tree_bytes(self.home.root)
        result = self.generate("invalid_description", "English only")
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(tree_bytes(self.home.root), before)

    def test_invalid_parameter_description_does_not_create_invalid_scaffold(self):
        before = tree_bytes(self.home.root)
        result = self.generate("invalid_description", "中文动作", "--param", "value:int=English only")
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(tree_bytes(self.home.root), before)

    def test_symlink_root_and_marker_rejected_without_writes(self):
        marker = self.root / ".ra2yr-learning.json"
        outside = self.base / "outside-marker.json"
        outside.write_bytes(marker.read_bytes())
        marker.unlink()
        marker.symlink_to(outside)
        before = tree_bytes(self.base)
        self.assertNotEqual(self.generate().returncode, 0)
        self.assertNotEqual(self.check().returncode, 0)
        self.assertEqual(tree_bytes(self.base), before)
        marker.unlink()
        marker.write_bytes(outside.read_bytes())
        alias_home = self.base / "alias-home"
        alias_home.mkdir()
        (alias_home / "learning").symlink_to(self.root, target_is_directory=True)
        before = tree_bytes(self.base)
        result = self.cli("new_action.py", "--learning-root", str(alias_home / "learning"),
                          "--name", "alias_probe", "--description", "符号链接根")
        self.assertNotEqual(result.returncode, 0)
        result = self.cli("check_learning.py", "--learning-root", str(alias_home / "learning"))
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(tree_bytes(self.base), before)

    def test_symlink_manifest_action_directory_and_existing_module_rejected(self):
        actions = self.home.root / "learning" / "actions"
        actions.mkdir(parents=True, exist_ok=True)
        outside = self.base / "outside.py"
        outside.write_text("# outside\n")
        manifest = self.home.root / "learning" / "actions.json"
        if manifest.exists():
            manifest.unlink()
        manifest.symlink_to(outside)
        before = tree_bytes(self.base)
        self.assertNotEqual(self.generate().returncode, 0)
        self.assertEqual(tree_bytes(self.base), before)
        manifest.unlink()
        manifest.write_text('{"default": true, "tools": {}}\n')
        action_path = actions / "offline_probe.py"
        action_path.symlink_to(outside)
        before = tree_bytes(self.base)
        self.assertNotEqual(self.generate().returncode, 0)
        self.assertEqual(tree_bytes(self.base), before)
        action_path.unlink()
        action_path.write_text("# user-owned module\n")
        before = tree_bytes(self.base)
        self.assertNotEqual(self.generate().returncode, 0)
        self.assertEqual(tree_bytes(self.base), before)
        action_path.unlink()
        actions.rename(self.base / "real-actions")
        actions.symlink_to(self.cwd, target_is_directory=True)
        before = tree_bytes(self.base)
        self.assertNotEqual(self.generate().returncode, 0)
        self.assertEqual(tree_bytes(self.base), before)

    def test_checker_validates_disabled_modules_and_schema_not_just_enabled_tools(self):
        self.assert_success(self.generate())
        module = self.home.root / "learning/actions/offline_probe.py"
        original = module.read_text()
        for source in ("ACTION = object()\n", "this is not Python!\n",
                       original.replace("'type': 'object'", "'type': 'invented'"),
                       original.replace("description='离线动作'", "description='English only'")):
            with self.subTest(source=source):
                module.write_text(source)
                result = self.check()
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        module.write_text(original)
        broken = self.home.root / "learning/actions/missing.py"
        broken.write_text("ACTION = object()\n")
        manifest = self.manifest()
        manifest["modules"].append("missing.py")
        self.save_manifest(manifest)
        self.assertNotEqual(self.check().returncode, 0)

    def test_checker_does_not_reenable_outer_deployment_disabled_tool(self):
        self.assert_success(self.generate())
        manifest = self.manifest()
        manifest["tools"]["offline_probe"] = True
        self.save_manifest(manifest)
        self.config.write_text('{"default": true, "tools": {"offline_probe": false}}\n')
        before = self.config.read_bytes()
        result = self.check()
        self.assert_success(result)
        self.assertIn("enabled tools: (none)", result.stdout)
        self.assertNotIn("enabled tools: offline_probe", result.stdout)
        self.assertEqual(self.config.read_bytes(), before)

    def test_checker_ignores_inherited_legacy_config_outside_selected_home(self):
        self.assert_success(self.generate())
        stale = self.base / "legacy-actions.json"
        stale.write_text("not json; do not load")
        result = self.check(env={"RA2YR_ACTIONS_CONFIG": str(stale)})
        self.assert_success(result)
        self.assertEqual(stale.read_text(), "not json; do not load")

    def test_checker_runs_workspace_fake_port_tests_and_propagates_failure(self):
        self.assert_success(self.generate("fake_probe", "离线假端口动作", "--param", "value:int=数值"))
        module = self.home.root / "learning/actions/fake_probe.py"
        source = module.read_text()
        module.write_text(source.replace(
            "raise NotImplementedError('Implement this Action and add offline tests before enabling it')",
            "return port.record(arguments['value'])"))
        test = self.root / "tests/test_fake_probe.py"
        test.write_text('''import os
from pathlib import Path
import unittest
from ra2yr_agent.learning.actions import load_learning_actions

class FakePort:
    def __init__(self):
        self.calls = []
    def record(self, value):
        self.calls.append(value)
        return {"observed": value}

class OfflineTests(unittest.TestCase):
    def test_fake_port(self):
        action, = [item for item in load_learning_actions(
            home=Path(os.environ["RA2YR_AGENT_HOME"])).actions if item.name == "fake_probe"]
        port = FakePort()
        action.validate({"value": 7})
        self.assertEqual(action.invoke(port, {"value": 7}), {"observed": 7})
        self.assertEqual(port.calls, [7])
        Path("tests-ran.txt").write_text("offline only")
''')
        result = self.check("--tests", linked=True)
        self.assert_success(result)
        self.assertIn("test_fake_port", result.stderr)
        self.assertEqual((self.root / "tests-ran.txt").read_text(), "offline only")
        test.write_text(test.read_text().replace("self.assertEqual(port.calls, [7])", "self.fail('intentional offline failure')"))
        result = self.check("--tests")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("intentional offline failure", result.stderr)
        self.assertFalse(list(self.root.rglob("*.pyc")))

    def test_checker_tests_symlink_rejected_and_bad_cli_arguments_do_not_write(self):
        tests = self.root / "tests"
        (tests / ".gitkeep").unlink()
        tests.rmdir()
        tests.symlink_to(self.cwd, target_is_directory=True)
        before = tree_bytes(self.base)
        self.assertNotEqual(self.check("--tests").returncode, 0)
        self.assertEqual(tree_bytes(self.base), before)
        for args in ((), ("--learning-root", "learning"),
                     ("--learning-root", str(self.root), "--unknown")):
            with self.subTest(args=args):
                self.assertNotEqual(self.cli("check_learning.py", *args).returncode, 0)
                self.assertEqual(tree_bytes(self.base), before)


if __name__ == "__main__":
    unittest.main()
