"""The fixed model-facing tool table: lifecycle tools plus game_python."""

import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ra2yr_agent.mcp.catalog import (LIFECYCLE_NAMES, LIFECYCLE_TOOLS, SYSTEM_NAMES,
                                     SYSTEM_TOOLS, build_catalog)
from ra2yr_agent.mcp.server import MCPServer


class CatalogTests(unittest.TestCase):
    def test_every_tool_is_exposed_by_default(self):
        catalog = build_catalog()
        names = [tool["name"] for tool in catalog.tools]
        self.assertEqual(names, [tool["name"] for tool in (*LIFECYCLE_TOOLS, *SYSTEM_TOOLS)])
        self.assertEqual(len(catalog.tools), 11)
        self.assertEqual(catalog.lifecycle, LIFECYCLE_NAMES)
        self.assertEqual(catalog.system, SYSTEM_NAMES)
        self.assertEqual(sorted(names), [
            "connect_seat", "game_python", "game_python_cancel",
            "game_python_current", "game_python_read", "game_python_start",
            "get_seat_keys", "list_matches", "register_match", "start_match",
            "stop_match"])

    def test_every_tool_has_a_description_and_object_schema(self):
        for tool in build_catalog().tools:
            with self.subTest(tool=tool["name"]):
                self.assertTrue(tool["description"].strip())
                self.assertEqual(tool["inputSchema"]["type"], "object")
                self.assertFalse(tool["inputSchema"]["additionalProperties"])

    def test_retired_gameplay_tools_are_unknown(self):
        server = MCPServer(catalog=build_catalog())
        for name in ("produce", "query_units", "get_player_state", "list_actions",
                     "stop_action", "order_units", "place_building"):
            with self.subTest(tool=name):
                result = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                        "params": {"name": name, "arguments": {}}})
                self.assertTrue(result["result"]["isError"])
                self.assertEqual(result["result"]["content"][0]["text"], "unknown tool")

    def test_tools_list_matches_the_catalog(self):
        catalog = build_catalog()
        server = MCPServer(catalog=catalog)
        listed = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        self.assertEqual(listed["result"]["tools"], list(catalog.tools))


if __name__ == "__main__":
    unittest.main()
