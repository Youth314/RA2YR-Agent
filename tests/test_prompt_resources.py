"""Prompt resources preserve the wire payload and work outside a source checkout."""

from contextlib import contextmanager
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
TOOLS_SHA256 = "51f584fa6773757c258d210ae16091f0485e528c9fd243c0bc9d9429d6d0af6e"
INSTRUCTIONS_SHA256 = "b89e1c44fde701983a7c3f30913e9e2353e358dfe24073bc5bc8e056edd01122"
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
    prompts._tool_descriptions.cache_clear()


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


def changed_tool(name, description=None, *, remove=False):
    root = files(prompts)
    for resource_name in RESOURCE_NAMES[1:]:
        data = json.loads(root.joinpath(resource_name).read_text(encoding="utf-8"))
        if name in data:
            if remove:
                del data[name]
            else:
                data[name] = description
            return {resource_name: json.dumps(data)}
    raise AssertionError(f"test fixture has no tool {name}")


class PromptPayloadTests(unittest.TestCase):
    def tearDown(self):
        clear_caches()

    def test_all_enabled_wire_payload_matches_expected_fingerprints(self):
        catalog = build_catalog(all_enabled())
        self.assertEqual(len(catalog.tools), 29)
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
        prompts.validate_tool_descriptions(catalog.tools)

    def test_resources_are_cached_after_first_read(self):
        with fake_resources() as loader:
            instructions = prompts.mcp_instructions()
            description = prompts.tool_description("produce")
            calls = loader.call_count
            self.assertGreater(calls, 0)
            loader.side_effect = AssertionError("cached resources were read again")
            self.assertEqual(prompts.mcp_instructions(), instructions)
            self.assertEqual(prompts.tool_description("produce"), description)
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

    def test_all_published_tool_descriptions_use_chinese(self):
        for tool in build_catalog(all_enabled()).tools:
            with self.subTest(tool=tool["name"]):
                self.assertRegex(tool["description"], r"[\u4e00-\u9fff]")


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
        with fake_resources({"tools/extra.json": json.dumps({"produce": "duplicate"})}):
            self.assert_resource_error(lambda: prompts.tool_description("produce"),
                                       "duplicate.*produce")

    def test_blank_or_padded_names_fail_clearly(self):
        for name in ("", " ", " padded", "padded "):
            with self.subTest(name=name), fake_resources({
                    "tools/observe.json": json.dumps({name: "description"})}):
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
                 ({"tools/extra.json": '{"not_a_tool": "unexpected"}'},
                  "unknown.*not_a_tool"))
        for overrides, pattern in cases:
            with self.subTest(pattern=pattern), fake_resources(overrides):
                self.assert_resource_error(
                    lambda: prompts.validate_tool_descriptions(definitions), pattern)

    def test_validation_rejects_mismatched_definition_description(self):
        definitions = [dict(tool) for tool in build_catalog(all_enabled()).tools]
        definitions[0]["description"] = "not the resource description"
        with fake_resources():
            self.assert_resource_error(lambda: prompts.validate_tool_descriptions(definitions),
                                       "match.*" + definitions[0]["name"])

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
        with fake_resources({"tools/extra.json": '{"not_a_tool": "unexpected"}'}):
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
