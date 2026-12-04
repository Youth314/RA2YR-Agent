"""reload_actions rebuilds the catalog without restarting the MCP server."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from io import StringIO
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ra2yr_agent.actions.loader import sync_defaults
from ra2yr_agent.mcp.server import MCPServer
from ra2yr_agent.paths import AgentHome

ROOT = Path(__file__).resolve().parents[1]
TOOL = '''from ra2yr_agent.actions.base import Action
ACTION = Action(name="extra_probe", id="extra_probe",
    description="重载测试工具，返回固定回执。",
    input_schema={"type": "object", "properties": {}, "additionalProperties": False},
    invoke=lambda port, arguments: {"probe": True})
'''


class Port:
    def __init__(self):
        self.handlers = []
        self.actions = None

    def attach_action_host(self, host):
        self.actions = host

    def set_notice_sink(self, sink):
        self.sink = sink

    def subscribe_events(self, handler):
        self.handlers.append(handler)
        return lambda: None

    def start_events(self):
        pass


class ReloadTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="ra2yr-reload-")
        self.addCleanup(self.temporary.cleanup)
        self.home = AgentHome(Path(self.temporary.name) / "home")
        sync_defaults(self.home)
        self.environment = patch.dict(os.environ, {"RA2YR_AGENT_HOME": str(self.home.root)})
        self.environment.start()
        self.addCleanup(self.environment.stop)
        os.environ.pop("RA2YR_ACTIONS_CONFIG", None)
        self.output = StringIO()
        self.server = MCPServer(engine_port=Port(), output=self.output)
        self.addCleanup(self.server.close)

    def write_extension(self, name="extra_probe", source=TOOL):
        directory = self.home.root / "learning" / "actions"
        directory.mkdir(parents=True, exist_ok=True)
        (directory / f"{name}.py").write_text(source, encoding="utf-8")
        manifest = self.home.root / "learning" / "actions.json"
        data = json.loads(manifest.read_text()) if manifest.exists() else {
            "default": True, "tools": {}}
        data.setdefault("modules", [])
        if f"{name}.py" not in data["modules"]:
            data["modules"].append(f"{name}.py")
        manifest.write_text(json.dumps(data), encoding="utf-8")

    def reload(self):
        return self.server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                   "params": {"name": "reload_actions", "arguments": {}}})

    def tool_names(self):
        listed = self.server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        return {tool["name"] for tool in listed["result"]["tools"]}

    def test_reload_picks_up_a_new_extension_and_notifies(self):
        self.assertNotIn("extra_probe", self.tool_names())
        self.write_extension()
        reply = self.reload()
        self.assertFalse(reply["result"]["isError"])
        body = reply["result"]["structuredContent"]
        self.assertTrue(body["reloaded"])
        self.assertIn("extra_probe", body["tools"])
        self.assertIn("extra_probe", self.tool_names())
        messages = [json.loads(line) for line in self.output.getvalue().splitlines()]
        self.assertTrue(any(message.get("method") == "notifications/tools/list_changed"
                            for message in messages))

    def test_reload_respects_the_action_switch(self):
        self.write_extension()
        config = self.home.root / "learning" / "actions.json"
        config.write_text(json.dumps({"default": True,
                                      "modules": ["extra_probe.py"],
                                      "tools": {"extra_probe": False}}), encoding="utf-8")
        reply = self.reload()
        body = reply["result"]["structuredContent"]
        self.assertNotIn("extra_probe", body["tools"])
        self.assertIn("extra_probe", body["disabled"])
        self.assertNotIn("extra_probe", self.tool_names())

    def test_reload_keeps_the_runtime_and_attaches_the_host(self):
        port = self.server._port()
        runtime = self.server._runtimes[next(iter(self.server._runtimes))]
        self.assertIs(port.actions, runtime)
        self.reload()
        self.assertEqual(len(self.server._runtimes), 1)
        self.assertIs(self.server._runtimes[next(iter(self.server._runtimes))], runtime)

    def sync(self):
        return self.server.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                                   "params": {"name": "sync_actions", "arguments": {}}})

    def test_sync_actions_replaces_defaults_and_keeps_extensions(self):
        self.write_extension()
        defaults = self.home.root / "learning" / "actions" / "default"
        (defaults / "stale.py").write_text("raise RuntimeError('stale')\n",
                                           encoding="utf-8")
        reply = self.sync()
        self.assertFalse(reply["result"]["isError"])
        body = reply["result"]["structuredContent"]
        self.assertFalse(body["seeded"])
        self.assertFalse((defaults / "stale.py").exists())
        self.assertTrue((defaults / "orders.py").is_file())
        self.assertTrue((self.home.root / "learning" / "actions" / "extra_probe.py").is_file())
        self.assertIn("extra_probe", body["tools"])
        self.assertIn("place_beacon", body["tools"])
        self.assertIn("sync_actions", body["tools"])
        self.assertIn("place_beacon", self.tool_names())

    def test_sync_actions_seeds_a_missing_tree(self):
        defaults = self.home.root / "learning" / "actions" / "default"
        for path in sorted(defaults.iterdir(), reverse=True):
            path.unlink()
        defaults.rmdir()
        reply = self.sync()
        self.assertFalse(reply["result"]["isError"])
        body = reply["result"]["structuredContent"]
        self.assertTrue(body["seeded"])
        self.assertTrue((defaults / "orders.py").is_file())
        self.assertIn("place_beacon", self.tool_names())

    def test_sync_actions_restores_defaults_when_reload_fails(self):
        defaults = self.home.root / "learning" / "actions" / "default"
        marker = defaults / "previous-only.py"
        marker.write_text("raise RuntimeError('previous')\n", encoding="utf-8")
        with patch.object(self.server, "_reload_actions", side_effect=RuntimeError("boom")):
            reply = self.sync()
        self.assertTrue(reply["result"]["isError"])
        self.assertTrue(marker.is_file())
        self.assertFalse(list(defaults.parent.glob(".default-backup-*")))

    def test_sync_actions_requires_a_home(self):
        with patch.dict(os.environ, {"RA2YR_AGENT_HOME": ""}):
            reply = self.sync()
        self.assertTrue(reply["result"]["isError"])
        self.assertIn("RA2YR_AGENT_HOME",
                      reply["result"]["content"][0]["text"])


if __name__ == "__main__":
    unittest.main()
