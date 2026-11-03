"""HOME-local Actions load atomically and cannot widen deployment switches."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ra2yr_agent import observability
from ra2yr_agent.actions import ACTION_NAMES, TOOL_NAMES
from ra2yr_agent.learning.actions import load_learning_actions, validate_learning_actions
from ra2yr_agent.mcp.catalog import LIFECYCLE_NAMES, build_catalog
from ra2yr_agent.mcp.config import load_settings
from ra2yr_agent.mcp.server import MCPServer
from ra2yr_agent.paths import AgentHome


TOOL = '''from ra2yr_agent.actions.base import Action
ACTION = Action(name={name!r}, description="扩展测试工具，返回派发回执。",
    input_schema={{"type": "object", "properties": {{
        "count": {{"type": "integer", "minimum": 1, "description": "请求数量。"}}
    }}, "required": ["count"], "additionalProperties": False}},
    invoke=lambda port, arguments: {{"submitted": True, "count": arguments["count"]}})
'''
EVENT = '''from ra2yr_agent.actions.base import Action
ACTION = Action(name="learn_notice", description="报告学习事件。", events=("learned",),
    on_event=lambda port, event: port.notify_agent(notice="learned"))
'''


class LearningActionTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="ra2yr-learning-tests-")
        self.addCleanup(self.temporary.cleanup)
        self.home = Path(self.temporary.name) / "home"
        self.root = self.home / "learning"
        self.root.mkdir(parents=True)
        # Never inherit the developer's real application HOME or deployment file.
        self.environment = patch.dict(os.environ, {"RA2YR_AGENT_HOME": str(self.home)})
        self.environment.start()
        self.addCleanup(self.environment.stop)
        os.environ.pop("RA2YR_ACTIONS_CONFIG", None)
        self.addCleanup(observability.close_logs)

    def module(self, name="foo", source=None):
        path = self.root / "actions" / f"{name}.py"
        path.parent.mkdir(exist_ok=True)
        path.write_text(TOOL.format(name=name) if source is None else source, encoding="utf-8")
        return f"actions/{name}.py"

    def config(self, modules=None, **switches):
        payload = {"modules": modules if modules is not None else [self.module()], **switches}
        (self.root / "actions.json").write_text(json.dumps(payload), encoding="utf-8")

    def deployment(self, payload):
        target = self.home / "config" / "actions.local.json"
        target.parent.mkdir(exist_ok=True)
        target.write_text(json.dumps(payload), encoding="utf-8")

    def test_missing_home_or_config_is_empty_and_creates_nothing(self):
        self.assertEqual(load_learning_actions().actions, ())
        self.assertEqual(validate_learning_actions(AgentHome(self.home)).actions, ())
        missing = self.home / "missing"
        self.assertEqual(load_learning_actions(missing).actions, ())
        self.assertFalse(missing.exists())
        with patch.dict(os.environ):
            os.environ.pop("RA2YR_AGENT_HOME", None)
            self.assertEqual(load_learning_actions().actions, ())
        catalog = build_catalog()
        self.assertEqual({tool["name"] for tool in catalog.tools}, TOOL_NAMES | LIFECYCLE_NAMES)

    def test_load_validate_publish_and_invoke(self):
        self.config()
        snapshot = validate_learning_actions(self.home)
        self.assertEqual([a.name for a in snapshot.actions], ["foo"])
        self.assertEqual(snapshot.enabled, {"foo"})
        self.assertEqual(snapshot.disabled, set())
        self.assertEqual(snapshot.source, str(self.root / "actions.json"))
        action = snapshot.actions[0]
        action.validate({"count": 2})
        self.assertEqual(action.invoke(None, {"count": 2}), {"submitted": True, "count": 2})
        with self.assertRaises(ValueError):
            action.validate({"count": True})
        catalog = build_catalog()
        definition = next(t for t in catalog.tools if t["name"] == "foo")
        self.assertEqual(definition["_meta"], {"ra2yr_extension": True})
        self.assertTrue(all("_meta" not in t for t in catalog.tools if t["name"] != "foo"))
        self.assertIn("foo", catalog.actions)
        self.assertFalse(list(self.root.rglob("*.pyc")))

    def test_real_stdio_discovers_extension_metadata_and_rejects_disabled_calls(self):
        self.config()
        root = Path(__file__).resolve().parents[1]
        requests = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2025-11-25", "capabilities": {},
            "clientInfo": {"name": "learning-offline-test", "version": "1"}}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}]
        def serve(messages):
            result = subprocess.run([sys.executable, "-B", str(root / "scripts/run_mcp.py")],
                input="".join(json.dumps(message) + "\n" for message in messages),
                cwd=self.temporary.name, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
                capture_output=True, text=True, timeout=20)
            self.assertEqual(result.returncode, 0, result.stderr)
            return {reply["id"]: reply for reply in map(json.loads, result.stdout.splitlines()) if "id" in reply}
        replies = serve(requests)
        tool = next(tool for tool in replies[2]["result"]["tools"] if tool["name"] == "foo")
        self.assertEqual(tool["_meta"], {"ra2yr_extension": True})
        self.deployment({"default": True, "tools": {"foo": False}})
        replies = serve([*requests, {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                                    "params": {"name": "foo", "arguments": {"count": 1}}}])
        self.assertNotIn("foo", {tool["name"] for tool in replies[2]["result"]["tools"]})
        self.assertTrue(replies[3]["result"]["isError"])
        self.assertIn("disabled", replies[3]["result"]["content"][0]["text"])

    def test_builtin_and_lifecycle_prompt_validation_receives_no_extensions(self):
        self.config()
        from ra2yr_agent.mcp import catalog
        original = catalog.validate_tool_prompts
        with patch.object(catalog, "validate_tool_prompts", wraps=original) as validate:
            build_catalog()
        definitions = validate.call_args.args[0]
        self.assertEqual({t["name"] for t in definitions}, TOOL_NAMES | LIFECYCLE_NAMES)

    def test_modules_execute_once_per_catalog_snapshot(self):
        source = '''from pathlib import Path
counter = Path(__file__).with_suffix(".count")
counter.write_text(str(int(counter.read_text()) + 1) if counter.exists() else "1")
''' + TOOL.format(name="foo")
        self.config([self.module(source=source)])
        catalog = build_catalog()
        self.assertEqual((self.root / "actions/foo.count").read_text(), "1")
        self.assertIn("foo", catalog.actions)
        # A later explicit rebuild is a new snapshot, never a stale import cache.
        build_catalog()
        self.assertEqual((self.root / "actions/foo.count").read_text(), "2")

    def test_actions_exports_and_builtin_style_action_alias(self):
        for suffix in ("\nACTIONS = (ACTION,)\n", "\nACTIONS = (ACTION,)\ndel ACTION\n"):
            with self.subTest(suffix=suffix):
                self.config([self.module(source=TOOL.format(name="foo") + suffix)])
                self.assertEqual([a.name for a in load_learning_actions().actions], ["foo"])

    def test_bad_exports_and_import_errors_fail_closed(self):
        for source in ("raise RuntimeError('broken import')", "x = 1", "ACTIONS = []",
                       "ACTION = 'not an action'", "ACTIONS = [1]",
                       TOOL.format(name="foo") + "\nACTIONS = [object()]\n"):
            with self.subTest(source=source):
                self.config([self.module(source=source)])
                with self.assertRaisesRegex(ValueError, "cannot load learning module"):
                    build_catalog()

    def test_duplicate_module_and_all_reserved_names_fail(self):
        self.config([self.module(), "actions/foo.py"])
        with self.assertRaisesRegex(ValueError, "duplicate learning module"):
            load_learning_actions()
        for name in (*ACTION_NAMES, *LIFECYCLE_NAMES):
            with self.subTest(name=name):
                self.config([self.module(source=TOOL.format(name=name))])
                with self.assertRaisesRegex(ValueError, "duplicate Action name"):
                    load_learning_actions(reserved=set())
        self.config([self.module(), self.module("bar", TOOL.format(name="foo"))])
        with self.assertRaisesRegex(ValueError, "duplicate Action name"):
            build_catalog()

    def test_paths_are_checked_before_any_module_executes(self):
        marker = self.root / "executed"
        source = f"from pathlib import Path\nPath({str(marker)!r}).touch()\n" + TOOL.format(name="foo")
        first = self.module(source=source)
        for path in ("../outside.py", "/outside.py", "actions/../foo.py", "./foo.py",
                     "actions//foo.py", "actions\\foo.py", "actions/a.txt", "actions/missing.py", 1):
            with self.subTest(path=path):
                self.config([first, path])
                with self.assertRaises(ValueError):
                    build_catalog()
                self.assertFalse(marker.exists())

    def test_symlink_modules_directories_config_and_home_are_rejected(self):
        source = self.module()
        real = self.root / source
        link = self.root / "actions/link.py"
        link.symlink_to(real)
        self.config(["actions/link.py"])
        with self.assertRaisesRegex(ValueError, "symbolic link"):
            load_learning_actions()
        directory_link = self.root / "linked"
        directory_link.symlink_to(real.parent, target_is_directory=True)
        self.config(["linked/foo.py"])
        with self.assertRaisesRegex(ValueError, "symbolic link"):
            load_learning_actions()
        target = self.root / "actions.json"
        other = self.root / "other.json"
        other.write_text(target.read_text())
        target.unlink()
        target.symlink_to(other)
        with self.assertRaisesRegex(ValueError, "symbolic link"):
            load_learning_actions()
        home_link = Path(self.temporary.name) / "home-link"
        home_link.symlink_to(self.home, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "symbolic link"):
            load_learning_actions(home_link)

    def test_invalid_config_fails(self):
        for payload in ([], {"unknown": True}, {"modules": "actions/foo.py"},
                        {"default": 1}, {"tools": []}, {"tools": {"foo": 1}},
                        {"tools": {"unknown": False}}, {"modules": [1]}):
            with self.subTest(payload=payload):
                (self.root / "actions.json").write_text(json.dumps(payload))
                with self.assertRaises(ValueError):
                    load_learning_actions()
        for text in ('{"modules": [], "modules": []}', '{"tools": {"x": true, "x": false}}', '{'):
            (self.root / "actions.json").write_text(text)
            with self.assertRaises(ValueError):
                load_learning_actions()

    def test_deferred_callbacks_are_rejected_instead_of_silently_skipped(self):
        for field, callback in (("validate", "callback"), ("invoke", "callback"), ("on_event", "callback"),
                                ("validate", "AsyncCallable()"), ("invoke", "async_generator"),
                                ("validate", "generator")):
            source = (TOOL.format(name="foo") + "\nfrom dataclasses import replace\n"
                      "async def callback(*args):\n    raise ValueError('must not be silently ignored')\n"
                      "class AsyncCallable:\n    async def __call__(self, *args):\n        return None\n"
                      "async def async_generator(*args):\n    yield 1\n"
                      "def generator(*args):\n    yield 1\n"
                      f"ACTION = replace(ACTION, {field}={callback}"
                      + (", events=('learning',)" if field == "on_event" else "") + ")\n")
            with self.subTest(field=field, callback=callback):
                self.config([self.module(source=source)])
                with self.assertRaisesRegex(ValueError, "synchronous callback"):
                    build_catalog()
        # A synchronous wrapper returning a coroutine must not bypass validation.
        source = (TOOL.format(name="foo") + "\nfrom dataclasses import replace\n"
                  "async def deferred(arguments):\n    raise ValueError('invalid')\n"
                  "ACTION = replace(ACTION, validate=lambda arguments: deferred(arguments))\n")
        self.config([self.module(source=source)])
        with self.assertRaisesRegex(ValueError, "synchronously"):
            load_learning_actions().actions[0].validate({"count": 1})

    def test_extension_structure_text_and_schema_are_validated_independently(self):
        changes = ["description='English only'", "name=' '", "name='bad name'", "name='bad/name'", "invoke=None",
                   "validate=123", "events=['event']", "events=('event',)",
                   "on_event=lambda p,e: None", "input_schema={'type':'array'}",
                   "input_schema={'type':'object', 'properties':{'x':{'type':'string'}}}",
                   "input_schema={'type':'object', 'properties':{'x':{'description':'参数', 'pattern':'x'}}}"]
        for change in changes:
            source = TOOL.format(name="foo") + f"\nfrom dataclasses import replace\nACTION = replace(ACTION, {change})\n"
            with self.subTest(change=change):
                self.config([self.module(source=source)])
                with self.assertRaises(ValueError):
                    build_catalog()

    def test_failed_rebuild_never_modifies_previously_published_catalog(self):
        self.config()
        catalog = build_catalog()
        self.config(["actions/foo.py", self.module("broken", "raise ValueError('bad')")])
        with self.assertRaises(ValueError):
            build_catalog()
        self.assertIn("foo", catalog.actions)
        self.assertNotIn("broken", catalog.actions)
        self.assertEqual(catalog.action("foo").invoke(None, {"count": 1})["count"], 1)

    def test_switch_intersection_and_merged_name_validation(self):
        for external, deploy, expected in ((True, True, True), (True, False, False),
                                            (False, True, False), (False, False, False)):
            with self.subTest(external=external, deploy=deploy):
                self.config(default=external)
                self.deployment({"default": deploy})
                catalog = build_catalog()
                self.assertEqual("foo" in catalog.actions, expected)
                self.assertEqual("foo" in {t["name"] for t in catalog.tools}, expected)
                self.assertEqual("foo" in catalog.disabled, not expected)
        self.config(default=False)
        self.deployment({"default": False, "tools": {"foo": True}})
        self.assertNotIn("foo", build_catalog().actions)
        self.config()
        self.deployment({"default": False, "tools": {"foo": True}})
        self.assertEqual(set(build_catalog().actions), {"foo"})
        settings = load_settings(known=ACTION_NAMES | {"foo"})
        self.assertEqual(settings.enabled, {"foo"})
        self.deployment({"tools": {"typo": True}})
        with self.assertRaisesRegex(ValueError, "unknown tool name"):
            build_catalog()

    def test_mcp_extension_dispatch_honors_object_schema_defaults(self):
        for schema, arguments, allowed in (({"type": "object"}, {"extra": 1}, True),
                ({"type": "object", "properties": {}, "additionalProperties": True}, {"extra": 1}, True),
                ({"type": "object", "properties": {}, "additionalProperties": False}, {}, True),
                ({"type": "object", "properties": {}, "additionalProperties": False}, {"extra": 1}, False)):
            with self.subTest(schema=schema, arguments=arguments):
                source = ("from ra2yr_agent.actions.base import Action\n"
                          f"ACTION = Action(name='foo', description='返回扩展参数。', input_schema={schema!r}, "
                          "invoke=lambda port, arguments: dict(arguments))\n")
                self.config([self.module(source=source)])
                server = MCPServer(catalog=build_catalog())
                with patch.object(server, "_port", return_value=None) as port:
                    reply = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                           "params": {"name": "foo", "arguments": arguments}})
                self.assertEqual(reply["result"]["isError"], not allowed)
                if allowed:
                    self.assertEqual(reply["result"]["structuredContent"], arguments)
                    port.assert_called_once()
                else:
                    port.assert_not_called()

    def test_disabled_extension_is_not_dispatchable(self):
        self.config(tools={"foo": False})
        server = MCPServer(catalog=build_catalog())
        result = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                "params": {"name": "foo", "arguments": {"count": 1}}})
        self.assertTrue(result["result"]["isError"])
        self.assertIn("disabled", result["result"]["content"][0]["text"])

    def test_extension_event_handlers_share_the_switch_contract(self):
        self.config([self.module("notice", EVENT)])
        catalog = build_catalog()
        self.assertIn("learn_notice", catalog.actions)
        self.assertNotIn("learn_notice", {t["name"] for t in catalog.tools})
        class Port:
            def __init__(self):
                self.handlers, self.notices = [], []
            def subscribe_events(self, handler):
                self.handlers.append(handler)
                return lambda: self.handlers.remove(handler)
            def notify_agent(self, **notice):
                self.notices.append(notice)
        port = Port()
        catalog.install(port)
        catalog.install(port)
        for handle in port.handlers:
            handle({"event": "learned"})
        self.assertEqual(port.notices, [{"notice": "learned"}])
        catalog.close()
        self.assertEqual(port.handlers, [])
        self.config(["actions/notice.py"], tools={"learn_notice": False})
        self.assertNotIn("learn_notice", build_catalog().actions)


if __name__ == "__main__":
    unittest.main()
