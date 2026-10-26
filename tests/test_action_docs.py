"""Generated action tables expose parameter descriptions without breaking Markdown."""

import importlib.util
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "gen_action_docs.py"
spec = importlib.util.spec_from_file_location("gen_action_docs", SCRIPT)
gen_action_docs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gen_action_docs)


class ActionDocsTests(unittest.TestCase):
    def test_parameters_include_descriptions_after_existing_metadata(self):
        action = SimpleNamespace(input_schema={
            "properties": {
                "required": {"type": ["string", "null"],
                             "description": "  必填说明 | 第二项\n 下一行  "},
                "optional": {"type": "integer", "default": 2,
                             "description": "可选说明"},
                "plain": {"type": "boolean"},
            },
            "required": ["required"],
        })
        self.assertEqual(gen_action_docs._parameters(action),
                         "`required`（string \\| null, 必填）：必填说明 \\| 第二项 下一行"
                         "<br>`optional`（integer, 默认 2）：可选说明"
                         "<br>`plain`（boolean）")

    def test_empty_schema_and_no_parameters_keep_existing_labels(self):
        self.assertEqual(gen_action_docs._parameters(SimpleNamespace(input_schema=None)), "—")
        self.assertEqual(gen_action_docs._parameters(SimpleNamespace(
            input_schema={"type": "object", "properties": {}})), "无")

    def test_rendered_table_contains_escaped_parameter_description(self):
        action = SimpleNamespace(
            name="example", description="工具 | 说明\n下一行", exposes_tool=True,
            handles_events=False, input_schema={"properties": {
                "value": {"type": ["string", "null"], "default": None,
                          "description": "参数 | 说明\n下一行"}}})
        with patch.object(gen_action_docs, "ACTIONS", [action]):
            rendered = gen_action_docs.render()
        self.assertIn("| `example` | 工具 \\| 说明 下一行 | "
                      "`value`（string \\| null, 默认 None）：参数 \\| 说明 下一行 |",
                      rendered)
        self.assertNotIn("参数 | 说明", rendered)


if __name__ == "__main__":
    unittest.main()
