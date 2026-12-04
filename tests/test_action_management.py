"""Model-facing list/stop wrappers and the EnginePort Action host."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
from io import StringIO
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ra2yr_agent.actions.loader import sync_defaults
from ra2yr_agent.engine.ra2yrcpp.client import RA2YRCppError
from ra2yr_agent.engine_port import EnginePort
from ra2yr_agent.mcp.server import MCPServer
from ra2yr_agent.paths import AgentHome

ROOT = Path(__file__).resolve().parents[1]
BACKGROUND = '''import asyncio
from ra2yr_agent.actions.base import Action

async def run(ctx, trigger):
    while True:
        await asyncio.sleep(0.01)

ACTION = Action(name="bg_probe", id="bg_probe",
    description="后台测试动作，持续运行直到被停止。",
    input_schema={"type": "object", "properties": {}, "additionalProperties": False},
    run=run, background=True)
'''

SLOW = '''import asyncio
from ra2yr_agent.actions.base import Action

async def run(ctx, trigger):
    await asyncio.sleep(60)

ACTION = Action(name="slow_probe", id="slow_probe",
    description="慢速测试动作，用于超时取消。",
    input_schema={"type": "object", "properties": {}, "additionalProperties": False},
    run=run)
'''

SYNC = '''from ra2yr_agent.actions.base import Action

def invoke(port, arguments):
    port.sync_started.set()
    port.sync_release.wait(2)
    return "late"

ACTION = Action(name="sync_probe", id="sync_probe",
    description="同步测试动作，用于停止回执。",
    input_schema={"type": "object", "properties": {}, "additionalProperties": False},
    invoke=invoke, requires_game=False)
'''


class Port:
    def __init__(self):
        self.handlers = []
        self.actions = None
        self.notices = []
        self.sync_started = threading.Event()
        self.sync_release = threading.Event()

    def attach_action_host(self, host):
        self.actions = host

    def set_notice_sink(self, sink):
        self.sink = sink

    def subscribe_events(self, handler):
        self.handlers.append(handler)
        return lambda: self.handlers.remove(handler)

    def start_events(self):
        pass

    def notify_agent(self, **kwargs):
        self.notices.append(kwargs)


class HostAttachmentTests(unittest.TestCase):
    def test_attach_validate_and_detach(self):
        engine = EnginePort(reader=object())
        host = type("Host", (), {"start": lambda self, *a, **k: None,
                                 "stop": lambda self, *a, **k: None,
                                 "list": lambda self, *a, **k: [],
                                 "get": lambda self, *a, **k: {}})()
        engine.attach_action_host(host)
        self.assertIs(engine.actions, host)
        engine.attach_action_host(None)
        self.assertIsNone(engine.actions)
        with self.assertRaises(ValueError):
            engine.attach_action_host(object())


class DisconnectPort(Port):
    def query_units(self, **kwargs):
        raise RA2YRCppError("connection lost") from OSError("down")


class ManagementToolTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="ra2yr-manage-")
        self.addCleanup(self.temporary.cleanup)
        self.home = AgentHome(Path(self.temporary.name) / "home")
        sync_defaults(self.home)
        directory = self.home.root / "learning" / "actions"
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "bg.py").write_text(BACKGROUND, encoding="utf-8")
        (directory / "slow.py").write_text(SLOW, encoding="utf-8")
        (directory / "sync.py").write_text(SYNC, encoding="utf-8")
        (self.home.root / "learning" / "actions.json").write_text(
            '{"default": true, "modules": ["bg.py", "slow.py", "sync.py"], "tools": {}}\n',
            encoding="utf-8")
        self.environment = patch.dict(os.environ, {"RA2YR_AGENT_HOME": str(self.home.root)})
        self.environment.start()
        self.addCleanup(self.environment.stop)
        os.environ.pop("RA2YR_ACTIONS_CONFIG", None)
        self.port = Port()
        self.output = StringIO()
        self.server = MCPServer(engine_port=self.port, output=self.output)
        self.addCleanup(self.server.close)

    def call(self, name, arguments=None):
        return self.server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                   "params": {"name": name, "arguments": arguments or {}}})

    def listed(self, name, arguments=None):
        """Read a list-returning tool: structuredContent is a record, so a list
        result only carries the value in the JSON text."""
        reply = self.call(name, arguments)
        self.assertFalse(reply["result"]["isError"])
        self.assertNotIn("structuredContent", reply["result"])
        return json.loads(reply["result"]["content"][0]["text"])

    def test_background_tool_returns_instance_and_lists_it(self):
        reply = self.call("bg_probe")
        self.assertFalse(reply["result"]["isError"])
        body = reply["result"]["structuredContent"]
        self.assertTrue(body["instance"].startswith("act-"))
        self.assertIn(body["state"], ("pending", "running"))
        listed = self.listed("list_actions")
        self.assertIn(body["instance"], [item["instance"] for item in listed])

    def test_stop_action_cancels_the_instance(self):
        instance = self.call("bg_probe")["result"]["structuredContent"]["instance"]
        stopped = self.call("stop_action", {"instance": instance})
        self.assertFalse(stopped["result"]["isError"])
        self.assertEqual(stopped["result"]["structuredContent"]["state"], "cancelled")
        listed = self.listed("list_actions")
        self.assertNotIn(instance, [item["instance"] for item in listed])
        finished = self.listed("list_actions", {"include_finished": True})
        self.assertIn(instance, [item["instance"] for item in finished])

    def test_stopping_a_sync_tool_reports_cancelled(self):
        outcome = {}

        def invoke():
            outcome["reply"] = self.call("sync_probe")

        thread = threading.Thread(target=invoke)
        thread.start()
        try:
            self.assertTrue(self.port.sync_started.wait(2))
            running = self.listed("list_actions")
            instance = next(item["instance"] for item in running
                            if item["action_id"] == "sync_probe")
            self.call("stop_action", {"instance": instance})
        finally:
            self.port.sync_release.set()
            thread.join(3)
        self.assertFalse(thread.is_alive())
        reply = outcome["reply"]["result"]
        self.assertTrue(reply["isError"])
        self.assertEqual(reply["structuredContent"]["code"], "cancelled")

    def test_background_is_singleton_by_default(self):
        first = self.call("bg_probe")["result"]["structuredContent"]["instance"]
        second = self.call("bg_probe")["result"]["structuredContent"]
        self.assertEqual(second["instance"], first)
        self.assertTrue(second["already_running"])
        self.call("stop_action", {"instance": first})

    def test_a_timed_out_tool_stops_its_instance(self):
        self.server.action_timeout = 0.05
        reply = self.call("slow_probe")
        self.assertTrue(reply["result"]["isError"])
        finished = self.listed("list_actions", {"include_finished": True})
        states = {item["action_id"]: item["state"] for item in finished}
        self.assertEqual(states.get("slow_probe"), "cancelled")

    def test_stopping_an_unknown_instance_is_an_error(self):
        reply = self.call("stop_action", {"instance": "act-missing"})
        self.assertTrue(reply["result"]["isError"])

    def test_a_disconnected_game_cancels_the_seat_runtime(self):
        server = MCPServer(engine_port=DisconnectPort(), output=StringIO())
        self.addCleanup(server.close)
        reply = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                               "params": {"name": "query_units", "arguments": {}}})
        self.assertTrue(reply["result"]["isError"])
        self.assertEqual(reply["result"]["structuredContent"]["code"], "game_disconnected")
        self.assertEqual(server._runtimes, {})

    def test_reload_keeps_the_running_instance(self):
        instance = self.call("bg_probe")["result"]["structuredContent"]["instance"]
        reloaded = self.call("reload_actions")
        self.assertFalse(reloaded["result"]["isError"])
        listed = self.listed("list_actions")
        self.assertIn(instance, [item["instance"] for item in listed])
        self.call("stop_action", {"instance": instance})


if __name__ == "__main__":
    unittest.main()
