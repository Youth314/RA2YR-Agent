"""Prompt resources preserve the wire payload and work outside a source checkout."""

from contextlib import contextmanager
from copy import deepcopy
import hashlib
from importlib.resources import files
import json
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
from ra2yr_agent.actions import ACTION_NAMES
from ra2yr_agent.mcp.catalog import build_catalog
from ra2yr_agent.mcp.config import ToolSettings
from ra2yr_agent.mcp.server import MCPServer


# Expected published payloads; intentional text/schema edits update these fingerprints.
TOOLS_SHA256 = "3f7a5b82465462c3828b11fdcb10e90ccaf7bc8dd3aafe2867446216d38d79dc"
SCHEMA_SHA256 = "fb47344ccdfc2d569eba95972067c92abba789ea7ac5301229d4039b5ef9c4a6"
INSTRUCTIONS_SHA256 = "876fecadbdadebc20f96494a8ffd05979c4ca56a057e68383b4f34f3e287261a"
RESOURCE_NAMES = (
    "mcp-instructions.md",
    "tools/observe.json",
    "tools/build.json",
    "tools/orders.json",
    "tools/lifecycle.json",
)


def all_enabled():
    return ToolSettings(enabled=ACTION_NAMES, disabled=frozenset(), source=None)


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

    def test_all_enabled_wire_payload_matches_expected_fingerprints(self):
        catalog = build_catalog(all_enabled())
        self.assertEqual(len(catalog.tools), 35)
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
            description = prompts.tool_description("produce")
            calls = loader.call_count
            self.assertGreater(calls, 0)
            loader.side_effect = AssertionError("cached resources were read again")
            self.assertEqual(prompts.mcp_instructions(), instructions)
            self.assertEqual(prompts.tool_description("produce"), description)
            schema = {"properties": {"type": {}, "count": {}}}
            self.assertEqual(prompts.tool_input_schema("produce", schema),
                             prompts.tool_input_schema("produce", schema))
            self.assertEqual(loader.call_count, calls)

    def test_instruction_normalization_removes_only_one_final_newline(self):
        for text, expected in (("  body  \n", "  body  "),
                               ("body\n\n", "body\n"), ("body", "body")):
            with self.subTest(text=text), fake_resources({"mcp-instructions.md": text}):
                self.assertEqual(prompts.mcp_instructions(), expected)

    def test_description_whitespace_and_unicode_are_preserved(self):
        value = "  Command: 中文.\nSecond line.  "
        with fake_resources(changed_tool("produce", value)):
            self.assertEqual(prompts.tool_description("produce"), value)

    def test_all_published_tool_and_parameter_descriptions_use_chinese(self):
        tools = build_catalog(all_enabled()).tools
        self.assertEqual(len(tools), 35)
        count = 0
        for tool in tools:
            with self.subTest(tool=tool["name"]):
                self.assertRegex(tool["description"], r"[\u4e00-\u9fff]")
            for name, schema in tool["inputSchema"].get("properties", {}).items():
                with self.subTest(tool=tool["name"], parameter=name):
                    self.assertRegex(schema["description"], r"[\u4e00-\u9fff]")
                count += 1
        self.assertEqual(count, 70)

    def test_wildcard_parameter_help_matches_exclusive_selection(self):
        from ra2yr_agent.engine.map import validate_map_fields
        from ra2yr_agent.engine.object_pool import validate_query

        tools = {tool["name"]: tool for tool in build_catalog(all_enabled()).tools}
        for name in ("query_units", "query_buildings", "get_map_cells"):
            with self.subTest(tool=name):
                text = tools[name]["inputSchema"]["properties"]["fields"]["description"]
                self.assertIn('fields=["*"]', text)
                self.assertIn("不能与其他字段混用", text)
        for kind in ("units", "buildings"):
            with self.subTest(kind=kind):
                self.assertIsNone(validate_query(None, None, None, True, ["*"], kind=kind))
                with self.assertRaises(ValueError):
                    validate_query(None, None, None, True, ["*", "health"], kind=kind)
        self.assertTrue(validate_map_fields(["*"]))
        with self.assertRaises(ValueError):
            validate_map_fields(["*", "land_type"])

    def test_non_description_wire_payload_is_unchanged(self):
        def strip_descriptions(value):
            if isinstance(value, dict):
                return {key: strip_descriptions(item) for key, item in value.items()
                        if key != "description"}
            if isinstance(value, list):
                return [strip_descriptions(item) for item in value]
            return value

        tools = strip_descriptions(list(build_catalog(all_enabled()).tools))
        payload = json.dumps(tools, ensure_ascii=False, sort_keys=True,
                             separators=(",", ":")).encode()
        self.assertEqual(hashlib.sha256(payload).hexdigest(), SCHEMA_SHA256)

    def test_schema_attachment_is_deep_copied_and_repeatable(self):
        source = {"type": "object", "properties": {
            "type": {"type": "string", "enum": ["A", "B"]},
            "count": {"type": "integer", "default": 1, "minimum": 1,
                      "maximum": 64}}, "required": ["type"],
                  "additionalProperties": False}
        original = deepcopy(source)
        first = prompts.tool_input_schema("produce", source)
        second = prompts.tool_input_schema("produce", source)
        self.assertEqual(first, second)
        self.assertEqual(source, original)
        self.assertIsNot(first, source)
        self.assertIsNot(first["properties"], second["properties"])
        first["properties"]["type"]["enum"].append("C")
        first["properties"]["count"]["description"] = "mutated"
        first["required"].append("count")
        self.assertEqual(source, original)
        self.assertEqual(prompts.tool_input_schema("produce", source), second)
        for name in source["properties"]:
            copied = dict(second["properties"][name])
            self.assertIsInstance(copied.pop("description"), str)
            self.assertEqual(copied, source["properties"][name])

    def test_parameter_whitespace_and_unicode_are_preserved(self):
        text = "  中文 | 参数。\nSecond line.  "
        overrides = changed_tool("produce", transform=lambda entry:
                                 entry["parameters"].update(type=text))
        with fake_resources(overrides):
            schema = prompts.tool_input_schema("produce", {
                "properties": {"type": {}, "count": {}}})
            self.assertEqual(schema["properties"]["type"]["description"], text)

    def test_no_argument_schema_is_copied_without_adding_properties(self):
        source = {"type": "object", "additionalProperties": False}
        first = prompts.tool_input_schema("get_player_state", source)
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
            with self.subTest(text=text), fake_resources({"tools/observe.json": text}):
                self.assert_resource_error(lambda: prompts.tool_description("produce"), pattern)

    def test_duplicate_json_keys_are_not_silently_overwritten(self):
        text = '{"repeat": "first", "repeat": "second"}'
        with fake_resources({"tools/observe.json": text}):
            self.assert_resource_error(lambda: prompts.tool_description("produce"),
                                       "duplicate.*repeat")

    def test_duplicate_names_across_files_fail_clearly(self):
        with fake_resources({"tools/extra.json": json.dumps({"produce": {"description": "duplicate", "parameters": {}}})}):
            self.assert_resource_error(lambda: prompts.tool_description("produce"),
                                       "duplicate.*produce")

    def test_blank_or_padded_names_fail_clearly(self):
        for name in ("", " ", " padded", "padded "):
            with self.subTest(name=name), fake_resources({
                    "tools/observe.json": json.dumps({name: {"description": "description", "parameters": {}}})}):
                self.assert_resource_error(lambda: prompts.tool_description("produce"), "name")

    def test_blank_and_nonstring_descriptions_fail_clearly(self):
        for value in ("", " \t\n", None, 1, False, [], {}):
            with self.subTest(value=value), fake_resources(changed_tool("produce", value)):
                self.assert_resource_error(lambda: prompts.tool_description("produce"),
                                           "produce.*string")

    def test_unknown_lookup_never_falls_back_to_inline_text(self):
        with fake_resources():
            self.assert_resource_error(lambda: prompts.tool_description("not_a_tool"),
                                       "missing.*not_a_tool")

    def test_validation_rejects_missing_and_unknown_names(self):
        definitions = build_catalog(all_enabled()).tools
        cases = ((changed_tool("produce", remove=True), "missing.*produce"),
                 ({"tools/extra.json": '{"not_a_tool": {"description": "unexpected", "parameters": {}}}'},
                  "unknown.*not_a_tool"))
        for overrides, pattern in cases:
            with self.subTest(pattern=pattern), fake_resources(overrides):
                self.assert_resource_error(
                    lambda: prompts.validate_tool_prompts(definitions), pattern)

    def test_validation_rejects_mismatched_definition_description(self):
        definitions = [dict(tool) for tool in build_catalog(all_enabled()).tools]
        definitions[0]["description"] = "not the resource description"
        with fake_resources():
            self.assert_resource_error(lambda: prompts.validate_tool_prompts(definitions),
                                       "match.*" + definitions[0]["name"])

    def test_missing_and_extra_parameter_names_are_rejected(self):
        definitions = build_catalog(all_enabled()).tools
        cases = ((lambda entry: entry["parameters"].pop("type"), "missing.*produce.*type"),
                 (lambda entry: entry["parameters"].update(extra="额外"),
                  "unknown.*produce.*extra"))
        for transform, pattern in cases:
            with self.subTest(pattern=pattern), fake_resources(
                    changed_tool("produce", transform=transform)):
                self.assert_resource_error(lambda: prompts.tool_input_schema(
                    "produce", {"properties": {"type": {}, "count": {}}}), pattern)
                self.assert_resource_error(
                    lambda: prompts.validate_tool_prompts(definitions), pattern)

    def test_invalid_parameter_maps_and_values_are_rejected(self):
        for value in (None, [], "text", 1, False):
            with self.subTest(value=value), fake_resources(changed_tool(
                    "produce", transform=lambda entry: entry.update(parameters=value))):
                self.assert_resource_error(lambda: prompts.tool_description("produce"),
                                           "produce.*parameters.*object")
        for value in ("", " \t\n", None, [], {}, 1, False):
            with self.subTest(value=value), fake_resources(changed_tool(
                    "produce", transform=lambda entry:
                    entry["parameters"].update(type=value))):
                self.assert_resource_error(lambda: prompts.tool_description("produce"),
                                           "produce.type.*string")

    def test_parameter_names_must_not_be_blank_or_padded(self):
        for name in ("", " ", " type", "type "):
            with self.subTest(name=name), fake_resources(changed_tool(
                    "produce", transform=lambda entry:
                    entry["parameters"].update({name: "说明"}))):
                self.assert_resource_error(lambda: prompts.tool_description("produce"),
                                           "parameter.*name.*produce")

    def test_no_argument_tool_rejects_extra_parameter(self):
        definitions = build_catalog(all_enabled()).tools
        with fake_resources(changed_tool("get_player_state", transform=lambda entry:
                            entry["parameters"].update(extra="额外"))):
            self.assert_resource_error(lambda: prompts.tool_input_schema(
                "get_player_state", {"type": "object"}),
                "unknown.*get_player_state.*extra")
            self.assert_resource_error(lambda: prompts.validate_tool_prompts(definitions),
                                       "unknown.*get_player_state.*extra")

    def test_entry_requires_exactly_description_and_parameters(self):
        entries = ("old format", None, [], {}, {"description": "说明"},
                   {"parameters": {}},
                   {"description": "说明", "parameters": {}, "extra": True})
        for entry in entries:
            with self.subTest(entry=entry), fake_resources({
                    "tools/extra.json": json.dumps({"extra": entry})}):
                self.assert_resource_error(lambda: prompts.tool_description("produce"),
                                           "extra.*description.*parameters")

    def test_duplicate_parameter_and_entry_keys_are_rejected(self):
        for text, key in ((
                '{"extra":{"description":"a","description":"b","parameters":{}}}',
                "description"), (
                '{"extra":{"description":"a","parameters":{"x":"a","x":"b"}}}',
                "x")):
            with self.subTest(key=key), fake_resources({"tools/extra.json": text}):
                self.assert_resource_error(lambda: prompts.tool_description("produce"),
                                           "duplicate.*" + key)

    def test_validation_checks_attached_parameter_descriptions(self):
        original = build_catalog(all_enabled()).tools
        for missing in (False, True):
            definitions = deepcopy(list(original))
            tool = next(item for item in definitions if item["name"] == "produce")
            parameter = tool["inputSchema"]["properties"]["type"]
            if missing:
                parameter.pop("description")
            else:
                parameter["description"] = "incorrect"
            tool["inputSchema"]["description"] = prompts.tool_description("produce")
            with self.subTest(missing=missing), fake_resources():
                self.assert_resource_error(lambda: prompts.validate_tool_prompts(definitions),
                                           "parameter description.*match.*produce.type")

    def test_duplicate_tool_definitions_are_rejected(self):
        definitions = list(build_catalog(all_enabled()).tools)
        definitions.append(definitions[0])
        self.assert_resource_error(lambda: prompts.validate_tool_prompts(definitions),
                                   "duplicate.*" + definitions[0]["name"])

    def test_invalid_parameters_fail_before_config_narrowing(self):
        settings = ToolSettings(enabled=frozenset(), disabled=ACTION_NAMES, source="test")
        with fake_resources(changed_tool("produce", transform=lambda entry:
                            entry["parameters"].pop("type"))):
            self.assert_resource_error(lambda: build_catalog(settings), "missing.*produce.*type")

    def test_missing_category_is_not_silently_ignored(self):
        with fake_resources({"tools/build.json": None}):
            self.assert_resource_error(lambda: build_catalog(all_enabled()), "missing")

    def test_missing_prompt_for_a_disabled_action_still_fails(self):
        settings = ToolSettings(enabled=ACTION_NAMES - {"produce"},
                                disabled=frozenset({"produce"}), source="test")
        with fake_resources(changed_tool("produce", remove=True)):
            self.assert_resource_error(lambda: build_catalog(settings), "missing.*produce")

    def test_unknown_resource_fails_even_when_all_actions_are_disabled(self):
        settings = ToolSettings(enabled=frozenset(), disabled=ACTION_NAMES, source="test")
        with fake_resources({"tools/extra.json": '{"not_a_tool": {"description": "unexpected", "parameters": {}}}'}):
            self.assert_resource_error(lambda: build_catalog(settings), "unknown.*not_a_tool")

    def test_no_tool_resources_fail_clearly(self):
        overrides = {name: None for name in RESOURCE_NAMES[1:]}
        with fake_resources(overrides):
            self.assert_resource_error(lambda: prompts.tool_description("produce"), "no tool")

    def test_invalid_utf8_is_wrapped_as_a_resource_error(self):
        with fake_resources() as loader:
            resource = loader.return_value / "tools" / "observe.json"
            resource.write_bytes(b"\xff")
            self.assert_resource_error(lambda: prompts.tool_description("produce"),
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
from ra2yr_agent.actions import ACTION_NAMES
from ra2yr_agent.mcp.catalog import build_catalog
from ra2yr_agent.mcp.config import ToolSettings
catalog = build_catalog(ToolSettings(ACTION_NAMES, frozenset(), None))
payload = json.dumps(list(catalog.tools), ensure_ascii=False, sort_keys=True,
                     separators=(',', ':')).encode('utf-8')
print(json.dumps([hashlib.sha256(payload).hexdigest(),
                  hashlib.sha256(prompts.mcp_instructions().encode('utf-8')).hexdigest(),
                  prompts.__file__]))
'''
        result = subprocess.run(
            [sys.executable, "-I", "-c", script, str(import_path)], cwd=cwd,
            capture_output=True, text=True, timeout=30, check=False)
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
