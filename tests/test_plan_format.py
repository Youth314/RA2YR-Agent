"""Offline tests for plan-template and rendered-text checks."""
from pathlib import Path
import tempfile
import unittest

from scripts import check_plan_format


SECTIONS = {
    "概述": "简述目标。",
    "计划步骤": "列出步骤。",
    "检查点": "- [ ] 完成检查。",
    "预计改动范围": "列出文件。",
    "验收": "说明验证。",
    "其他": "",
}


def make_plan(sections=None):
    sections = sections or SECTIONS
    lines = ["# 示例计划", "> 所属分支：`chore/example`", ""]
    for heading in check_plan_format.SECTIONS:
        lines.extend((f"## {heading}", sections.get(heading, "")))
    return "\n".join(lines) + "\n"


class PlanFormatTests(unittest.TestCase):
    def test_accepts_canonical_plan_and_empty_other_section(self):
        self.assertEqual(check_plan_format.validate_plan_text(make_plan()), [])

    def test_rejects_invalid_title_branch_and_section_order(self):
        invalid = make_plan().replace("# 示例计划", "示例计划", 1)
        invalid = invalid.replace("> 所属分支：`chore/example`", "> 分支：", 1)
        invalid = invalid.replace("## 概述", "## 验收", 1)
        errors = check_plan_format.validate_plan_text(invalid)
        self.assertTrue(any("line 1" in error for error in errors))
        self.assertTrue(any("line 2" in error for error in errors))
        self.assertTrue(any("level-two sections" in error for error in errors))

    def test_rejects_empty_required_section(self):
        sections = dict(SECTIONS, **{"概述": ""})
        errors = check_plan_format.validate_plan_text(make_plan(sections))
        self.assertTrue(any("section '概述' must not be empty" in error for error in errors))

    def test_accepts_300_visible_characters_and_rejects_301(self):
        sections = dict(SECTIONS, **{"概述": "甲" * 300})
        self.assertFalse(check_plan_format.validate_plan_text(make_plan(sections)))
        sections["概述"] += "乙"
        errors = check_plan_format.validate_plan_text(make_plan(sections))
        self.assertTrue(any("section '概述' has 301 visible characters" in error
                            for error in errors))

    def test_counts_visible_markdown_text_not_syntax(self):
        markdown = ("**加粗** [文本](target) `代码` ![图](image.png) ![引用][id]\n"
                    "| 单元格 | 值 |\n|---|---|\n- [x] 点\n[id]: target")
        self.assertEqual(check_plan_format.visible_text(markdown), "加粗文本代码图引用单元格值点")

    def test_counts_code_content_and_ignores_fence_markers(self):
        self.assertEqual(check_plan_format.visible_text("```text\na * b\n```"), "a*b")

    def test_section_heading_inside_code_fence_is_not_a_section(self):
        sections = dict(SECTIONS, **{"验收": "```markdown\n## 假章节\n```"})
        self.assertFalse(check_plan_format.validate_plan_text(make_plan(sections)))

    def test_rejects_progress_checkbox_outside_checkpoints(self):
        sections = dict(SECTIONS, **{"计划步骤": "> - [ ] 尚未完成"})
        errors = check_plan_format.validate_plan_text(make_plan(sections))
        self.assertTrue(any("progress checkbox outside '检查点'" in error for error in errors))

    def test_scans_draft_and_active_markdown(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for state in ("drafts", "active"):
                directory = root / ".agents" / "plans" / state
                directory.mkdir(parents=True)
                (directory / ".gitkeep").touch()
                (directory / "example.md").write_text(make_plan(), encoding="utf-8")
            self.assertEqual(check_plan_format.check_plans(root), [])


if __name__ == "__main__":
    unittest.main()
