"""Prompt resources preserve the wire payload and work outside a source checkout."""

from contextlib import contextmanager
from copy import deepcopy
import hashlib
from importlib.resources import files
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import tomllib
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import ra2yr_agent
from ra2yr_agent import prompts
from ra2yr_agent.mcp.catalog import build_catalog
from ra2yr_agent.mcp.server import MCPServer


# Expected published payloads; intentional text/schema edits update these fingerprints.
TOOLS_SHA256 = "a6f5ddacdc16316af13803489b7f74e984cba3be85f87d333ddbce8dff629957"
SCHEMA_SHA256 = "05bac5d7d7b7dc9b2cb591f6346073d043a39b5f6219d050a4514fee54459b24"
INSTRUCTIONS_SHA256 = "e23ad10676c102cf2361af94e57ab3648c51bf736f77b777b99cccc37842d239"
RESOURCE_NAMES = (
    "mcp-instructions.md",
    "tools/lifecycle.json",
)


def clear_caches():
    prompts.mcp_instructions.cache_clear()
    prompts._tool_prompts.cache_clear()


@contextmanager
def fake_resources(overrides=None):
    """Use temporary Traversables, never modify the checked-in prompt assets."""
    root = files(prompts)
    contents = {name: root.joinpath(name).read_text(encoding="utf-8")
                for name in RESOURCE_NAMES}
    contents.update(overrides or {})
    with tempfile.TemporaryDirectory() as directory:
        target = Path(directory)
        (target / "tools").mkdir()
        for name, text in contents.items():
            if text is not None:
                resource = target / name
                resource.parent.mkdir(parents=True, exist_ok=True)
                resource.write_text(text, encoding="utf-8")
        clear_caches()
        try:
            with patch.object(prompts, "files", return_value=target) as loader:
                yield loader
        finally:
            clear_caches()


def changed_tool(name, description=None, *, remove=False, transform=None):
    root = files(prompts)
    for resource_name in RESOURCE_NAMES[1:]:
        data = json.loads(root.joinpath(resource_name).read_text(encoding="utf-8"))
        if name in data:
            if remove:
                del data[name]
            else:
                if transform is not None:
                    transform(data[name])
                else:
                    data[name]["description"] = description
            return {resource_name: json.dumps(data)}
    raise AssertionError(f"test fixture has no tool {name}")


class PromptPayloadTests(unittest.TestCase):
    def tearDown(self):
        clear_caches()

    def test_all_published_wire_payload_matches_expected_fingerprints(self):
        catalog = build_catalog()
        self.assertEqual(len(catalog.tools), 11)
        payload = json.dumps(list(catalog.tools), ensure_ascii=False, sort_keys=True,
                             separators=(",", ":")).encode("utf-8")
        self.assertEqual(hashlib.sha256(payload).hexdigest(), TOOLS_SHA256)
        server = MCPServer(catalog=catalog)
        listed = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        self.assertEqual(listed["result"]["tools"], list(catalog.tools))
        initialized = server.handle({
            "jsonrpc": "2.0", "id": 2, "method": "initialize",
            "params": {"protocolVersion": "2025-11-25"},
        })
        instructions = initialized["result"]["instructions"]
        self.assertEqual(instructions, prompts.mcp_instructions())
        self.assertEqual(hashlib.sha256(instructions.encode("utf-8")).hexdigest(),
                         INSTRUCTIONS_SHA256)
        for tool in catalog.tools:
            with self.subTest(tool=tool["name"]):
                self.assertEqual(tool["description"], prompts.tool_description(tool["name"]))
        prompts.validate_tool_prompts(catalog.tools)

    def test_resources_are_cached_after_first_read(self):
        with fake_resources() as loader:
            instructions = prompts.mcp_instructions()
            description = prompts.tool_description("game_python")
            calls = loader.call_count
            self.assertGreater(calls, 0)
            loader.side_effect = AssertionError("cached resources were read again")
            self.assertEqual(prompts.mcp_instructions(), instructions)
            self.assertEqual(prompts.tool_description("game_python"), description)
            schema = {"properties": {"code": {}, "file": {}, "timeout_s": {}, "reset": {}}}
            self.assertEqual(prompts.tool_input_schema("game_python", schema),
                             prompts.tool_input_schema("game_python", schema))
            self.assertEqual(loader.call_count, calls)

    def test_instruction_normalization_removes_only_one_final_newline(self):
        for text, expected in (("  body  \n", "  body  "),
                               ("body\n\n", "body\n"), ("body", "body")):
            with self.subTest(text=text), fake_resources({"mcp-instructions.md": text}):
                self.assertEqual(prompts.mcp_instructions(), expected)

    def test_description_whitespace_and_unicode_are_preserved(self):
        value = "  Command: 中文.\nSecond line.  "
        with fake_resources(changed_tool("game_python", value)):
            self.assertEqual(prompts.tool_description("game_python"), value)

    def test_all_published_tool_and_parameter_descriptions_use_chinese(self):
        tools = build_catalog().tools
        self.assertEqual(len(tools), 11)
        count = 0
        for tool in tools:
            with self.subTest(tool=tool["name"]):
                self.assertRegex(tool["description"], r"[\u4e00-\u9fff]")
            for name, schema in tool["inputSchema"].get("properties", {}).items():
                with self.subTest(tool=tool["name"], parameter=name):
                    self.assertRegex(schema["description"], r"[\u4e00-\u9fff]")
                count += 1
        self.assertEqual(count, 19)

    def test_non_description_wire_payload_is_unchanged(self):
        def strip_descriptions(value):
            if isinstance(value, dict):
                return {key: strip_descriptions(item) for key, item in value.items()
                        if key != "description"}
            if isinstance(value, list):
                return [strip_descriptions(item) for item in value]
            return value

        tools = strip_descriptions(list(build_catalog().tools))
        payload = json.dumps(tools, ensure_ascii=False, sort_keys=True,
                             separators=(",", ":")).encode()
        self.assertEqual(hashlib.sha256(payload).hexdigest(), SCHEMA_SHA256)

    def test_schema_attachment_is_deep_copied_and_repeatable(self):
        source = {"type": "object", "properties": {
            "code": {"type": "string", "enum": ["A", "B"]},
            "file": {"type": "string"},
            "timeout_s": {"type": "number", "default": 30},
            "reset": {"type": "boolean", "default": False}}, "required": ["code"],
                  "additionalProperties": False}
        original = deepcopy(source)
        first = prompts.tool_input_schema("game_python", source)
        second = prompts.tool_input_schema("game_python", source)
        self.assertEqual(first, second)
        self.assertEqual(source, original)
        self.assertIsNot(first, source)
        self.assertIsNot(first["properties"], second["properties"])
        first["properties"]["code"]["enum"].append("C")
        first["properties"]["timeout_s"]["description"] = "mutated"
        first["required"].append("file")
        self.assertEqual(source, original)
        self.assertEqual(prompts.tool_input_schema("game_python", source), second)
        for name in source["properties"]:
            copied = dict(second["properties"][name])
            self.assertIsInstance(copied.pop("description"), str)
            self.assertEqual(copied, source["properties"][name])

    def test_parameter_whitespace_and_unicode_are_preserved(self):
        text = "  中文 | 参数。\nSecond line.  "
        overrides = changed_tool("game_python", transform=lambda entry:
                                 entry["parameters"].update(code=text))
        with fake_resources(overrides):
            schema = prompts.tool_input_schema("game_python", {
                "properties": {"code": {}, "file": {}, "timeout_s": {}, "reset": {}}})
            self.assertEqual(schema["properties"]["code"]["description"], text)

    def test_no_argument_schema_is_copied_without_adding_properties(self):
        source = {"type": "object", "additionalProperties": False}
        first = prompts.tool_input_schema("register_match", source)
        self.assertEqual(first, source)
        self.assertIsNot(first, source)


class PromptValidationTests(unittest.TestCase):
    def assert_resource_error(self, operation, pattern):
        with self.assertRaisesRegex(prompts.PromptResourceError, pattern) as caught:
            operation()
        self.assertIsInstance(caught.exception, ValueError)

    def test_missing_or_blank_instructions_fail_clearly(self):
        for text in (None, "", " \t\n"):
            with self.subTest(text=text), fake_resources({"mcp-instructions.md": text}):
                self.assert_resource_error(prompts.mcp_instructions, "instructions|resource")

    def test_invalid_json_and_invalid_top_level_values_fail_clearly(self):
        for text, pattern in (("{", "JSON"), ("[]", "object"),
                              ("null", "object"), ("{}", "object")):
            with self.subTest(text=text), fake_resources({"tools/lifecycle.json": text}):
                self.assert_resource_error(lambda: prompts.tool_description("game_python"), pattern)

    def test_duplicate_json_keys_are_not_silently_overwritten(self):
        text = '{"repeat": "first", "repeat": "second"}'
        with fake_resources({"tools/lifecycle.json": text}):
            self.assert_resource_error(lambda: prompts.tool_description("game_python"),
                                       "duplicate.*repeat")

    def test_duplicate_names_across_files_fail_clearly(self):
        with fake_resources({"tools/extra.json": json.dumps({"game_python": {"description": "duplicate", "parameters": {}}})}):
            self.assert_resource_error(lambda: prompts.tool_description("game_python"),
                                       "duplicate.*game_python")

    def test_blank_or_padded_names_fail_clearly(self):
        for name in ("", " ", " padded", "padded "):
            with self.subTest(name=name), fake_resources({
                    "tools/extra.json": json.dumps({name: {"description": "description", "parameters": {}}})}):
                self.assert_resource_error(lambda: prompts.tool_description("game_python"), "name")

    def test_blank_and_nonstring_descriptions_fail_clearly(self):
        for value in ("", " \t\n", None, 1, False, [], {}):
            with self.subTest(value=value), fake_resources(changed_tool("game_python", value)):
                self.assert_resource_error(lambda: prompts.tool_description("game_python"),
                                           "game_python.*string")

    def test_unknown_lookup_never_falls_back_to_inline_text(self):
        with fake_resources():
            self.assert_resource_error(lambda: prompts.tool_description("not_a_tool"),
                                       "missing.*not_a_tool")

    def test_validation_rejects_missing_and_unknown_names(self):
        definitions = build_catalog().tools
        cases = ((changed_tool("game_python", remove=True), "missing.*game_python"),
                 ({"tools/extra.json": '{"not_a_tool": {"description": "unexpected", "parameters": {}}}'},
                  "unknown.*not_a_tool"))
        for overrides, pattern in cases:
            with self.subTest(pattern=pattern), fake_resources(overrides):
                self.assert_resource_error(
                    lambda: prompts.validate_tool_prompts(definitions), pattern)

    def test_validation_rejects_mismatched_definition_description(self):
        definitions = [dict(tool) for tool in build_catalog().tools]
        definitions[0]["description"] = "not the resource description"
        with fake_resources():
            self.assert_resource_error(lambda: prompts.validate_tool_prompts(definitions),
                                       "match.*" + definitions[0]["name"])

    def test_missing_and_extra_parameter_names_are_rejected(self):
        definitions = build_catalog().tools
        cases = ((lambda entry: entry["parameters"].pop("code"), "missing.*game_python.*code"),
                 (lambda entry: entry["parameters"].update(extra="额外"),
                  "unknown.*game_python.*extra"))
        for transform, pattern in cases:
            with self.subTest(pattern=pattern), fake_resources(
                    changed_tool("game_python", transform=transform)):
                self.assert_resource_error(lambda: prompts.tool_input_schema(
                    "game_python", {"properties": {"code": {}, "file": {},
                                                  "timeout_s": {}, "reset": {}}}), pattern)
                self.assert_resource_error(
                    lambda: prompts.validate_tool_prompts(definitions), pattern)

    def test_invalid_parameter_maps_and_values_are_rejected(self):
        for value in (None, [], "text", 1, False):
            with self.subTest(value=value), fake_resources(changed_tool(
                    "game_python", transform=lambda entry: entry.update(parameters=value))):
                self.assert_resource_error(lambda: prompts.tool_description("game_python"),
                                           "game_python.*parameters.*object")
        for value in ("", " \t\n", None, [], {}, 1, False):
            with self.subTest(value=value), fake_resources(changed_tool(
                    "game_python", transform=lambda entry:
                    entry["parameters"].update(code=value))):
                self.assert_resource_error(lambda: prompts.tool_description("game_python"),
                                           "game_python.code.*string")

    def test_parameter_names_must_not_be_blank_or_padded(self):
        for name in ("", " ", " code", "code "):
            with self.subTest(name=name), fake_resources(changed_tool(
                    "game_python", transform=lambda entry:
                    entry["parameters"].update({name: "说明"}))):
                self.assert_resource_error(lambda: prompts.tool_description("game_python"),
                                           "parameter.*name.*game_python")

    def test_no_argument_tool_rejects_extra_parameter(self):
        definitions = build_catalog().tools
        with fake_resources(changed_tool("register_match", transform=lambda entry:
                            entry["parameters"].update(extra="额外"))):
            self.assert_resource_error(lambda: prompts.tool_input_schema(
                "register_match", {"type": "object"}),
                "unknown.*register_match.*extra")
            self.assert_resource_error(lambda: prompts.validate_tool_prompts(definitions),
                                       "unknown.*register_match.*extra")

    def test_entry_requires_exactly_description_and_parameters(self):
        entries = ("old format", None, [], {}, {"description": "说明"},
                   {"parameters": {}},
                   {"description": "说明", "parameters": {}, "extra": True})
        for entry in entries:
            with self.subTest(entry=entry), fake_resources({
                    "tools/extra.json": json.dumps({"extra": entry})}):
                self.assert_resource_error(lambda: prompts.tool_description("game_python"),
                                           "extra.*description.*parameters")

    def test_duplicate_parameter_and_entry_keys_are_rejected(self):
        for text, key in ((
                '{"extra":{"description":"a","description":"b","parameters":{}}}',
                "description"), (
                '{"extra":{"description":"a","parameters":{"x":"a","x":"b"}}}',
                "x")):
            with self.subTest(key=key), fake_resources({"tools/extra.json": text}):
                self.assert_resource_error(lambda: prompts.tool_description("game_python"),
                                           "duplicate.*" + key)

    def test_validation_checks_attached_parameter_descriptions(self):
        original = build_catalog().tools
        for missing in (False, True):
            definitions = deepcopy(list(original))
            tool = next(item for item in definitions if item["name"] == "game_python")
            parameter = tool["inputSchema"]["properties"]["code"]
            if missing:
                parameter.pop("description")
            else:
                parameter["description"] = "incorrect"
            with self.subTest(missing=missing), fake_resources():
                self.assert_resource_error(lambda: prompts.validate_tool_prompts(definitions),
                                           "parameter description.*match.*game_python.code")

    def test_duplicate_tool_definitions_are_rejected(self):
        definitions = list(build_catalog().tools)
        definitions.append(definitions[0])
        self.assert_resource_error(lambda: prompts.validate_tool_prompts(definitions),
                                   "duplicate.*" + definitions[0]["name"])

    def test_no_tool_resources_fail_clearly(self):
        overrides = {name: None for name in RESOURCE_NAMES[1:]}
        with fake_resources(overrides):
            self.assert_resource_error(lambda: prompts.tool_description("game_python"), "no tool")

    def test_invalid_utf8_is_wrapped_as_a_resource_error(self):
        with fake_resources() as loader:
            resource = loader.return_value / "tools" / "lifecycle.json"
            resource.write_bytes(b"\xff")
            self.assert_resource_error(lambda: prompts.tool_description("game_python"),
                                       "cannot read prompt resource")


class PortableResourceTests(unittest.TestCase):
    def test_distribution_configuration_includes_prompt_resources(self):
        project = Path(__file__).resolve().parents[1] / "pyproject.toml"
        config = tomllib.loads(project.read_text(encoding="utf-8"))
        patterns = config["tool"]["setuptools"]["package-data"]["ra2yr_agent.prompts"]
        for name in RESOURCE_NAMES:
            with self.subTest(resource=name):
                self.assertTrue(any(Path(name).match(pattern) for pattern in patterns),
                                f"package-data does not include {name}")

    def run_isolated_import(self, import_path, cwd, *, zipped=False):
        script = '''
import hashlib, json, sys
sys.path.insert(0, sys.argv[1])
from ra2yr_agent import prompts
from ra2yr_agent.mcp.catalog import build_catalog
catalog = build_catalog()
payload = json.dumps(list(catalog.tools), ensure_ascii=False, sort_keys=True,
                     separators=(',', ':')).encode('utf-8')
print(json.dumps([hashlib.sha256(payload).hexdigest(),
                  hashlib.sha256(prompts.mcp_instructions().encode('utf-8')).hexdigest(),
                  prompts.__file__]))
'''
        env = {key: value for key, value in os.environ.items()
               if key not in ("RA2YR_AGENT_HOME",)}
        result = subprocess.run(
            [sys.executable, "-I", "-c", script, str(import_path)], cwd=cwd,
            env=env, capture_output=True, text=True, timeout=30, check=False)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        tools_hash, instructions_hash, module_path = json.loads(result.stdout)
        self.assertEqual(tools_hash, TOOLS_SHA256)
        self.assertEqual(instructions_hash, INSTRUCTIONS_SHA256)
        self.assertTrue(module_path.startswith(str(import_path)), module_path)
        if zipped:
            self.assertIn(".zip/ra2yr_agent/prompts/", module_path.replace("\\", "/"))

    def test_source_import_does_not_depend_on_working_directory(self):
        source = Path(ra2yr_agent.__file__).resolve().parent.parent
        with tempfile.TemporaryDirectory() as directory:
            self.run_isolated_import(source, directory)

    def test_zipimport_loads_resources_without_source_checkout_on_path(self):
        package = Path(ra2yr_agent.__file__).resolve().parent
        with tempfile.TemporaryDirectory() as directory:
            archive = Path(directory) / "package.zip"
            with zipfile.ZipFile(archive, "w") as output:
                for path in sorted(package.rglob("*")):
                    if path.is_file() and "__pycache__" not in path.parts:
                        output.write(path, str(Path("ra2yr_agent") / path.relative_to(package)))
            self.run_isolated_import(archive, directory, zipped=True)


if __name__ == "__main__":
    unittest.main()
