"""One file loader serves packaged defaults, home defaults and extensions."""

from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ra2yr_agent.actions import ACTION_NAMES, ACTIONS, TOOL_NAMES
from ra2yr_agent.actions.loader import (DEFAULT_ROOT, action_id, load_actions,
                                        seed_defaults, sync_defaults)
from ra2yr_agent.mcp.catalog import LIFECYCLE_NAMES, SYSTEM_NAMES, build_catalog
from ra2yr_agent.paths import AgentHome

TOOL = '''from dataclasses import dataclass
from ra2yr_agent.actions.base import Action


@dataclass(frozen=True)
class Identified(Action):
    id: str = ""


ACTION = Identified(name={name!r}, id={identity!r}, description="扩展测试工具，返回派发回执。",
    input_schema={{"type": "object", "properties": {{
        "count": {{"type": "integer", "minimum": 1, "description": "请求数量。"}}
    }}, "required": ["count"], "additionalProperties": False}},
    invoke=lambda port, arguments: {{"submitted": True, "count": arguments["count"]}})
'''
EVENT = '''from ra2yr_agent.actions.base import Action
ACTION = Action(name="learn_notice", description="报告学习事件。", events=("learned",),
    on_event=lambda port, event: port.notify_agent(notice="learned"))
'''


class LoaderTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="ra2yr-actions-")
        self.addCleanup(self.temporary.cleanup)
        self.home = AgentHome(Path(self.temporary.name) / "home")
        self.actions = self.home.root / "learning" / "actions"
        self.manifest = self.home.root / "learning" / "actions.json"

    def write(self, where: str, name: str, source: str) -> Path:
        directory = self.actions if where == "extensions" else self.actions / where
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{name}.py"
        path.write_text(source, encoding="utf-8")
        if where == "extensions":
            self.register(f"{name}.py")
        return path

    def manifest_data(self) -> dict:
        if not self.manifest.exists():
            return {"default": True, "tools": {}}
        return json.loads(self.manifest.read_text())

    def register(self, relative: str) -> None:
        data = self.manifest_data()
        modules = data.setdefault("modules", [])
        if relative not in modules:
            modules.append(relative)
        self.manifest.parent.mkdir(parents=True, exist_ok=True)
        self.manifest.write_text(json.dumps(data), encoding="utf-8")

    def tool(self, where: str = "extensions", name: str = "extra",
             identity: str | None = None) -> Path:
        return self.write(where, name, TOOL.format(name=name, identity=identity or name))

    def config(self, payload) -> None:
        payload = dict(payload)
        if "modules" not in payload and self.manifest.exists():
            payload["modules"] = self.manifest_data().get("modules", [])
        self.manifest.parent.mkdir(parents=True, exist_ok=True)
        self.manifest.write_text(json.dumps(payload), encoding="utf-8")

    def test_without_home_the_packaged_defaults_are_used(self):
        loaded = load_actions()
        self.assertEqual(len(loaded.actions), len(ACTIONS))
        self.assertEqual({action.name for action in loaded.actions if action.exposes_tool},
                         TOOL_NAMES)
        self.assertIn("query_units", {action.name for action in loaded.actions})
        self.assertEqual(loaded.extensions, frozenset())
        self.assertTrue(DEFAULT_ROOT.is_dir())

    def test_home_scans_default_and_extensions(self):
        self.tool("default", name="base", identity="base")
        self.tool("extensions", name="extra", identity="extra")
        loaded = load_actions(self.home)
        self.assertEqual([action.name for action in loaded.actions], ["base", "extra"])
        self.assertEqual(loaded.enabled, {"base", "extra"})
        self.assertEqual(loaded.extensions, {"extra"})

    def test_unlisted_modules_and_helpers_are_not_executed(self):
        self.actions.mkdir(parents=True, exist_ok=True)
        (self.actions / "helpers.py").write_text("raise RuntimeError('must not run')\n")
        (self.actions / "unlisted.py").write_text("raise RuntimeError('must not run')\n")
        self.tool("extensions", name="visible", identity="visible")
        loaded = load_actions(self.home)
        self.assertEqual([action.name for action in loaded.actions], ["visible"])

    def test_registered_module_can_import_a_helper_and_subpackage(self):
        self.actions.mkdir(parents=True, exist_ok=True)
        (self.actions / "helpers.py").write_text("VALUE = 7\n")
        nested = self.actions / "economy" / "income.py"
        nested.parent.mkdir(parents=True)
        nested.write_text("""from ..helpers import VALUE
from ra2yr_agent.actions.base import Action
ACTION = Action(name="income_probe", description="收入探针。", input_schema={"type": "object", "properties": {}},
    invoke=lambda port, arguments: {"value": VALUE})
""")
        self.register("economy/income.py")
        loaded = load_actions(self.home)
        by_name = {action.name: action for action in loaded.actions}
        self.assertIn("income_probe", by_name)
        self.assertEqual(by_name["income_probe"].invoke(object(), {}), {"value": 7})
        self.assertEqual(loaded.extensions, {"income_probe"})

    def test_a_registered_missing_module_is_rejected(self):
        self.config({"default": True, "modules": ["missing.py"], "tools": {}})
        with self.assertRaisesRegex(ValueError, "missing"):
            load_actions(self.home)

    def test_modules_must_be_relative_py_paths(self):
        for value in ("../escape.py", "/tmp/abs.py", "plain", "bad-name.py"):
            with self.subTest(value=value):
                self.config({"default": True, "modules": [value], "tools": {}})
                with self.assertRaises(ValueError):
                    load_actions(self.home)

    def test_a_home_without_actions_tree_loads_no_actions(self):
        loaded = load_actions(self.home)
        self.assertEqual(loaded.actions, ())
        self.assertFalse(self.actions.exists())

    def test_duplicate_ids_are_rejected_even_when_disabled(self):
        self.tool("default", name="same", identity="same")
        self.tool("extensions", name="other", identity="same")
        self.config({"default": False, "tools": {"same": False}})
        with self.assertRaisesRegex(ValueError, "duplicate Action id"):
            load_actions(self.home)

    def test_disabled_duplicate_tool_names_are_allowed(self):
        self.tool("default", name="same", identity="one")
        self.tool("extensions", name="same", identity="two")
        self.config({"default": True, "tools": {"two": False}})
        loaded = load_actions(self.home)
        self.assertEqual(loaded.enabled, {"one"})
        self.assertEqual(loaded.disabled, {"two"})

    def test_enabled_duplicate_tool_names_are_rejected(self):
        self.tool("default", name="same", identity="one")
        self.tool("extensions", name="same", identity="two")
        with self.assertRaisesRegex(ValueError, "duplicate enabled (tool|Action) name"):
            load_actions(self.home)

    def test_unknown_config_id_is_rejected(self):
        self.tool("extensions")
        self.config({"default": True, "tools": {"missing": True}})
        with self.assertRaisesRegex(ValueError, "unknown Action id"):
            load_actions(self.home)

    def test_default_switch_and_per_tool_switch(self):
        self.tool("extensions", name="first", identity="first")
        self.tool("extensions", name="second", identity="second")
        self.config({"default": False, "tools": {"second": True}})
        loaded = load_actions(self.home)
        self.assertIn("second", loaded.enabled)
        self.assertIn("first", loaded.disabled)

    def test_bad_exports_fail_closed(self):
        for source in ("x = 1", "ACTIONS = []", "ACTION = 'not an action'",
                       "raise RuntimeError('broken')"):
            with self.subTest(source=source):
                self.write("extensions", "broken", source)
                with self.assertRaises(ValueError):
                    load_actions(self.home)
                (self.actions / "broken.py").unlink()

    def test_extension_event_handler_loads(self):
        self.write("extensions", "notice", EVENT)
        loaded = load_actions(self.home)
        by_name = {action.name: action for action in loaded.actions}
        self.assertIn("learn_notice", by_name)
        self.assertTrue(by_name["learn_notice"].handles_events)
        self.assertEqual(loaded.extensions, {"learn_notice"})

    def test_catalog_marks_extension_tools_and_applies_switches(self):
        sync_defaults(self.home)
        self.tool("extensions", name="extra", identity="extra")
        self.config({"default": True, "tools": {}})
        with patch.dict(os.environ, {"RA2YR_AGENT_HOME": str(self.home.root)}):
            os.environ.pop("RA2YR_ACTIONS_CONFIG", None)
            catalog = build_catalog()
        definition = next(tool for tool in catalog.tools if tool["name"] == "extra")
        self.assertEqual(definition["_meta"], {"ra2yr_extension": True})
        self.assertIn("extra", catalog.actions)
        event_handlers = sum(1 for action in ACTIONS if action.handles_events)
        self.assertEqual(len(catalog.tools),
                         len(ACTIONS) - event_handlers + 1 + len(LIFECYCLE_NAMES) + len(SYSTEM_NAMES))

    def test_catalog_applies_the_action_tree_switch(self):
        sync_defaults(self.home)
        self.config({"default": True, "tools": {"query_units": False}})
        with patch.dict(os.environ, {"RA2YR_AGENT_HOME": str(self.home.root)}):
            os.environ.pop("RA2YR_ACTIONS_CONFIG", None)
            catalog = build_catalog()
        names = {tool["name"] for tool in catalog.tools}
        self.assertNotIn("query_units", names)
        self.assertIn("query_buildings", names)
        self.assertIn("query_units", catalog.disabled)

    def test_seed_does_not_overwrite_existing_defaults(self):
        defaults = self.actions / "default"
        defaults.mkdir(parents=True)
        (defaults / "marker").write_text("keep")
        self.assertIsNone(seed_defaults(self.home))
        self.assertEqual((defaults / "marker").read_text(), "keep")

    def test_seed_adds_defaults_beside_existing_extensions(self):
        self.tool("extensions", name="extra", identity="extra")
        created = seed_defaults(self.home)
        self.assertIsNotNone(created)
        self.assertTrue((created / "build.py").is_file())
        self.assertTrue((self.actions / "extra.py").is_file())

    def test_seed_copies_packaged_defaults_once(self):
        created = seed_defaults(self.home)
        self.assertIsNotNone(created)
        self.assertTrue((created / "build.py").is_file())
        self.assertIsNone(seed_defaults(self.home))

    def test_a_failed_sync_keeps_the_previous_defaults(self):
        self.tool("default", name="old", identity="old")
        with patch("ra2yr_agent.actions.loader._copy_defaults",
                   side_effect=RuntimeError("copy failed")):
            with self.assertRaises(RuntimeError):
                sync_defaults(self.home)
        loaded = load_actions(self.home)
        self.assertIn("old", {action.name for action in loaded.actions})

    def test_sync_replaces_default_and_keeps_extensions_and_config(self):
        self.tool("default", name="stale", identity="stale")
        self.tool("extensions", name="extra", identity="extra")
        self.config({"default": True, "modules": ["extra.py"], "tools": {"extra": True}})
        sync_defaults(self.home)
        loaded = load_actions(self.home)
        names = {action.name for action in loaded.actions}
        self.assertNotIn("stale", names)
        self.assertIn("extra", names)
        self.assertIn("query_units", names)
        self.assertEqual(json.loads(self.manifest.read_text()),
                         {"default": True, "modules": ["extra.py"], "tools": {"extra": True}})


class PackagedCatalogTests(unittest.TestCase):
    def test_packaged_ids_and_tool_names_are_stable(self):
        loaded = load_actions()
        self.assertEqual(len(loaded.actions), len(ACTIONS))
        self.assertEqual({action_id(action) for action in loaded.actions}, ACTION_NAMES)
        self.assertEqual({action.name for action in loaded.actions if action.exposes_tool},
                         TOOL_NAMES)


if __name__ == "__main__":
    unittest.main()
