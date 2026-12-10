"""Tools come from Actions, and a deployment may switch them off."""

import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ra2yr_agent.actions import ACTIONS, ACTION_NAMES, TOOL_NAMES
from ra2yr_agent.mcp.catalog import (LIFECYCLE_NAMES, LIFECYCLE_TOOLS, SYSTEM_NAMES,
                                     build_catalog)
from ra2yr_agent.mcp.config import CONFIG_ENV, ToolSettings, load_settings
from ra2yr_agent.mcp.server import MCPServer


def all_enabled() -> ToolSettings:
    return ToolSettings(enabled=ACTION_NAMES, disabled=frozenset(), source=None)


class CatalogTests(unittest.TestCase):
    def test_every_tool_is_exposed_by_default(self):
        catalog = build_catalog(all_enabled())
        names = [tool["name"] for tool in catalog.tools]
        self.assertEqual(sorted(names), sorted(TOOL_NAMES | LIFECYCLE_NAMES | SYSTEM_NAMES))
        self.assertEqual(len(catalog.actions), len(ACTIONS))
        self.assertEqual(catalog.lifecycle, LIFECYCLE_NAMES)

    def test_an_event_action_is_installed_but_never_listed_as_a_tool(self):
        catalog = build_catalog(all_enabled())
        for name in ("building_ready", "unit_lost", "player_defeated", "match_lifecycle"):
            with self.subTest(action=name):
                self.assertIn(name, catalog.actions)
                self.assertNotIn(name, [tool["name"] for tool in catalog.tools])
                self.assertTrue(catalog.actions[name].handles_events)
                self.assertFalse(catalog.actions[name].exposes_tool)

    def test_event_only_actions_cannot_be_called_as_tools(self):
        server = MCPServer(catalog=build_catalog(all_enabled()))
        for name in ("building_ready", "unit_lost", "player_defeated", "match_lifecycle"):
            with self.subTest(action=name):
                result = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                        "params": {"name": name, "arguments": {}}})
                self.assertTrue(result["result"]["isError"])
                self.assertEqual(result["result"]["content"][0]["text"], "unknown tool")

    def test_lifecycle_tools_are_always_listed(self):
        settings = ToolSettings(enabled=frozenset(), disabled=ACTION_NAMES, source="test")
        catalog = build_catalog(settings)
        self.assertEqual([tool["name"] for tool in catalog.tools],
                         [tool["name"] for tool in LIFECYCLE_TOOLS] + sorted(SYSTEM_NAMES))
        self.assertEqual(catalog.lifecycle, LIFECYCLE_NAMES)
        self.assertEqual(catalog.actions, {})

    def test_a_disabled_tool_is_neither_listed_nor_dispatchable(self):
        settings = ToolSettings(enabled=ACTION_NAMES - {"produce"},
                                disabled=frozenset({"produce"}), source="test")
        catalog = build_catalog(settings)
        self.assertNotIn("produce", [tool["name"] for tool in catalog.tools])
        self.assertIsNone(catalog.action("produce"))

        server = MCPServer(catalog=catalog)
        result = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                "params": {"name": "produce", "arguments": {"type": "GAPOWR"}}})
        self.assertTrue(result["result"]["isError"])
        self.assertIn("disabled", result["result"]["content"][0]["text"])

    def test_an_unknown_tool_is_still_reported_as_unknown(self):
        server = MCPServer(catalog=build_catalog(all_enabled()))
        result = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                "params": {"name": "launch_missiles", "arguments": {}}})
        self.assertTrue(result["result"]["isError"])
        self.assertIn("unknown tool", result["result"]["content"][0]["text"])


class SettingsTests(unittest.TestCase):
    def write(self, payload) -> Path:
        handle = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        handle.write(payload if isinstance(payload, str) else json.dumps(payload))
        handle.close()
        self.addCleanup(os.unlink, handle.name)
        return Path(handle.name)

    def test_a_missing_file_enables_everything(self):
        settings = load_settings(Path(tempfile.gettempdir()) / "no-such-actions.json",
                                 known=ACTION_NAMES)
        self.assertEqual(settings.enabled, ACTION_NAMES)
        self.assertEqual(settings.disabled, frozenset())
        self.assertIsNone(settings.source)

    def test_lifecycle_tools_are_not_action_switches(self):
        for name in sorted(LIFECYCLE_NAMES):
            with self.subTest(tool=name), self.assertRaisesRegex(ValueError, "unknown tool name"):
                load_settings(self.write({"tools": {name: False}}))

    def test_default_applies_to_unlisted_tools(self):
        settings = load_settings(self.write({"default": False, "tools": {"produce": True}}))
        self.assertEqual(settings.enabled, frozenset({"produce"}))
        self.assertIn("order_units", settings.disabled)

    def test_each_event_only_action_can_be_disabled(self):
        for name in ("building_ready", "unit_lost", "player_defeated", "match_lifecycle"):
            with self.subTest(action=name):
                settings = load_settings(self.write({"tools": {name: False}}))
                self.assertEqual(settings.disabled, frozenset({name}))
                self.assertNotIn(name, build_catalog(settings).actions)

    def test_an_unknown_name_fails_instead_of_disabling_nothing(self):
        path = self.write({"tools": {"order_unit": False}})
        with self.assertRaisesRegex(ValueError, "order_unit"):
            load_settings(path)

    def test_the_environment_variable_selects_the_file(self):
        path = self.write({"tools": {"produce": False}})
        with patch.dict(os.environ, {CONFIG_ENV: str(path)}):
            settings = load_settings()
        self.assertIn("produce", settings.disabled)
        self.assertEqual(settings.source, str(path))

    def test_unsupported_shapes_are_rejected(self):
        for payload in ({"tools": []}, {"default": "yes"}, {"tools": {"produce": 1}},
                        {"extra": True}, []):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                load_settings(self.write(payload))


class ShippedExampleTests(unittest.TestCase):
    def test_the_example_configuration_is_valid(self):
        path = Path(__file__).resolve().parents[1] / "config/actions.example.json"
        settings = load_settings(path)
        self.assertIn("control_production", settings.disabled)


if __name__ == "__main__":
    unittest.main()
